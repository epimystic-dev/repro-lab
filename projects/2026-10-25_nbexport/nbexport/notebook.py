"""Notebook parsing and export.

A Jupyter .ipynb file is JSON. The schema is public (nbformat v4) and
every field this module reads is documented. Parsing is deliberately
tolerant: a non-conforming field becomes a finding, not a crash.

Public spec sources paraphrased (never vendored):

  - nbformat v4 notebook schema (jupyter.org/nbformat docs): the
    top-level keys ``cells``, ``metadata``, ``nbformat`` and
    ``nbformat_minor``; the cell keys ``cell_type``, ``source``,
    ``execution_count`` and ``outputs``.
  - nbformat metadata keys ``kernelspec`` and ``language_info``.

A clean run means the notebook's execution record is internally
consistent against the named checklist. It never guarantees that a
top-to-bottom execution would succeed or produce the recorded outputs.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from . import _jsonguard


@dataclass
class CodeCell:
    index: int                       # 0-based position in file order
    source: str                      # joined source lines
    execution_count: Optional[int]   # None if never-run or cleared
    metadata: Dict[str, Any] = field(default_factory=dict)
    outputs: List[Any] = field(default_factory=list)
    raw: Dict[str, Any] = field(default_factory=dict)

    def is_empty(self) -> bool:
        return not self.source.strip()


@dataclass
class Notebook:
    code_cells: List[CodeCell] = field(default_factory=list)
    kernel_name: Optional[str] = None
    language_name: Optional[str] = None
    nbformat: Optional[int] = None
    nbformat_minor: Optional[int] = None
    parse_error: Optional[str] = None


def _join_source(src: Any) -> str:
    if isinstance(src, list):
        return "".join(x for x in src if isinstance(x, str))
    if isinstance(src, str):
        return src
    return ""


def read_text(path: str) -> str:
    """The text of a notebook file, without a leading byte-order mark.

    JSON files are UTF-8. Other bytes raise UnicodeDecodeError: a
    replacement character would change the author's text in the exported
    script without a word.
    """
    with open(path, "r", encoding="utf-8-sig") as f:
        return f.read()


def parse_notebook(content: str) -> Notebook:
    nb = Notebook()
    try:
        obj = _jsonguard.loads(content)
    except ValueError as e:
        nb.parse_error = "invalid JSON: " + str(e)
        return nb
    if not isinstance(obj, dict):
        nb.parse_error = "top-level is not a JSON object"
        return nb
    nb.nbformat = obj.get("nbformat") if isinstance(
        obj.get("nbformat"), int) else None
    nb.nbformat_minor = obj.get("nbformat_minor") if isinstance(
        obj.get("nbformat_minor"), int) else None
    if nb.nbformat != 4:
        nb.parse_error = "nbformat is " + (
            "missing" if "nbformat" not in obj
            else "not 4" if nb.nbformat is None
            else str(nb.nbformat) + ", not 4")
        return nb
    meta = obj.get("metadata") or {}
    if isinstance(meta, dict):
        ks = meta.get("kernelspec") or {}
        if isinstance(ks, dict):
            nb.kernel_name = ks.get("name") if isinstance(
                ks.get("name"), str) else None
        li = meta.get("language_info") or {}
        if isinstance(li, dict):
            nb.language_name = li.get("name") if isinstance(
                li.get("name"), str) else None
    if "cells" not in obj:
        nb.parse_error = "cells is missing"
        return nb
    cells = obj["cells"]
    if not isinstance(cells, list):
        nb.parse_error = "cells is not a list"
        return nb
    for i, c in enumerate(cells):
        if not isinstance(c, dict):
            continue
        if c.get("cell_type") != "code":
            continue
        ec = c.get("execution_count")
        if not (ec is None or isinstance(ec, int)):
            ec = None
        nb.code_cells.append(CodeCell(
            index=i,
            source=_join_source(c.get("source")),
            execution_count=ec,
            metadata=c.get("metadata") or {},
            outputs=c.get("outputs") or [],
            raw=c,
        ))
    return nb


# IPython-only line idioms that are SyntaxErrors under plain Python.
# ``?`` and ``??`` function as help operators in both prefix (``?x``,
# ``??x``) and suffix (``x?``, ``x??``) positions; both forms raise
# SyntaxError when fed to ``ast.parse``. The suffix regex matches only
# when the whole line is a dotted identifier chain followed by ``?`` or
# ``??`` so that strings like ``x = 'what?'`` and trailing-comment lines
# like ``x # done?`` do not trip the rule.
_TRAILING_HELP_RE = re.compile(
    r"^\s*[^\W\d]\w*(?:\.[^\W\d]\w*)*(\?\??)\s*$"
)


def classify_ipython_line(line: str) -> Optional[Tuple[str, str, str]]:
    """Classify one source line as an IPython-only idiom, or None.

    Returns a ``(marker, kind, position)`` triple when ``line`` carries
    a line magic, a shell escape, or an IPython help operator in either
    prefix or suffix position; ``position`` is the phrase ``"starts
    with"`` or ``"ends with"`` so a caller can compose a readable
    message. Only a line that starts a new statement can be such an
    idiom; ``export.render_cell`` knows which lines do. The classifier is
    deliberately conservative: an operator that merely appears inside a
    string literal or a comment does not match.
    """
    stripped = line.lstrip()
    if not stripped:
        return None
    if stripped.startswith("%"):
        return ("%", "line magic", "starts with")
    if stripped.startswith("!"):
        return ("!", "shell command", "starts with")
    if stripped.startswith("?"):
        return ("?", "IPython help operator", "starts with")
    m = _TRAILING_HELP_RE.match(line)
    if m:
        return (m.group(1), "IPython help operator", "ends with")
    return None


__all__ = [
    "CodeCell",
    "Notebook",
    "read_text",
    "parse_notebook",
    "classify_ipython_line",
]
