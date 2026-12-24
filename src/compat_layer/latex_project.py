"""Project-level LaTeX/Typst conversion for static TeX include graphs.

This module deliberately handles only statically named ``input``, ``include``
and ``import`` edges. It returns a complete in-memory artifact map and never
writes into the source tree. Callers can preview the whole result before saving.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path, PurePosixPath, PureWindowsPath
import os
import re
import shutil
import subprocess
import tempfile

from .adapters.typst_pipeline import TypstPipeline
from .typst_syntax import mask_typst_noncode as _typst_mask


@dataclass
class ProjectResult:
    success: bool
    files: dict[str, str | bytes] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    entrypoint: str = ""


@dataclass(frozen=True)
class _Edge:
    start: int
    end: int
    command: str
    prefix: str
    filename: str
    resolved: Path
    import_bases: tuple[Path, ...]


def _read_group(text: str, pos: int) -> tuple[str, int]:
    while pos < len(text) and text[pos].isspace():
        pos += 1
    if pos >= len(text) or text[pos] != "{":
        raise ValueError("expected a braced static file name")
    depth = 1
    i = pos + 1
    while i < len(text) and depth:
        if text[i] == "\\":
            i += 2
            continue
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
        i += 1
    if depth:
        raise ValueError("unterminated file-name argument")
    return text[pos + 1:i - 1], i


def _comment_mask(text: str) -> list[bool]:
    masked = [False] * len(text)

    def mark(start: int, end: int) -> None:
        masked[start:end] = [True] * (end - start)

    # Inline code is common in technical papers and can contain TeX commands
    # that must not be interpreted as project dependencies.
    for match in re.finditer(r"\\verb\*?(?![A-Za-z])", text):
        if masked[match.start()]:
            continue
        pos = match.end()
        if pos >= len(text) or text[pos] in "\r\n":
            continue
        end = text.find(text[pos], pos + 1)
        if end >= 0:
            mark(match.start(), end + 1)

    for match in re.finditer(r"\\lstinline\*?(?![A-Za-z])", text):
        if masked[match.start()]:
            continue
        pos = match.end()
        if pos < len(text) and text[pos] == "[":
            option_end = text.find("]", pos + 1)
            if option_end < 0:
                continue
            pos = option_end + 1
        while pos < len(text) and text[pos].isspace() and text[pos] not in "\r\n":
            pos += 1
        if pos >= len(text) or text[pos] in "\r\n":
            continue
        end = text.find(text[pos], pos + 1)
        if end >= 0:
            mark(match.start(), end + 1)

    for match in re.finditer(r"\\(mintinline|mint)\*?(?![A-Za-z])", text):
        if masked[match.start()]:
            continue
        pos = match.end()
        if pos < len(text) and text[pos] == "[":
            option_end = text.find("]", pos + 1)
            if option_end < 0:
                continue
            pos = option_end + 1
        try:
            _language, pos = _read_group(text, pos)
        except ValueError:
            continue
        if pos >= len(text) or text[pos] in "\r\n":
            continue
        delimiter = text[pos]
        end = text.find(delimiter, pos + 1)
        if end >= 0:
            mark(match.start(), end + 1)

    i = 0
    while i < len(text):
        if masked[i]:
            i += 1
            continue
        if text[i] == "\\":
            i += 2
            continue
        if text[i] == "%":
            end = text.find("\n", i)
            if end < 0:
                end = len(text)
            mark(i, end)
            i = end
            continue
        i += 1

    # Mask only active verbatim environments. A commented-out \begin must not
    # accidentally hide real dependencies up to a later \end in the document.
    verbatim_env = r"verbatim\*?|Verbatim|BVerbatim|LVerbatim|SaveVerbatim|lstlisting\*?|minted\*?|tcblisting"
    env_token = re.compile(r"\\(begin|end)\{(" + verbatim_env + r")\}")
    for match in env_token.finditer(text):
        if masked[match.start()] or match.group(1) != "begin":
            continue
        end_re = re.compile(r"\\end\{" + re.escape(match.group(2)) + r"\}")
        closing = next((candidate for candidate in end_re.finditer(text, match.end())
                        if not masked[candidate.start()]), None)
        if closing:
            mark(match.start(), closing.end())
    return masked


def _resolve_ref(root: Path, owner: Path, name: str, *,
                 bases: tuple[Path, ...] = ()) -> Path:
    name = name.strip()
    if not name or any(ch in name for ch in '\\"\r\n\x00') or any(ch in name for ch in "*?$"):
        raise ValueError(f"unsupported dynamic or non-portable include path: {name!r}")
    candidate = Path(name)
    if candidate.is_absolute():
        raise ValueError(f"absolute include paths are not allowed: {name}")
    search_bases = tuple(dict.fromkeys((*bases, root)))
    selected = next((option for base in search_bases
                     for option in ([base / candidate] if candidate.suffix else
                                    [base / candidate.with_suffix(".tex"), base / candidate])
                     if option.is_file()), None)
    resolved = selected.resolve() if selected else None
    if resolved is None:
        raise ValueError(f"included file not found: {name} (from {owner.relative_to(root)})")
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise ValueError(f"include escapes the project root: {name}") from exc
    if resolved.is_symlink() or not resolved.is_file():
        raise ValueError(f"include is not a regular project file: {name}")
    current = selected
    while current != root and current != current.parent:
        if current.is_symlink():
            raise ValueError(f"symlinked include paths are not allowed: {name}")
        current = current.parent
    return resolved


def _edges(text: str, root: Path, owner: Path,
           import_bases: tuple[Path, ...] = ()) -> list[_Edge]:
    mask = _comment_mask(text)
    command_re = re.compile(r"\\(subimport|input|include|import)\b")
    out: list[_Edge] = []
    for match in command_re.finditer(text):
        if mask[match.start()]:
            continue
        command = match.group(1)
        try:
            if command in {"import", "subimport"}:
                prefix, pos = _read_group(text, match.end())
                filename, end = _read_group(text, pos)
                prefix_posix = PurePosixPath(prefix.replace("\\", "/"))
                prefix_path = Path(*prefix_posix.parts)
                if (prefix_posix.is_absolute()
                        or PureWindowsPath(prefix).is_absolute()
                        or PureWindowsPath(prefix).drive):
                    raise ValueError("absolute import directories are not allowed")
                base = root if command == "import" else (import_bases[0] if import_bases else root)
                import_dir = (base / prefix_path).resolve()
                try:
                    import_dir.relative_to(root)
                except ValueError as exc:
                    raise ValueError("import directory escapes the project root") from exc
                if not import_dir.is_dir():
                    raise ValueError(f"import directory not found: {prefix}")
                ref = (prefix_posix / PurePosixPath(filename.replace("\\", "/"))).as_posix()
                resolved = _resolve_ref(root, owner, ref, bases=(base,))
                child_import_bases = ((import_dir,) if command == "import"
                                      else (import_dir, *import_bases))
            else:
                prefix = ""
                filename, end = _read_group(text, match.end())
                resolved = _resolve_ref(root, owner, filename, bases=import_bases)
                child_import_bases = import_bases
        except ValueError as exc:
            raise ValueError(f"{owner.relative_to(root)}: {exc}") from exc
        out.append(_Edge(match.start(), end, command, prefix, filename, resolved,
                         child_import_bases))
    return out


def _reject_unsupported_project_directives(text: str, owner: Path) -> None:
    """Reject document switches whose build-time effect is not projected."""
    mask = _comment_mask(text)
    for match in re.finditer(r"\\includeonly\b", text):
        if not mask[match.start()]:
            raise ValueError(
                f"{owner.name}: \\includeonly changes which chapters LaTeX compiles; "
                "project conversion does not preserve that selection. Remove it or "
                "convert a source with the intended chapter set explicitly."
            )


def _typst_rel(root: Path, path: Path) -> str:
    return path.relative_to(root).with_suffix(".typ").as_posix()


def _graphic_search_dirs(text: str, root: Path, owner: Path,
                        relative_base: Path | None = None) -> list[Path]:
    """Read static graphic search paths declared by one TeX source file."""
    mask = _comment_mask(text)
    directories: list[Path] = []
    for match in re.finditer(r"\\graphicspath\s*\{", text):
        if mask[match.start()]:
            continue
        group, _ = _read_group(text, match.end() - 1)
        pos = 0
        while pos < len(group):
            while pos < len(group) and group[pos].isspace():
                pos += 1
            if pos >= len(group):
                break
            directory, pos = _read_group(group, pos)
            portable = directory.replace("\\", "/")
            candidate = PurePosixPath(portable)
            if (not portable or any(ch in portable for ch in '\\"\r\n\x00*?$')
                    or candidate.is_absolute()
                    or PureWindowsPath(directory).is_absolute()
                    or PureWindowsPath(directory).drive):
                raise ValueError(f"unsupported graphicspath directory: {directory!r}")
            resolved = ((relative_base or root).joinpath(*candidate.parts)).resolve()
            try:
                resolved.relative_to(root.resolve())
            except ValueError as exc:
                raise ValueError(
                    f"graphicspath directory escapes the project root: {directory!r}"
                ) from exc
            directories.append(resolved)
    return directories


def _resource_paths(text: str, root: Path, owner: Path,
                    inherited_graphics_dirs: tuple[Path, ...] = (),
                    relative_bases: tuple[Path, ...] = ()) -> list[Path]:
    """Resolve static graphics and BibTeX resources used by a TeX source."""
    mask = _comment_mask(text)
    resources: list[Path] = []
    relative_base = relative_bases[0] if relative_bases else root
    search_bases = tuple(dict.fromkeys((*relative_bases, root)))
    graphics_dirs = [*inherited_graphics_dirs,
                     *_graphic_search_dirs(text, root, owner, relative_base)]

    def add(name: str, kind: str) -> None:
        name = name.strip()
        if not name or "\\" in name or any(ch in name for ch in "*?$"):
            raise ValueError(f"unsupported dynamic {kind} path: {name!r}")
        candidate = Path(name)
        if candidate.is_absolute():
            raise ValueError(f"absolute {kind} paths are not allowed: {name}")
        bases = [base / candidate for base in search_bases]
        if kind == "graphics":
            bases.extend(directory / candidate for directory in graphics_dirs)
        suffixes = [""]
        if kind == "graphics" and not candidate.suffix:
            suffixes = [".pdf", ".png", ".jpg", ".jpeg", ".svg", ".eps"]
        found = None
        for base in bases:
            for suffix in suffixes:
                option = base if not suffix else base.with_suffix(suffix)
                if option.is_file():
                    found = option
                    break
            if found:
                break
        if found is None:
            raise ValueError(f"{kind} resource not found: {name} (from {owner.relative_to(root)})")
        resolved = found.resolve()
        try:
            resolved.relative_to(root)
        except ValueError as exc:
            raise ValueError(f"{kind} resource escapes the project root: {name}") from exc
        current = found
        while current != root and current != current.parent:
            if current.is_symlink():
                raise ValueError(f"symlinked {kind} resources are not allowed: {name}")
            current = current.parent
        if not resolved.is_file():
            raise ValueError(f"{kind} resource is not a regular file: {name}")
        resources.append(resolved)

    for match in re.finditer(r"\\includegraphics\*?\s*(?:\[[^\]]*\]\s*)?\{([^{}]+)\}", text):
        if not mask[match.start()]:
            add(match.group(1), "graphics")
    for match in re.finditer(r"\\(?:addbibresource(?:\s*\[[^\]]*\])?|bibliography)\s*\{([^{}]+)\}", text):
        if mask[match.start()]:
            continue
        for name in match.group(1).split(","):
            name = name.strip()
            if match.group(0).lstrip().startswith(r"\bibliography") and not Path(name).suffix:
                name += ".bib"
            add(name, "bibliography")
    return resources


def _resolve_graphic(root: Path, owner: Path, name: str,
                     inherited_graphics_dirs: tuple[Path, ...] = (),
                     relative_bases: tuple[Path, ...] = ()) -> Path:
    """Resolve one static graphic using the project's common search paths."""
    name = name.strip()
    if not name or any(ch in name for ch in '\\"\r\n\x00') or any(ch in name for ch in "*?$"):
        raise ValueError(f"unsupported dynamic graphics path: {name!r}")
    candidate = Path(name)
    if candidate.is_absolute():
        raise ValueError(f"absolute graphics paths are not allowed: {name}")
    relative_base = relative_bases[0] if relative_bases else root
    search_bases = tuple(dict.fromkeys((*relative_bases, root)))
    bases = [base / candidate for base in search_bases]
    source = owner.read_text(encoding="utf-8-sig")
    for directory in (*inherited_graphics_dirs,
                      *_graphic_search_dirs(source, root, owner, relative_base)):
        bases.append(directory / candidate)
    suffixes = [""] if candidate.suffix else [".pdf", ".png", ".jpg", ".jpeg", ".svg", ".eps"]
    found = next((option for base in bases for suffix in suffixes
                  if (option := (base if not suffix else base.with_suffix(suffix))).is_file()), None)
    if found is None:
        raise ValueError(f"graphics resource not found: {name} (from {owner.relative_to(root)})")
    resolved = found.resolve()
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise ValueError(f"graphics resource escapes the project root: {name}") from exc
    current = found
    while current != root and current != current.parent:
        if current.is_symlink():
            raise ValueError(f"symlinked graphics resources are not allowed: {name}")
        current = current.parent
    return resolved


