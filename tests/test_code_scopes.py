"""
tools/code_scopes.py's reading of a module's names (issue 1051; docs/build-guide.md, Test selection): what in a file's
module code changed is a name or code that runs on import, which names a change reaches through the module's own
values, who reads them, and which scopes name a file in a string. Pure parsing, no repository.
"""

import importlib.util
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("code_scopes_1051", ROOT / "tools" / "code_scopes.py")
code_scopes = importlib.util.module_from_spec(spec)
spec.loader.exec_module(code_scopes)

OLD = '''"""The store."""
import json

LIMIT = 3
DOUBLE = LIMIT * 2
PATH = "config/claims.yaml"


class Shape:
    sides = 4

    def area(self):
        return self.sides


def keep(x):
    return x[:DOUBLE]


def other():
    return json.dumps(1)


def load():
    """Reads claims.yaml once."""
    return open(PATH).read()


def handed(path="claims.yaml"):
    return open(path).read()


def make():
    return Shape()
'''


@pytest.mark.parametrize("new, says", [
    (OLD.replace("LIMIT = 3", "LIMIT = 4"), (set(), {"LIMIT", "DOUBLE"})),          # a constant and what it reaches
    (OLD.replace('"""The store."""', '"""The store, again."""'), (set(), {"__doc__"})),
    (OLD.replace("sides = 4", "sides = 5"), (set(), {"Shape"})),                    # a class body: a name
    (OLD.replace("LIMIT = 3", "LIMIT = 3\nNEW = 1"), (set(), {"NEW"})),
    (OLD.replace("dumps(1)", "dumps(2)").replace("LIMIT = 3", "LIMIT = 9"), ({"other"}, {"LIMIT", "DOUBLE"})),
    (OLD.replace("import json", "import json, re"), None),                          # an import
    (OLD.replace("LIMIT = 3", "LIMIT = 3\nprint(LIMIT)"), None),                    # a top-level call
    (OLD.replace("LIMIT = 3", "LIMIT = 3\nopen = 1"), None),                        # a new name for a builtin
    (OLD.replace("def keep", "@register(LIMIT)\ndef keep"), None),                  # a decorator's argument
    (OLD.replace("DOUBLE = LIMIT * 2\n", "").replace("PATH =", "DOUBLE = LIMIT * 2\nPATH ="), (set(), set())),
    (OLD.replace("LIMIT = 3", "__all__ = []\nLIMIT = 3"), None),                    # a dunder
    (OLD.replace("DOUBLE = LIMIT * 2", "DOUBLE = LIMIT * 2\nDOUBLE = 1"), None),    # bound twice
])
def test_compare_names_says_what_changed_in_names_or_none_for_code_run_on_import(new, says):
    assert code_scopes.compare_names(OLD, new) == says


def test_a_moved_name_past_code_is_code():
    new = OLD.replace("LIMIT = 3\n", "").replace('"""The store."""\n', '"""The store."""\nLIMIT = 3\n')
    assert code_scopes.compare_names(OLD, new) is None                          # now before the import


def test_reading_finds_the_scopes_the_values_and_the_code_that_read_a_name():
    tree = code_scopes.parse(OLD)
    assert code_scopes.reading(tree, {"DOUBLE"}, {"DOUBLE"}) == ({"keep"}, set(), False)
    assert code_scopes.reading(tree, {"LIMIT"}, {"LIMIT"}) == (set(), {"DOUBLE"}, False)
    assert code_scopes.reading(tree, {"Shape"}, {"Shape"}) == ({"Shape", "Shape.area", "make"}, set(), False)
    found = code_scopes.reading(code_scopes.parse("import x\nA = 1\nx.go(A)\n"), {"A"}, {"A"})
    assert found == (set(), set(), True)                                         # read as the module is imported


def test_naming_file_finds_strings_and_leaves_docstrings_out():
    tree = code_scopes.parse(OLD)
    assert code_scopes.naming_file(tree, "claims.yaml") == ({"handed"}, {"PATH"}, False)
    imported = code_scopes.parse('import yaml\nyaml.load(open("config/claims.yaml"))\n')
    assert code_scopes.naming_file(imported, "claims.yaml") == (set(), set(), True)


def test_cached_and_imported():
    tree = code_scopes.parse("import functools\nfrom .store import LIMIT as L, keep\nfrom . import db\n\n\n"
                             "@functools.lru_cache\ndef load():\n    return 1\n\n\ndef plain():\n    return 2\n")
    assert code_scopes.cached(tree, "load") and not code_scopes.cached(tree, "plain")
    assert code_scopes.imported(tree, "store") == (True, {"L": "LIMIT", "keep": "keep"})
    assert code_scopes.imported(tree, "db") == (True, {})
    assert code_scopes.imported(tree, "llm") == (False, {})


