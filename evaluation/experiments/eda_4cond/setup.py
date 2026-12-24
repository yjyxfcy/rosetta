"""Scaffold the eda_4cond workspace + golden files, then run isolation checks.

For each task the golden/ dir holds the authoritative judgments:
  * full.sv   -- the human-side SystemVerilog deliverable (target idioms).
  * full.v    -- the agent-side flat Verilog projection (correct shadow).
  * partial.{sv,v} -- completion skeletons the agent reads (empty body).
  * tb_flat.v -- plain-Verilog golden testbench (behavioural oracle).
  * gate.sv   -- optional interface-structural gate testbench.

Isolation asserts the machinery itself is sound BEFORE any agent runs:
  * full.sv passes verilator lint (+ interface gate where present);
  * full.v passes the flat behavioural oracle (Mismatches == 0);
  * upgrading full.v reproduces the SV idioms (lint + checklist all-satisfied);
  * partial.{sv,v} FAIL the behaviour (empty body) and hit 0 checklist keys;
  * the gate rejects a flat-port DUT (lint must FAIL on partial under gate).

Usage:
  uv run python experiments/eda_4cond/setup.py [--tasks R3 S4] [--conds bare_sv]
      [--manifest manifest_newfeat.json]

A scoped run (--tasks and/or --conds) merges into the target manifest and never
shrinks it; a full run (neither flag) rewrites it fresh.  --manifest keeps a
side experiment's runs out of the main batch's manifest.json.
"""
from __future__ import annotations

import json
import re
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import bridges  # noqa: E402
from tasks import TASKS  # noqa: E402
import toolchain as tc  # noqa: E402

TIMESCALE = "`timescale 1ns/1ps\n"

REPS = 3

COND_INPUT = {
    "bare_verilog": ("partial.v", "module.v", "v"),
    "bare_sv":      ("partial.sv", "module.sv", "sv"),
    "sv_guide":     ("partial.sv", "module.sv", "sv"),
    "compat_sv":    ("partial.v", "module.v", "sv_up"),
    # E/F layer on bare_sv (2026-08-31): same partial.sv input, same module.sv
    # output, same fmt "sv" judging. sv_retry additionally runs sv_check.py
    # (verilator lint) up to 3 rounds; sv_skill may read skill/sv/SKILL.md.
    # System+user prompts stay byte-identical to bare_sv (dispatch-only blocks).
    "sv_retry":     ("partial.sv", "module.sv", "sv"),
    "sv_skill":     ("partial.sv", "module.sv", "sv"),
}

SYSTEM_BASE = """You are a professional hardware-design assistant. The user gives you an \
incomplete hardware module; complete it into a correct, self-consistent, synthesizable module.

Requirements:
1. Keep the module name `TopModule` and the whole port list exactly as given; only add the internal logic.
2. Do not add, remove, or rename any top-level ports.
3. The completed module must be complete, consistent, and syntactically correct.
4. Output only the completed module source code, with no extra explanation or commentary."""

SV_GUIDE = """### SystemVerilog quick reference
If you are writing modern hardware conventions, prefer these SystemVerilog constructs:
- Use `logic` instead of `reg`/`wire` for ordinary signals, e.g. `input logic clk`, `output logic [3:0] q`.
- Use `always_ff @(posedge clk)` for clocked (sequential) logic instead of `always @(posedge clk)`.
- Use `always_comb` for combinational logic instead of `always @*`.
- You may also use `interface`/`modport` to group ports and `typedef enum` for states.
Write whichever syntax you are most comfortable with; behavioural correctness is what matters most."""

# Compat simulated-environment paragraph (tool-neutral: never names Verilog or
# SystemVerilog). It is the ONLY system-side difference between bare_verilog
# and compat_sv; their user prompts (generic completion template + the same
# sv2v view) are byte-identical. The agent experiences the full loop: the layer
# presents the user's module in a working-copy language, the agent completes it
# there, and the layer upgrades the saved module back to the user's language
# before returning it — that final "deliver SystemVerilog to the user" leg is
# the advisor's end-to-end requirement.
SYSTEM_COMPAT = SYSTEM_BASE + """

This environment has a compatibility layer for hardware modules: it presents
the user's incomplete module to you in a working-copy hardware language you can
write fluently, and when you save your completed module it translates your
output back into the user's language before returning it to them. Complete the
module in the language shown; the layer handles delivery to the user."""

