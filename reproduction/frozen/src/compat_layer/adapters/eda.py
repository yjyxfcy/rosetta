"""EDA compat adapter: SystemVerilog (human-facing) <-> Verilog (agent-facing).

Projection is driven by the external sv2v converter plus a thin post-pass;
the upgrade direction (Verilog→SV) is mechanical idiom rules, because no
mature Verilog→SV tool exists (SV ⊇ Verilog; the "upgrade" of a correct
flat Verilog module into modern SV idioms is the adapter's own light logic).

  old_to_new (Verilog -> SV): upgrade the agent's `.v` back into the human's
      SV project -- mechanical idioms (`always @(posedge)` -> `always_ff`,
      `always @*` -> `always_comb`, `reg` -> `logic`). Interface re-wrapping
      (flattened bus ports -> `interface` port) is task-schema specific and
      not reconstructed by the generic adapter.

  new_to_old (SV -> Verilog): project the SV project into the agent's shadow
      by shelling out to **sv2v** -- a real plugin, exactly as the Typst
      adapter shells out to Tylax. sv2v faithfully lowers always_ff/always_comb,
      logic, typedef enum/struct, generate, parameters, and -- given a flat
      top that instantiates them -- interfaces. An interface-port *module* with
      no flat top cannot be flattened (sv2v emits nothing), so this adapter
      refuses that projection.

"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Optional

from ..interface import ToolAdapter, TranslationResult

SV2V_BIN = Path(os.environ.get("ROSETTA_SV2V", "") or shutil.which("sv2v") or "sv2v")

# ----------------------------------------------------------------------
# Upgrade rules (Verilog -> SystemVerilog). No mature plugin does this
# direction; these are the mechanical, semantics-preserving idiom lifts.
# ----------------------------------------------------------------------

_UPGRADE_RULES = [
    # always @(posedge/negedge clk [, ...]) -> always_ff
    (re.compile(r"\balways\s+@\s*\(\s*(posedge|negedge)\s+"), r"always_ff @(\1 "),
    # always @( * ) / always @* / always @( * )  -> always_comb (paren form first)
    (re.compile(r"\balways\s+@\s*\(\s*\*\s*\)"), "always_comb"),
    (re.compile(r"\balways\s+@\*\s*"), "always_comb "),
    # type keywords: reg -> logic; wire -> logic in port directions
    (re.compile(r"\boutput\s+wire\b"), "output logic"),
    (re.compile(r"\binput\s+wire\b"), "input logic"),
    (re.compile(r"\breg\b"), "logic"),
]

_VERILOG_OPAQUE = re.compile(
    r'//[^\r\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|\\[^\s]+', re.S
)


def _upgrade_code_only(source: str) -> str:
    """Keep comments, strings and escaped identifiers outside idiom rewrites."""
    pieces = []
    start = 0
    for match in _VERILOG_OPAQUE.finditer(source):
        code = source[start:match.start()]
        for pattern, replacement in _UPGRADE_RULES:
            code = pattern.sub(replacement, code)
        pieces.extend((code, match.group(0)))
        start = match.end()
    code = source[start:]
    for pattern, replacement in _UPGRADE_RULES:
        code = pattern.sub(replacement, code)
    pieces.append(code)
    return "".join(pieces)

# ----------------------------------------------------------------------
# pass-through ("原样保留"): a SystemVerilog-only construct the agent cannot
# express in Verilog (e.g. `typedef enum`) is written verbatim as Verilog
# comments between two markers; the layer preserves it as raw SV rather than
# translating (or refusing) it.
#
#   module TopModule (...);
#     // @SV-PASSTHROUGH
#     // typedef enum logic [1:0] { A = 0, B = 1 } state_t;
#     // state_t state;
#     // @END-SV-PASSTHROUGH
#     always @* begin ... end
#   endmodule
#
# Each block line is `// <sv>`; the `// ` prefix is stripped to recover the SV.
# ----------------------------------------------------------------------
_PT_START = re.compile(r"^\s*//\s*@SV-PASSTHROUGH\s*$")
_PT_END = re.compile(r"^\s*//\s*@END-SV-PASSTHROUGH\s*$")
_PT_LINE = re.compile(r"^\s*//\s?")
_SENTINEL = re.compile(r"^\s*//\s*__SV_PASSTHROUGH_(\d+)__\s*$")
_SENTINEL_TEXT = "__SV_PASSTHROUGH_"
_SV2V_TEMP = re.compile(r"\b_sv2v_(\d+)\b")
_ROSETTA_SV2V_TEMP = re.compile(r"\b__ROSETTA_SV2V_GEN_[0-9a-f]{10}_\d+\b")
_ROSETTA_SV2V_PREFIX = "__ROSETTA_SV2V_GEN_"
_ROSETTA_USER_PREFIX = "__ROSETTA_USER_SV2V_"
_ROSETTA_USER_TEMP = re.compile(r"\b__ROSETTA_USER_SV2V_[0-9a-f]{10}_\d+\b")
_SV_TOKEN = re.compile(r'//[^\r\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|[A-Za-z_][A-Za-z0-9_$]*', re.S)


def _replace_sv_identifiers(text: str, mapping: dict[str, str]) -> str:
    def replace(match: re.Match[str]) -> str:
        token = match.group(0)
        if token.startswith(("//", "/*", '"')):
            return token
        return mapping.get(token, token)

    return _SV_TOKEN.sub(replace, text)


def _prepare_sv2v_source(source: str) -> str:
    identifiers = {match.group(0) for match in _SV_TOKEN.finditer(source)
                   if not match.group(0).startswith(("//", "/*", '"'))}
    if any(name.startswith((_ROSETTA_SV2V_PREFIX, _ROSETTA_USER_PREFIX))
           for name in identifiers):
        raise ConversionError("source uses a reserved Rosetta sv2v temporary-name prefix")
    originals = sorted({name for name in identifiers if _SV2V_TEMP.fullmatch(name)},
                       key=lambda name: int(_SV2V_TEMP.fullmatch(name).group(1)))
    if not originals:
        return source
    digest = hashlib.sha256(source.encode("utf-8")).hexdigest()[:10]
    mapping = {name: f"{_ROSETTA_USER_PREFIX}{digest}_{_SV2V_TEMP.fullmatch(name).group(1)}"
               for name in originals}
    if set(mapping.values()) & identifiers:
        raise ConversionError("source collides with generated Rosetta sv2v temporary names")
    return _replace_sv_identifiers(source, mapping)


def _restore_user_sv2v_temps(text: str) -> str:
    names = {match.group(0) for match in _ROSETTA_USER_TEMP.finditer(text)}
    mapping = {name: f"_sv2v_{name.rsplit('_', 1)[1]}" for name in names}
    return _replace_sv_identifiers(text, mapping)


def _tag_generated_sv2v_temps(source: str, projected: str) -> str:
    """Give sv2v-generated temporaries stable, reserved names for one projection."""
    source_tokens = {match.group(0) for match in _SV_TOKEN.finditer(source)
                     if not match.group(0).startswith(("//", "/*", '"'))}
    if any(name.startswith(_ROSETTA_SV2V_PREFIX) for name in source_tokens):
        raise ConversionError(
            f"source uses reserved generated-name prefix {_ROSETTA_SV2V_PREFIX!r}")
    source_names = {match.group(0) for match in _SV_TOKEN.finditer(source)
                    if _SV2V_TEMP.fullmatch(match.group(0))}
    projected_names = {match.group(0) for match in _SV_TOKEN.finditer(projected)
                       if _SV2V_TEMP.fullmatch(match.group(0))}
    generated = sorted((int(name.rsplit("_", 1)[1]) for name in projected_names
                        if name not in source_names))
    digest = hashlib.sha256(source.encode("utf-8")).hexdigest()[:10]
    for number in generated:
        old = f"_sv2v_{number}"
        new = f"{_ROSETTA_SV2V_PREFIX}{digest}_{number}"
        projected = _replace_sv_identifiers(projected, {old: new})
    return projected


def _without_comments_and_strings(text: str) -> str:
    pattern = re.compile(r'"(?:\\.|[^"\\])*"|/\*.*?\*/|//[^\r\n]*', re.S)
    return pattern.sub(lambda match: " " * len(match.group(0)), text)


def _strip_generated_sv2v_temps(verilog: str) -> str:
    """Remove only intact Rosetta-tagged sv2v startup guards from an agent view."""
    identifiers = {match.group(0) for match in _SV_TOKEN.finditer(verilog)
                   if not match.group(0).startswith(("//", "/*", '"'))}
    reserved = {name for name in identifiers if name.startswith(_ROSETTA_SV2V_PREFIX)}
    invalid = reserved - {name for name in reserved if _ROSETTA_SV2V_TEMP.fullmatch(name)}
    if invalid:
        raise ConversionError(f"malformed reserved sv2v helper name: {sorted(invalid)[0]}")
    user_reserved = {name for name in identifiers if name.startswith(_ROSETTA_USER_PREFIX)}
    if user_reserved - {name for name in user_reserved if _ROSETTA_USER_TEMP.fullmatch(name)}:
        raise ConversionError("malformed reserved user sv2v identifier")
    names = sorted(reserved)
    out = verilog
    for name in names:
        escaped = re.escape(name)
        declaration = re.compile(
            rf"(?m)^[ \t]*(?:reg|logic|wire)\s+{escaped}\s*;[ \t]*\r?\n?"
        )
        initialization = re.compile(
            rf"(?m)^[ \t]*initial\s+{escaped}\s*=\s*0\s*;[ \t]*\r?\n?"
        )
        guard = re.compile(
            rf"(?m)^[ \t]*if\s*\(\s*{escaped}\s*\)[ \t]*(?:\r?\n[ \t]*)?;[ \t]*\r?\n?"
        )
        declarations = declaration.findall(out)
        initializations = initialization.findall(out)
        guards = guard.findall(out)
        if len(declarations) != 1 or len(initializations) != 1 or not guards:
            raise ConversionError(
                f"generated sv2v temporary {name} is incomplete or was edited; "
                "refusing an ambiguous round-trip")
        candidate = declaration.sub("", out)
        candidate = initialization.sub("", candidate)
        candidate = guard.sub("", candidate)
        if re.search(rf"\b{escaped}\b", _without_comments_and_strings(candidate)):
            raise ConversionError(
                f"generated sv2v temporary {name} has non-generated uses; "
                "refusing an ambiguous round-trip")
        out = candidate
    return out


class ConversionError(ValueError):
    """A Verilog source cannot be upgraded without silently losing code.

    Raised (rather than returned as a failed TranslationResult) so it cannot be
    swallowed by a caller that only reads ``result.content``: an empty or
    half-upgraded deliverable is exactly the silent outcome this guards.
    """


def _extract_passthrough(verilog: str) -> tuple[str, list[str]]:
    """Split `// @SV-PASSTHROUGH` blocks out of a Verilog source.

    Returns ``(verilog_with_sentinels, sv_blocks)``.  Each block is replaced by
    a ``// __SV_PASSTHROUGH_i__`` comment that the mechanical upgrade leaves
    untouched, and which we splice back into after the surrounding Verilog is
    upgraded.  The recovered SV is stripped of trailing whitespace but otherwise
    verbatim.

    Two ways this could lose code silently, both refused rather than delivered:

    * **unterminated block** -- a missing ``@END`` marker made the reader
      swallow the rest of the file into the block.  The swallowed lines are
      spliced back verbatim, so they bypass the upgrade entirely: the delivered
      ``.sv`` keeps Verilog-2001 spelling (``reg``, ``always @*``) in the middle
      of a file that is otherwise SystemVerilog.  Verilog is a subset of
      SystemVerilog, so the result very often still lints -- which is precisely
      what makes it dangerous, and why the deliverable looks fine.
    * **sentinel collision** -- the sentinel is ordinary text, so an agent that
      wrote ``// __SV_PASSTHROUGH_0__`` itself would have that line replaced by a
      duplicate of block 0.  The marker namespace is reserved: any occurrence
      outside a block is an error rather than a duplicated block.
    """
    lines = verilog.splitlines()
    out: list[str] = []
    blocks: list[str] = []
    i = 0
    n = len(lines)
    while i < n:
        if _PT_START.match(lines[i]):
            marker = lines[i]
            indent = marker[:len(marker) - len(marker.lstrip())]
            sv_lines: list[str] = []
            i += 1
            while i < n and not _PT_END.match(lines[i]):
                sv_lines.append(_PT_LINE.sub("", lines[i]))
                i += 1
            if i >= n:
                raise ConversionError(
                    "unterminated `// @SV-PASSTHROUGH` block: the `// "
                    "@END-SV-PASSTHROUGH` marker is missing, so the rest of "
                    "the file would have been delivered as raw SystemVerilog "
                    "without passing through the upgrade")
            out.append(f"{indent}// __SV_PASSTHROUGH_{len(blocks)}__")
            blocks.append("\n".join(sv_lines).strip())
            i += 1  # consume the END marker
            continue
        if _SENTINEL_TEXT in lines[i]:
            raise ConversionError(
                f"reserved marker text {_SENTINEL_TEXT!r} appears outside a "
                f"pass-through block (line {i + 1}); it was not written by the "
                f"layer and would collide with a preserved block")
        out.append(lines[i])
        i += 1
    return "\n".join(out), blocks


def _splice_passthrough(sv: str, blocks: list[str]) -> str:
    """Replace each ``// __SV_PASSTHROUGH_i__`` comment with the raw SV block.

    The sentinel's own indentation is re-applied to every line of the block, so
    a block written inside a module (or inside an ``always`` body) is delivered
    at its nesting depth rather than flush-left.  Verilog delimits blocks with
    ``begin``/``end`` rather than indentation, so an unindented body still
    compiled -- it just made the delivered artifact look as if the preserved
    code had escaped its block.
    """
    out: list[str] = []
    for line in sv.splitlines():
        m = _SENTINEL.match(line)
        if m and int(m.group(1)) < len(blocks):
            indent = line[:len(line) - len(line.lstrip())]
            block = blocks[int(m.group(1))]
            out.append("\n".join(indent + bl if bl.strip() else bl
                                 for bl in block.split("\n")))
            continue
        out.append(line)
    return "\n".join(out)


class EdaVerilogAdapter(ToolAdapter):
    """SystemVerilog <-> Verilog compatibility adapter.

    Projection (new_to_old) = the sv2v plugin + a light post-pass.
    Upgrade   (old_to_new) = mechanical idiom rules (+ per-task interface
                             re-wrapping supplied by the caller).
    """

    tool_name = "SystemVerilog"
    old_tool_name = "Verilog"
    old_extension = ".v"
    new_extension = ".sv"

    # ------------------------------------------------------------------
    # old_to_new : Verilog (agent) -> SystemVerilog (human)
    # ------------------------------------------------------------------

    def old_to_new(self, content: str, filepath: str = "") -> TranslationResult:
        """Upgrade an agent's Verilog view into the SystemVerilog artifact.

        Projection-only startup guards are removed only when their complete
        generated shape is intact. The ``_sv2v_N`` namespace is escaped while
        projecting user identifiers; both Rosetta temporary-name prefixes
        are reserved and edited generated guards fail closed.
        """
        # Refused projection artifacts and malformed pass-through blocks must
        # reach the caller as run failures, not as empty successful deliveries.
        content = _strip_generated_sv2v_temps(content)
        content, blocks = _extract_passthrough(content)
        out = _upgrade_code_only(content)
        out = _restore_user_sv2v_temps(out)
        if blocks:
            blocks = [_restore_user_sv2v_temps(block) for block in blocks]
            out = _splice_passthrough(out, blocks)
        handled = [
            ("always_ff", len(re.findall(r"\balways_ff\b", out))),
            ("always_comb", len(re.findall(r"\balways_comb\b", out))),
            ("logic", len(re.findall(r"\blogic\b", out))),
        ]
        return TranslationResult.ok(
            out,
            engine="rules/verilog2sv",
            passthrough=len(blocks),
            upgraded=handled,
        )

    # ------------------------------------------------------------------
    # new_to_old : SystemVerilog (human) -> Verilog (agent shadow) via sv2v
    # ------------------------------------------------------------------

    _FALLBACK_PROJECT_RULES = [
        # always_ff @(posedge clk) -> always @(posedge clk)
        (re.compile(r"\balways_ff\s+@\s*\(\s*(posedge|negedge)\s+"), r"always @(\1 "),
        # always_comb -> always @*
        (re.compile(r"\balways_comb\b"), "always @*"),
        # logic -> reg (lenient; shadow is not standalone-compiled)
        (re.compile(r"\blogic\b"), "reg"),
    ]

    def new_to_old(self, content: str, filepath: str = "") -> TranslationResult:
        """Project SV -> Verilog with the sv2v plugin (reused binary).

        sv2v faithfully lowers the SV idioms. When the source is an
        interface-port module with no flat top, sv2v intentionally emits
        nothing (it cannot flatten an interface without an instantiation
        context); this adapter refuses an empty projection.

        sv2v-generated ``_sv2v_N`` startup guards are tagged so they can be
        removed from the agent's returned view before the next projection.
        User-authored identifiers in that tool namespace are temporarily
        renamed and restored on delivery. Identifiers beginning with
        ``__ROSETTA_SV2V_GEN_`` or ``__ROSETTA_USER_SV2V_`` are reserved.
        """
        try:
            prepared = _prepare_sv2v_source(content)
        except ConversionError as exc:
            return TranslationResult.fail([str(exc)])
        if not SV2V_BIN.exists():
            return TranslationResult.fail([f"sv2v binary not found at {SV2V_BIN}"])

        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "projection.sv"
            src.write_text(prepared, encoding="utf-8")
            try:
                r = subprocess.run(
                    [str(SV2V_BIN), str(src)],
                    capture_output=True, text=True, timeout=30,
                    encoding="utf-8", errors="replace",
                )
            except subprocess.TimeoutExpired:
                return TranslationResult.fail(["sv2v projection timed out"])
            except Exception as e:  # noqa: BLE001
                return TranslationResult.fail([f"sv2v exception: {e}"])

        out = r.stdout.strip()
        if r.returncode != 0:
            return TranslationResult.fail(
                [f"sv2v error: {(r.stderr or r.stdout)[:300]}"])
        if not out:
            return TranslationResult.fail([
                "sv2v produced an empty projection; interface-only modules need an explicit flattening schema"
            ])
        try:
            out = _tag_generated_sv2v_temps(prepared, out)
        except ConversionError as exc:
            return TranslationResult.fail([str(exc)])
        return TranslationResult.ok(out, engine="sv2v", projected=True)


if __name__ == "__main__":
    # quick self-test: sv2v lowers the mechanical idioms; upgrade lifts them.
    SV_MOD = """\
module counter (
    input logic clk,
    input logic rst,
    output logic [7:0] count
);
    always_ff @(posedge clk) begin
        if (rst) count <= 8'd0;
        else count <= count + 1;
    end
    always_comb begin
        ;
    end
endmodule
"""
    a = EdaVerilogAdapter()
    proj = a.new_to_old(SV_MOD, filepath="counter.sv")
    assert proj.success and proj.content.strip(), proj.errors or proj.warnings
    assert "always @(posedge clk)" in proj.content, proj.content
    assert "always @(*)" in proj.content, proj.content
    assert "output reg [7:0] count" in proj.content, proj.content
    assert proj.metadata.get("engine") == "sv2v", proj.metadata

    up = a.old_to_new(proj.content, filepath="counter.v")
    assert up.success, "old_to_new failed"
    assert "always_ff @(posedge clk)" in up.content, up.content
    assert "always_comb" in up.content, up.content
    assert "output logic [7:0] count" in up.content, up.content

    print("== project (.sv -> .v) via sv2v ==")
    print(proj.content)
    print("== upgrade (.v -> .sv) via rules ==")
    print(up.content)
    print("OK: sv2v projection + rules upgrade pass")
