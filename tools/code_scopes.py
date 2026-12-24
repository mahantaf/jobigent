#!/usr/bin/env python3
"""
code_scopes.py: a Python file's functions and classes, for the test map by function (issue 884; docs/build-guide.md,
Test selection). Standard library only; tests/coverage_map.py and tools/select_tests.py load it by its path, and a
change to it, like a change to the selector, runs everything.

A scope is a `def` (or `async def`) or a `class`, named by its qualified name in the file: `connect`, `Recorder.audit`,
`outer.inner`; MODULE, `<module>`, is the file's own code outside every scope. Two scopes of one name (a property's
getter and setter) are one name.

  table(source)     each line's scope: the innermost def or class whose body holds the line, else MODULE. A def's own
                    line, its signature and its decorators are its parent's: they run as the module (or the class, or
                    the function around it) runs, not as the function is called.
  owned(source)     each scope's own code, comparable across two versions of the file: its node, line numbers left out,
                    with the scopes inside the module or a class left out too. A def inside one of them stays only as
                    its decorators, and not at all when it has none, so a new function, or one moved, changes nothing
                    around it; a class inside one stays as its name, bases, keywords and decorators. A function's own
                    code is its name, arguments, defaults, annotations and body, the defs and classes inside it whole
                    (issue 937): one added, removed or changed is a change to the function holding it. A class's own
                    code is its body.
  compare(old, new) None when the module's code changed, or a class's whose parents are all classes (its body runs as
                    the module is imported), or either version doesn't parse: the caller selects by file. Otherwise the
                    scopes of `old` whose own code changed or that are gone. A scope only `new` has names nothing by
                    itself, but for two (issue 937): a new method names its class and every scope of `old` inside the
                    class (an override changes what the class's other methods call, and no caller changes), or None
                    when the class held no function; and a new top-level def whose name the module already reads (a
                    dunder, a builtin, an import, a name bound in the module, a star import, another top-level def or
                    class of that name) is None.

Module-level names (issue 1051):

  module_items(tree)       the module's own code statement by statement: a name (the docstring, an assignment to plain
                           names, a class's import-time code), a def's or class's decorators, or other code that runs
                           on import, each with the names it reads.
  compare_names(old, new)  where compare answers None for module code: (the scopes whose own code changed, the names
                           whose binding changed, and every name whose value reads one), or None when code that runs on
                           import changed, moved or reads a changed name. A new top-level def or class under decorators
                           that only wrap it (PURE: a dataclass, a context manager, a cache, a property, an overload)
                           is a new name like any other, not code changed (issue 1218).
  changed_names(old, new)  the names whose binding changed, or that a top-level statement changing them in place
                           (`X[...] = ...`, `X.attr(...)`) names, whatever else did (issues 1435 and 1494).
  reading(tree, names, attrs)  the scopes, the module's names and whether its import-time code read them.
  naming_file(tree, name)  the scopes and the module's names whose strings name a file, docstrings left out; with
                           `word`, a pattern, the strings it is found in.
  cached(tree, scope), imported(tree, stem)  a cache in a scope's decorators; whether a module imports another, and
                           which of its names.
"""

from __future__ import annotations

import ast
import builtins
import copy
import functools
import warnings
from collections import defaultdict

MODULE = "<module>"
SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


