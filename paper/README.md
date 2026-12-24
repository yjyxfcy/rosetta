# Paper source

[Read the paper (PDF)](rosetta.pdf)

Run these commands in this directory with a current TeX installation including acmart, biblatex, biblatex-acm, multirow and Biber.

```sh
pdflatex -interaction=nonstopmode -halt-on-error main.tex
biber main
pdflatex -interaction=nonstopmode -halt-on-error main.tex
pdflatex -interaction=nonstopmode -halt-on-error main.tex
```

The entry point is [main.tex](main.tex). Keep [references.bib](references.bib) and the five figure files in this directory when building.

| Figure | File |
|---|---|
| 1. Formula example | [LaTeX and Typst](latex_typst_formula_mismatch.pdf) |
| 2. Read/write loop | [Workflow](rosetta_read_write_workflow.pdf) |
| 3. Activity monitor | [Screenshot](rosetta_harness_activity_monitor.png) |
| 4. Gap closure | [Plot](gap_closure_by_tool_pair.pdf) |
| 5. Syntax restatement | [Plot](syntax_restating_reasoning_share.pdf) and [data](../replication_data/figure5_cells.csv) |

The source includes the revised abstract and introduction. The reported experiments concern the research system. See [reproduction](../reproduction/README.md) for version boundaries. All five figures are included beside the TeX source.