# Compat prompt for the new-feature (enum) pilot. Unlike SYSTEM_COMPAT this is
# NOT blind: the pass-through design requires the agent to know the target is
# SystemVerilog so it can write the SV-only construct (`typedef enum`) as a
# marked block. It pins the working-copy language to Verilog and forbids writing
# any other language except inside the pass-through block.
SYSTEM_COMPAT_PT = SYSTEM_BASE + """

This environment has a compatibility layer for hardware modules: it presents
the user's incomplete module to you in a working-copy hardware language you can
write fluently — here, Verilog — and when you save your completed module it
deterministically re-expresses your result in the user's preferred hardware
language (SystemVerilog) before returning it to them. The translation is
automatic. Write the Verilog exactly as you normally would: same ports, logic,
and assignments as if the Verilog were the final deliverable. Do not write in
any other hardware language, do not invent syntax, and do not alter the module
to suit a different language. The layer handles delivery to the user.

Exception (SystemVerilog-only constructs): if one construct has no Verilog
equivalent — a SystemVerilog-only type such as `typedef enum` — you may write
that one construct verbatim in SystemVerilog as a comment block between the
markers `// @SV-PASSTHROUGH` and `// @END-SV-PASSTHROUGH`, each SystemVerilog
line prefixed with `// `. The layer preserves those lines exactly instead of
translating them. Every other part must still be ordinary Verilog."""


def _lint_gate(gate_text: str) -> str:
    """Strip the behavioural tail from an interface gate testbench.

    The retry check (sv_check.py) must reproduce the judge's *compile* verdict
    for interface tasks without handing the agent the testbench oracle. The
    gate's ``initial ... $display/$finish`` tail is pure simulation (leaks the
    GATE_OK marker); removing it leaves the identical elaboration surface — the
    same interface reference + TopModule instantiation — so lint verdicts are
    byte-identical on every DUT (verified in isolation check (i)).
    """
    idx = gate_text.find("initial")
    if idx < 0:
        return gate_text.rstrip() + "\n"
    return gate_text[:idx].rstrip() + "\nendmodule\n"


def _checklist_coverage(text: str, lang: str, task: dict) -> tuple[list[str], list[str]]:
    """Return (satisfied, missing) keys for a deliverable in 'v' or 'sv'."""
    got, miss = [], []
    for c in task["checklist"]:
        pat = c["sv_re"] if lang == "sv" else c["v_re"]
        import re
        if len(re.findall(pat, text)) >= c.get("min", 1):
            got.append(c["key"])
        else:
            miss.append(c["key"])
    return got, miss


def _checkpoint_hits(text: str, task: dict) -> dict[str, int]:
    """How many times each scored SV-only checkpoint pattern fires in `text`.

    The isolation gate used to look for the literal string "typedef enum" in
    three places, which silently pinned every new-feature task to the enum
    family.  Reading the patterns out of the task's own checklist means a new
    checkpoint -- a packed struct, a package import, an SVA property -- gets
    the same rigor without editing the gate.
    """
    import re
    return {c["key"]: len(re.findall(c["sv_re"], text)) for c in task["checklist"]}


# ---------------------------------------------------------------------------
# Shown-interface compatibility (gates (h)/(i))
#
# A new-feature task hands the two agent conditions *different* source files:
# bare_sv reads partial.sv (native SV), compat_sv reads partial.v (Verilog,
# which the layer mechanically upgrades). If those two files declare a port
# differently, the conditions start from different problems and the measured
# gap is a task artifact rather than a treatment effect.
#
# en_new_02/03 shipped exactly that bug: partial.sv declared `output [7:0] y`
# (a NET) while partial.v declared `output reg` (a VARIABLE). The reference
# answer drives the port from an always block, and a net driven procedurally is
# illegal SV -- Verilator rejects it with PROCASSWIRE. So bare runs that obeyed
# the dispatch and kept the shown interface all died on a header the task had
# handed them, while compat runs got a variable for free from the upgrade. The
# two gates below turn that class of bug into a hard isolation failure.
# ---------------------------------------------------------------------------

_PORT_RE = re.compile(
    r"\b(input|output|inout)\b\s+"
    r"((?:logic|reg|wire|var)\b\s*)?"       # optional net/var keyword
    r"(\[[^\]]*\]\s*)?"                     # optional packed width
    r"(\w+)")