@functools.lru_cache(maxsize=32)
def parse(source: str) -> ast.Module:
    """The file's tree, kept for its text: what reads it adds only what it found (`_index`, `_bound`) and changes
    nothing else."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")              # an old file's invalid escape is still a file
        return ast.parse(source)


def children(node: ast.AST) -> list[ast.AST]:
    """The scopes directly inside `node`: inside no other scope of it."""
    found, stack = [], list(ast.iter_child_nodes(node))
    while stack:
        n = stack.pop()
        if isinstance(n, SCOPES):
            found.append(n)
        else:
            stack.extend(ast.iter_child_nodes(n))
    return sorted(found, key=lambda n: (n.lineno, n.col_offset))


def scopes(tree: ast.Module) -> list[tuple[str, ast.AST, bool]]:
    """(qualified name, node, import_time) for every scope, each parent before what it holds. A scope's own code runs
    as the module is imported when it is a class whose parents are all classes. Kept on the tree once found."""
    kept = getattr(tree, "_scopes", None)
    if kept is not None:
        return kept
    out = []

    def visit(node, prefix: str, import_time: bool):
        for child in children(node):
            name = f"{prefix}.{child.name}" if prefix else child.name
            at_import = import_time and isinstance(child, ast.ClassDef)
            out.append((name, child, at_import))
            visit(child, name, at_import)

    visit(tree, "", True)
    tree._scopes = out
    return out


def table(source: str) -> list[str]:
    """Each line's scope, by line number (index 0 unused): MODULE or a scope's qualified name. Raises SyntaxError."""
    tree = parse(source)
    lines = [MODULE] * (len(source.splitlines()) + 2)
    for name, node, _ in scopes(tree):                # outer first, so the innermost scope is the last to write
        start, end = node.body[0].lineno, node.end_lineno or node.body[-1].lineno
        for n in range(start, min(end, len(lines) - 1) + 1):
            lines[n] = name
    return lines


class _Gone(ast.stmt):
    """An undecorated def left out of its parent's code."""
    _fields = ()


class _Drop(ast.NodeTransformer):
    def visit__Gone(self, node):
        return None


def _reduced(node):
    """A scope inside the module or a class, as its parent's code holds it: a def as its decorators, or nothing; a
    class as its header."""
    if isinstance(node, ast.ClassDef):
        return ast.ClassDef(name=node.name, bases=node.bases, keywords=node.keywords, body=[],
                            decorator_list=node.decorator_list, type_params=getattr(node, "type_params", []))
    if node.decorator_list:
        return ast.Expr(value=ast.List(elts=node.decorator_list, ctx=ast.Load()))
    return _Gone()


