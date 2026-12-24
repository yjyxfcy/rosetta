# Multi-file project workspaces

Rosetta Studio and the DeepSeek Harness plugin provide project-session UI for
all four target pairs. LaTeX/Typst uses the dependency-aware converter described
below. Verilog/SystemVerilog, PRQL/SQL, and experimental Bash/Nushell use a
bounded source-fileset workflow: matching target source files in the selected
file's directory are projected independently, and other files are carried
through unchanged. The agent edits familiar-view sources in a separate staged
directory; the user reviews one whole-workspace preview and confirms delivery.
Unedited source files retain their original target bytes, and resources are
read-only in the familiar view. Common credential files and directories (such
as `.env`, `.envrc`, SSH/AWS credentials, Google Cloud local credentials,
private-key files, and secret/credentials folders) are excluded from the
agent-readable project view and left untouched;
safe templates such as `.env.example` remain visible. The project file listing
reports which sensitive paths were excluded. This filtering applies to Rosetta's
project view; host-native file-reading tools, shell commands, and external
applications remain outside Rosetta's control. Use the Rosetta project tools
for project inspection while the session is open, and do not treat this filter
as an operating-system security boundary.

The fileset mode is limited to 512 files and 64 MiB. It does not resolve
cross-file symbols or infer build order. SV include/package dependencies and
dynamic shell imports may be refused by the underlying adapter. PRQL source
files are independent query definitions; SQL resources in the workspace are
carried through, not interpreted as PRQL views. These project sessions are a
workflow around the existing per-file adapters, not a multi-language build
system.

## LaTeX / Typst project conversion API

`compat_layer.latex_project` provides project-level conversion in addition to
the single-file adapter. It builds an in-memory file map first; it never writes
to the source tree. A result is accepted only after every reachable source and
resource has been resolved and the complete output tree has passed the
available compiler checks.

```python
from compat_layer.latex_project import convert_latex_project, write_project

result = convert_latex_project("project/main.tex")
if not result.success:
    raise RuntimeError("; ".join(result.errors))

# Creates a new directory atomically; refuses to overwrite an existing path.
write_project(result, "project-typst")
```

The reverse entrypoint is `convert_typst_project("project-typst/main.typ")`.
Both functions return `ProjectResult`, whose `files` map uses project-relative
paths and contains text artifacts plus binary assets. Failed conversions return
no partial file map. `write_project` is shared by both directions.

## Current supported project graph

- LaTeX `\\input`, `\\include`, `\\import`, and `\\subimport` with static,
  project-relative names. `\\include` retains page boundaries.
- Plain `\\input` / `\\include` paths resolve from the project root. `\\import`
  establishes a directory context for nested sources and graphics; `\\subimport`
  extends that context and falls back through enclosing import directories to the
  project root.
- Typst `#include "path.typ"` (also function form). The built-in `#import math`
  directive is carried through unchanged. Local-file and package `#import`
  modules remain unsupported because imported definitions are not exposed in
  the LaTeX view.
- Static `\\includegraphics{path}` assets, common `\\graphicspath` directories,
  Typst `#image("path")`, and local `.bib` files. Common `width` and `height`
  values (absolute dimensions or fractions of `\\textwidth` / `\\linewidth`)
  are mapped in both directions. Cropping, rotation, scaling, and other
  unmapped image options are refused rather than dropped. Relative
  `\\graphicspath` entries may use `..` when their resolved directory stays
  inside the project root.
- One BibTeX database per source file. `\\cite`, `\\citep`, `\\citet`,
  `\\parencite`, and `\\textcite` map to Typst citations; plain prenotes and
  postnotes are retained. Citation keys are checked against the copied `.bib`
  records. Citation commands whose footnote or punctuation semantics are not
  mapped (including `\\footcite`, `\\autocite`, `\\citealp`, and `\\citealt`)
  are refused instead of being emitted as literal citation keys.
- Nested includes, shared children, directory preservation, and all-or-nothing
  in-memory planning.

## Safety and validation rules

Dependency paths must be static, relative, regular files inside the project
root. Absolute paths, symlinks, missing dependencies, cycles, dynamic names,
missing graphics, unsupported multiple bibliography databases, and missing
citation keys fail the whole conversion. Source files are not modified.

LaTeX-to-Typst compiles the staged Typst entrypoint with all generated modules
and copied resources present. Typst-to-LaTeX uses an installed `latexmk`,
`pdflatex`, `lualatex`, or `tectonic` when available. Without one, it reports
that TeX compilation was unavailable and validates the generated LaTeX tree by
projecting it forward again and compiling the resulting Typst project.

## Known limits

This is project dependency support, not a universal LaTeX package or document
class translator. Arbitrary `.cls` / `.sty` macro behavior, dynamic include
expressions, `\\includeonly` chapter selection, `\\input` generated by macros,
multiple BibTeX databases in one source, custom bibliography styles, and Typst
module imports are not supported. `\\includeonly` is rejected because applying
it would change which chapters appear in the delivered document.
If the existing file converter cannot translate any included source without
untranslated commands or compile errors, the complete project is rejected.
Passing the compiler check does not establish visual equivalence; review the
rendered document before replacing a source project.