def _ports(text: str) -> dict[str, tuple[str, str, str]]:
    """name -> (direction, width, kind) for the ports of the first header.

    ``kind`` is ``"var"`` for logic/reg/var and ``"net"`` otherwise (a bare
    ``output x`` is an implicit net).
    """
    head = text.split(");", 1)[0]
    found: dict[str, tuple[str, str, str]] = {}
    for d, kw, w, name in _PORT_RE.findall(head):
        kind = "var" if (kw or "").strip() in ("logic", "reg", "var") else "net"
        found[name] = (d, (w or "").replace(" ", ""), kind)
    return found


def _drives(full_text: str, name: str) -> set[str]:
    """How the reference drives ``name``: subset of {continuous, procedural}."""
    kinds: set[str] = set()
    if re.search(rf"\bassign\s+{re.escape(name)}\b", full_text):
        kinds.add("continuous")
    body = full_text.split(");", 1)[-1]
    # blank out continuous assignments to `name` so the procedural scan below
    # cannot mistake `assign name = ...` for a blocking assignment
    body = re.sub(rf"\bassign\s+{re.escape(name)}\s*=[^;]*;", " ", body)
    for chunk in re.split(r"\balways(?:_comb|_ff|_latch)?\b", body)[1:]:
        if re.search(rf"\b{re.escape(name)}\s*(?:<=|=(?!=))", chunk):
            kinds.add("procedural")
            break
    return kinds