def own(node: ast.AST) -> str:
    """One scope's own code (or the module's), as a string with no line numbers. A function's is its node whole, the
    defs and classes inside it included (issue 937), its decorators left out: they run where it is defined. The
    module's or a class's is a copy with the scopes directly inside it reduced (`_reduced`), never copied themselves."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        saved = node.decorator_list
        node.decorator_list = []
        try:
            return ast.dump(node)
        finally:
            node.decorator_list = saved
    memo = {id(child): _reduced(child) for child in children(node)}
    if isinstance(node, ast.Module):                 # the fields alone: what is kept on the tree holds every def of it
        node = ast.Module(body=node.body, type_ignores=node.type_ignores)
    copied = _Drop().visit(copy.deepcopy(node, memo))
    if isinstance(copied, ast.ClassDef):
        copied.decorator_list, copied.bases, copied.keywords = [], [], []
    return ast.dump(copied)


@functools.lru_cache(maxsize=32)
def owned(source: str) -> dict[str, tuple[str, bool]]:
    """{qualified name: (its own code, import_time)}, MODULE included. Raises SyntaxError."""
    tree = parse(source)
    found: dict[str, tuple[list[str], bool]] = {MODULE: ([own(tree)], True)}
    for name, node, at_import in scopes(tree):
        codes, before = found.get(name, ([], False))
        codes.append(own(node))
        found[name] = (codes, before or at_import)
    return {name: ("\n".join(codes), at_import) for name, (codes, at_import) in found.items()}


def bound(tree: ast.Module) -> set[str]:
    """The names the module binds outside its scopes' bodies (imports, assignments, loop and `with` targets, an
    exception's name, a match's captures, a `del`), and every name a `global` declares anywhere; `*` for a star
    import. A def's or class's own name is not counted here. Kept on the tree once found."""
    found = getattr(tree, "_bound", None)
    if found is None:
        found = tree._bound = _bound(tree)
    return found


def _bound(tree: ast.Module) -> set[str]:
    names: set[str] = set()
    stack = list(ast.iter_child_nodes(tree))
    for node in ast.walk(tree):
        if isinstance(node, ast.Global):
            names.update(node.names)
    while stack:
        node = stack.pop()
        if isinstance(node, SCOPES):
            stack.extend(node.decorator_list)        # run where it is defined: a walrus there binds a module name
            continue
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names.update((a.asname or a.name).split(".")[0] for a in node.names)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            names.add(node.id)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            names.add(node.name)
        elif isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name:
            names.add(node.name)
        elif isinstance(node, ast.MatchMapping) and node.rest:
            names.add(node.rest)
        stack.extend(ast.iter_child_nodes(node))
    return names


def _shadows(name: str, old: ast.Module, new: ast.Module) -> bool:
    """True when a new top-level def `name` takes the place of a name the module already reads: a dunder, a builtin,
    a name imported or bound in the module in either version, one that may come from a star import, or a second def or
    class of that name at the top."""
    if (name.startswith("__") and name.endswith("__")) or hasattr(builtins, name):
        return True
    taken = bound(old) | bound(new)
    if name in taken or "*" in taken:
        return True
    return sum(1 for node in children(new) if node.name == name) > 1


def compare(old: str, new: str) -> set[str] | None:
    """The scopes of `old` whose own code changed or that are gone, or None to select by file. A scope only `new` has
    names nothing by itself, but for two (issue 937): a new method names its class and every scope of `old` inside it,
    or None when `old`'s class holds no function, and a new top-level def that shadows a name (`_shadows`) is None."""
    try:
        before, after = owned(old), owned(new)
        old_tree, new_tree = parse(old), parse(new)
    except (SyntaxError, ValueError, RecursionError):
        return None
    for name, (code, at_import) in after.items():
        if at_import and before.get(name, (None,))[0] != code:
            return None                              # the module's code, or a class body run at import
    for name, (code, at_import) in before.items():
        if at_import and after.get(name, (None,))[0] != code:
            return None
    changed = {name for name, (code, _) in before.items() if after.get(name, (None,))[0] != code}
    nodes = {name: node for name, node, _ in scopes(new_tree)}
    for name, node in nodes.items():
        if name in before or isinstance(node, ast.ClassDef):
            continue                                 # a new class changes the code around it
        parent = name.rpartition(".")[0]
        if not parent:
            if _shadows(name, old_tree, new_tree):
                return None
        elif isinstance(nodes.get(parent), ast.ClassDef) and parent in before:
            inside = {n for n in before if n.startswith(parent + ".")}
            if not inside:
                return None                          # no function of it ran: what uses it is known only by file
            changed |= {parent} | inside
    return changed


# --- module-level names (issue 1051) ---------------------------------------------------------------------------------

NAME, DEF, CODE = "name", "def", "code"


def _uses(nodes, strings: bool = False) -> set[str]:
    """The names `nodes` use: each Name's id and each attribute's name; with `strings`, a string constant that is an
    identifier too (getattr(module, "NAME"), monkeypatch.setattr(module, "NAME", ...))."""
    found: set[str] = set()
    for top in nodes:
        for n in ast.walk(top):
            if isinstance(n, ast.Name):
                found.add(n.id)
            elif isinstance(n, ast.Attribute):
                found.add(n.attr)
            elif strings and isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value.isidentifier():
                found.add(n.value)
    return found


class _ClassCode(ast.NodeTransformer):
    """A class's code that runs as the module is imported: every def in it left as its decorators, or left out."""

    def visit_FunctionDef(self, node):
        return ast.Expr(value=ast.List(elts=node.decorator_list, ctx=ast.Load())) if node.decorator_list else None

    visit_AsyncFunctionDef = visit_FunctionDef


def _docstring(node) -> bool:
    return isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)


