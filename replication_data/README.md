# Replication Data

This directory contains aggregate counts, figure data and anonymized TN run records. It does not contain prompts, model transcripts, credentials,
or generated artifacts.

`tn_requiring/tn_runs_{ds,qwen,glm}.json` contains 795 rows per model tag:

- 18 LaTeX/Typst tasks, 5 conditions, and 3 repetitions;
- 17 Verilog/SystemVerilog tasks, 5 conditions, and 3 repetitions; and
- 18 Bash/Nushell modification tasks, 5 conditions, and 3 repetitions.

Each row records the task, condition, repetition, available evaluator verdicts,
and token telemetry. Run `python scripts/summarize_tn_results.py` from the
repository root to recompute per-repetition means and sample standard
deviations for the fields preserved in the snapshot.

Some historical intermediate measurements are not recoverable from the compact
run records alone. The legacy Typst and SV bare/Rosetta result files did not
store the paper's final per-run TN-written verdict. An older Typst field named
`E` used a different criterion and is retained as `stored_e_flag`, not silently
relabelled. The Bash/Nushell judge also did not store the looser "marked block
changed" flag used for the reported 80/81 diagnostic. These fields are left
null rather than reconstructed from aggregate percentages. For a new study, retain the delivered files and compare the marked blocks
separately. The standard scorers do not reconstruct these missing flags.

## Figure 5

`figure5_cells.csv` contains the archived summary for four tool pairs, three
models and three conditions. The pair IDs are `texfix` (Typst), `eda`
(SystemVerilog), `sql` (PRQL) and `bash` (Nushell). The condition `compat`
denotes Rosetta. Here `n` counts available traces, `syntax_chars_per_run`
is the reported mean number of syntax characters per run and `share_pct`
is the reported percentage of reasoning characters devoted to syntax
restatement or checking. Percentages are rounded to one decimal place.
Two DeepSeek SQL traces and one DeepSeek shell trace are absent in the
Rosetta condition. The script uses the available aggregates without imputation.
