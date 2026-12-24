#set page(paper: "a4")
#set heading(numbering: "1.")
#set math.equation(numbering: "(1)")

== Usage

 The entry point is invoked with `uv run experiment`, and the results

 are written by the `collect_scores` helper. Configuration lives in

 `config.yaml` alongside the sources.

 Both commands read the same configuration so the runs stay reproducible.