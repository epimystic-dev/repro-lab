"""Which names a notebook reads before any cell has defined them.

Every cell is rendered as plain Python first and then read as a syntax
tree, one top-level statement after the other. Scopes follow Python:
comprehension variables, class attributes and the locals of a function
are not notebook names. The body of a function counts where a cell calls
the function by its name, not where it is defined, because it is common
to define a helper before the import that it needs. Calling a generator
or an ``async`` function does not run its body, so that one counts where
the call is awaited or looped over with ``for``. A lambda, a method and a
function that is only passed on are not followed.

Text that is not Python, such as ``%time df = load()`` or a cell that
does not parse, may define any name that it mentions. Such a name is
never reported afterwards.
"""

from __future__ import annotations

import ast
import builtins
import re
import symtable
import warnings
from dataclasses import dataclass, field
from typing import (
    Dict, FrozenSet, Iterator, List, NamedTuple, Sequence, Set, Tuple,
)

from .export import PYTHON_CELL_MAGICS, RenderedCell, render_cell
from .notebook import CodeCell


# Built-in names, and the names that the notebook itself provides.
_PROVIDED = frozenset(dir(builtins)) | {
    "display", "get_ipython", "In", "Out", "_", "__", "___", "exit",
    "quit",
}

# Cell magics whose body goes to another program or into the page or a
# file, and package managers: their text defines no notebook name.
_DEFINES_NOTHING = frozenset({
    "bash", "sh", "cmd", "script", "writefile", "html", "javascript", "js",
    "latex", "markdown", "svg", "perl", "ruby", "python", "python2",
    "python3", "pypy", "pip", "conda", "mamba", "uv",
})

_WORD = re.compile(r"[^\W\d]\w*")

# Fields of a syntax tree that a plain run need not evaluate. Whether
# annotations are evaluated depends on the version of Python.
_NOT_EVALUATED = ("annotation", "returns", "type_params")

_COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp,
                   ast.GeneratorExp)
_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)

# Statements and expressions that run the generator or coroutine in the
# given field.
_DRIVERS = {ast.Await: "value", ast.YieldFrom: "value",
            ast.For: "iter", ast.AsyncFor: "iter"}


class Body(NamedTuple):
    """The body of a function."""

    reads: FrozenSet[str]    # the notebook names that it reads
    lazy: bool               # a call alone does not run it


@dataclass
class Names:
    """What one top-level statement does with notebook names."""

    reads: Set[str] = field(default_factory=set)
    calls: Set[str] = field(default_factory=set)
    # Called where the generator or coroutine runs at once.
    driven: Set[str] = field(default_factory=set)
    defines: Set[str] = field(default_factory=set)
    # Bound inside the statement before it may read them.
    own: Set[str] = field(default_factory=set)
    # Bound through ``global`` in the body of a function.
    shared: Set[str] = field(default_factory=set)
    functions: Dict[str, Body] = field(default_factory=dict)


@dataclass
class CellNames:
    statements: List[Names] = field(default_factory=list)
    # Names that text other than Python may have defined.
    possible: Set[str] = field(default_factory=set)
    # %%timeit runs its body in a namespace of its own.
    lasting: bool = True


def _look(node: ast.AST) -> Tuple[List[str], List[str], List[ast.AST]]:
    """Names that ``node`` itself reads and binds, and its children."""
    if isinstance(node, ast.Name):
        if isinstance(node.ctx, ast.Load):
            return [node.id], [], []
        return [], [node.id] if isinstance(node.ctx, ast.Store) else [], []
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        return [], [a.asname or a.name.split(".", 1)[0]
                    for a in node.names if a.name != "*"], []
    if isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name):
        # ``x += 1`` needs an x that exists already.
        return [node.target.id], [], [node.value]
    if isinstance(node, ast.AnnAssign) and node.value is None:
        # ``x: int`` defines nothing.
        return [], [], ([] if isinstance(node.target, ast.Name)
                        else [node.target])
    if type(node).__name__ == "TypeAlias":
        return [], [node.name.id], []
    binds: List[str] = []
    if isinstance(node, _FUNCTIONS + (ast.ClassDef,)):
        binds = [node.name]
    elif type(node).__name__ in ("MatchAs", "MatchStar", "MatchMapping"):
        name = getattr(node, "name", None) or getattr(node, "rest", None)
        binds = [name] if name else []
    children: List[ast.AST] = []
    for key, value in ast.iter_fields(node):
        if key in _NOT_EVALUATED:
            continue
        for item in value if isinstance(value, list) else [value]:
            if isinstance(item, ast.AST):
                children.append(item)
    return [], binds, children