def _tex_graphic_length(value: str) -> str:
    value = value.strip()
    relative = re.fullmatch(r"(?:(\d+(?:\.\d*)?|\.\d+)\s*)?\\(textwidth|linewidth)", value)
    if relative:
        scale = float(relative.group(1) or "1") * 100
        return f"{scale:g}%"
    absolute = re.fullmatch(r"(\d+(?:\.\d*)?|\.\d+)\s*(cm|mm|in|pt|bp|pc|px|em|ex)", value)
    if absolute:
        return f"{float(absolute.group(1)):g}{absolute.group(2)}"
    raise ValueError(f"unsupported includegraphics dimension: {value!r}")


def _typst_graphic_length(value: str) -> str:
    value = value.strip()
    percent = re.fullmatch(r"(\d+(?:\.\d*)?|\.\d+)\s*%", value)
    if percent:
        scale = float(percent.group(1)) / 100
        return r"\linewidth" if scale == 1 else f"{scale:g}\\linewidth"
    absolute = re.fullmatch(r"(\d+(?:\.\d*)?|\.\d+)\s*(cm|mm|in|pt|bp|pc|px|em|ex)", value)
    if absolute:
        return f"{float(absolute.group(1)):g}{absolute.group(2)}"
    raise ValueError(f"unsupported Typst image dimension: {value!r}")


