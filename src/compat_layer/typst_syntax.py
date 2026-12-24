"""Small lexical helpers shared by Typst project and document adapters."""

from __future__ import annotations

import re


def typst_let_names(text: str) -> set[str]:
    """Find line-initial names bound by active Typst ``#let`` statements."""
    mask = mask_typst_noncode(text)
    active = "".join(
        char if char in "\r\n" or not mask[index] else " "
        for index, char in enumerate(text)
    )
    return set(re.findall(
        r"(?m)^[ \t]*#let[ \t]+([A-Za-z_][A-Za-z0-9_-]*)[ \t]*(?=[(=])",
        active,
    ))


def mask_typst_noncode(text: str) -> list[bool]:
    """Return a character mask for Typst comments, strings, and raw text.

    This is deliberately a lexical mask, not a parser. It prevents the project
    scanner and document adapter from treating examples inside comments,
    strings, or backtick-delimited raw text as executable Typst syntax.
    """
    masked = [False] * len(text)
    i = 0
    while i < len(text):
        if masked[i]:
            i += 1
            continue
        prefix = text[text.rfind("\n", 0, i) + 1:i].rstrip()
        if text[i] == '"' and prefix and prefix[-1] in "=(:,[{":
            start = i
            i += 1
            while i < len(text):
                if text[i] == "\\":
                    i += 2
                    continue
                if text[i] == '"':
                    i += 1
                    break
                i += 1
            end = min(i, len(text))
            masked[start:end] = [True] * (end - start)
            continue
        if text[i] == "`":
            start = i
            while i < len(text) and text[i] == "`":
                i += 1
            delimiter = i - start
            if delimiter == 2:
                masked[start:i] = [True, True]
                continue
            search = i
            found = False
            while search < len(text):
                candidate = text.find("`", search)
                if candidate < 0:
                    break
                end = candidate
                while end < len(text) and text[end] == "`":
                    end += 1
                if end - candidate == delimiter:
                    i = end
                    found = True
                    break
                search = end
            if not found:
                i = len(text)
            masked[start:i] = [True] * (i - start)
            continue
        if text.startswith("//", i):
            end = text.find("\n", i)
            if end < 0:
                end = len(text)
            masked[i:end] = [True] * (end - i)
            i = end
            continue
        if text.startswith("/*", i):
            start = i
            depth = 1
            i += 2
            while i < len(text) and depth:
                if text.startswith("/*", i):
                    depth += 1
                    i += 2
                elif text.startswith("*/", i):
                    depth -= 1
                    i += 2
                else:
                    i += 1
            masked[start:i] = [True] * (i - start)
            continue
        i += 1
    return masked