def _target_names(targets) -> list[str] | None:
    """The plain names a top-level assignment binds, or None when a target is an attribute or a subscript."""
    names = []
    for t in targets:
        for x in ast.walk(t):
            if isinstance(x, ast.Name):
                names.append(x.id)
            elif not isinstance(x, (ast.Tuple, ast.List, ast.Starred, ast.expr_context)):
                return None
    return names


def _mutated(node) -> tuple[str, ...]:
    """The names a statement changes in place (issue 1494): the name at the root of each item or attribute it assigns
    or deletes (`X[...] = ...`, `X.attr += ...`, `del X[...]`), and of a call's receiver (`X.attr(...)`), through the
    method calls chained on it (`X.setdefault(...).append(...)`, issue 1557)."""
    if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
        targets = [node.value.func]
    elif isinstance(node, (ast.Assign, ast.Delete)):
        targets = list(node.targets)
    elif isinstance(node, (ast.AugAssign, ast.AnnAssign)):
        targets = [node.target]
    else:
        return ()
    names = []
    while targets:
        t = targets.pop(0)
        if isinstance(t, (ast.Tuple, ast.List)):
            targets = [*t.elts, *targets]
            continue
        root = t
        while True:
            if isinstance(root, (ast.Attribute, ast.Subscript, ast.Starred)):
                root = root.value
            elif isinstance(root, ast.Call) and isinstance(root.func, ast.Attribute):
                root = root.func                     # a method's result; a plain function's is no name's own
            else:
                break
        if root is not t and isinstance(root, ast.Name) and root.id not in names:
            names.append(root.id)
    return tuple(names)


