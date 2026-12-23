"""Which families are seeded at each point of a file.

Five steps:

  1. Split the file into scopes: the module and every function, method
     and nested function. A class body belongs to the scope around it,
     and so do lambda bodies and comprehensions.
  2. List the events of each scope in evaluation order: seeding calls,
     sampling calls and calls to functions of this file. Branches, loops
     and ``try`` blocks count as executed once, in source order.
  3. Work out what each function seeds, including through the functions
     it calls.
  4. Work out what is seeded when each function starts: whatever is
     seeded at every place that calls it or passes it on. A function that
     nothing in the file calls starts with everything that running the
     file as a script would seed.
  5. Walk each scope again from that start and record, for every sampling
     call, what is seeded at that point.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
from typing import (
    Callable, Dict, FrozenSet, Iterable, List, Optional, Set, Tuple,
)

from .families import (
    ALL_RNG,
    FAMILIES,
    GENERATOR_CALLS,
    RESEEDABLE_GENERATORS,
    SCOPED_SEEDING,
    SEEDED_FAMILIES,
    SEEDING_CALL_SEED_PARAM,
    SEEDS_WITHOUT_VALUE,
    TORCH_CPU,
    TORCH_CUDA,
)


State = FrozenSet[str]
_NOTHING: State = frozenset()
_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
_COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
# What a generator is bound to: (scope, name), or (None, attribute).
_Holder = Tuple[Optional["_Names"], str]


# ---------------------------------------------------------------------------
# Names. Python binds a name for a whole scope, so every binding has to be
# known before the first use can be resolved.
# ---------------------------------------------------------------------------

class _Names:
    """The names bound in one lexical scope."""

    def __init__(self, parent: Optional["_Names"], kind: str):
        self.parent = parent
        self.kind = kind            # module, function, class or inline
        self.imports: Dict[str, List[str]] = {}
        self.functions: Dict[str, List[int]] = {}
        self.classes: Dict[str, List[ast.ClassDef]] = {}
        self.bound: Set[str] = set()
        self.redirects: Dict[str, "_Names"] = {}

    def target(self, name: str) -> "_Names":
        """The scope that an assignment to ``name`` written here binds."""
        scope = self
        while scope.kind == "inline" and name not in scope.bound:
            scope = scope.parent    # := inside a comprehension
        return scope.redirects.get(name, scope)

    def owner(self, name: str) -> Optional["_Names"]:
        """The scope that a use of ``name`` written here refers to."""
        scope: Optional[_Names] = self
        while scope is not None:
            if name in scope.redirects:
                return scope.redirects[name]
            if name in scope.bound and (
                scope is self or scope.kind != "class"
            ):
                return scope
            scope = scope.parent
        return None


def import_bindings(node: ast.AST) -> List[Tuple[str, str]]:
    """(local name, canonical dotted path) for one import statement.

    A relative import keeps its leading dots, so ``from .random import x``
    is never taken for the standard library.
    """
    out: List[Tuple[str, str]] = []
    if isinstance(node, ast.Import):
        for alias in node.names:
            # "import a.b" without asname binds "a".
            top = alias.name.split(".")[0]
            out.append((alias.asname or top,
                        alias.name if alias.asname else top))
    elif isinstance(node, ast.ImportFrom):
        prefix = "." * node.level + (node.module + "." if node.module else "")
        for alias in node.names:
            out.append((alias.asname or alias.name, prefix + alias.name))
    return out


# ---------------------------------------------------------------------------
# Scopes and events.
# ---------------------------------------------------------------------------

@dataclass
class Event:
    kind: str                       # seed, sample, call, enter or exit
    node: Optional[ast.Call] = None
    dotted: str = ""
    families: State = _NOTHING
    # kind "call": (function index, whether its seeds count).
    targets: List[Tuple[int, bool]] = field(default_factory=list)
    # kind "sample": what is seeded here (step 5).
    seeded: State = _NOTHING
    # This function had already seeded one family twice.
    after_reseed: bool = False


@dataclass
class Site:
    """One seeding call, or one call that creates a generator or key."""
    node: ast.Call
    dotted: str
    families: State
    establishes_seed: bool
    reseeds: bool = False


@dataclass
class Scope:
    name: str
    node: ast.AST
    names: _Names
    is_module: bool = False
    is_method: bool = False
    events: List[Event] = field(default_factory=list)
    sites: List[Site] = field(default_factory=list)


@dataclass
class Flow:
    scopes: List[Scope]
    # A generator or key made in this file is used in this file.
    uses_generator: bool = False


class _Binder:
    """Step 1: find the scopes and the names bound in each of them."""

    def __init__(self, tree: ast.Module):
        self.module = _Names(None, "module")
        self.scopes = [Scope("<module>", tree, self.module, is_module=True)]
        self.names_of: Dict[ast.AST, _Names] = {}
        self.methods: Dict[str, List[int]] = {}
        self._each(tree.body, self.module)

    def _each(self, nodes: Iterable[ast.AST], names: _Names) -> None:
        for node in nodes:
            self._visit(node, names)

    def _open(self, node: ast.AST, names: _Names, kind: str) -> _Names:
        inner = self.names_of[node] = _Names(names, kind)
        return inner

    def _parameters(
        self, args: ast.arguments, names: _Names, inner: _Names,
    ) -> None:
        self._each(_defaults(args), names)
        for a in args.posonlyargs + args.args + args.kwonlyargs:
            inner.bound.add(a.arg)
        for extra in (args.vararg, args.kwarg):
            if extra is not None:
                inner.bound.add(extra.arg)

    def _visit(self, node: ast.AST, names: _Names) -> None:
        if isinstance(node, _FUNCTIONS):
            target = names.target(node.name)
            target.bound.add(node.name)
            index = len(self.scopes)
            target.functions.setdefault(node.name, []).append(index)
            is_method = names.kind == "class"
            if is_method:
                self.methods.setdefault(node.name, []).append(index)
            self._each(node.decorator_list, names)
            inner = self._open(node, names, "function")
            self.scopes.append(
                Scope(node.name, node, inner, is_method=is_method))
            self._parameters(node.args, names, inner)
            self._each(node.body, inner)
        elif isinstance(node, ast.Lambda):
            inner = self._open(node, names, "function")
            self._parameters(node.args, names, inner)
            self._visit(node.body, inner)
        elif isinstance(node, ast.ClassDef):
            target = names.target(node.name)
            target.bound.add(node.name)
            target.classes.setdefault(node.name, []).append(node)
            self._each(node.decorator_list, names)
            self._each(node.bases, names)
            self._each(node.keywords, names)
            self._each(node.body, self._open(node, names, "class"))
        elif isinstance(node, _COMPREHENSIONS):
            inner = self._open(node, names, "inline")
            for gen in node.generators:
                for n in ast.walk(gen.target):
                    if isinstance(n, ast.Name) and isinstance(
                        n.ctx, ast.Store,
                    ):
                        inner.bound.add(n.id)
            self._visit(node.generators[0].iter, names)
            for i, gen in enumerate(node.generators):
                if i:
                    self._visit(gen.iter, inner)
                self._each(gen.ifs, inner)
            self._each(_elements(node), inner)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for local, dotted in import_bindings(node):
                target = names.target(local)
                target.bound.add(local)
                target.imports.setdefault(local, []).append(dotted)
        elif isinstance(node, ast.Global):
            for name in node.names:
                names.redirects[name] = self.module
        elif isinstance(node, ast.Nonlocal):
            for name in node.names:
                owner = names.parent.owner(name) if names.parent else None
                if owner is not None:
                    names.redirects[name] = owner
        elif isinstance(node, ast.Name):
            if not isinstance(node.ctx, ast.Load):
                names.target(node.id).bound.add(node.id)
        else:
            # except ... as name, and the captures of a match statement.
            for attr in ("name", "rest"):
                name = getattr(node, attr, None)
                if isinstance(name, str):
                    names.target(name).bound.add(name)
            self._each(ast.iter_child_nodes(node), names)


def _defaults(args: ast.arguments) -> List[ast.expr]:
    return args.defaults + [d for d in args.kw_defaults if d is not None]


def _elements(node: ast.AST) -> List[ast.expr]:
    if isinstance(node, ast.DictComp):
        return [node.key, node.value]
    return [node.elt]


def is_none(node: ast.AST) -> bool:
    """True if ``node`` is the literal ``None``."""
    return isinstance(node, ast.Constant) and node.value is None


def _establishes_seed(
    call: ast.Call, dotted: str, declared: bool,
) -> bool:
    """Decide whether a known seeding call supplies a reproducible seed.

    Returns False for calls with no seed argument (``np.random.seed()``,
    ``np.random.default_rng()``) and for calls that pass the literal
    ``None`` either positionally or via the seed keyword. In those cases
    the stdlib / NumPy docs say the RNG state is initialised from fresh
    system entropy, which defeats reproducibility. Any other first
    positional argument (a variable, call expression, attribute, starred
    expression, or non-None literal) is treated as establishing a seed -
    the analyzer cannot evaluate expressions, and the common pattern is
    ``seed = int(os.environ["SEED"])`` followed by ``np.random.seed(seed)``.

    A helper ``declared`` with --seeding-call may have a default seed, so
    calling it without a value counts.
    """
    if dotted in SEEDS_WITHOUT_VALUE and not declared:
        return True
    param_name = SEEDING_CALL_SEED_PARAM.get(dotted, "seed")
    for kw in call.keywords:
        if kw.arg == param_name:
            return not is_none(kw.value)
    if call.args:
        return not is_none(call.args[0])
    return declared


def _own_seed_method_gets_a_value(call: ast.Call) -> bool:
    """The same decision for ``generator.seed(...)``. The parameter is ``a``
    for ``random.Random`` and ``seed`` for ``RandomState``.
    """
    values = call.args[:1] + [
        kw.value for kw in call.keywords if kw.arg in ("a", "seed")
    ]
    return any(not is_none(value) for value in values)


def _first_argument_is_none(call: ast.Call, function: Scope) -> bool:
    if call.args:
        return is_none(call.args[0])
    args = function.node.args
    names = [a.arg for a in args.posonlyargs + args.args]
    static = any(
        isinstance(d, ast.Name) and d.id == "staticmethod"
        for d in function.node.decorator_list
    )
    if function.is_method and not static:
        names = names[1:]
    return any(
        kw.arg == name and is_none(kw.value)
        for name in names[:1] for kw in call.keywords
    )


class _Collector(ast.NodeVisitor):
    """Step 2: list the events of every scope in evaluation order."""

    def __init__(
        self, binder: _Binder, declared: Dict[str, FrozenSet[str]],
    ):
        self.binder = binder
        self.declared = declared
        self.seeding = {**SEEDED_FAMILIES, **declared}
        self.scoped = {
            k: v for k, v in SCOPED_SEEDING.items() if k not in declared
        }
        self.known = (
            set(self.seeding) | set(self.scoped) | GENERATOR_CALLS | ALL_RNG
        )
        # Names and attributes that are read somewhere, and those that a
        # generator was assigned to.
        self.reads: Set[_Holder] = set()
        self.generator_names: Set[_Holder] = set()
        # Those that a .seed(value) call is made on, and the generators
        # that were created without a seed but can be seeded that way.
        self.seeded_names: Set[_Holder] = set()
        self.unseeded: List[Tuple[Site, Set[_Holder]]] = []
        self.assigned: Dict[ast.AST, List[ast.expr]] = {}
        self.uses_generator = False
        for scope in binder.scopes:
            self.scope = scope
            self.names = scope.names
            self.times_seeded: Dict[str, int] = {}
            for node in scope.node.body:
                self.visit(node)
        if self.generator_names & self.reads:
            self.uses_generator = True
        for site, holders in self.unseeded:
            if holders & self.seeded_names:
                site.establishes_seed = True

    # - Resolution -------------------------------------------------------

    def _dotted(self, node: ast.AST) -> List[str]:
        """The canonical paths of an attribute/name chain that starts at
        an imported name; empty for anything else.
        """
        parts: List[str] = []
        while isinstance(node, ast.Attribute):
            parts.append(node.attr)
            node = node.value
        if not isinstance(node, ast.Name):
            return []
        owner = self.names.owner(node.id)
        if owner is None:
            return []
        parts.reverse()
        return [
            ".".join([head] + parts)
            for head in owner.imports.get(node.id, [])
        ]

    def _library_call(self, node: ast.AST) -> str:
        """The known library function that ``node`` calls, or ''. Where
        try/except imports one name from several places, the last known
        one is used.
        """
        for dotted in reversed(self._dotted(node)):
            if dotted in self.known:
                return dotted
        return ""

    def _local_targets(self, func: ast.AST) -> List[int]:
        """The functions of this file that a call to ``func`` may run."""
        if isinstance(func, ast.Attribute):
            # A function of an imported module is not a method.
            if self._dotted(func):
                return []
            return self.binder.methods.get(func.attr, [])
        if not isinstance(func, ast.Name):
            return []
        owner = self.names.owner(func.id)
        if owner is None:
            return []
        found = list(owner.functions.get(func.id, []))
        for cls in owner.classes.get(func.id, []):
            methods = self.binder.names_of[cls].functions
            for name in ("__init__", "__post_init__"):
                found.extend(methods.get(name, []))
        return found

    # - Statements and expressions whose evaluation order differs from
    #   the order of their fields, or that open a new set of names -------

    def _visit_all(self, nodes: Iterable[ast.AST]) -> None:
        for node in nodes:
            self.visit(node)

    def _visit_function(self, node: ast.AST) -> None:
        # The body is a scope of its own.
        self._visit_all(node.decorator_list)
        self._visit_all(_defaults(node.args))

    visit_FunctionDef = _visit_function
    visit_AsyncFunctionDef = _visit_function

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self._visit_all(node.decorator_list)
        self._visit_all(node.bases)
        self._visit_all(node.keywords)
        outer, self.names = self.names, self.binder.names_of[node]
        self._visit_all(node.body)
        self.names = outer

    def visit_Lambda(self, node: ast.Lambda) -> None:
        self._visit_all(_defaults(node.args))
        outer, self.names = self.names, self.binder.names_of[node]
        self.visit(node.body)
        self.names = outer

    def _visit_comprehension(self, node: ast.AST) -> None:
        self.visit(node.generators[0].iter)
        outer, self.names = self.names, self.binder.names_of[node]
        for i, gen in enumerate(node.generators):
            if i:
                self.visit(gen.iter)
            self._visit_all(gen.ifs)
        self._visit_all(_elements(node))
        self.names = outer

    visit_ListComp = _visit_comprehension
    visit_SetComp = _visit_comprehension
    visit_DictComp = _visit_comprehension
    visit_GeneratorExp = _visit_comprehension

    def _visit_for(self, node: ast.AST) -> None:
        self.visit(node.iter)
        self.visit(node.target)
        self._visit_all(node.body)
        self._visit_all(node.orelse)

    visit_For = _visit_for
    visit_AsyncFor = _visit_for

    def visit_Assign(self, node: ast.Assign) -> None:
        self.assigned[node.value] = node.targets
        self.visit(node.value)
        self._visit_all(node.targets)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        # Annotations are not evaluated for their value: skip them.
        if node.value is not None:
            self.assigned[node.value] = [node.target]
            self.visit(node.value)
        self.visit(node.target)

    def visit_NamedExpr(self, node: ast.NamedExpr) -> None:
        self.visit(node.value)
        self.visit(node.target)

    def visit_Expr(self, node: ast.Expr) -> None:
        self.assigned[node.value] = []
        self.visit(node.value)

    def _visit_with(self, node: ast.AST) -> None:
        entered = 0
        for item in node.items:
            call = item.context_expr
            self.visit(call)
            if isinstance(call, ast.Call):
                dotted = self._library_call(call.func)
                if dotted in self.scoped and _establishes_seed(
                    call, dotted, False,
                ):
                    families = self.scoped[dotted]
                    self.scope.sites.append(
                        Site(call, dotted, families, True))
                    self.scope.events.append(
                        Event("enter", call, dotted, families))
                    entered += 1
            if item.optional_vars is not None:
                self.visit(item.optional_vars)
        self._visit_all(node.body)
        self.scope.events.extend(Event("exit") for _ in range(entered))

    visit_With = _visit_with
    visit_AsyncWith = _visit_with

    # - Names and calls --------------------------------------------------

    def visit_Attribute(self, node: ast.Attribute) -> None:
        if isinstance(node.ctx, ast.Load):
            self.reads.add((None, node.attr))
        self.visit(node.value)

    def visit_Name(self, node: ast.Name) -> None:
        if not isinstance(node.ctx, ast.Load):
            return
        owner = self.names.owner(node.id)
        self.reads.add((owner, node.id))
        if owner is not None and node.id in owner.functions:
            # A function used as a value counts as called here.
            self.scope.events.append(Event("call", targets=[
                (i, True) for i in owner.functions[node.id]
            ]))

    def visit_Call(self, node: ast.Call) -> None:
        if isinstance(node.func, ast.Name):
            self.reads.add((self.names.owner(node.func.id), node.func.id))
        else:
            self.visit(node.func)
        self._visit_all(node.args)
        self._visit_all(node.keywords)

        dotted = self._library_call(node.func)
        if dotted in self.seeding:
            self._seeding_call(node, dotted)
        elif dotted in GENERATOR_CALLS:
            site = Site(
                node, dotted, _NOTHING,
                _establishes_seed(node, dotted, False))
            self.scope.sites.append(site)
            self._track_generator(site)
        elif dotted in ALL_RNG:
            self.scope.events.append(Event(
                "sample", node, dotted,
                after_reseed=any(n > 1 for n in self.times_seeded.values()),
            ))
        elif (
            isinstance(node.func, ast.Attribute)
            and node.func.attr == "seed"
            and not self._dotted(node.func)
            and _own_seed_method_gets_a_value(node)
        ):
            holder = node.func.value
            if isinstance(holder, ast.Attribute):
                self.seeded_names.add((None, holder.attr))
            elif isinstance(holder, ast.Name):
                self.seeded_names.add(
                    (self.names.owner(holder.id), holder.id))
        targets = self._local_targets(node.func)
        if targets:
            self.scope.events.append(Event("call", node, targets=[
                (i, not _first_argument_is_none(node, self.binder.scopes[i]))
                for i in targets
            ]))

    def _seeding_call(self, node: ast.Call, dotted: str) -> None:
        families = self.seeding[dotted]
        establishes = _establishes_seed(
            node, dotted, dotted in self.declared)
        reseeds = False
        if establishes:
            self.scope.events.append(Event("seed", node, dotted, families))
            if not self.scope.is_module:
                # torch.manual_seed, torch.cuda.manual_seed and
                # torch.cuda.manual_seed_all together are the usual way to
                # seed every device, not a reseed. A call that seeds both
                # families counts for the CPU only, and the call for the
                # current CUDA device is counted by itself.
                counted = families
                if TORCH_CPU in families:
                    counted = families - {TORCH_CUDA}
                elif dotted == "torch.cuda.manual_seed":
                    counted = frozenset({dotted})
                for f in counted:
                    self.times_seeded[f] = self.times_seeded.get(f, 0) + 1
                    reseeds = reseeds or self.times_seeded[f] > 1
            reseeds = reseeds and not any(
                s.reseeds for s in self.scope.sites)
        self.scope.sites.append(
            Site(node, dotted, families, establishes, reseeds))

    def _track_generator(self, site: Site) -> None:
        """Remember the names a new generator is bound to. One that is not
        simply assigned or thrown away is used where it is created.
        """
        targets = self.assigned.get(site.node)
        if targets is None:
            self.uses_generator = True
            return
        holders: Set[_Holder] = set()
        for target in targets:
            if isinstance(target, ast.Attribute):
                holders.add((None, target.attr))
            elif isinstance(target, ast.Name):
                owner = self.names.target(target.id)
                holders.add((owner, target.id))
                if owner.kind == "class":
                    holders.add((None, target.id))
            else:
                self.uses_generator = True
        self.generator_names |= holders
        if (
            site.dotted in RESEEDABLE_GENERATORS
            and not site.establishes_seed
        ):
            self.unseeded.append((site, holders))


# ---------------------------------------------------------------------------
# Steps 3 to 5.
# ---------------------------------------------------------------------------

def _replay(
    scope: Scope,
    start: State,
    seeds: List[State],
    at: Callable[[Event, State], None],
) -> State:
    """Run through the events of ``scope``; return what is seeded at the
    end. ``at`` is told what is seeded before each event.
    """
    state = start
    entered: List[Tuple[State, State]] = []
    for event in scope.events:
        at(event, state)
        if event.kind == "seed":
            state = state | event.families
        elif event.kind == "enter":
            entered.append((state, event.families))
            state = state | event.families
        elif event.kind == "exit":
            before, covered = entered.pop()
            state = before | (state - covered)
        elif event.kind == "call":
            for i, counts in event.targets:
                if counts:
                    state = state | seeds[i]
    return state


def _net_seeds(scopes: List[Scope], callers: List[Set[int]]) -> List[State]:
    """Step 3: what is seeded after each scope has run."""
    seeds: List[State] = [_NOTHING] * len(scopes)
    pending = list(range(len(scopes)))
    queued = set(pending)
    while pending:
        i = pending.pop()
        queued.discard(i)
        after = _replay(scopes[i], _NOTHING, seeds, lambda e, s: None)
        if after != seeds[i]:
            seeds[i] = after
            for c in callers[i] - queued:
                queued.add(c)
                pending.append(c)
    return seeds


def _reach(start: int, edges: List[Set[int]], seen: Set[int]) -> List[int]:
    """Nodes reachable from ``start``, in depth-first postorder. Skips
    nodes already in ``seen`` and adds the new ones to it.
    """
    order: List[int] = []
    if start in seen:
        return order
    seen.add(start)
    stack = [(start, iter(edges[start]))]
    while stack:
        node, rest = stack[-1]
        for n in rest:
            if n not in seen:
                seen.add(n)
                stack.append((n, iter(edges[n])))
                break
        else:
            stack.pop()
            order.append(node)
    return order


def _uncalled(callees: List[Set[int]], callers: List[Set[int]]) -> Set[int]:
    """Functions that no other part of the file calls, and the members of
    groups of functions that only call each other.
    """
    seen: Set[int] = set()
    postorder: List[int] = []
    for i in range(len(callees)):
        postorder.extend(_reach(i, callees, seen))
    # In reverse postorder, the first function not reached so far belongs
    # to a group that nothing outside the group calls.
    reached: Set[int] = set()
    _reach(0, callees, reached)
    found: Set[int] = set()
    for i in reversed(postorder):
        if i not in reached:
            found.update(_reach(i, callers, set()))
            _reach(i, callees, reached)
    return found


def _starting_states(
    scopes: List[Scope], seeds: List[State],
    callees: List[Set[int]], callers: List[Set[int]],
) -> List[State]:
    """Step 4: what is seeded when each scope starts."""
    starts: List[State] = [frozenset(FAMILIES)] * len(scopes)
    starts[0] = _NOTHING
    for i in _uncalled(callees, callers):
        starts[i] = seeds[0]
    pending = list(range(len(scopes)))
    queued = set(pending)

    def at(event: Event, state: State) -> None:
        for i, _counts in event.targets:
            if not starts[i] <= state:
                starts[i] = starts[i] & state
                if i not in queued:
                    queued.add(i)
                    pending.append(i)

    while pending:
        i = pending.pop()
        queued.discard(i)
        _replay(scopes[i], starts[i], seeds, at)
    return starts


def _record(event: Event, state: State) -> None:
    event.seeded = state


def trace(
    tree: ast.Module, declared: Dict[str, FrozenSet[str]],
) -> Flow:
    """Run the five steps. ``declared`` maps the dotted path of further
    seeding helpers to the families they seed (--seeding-call).
    """
    binder = _Binder(tree)
    collector = _Collector(binder, declared)
    scopes = binder.scopes
    callees: List[Set[int]] = [
        {i for e in s.events for i, _counts in e.targets} for s in scopes
    ]
    callers: List[Set[int]] = [set() for _ in scopes]
    for i, called in enumerate(callees):
        for c in called:
            callers[c].add(i)
    seeds = _net_seeds(scopes, callers)
    starts = _starting_states(scopes, seeds, callees, callers)
    for scope, start in zip(scopes, starts):
        _replay(scope, start, seeds, _record)
    return Flow(scopes, collector.uses_generator)


__all__ = ["Event", "Site", "Scope", "Flow", "import_bindings", "trace"]