def _normalise_tylax_figure_widths(text: str) -> str:
    """Repair Tylax's nested-percent width in project figure translations.

    In a Typst project, a static include is temporarily replaced by a filename
    placeholder while the containing file is translated. Tylax can then emit
    ``\\includegraphics[width=[80%]]`` for an adjacent ``#figure(image(...))``;
    graphicx rejects that nested bracket form. Convert only this exact malformed
    shape to the equivalent text-width fraction, leaving ordinary TeX untouched.
    """
    pattern = re.compile(
        r"\\includegraphics\[\s*width\s*=\s*\[(\d+(?:\.\d+)?)%\]\s*\]"
    )

    def replace(match: re.Match[str]) -> str:
        percent_text = match.group(1)
        fraction = Decimal(percent_text) / Decimal(100)
        places = max(2, len(percent_text.partition(".")[2]) + 2)
        width = f"{fraction:.{places}f}"
        return rf"\includegraphics[width={width}\textwidth]"

    return pattern.sub(replace, text)


def _parse_graphic_options(options: str | None, owner: Path, root: Path) -> str:
    if options is None or not options.strip():
        return ""
    dimensions: dict[str, str] = {}
    for item in options.split(","):
        item = item.strip()
        if item == "keepaspectratio":
            continue  # Typst's default image fit preserves the aspect ratio.
        if item.startswith("keepaspectratio="):
            if item.split("=", 1)[1].strip().lower() not in {"true", "yes"}:
                raise ValueError(f"{owner.relative_to(root)}: includegraphics keepaspectratio=false is not supported")
            continue
        if "=" not in item:
            raise ValueError(f"{owner.relative_to(root)}: unsupported includegraphics option {item!r}")
        key, value = (part.strip() for part in item.split("=", 1))
        if key not in {"width", "height"} or key in dimensions:
            raise ValueError(f"{owner.relative_to(root)}: unsupported or duplicate includegraphics option {key!r}")
        dimensions[key] = _tex_graphic_length(value)
    return "" if not dimensions else ", " + ", ".join(f"{key}: {value}" for key, value in dimensions.items())


def _rewrite_graphics_source(text: str, root: Path, owner: Path,
                             inherited_graphics_dirs: tuple[Path, ...] = (),
                             relative_bases: tuple[Path, ...] = ()) -> tuple[str, dict[str, str]]:
    """Protect static graphics references and map common dimensions."""
    mask = _comment_mask(text)
    replacements: dict[str, str] = {}
    edits: list[tuple[int, int, str]] = []
    pattern = re.compile(r"\\includegraphics\*?\s*(?:\[([^\]]*)\]\s*)?\{([^{}]+)\}")
    for index, match in enumerate(pattern.finditer(text)):
        if mask[match.start()]:
            continue
        resource = _resolve_graphic(root, owner, match.group(2),
                                    inherited_graphics_dirs, relative_bases)
        options = _parse_graphic_options(match.group(1), owner, root)
        marker = f"ROSETTAPROJECTGRAPHIC{index:06d}END"
        rel = Path(os.path.relpath(resource.relative_to(root), Path(_typst_rel(root, owner)).parent)).as_posix()
        edits.append((match.start(), match.end(), marker))
        replacements[marker] = f'#image("{rel}"{options})'
    for start, end, marker in sorted(edits, reverse=True):
        text = text[:start] + marker + text[end:]
    return text, replacements