def module_items(tree: ast.Module) -> list[tuple[str, tuple[str, ...], str, set[str]]]:
    """The module's own code, statement by statement, as (kind, names, code, uses), in order (issue 1051):

      name  a statement that binds names and does nothing else on import: the docstring (`__doc__`), an assignment,
            annotated or augmented, to plain names, and a class (its name; its code the bases, keywords and the body
            outside its methods, nested classes included); `uses` the names its value or that code reads
      def   a def's or a class's decorators, which run as the module is imported
      code  every other statement: imports, top-level calls, `if`, `try`, `for`, `with`, an assignment to an attribute
            or an item; its names the ones it changes in place (`_mutated`)

    A bare string after the docstring does nothing and is left out; so is an undecorated def, the function's own code."""
    out = []
    for i, node in enumerate(tree.body):
        if _docstring(node):
            if i == 0:
                out.append((NAME, ("__doc__",), ast.dump(node), set()))
            continue
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.decorator_list:
            out.append((DEF, (node.name,), ast.dump(ast.List(elts=node.decorator_list, ctx=ast.Load())),
                        _uses(node.decorator_list)))
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if isinstance(node, ast.ClassDef):
            body = _ClassCode().visit(copy.deepcopy(node))
            body.decorator_list = []
            out.append((NAME, (node.name,), ast.dump(body), _uses([body]) - {node.name}))
            continue
        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)) and (
                not isinstance(node, ast.AnnAssign) or isinstance(node.target, ast.Name)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            names = _target_names(targets)
            if names:
                uses = _uses([v for v in (node.value, getattr(node, "annotation", None)) if v is not None])
                if isinstance(node, ast.AugAssign):
                    uses |= set(names)
                out.append((NAME, tuple(names), ast.dump(node), uses))
                continue
        out.append((CODE, _mutated(node), ast.dump(node), _uses([node])))
    return out


PURE = {"dataclass", "dataclasses.dataclass", "contextmanager", "contextlib.contextmanager", "asynccontextmanager",
        "contextlib.asynccontextmanager", "cache", "functools.cache", "lru_cache", "functools.lru_cache",
        "cached_property", "functools.cached_property", "total_ordering", "functools.total_ordering", "property",
        "staticmethod", "classmethod", "unique", "enum.unique", "final", "typing.final", "overload", "typing.overload"}


def _dotted(node) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        head = _dotted(node.value)
        return f"{head}.{node.attr}" if head else None
    return None


def _pure(decorator) -> bool:
    """A decorator that only wraps what it decorates (issue 1218): one of PURE, bare or called with constants."""
    if isinstance(decorator, ast.Call):
        if not all(isinstance(a, ast.Constant) for a in [*decorator.args, *(k.value for k in decorator.keywords)]):
            return False
        decorator = decorator.func
    return _dotted(decorator) in PURE


def _fresh_defs(old: ast.Module, new: ast.Module) -> set[str]:
    """The top-level defs and classes only `new` has, under decorators that are all PURE, whose names `old` never
    bound and that take no name's place (`_shadows`): their decorators run on import, and change nothing else."""
    before = {n.name for n in children(old)} | bound(old)
    return {n.name for n in children(new)
            if isinstance(n, SCOPES) and n.decorator_list and n.name not in before
            and all(_pure(d) for d in n.decorator_list) and not _shadows(n.name, old, new)}


def _star(tree: ast.Module) -> bool:
    """A star import, which only the module's own code may hold."""
    return any(isinstance(n, ast.ImportFrom) and any(a.name == "*" for a in n.names)
               for top in tree.body if not isinstance(top, SCOPES) for n in ast.walk(top))


def changed_names(old: str, new: str) -> set[str]:
    """The module's names whose `name` statement (module_items) differs, is new or is gone, and every name whose value
    reads one, whatever else changed (issue 1435): what a file taken whole for its module code still owes the tests
    that only imported it and read one of them. A top-level statement that changes one of them in place
    (`MONTHS["sept"] = 9`, `MONTHS.update(...)`) counts as its `name` statement does (issue 1494); one on a name the
    module only imports (`sys.path.insert(...)`) changes no name of the module's. Empty when either side doesn't
    parse."""
    try:
        trees = [parse(old), parse(new)]
        sides = [module_items(tree) for tree in trees]
    except (SyntaxError, ValueError, RecursionError):
        return set()
    own_names = {n for items in sides for kind, names, _, _ in items if kind == NAME for n in names}
    own_names |= {node.name for tree in trees for node in children(tree)}
    rows = [[(names if kind == NAME else tuple(n for n in names if n in own_names), code, uses)
             for kind, names, code, uses in items if kind in (NAME, CODE)] for items in sides]
    keyed = []
    for side in rows:
        by: dict[tuple, list[str]] = defaultdict(list)
        for names, code, _ in side:
            if names:
                by[names].append(code)
        keyed.append(by)
    changed = {n for key in set(keyed[0]) | set(keyed[1]) if keyed[0].get(key) != keyed[1].get(key) for n in key}
    grew = True
    while grew:
        grew = False
        for names, _, uses in rows[0] + rows[1]:
            if uses & changed and not set(names) <= changed:
                changed |= set(names)
                grew = True
    return changed


def compare_names(old: str, new: str) -> tuple[set[str], set[str]] | None:
    """For a file whose module code changed only in names (issue 1051): (the scopes of `old` whose own code changed or
    that are gone, as compare finds them, the module's own code and the class bodies run at import left out; the
    module's names whose binding changed), or None to select by file. What reads a changed name is the caller's to
    find (`reading`), a changed class's own scopes included.

    A name changed is one whose `name` statement (module_items) differs, is new or is gone, and every name whose value
    reads a changed name. None when a `code` or `def` statement differs, is new, is gone or moved, or reads a changed
    name; when a name statement moved past a `code` or `def` one; when a name is bound by two different statements;
    when a changed name is a dunder other than `__doc__`; when a new name takes the place of a builtin or a star
    import's; or where compare answers None for anything but module code (a new top-level def shadowing a name, a new
    method on a class no function of which ran)."""
    try:
        old_tree, new_tree = parse(old), parse(new)
        before, after = owned(old), owned(new)
    except (SyntaxError, ValueError, RecursionError):
        return None
    sides = []
    for tree in (old_tree, new_tree):
        items = module_items(tree)
        keyed: dict[tuple, list[str]] = defaultdict(list)
        order, owners = [], {}
        for kind, names, code, _ in items:
            if kind == NAME:
                keyed[names].append(code)
                order.append((NAME, names))
                for n in names:
                    if owners.setdefault(n, names) != names:
                        return None                  # one name bound by two different statements
            else:
                order.append((kind, names, code))
        sides.append((items, keyed, order))
    (old_items, old_keyed, old_order), (new_items, new_keyed, new_order) = sides
    fresh = _fresh_defs(old_tree, new_tree)          # a new def's pure decorators change nothing (issue 1218)
    new_order = [k for k in new_order if not (k[0] == DEF and len(k[1]) == 1 and k[1][0] in fresh)]
    new_items = [k for k in new_items if not (k[0] == DEF and len(k[1]) == 1 and k[1][0] in fresh)]
    both = set(old_keyed) & set(new_keyed)
    if [k for k in old_order if k[0] != NAME or k[1] in both] != [k for k in new_order if k[0] != NAME or k[1] in both]:
        return None                                  # module code that runs on import changed, or the order did
    changed = {n for key in set(old_keyed) | set(new_keyed) if old_keyed.get(key) != new_keyed.get(key) for n in key}
    old_names = {n for key in old_keyed for n in key}
    for n in changed:
        if n.startswith("__") and n.endswith("__") and n != "__doc__":
            return None
        if n not in old_names and (hasattr(builtins, n) or _star(old_tree) or _star(new_tree)):
            return None
    grew = True
    while grew:                                      # a name whose value reads a changed name has changed too
        grew = False
        for kind, names, _, uses in old_items + new_items:
            if kind == NAME and uses & changed and not set(names) <= changed:
                changed |= set(names)
                grew = True
    if any(kind != NAME and uses & changed for kind, _, _, uses in old_items + new_items):
        return None                                  # read by code that runs on import
    own_changed = {name for name, (code, at_import) in before.items()
                   if not at_import and after.get(name, (None,))[0] != code}
    nodes = {name: node for name, node, _ in scopes(new_tree)}
    for name, node in nodes.items():
        if name in before or isinstance(node, ast.ClassDef):
            continue
        parent = name.rpartition(".")[0]
        if not parent:
            if name not in changed and _shadows(name, old_tree, new_tree):
                return None
        elif isinstance(nodes.get(parent), ast.ClassDef) and parent in before:
            inside = {n for n in before if n.startswith(parent + ".")}
            if not inside:
                return None
            own_changed |= {parent} | inside
    own_changed.discard(MODULE)
    return own_changed, changed


def reading(tree: ast.Module, names: set[str], attrs: set[str]) -> tuple[set[str], set[str], bool]:
    """Where a module reads `names` (as a bare name) or `attrs` (as an attribute's name, or a string that is one):
    (the scopes whose own node reads one, signature and decorators included, and every scope of a top-level class
    named in `names`; the names of the module's `name` statements whose value reads one, and its own names a `code`
    statement that reads one changes in place, `TABLE.update(LIMIT)` (issue 1557); True when a `code` or `def`
    statement reads one)."""
    index = _index(tree)
    found = {name for name, bare, other in index["scopes"]
             if name.split(".")[0] in names and name.split(".")[0] in index["classes"]
             or not bare.isdisjoint(names) or not other.isdisjoint(attrs)}
    bound, at_import = set(), False
    for kind, item_names, _, uses in index["items"]:
        if not (uses & (names | attrs)):
            continue
        if kind == NAME:
            bound |= set(item_names)
        else:
            at_import = True
            if kind == CODE:
                bound |= index["own"].intersection(item_names)
    return found, bound, at_import


def _index(tree: ast.Module) -> dict:
    """What `reading` looks up, made once a tree and kept on it: each scope's bare names and its attributes' names
    with its identifier strings, the module's items, the names it binds itself, and its top-level classes."""
    found = getattr(tree, "_reading_index", None)
    if found is None:
        rows = []
        for name, node, _ in scopes(tree):
            bare, other = set(), set()
            for n in ast.walk(node):
                if isinstance(n, ast.Name):
                    bare.add(n.id)
                elif isinstance(n, ast.Attribute):
                    other.add(n.attr)
                elif isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value.isidentifier():
                    other.add(n.value)
            rows.append((name, bare, other))
        items = module_items(tree)
        found = {"scopes": rows, "items": items,
                 "own": {n for kind, names, _, _ in items if kind == NAME for n in names} | {n.name for n in children(tree)},
                 "classes": {n.name for n in children(tree) if isinstance(n, ast.ClassDef)}}
        tree._reading_index = found
    return found


def naming_file(tree: ast.Module, basename: str, word=None) -> tuple[set[str], set[str], bool]:
    """Where a module names the file `basename` in a string, its docstrings left out (issue 1051): (the scopes whose
    own node holds one; the names of the module's `name` statements whose value holds one; True when a `code` or `def`
    statement holds one). With `word`, a pattern, a string names the file where the pattern is found in it (issue
    1494), else where it holds `basename` anywhere."""
    def names_it(text: str) -> bool:
        return bool(word.search(text)) if word is not None else basename in text

    def holds(node) -> bool:
        docs = {id(b[0].value) for b in _bodies(node) if b and _docstring(b[0])}
        return any(isinstance(n, ast.Constant) and isinstance(n.value, str) and names_it(n.value)
                   and id(n) not in docs for n in ast.walk(node))

    found = {name for name, node, _ in scopes(tree) if holds(node)}
    bound, at_import = set(), False
    for node in tree.body[1:] if tree.body and _docstring(tree.body[0]) else tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if any(holds(d) for d in node.decorator_list):
                at_import = True
            if isinstance(node, ast.ClassDef):
                body = _ClassCode().visit(copy.deepcopy(node))
                body.decorator_list = []
                if holds(body):
                    bound.add(node.name)
            continue
        if not holds(node):
            continue
        items = module_items(ast.Module(body=[ast.Pass(), node], type_ignores=[]))[1:]
        for kind, names, _, _ in items:              # none for a bare string, which does nothing
            if kind == NAME:
                bound |= set(names)
            else:
                at_import = True
    return found, bound, at_import


def _bodies(node) -> list[list]:
    """Every statement list under `node`, its own body included: where a docstring may stand."""
    return [n.body for n in ast.walk(node) if isinstance(n, (ast.Module, *SCOPES)) and n.body]


def cached(tree: ast.Module, scope: str) -> bool:
    """True when the scope, or a def or class holding it, has a decorator that names a cache (functools.cache,
    lru_cache, cached_property): its body then runs once, and the calls after it run none of it."""
    nodes = {name: node for name, node, _ in scopes(tree)}
    parts = scope.split(".")
    for depth in range(1, len(parts) + 1):
        node = nodes.get(".".join(parts[:depth]))
        if node is not None and any("cache" in ast.dump(d).lower() for d in node.decorator_list):
            return True
    return False


def imported(tree: ast.Module, stem: str) -> tuple[bool, dict[str, str]]:
    """Whether a module imports the module named `stem` (its file's name without .py), in any form, and the names it
    imports from it: {local name: name in that module}."""
    every = getattr(tree, "_imports", None)
    if every is None:
        every = tree._imports = [n for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))]
    refers, names = False, {}
    for n in every:
        if isinstance(n, ast.Import):
            refers |= any(a.name.split(".")[-1] == stem for a in n.names)
        elif isinstance(n, ast.ImportFrom):
            if (n.module or "").split(".")[-1] == stem:
                refers = True
                names.update({a.asname or a.name: a.name for a in n.names})
            elif any(a.name == stem for a in n.names):
                refers = True
    return refers, names
