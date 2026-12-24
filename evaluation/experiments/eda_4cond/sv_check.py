"""Compile-check a module.sv for the sv_retry (E) condition loop.

The agent writes module.sv, then runs:
    uv run python experiments/eda_4cond/sv_check.py <module.sv>
from the run directory. Exits 0 and prints [OK] when verilator --lint-only
accepts the module; exits 1 and prints the first error otherwise.

If a file `lint_gate.sv` sits next to the module (interface tasks), the check
lints module.sv against it (top = tb) — the stripped interface gate that
reproduces the judge's compile verdict for interface tasks without handing the
agent the testbench oracle. Flat-port DUTs are rejected exactly as the judge
rejects them; a module that must connect through an interface is told so.

The check is compile-only (verilator lint), NOT semantic verification — the
retry loop guarantees the module *lints*, not that it behaves correctly.

Usage:
  uv run python experiments/eda_4cond/sv_check.py <file.sv>
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import toolchain as tc  # noqa: E402


def _first_error(log: str) -> str:
    """Return the first verilator %Error block (error line + context), bounded."""
    lines = log.splitlines()
    for i, ln in enumerate(lines):
        if "%Error" in ln:
            block = [ln]
            for nxt in lines[i + 1:]:
                if not nxt.strip():
                    break
                block.append(nxt)
                if len(block) >= 5:
                    break
            return "\n".join(block)[:500]
    return log[:300]


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: sv_check.py <file.sv>", file=sys.stderr)
        return 2
    path = Path(sys.argv[1])
    if not path.exists():
        print(f"[ERROR] cannot read {path}", file=sys.stderr)
        return 2
    files = [path]
    top = None
    gate = path.parent / "lint_gate.sv"
    if gate.exists():
        files = [gate, path]
        top = "tb"
    ok, log = tc.verilator_lint(files, top=top)
    if ok:
        print(f"[OK] {path.name} passes verilator lint")
        return 0
    print(f"[LINT ERROR] {_first_error(log)}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