def _rewrite_bibliography_source(text: str, root: Path, owner: Path,
                                relative_bases: tuple[Path, ...] = ()) -> tuple[str, dict[str, str]]:
    """Protect common BibLaTeX/natbib citations and map them to Typst syntax."""
    mask = _comment_mask(text)
    replacements: dict[str, str] = {}
    edits: list[tuple[int, int, str]] = []
    bibliography_files: list[Path] = []
    resource_re = re.compile(r"\\(addbibresource)\s*(?:\[[^\]]*\]\s*)?\{")
    for match in resource_re.finditer(text):
        if mask[match.start()]:
            continue
        name, end = _read_group(text, match.end() - 1)
        names = [item.strip() for item in name.split(",") if item.strip()]
        if not names:
            raise ValueError(f"{owner.relative_to(root)}: empty bibliography resource")
        for item in names:
            if not Path(item).suffix:
                item += ".bib"
            found = _resolve_asset_path(root, owner, item, "bibliography", relative_bases)
            bibliography_files.append(found)
        marker = f"ROSETTABIBRESOURCE{len(replacements):06d}END"
        edits.append((match.start(), end, marker))
        replacements[marker] = ""

    if len(set(bibliography_files)) > 1:
        raise ValueError(f"{owner.relative_to(root)}: multiple bibliography databases are not yet supported")
    bib_path = bibliography_files[0] if bibliography_files else None

    print_re = re.compile(r"\\printbibliography\s*(?:\[[^\]]*\])?")
    for match in print_re.finditer(text):
        if not mask[match.start()]:
            marker = f"ROSETTABIBPRINT{len(replacements):06d}END"
            edits.append((match.start(), match.end(), marker))
            if bib_path is None:
                raise ValueError(f"{owner.relative_to(root)}: printbibliography has no supported .bib resource")
            rel = Path(os.path.relpath(bib_path.relative_to(root), Path(_typst_rel(root, owner)).parent)).as_posix()
            replacements[marker] = f'#bibliography("{rel}")'

    # These citation commands are represented by Typst's cite element instead
    # of being handed to Tylax, which otherwise leaves some natbib forms as
    # literal citation keys.  The optional arguments follow each package's
    # conventions: natbib's one optional argument is a postnote, while
    # biblatex's one optional argument is a prenote.
    unsupported_cite_re = re.compile(
        r"\\(citealp|citealt|autocite|footcite|nocite)\*?(?![A-Za-z])"
    )
    for match in unsupported_cite_re.finditer(text):
        if not mask[match.start()]:
            command = "\\" + match.group(1)
            raise ValueError(
                f"{owner.relative_to(root)}: {command} citation semantics are not mapped; "
                "use \\citep, \\citet, \\parencite, or \\textcite instead"
            )

    cite_re = re.compile(
        r"\\(cite|parencite|textcite|citep|citet)\s*"
        r"(?:\[([^\]]*)\]\s*)?(?:\[([^\]]*)\]\s*)?\{([^{}]+)\}"
    )
    for match in cite_re.finditer(text):
        if mask[match.start()]:
            continue
        command = match.group(1)
        keys = [key.strip() for key in match.group(4).split(",")]
        if not keys or any(not re.fullmatch(r"[A-Za-z0-9_:.+-]+", key) for key in keys):
            raise ValueError(f"{owner.relative_to(root)}: unsupported citation key syntax")
        first_note, second_note = match.group(2), match.group(3)
        if command in {"citep", "citet", "cite"}:
            prenote = first_note if second_note is not None else None
            postnote = second_note if second_note is not None else first_note
        else:
            prenote, postnote = first_note, second_note

        def citation_note(note: str, kind: str) -> str:
            if any(char in note for char in r"\{}[]"):
                raise ValueError(
                    f"{owner.relative_to(root)}: LaTeX markup in citation {kind} is not mapped"
                )
            return note.replace("~", "\u00a0").strip()

        marker = f"ROSETTACITE{len(replacements):06d}END"
        edits.append((match.start(), match.end(), marker))
        args = ", ".join(f"<{key}>" for key in keys)
        options = []
        if postnote:
            options.append(f"supplement: [{citation_note(postnote, 'postnote')}]")
        if command in {"textcite", "citet"}:
            options.append('form: "prose"')
        replacement = f"#cite({args}"
        if options:
            replacement += ", " + ", ".join(options)
        replacement += ")"
        if prenote:
            replacement = citation_note(prenote, "prenote") + " " + replacement
        replacements[marker] = replacement

    # Legacy BibTeX bibliography command both selects and prints the database.
    legacy_re = re.compile(r"\\bibliography\s*\{([^{}]+)\}")
    for match in legacy_re.finditer(text):
        if mask[match.start()]:
            continue
        names = [item.strip() for item in match.group(1).split(",") if item.strip()]
        if len(names) != 1:
            raise ValueError(f"{owner.relative_to(root)}: multiple BibTeX databases are not yet supported")
        name = names[0] if Path(names[0]).suffix else names[0] + ".bib"
        bib_path = _resolve_asset_path(root, owner, name, "bibliography", relative_bases)
        marker = f"ROSETTABIBLIOGRAPHY{len(replacements):06d}END"
        edits.append((match.start(), match.end(), marker))
        rel = Path(os.path.relpath(bib_path.relative_to(root), Path(_typst_rel(root, owner)).parent)).as_posix()
        replacements[marker] = f'#bibliography("{rel}")'

    for start, end, replacement in sorted(edits, reverse=True):
        text = text[:start] + replacement + text[end:]
    return text, replacements


def _citation_keys(text: str) -> set[str]:
    mask = _comment_mask(text)
    keys: set[str] = set()
    pattern = re.compile(
        r"\\(?:cite|parencite|textcite|citep|citet)\s*"
        r"(?:\[[^\]]*\]\s*)?(?:\[[^\]]*\]\s*)?\{([^{}]+)\}"
    )
    for match in pattern.finditer(text):
        if not mask[match.start()]:
            keys.update(key.strip() for key in match.group(1).split(",") if key.strip())
    return keys


def _resolve_asset_path(root: Path, owner: Path, name: str, kind: str,
                        relative_bases: tuple[Path, ...] = ()) -> Path:
    if not name or any(ch in name for ch in '\\"\r\n\x00') or any(ch in name for ch in "*?$"):
        raise ValueError(f"unsupported dynamic {kind} path: {name!r}")
    candidate = Path(name)
    if candidate.is_absolute():
        raise ValueError(f"absolute {kind} paths are not allowed: {name}")
    search_bases = tuple(dict.fromkeys((*relative_bases, root)))
    choices = [base / candidate for base in search_bases]
    found = next((p for p in choices if p.is_file()), None)
    if found is None:
        raise ValueError(f"{kind} resource not found: {name}")
    resolved = found.resolve()
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise ValueError(f"{kind} resource escapes the project root: {name}") from exc
    current = found
    while current != root and current != current.parent:
        if current.is_symlink():
            raise ValueError(f"symlinked {kind} resources are not allowed: {name}")
        current = current.parent
    return resolved


