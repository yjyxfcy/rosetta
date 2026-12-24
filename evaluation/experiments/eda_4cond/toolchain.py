"""Native-Windows hardware toolchain bridge for EDA_4COND judging.

Wraps the oss-cad-suite Verilator and Icarus binaries with the correct runtime
environment, discovered empirically:

  * ``verilator_bin`` needs ``VERILATOR_ROOT`` pointing at the suite's share dir
    because the baked-in prefix ``/yosyshq`` does not exist after relocation.
  * ``iverilog.exe``/``vvp.exe`` need the suite's ``bin`` + ``lib`` (DLLs) on
    PATH, and ``vvp`` needs ``-M <lib/ivl>`` for its runtime modules.

All judgments go through two oracles, exactly as the design doc mandates:
  * STRUCTURE  : ``verilator_bin --lint-only`` (SV syntax + interface/port
                 elaboration; ./gate.sv attached as top for interface tasks).
  * BEHAVIOR   : ``iverilog -o x.vvp`` then ``vvp -M<moddir> x.vvp`` on a
                 plain-Verilog golden testbench whose DUT is the FLAT
                 projection of the delivered module. Exit code 0 + a
                 ``Mismatches: 0 in N samples`` line == behavioral pass.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

OCS = Path(os.environ["OCS"]) if os.environ.get("OCS") else None
VERILATOR_BIN = os.environ.get("VERILATOR_BIN") or shutil.which("verilator_bin") or "verilator_bin"
IVERILOG = os.environ.get("IVERILOG") or shutil.which("iverilog") or "iverilog"
VVP = os.environ.get("VVP") or shutil.which("vvp") or "vvp"
IVL_MOD_DIR = os.environ.get("IVL_MOD_DIR") or (OCS / "lib" / "ivl" if OCS else None)
VERILATOR_ROOT = os.environ.get("VERILATOR_ROOT") or (OCS / "share" / "verilator" if OCS else None)

MISMATCH_RE = re.compile(r"Mismatches:\s*(\d+)\s*in\s*(\d+)\s*samples")


def _env() -> dict:
    env = dict(os.environ)
    # Python has already checked this location is writable. Keep Icarus on the
    # same temp directory instead of forwarding an unusable system TEMP.
    temp_dir = tempfile.gettempdir()
    env.update({"TEMP": temp_dir, "TMP": temp_dir, "TMPDIR": temp_dir})
    if OCS:
        env["PATH"] = os.pathsep.join([str(OCS / "bin"), str(OCS / "lib"), env.get("PATH", "")])
    if VERILATOR_ROOT:
        env["VERILATOR_ROOT"] = str(VERILATOR_ROOT)
    return env


def verilator_lint(files, top=None, extra=("-Wno-lint", "-Wno-fatal")) -> tuple[bool, str]:
    """Lint .sv files under verilator_bin --lint-only. True == no errors."""
    cmd = [str(VERILATOR_BIN), "--lint-only", *extra]
    if top:
        cmd += ["--top-module", top]
    cmd += [str(f) for f in files]
    p = subprocess.run(cmd, capture_output=True, text=True, env=_env(), timeout=120)
    log = p.stdout + p.stderr
    return (p.returncode == 0, log)


def iverilog_compile(files, vvp_out) -> tuple[bool, str]:
    """iverilog compile a set of .v files into a vvp bytecode file."""
    cmd = [str(IVERILOG), "-o", str(vvp_out), *(str(f) for f in files)]
    p = subprocess.run(cmd, capture_output=True, text=True, env=_env(), timeout=120)
    return (p.returncode == 0, p.stdout + p.stderr)


def vvp_sim(vvp_file) -> tuple[bool, str, int | None, int | None]:
    """Run a vvp sim. Returns (ok_exit, log, mismatches, samples)."""
    cmd = [str(VVP)]
    if IVL_MOD_DIR:
        cmd += ["-M", str(IVL_MOD_DIR)]
    cmd.append(str(vvp_file))
    p = subprocess.run(cmd, capture_output=True, text=True, env=_env(), timeout=120)
    log = p.stdout + p.stderr
    m = MISMATCH_RE.search(log)
    mism = int(m.group(1)) if m else None
    samples = int(m.group(2)) if m else None
    ok = (p.returncode == 0) and mism == 0
    return ok, log, mism, samples


def behavior_verilog(sources, tb_flat) -> tuple[bool, str]:
    """Compile+sim a set of plain .v files against a flat golden testbench.
    True iff compiles AND Mismatches == 0."""
    with tempfile.TemporaryDirectory(dir=Path(tempfile.gettempdir())) as td:
        vvp = Path(td) / "sim.vvp"
        ok, clog = iverilog_compile([*sources, tb_flat], vvp)
        if not ok:
            return False, "COMPILE_FAIL\n" + clog
        rok, slog, mism, samples = vvp_sim(vvp)
        return (rok, f"SIM_EXIT={slog.strip()[:200]}\nMismatches:{mism}/{samples}")
