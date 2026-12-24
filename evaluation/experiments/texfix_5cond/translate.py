"""Compat post-processing for the 5-condition experiment.

For every compat_typst run, the agent has written document.tex (a completed
LaTeX document). This script translates it back to Typst (the deliverable the
human receives) via the compat layer's forward pipeline, writing document.typ
in the same workspace.

Usage:
  uv run python experiments/texfix_5cond/translate.py
"""
from __future__ import annotations
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT.parent / "src"))
sys.path.insert(0, str(HERE))

from compat_layer.adapters.typst_pipeline import TypstPipeline, ConversionError

RUNS = HERE / "runs"
COND = "compat_typst"


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", default="manifest.json")
    args = ap.parse_args()
    pipe = TypstPipeline(verbose=False)
    manifest = json.loads((HERE / args.manifest).read_text(encoding="utf-8"))
    runs = [m for m in manifest if m["condition"] == COND]
    t0 = time.time()
    done = 0
    refused = 0
    for m in runs:
        rdir = ROOT / m["dir"]
        tex = rdir / "document.tex"
        if (rdir / "document.typ").exists():
            raise FileExistsError("Use a fresh workspace to avoid scoring stale translations.")
        if not tex.exists():
            print(f"  skip {m['task']}/{m['rep']}: no document.tex")
            continue
        src = tex.read_text(encoding="utf-8")
        try:
            tr = pipe.old_to_new(src, filepath=str(tex))
        except ConversionError as e:
            # Refused pass-through (unterminated marker block, absorbed or
            # duplicated sentinel).  Deliver no .typ rather than a document
            # whose preserved new-tool code was silently dropped or moved;
            # evaluate.py then scores the run as a failure with the reason.
            print(f"  REFUSED {m['task']}/{m['rep']}: {e}")
            refused += 1
            continue
        engine = (tr.metadata.get("metadata") or {}).get("engine") or tr.metadata.get("engine")
        typ = rdir / "document.typ"
        typ.write_text(tr.content, encoding="utf-8")
        done += 1
        print(f"  {m['task']}/{m['rep']}: translated ({engine}) -> {typ.name}")
    wall = time.time() - t0
    print(f"\ntranslated {done} compat runs in {wall:.1f}s (0 LLM tokens)"
          + (f"; refused {refused}" if refused else ""))


if __name__ == "__main__":
    main()