def _compile_project(files: dict[str, str | bytes], entrypoint: str) -> tuple[bool, str]:
    """Compile the staged entrypoint so relative includes resolve as a project."""
    executable = os.environ.get("ROSETTA_TYPST") or shutil.which("typst") or "typst"
    try:
        with tempfile.TemporaryDirectory(prefix="rosetta-typst-project-") as tmp:
            root = Path(tmp)
            for rel, text in files.items():
                target = root / PurePosixPath(rel)
                target.parent.mkdir(parents=True, exist_ok=True)
                if isinstance(text, bytes):
                    target.write_bytes(text)
                else:
                    target.write_text(text, encoding="utf-8")
            output = root / "_rosetta_project_check.pdf"
            proc = subprocess.run(
                [executable, "compile", "--root", str(root), str(root / entrypoint), str(output)],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=45,
            )
            return proc.returncode == 0, (proc.stderr or proc.stdout).strip()
    except Exception as exc:
        return False, f"Typst project compile check failed: {exc}"


def convert_latex_project(entrypoint: str | Path, *, pipeline: TypstPipeline | None = None) -> ProjectResult:
    """Convert the reachable static TeX include graph into a Typst file map.

    Supported edges are ``\\input{}``, ``\\include{}``, ``\\import{}{}``
    and ``\\subimport{}{}``.
    Missing, dynamic, cyclic, or out-of-root dependencies fail the whole plan.
    No file is written; success means every reachable TeX source converted and
    compiled, with include edges rewritten to relative Typst ``#include`` calls.
    """
    entry = Path(entrypoint).resolve()
    raw_entry = Path(entrypoint)
    if raw_entry.is_symlink() or not entry.is_file() or entry.suffix.lower() != ".tex":
        return ProjectResult(False, errors=["entrypoint must be an existing .tex file"])
    root = entry.parent
    pipe = pipeline or TypstPipeline(verbose=False)
    states: dict[Path, int] = {}
    import_contexts: dict[Path, tuple[Path, ...]] = {}
    converted: dict[Path, str] = {}
    resources: set[Path] = set()
    project_graphics_dirs: tuple[Path, ...] = ()
    cited_keys: set[str] = set()
    errors: list[str] = []
    warnings: list[str] = []

    def visit(path: Path, import_bases: tuple[Path, ...] = ()) -> None:
        nonlocal project_graphics_dirs
        context = tuple(base.resolve() for base in import_bases)
        previous_context = import_contexts.get(path)
        if previous_context is not None and previous_context != context:
            raise ValueError(
                f"{path.relative_to(root)} is reached through different import directories; "
                "its relative resources are ambiguous"
            )
        import_contexts[path] = context
        state = states.get(path, 0)
        if state == 1:
            raise ValueError(f"cyclic include detected at {path.relative_to(root)}")
        if state == 2:
            return
        states[path] = 1
        source = path.read_text(encoding="utf-8-sig")
        if path == entry:
            project_graphics_dirs = tuple(_graphic_search_dirs(source, root, path, root))
        _reject_unsupported_project_directives(source, path)
        cited_keys.update(_citation_keys(source))
        resources.update(_resource_paths(
            source, root, path, project_graphics_dirs, context))
        edges = _edges(source, root, path, context)
        for edge in edges:
            visit(edge.resolved, edge.import_bases)

        chunks: list[str] = []
        cursor = 0
        replacements: list[tuple[str, str]] = []
        for index, edge in enumerate(edges):
            marker = f"ROSETTAPROJECTINCLUDE{index:06d}END"
            chunks.extend((source[cursor:edge.start], marker))
            cursor = edge.end
            child_rel = Path(_typst_rel(root, edge.resolved))
            current_rel = Path(_typst_rel(root, path))
            include_path = Path(os.path.relpath(child_rel, current_rel.parent)).as_posix()
            directive = f'\n#include "{include_path}"\n'
            if edge.command == "include":
                directive = f"\n#pagebreak()\n#include \"{include_path}\"\n#pagebreak()\n"
            replacements.append((marker, directive))
        chunks.append(source[cursor:])
        staged_source = "".join(chunks)
        staged_source, graphic_replacements = _rewrite_graphics_source(
            staged_source, root, path, project_graphics_dirs, context
        )
        replacements.extend(graphic_replacements.items())
        staged_source, bib_replacements = _rewrite_bibliography_source(
            staged_source, root, path, context)
        replacements.extend(bib_replacements.items())

        def compile_candidate(candidate: str) -> bool:
            # The entrypoint may refer to labels or resources in included
            # files. Validate it in the converted dependency tree so a
            # standalone check does not reject a valid whole-project result.
            if path != entry:
                from .adapters.typst_pipeline import _typst_compiles
                return _typst_compiles(candidate)
            output = candidate
            for marker, directive in replacements:
                if output.count(marker) != 1:
                    return False
                output = output.replace(marker, directive, 1)
            candidate_files = {
                _typst_rel(root, source_path): source_text
                for source_path, source_text in converted.items()
            }
            candidate_files[_typst_rel(root, entry)] = output
            for resource in resources:
                candidate_files[resource.relative_to(root).as_posix()] = resource.read_bytes()
            compiles, _diagnostic = _compile_project(candidate_files, _typst_rel(root, entry))
            return compiles

        if isinstance(pipe, TypstPipeline):
            result = pipe.old_to_new(
                staged_source,
                filepath=str(path),
                compile_candidate=compile_candidate,
            )
        else:
            result = pipe.old_to_new(staged_source, filepath=str(path))
        if not result.success:
            raise ValueError(f"{path.relative_to(root)}: {'; '.join(result.errors)}")
        output = result.content
        for marker, directive in replacements:
            count = output.count(marker)
            if count > 1 or (count == 0 and directive):
                raise ValueError(f"{path.relative_to(root)}: project marker was lost or duplicated")
            if count:
                output = output.replace(marker, directive, 1)
        converted[path] = output
        warnings.extend(f"{path.relative_to(root)}: {warning}" for warning in result.warnings)
        states[path] = 2

    try:
        visit(entry)
    except (OSError, UnicodeError, ValueError) as exc:
        return ProjectResult(False, errors=[str(exc)])
    files: dict[str, str | bytes] = {_typst_rel(root, path): text for path, text in converted.items()}
    for resource in resources:
        files[resource.relative_to(root).as_posix()] = resource.read_bytes()
    if cited_keys:
        bib_files = [data for name, data in files.items()
                     if name.lower().endswith(".bib") and isinstance(data, bytes)]
        if not bib_files:
            return ProjectResult(False, errors=["citation commands are present but no .bib database was found"])
        known_keys: set[str] = set()
        for data in bib_files:
            known_keys.update(re.findall(rb"@\w+\s*\{\s*([^,\s]+)", data))
        missing = sorted(key for key in cited_keys if key.encode("utf-8") not in known_keys)
        if missing:
            return ProjectResult(False, errors=["citation keys missing from project .bib files: "
                                                + ", ".join(missing)])
    if hasattr(pipe, "_project_compiles"):
        compiles, diagnostic = pipe._project_compiles(files, _typst_rel(root, entry))
    else:
        compiles, diagnostic = _compile_project(files, _typst_rel(root, entry))
    if not compiles:
        return ProjectResult(False, errors=["translated project failed Typst compilation: " + diagnostic])
    return ProjectResult(True, files=files, warnings=warnings,
                         entrypoint=_typst_rel(root, entry))


