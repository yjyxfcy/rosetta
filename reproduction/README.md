# Reproduce the paper

Use a **full source checkout**. The wheel contains only the product. The latest runtime lives under `src/`; its GUI, MCP and Harness plugin are independent of the benchmark. No model credentials are needed for steps 1 and 2.

## 1. Recompute the archived statistics

From the repository root, use Python 3.11. These commands use only the standard library.

```sh
python scripts/check_catalog.py
python scripts/summarize_non_tn.py
python scripts/summarize_tn_results.py
python scripts/summarize_paper_costs.py
```

The catalog links 149 input examples (96 standard and 53 target-native tasks). A target file can be a starting point, never an answer key. Task definitions and checks live in [evaluation](../evaluation/README.md).

The 72 standard-task cells in [non_tn_counts.csv](../replication_data/non_tn_counts.csv) contain counts for four pairs, three models and six conditions. Average the twelve pass rates per condition with equal weights. Expect Familiar 89.2%, Bare 47.8% and Rosetta 86.8%. Pooled run rates differ because task counts differ. These counts cannot recover repetition SDs, individual traces or token distributions.

The three [TN files](../replication_data/README.md) contain 2,385 observations (53 tasks × 5 conditions × 3 repetitions × 3 models). The summary calculates means and sample SDs across repetitions for available outcomes. Missing historical diagnostic flags are unknown. Do not infer them from other columns. The anonymous observations exclude conversations and generated files. Generating new outputs requires your own model runner. These scripts do not reproduce every analysis in the paper.

The cost summary reads the 36 archived Figure 5 percentages and the rounded token means in the four non-TN tables in `paper/main.tex`. It recomputes comparisons from those aggregates. It cannot independently verify the original trace classifications or per-run token accounting. See [data definitions](../replication_data/README.md#figure-5). 

## Restore Spider

The Git repository omits SQLite files. For SQL fixtures and the combined gate command, download the **Spider Dataset** ZIP from [Spider 1.0, Getting Started](https://yale-lily.github.io/spider) and keep it outside the checkout. From the repository root, provide the path to your local archive. For example, if it is in the parent directory:

```sh
python scripts/restore_spider.py ../spider.zip
```

This standard-library command reads only nine train/dev databases, verifies their sizes and SHA-256 hashes and restores 9 evaluator files and 25 interactive copies. No test split is used. The original ZIP and its notices should be retained. Do not commit the local copies. If the upstream version differs, the command stops rather than accepting a different benchmark. Run this step before creating a replay workspace. See [data terms](../THIRD_PARTY_NOTICES.md#spider-10).

## 2. Validate the fixtures without a model

Tested on Windows with PowerShell and Python 3.11. Install [uv](https://docs.astral.sh/uv/) and the external [toolchains](../evaluation/README.md). Include [Pandoc](https://github.com/jgm/pandoc/releases), Tylax, Typst, XeLaTeX, sv2v, Nushell and Git Bash on PATH. Set OCS to your extracted OSS CAD Suite directory and add its bin and lib folders to PATH. Use a writable temporary directory. Some tool wrappers expect Windows executables.

```powershell
uv sync --python 3.11 --locked --no-editable
.\.venv\Scripts\Activate.ps1
$env:PYTHONUTF8 = "1"
Get-Command t2l,pandoc,typst,xelatex,sv2v,nu,bash
python scripts/prepare_replay.py --gates
```

The launcher creates a new `.replay/frozen` directory and refuses to replace it. Use a fresh checkout for another attempt. Expect SQL 18/18 on a single gold-backed task, then Typst 18, SV 17 and Nushell 18 TN gate passes. SQL smoke answers stay in temporary storage. Gates test authored fixtures, rejection checks and scoring infrastructure. They do not measure agent quality.

The research profile in `frozen/src` uses the archived replication adapters from revision e00d506 with the research Typst pipeline restored and executable discovery adapted to PATH. Its historical license is included separately. This is a reconstruction, not a byte-identical submission snapshot. The current runtime has stricter refusals and changed translation behavior. On the tested Windows toolchain, `python scripts/prepare_replay.py --backend current --gates` now runs to completion on a clean copy (SQL smoke 18/18; Typst 18/18; SV 17/17; Nushell 18/18). Both Typst outline cases compile directly on the tested toolchain. See [validation](VALIDATION.md). These gate passes do not make the current and research profiles interchangeable. Keep results separate. The research profile never overwrites the installed package.

## 3. Generate fresh outputs

After step 2, in the same activated shell:

```powershell
Set-Location .replay/frozen
$env:PYTHONPATH = (Resolve-Path src).Path
python scripts/prepare_typst_inputs.py
python scripts/prepare_other_inputs.py
```

The first script uses preserved input fixtures. The second builds SQL, shell and HDL tasks. Together they target 1,728 workspaces per model (96 × 6 × 3). For TN tasks use the five-condition scaffold commands in [evaluation](../evaluation/README.md) from this same replay directory. Each model needs a fresh copy. Do not mix supplementary tasks or earlier extra conditions with the paper sets.

Use an external agent runner for each task, condition and repetition. Use the generated system and user prompts or dispatch file. Expose only that run directory. Never expose sibling answers, golds, the scorer or previous chats. Restrict tools according to the condition. Record the model version, token accounting, selected output, errors and toolchain versions. A missing output is a failed run. Check manifest coverage before reporting rates. Do not run untrusted model-generated code on your host. Score in a disposable sandbox without credentials or network access.

For standard tasks, write the output filename specified by the manifest or task prompt. Typst Familiar and Rosetta produce document.tex; native conditions produce document.typ. Convert the Rosetta files once, then score:

```sh
python evaluation/experiments/texfix_5cond/translate.py
python evaluation/experiments/texfix_5cond/evaluate.py
python evaluation/experiments/sql_prql_3cond/evaluate.py --manifest manifest.json
python evaluation/experiments/bash_nu_3cond/evaluate.py --manifest manifest.json
python evaluation/experiments/eda_4cond/evaluate.py --manifest manifest.json
```

See the TN judge commands in the evaluation guide. Keep all generated files under the ignored replay folder. Never publish logs, model conversations or credentials.

See [validation details and version differences](VALIDATION.md).
