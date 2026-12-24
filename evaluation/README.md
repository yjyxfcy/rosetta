**SQL data:** [Restore Spider](../reproduction/README.md#restore-spider) before setup. [Spider-derived data terms](../THIRD_PARTY_NOTICES.md#spider-10) apply.

# Evaluation Code

Start with [the reproduction guide](../reproduction/README.md). Run the builder and scoring examples below inside the generated replay workspace, with its src first on PYTHONPATH. The SQL smoke test generates synthetic answers. Use fresh workspaces for agent runs.

This directory contains the task definitions, setup/oracle scripts, and golden
fixtures for the four paper tool pairs. It intentionally excludes model
credentials, private transcripts, generated run directories, and archived
batches. Generate fresh local runs and score them; do not copy historical
answers into a new experiment.

Anonymized observations from the reported runs are separate from executable
fixtures under `replication_data/`; see its README for the schema and the two
historical intermediate fields that were not retained at run level.

The example catalog under `paper_benchmark/` is only an
input snapshot for interactive demonstrations. It is not the evaluator's task
registry and its `target` files are editable starting artifacts, not gold
answers. The canonical TN-requiring task sets are defined here:

| Paper task group | Canonical definition | Tasks | Conditions |
|---|---|---:|---|
| LaTeX/Typst with TN requirements | `texfix_5cond/cov_tasks.py` | 18 `cov_p*` | bare, guide, retry, skill, Rosetta |
| Verilog/SystemVerilog with TN requirements | `eda_4cond/cov_sv_tasks.py` | 17 `cov_*` | bare, guide, retry, skill, Rosetta |
| Bash/Nushell local modification with TN regions | `bash_nu_3cond/_completion_suite.py` | 18 `cpl_*` (9 inside, 9 outside TN) | bare, guide, retry, skill, Rosetta |

The `en_new_*` and `bn_new_*` identifiers in the older experiment modules are
different task sets. They are not aliases for the TN-requiring rows in the
paper and should not be substituted when reproducing those rows.

Run `python scripts/check_paper_tasksets.py` from the repository root to verify
that the release contains the canonical 18 Typst, 17 SV, and 18 Nushell TN
tasks without invoking external compilers or a model API.

Install the Rosetta package from the repository root first (see the root
README's `uv` setup). Then install the
external tools required for the pair you intend to evaluate:

- LaTeX/Typst: [`typst`](https://github.com/typst/typst/releases) and
  `xelatex`. The product adapter can fall back to Pandoc or its built-in
  converter when [Tylax (`t2l`)](https://github.com/scipenai/tylax) is absent,
  but reproducing the paper's LaTeX/Typst gates and measurements requires the
  Tylax backend; a fallback result is not equivalent. Set `ROSETTA_TYLAX`
  when `t2l` is not on `PATH`.
- Verilog/SystemVerilog: [`sv2v`](https://github.com/zachjs/sv2v/releases)
  for projection, plus the [OSS CAD Suite](https://github.com/YosysHQ/oss-cad-suite-build/releases)
  for `iverilog`, `vvp`, and `verilator_bin`. Set `ROSETTA_SV2V` if `sv2v` is
  not on `PATH`; set `OCS` to the extracted `oss-cad-suite` directory and add
  its `bin` and `lib` directories to `PATH`. The tested Windows build is the
  [2026-10-04 release](https://github.com/YosysHQ/oss-cad-suite-build/releases/tag/2026-10-04).
  The evaluator propagates Python's writable temporary directory to Icarus.
- PRQL/SQL: package dependency `prqlc` plus the included SQLite fixtures.
- Bash/Nushell: Bash and [`nu`](https://github.com/nushell/nushell/releases)
  available on `PATH`; optionally set `ROSETTA_NU`.

### Standard tasks

From the prepared replay directory run the two preparation scripts in the [reproduction guide](../reproduction/README.md). They select only the paper IDs and six conditions. Do not run an unfiltered setup over prepared workspaces. Some legacy modules also contain other conditions and can reset existing runs. Each model needs its own clean workspaces. See the same guide for model inputs, translation and scoring commands.

### TN-requiring task groups

The TN task builders first run an offline gate that checks the authored gold,
the conversion path, and the load-bearing target-native requirement. To inspect
and gate the exact paper task sets without invoking a model:

```sh
python evaluation/experiments/texfix_5cond/cov_build.py --gate-only
python evaluation/experiments/eda_4cond/cov_sv_build.py --gate-only
python evaluation/experiments/bash_nu_3cond/_completion_suite.py gate
```

On the tested Windows toolchain the gates return 18/18 Typst, 17/17 SV, and
18/18 Nushell. A nonzero exit code is a failure; do not dispatch model runs
until the relevant gate passes. These gates validate golds and toolchains,
not a fresh model's behavior or exact historical percentages.

To scaffold all five conditions and three repetitions:

```sh
python evaluation/experiments/texfix_5cond/cov_build.py --conds bare_typst,compat_typst,typst_guide,typst_retry,typst_skill --reps 1,2,3
python evaluation/experiments/eda_4cond/cov_sv_build.py --conds bare_sv,compat_sv,sv_guide,sv_retry,sv_skill --reps 1,2,3
python evaluation/experiments/bash_nu_3cond/_completion_suite.py scaffold nu_native,nu_compat,nu_guide,nu_retry,nu_skill 1,2,3
```

For the Bash/Nushell group, `plan` prints the 9 paired source materials and the
two requested-edit variants generated from each one. `control` confirms that
the unedited starting artifact fails while the deterministic target passes:

```sh
python evaluation/experiments/bash_nu_3cond/_completion_suite.py plan
python evaluation/experiments/bash_nu_3cond/_completion_suite.py control
```

After an agent has written the requested output files, run the corresponding
builder with the full condition list. Omitting the list on Typst or SV scores only bare and Rosetta. Run these commands inside the prepared replay directory after all agents have finished, in an isolated scoring environment.

```sh
python evaluation/experiments/texfix_5cond/cov_build.py --judge --conds bare_typst,compat_typst,typst_guide,typst_retry,typst_skill --reps 1,2,3 --out results_cov_all.json
python evaluation/experiments/eda_4cond/cov_sv_build.py --judge --conds bare_sv,compat_sv,sv_guide,sv_retry,sv_skill --reps 1,2,3 --out results_cov_sv_all.json
python evaluation/experiments/bash_nu_3cond/_completion_suite.py judge nu_native,nu_compat,nu_guide,nu_retry,nu_skill results_nu_all.json --reps 1,2,3
```

Check the output row counts per model (270 Typst, 255 SV and 270 Nushell) before computing rates. Preserve a separate output directory per model.

The builders keep supplemental manifests separate from the original
bare/Rosetta manifests so reruns cannot silently overwrite another condition.

Manifest paths generated by these setup scripts are relative to `evaluation/`.
If scoring externally generated artifacts, use the same schema and ensure each
manifest entry's `dir` points to the corresponding local run directory. Keep
generated `runs/`, manifests, and result files out of version control.

The task snapshot includes golden HDL/query/script fixtures and database or
document inputs needed by the oracles. Some fixtures may originate in
third-party datasets; their upstream redistribution terms must be checked
before a public release. The setup/oracle code is research infrastructure, not
a production-grade sandbox for arbitrary untrusted code.