def write_project(result: ProjectResult, destination: str | Path) -> Path:
    """Atomically materialize a successful project without overwriting data.

    The destination must not exist. All paths are validated as relative paths
    and the completed tree is renamed into place only after every file is
    written. This gives callers an all-or-nothing delivery boundary.
    """
    if not result.success:
        raise ValueError("cannot write a failed project conversion")

    def safe_relative_path(value: str, kind: str) -> PurePosixPath:
        rel = PurePosixPath(value)
        win = PureWindowsPath(value)
        if (not value or "\x00" in value or "\\" in value or ":" in value
                or rel.is_absolute() or win.is_absolute() or win.drive
                or ".." in rel.parts or "." in rel.parts
                or rel.as_posix() != value):
            raise ValueError(f"unsafe {kind} path in project result: {value!r}")
        return rel

    entry_rel = safe_relative_path(result.entrypoint, "entrypoint")
    dest = Path(destination).absolute()
    if dest.exists() or dest.is_symlink():
        raise FileExistsError(f"destination already exists: {dest}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".rosetta-project-", dir=dest.parent) as tmp:
        stage = Path(tmp) / "project"
        stage.mkdir()
        for relative, content in result.files.items():
            rel = safe_relative_path(relative, "artifact")
            target = stage.joinpath(*rel.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(content, bytes):
                target.write_bytes(content)
            else:
                target.write_text(content, encoding="utf-8")
        if not (stage / entry_rel).is_file():
            raise ValueError("converted entrypoint is missing from project artifacts")
        os.replace(stage, dest)
    return dest


def _resolve_typst_ref(root: Path, owner: Path, name: str) -> Path:
    name = name.strip()
    candidate = Path(name)
    if not name or candidate.is_absolute() or "\\" in name or any(c in name for c in "*?$"):
        raise ValueError(f"unsupported Typst include path: {name!r}")
    path = owner.parent / candidate
    if path.suffix == "":
        path = path.with_suffix(".typ")
    if not path.is_file():
        raise ValueError(f"Typst include not found: {name} (from {owner.relative_to(root)})")
    resolved = path.resolve()
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise ValueError(f"Typst include escapes the project root: {name}") from exc
    current = path
    while current != root and current != current.parent:
        if current.is_symlink():
            raise ValueError(f"symlinked Typst include paths are not allowed: {name}")
        current = current.parent
    return resolved


def _validate_typst_project_imports(source: str, root: Path, owner: Path) -> None:
    """Allow only the built-in math module, which can be kept as native text.

    Local and package imports can introduce names used elsewhere in the
    document. The project converter cannot currently expose those definitions
    in the LaTeX view, so accepting them would risk dropping imported behavior.
    """
    mask = _typst_mask(source)
    active = "".join(
        char if char in "\r\n" or not mask[index] else " "
        for index, char in enumerate(source)
    )
    allowed = re.compile(
        r"^[ \t]*#import[ \t]+math"
        r"(?:[ \t]*:[ \t]*(?:\*|[A-Za-z_][A-Za-z0-9_-]*"
        r"(?:[ \t]*,[ \t]*[A-Za-z_][A-Za-z0-9_-]*)*))?[ \t]*$"
    )
    for match in re.finditer(r"#import\b", source):
        if mask[match.start()]:
            continue
        line_start = source.rfind("\n", 0, match.start()) + 1
        line_end = source.find("\n", match.end())
        if line_end < 0:
            line_end = len(source)
        if not allowed.fullmatch(active[line_start:line_end]):
            raise ValueError(
                f"{owner.relative_to(root)}: "
                "local and package Typst #import modules are not supported in project conversion"
            )


def _unwrap_latex_fragment(tex: str) -> tuple[str, bool]:
    """Extract the body from an adapter-generated LaTeX document skeleton."""
    begin = re.search(r"\\begin\{document\}", tex)
    end = tex.rfind(r"\end{document}")
    if not begin or end < begin.end():
        return tex, False
    preamble = tex[:begin.start()]
    meaningful = re.sub(r"(?m)^\s*%.*$", "", preamble)
    meaningful = re.sub(r"\\documentclass(?:\[[^]]*\])?\{[^}]*\}", "", meaningful)
    if meaningful.strip():
        raise ValueError("included Typst file generated LaTeX preamble commands; shared preambles are not supported")
    return tex[begin.end():end], True


def _compile_latex_project(files: dict[str, str | bytes], entrypoint: str) -> tuple[bool | None, str]:
    """Use an installed LaTeX engine when available; None means not installed."""
    executables = [("latexmk", ["-pdf", "-interaction=nonstopmode"]),
                   ("pdflatex", ["-interaction=nonstopmode", "-halt-on-error"]),
                   ("lualatex", ["-interaction=nonstopmode", "-halt-on-error"]),
                   ("tectonic", [])]
    selected = next(((shutil.which(name), args, name) for name, args in executables
                     if shutil.which(name)), None)
    if selected is None:
        return None, "no LaTeX compiler is installed; syntax validation was unavailable"
    executable, args, name = selected
    try:
        with tempfile.TemporaryDirectory(prefix="rosetta-latex-project-") as tmp:
            root = Path(tmp)
            for rel, content in files.items():
                target = root / PurePosixPath(rel)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content) if isinstance(content, bytes) else target.write_text(content, encoding="utf-8")
            source = (root / entrypoint).read_text(encoding="utf-8", errors="replace")
            compile_target = root / entrypoint
            # The LaTeX view generated from Typst is a working representation,
            # not a copy of the user's LaTeX preamble. Add the standard support
            # packages needed by constructs Rosetta itself emits, but only to
            # this disposable validation copy (never to the delivered files).
            validation_packages: list[str] = []
            if r"\includegraphics" in source and "graphicx" not in source:
                validation_packages.append(r"\usepackage{graphicx}")
            if r"\mathbb" in source and "amssymb" not in source:
                validation_packages.append(r"\usepackage{amssymb}")
            if (r"\citet" in source or r"\citep" in source or r"\printbibliography" in source) \
                    and "natbib" not in source and "biblatex" not in source:
                validation_packages.append(r"\usepackage{natbib}")
            if r"\printbibliography" in source and "biblatex" not in source:
                validation_packages.append(r"\usepackage[backend=biber,natbib=true]{biblatex}")
            if validation_packages:
                begin_document = source.find(r"\begin{document}")
                if begin_document >= 0:
                    source = (source[:begin_document]
                              + "\n".join(validation_packages) + "\n"
                              + source[begin_document:])
                    compile_target = root / "_rosetta_validation.tex"
                    compile_target.write_text(source, encoding="utf-8")
            if not re.search(r"\\documentclass(?:\[[^]]*\])?\s*\{", source):
                # Raw Typst directives or marked native regions can be
                # intentionally present in the familiar view. They are not
                # valid TeX syntax, so a TeX compiler cannot judge this view;
                # the caller's target-format round-trip/compiler check remains
                # the applicable validator.
                if "#" in source:
                    return None, "view contains target-native Typst directives; LaTeX compilation is not applicable"
                # Typst project conversion can legitimately produce a body
                # fragment (for example, a chapter intended to be \input into
                # a larger document). Validate that fragment in a disposable
                # minimal document, without adding a preamble to the delivered
                # project or changing any staged file.
                has_document = (r"\begin{document}" in source
                                and r"\end{document}" in source)
                preamble = (r"\documentclass{article}" + "\n"
                            + r"\usepackage{amsmath,amssymb,graphicx}" + "\n"
                            + "\n".join(validation_packages) + "\n")
                wrapped = preamble + (source if has_document else
                                      r"\begin{document}" + "\n" + source + "\n" + r"\end{document}")
                compile_target = root / "_rosetta_compile_wrapper.tex"
                compile_target.write_text(wrapped, encoding="utf-8")
            proc = subprocess.run([executable, *args, str(compile_target)], cwd=root,
                                  capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", timeout=90)
            diagnostic = (proc.stderr or proc.stdout).strip()
            # Tectonic can be present as a binary while its default TeX bundle
            # is absent. In that case it may panic while downloading the bundle;
            # that is an unavailable validator, not evidence that this project
            # is invalid. Keep genuine TeX errors as a hard failure.
            lowered = diagnostic.lower()
            if name == "tectonic" and any(marker in lowered for marker in (
                "this bundle isn't cached",
                "couldn't get it from the internet",
                "error sending request for url (https://relay.fullyjustified.net/",
                "error decoding response body",
            )):
                return None, "Tectonic could not obtain its TeX bundle; LaTeX compilation was unavailable"
            if (name == "tectonic" and "for writing" in lowered
                    and any(marker in lowered for marker in (
                        "os error 5", "permission denied", "access denied",
                        "access is denied", "拒绝访问",
                    ))):
                return None, "Tectonic could not write to its local cache; LaTeX compilation was unavailable"
            return proc.returncode == 0, diagnostic
    except Exception as exc:
        return False, f"LaTeX project compile check failed: {exc}"


def convert_typst_project(entrypoint: str | Path, *, pipeline: TypstPipeline | None = None) -> ProjectResult:
    """Project the reachable static Typst ``#include`` tree into LaTeX files.

    Includes, local images and one BibTeX database are resolved inside the
    project root. Conversion is all-or-nothing and output paths preserve the
    source tree. Dynamic includes and symlinks are refused.
    """
    entry = Path(entrypoint).resolve()
    raw_entry = Path(entrypoint)
    if raw_entry.is_symlink() or not entry.is_file() or entry.suffix.lower() != ".typ":
        return ProjectResult(False, errors=["entrypoint must be an existing .typ file"])
    root = entry.parent
    pipe = pipeline or TypstPipeline(verbose=False)
    states: dict[Path, int] = {}
    converted: dict[Path, str] = {}
    assets: set[Path] = set()
    citation_keys: set[str] = set()
    def visit(path: Path) -> None:
        state = states.get(path, 0)
        if state == 1:
            raise ValueError(f"cyclic Typst include detected at {path.relative_to(root)}")
        if state == 2:
            return
        states[path] = 1
        source = path.read_text(encoding="utf-8-sig")
        mask = _typst_mask(source)
        _validate_typst_project_imports(source, root, path)
        include_re = re.compile(r'#include[ \t]*(?:\([ \t]*)?"([^"\r\n]+)"[ \t]*\)?')
        includes = [m for m in include_re.finditer(source) if not mask[m.start()]]
        for match in includes:
            visit(_resolve_typst_ref(root, path, match.group(1)))
        # `image(...)` is commonly nested inside `#figure(...)` without its
        # own leading `#`. Include those static resources in the project map
        # as well as standalone `#image(...)` and `#bibliography(...)` calls.
        for match in re.finditer(
                r'(?<![A-Za-z0-9_])#?(?:image|bibliography)\s*\(\s*"([^"\n]+)"',
                source):
            if not mask[match.start()]:
                asset = Path(match.group(1))
                if asset.is_absolute() or ".." in asset.parts or "\\" in match.group(1):
                    raise ValueError(f"unsafe Typst resource path: {match.group(1)}")
                found = (path.parent / asset).resolve()
                try:
                    found.relative_to(root)
                except ValueError as exc:
                    raise ValueError(f"Typst resource escapes project root: {match.group(1)}") from exc
                if not found.is_file():
                    raise ValueError(f"Typst resource not found: {match.group(1)}")
                assets.add(found)
        for match in re.finditer(r"#cite\s*\(\s*<([A-Za-z0-9_:.+-]+)>", source):
            if not mask[match.start()]:
                citation_keys.add(match.group(1))

        edits: list[tuple[int, int, str]] = []
        markers: dict[str, str] = {}
        for index, match in enumerate(includes):
            marker = f"ROSETTAPROJECTINCLUDE{index:06d}END"
            # Keep the Typst include expression intact while Tylax processes
            # the surrounding document. Replacing the whole expression with
            # a bare token can change the converter's parsing context (for
            # example, an adjacent #figure(image(...)) may acquire an invalid
            # graphic width). Substitute only the static filename, which the
            # translator carries through as text, then restore it as a LaTeX
            # input command below.
            placeholder = marker + ".typ"
            edits.append((match.start(1), match.end(1), placeholder))
            child = _resolve_typst_ref(root, path, match.group(1))
            child_tex = child.relative_to(root).with_suffix(".tex")
            current_tex = path.relative_to(root).with_suffix(".tex")
            rel = Path(os.path.relpath(child_tex, current_tex.parent)).with_suffix("").as_posix()
            markers[placeholder] = f"\\input{{{rel}}}"
        image_re = re.compile(r'#image\s*\(\s*"([^"\n]+)"\s*(?:,\s*([^)]*))?\)')
        for index, match in enumerate(image_re.finditer(source)):
            if mask[match.start()]:
                continue
            image_path = Path(match.group(1))
            if image_path.is_absolute() or ".." in image_path.parts or "\\" in match.group(1):
                raise ValueError(f"unsafe Typst image path: {match.group(1)}")
            latex_options: list[str] = []
            seen_options: set[str] = set()
            for item in (match.group(2) or "").split(","):
                if not item.strip():
                    continue
                if ":" not in item:
                    raise ValueError(f"{path.relative_to(root)}: unsupported Typst image option {item!r}")
                key, value = (part.strip() for part in item.split(":", 1))
                if key not in {"width", "height"} or key in seen_options:
                    raise ValueError(f"{path.relative_to(root)}: unsupported or duplicate Typst image option {key!r}")
                seen_options.add(key)
                latex_options.append(f"{key}={_typst_graphic_length(value)}")
            marker = f"ROSETTAPROJECTIMAGE{index:06d}END"
            edits.append((match.start(), match.end(), marker))
            current_tex = path.relative_to(root).with_suffix(".tex")
            relative_image = Path(os.path.relpath(image_path, current_tex.parent)).as_posix()
            options = "[" + ",".join(latex_options) + "]" if latex_options else ""
            markers[marker] = f"\\includegraphics{options}{{{relative_image}}}"
        for start, end, replacement in sorted(edits, reverse=True):
            source = source[:start] + replacement + source[end:]
        marker = getattr(pipe, "mark_unrepresentable", None)
        if marker:
            source, _ = marker(
                source,
                # Citations, bibliography, figures and images have project
                # conversion paths of their own; protect only directives whose
                # behavior has no mapped LaTeX representation here.
                directive_names={"set", "show", "let", "context", "import"},
            )
        result = pipe.new_to_old(source, filepath=str(path))
        if not result.success:
            raise ValueError(f"{path.relative_to(root)}: {'; '.join(result.errors)}")
        output = _normalise_tylax_figure_widths(result.content)
        for marker, replacement in markers.items():
            if output.count(marker) != 1:
                raise ValueError(f"{path.relative_to(root)}: Typst include marker was lost or duplicated")
            output = output.replace(marker, replacement, 1)
        if path != entry:
            output, _wrapped = _unwrap_latex_fragment(output)
        converted[path] = output
        states[path] = 2

    try:
        visit(entry)
    except (OSError, UnicodeError, ValueError) as exc:
        return ProjectResult(False, errors=[str(exc)])
    files: dict[str, str | bytes] = {
        path.relative_to(root).with_suffix(".tex").as_posix(): text
        for path, text in converted.items()
    }
    for asset in assets:
        files[asset.relative_to(root).as_posix()] = asset.read_bytes()
    if citation_keys:
        bibs = [content for name, content in files.items()
                if name.lower().endswith(".bib") and isinstance(content, bytes)]
        if not bibs:
            return ProjectResult(False, errors=["Typst citations exist but no project .bib database was found"])
        known = set().union(*(set(re.findall(rb"@\w+\s*\{\s*([^,\s]+)", data)) for data in bibs))
        missing = sorted(key for key in citation_keys if key.encode() not in known)
        if missing:
            return ProjectResult(False, errors=["Typst citation keys missing from .bib: " + ", ".join(missing)])
    compiler_result, diagnostic = _compile_latex_project(files, entry.relative_to(root).with_suffix(".tex").as_posix())
    warnings = []
    if compiler_result is False:
        return ProjectResult(False, errors=["translated LaTeX project failed compilation: " + diagnostic])
    if compiler_result is None:
        # Even without a local TeX engine, run the complete LaTeX tree through
        # the forward project path and Typst compiler. This cannot prove TeX
        # compilation, but it catches broken include/resource graphs and
        # artifacts that cannot be projected back to a compilable Typst tree.
        try:
            with tempfile.TemporaryDirectory(prefix="rosetta-latex-roundtrip-") as tmp:
                stage = Path(tmp)
                for rel, content in files.items():
                    target = stage / PurePosixPath(rel)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(content) if isinstance(content, bytes) else target.write_text(content, encoding="utf-8")
                check = convert_latex_project(stage / entry.relative_to(root).with_suffix(".tex"), pipeline=pipe)
            if not check.success:
                return ProjectResult(False, errors=["LaTeX project failed round-trip validation: "
                                                    + "; ".join(check.errors)])
            warnings.append(diagnostic + "; forward round-trip and Typst project compilation passed")
        except (OSError, ValueError) as exc:
            return ProjectResult(False, errors=[f"LaTeX project round-trip validation failed: {exc}"])
    return ProjectResult(True, files=files, warnings=warnings,
                         entrypoint=entry.relative_to(root).with_suffix(".tex").as_posix())
