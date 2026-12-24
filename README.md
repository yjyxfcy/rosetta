# Rosetta compatibility layer

**Use the current software:** [Quick start](QUICKSTART.md) · [Harness plugin](integrations/deepseek_harness/README.md)

**Reproduce the research:** [Step-by-step instructions](reproduction/README.md) · [Paper PDF](paper/rosetta.pdf) · [Paper source and figures](paper/) · [Archived data](replication_data/README.md) · [149 task inputs](paper_benchmark/catalog.json) · [Scoring](evaluation/README.md)

For SQL evaluation only, [restore the nine Spider databases](reproduction/README.md#restore-spider) from the official archive. [Spider-derived task data](THIRD_PARTY_NOTICES.md#spider-10) are licensed under CC BY-SA 4.0. No database download is needed to use Rosetta or recalculate the archived statistics.

Use a full source checkout for replication. The default installation uses the latest product code. The paper replay has a separate adapter snapshot and never replaces the installed package.

Rosetta lets a DeepSeek Harness agent edit a target file through a familiar
representation. For example, it can work with a Typst document through a
LaTeX view; you review the translated Typst preview before writing the file.
Rosetta Studio can display the editing steps and views.

| Your file | Agent view | External tool |
|---|---|---|
| Typst (`.typ`) | LaTeX | Tylax `t2l`, Pandoc; Typst for validation |
| SystemVerilog (`.sv`) | Verilog | `sv2v` |
| PRQL (`.prql`) | SQL | Installed with the Python package |
| Nushell (`.nu`) | Bash | Nushell for validation; experimental subset |

## Install for DeepSeek Harness (Windows)

For the installation below, use Windows, Git, Python 3.10+, DeepSeek Harness, and Node.js with `pnpm` on
`PATH`. [uv](https://docs.astral.sh/uv/getting-started/installation/) is
recommended for the Python install. External converters are needed only for the
file types you plan to edit; see [Downloads and
configuration](QUICKSTART.md#install-converters).

Copy the repository clone URL from its GitHub page. Close DeepSeek Harness,
open PowerShell in the project directory you want Rosetta to manage, and run:

```powershell
$RepositoryUrl = '<repository-clone-url>' # replace with the URL from the repository page
$RepositoryDir = Join-Path $env:LOCALAPPDATA 'Rosetta\Source'
$ProjectDir = (Get-Location).Path
New-Item -ItemType Directory -Force (Split-Path $RepositoryDir) | Out-Null
git clone $RepositoryUrl $RepositoryDir
& (Join-Path $RepositoryDir 'install.ps1') -Workspace $ProjectDir
```

The source checkout stays in your user-level tools directory, outside the
project being managed. If the source directory already exists, skip `git clone`
and use the update commands below. For later updates, run these from the project
directory in a new PowerShell window:

```powershell
$RepositoryDir = Join-Path $env:LOCALAPPDATA 'Rosetta\Source'
$ProjectDir = (Get-Location).Path
git -C $RepositoryDir pull
& (Join-Path $RepositoryDir 'install.ps1') -Workspace $ProjectDir
```

The installer creates a dedicated Python environment under `%LOCALAPPDATA%\Rosetta\Harness`, writes the
stable `plugin-current` bundle, registers it in the active DeepSeek Harness
desktop profile, and updates the profile lockfile. It backs up the profile's
`package.json` and `pnpm-lock.yaml` under
`.plugin-manager\rosetta-install-backup-*` before changing them. It never
restarts Harness for you: after it finishes, restart Harness, open a chat in the
configured project, and ask the agent to run `ros_doctor`.

If the repository is private, authenticate Git before cloning. You can inspect
the cloned code before running the installer.

`install.ps1` accepts `-Workspace` (one or more project roots), the converter
path options documented in [the setup guide](QUICKSTART.md#set-up-on-windows),
`-SkipPackageInstall`, and `-NoProfileInstall` if you prefer to register the
printed bundle with the in-app plugin manager yourself. Re-run it after updating
the repository; it reuses the Python environment and refreshes `plugin-current`
in place.

## Make your first edit

Create or choose a file inside the configured project. In a Harness chat, ask:

> Use Rosetta to change the heading in `docs/report.typ`, preserve its Typst-only content, and show me a preview. Do not deliver until I confirm.

Open the Rosetta status panel below the chat to inspect the familiar view and
target preview. **Preview does not write the file.** Click **Deliver**, review
the diff, and click **Confirm delivery** to save. Click **Release** when you
are finished. See [the quick start](QUICKSTART.md#edit-a-file) for details and
how to open the Studio activity window.

## Other installation options

For the standalone Python package, create and activate a virtual environment,
then run `uv pip install .` from the repository root (or `python -m pip install .`).
The GUI also requires Tkinter. For its MCP and Python API entry points, see below.
The wheel contains the runtime. Use the full repository for replication. The repository also includes the paper, benchmark and evaluation code.

## Connect an agent

Start the stdio MCP server from an MCP-capable host with `rosetta-mcp
--workspace .`. Its tools list supported pairs,
open or create target artifacts, expose the familiar agent view, accept edits,
preview a target-format delivery, and commit it atomically. The agent must
call the MCP tools explicitly; this is not a transparent filesystem mount.
The server cannot intercept a host's ordinary file reads or writes. Existing
pass-through blocks in an opened view must remain unchanged. A commit requires
a preview of the current view; editing the view invalidates that preview.
Blank edits and empty deliveries are refused. New sessions may start empty,
but the agent must write content before previewing or committing them.
Delivery that is known to fail the target compiler is refused before commit.
Pending views are held in the MCP server process and do not survive its restart.
The configured workspace is the read/write boundary. Set
`ROSETTA_EVENTS_DB` to a shared SQLite path to show MCP steps in the GUI.
By default, events are stored under `~/.rosetta/events.sqlite3`.

For a stdio MCP host, set the command to `rosetta-mcp` and arguments to
`["--workspace", "."]`. Launch the host with the virtual environment
activated so it can find the installed command. `.` resolves against the host's
working directory, so start the host in the intended project. The workspace may be any directory you choose; it
does not need to contain the Rosetta source tree.
Some MCP hosts pass a restricted environment to their server subprocesses.
When using `ROSETTA_SV2V`, `ROSETTA_TYLAX`, or `ROSETTA_PANDOC`, configure
those variables in the MCP server's environment explicitly.

Rosetta performs projection and delivery locally with its adapters and the
configured converter executables; it does not send artifact contents to an
LLM for translation. When Rosetta is used through an online agent host, that
host's own handling of prompts and tool results still applies. Local session
and activity records may contain artifact text. The DSH plugin stores them in
`<workspace>/.rosetta/`; MCP activity defaults to `~/.rosetta/events.sqlite3`.

Launch the optional GUI with `rosetta-studio`. Its Examples menu contains
four small demos. Open any supported target file to use your own artifact.
The GUI's Agent activity window reads the shared event database. It can show
both MCP and DeepSeek Harness plugin sessions when each uses that workspace's
database.

The adapter API can also be used without MCP or the GUI:

```python
from rosetta_studio.core import available_pairs

pair = available_pairs()["PRQL / SQL"]
projection = pair.project("from employees\nselect name\n")
if projection.success:
    delivery = pair.deliver(projection.content)
```

For batch work, the optional `FileProjector` API maintains a separate shadow
directory. Failed projections are omitted rather than copied under the familiar
extension. `setup(force=True)` refreshes managed files but does not delete the
shadow directory; it can overwrite agent-edited projections and mirrored
dependencies, so save those edits first. Unmanaged files in the shadow directory
are preserved. Symlinked source files are omitted, and sync operations reject
paths that resolve outside their configured workspace or shadow directory.

For LaTeX/Typst project trees, use the explicit project conversion API rather
than passing a multi-file entrypoint to the single-file adapter:
`compat_layer.latex_project.convert_latex_project()` and
`convert_typst_project()` resolve static include graphs, copy supported local
assets, compile the staged project, and return an all-or-nothing file map.
`write_project()` materializes a successful map into a new directory without
overwriting an existing destination. The supported graph syntax, bibliography
behavior, validation rules, and current limits are documented in
[`docs/multi-file-projects.md`](docs/multi-file-projects.md). Rosetta Studio and
the DeepSeek Harness plugin also expose project sessions for all four target
pairs: LaTeX/Typst uses its static include-graph converter; the other pairs
stage matching source files under the selected file's directory individually
and carry other files through unchanged. Project sessions provide familiar-view
editing, whole-project preview, and confirmed delivery. They do not resolve
cross-file SV symbols or dynamic shell imports.

## Current scope

Bash/Nushell handles a documented syntax subset and is marked experimental.
For-loop items may be literal words, a simple unquoted comma list such as
`{dev,test}`, a decimal integer range such as `{1..4}` or `{5..1..2}`, or a
literal filename pattern such as `*.txt`; brace expressions expand into
literal items, while patterns are expanded against the current working
directory. Numeric ranges are limited to 256 items; leading-zero and negative
ranges, nested expressions, and brace-list prefixes/suffixes are refused. With
Bash's default settings, `**` is non-recursive and acts like `*`; an unmatched
pattern remains literal as in Bash without `nullglob`. Hidden path components
are excluded unless the corresponding pattern component starts with a literal
dot. Non-leading `.`
and `..` path components are refused because the shells spell those matches
differently. Variable and
command-substitution item expansions are rejected. Unique, leading literal path
assignments can be used in supported file operations and redirections; dynamic,
interpolated, or reassigned paths are rejected. Shell-variable expansion
inside `grep` patterns or `sed` programs is also rejected; single-quoted
patterns remain literal. `grep -F` supports fixed-string matching, optionally
combined with `-i`, `-v`, or `-c`; `-F` cannot be combined with `-E` or `-G`.
Shell text utilities, including `grep`, `cut`, `sort`,
and AWK, operate on raw lines even when a file ends in `.csv` or `.tsv`; for
example, `cut -d,` and `awk -F,` do not interpret CSV quoting. Use `jq` for
structured JSON processing.
The currently supported text commands accept one input file; multi-file forms
are rejected rather than silently processing only the first file.
For `wc`, only `wc -l` is supported; word/byte counts and combined flags are
rejected.
`tail` supports literal line counts (`-n N`, `-n +N`, `-nN`, or `-N`); byte
counts and follow modes are rejected.
File removal supports `rm -r`/`-R` and `-f` (including combined flags); other
flags are rejected, and recursive removal of root, current/parent directories,
or wildcard targets is refused. Unquoted shell glob expansion in file-operation
paths is also refused; quote a wildcard when you intend it as a literal filename.
In the DeepSeek Harness plugin, `ros_edit_native_region` explicitly replaces
one existing Typst, explicitly marked SystemVerilog, or Nushell pass-through body without unlocking the ordinary view
writer; it still requires preview and human confirmation before delivery.
The Typst adapter uses Tylax for document conversion and Pandoc for recognized
list fragments. It supports nested and ordered lists, function-form list calls,
LaTeX `itemize`/`enumerate`, and fenced code inside list items. Line-initial
`#figure` and `#image` calls, plus standalone calls to functions defined with
Typst `#let`, are preserved as protected native blocks. Inline calls to a
document-defined function are refused because their formatting cannot be
projected safely. In the Harness plugin, change an existing block with
`ros_edit_native_region`; ordinary view writes still protect the blocks. If a
backend loses a native block's position, Rosetta
tries another backend and refuses delivery when it cannot place the block
safely. Ambiguous or malformed list syntax is refused instead
of flattened silently. Formula conversion depends on the backend and the
expression; inspect rendered formulas as well as compiler results.
Common `tabular` tables, including tested `\multirow` and `\multicolumn`
cases, can be converted. Simple `tabular` and a conservative `tabularx` subset
support `l`, `c`, `r`, fixed-width `p{...}` columns, and `X` columns in
`tabularx`; `X` uses a flexible track and retains paragraph wrapping and
justification. `\newline` inside table cells becomes an explicit line break.
Static `\textwidth`/`\linewidth` widths are supported for `tabularx`. Single
vertical rules map to Typst table rules. Dynamic widths,
double vertical rules, and complex column specifications are refused. Optional
row spacing (`\\[... ]`, starred row breaks, `\noalign`, and `\addlinespace`)
is also refused rather than flattened. Plain `longtable` with a simple column
specification is mapped to a breakable Typst table. A single one-row header
repeated identically through `\endfirsthead` and `\endhead` is mapped to a
repeating Typst table header; a `\multicolumn` heading is preserved when the
backend emits a valid column span. A leading numbered caption, optional label,
and following row break are mapped to a breakable captioned table figure.
Unnumbered or short captions, captions placed later in the table, footer
controls, mismatched or multi-row repeated headers, and repeated headers
containing `\multirow` remain unsupported and are refused.
Partial rules
(`\cline` and `\cmidrule`), and table coloring (`\rowcolor`, `\rowcolors`,
`\cellcolor`, `\columncolor`, and `\arrayrulecolor`) are refused because
their layout is not currently preserved.
Single-file conversion also refuses `\includegraphics` rather than replacing
an image with a text placeholder; use the multi-file project workflow to stage
local graphics and validate the complete document.
SQL delivery supports a conservative SELECT/JOIN subset, grouped aggregates,
single-table reports with one aliased computed grouping key, explicit
`NULLS FIRST`/`NULLS LAST` ordering, selected-alias sorting, and validated
CTE/UNION forms. SQL `CAST` expressions and aggregate expressions that need
SQL-specific semantics (including `FILTER (WHERE ...)` and wrappers around
aggregates) are carried visibly in PRQL s-strings and accepted only when
`prqlc`'s compiled SQL passes the structural round-trip check. These s-strings
hold original SQL text, not PRQL expressions: they are intentionally preserved
verbatim for round-trip validation and cannot be refactored or rewritten by
PRQL tooling as if they were native PRQL. Other query shapes outside the
scoped checks are refused; these checks are not a general SQL-equivalence
proof. SQL and
PRQL comments are retained at the start of the opposite view, with delimiters
normalized to line comments; SQL optimizer and conditional comments are
refused because moving them could change execution. Inline SQL window expressions,
including ranking and framed running aggregates, are carried visibly in PRQL
s-strings and accepted only when the compiled SQL passes the adapter's structural
round-trip check. Named windows and windows ranked over a separate grouped-
aggregate stage are refused when that check cannot certify the compiled shape.
The SystemVerilog adapter does not reconstruct task-specific flattened
interfaces automatically. Shapes that `sv2v` cannot project to a standalone
view — interface-only sources, interface-port modules with no flat top, and
package-only files — are rejected with a cause-specific error rather than
exposed as an empty agent view. A package referenced by other files needs a
project-level joint projection (all contributing sources in one `sv2v`
invocation); the single-file adapter does not support it. Project `include`
directives are currently refused because the adapter cannot reconstruct their
dependencies after lowering. Numeric object-like macros, `timescale`, and
source comments are carried through the `sv2v` projection path; supported
numeric macro values remain editable and affect the delivered widths. The
adapter refuses conditional/function-like macro definitions, repeated macro
definitions, and other preprocessor constructs it cannot reconstruct safely.
When comment placement cannot be retained beside its original construct, the
adapter reports that comments were relocated. Inspect and validate all
delivered artifacts with their target tools before relying on them.

The SystemVerilog round-trip checks include parameterized and generated RTL,
packed structs, enums, functions and tasks, `always_ff`/`always_comb`/
`always_latch`, same-file packages, interfaces with a flattenable top, and
selected assertions, `unique case`, and time declarations.
These checks establish conversion and parser acceptance for those examples;
they are not a complete SystemVerilog compliance suite or a general simulation-
equivalence proof. In a Harness review, `preservedRegionsExact` compares the
payload, order and multiplicity of SystemVerilog `// @SV-PASSTHROUGH` blocks;
the line-comment wrapper and horizontal indentation around each block are
normalized away for this diagnostic (see the companion
`preservedRegionsViewByteIdentical` field for the byte-level comparison). It
does not mean the whole view is byte-identical; the overall `exact` verdict is
reported separately and still requires byte-exact agreement apart from
line-ending style and the final terminator.

These checks are scoped safeguards, not general proofs of semantic equivalence.
The package does not claim the coverage or success rates of the paper's
evaluation harness.

## Running the tests

The suites use the standard library `unittest` runner; no test-only package is
required. From the repository root, point the interpreter at this checkout's
`src/` so the tests exercise the working tree instead of an installed copy:

```powershell
$env:PYTHONPATH = 'src'
python -m unittest discover -s tests
python -m unittest discover -s tests -v      # per-test names and skip reasons
```

`tests/` is not a package, so `-s tests` is the supported form. A bare
`python -m unittest discover` collects nothing and prints `Ran 0 tests ... OK`,
which looks like a pass, so check the collected count. Run one module by dotted
path, for example `python -m unittest tests.test_bash_nushell_course_scripts -v`.

External converters are optional. The adapters resolve a tool from the
`ROSETTA_*` variable, then `PATH`, then the bare executable name:

| Variable | Tool | Tests that need it |
|---|---|---|
| `ROSETTA_TYLAX` | Tylax `t2l` | Typst/LaTeX project, formatting, invariants, regression suites |
| `ROSETTA_PANDOC` | Pandoc | The same Typst/LaTeX suites; several need all three tools |
| `ROSETTA_TYPST` | Typst | The same Typst/LaTeX suites, plus Typst compile validation |
| `ROSETTA_SV2V` | `sv2v` | SystemVerilog round-trip and demo-safety cases |
| `ROSETTA_NUSHELL` | `nu` | Bash/Nushell course-script cases |

Some tests look the tool up on `PATH` themselves rather than through the
adapter, so setting only the variables covers less than putting the executables
on `PATH`: on the same tree the full run improved from `OK (skipped=33)` to
`OK (skipped=3)` once all five were also on `PATH`.

Missing tools do not always skip. Read the summary and the reasons rather than
the word `OK`:

```text
Ran 323 tests in 65.745s
FAILED (failures=25, skipped=90)      # no converters configured at all
```

The failures there are missing-tool errors such as `sv2v executable not found at
sv2v`, not conversion defects. With every converter present and on `PATH` the
same suite reports `Ran 323 tests ... OK (skipped=3)`, and the three remaining
skips are platform limits (creating symbolic links needs a privilege this
process did not have).

Temporary directories must be writable. The suites create scratch directories
through `tempfile`, so a read-only system temp directory becomes
`PermissionError` or `No usable temporary directory found` failures that have
nothing to do with the code. On Windows, if `%TEMP%` is not writable, point the
variables at any writable directory first:

```powershell
$Temp = Join-Path $PWD 'tmp-tests'
New-Item -ItemType Directory -Force $Temp | Out-Null
$env:TMPDIR = $Temp; $env:TEMP = $Temp; $env:TMP = $Temp
```

Git for Windows ships GNU grep 3.0, which aborts on `grep -F -i`. The
Bash/Nushell suite probes the host `grep`; when no installed `grep` survives that
combination it still checks the Nushell translation against the expected lines
and reports only the host-Bash comparison as skipped. Its output therefore
separates a Rosetta conversion failure, an unusable host `grep`, and a skipped
environment-dependent comparison.

The DeepSeek Harness integration under `integrations/deepseek_harness/` has its
own suites. The `.mjs` files are standalone scripts, not a test-framework suite,
so run them with `node <file>.mjs`; several also need `ROSETTA_TEST_PYTHON` set
to a Python interpreter that has the package installed. `run_acceptance.ps1`
runs every layer and writes logs to `acceptance-reports/`, which Git ignores.

```powershell
node .\integrations\deepseek_harness\tests\client_status_test.mjs
```

## License

Rosetta is licensed under the GNU General Public License, version 3 or (at
your option) any later version. Runtime dependencies retain their own
licenses. The Bash/Nushell adapter uses the separately installed GPL-licensed
`bashlex` package. See [LICENSE](LICENSE) and
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