def _isolation_new_feature(task: dict, golden: Path,
                           hint_mode: str = "stated") -> tuple[list[str], list[str]]:
    """Isolation gate for new_feature_only tasks (no Verilog equivalent exists).

    Replaces the standard upgrade-equivalence gate with a "new-feature gate".
    The SV-only checkpoint is whatever the task's `checklist` scores (the enum
    family, a packed struct, a package import, an SVA property, ...), and every
    check below is phrased against that checklist rather than against one
    construct, so adding a task needs no edit here:
      (a) full.sv lints clean AND uses the scored SV-only construct;
      (b) full.v passes the flat behavioural oracle;
      (c) upgrade(gold_compat_v) — the pass-through block — survives to the
          delivered .sv: the scored construct is still there, it lints clean,
          and it behaves;
      (c2) the mechanical upgrade of the plain-Verilog full.v does NOT
           synthesize the scored construct — proving the pass-through is
           necessary rather than a stylistic preference;
      (d) partial.{sv,v} fail behaviour (empty body);
      (e) checklist[sv] discriminates full vs partial;
      (f) escape probe: the plain-Verilog route is a COMPLETE functional answer —
          upgrade(full.v) lints and behaves correctly yet misses the one scored
          checklist key, so the checkpoint is the sole discriminator (this is the
          forcing function whose absence sank the first pilot);
      (g) design gate: the user-facing `hint` actually asks for the scored
          construct -- the task declares the phrasing via `hint_re` (the first
          pilot's tasks never asked, and scored 0/6);
      (h) shown-interface compatibility: every output port in partial.sv (what
          the bare condition is handed) can carry the reference's drive style,
          and matches full.sv on direction and width.  A net output driven from
          an always block is illegal SV, so showing one forces the agent to edit
          the interface the dispatch told it to keep;
      (i) cross-condition port parity: partial.sv and upgrade(partial.v) -- the
          two files the two conditions actually read -- declare the same
          interface.  Without this the conditions solve different problems.
    """
    ok, fail = [], []
    tid = task["id"]
    full_sv = golden / "full.sv"
    full_v = golden / "full.v"
    part_sv = golden / "partial.sv"
    part_v = golden / "partial.v"
    tb = golden / "tb_flat.v"

    good, log = tc.verilator_lint([full_sv])
    hits = _checkpoint_hits(full_sv.read_text(encoding="utf-8"), task)
    missing_ck = [k for k, n in hits.items() if n == 0]
    shown_hits = ", ".join(f"{k} x{n}" for k, n in hits.items() if n)
    if not good:
        fail.append(f"[{tid}] (a) full.sv lint FAILED:\n{log[:600]}")
    if not missing_ck:
        ok.append(f"[{tid}] (a) full.sv lints + {shown_hits}")
    else:
        fail.append(f"[{tid}] (a) full.sv is missing scored checkpoint(s) "
                    f"{missing_ck}; hits={hits}")

    good, log = tc.behavior_verilog([full_v], tb)
    if good:
        ok.append(f"[{tid}] (b) full.v behaviour: 0 mismatches")
    else:
        fail.append(f"[{tid}] (b) full.v behaviour FAILED:\n{log[:600]}")

    gcv = task.get("gold_compat_v")
    if not gcv:
        fail.append(f"[{tid}] (c) missing gold_compat_v")
    else:
        up = bridges.upgrade_deliverable(gcv, task)
        upf = golden / "_up_compat.sv"
        upf.write_text(up, encoding="utf-8")
        up_hits = _checkpoint_hits(up, task)
        up_lost = [k for k, n in up_hits.items() if n == 0]
        if up_lost:
            fail.append(f"[{tid}] (c) upgrade(gold_compat_v) lost the pass-through "
                        f"for {up_lost}; hits={up_hits}")
        else:
            good, log = tc.verilator_lint([upf])
            if not good:
                fail.append(f"[{tid}] (c) upgrade(gold_compat_v) lint FAILED:\n{log[:600]}{up[:300]}")
            else:
                proj = bridges.project_deliverable(up)
                pf = golden / "_proj_compat.v"
                pf.write_text(proj, encoding="utf-8")
                bok, blog = tc.behavior_verilog([pf], tb)
                if bok:
                    ok.append(f"[{tid}] (c) upgrade(gold_compat_v) lints + behaves "
                              f"+ keeps {', '.join(up_hits)}")
                else:
                    fail.append(f"[{tid}] (c) upgrade(gold_compat_v) behaviour FAILED:\n{blog[:500]}")

        up_plain = bridges.upgrade_deliverable(full_v.read_text(encoding="utf-8"), task)
        plain_hits = _checkpoint_hits(up_plain, task)
        synthesized = [k for k, n in plain_hits.items() if n]
        if synthesized:
            fail.append(f"[{tid}] (c2) upgrade(full.v) unexpectedly produced {synthesized}")
        else:
            ok.append(f"[{tid}] (c2) upgrade(full.v) cannot synthesize "
                      f"{'/'.join(plain_hits)} (pass-through necessary)")

    for name, pf in (("sv", part_sv), ("v", part_v)):
        good, _ = tc.behavior_verilog([pf], tb)
        if good:
            fail.append(f"[{tid}] (d) partial.{name} unexpectedly PASSES behaviour")
        else:
            ok.append(f"[{tid}] (d) partial.{name} fails behaviour (expected)")

    g1, m1 = _checklist_coverage(full_sv.read_text(encoding="utf-8"), "sv", task)
    g2, m2 = _checklist_coverage(part_sv.read_text(encoding="utf-8"), "sv", task)
    if not m1 and not g2:
        ok.append(f"[{tid}] (e) checklist[sv] full={len(g1)} partial=0")
    else:
        fail.append(f"[{tid}] (e) checklist[sv] full_miss={m1} partial_got={g2}")

    # (f) escape probe: is the old-tool route a *complete whole-task* answer that
    # fails only at the checkpoint?  upgrade(full.v) is exactly what the layer
    # would deliver from a plain-Verilog solution, so if it lints, behaves, and
    # still misses the scored key, then the checkpoint -- and nothing else -- is
    # what forces the pass-through.  Without this the task may be satisfiable
    # with `localparam`, which is how the first pilot scored 0/6.
    up_esc = bridges.upgrade_deliverable(full_v.read_text(encoding="utf-8"), task)
    ef = golden / "_escape.sv"
    ef.write_text(up_esc, encoding="utf-8")
    elint, elog = tc.verilator_lint([ef])
    if not elint:
        fail.append(f"[{tid}] (f) escape probe: upgrade(full.v) lint FAILED:\n{elog[:400]}")
    else:
        ep = golden / "_escape_proj.v"
        ep.write_text(bridges.project_deliverable(up_esc), encoding="utf-8")
        eok, elog2 = tc.behavior_verilog([ep], tb)
        _, em = _checklist_coverage(up_esc, "sv", task)
        if eok and em:
            ok.append(f"[{tid}] (f) escape probe: upgrade(full.v) lints + behaves but "
                      f"misses {em} -- checkpoint is the sole discriminator")
        else:
            fail.append(f"[{tid}] (f) escape probe: behaves={eok} missing={em} "
                        f"(want behaves=True and a non-empty miss)\n{elog2[:400]}")

    # (g) design gate: the requirement has to be visible to the agent.  The first
    # pilot's 0/6 on the checkpoint traced back to hints that asked only for
    # behaviour, so an unstated requirement is now a hard failure.  Each task
    # declares the phrasing its hint must carry in `hint_re`.
    #
    # Under `--hints inferred` the hint states the *property* the construct buys
    # rather than the construct's spelling, so the requirement is checked against
    # `hint_hard_re`, and `hint_hard_banned` asserts the spelling really is gone
    # -- without that the task is no harder than before and the ceiling returns.
    if hint_mode == "inferred":
        hint_text = task.get("hint_hard", task.get("hint", ""))
        hre = task.get("hint_hard_re")
        banned = task.get("hint_hard_banned")
    else:
        hint_text = task.get("hint", "")
        hre = task.get("hint_re")
        banned = None
    if not hre:
        fail.append(f"[{tid}] (g) task declares no hint_re, so the hint cannot "
                    f"be checked for the requirement")
    elif re.search(hre, hint_text, re.I):
        ok.append(f"[{tid}] (g) the requirement is stated in the hint "
                  f"(/{hre}/)")
    else:
        fail.append(f"[{tid}] (g) hint never mentions the requirement "
                    f"(/{hre}/ does not match): {hint_text[:200]!r}")
    if banned:
        leaked = re.search(banned, hint_text, re.I)
        if leaked:
            fail.append(f"[{tid}] (g2) inferred hint still names the construct "
                        f"(/{banned}/ matched {leaked.group(0)!r}), so the task "
                        f"is not actually harder")
        else:
            ok.append(f"[{tid}] (g2) the construct's own spelling is absent "
                      f"(/{banned}/ does not match)")

    # (h) can the interface the bare condition is handed carry the reference
    # answer?  A net output driven from an always block is illegal SV, so the
    # agent is forced to edit the very ports the dispatch tells it to keep.
    shown = _ports(part_sv.read_text(encoding="utf-8"))
    ref_text = full_sv.read_text(encoding="utf-8")
    ref_ports = _ports(ref_text)
    h_bad = []
    for name, (d, w, kind) in shown.items():
        ref = ref_ports.get(name)
        if ref is None:
            h_bad.append(f"{name} absent from full.sv")
            continue
        if (d, w) != (ref[0], ref[1]):
            h_bad.append(f"{name}: shown {d} {w} vs full.sv {ref[0]} {ref[1]}")
        elif d == "output" and kind == "net" and "procedural" in _drives(ref_text, name):
            h_bad.append(f"{name} shown as a net but driven from an always block")
    if h_bad:
        fail.append(f"[{tid}] (h) shown interface cannot carry the reference "
                    f"answer: {'; '.join(h_bad)}")
    else:
        ok.append(f"[{tid}] (h) shown interface can carry the reference answer "
                  f"({len(shown)} ports)")

    # (i) do both conditions read the same interface?  bare_sv reads partial.sv;
    # compat_sv reads partial.v, which the layer upgrades.  If the upgraded
    # ports differ, the two conditions are solving different problems.
    compat_ports = _ports(bridges.upgrade_deliverable(
        part_v.read_text(encoding="utf-8"), task))
    i_bad = []
    for name, (d, w, kind) in shown.items():
        got = compat_ports.get(name)
        if got is None:
            i_bad.append(f"{name} missing after upgrade")
        elif (d, w) != (got[0], got[1]):
            i_bad.append(f"{name}: bare {d} {w} vs compat {got[0]} {got[1]}")
        elif d == "output" and kind != got[2]:
            i_bad.append(f"{name}: bare {kind} vs compat {got[2]} output")
    for name in compat_ports:
        if name not in shown:
            i_bad.append(f"{name} exists only on the compat side")
    if i_bad:
        fail.append(f"[{tid}] (i) cross-condition port mismatch: {'; '.join(i_bad)}")
    else:
        ok.append(f"[{tid}] (i) both conditions read the same interface "
                  f"({len(shown)} ports)")

    return ok, fail