def test_own_reads_as_before_with_no_copy_of_a_function():
    tree = code_scopes.parse("@deco\ndef f(a=1):\n    def g():\n        return 2\n    return g\n")
    f = tree.body[0]
    assert "'deco'" not in code_scopes.own(f) and "'g'" in code_scopes.own(f)
    assert f.decorator_list and f.decorator_list[0].id == "deco"                  # left as it was
    assert "'f'" not in code_scopes.own(tree) and "'deco'" in code_scopes.own(tree)


# ---------------------------------------------------------------- issue 1218: a new def under decorators that only wrap it

@pytest.mark.parametrize("added, says", [
    ("@dataclass\nclass Outside:\n    key: str = ''\n", (set(), {"Outside"})),
    ("@contextlib.contextmanager\ndef files():\n    yield 1\n", (set(), set())),         # a new function adds nothing
    ("@functools.lru_cache(maxsize=None)\ndef rows():\n    return 1\n", (set(), set())),
    ("@register(LIMIT)\ndef hooked():\n    return 1\n", None),                    # a decorator that does something
    ("@lru_cache(maxsize=LIMIT)\ndef sized():\n    return 1\n", None),            # an argument that reads a name
])
def test_a_new_def_under_decorators_that_only_wrap_it_is_a_new_name(added, says):
    assert code_scopes.compare_names(OLD, OLD + "\n\n" + added) == says


def test_a_new_decorated_def_taking_a_known_names_place_is_still_code():
    assert code_scopes.compare_names(OLD, OLD + "\n\n@dataclass\nclass LIMIT:\n    pass\n") is None


def test_changed_names_reads_the_names_whatever_else_changed():
    new = OLD.replace("import json", "import json, re").replace("LIMIT = 3", "LIMIT = 4")
    assert code_scopes.compare_names(OLD, new) is None                          # an import: the file taken whole
    assert code_scopes.changed_names(OLD, new) == {"LIMIT", "DOUBLE"}           # and the names it owes (issue 1435)
    assert code_scopes.changed_names(OLD, "def (") == set()


# ---------------------------------------------------------------- issue 1494

MONTHS = '''import calendar
import sys

NAMES = ("jan", "feb")
MONTHS = {m: i for i, m in enumerate(NAMES)}
MONTHS.update({m: i for i, m in enumerate(calendar.month_abbr)})
MONTHS["sept"] = 9
LONGEST = max(MONTHS)
OTHER = 1
sys.path.insert(0, "src")


def month(x):
    return MONTHS[x]


month.kind = "table"
'''


@pytest.mark.parametrize("old, new, says", [
    ('MONTHS["sept"] = 9', 'MONTHS["sept"] = 10', {"MONTHS", "LONGEST"}),       # an item, and what reads the name
    ("enumerate(calendar.month_abbr)", "enumerate(calendar.month_name)", {"MONTHS", "LONGEST"}),   # a method call
    ('MONTHS["sept"] = 9', 'del MONTHS["jan"]', {"MONTHS", "LONGEST"}),
    ('MONTHS["sept"] = 9\n', "", {"MONTHS", "LONGEST"}),                        # a statement gone
    ('month.kind = "table"', 'month.kind = "dict"', {"month"}),                # an attribute, on a function
    ('insert(0, "src")', 'insert(0, "lib")', set()),                           # an imported name is not the module's
])
def test_changed_names_counts_a_statement_that_changes_a_name_in_place(old, new, says):
    assert MONTHS.count(old) == 1
    assert code_scopes.changed_names(MONTHS, MONTHS.replace(old, new)) == says


def test_naming_file_takes_a_whole_word_where_it_is_given_one():
    tree = code_scopes.parse("def a():\n    return 'read_text'\n\n\ndef b():\n    return 'text'\n")
    assert code_scopes.naming_file(tree, "text") == ({"a", "b"}, set(), False)
    assert code_scopes.naming_file(tree, "text", re.compile(r"(?<!\w)text(?!\w)")) == ({"b"}, set(), False)


def test_own_copies_nothing_kept_on_the_tree():
    class Kept(list):
        def __deepcopy__(self, memo):
            raise AssertionError("own copied the scopes kept on the tree")

    source = OLD + "\n\nKEPT = 1494\n"                                          # its own text: parse keeps a tree a text
    tree = code_scopes.parse(source)
    before = code_scopes.own(tree)
    tree._scopes = Kept(code_scopes.scopes(tree))
    assert code_scopes.own(tree) == before