def _tables(table: symtable.SymbolTable) -> Iterator[symtable.SymbolTable]:
    todo = list(table.get_children())
    while todo:
        table = todo.pop()
        yield table
        todo.extend(table.get_children())


def _defaults(node: ast.AST) -> List[ast.AST]:
    """The parts of a function that run where it is defined."""
    args = node.args
    return ([d for d in args.defaults + args.kw_defaults if d is not None]
            + getattr(node, "decorator_list", []))


def _is_lazy(node: ast.AST) -> bool:
    """True for a generator function and for an ``async`` function."""
    if isinstance(node, ast.AsyncFunctionDef):
        return True
    todo: List[ast.AST] = list(node.body)
    while todo:
        inner = todo.pop()
        if isinstance(inner, (ast.Yield, ast.YieldFrom)):
            return True
        if isinstance(inner, _FUNCTIONS + (ast.Lambda,)):
            todo.extend(_defaults(inner))
        else:
            todo.extend(ast.iter_child_nodes(inner))
    return False


def _driven(node: ast.AST) -> Set[str]:
    """The function whose generator or coroutine ``node`` runs."""
    call = getattr(node, _DRIVERS.get(type(node), ""), None)
    if isinstance(call, ast.Call) and isinstance(call.func, ast.Name):
        return {call.func.id}
    return set()


def _function_names(node: ast.AST, lines: Sequence[str]
                    ) -> Tuple[FrozenSet[str], FrozenSet[str]]:
    """Notebook names that the body of a function reads and binds.

    A nested function is read where the body calls it by its name. A
    decorator that only returns its wrapper has not run it yet.
    """
    reads: Set[str] = set()
    binds: Set[str] = set()
    called: Set[str] = set()
    driven: Set[str] = set()
    lazy: Set[str] = set()
    nested: Dict[str, List[ast.AST]] = {}
    todo: List[ast.AST] = list(node.body)
    while todo:
        inner = todo.pop()
        found = _look(inner)
        reads.update(found[0])
        driven |= _driven(inner)
        if isinstance(inner, _FUNCTIONS):
            if _is_lazy(inner):
                lazy.add(inner.name)
            nested.setdefault(inner.name, []).extend(inner.body)
            todo.extend(_defaults(inner))
        elif isinstance(inner, ast.Lambda):
            todo.extend(_defaults(inner))
        else:
            todo.extend(found[2])
        if isinstance(inner, ast.Call) and isinstance(inner.func, ast.Name):
            called.add(inner.func.id)
        if not todo:
            for name in (called - (lazy - driven)) & set(nested):
                todo.extend(nested.pop(name))
    todo = list(node.body)
    while todo:
        found = _look(todo.pop())
        binds.update(found[1])
        todo.extend(found[2])
    # The symbol table knows which of them are global. It gets this one
    # function, so that a top-level ``await`` elsewhere does not matter.
    source = "\n".join(
        lines[node.lineno - 1:node.end_lineno])
    if node.col_offset:
        source = "if 1:\n" + source
    shared: Set[str] = set()
    declared: Set[str] = set()
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            table = symtable.symtable(source, "<cell>", "exec")
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return frozenset(), frozenset()
    for inner in _tables(table):
        for symbol in inner.get_symbols():
            if symbol.is_global():
                shared.add(symbol.get_name())
            if symbol.is_declared_global():
                declared.add(symbol.get_name())
    return frozenset(reads & shared), frozenset(binds & declared)