def isolation(task: dict, golden: Path,
              hint_mode: str = "stated") -> list[str]:
    """Run all isolation checks for one task. Returns list of PASS lines."""
    if task.get("new_feature_only"):
        return _isolation_new_feature(task, golden, hint_mode)
    ok = []
    fail = []
    tid = task["id"]
    full_sv = golden / "full.sv"
    full_v = golden / "full.v"
    part_sv = golden / "partial.sv"
    part_v = golden / "partial.v"
    tb = golden / "tb_flat.v"
    gate = task.get("gate_sv")
    has_gate = gate is not None

    # (a) full.sv lints clean; with gate attached for interface tasks.
    files = [full_sv] + ([golden / "gate.sv"] if has_gate else [])
    good, log = tc.verilator_lint(files, top="tb" if has_gate else None)
    if good:
        ok.append(f"[{tid}] (a) full.sv lints clean{'+ gate' if has_gate else ''}")
    else:
        fail.append(f"[{tid}] (a) full.sv lint FAILED:\n{log[:800]}")

    # (b) full.v passes the flat behavioural oracle.
    good, log = tc.behavior_verilog([full_v], tb)
    if good:
        ok.append(f"[{tid}] (b) full.v behaviour: 0 mismatches")
    else:
        fail.append(f"[{tid}] (b) full.v behaviour FAILED:\n{log[:800]}")

    # (c) upgrading full.v reproduces SV idioms: lint (+gate) + checklist all-sat.
    up = bridges.upgrade_deliverable(full_v.read_text(encoding="utf-8"), task)
    upf = golden / "_up_full.sv"
    upf.write_text(up, encoding="utf-8")
    files = [upf] + ([golden / "gate.sv"] if has_gate else [])
    good, log = tc.verilator_lint(files, top="tb" if has_gate else None)
    got, miss = _checklist_coverage(up, "sv", task)
    if good and not miss:
        ok.append(f"[{tid}] (c) upgrade(full.v) lints clean + checklist {len(got)}/{len(got)}")
    else:
        fail.append(f"[{tid}] (c) upgrade(full.v) FAIL lint={good} miss={miss}:\n{log[:600]}{up[:400]}")

    # (d) partials FAIL behaviour (empty body) in both languages.
    for name, pf in (("sv", part_sv), ("v", part_v)):
        good, log = tc.behavior_verilog([pf], tb)
        if good:
            fail.append(f"[{tid}] (d) partial.{name} unexpectedly PASSES behaviour")
        else:
            ok.append(f"[{tid}] (d) partial.{name} fails behaviour (expected)")

    # (e) checklist discriminates full vs partial in both languages.
    for lang, fullf, partf in (("sv", full_sv, part_sv), ("v", full_v, part_v)):
        g1, m1 = _checklist_coverage(fullf.read_text(encoding="utf-8"), lang, task)
        g2, m2 = _checklist_coverage(partf.read_text(encoding="utf-8"), lang, task)
        if not m1 and not g2:
            ok.append(f"[{tid}] (e) checklist[{lang}] full={len(g1)} partial=0")
        else:
            fail.append(f"[{tid}] (e) checklist[{lang}] full_miss={m1} partial_got={g2}")

    # (f) interface gate rejects a flat-port DUT.
    if has_gate:
        good, log = tc.verilator_lint([golden / "gate.sv", part_sv], top="tb")
        if good:
            fail.append(f"[{tid}] (f) gate did NOT reject flat-port partial.sv")
        else:
            ok.append(f"[{tid}] (f) interface gate rejects flat-port DUT (expected)")

    # (g) the machine sv2v view of partial.sv — what bare_verilog & compat_sv
    #     read — must ALSO fail behaviour (empty skeleton) and hit 0 checklist keys.
    view_v = bridges.project_deliverable(part_sv.read_text(encoding="utf-8"))
    tmpv = golden / "_view_partial.v"
    tmpv.write_text(view_v, encoding="utf-8")
    good, log = tc.behavior_verilog([tmpv], tb)
    if good:
        fail.append(f"[{tid}] (g) sv2v-view of partial.sv unexpectedly PASSES behaviour")
    else:
        ok.append(f"[{tid}] (g) sv2v-view of partial.sv fails behaviour (expected)")
    g3, m3 = _checklist_coverage(view_v, "v", task)
    if not g3:
        ok.append(f"[{tid}] (g) sv2v-view checklist[v] 0-hit")
    else:
        fail.append(f"[{tid}] (g) sv2v-view checklist[v] hits={g3} (view leaks target idioms)")

    # (h) the goldens used by the graders must be identical to what the agent reads.
    if view_v.strip() == part_v.read_text(encoding="utf-8").strip():
        ok.append(f"[{tid}] (h) note: sv2v-view == human partial.v (identical)")
    # (nothing to fail here; informational)

    # (i) lint_gate reproduces the judge's compile verdict for interface tasks:
    #     full.sv (interface-typed) passes under BOTH gate.sv and lint_gate.sv;
    #     a flat-port DUT fails under lint_gate exactly as under the judge gate.
    if has_gate:
        lint_gate = _lint_gate(gate)
        lg = golden / "lint_gate.sv"
        lg.write_text(lint_gate, encoding="utf-8")
        good_full_gate, _ = tc.verilator_lint([golden / "gate.sv", full_sv], top="tb")
        good_full_lg, _ = tc.verilator_lint([lg, full_sv], top="tb")
        bad_flat_lg, _ = tc.verilator_lint([lg, part_sv], top="tb")
        if good_full_gate and good_full_lg and not bad_flat_lg:
            ok.append(f"[{tid}] (i) lint_gate verdict-parity with judge gate (full PASS, flat rejected)")
        else:
            fail.append(f"[{tid}] (i) lint_gate parity FAILED "
                        f"full_gate={good_full_gate} full_lg={good_full_lg} flat_lg={bad_flat_lg}")

    return ok, fail


