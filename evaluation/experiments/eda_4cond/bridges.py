"""Compat-layer bridges for the EDA experiment.

Re-uses the rule-based EdaVerilogAdapter from src/compat_layer/adapters/eda.py
(mechanical Verilog<->SV idioms) and adds the one task-specific rule the
adapter intentionally leaves open: re-wrapping a correct FLAT design back into
the canonical ``interface`` signature on interface tasks (D condition).

  * upgrade_deliverable(v_text, task) -> .sv text of the compat layer's DELIVERED
    artifact (written to module_delivered.sv by deliver.py at delivery time)
      -- non-interface tasks: mechanical upgrade only.
      -- interface tasks:   wrap flat ports into the task's interface, prefix
        body references with the interface handle, then mechanical upgrade.
  * project_deliverable(sv_text) -> .v text for the flat behavioural oracle.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from compat_layer.adapters.eda import EdaVerilogAdapter  # noqa: E402

_ADAPTER = EdaVerilogAdapter()


_TYPEDEF_ENUM = re.compile(
    r"typedef\s+enum\s+(\w+)(\s*\[[^\]]*\])?\s*\{(?P<body>.*?)\}\s*(?P<name>[A-Za-z_]\w*)\s*;",
    re.S)


def _project_typedef_enums(out: str) -> str:
    """Project `typedef enum` into plain-Verilog parameters.

    `typedef enum logic [1:0] { A = 2'd0, ... } state_t;` + `state_t s;` is
    SystemVerilog; the flat behavioral oracle (iverilog, Verilog-2001) cannot
    parse it. Emit a `parameter` per enumerator (so the case labels still
    resolve) and lower the enum-typed signals to `reg <width>`.
    """
    def _width_of(m):
        rng = m.group(2)
        return rng if rng else "[0:0]"

    for m in _TYPEDEF_ENUM.finditer(out):
        name = m.group("name")
        width = _width_of(m)
        members = []
        for j, mem in enumerate(re.findall(r"\b([A-Za-z_]\w*)\s*(?:=\s*([^,}\n]+))?", m.group("body"))):
            val = (mem[1] if mem[1] else f"{j}'d{j}").strip()
            members.append(f"parameter {width} {mem[0]} = {val};")
        decl = "\n".join(members)
        # lower enum-typed signals to reg of the enum width
        text = out[:m.start()] + decl + "\n" + out[m.end():]
        text = re.sub(rf"\b{name}\s+([A-Za-z_]\w*(?:\s*,\s*[A-Za-z_]\w*)*)\s*;",
                      rf"reg {width} \1;", text)
        out = text
    return out


def project_deliverable(sv_text: str) -> str:
    # sv2v-first: the plugin lowers SV idioms to clean Verilog-2001
    # (always_ff -> always, always_comb -> always @*, logic -> reg/wire,
    #  typedef enum -> reg + case literals, assign-driven outputs -> wire,
    #  genvar -> Verilog generate) with no post-fixes needed.
    r = _ADAPTER.new_to_old(sv_text, filepath="deliverable.sv")
    if r.success and r.content.strip() and r.metadata.get("engine") == "sv2v":
        return r.content
    # Fallback: an interface-port module with no flat top — sv2v emits
    # nothing, so flatten per the mechanical rules + the fixes the flat
    # behavioural oracle (iverilog, Verilog-2001) needs.
    out = sv_text
    out = re.sub(r"\bint\b", "integer", out)
    out = _project_typedef_enums(out)
    # The mechanical logic->reg pass also turns assign-driven outputs into
    # `output reg`, which Verilog rejects (a reg cannot be driven by a
    # continuous assign). Assign-driven outputs must stay wires. The LHS may
    # be a simple identifier or a concatenation ({cout, sum} = ...).
    assign_lhs = set()
    for m in re.finditer(r"\bassign\s+(?:\{[^{}]*\}|[A-Za-z_]\w*)", out):
        lhs = m.group(0).split(None, 1)[-1]
        if lhs.startswith("{"):
            assign_lhs.update(n for n in re.findall(r"[A-Za-z_]\w*", lhs[1:-1]))
        else:
            assign_lhs.add(lhs)
    if assign_lhs:
        out = re.sub(
            r"\boutput\s+reg\s+(\[[^\]]*\]\s+)?([A-Za-z_]\w*)",
            lambda m: f"output wire {m.group(1) or ''}{m.group(2)}"
                      if m.group(2) in assign_lhs else m.group(0),
            out)
    return out


def upgrade_deliverable(v_text: str, task: dict) -> str:
    meta = task.get("interface")
    if meta is not None:
        v_text = _wrap_interface(v_text, meta)
    r = _ADAPTER.old_to_new(v_text, filepath="deliverable.v")
    return r.content


def _wrap_interface(content: str, meta: dict) -> str:
    """Wrap a flat-port TopModule into the canonical interface port.

    ``meta`` = {sig, handle, src, flat_ports:[...]}, where ``sig`` is the
    declared port (e.g. "counter_if.dut b") and ``handle`` the instance name
    (``b``). Replaces the module header with ``module TopModule (<sig>);``,
    prepends the interface definition, and prefixes every body reference to
    the mapped flat signals with the interface handle.
    """
    header_re = re.compile(r"module\s+TopModule\s*\((?:[^;]*?)\)\s*;", re.S)
    m = header_re.search(content)
    if not m:
        return content  # header not recognizable -> leave for mechanical upgrade
    sig = meta["sig"]
    handle = meta["handle"]
    leftover = content[m.end():]
    # Non-ANSI port lists declare the ports inside the body (`input clk;`).
    # The interface's modport already declares them, and re-declaring as
    # `input b.clk;` is illegal SV, so drop the declaration block entirely;
    # only body USAGE should be prefixed with the interface handle.
    leftover = re.sub(r"(?m)^[ \t]*(?:input|output|inout)\b[^;\n]*;[^\n]*\n?", "", leftover)
    for name in meta["flat_ports"]:
        leftover = re.sub(rf"\b{name}\b", f"{handle}.{name}", leftover)
    return meta["src"] + content[: m.end()].replace(
        m.group(0), f"module TopModule ({sig});"
    ) + leftover