def _scan(nodes: Sequence[ast.AST], lines: Sequence[str]) -> Names:
    """Collect the names of ``nodes`` at the top level of their scope."""
    out = Names()
    # Each entry carries the comprehension variables that are in sight.
    todo: List[Tuple[ast.AST, FrozenSet[str]]] = [
        (node, frozenset()) for node in nodes]
    while todo:
        node, hidden = todo.pop()
        reads, binds, children = _look(node)
        out.reads.update(n for n in reads if n not in hidden)
        out.defines.update(n for n in binds if n not in hidden)
        out.driven |= _driven(node)
        if isinstance(node, _FUNCTIONS + (ast.Lambda,)):
            children = _defaults(node)
        if isinstance(node, _FUNCTIONS):
            body_reads, body_shares = _function_names(node, lines)
            out.functions[node.name] = Body(body_reads, _is_lazy(node))
            out.shared.update(body_shares)
        elif isinstance(node, ast.ClassDef):
            children = (node.bases + [k.value for k in node.keywords]
                        + node.decorator_list)
            inner = _scan(node.body, lines)
            local = (inner.defines - inner.shared) | inner.own
            out.reads.update(inner.reads - local)
            out.calls.update(inner.calls - local)
            out.driven.update(inner.driven - local)
            out.shared.update(inner.shared)
        if isinstance(node, _FUNCTIONS + (ast.ClassDef,)):
            out.calls.update(d.id for d in node.decorator_list
                             if isinstance(d, ast.Name))
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id not in hidden:
                out.calls.add(node.func.id)
        elif isinstance(node, ast.NamedExpr):
            out.own.add(node.target.id)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            # Bound for the handler only, and deleted after it.
            out.own.add(node.name)
        elif isinstance(node, _COMPREHENSIONS):
            # Only the first iterable is evaluated outside.
            todo.append((node.generators[0].iter, hidden))
            for part in node.generators:
                for target in ast.walk(part.target):
                    if (isinstance(target, ast.Name)
                            and isinstance(target.ctx, ast.Store)):
                        hidden = hidden | {target.id}
            children = [getattr(node, key) for key in ("elt", "key", "value")
                        if getattr(node, key, None) is not None]
            for i, part in enumerate(node.generators):
                children += [part.target] + part.ifs
                children += [part.iter] if i else []
        todo.extend((child, hidden) for child in children)
    # When the function runs is not followed, so its cell counts.
    out.defines |= out.shared
    return out


def _possible_names(cell: CodeCell, rendered: RenderedCell) -> Set[str]:
    if not rendered.parses:
        return set(_WORD.findall(cell.source))
    out: Set[str] = set()
    for line in rendered.ipython_lines:
        if not line.marker.startswith("%"):
            continue
        text = line.text[line.text.index(line.marker) + len(line.marker):]
        name, *words = _WORD.findall(text) or [""]
        if line.marker == "%%" or name not in _DEFINES_NOTHING:
            out.update(words)
    for name in rendered.cell_magics[-1:]:
        if name not in PYTHON_CELL_MAGICS and name not in _DEFINES_NOTHING:
            out.update(_WORD.findall(cell.source))
    return out


def cell_names(cell: CodeCell) -> CellNames:
    """What a cell reads and defines, one entry per top-level statement."""
    rendered = render_cell(cell.source)
    out = CellNames(possible=_possible_names(cell, rendered),
                    lasting="timeit" not in rendered.cell_magics)
    if not rendered.parses:
        return out
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        tree = ast.parse(rendered.text)
    lines = rendered.text.split("\n")
    for node in tree.body:
        names = _scan([node], lines)
        if not isinstance(node, _FUNCTIONS + (ast.ClassDef,)) and (
                hasattr(node, "body") or hasattr(node, "cases")):
            # Which branch of a compound statement runs first is unknown.
            names.own |= names.defines
        out.statements.append(names)
    return out


def used_before_definition(cells: Sequence[CodeCell]
                           ) -> List[Tuple[str, CodeCell, CodeCell]]:
    """``(name, cell that reads it, later cell that defines it)``.

    ``cells`` are executed cells in the order of their execution counts.
    """
    records = [(cell, cell_names(cell)) for cell in cells]
    definers: Dict[str, List[CodeCell]] = {}
    for cell, names in records:
        if names.lasting:
            for name in set().union(*(s.defines for s in names.statements)):
                definers.setdefault(name, []).append(cell)
    out: List[Tuple[str, CodeCell, CodeCell]] = []
    known: Set[str] = set()
    functions: Dict[str, Body] = {}
    for cell, names in records:
        known |= names.possible
        seen, callable_here = known, functions
        if not names.lasting:
            seen, callable_here = set(known), dict(functions)
        missing: Set[str] = set()
        for statement in names.statements:
            reads = set(statement.reads)
            for name in statement.calls:
                if name in statement.own and name in statement.functions:
                    body = statement.functions[name]
                else:
                    body = callable_here.get(name)
                if body and (not body.lazy or name in statement.driven):
                    reads |= body.reads
            missing |= reads - seen - statement.own
            seen |= statement.defines
            for name in statement.defines:
                callable_here.pop(name, None)
            callable_here.update(statement.functions)
        for name in sorted(missing - _PROVIDED):
            for other in definers.get(name, []):
                if other is cell:
                    continue
                count = cell.execution_count or 0
                other_count = other.execution_count or 0
                if other_count > count:
                    out.append((name, cell, other))
                if other_count >= count:
                    # With equal counts the order is not recorded.
                    break
    return out


__all__ = ["Names", "CellNames", "cell_names", "used_before_definition"]