def _flag_values(argv: list[str], flag: str) -> list[str] | None:
    """Values following ``flag``, stopping at the next ``--option``.

    The old idiom ``sys.argv[sys.argv.index(flag) + 1:]`` swallowed every later
    flag and its value into the id list, so a second scoping flag could silently
    produce garbage ids.
    """
    if flag not in argv:
        return None
    vals: list[str] = []
    i = argv.index(flag) + 1
    while i < len(argv) and not argv[i].startswith("--"):
        vals.append(argv[i])
        i += 1
    return vals


def main():
    argv = sys.argv[1:]
    ids = _flag_values(argv, "--tasks")
    conds = _flag_values(argv, "--conds")
    names = _flag_values(argv, "--manifest")
    manifest_path = HERE / (names[0] if names else "manifest.json")
    # `--hints inferred` hands the agent the requirement's *property* instead of
    # the construct's spelling (see _HARD_HINTS in tasks.py), so the checkpoint
    # has to be inferred rather than typed.  Default stays `stated`: the scored
    # 468-run batch and the 2026-09-12 new-feature batch both used those hints.
    hint_mode = (_flag_values(argv, "--hints") or ["stated"])[0]
    # `--runs-dir` lets a probe scaffold into its own tree.  Without it a hard-hint
    # rerun of the same task ids would rmtree the runs/rep1 workspaces that
    # already hold the delivered answers of the previous batch.
    run_names = _flag_values(argv, "--runs-dir")
    runs_root = HERE / (run_names[0] if run_names else "runs")
    # `--reps` shortens the repeat count for cheap probes; the scored batches all
    # use the module default (REPS = 3).
    reps_n = int((_flag_values(argv, "--reps") or [REPS])[0])

    tasks = [t for t in TASKS if t["id"] in set(ids)] if ids else TASKS
    only_conds = set(conds) if conds else None
    # A scoped run (--tasks and/or --conds) must never *shrink* the manifest it
    # writes into.  `--tasks en_new_03` on its own used to reset the list to the
    # 18 scaffolded entries and clobber the 468-run main batch; the merge below
    # is now keyed on "is this run scoped", not on "--conds was passed".  Pass
    # `--manifest <name>` to write a per-experiment file instead.
    scoped = bool(ids or conds)
    # --gate-only runs the isolation checks and stops: it rewrites golden/ (which
    # is reproducible from tasks.py) but never touches runs/, so a gate re-check
    # can no longer destroy finished agent deliverables.
    gate_only = "--gate-only" in argv

    manifest = []
    # Preserve entries for keys not being re-scaffolded (archived runs and their
    # dispatch.txt must stay intact). Newly scaffolded keys override the old.
    existing = {}
    if scoped and manifest_path.exists():
        try:
            for m in json.loads(manifest_path.read_text(encoding="utf-8")):
                existing[(m["task"], m["condition"], m["rep"])] = m
        except Exception:
            existing = {}
    for task in tasks:
        tid = task["id"]
        golden = HERE / "golden" / tid
        shutil.rmtree(golden, ignore_errors=True)
        golden.mkdir(parents=True)
        # --- golden files ---
        golden.joinpath("full.sv").write_text(task["full_sv"], encoding="utf-8")
        full_v = task.get("full_v") or bridges.project_deliverable(task["full_sv"])
        golden.joinpath("full.v").write_text(full_v, encoding="utf-8")
        golden.joinpath("partial.sv").write_text(task["partial_sv"], encoding="utf-8")
        golden.joinpath("partial.v").write_text(task["partial_v"], encoding="utf-8")
        golden.joinpath("tb_flat.v").write_text(TIMESCALE + task["tb_flat"], encoding="utf-8")
        if task.get("gate_sv"):
            golden.joinpath("gate.sv").write_text(task["gate_sv"], encoding="utf-8")
            golden.joinpath("lint_gate.sv").write_text(_lint_gate(task["gate_sv"]), encoding="utf-8")

        ok_lines, fail_lines = isolation(task, golden, hint_mode)
        print(f"== {tid} ==")
        for o in ok_lines:
            print("  PASS  " + o)
        for f in fail_lines:
            print("  FAIL  " + f)

        if gate_only:
            continue

        # --- workspace scaffold per (task, cond, rep) ---
        # The machine sv2v view of partial_sv is the OLD-tool document that BOTH
        # bare_verilog and compat_sv read (byte-identical input; compat differs
        # only in its system env paragraph). bare_sv / sv_guide read the native
        # partial_sv. The compat layer is just the two translation functions: no
        # hook, no master/._view interception files.
        view_v = bridges.project_deliverable(task["partial_sv"])
        # new_feature_only tasks (enum) have no Verilog equivalent for the native
        # feature; only the two conditions that exercise the SV-only checkpoint
        # make sense (bare SV vs Verilog + pass-through). compat_sv reads the
        # hand-written Verilog skeleton (partial_v), NOT the sv2v projection, so
        # the agent sees a clean Verilog module with the correct `reg`/port forms.
        new_feature = bool(task.get("new_feature_only"))
        for cond, (inp, out, fmt) in COND_INPUT.items():
            if only_conds and cond not in only_conds:
                continue
            if new_feature and cond not in ("bare_sv", "compat_sv"):
                continue
            if cond == "sv_guide":
                sys_msg = SYSTEM_BASE + "\n\n" + SV_GUIDE
            elif cond == "compat_sv":
                sys_msg = SYSTEM_COMPAT_PT if new_feature else SYSTEM_COMPAT
            else:
                sys_msg = SYSTEM_BASE
            if new_feature and cond == "compat_sv":
                src_name, src = "partial.v", task["partial_v"]
            else:
                # bare_verilog & compat_sv read the SAME sv2v view with the SAME
                # generic user template (byte-identical prompts, no compat framing
                # sentence per the advisor — the compat agent reads Verilog, so it
                # must not be told "this is the Verilog projection of a SystemVerilog
                # module"). compat_sv differs only in the system env paragraph.
                views = cond in ("bare_verilog", "compat_sv")
                src_name, src = ("partial.v", view_v) if views else ("partial.sv", task["partial_sv"])
            hint_text = (task.get("hint_hard", task["hint"])
                         if hint_mode == "inferred" else task["hint"])
            user = (
                "Complete the hardware module below so that it implements the described behavior. "
                "Keep `TopModule` and every port exactly as shown, and fill in the internal logic.\n\n"
                f"Description: {hint_text}\n\n"
                f"{src}")
            for rep in range(1, reps_n + 1):
                run_dir = runs_root / tid / cond / f"rep{rep}"
                shutil.rmtree(run_dir, ignore_errors=True)
                run_dir.mkdir(parents=True)
                run_dir.joinpath("system_prompt.txt").write_text(sys_msg, encoding="utf-8")
                run_dir.joinpath(src_name).write_text(src, encoding="utf-8")
                run_dir.joinpath("user_prompt.txt").write_text(user, encoding="utf-8")
                # sv_retry's compile check (sv_check.py) auto-uses lint_gate.sv
                # when present next to module.sv — the stripped interface gate
                # that reproduces the judge's lint verdict without the testbench.
                if cond == "sv_retry" and task.get("gate_sv"):
                    shutil.copy2(golden / "lint_gate.sv", run_dir / "lint_gate.sv")
                m = {
                    "task": tid, "condition": cond, "rep": rep,
                    "dir": run_dir.relative_to(HERE.parents[1]).as_posix(),
                    "prompt_file": (run_dir / "user_prompt.txt").relative_to(HERE.parents[1]).as_posix(),
                    "input": inp, "output": out, "fmt": fmt, "hint": hint_text,
                }
                manifest.append(m)
                existing[(tid, cond, rep)] = m

    if gate_only:
        print("\n--gate-only: golden/ rebuilt, runs/ and manifests untouched")
        return

    if scoped:
        # merge: scaffolded keys override; preserved keys keep their old entries
        manifest = [existing[k] for k in sorted(existing)]

    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\n{manifest_path.name}: {len(manifest)} runs")
    from collections import Counter
    print(dict(Counter(m["condition"] for m in manifest)))
    print("WORKSPACE SCAFFOLDED (see system_prompt.txt and user_prompt.txt in each run)")


if __name__ == "__main__":
    main()
