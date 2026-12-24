"""Compare direct converter outputs with Rosetta's delivered Typst artifacts.

Run from the repository root with the configured Tylax, Pandoc and Typst
executables. Reports and per-engine outputs go to a separate output directory.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from compat_layer.adapters.typst_pipeline import (  # noqa: E402
    PANDOC_BIN,
    TYLAX_BIN,
    TypstPipeline,
    _translate_pandoc_ast,
    _translate_pandoc_direct,
    _typst_compiles,
    latex_leaks,
)
from typst_daily_corpus import CASES  # noqa: E402


def raw_tylax(source: str) -> tuple[str, str]:
    if not TYLAX_BIN.exists():
        return "", "Tylax executable unavailable"
    args = [str(TYLAX_BIN), "--direction", "l2t"]
    if len(source) > 200 or "\\documentclass" in source:
        args.insert(1, "--full-document")
    try:
        p = subprocess.run(args, input=source, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=90)
    except Exception as exc:  # diagnostic must record a converter failure
        return "", f"{type(exc).__name__}: {exc}"
    if p.returncode:
        return "", (p.stderr or f"exit {p.returncode}").strip()[:1200]
    return p.stdout.strip(), ""


def digest(text: str) -> str | None:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16] if text else None


def inspect(engine: str, text: str, error: str = "", signals: tuple[str, ...] = ()) -> dict:
    if not text:
        return {"engine": engine, "produced": False, "compiles": False,
                "latex_leaks": [], "sha256_16": None, "error": error or "empty output"}
    try:
        compiles = bool(_typst_compiles(text))
        compile_error = ""
    except Exception as exc:
        compiles = False
        compile_error = f"{type(exc).__name__}: {exc}"
    normalize = lambda value: re.sub(r"\s+", " ", value.replace("\u00a0", " ")).casefold()
    visible = normalize(text)
    missing_signals = [signal for signal in signals if normalize(signal) not in visible]
    return {
        "engine": engine,
        "produced": True,
        "compiles": compiles,
        "latex_leaks": latex_leaks(text),
        "missing_text_signals": missing_signals,
        "sha256_16": digest(text),
        "error": error or compile_error,
        "chars": len(text),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=None,
                    help="report directory (default: %TEMP%/rosetta-typst-daily-corpus)")
    args = ap.parse_args()
    out = args.out or Path(os.environ.get("TEMP", os.environ.get("TMP", "."))) / "rosetta-typst-daily-corpus"
    out.mkdir(parents=True, exist_ok=True)
    outputs_dir = out / "outputs"
    outputs_dir.mkdir(exist_ok=True)
    results = []
    pair = TypstPipeline()

    for case in CASES:
        raw, raw_err = raw_tylax(case.source)
        ast = _translate_pandoc_ast(case.source)
        direct = _translate_pandoc_direct(case.source)
        try:
            delivered = pair.old_to_new(case.source, filepath=case.id)
            rosetta_text = delivered.content if delivered.success else ""
            ros_err = "; ".join(delivered.errors) if not delivered.success else (
                "success=True but returned empty content" if not rosetta_text else "")
            ros_meta = {**delivered.metadata, "success": delivered.success,
                        "warnings": delivered.warnings, "errors": delivered.errors}
        except Exception as exc:
            rosetta_text = ""
            ros_err = f"{type(exc).__name__}: {exc}"
            ros_meta = {}

        variants = {
            "tylax_raw": (raw, raw_err),
            "pandoc_ast": (ast, "" if ast else "no output"),
            "pandoc_direct": (direct, "" if direct else "no output"),
            "rosetta": (rosetta_text, ros_err),
        }
        row = {"id": case.id, "category": case.category, "expected": case.expected,
               "signals": list(case.signals), "structure_patterns": list(case.structures),
               "rosetta_metadata": ros_meta,
               "variants": {name: inspect(name, text, err, case.signals)
                            for name, (text, err) in variants.items()}}
        for name, (text, _) in variants.items():
            row["variants"][name]["missing_structures"] = (
                [pattern for pattern in case.structures
                 if not text or not re.search(pattern, text)]
            )
        ros = row["variants"]["rosetta"]
        if case.expected == "visible_refusal_or_passthrough":
            row["expected_handled"] = (
                (not ros["produced"] and bool(ros["error"]))
                or (ros["produced"] and ros["compiles"] and not ros["latex_leaks"]
                    and not ros.get("missing_structures") and not ros.get("missing_text_signals"))
            )
        else:
            row["expected_handled"] = (
                ros["produced"] and ros["compiles"] and not ros["latex_leaks"]
                and not ros.get("missing_structures") and not ros.get("missing_text_signals")
            )
        for name, (text, _) in variants.items():
            if text:
                (outputs_dir / f"{case.id}.{name}.typ").write_text(text + "\n", encoding="utf-8")
        results.append(row)
        states = []
        for name in variants:
            state = row["variants"][name]
            states.append(f"{name}={'-' if not state['produced'] else 'ok' if state['compiles'] and not state['latex_leaks'] else 'BAD'}")
        print(f"{case.id:24} " + "  ".join(states), flush=True)

    summary = {}
    for engine in ("tylax_raw", "pandoc_ast", "pandoc_direct", "rosetta"):
        rows = [r["variants"][engine] for r in results]
        translated = [
            (case, row) for case, row in zip(results, rows)
            if case["expected"] != "visible_refusal_or_passthrough"
        ]
        expected_refusals = [
            case for case in results
            if case["expected"] == "visible_refusal_or_passthrough"
        ]
        summary[engine] = {
            "produced": sum(x["produced"] for x in rows),
            "compiled": sum(x["compiles"] for x in rows),
            "compiled_without_latex_leaks": sum(x["compiles"] and not x["latex_leaks"] for x in rows),
            "signal_cases": sum(bool(c["signals"]) for c, _ in translated),
            "signals_preserved": sum(
                x["produced"] and not x.get("missing_text_signals")
                for c, x in translated if c["signals"]),
            "structure_cases": sum(bool(c["structure_patterns"]) for c, _ in translated),
            "structures_preserved": sum(
                x["produced"] and not x.get("missing_structures")
                for c, x in translated if c["structure_patterns"]),
            "cases_handled_as_expected": sum(
                c["expected_handled"] for c in results
            ) if engine == "rosetta" else None,
            "expected_refusals": len(expected_refusals) if engine == "rosetta" else None,
            "refusals_handled": sum(c["expected_handled"] for c in expected_refusals)
            if engine == "rosetta" else None,
            "missing_or_failed": [
                result["id"] for result, x in zip(results, rows)
                if not (result["expected_handled"] if engine == "rosetta" else
                        (x["produced"] and x["compiles"] and not x["latex_leaks"]))
            ],
        }
    payload = {
        "corpus_count": len(CASES),
        "converter_paths": {"tylax": str(TYLAX_BIN), "pandoc": str(PANDOC_BIN)},
        "summary": summary,
        "cases": results,
    }
    (out / "report.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = ["# LaTeX-to-Typst daily corpus", "", f"Cases: {len(CASES)}", "",
             "| Path | Produced | Compiles | Compiles without LaTeX leaks | Prose signal cases preserved | Structure cases preserved | Cases needing review |",
             "|---|---:|---:|---:|---:|---:|---|"]
    for engine, data in summary.items():
        lines.append(f"| {engine} | {data['produced']}/{len(CASES)} | {data['compiled']}/{len(CASES)} | {data['compiled_without_latex_leaks']}/{len(CASES)} | {data['signals_preserved']}/{data['signal_cases']} | {data['structures_preserved']}/{data['structure_cases']} | {', '.join(data['missing_or_failed']) or '—'} |")
    ros = summary["rosetta"]
    lines += ["", f"Rosetta expected outcomes: {ros['cases_handled_as_expected']}/{len(CASES)}; "
              f"expected refusals: {ros['refusals_handled']}/{ros['expected_refusals']}.",
              "Signal and structure preservation rates exclude cases expected to be refused.",
              "", "Per-case converter output is in `outputs/`; full diagnostics are in `report.json`.",
              "Compilation is a syntax check, not proof of semantic or visual equivalence."]
    (out / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\nReport: {out / 'README.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
