"""Static AST analysis: anti-pattern detection and loop-nest depth measurement.

The analyzer never imports or executes the target module. It parses the source
into an AST, builds a parent map (cheaper and clearer than threading state
through a visitor), and runs a set of independent checks over it.

Rule codes
----------
``PBH001`` nested loops            ``PBH006`` ``range(len(x))`` iteration
``PBH002`` unused import           ``PBH007`` mutable default argument
``PBH003`` quadratic membership    ``PBH008`` bare ``except:``
``PBH004`` string concat in loop   ``PBH009`` global mutation
``PBH005`` nested comprehension    ``PBH010`` recursion / exponential branching
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

from .models import Finding, LoopNest, StaticReport

LOOP_NODES = (ast.For, ast.AsyncFor, ast.While)
COMP_NODES = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
FUNC_NODES = (ast.FunctionDef, ast.AsyncFunctionDef)

_NOQA = re.compile(r"#\s*noqa\b", re.IGNORECASE)
_WORD = "[A-Za-z_][A-Za-z0-9_]*"

# Loop-nest depth -> severity. Anything deeper than 4 is already critical.
_DEPTH_SEVERITY = {2: "medium", 3: "high", 4: "critical"}


def _kind(node: ast.AST) -> str:
    if isinstance(node, ast.While):
        return "while"
    if isinstance(node, ast.AsyncFor):
        return "async for"
    if isinstance(node, ast.For):
        return "for"
    return type(node).__name__


def depth_label(depth: int) -> str:
    """Informal complexity label for a loop nest of ``depth`` levels."""
    if depth <= 0:
        return "O(1)"
    if depth == 1:
        return "O(n)"
    return "O(n^%d)" % depth


class Analyzer:
    """Runs every static check over a single source file."""

    def __init__(self, path, source=None):
        self.path = Path(path)
        self.source = source if source is not None else self.path.read_text(encoding="utf-8")
        self.lines = self.source.splitlines()
        self.parents: dict[ast.AST, ast.AST] = {}
        self.findings: list[Finding] = []

    # ------------------------------------------------------------------ utils
    def _snippet(self, lineno: int) -> str:
        if 1 <= lineno <= len(self.lines):
            return self.lines[lineno - 1].strip()[:160]
        return ""

    def _line_has_noqa(self, lineno: int) -> bool:
        return bool(_NOQA.search(self._snippet(lineno)))

    def _ancestors(self, node: ast.AST):
        cur = self.parents.get(node)
        while cur is not None:
            yield cur
            cur = self.parents.get(cur)

    def _scope_of(self, node: ast.AST) -> str:
        for parent in self._ancestors(node):
            if isinstance(parent, FUNC_NODES):
                return parent.name + "()"
            if isinstance(parent, ast.ClassDef):
                return parent.name
        return "<module>"

    def _loop_depth(self, node: ast.AST) -> int:
        """Number of enclosing loops; comprehension generators count as loops."""
        depth = 0
        for parent in self._ancestors(node):
            if isinstance(parent, LOOP_NODES):
                depth += 1
            elif isinstance(parent, COMP_NODES):
                depth += len(parent.generators)
            elif isinstance(parent, FUNC_NODES):
                break  # a nested function starts a fresh nest
        return depth

    def _add(self, code, rule, severity, node, message, hint=""):
        lineno = getattr(node, "lineno", 0) or 0
        if self._line_has_noqa(lineno):
            return
        self.findings.append(
            Finding(
                code=code,
                rule=rule,
                severity=severity,
                lineno=lineno,
                col=getattr(node, "col_offset", 0) or 0,
                message=message,
                hint=hint,
                scope=self._scope_of(node),
                snippet=self._snippet(lineno),
            )
        )

    # ------------------------------------------------------------------- main
    def run(self) -> StaticReport:
        report = StaticReport(path=str(self.path))
        report.lines = len(self.lines)
        report.sloc = sum(
            1 for ln in self.lines if ln.strip() and not ln.strip().startswith("#")
        )

        try:
            tree = ast.parse(self.source, filename=str(self.path))
        except SyntaxError as exc:  # an analysable failure, not a crash
            report.syntax_error = "%s (line %s)" % (exc.msg, exc.lineno)
            return report

        for parent in ast.walk(tree):
            for child in ast.iter_child_nodes(parent):
                self.parents[child] = parent

        nodes = list(ast.walk(tree))
        report.functions = sum(1 for n in nodes if isinstance(n, FUNC_NODES))
        report.classes = sum(1 for n in nodes if isinstance(n, ast.ClassDef))
        report.imports = sum(1 for n in nodes if isinstance(n, (ast.Import, ast.ImportFrom)))
        report.comprehensions = sum(1 for n in nodes if isinstance(n, COMP_NODES))

        self._check_loop_nests(nodes, report)
        self._check_comprehensions(nodes)
        self._check_unused_imports(nodes)
        self._check_quadratic_membership(nodes)
        self._check_string_concat(nodes)
        self._check_range_len(nodes)
        self._check_mutable_defaults(nodes)
        self._check_bare_except(nodes)
        self._check_global_state(nodes)
        self._check_recursion(nodes, report)

        self.findings.sort(key=lambda f: (-f.weight, f.lineno))
        report.findings = self.findings
        return report

    # ----------------------------------------------------------- PBH001 loops
    def _check_loop_nests(self, nodes, report):
        loops = [n for n in nodes if isinstance(n, LOOP_NODES)]
        nests: list[LoopNest] = []

        for loop in loops:
            depth = self._loop_depth(loop) + 1
            has_inner = any(
                isinstance(d, LOOP_NODES) and d is not loop for d in ast.walk(loop)
            )
            chain = [_kind(loop)]
            for parent in self._ancestors(loop):
                if isinstance(parent, LOOP_NODES):
                    chain.append(_kind(parent))
                elif isinstance(parent, FUNC_NODES):
                    break
            nests.append(
                LoopNest(
                    depth=depth,
                    lineno=loop.lineno,
                    end_lineno=getattr(loop, "end_lineno", loop.lineno) or loop.lineno,
                    col=loop.col_offset,
                    scope=self._scope_of(loop),
                    kinds=list(reversed(chain)),
                )
            )

            if has_inner or depth < 2:
                continue  # report the innermost loop of each nest only
            self._add(
                "PBH001",
                "nested-loops",
                _DEPTH_SEVERITY.get(depth, "critical"),
                loop,
                "Loop nest of depth %d in %s -> worst case %s."
                % (depth, self._scope_of(loop), depth_label(depth)),
                "Hoist invariant work out of the inner loop, replace the inner scan "
                "with a dict/set index, or vectorise the operation.",
            )

        report.nests = sorted(nests, key=lambda n: (-n.depth, n.lineno))
        comp_depths = [
            self._loop_depth(c) + len(c.generators)
            for c in nodes
            if isinstance(c, COMP_NODES)
        ]
        report.max_loop_depth = max([n.depth for n in nests] + comp_depths + [0])
        report.deepest_nest = report.nests[0] if report.nests else None

    # --------------------------------------------------- PBH005 comprehensions
    def _check_comprehensions(self, nodes):
        for comp in nodes:
            if not isinstance(comp, COMP_NODES):
                continue
            depth = self._loop_depth(comp) + len(comp.generators)
            if len(comp.generators) < 2 and depth < 2:
                continue
            if any(isinstance(d, COMP_NODES) and d is not comp for d in ast.walk(comp)):
                continue  # only the innermost comprehension of a nest
            self._add(
                "PBH005",
                "nested-comprehension",
                "medium" if depth < 3 else "high",
                comp,
                "Comprehension with effective loop depth %d -> %s."
                % (depth, depth_label(depth)),
                "Split into named loops, or precompute the inner sequence once.",
            )

    # ---------------------------------------------------- PBH002 unused import
    def _check_unused_imports(self, nodes):
        bindings = []          # (bound name, display name, node)
        import_lines = set()

        for node in nodes:
            if isinstance(node, ast.Import):
                import_lines.add(node.lineno)
                for alias in node.names:
                    bound = alias.asname or alias.name.split(".")[0]
                    bindings.append((bound, alias.name, node))
            elif isinstance(node, ast.ImportFrom):
                import_lines.add(node.lineno)
                if node.module == "__future__":
                    continue
                module = ("." * node.level) + (node.module or "")
                for alias in node.names:
                    if alias.name == "*":
                        return  # star import: usage cannot be proven
                    bound = alias.asname or alias.name
                    bindings.append((bound, module + "." + alias.name, node))

        used = {n.id for n in nodes if isinstance(n, ast.Name)}
        used |= {n.arg for n in nodes if isinstance(n, ast.arg) and n.arg}
        # Forward references, __all__ entries and doctests live in string constants.
        blob = " ".join(
            n.value
            for n in nodes
            if isinstance(n, ast.Constant) and isinstance(n.value, str)
        )
        used |= set(re.findall(_WORD, blob))

        for bound, display, node in bindings:
            if bound in used or bound.startswith("_"):
                continue
            # Final guard against false positives: any textual use off the import lines.
            pattern = re.compile(r"\b" + re.escape(bound) + r"\b")
            elsewhere = any(
                pattern.search(line)
                for i, line in enumerate(self.lines, 1)
                if i not in import_lines
            )
            if elsewhere:
                continue
            self._add(
                "PBH002",
                "unused-import",
                "low",
                node,
                "'%s' is imported as '%s' but never used." % (display, bound),
                "Remove it: every import costs module-load time and resident memory.",
            )

    # ----------------------------------------------- PBH003 membership in loop
    def _check_quadratic_membership(self, nodes):
        list_names = self._names_bound_to_lists(nodes)
        if not list_names:
            return
        for node in nodes:
            if not isinstance(node, ast.Compare):
                continue
            if not any(isinstance(op, (ast.In, ast.NotIn)) for op in node.ops):
                continue
            if self._loop_depth(node) < 1:
                continue
            for comparator in node.comparators:
                if isinstance(comparator, ast.Name) and comparator.id in list_names:
                    self._add(
                        "PBH003",
                        "quadratic-membership",
                        "high",
                        node,
                        "O(n) membership test against list '%s' inside a loop "
                        "-> O(n^2) overall." % comparator.id,
                        "Hoist a set out of the loop: %s_index = set(%s)."
                        % (comparator.id, comparator.id),
                    )
                    break

    def _names_bound_to_lists(self, nodes) -> set[str]:
        names: set[str] = set()
        for node in nodes:
            if isinstance(node, ast.Assign):
                value = node.value
                is_list = isinstance(value, (ast.List, ast.ListComp)) or (
                    isinstance(value, ast.Call)
                    and isinstance(value.func, ast.Name)
                    and value.func.id == "list"
                )
                if is_list:
                    for target in node.targets:
                        if isinstance(target, ast.Name):
                            names.add(target.id)
            elif (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in {"append", "extend", "insert"}
                and isinstance(node.func.value, ast.Name)
            ):
                names.add(node.func.value.id)
        return names

    # ------------------------------------------------- PBH004 str += in a loop
    def _check_string_concat(self, nodes):
        str_names: set[str] = set()
        for node in nodes:
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant):
                if isinstance(node.value.value, str):
                    for target in node.targets:
                        if isinstance(target, ast.Name):
                            str_names.add(target.id)
        if not str_names:
            return
        for node in nodes:
            target = None
            if isinstance(node, ast.AugAssign) and isinstance(node.op, ast.Add):
                target = node.target
            elif (
                isinstance(node, ast.Assign)
                and len(node.targets) == 1
                and isinstance(node.value, ast.BinOp)
                and isinstance(node.value.op, ast.Add)
            ):
                target = node.targets[0]
            if not isinstance(target, ast.Name) or target.id not in str_names:
                continue
            if self._loop_depth(node) < 1:
                continue
            self._add(
                "PBH004",
                "string-concat-in-loop",
                "medium",
                node,
                "String '%s' is rebuilt by concatenation inside a loop -> quadratic "
                "copying." % target.id,
                "Append the pieces to a list and call ''.join(parts) once afterwards.",
            )

    # ------------------------------------------------------- PBH006 range(len)
    def _check_range_len(self, nodes):
        for node in nodes:
            if not isinstance(node, ast.For):
                continue
            it = node.iter
            if (
                isinstance(it, ast.Call)
                and isinstance(it.func, ast.Name)
                and it.func.id == "range"
                and len(it.args) == 1
                and isinstance(it.args[0], ast.Call)
                and isinstance(it.args[0].func, ast.Name)
                and it.args[0].func.id == "len"
            ):
                self._add(
                    "PBH006",
                    "range-len-iteration",
                    "low",
                    node,
                    "`for i in range(len(x))` indexes where it could iterate.",
                    "Use `for item in x`, or `for i, item in enumerate(x)`.",
                )

    # -------------------------------------------------- PBH007 mutable default
    def _check_mutable_defaults(self, nodes):
        mutable_calls = {"list", "dict", "set", "bytearray"}
        for node in nodes:
            if not isinstance(node, FUNC_NODES):
                continue
            defaults = list(node.args.defaults) + [
                d for d in node.args.kw_defaults if d is not None
            ]
            for default in defaults:
                bad = isinstance(default, (ast.List, ast.Dict, ast.Set)) or (
                    isinstance(default, ast.Call)
                    and isinstance(default.func, ast.Name)
                    and default.func.id in mutable_calls
                    and not default.args
                )
                if bad:
                    self._add(
                        "PBH007",
                        "mutable-default-arg",
                        "high",
                        node,
                        "Function '%s' has a mutable default argument; the same object "
                        "is shared by every call." % node.name,
                        "Default to None and build the container in the body.",
                    )
                    break

    # ------------------------------------------------------ PBH008 bare except
    def _check_bare_except(self, nodes):
        for node in nodes:
            if isinstance(node, ast.ExceptHandler) and node.type is None:
                self._add(
                    "PBH008",
                    "bare-except",
                    "medium",
                    node,
                    "Bare `except:` also swallows KeyboardInterrupt and SystemExit.",
                    "Catch `Exception`, or the specific error you can actually handle.",
                )

    # ----------------------------------------------------- PBH009 global state
    def _check_global_state(self, nodes):
        seen: set[str] = set()
        for node in nodes:
            if not isinstance(node, ast.Global):
                continue
            for name in node.names:
                if name in seen:
                    continue
                seen.add(name)
                self._add(
                    "PBH009",
                    "global-mutation",
                    "low",
                    node,
                    "Global '%s' is mutated from inside a function." % name,
                    "Pass state in and return it out; globals make profiling runs "
                    "order-dependent and defeat memoisation.",
                )

    # -------------------------------------------------------- PBH010 recursion
    def _check_recursion(self, nodes, report):
        for node in nodes:
            if not isinstance(node, FUNC_NODES):
                continue
            self_calls = sum(
                1
                for c in ast.walk(node)
                if isinstance(c, ast.Call)
                and isinstance(c.func, ast.Name)
                and c.func.id == node.name
            )
            if not self_calls:
                continue
            report.recursive_functions.append(node.name)
            memoised = any(self._is_cache_decorator(d) for d in node.decorator_list)
            if self_calls >= 2 and not memoised:
                self._add(
                    "PBH010",
                    "exponential-recursion",
                    "high",
                    node,
                    "'%s' recurses %d times per call with no cache -> exponential "
                    "branching." % (node.name, self_calls),
                    "Add @functools.cache / @functools.lru_cache, or rewrite iteratively.",
                )
            else:
                self._add(
                    "PBH010",
                    "recursion",
                    "info",
                    node,
                    "'%s' is recursive%s"
                    % (node.name, " (memoised)." if memoised else "; depth is bounded "
                       "by sys.recursionlimit."),
                    "Recursion is invisible to the AST loop-depth heuristic; the "
                    "empirical scaling fit covers it instead.",
                )

    @staticmethod
    def _is_cache_decorator(node: ast.AST) -> bool:
        if isinstance(node, ast.Call):
            node = node.func
        if isinstance(node, ast.Attribute):
            return "cache" in node.attr.lower()
        if isinstance(node, ast.Name):
            return "cache" in node.id.lower()
        return False


def analyze(path, source=None) -> StaticReport:
    """Analyse ``path`` and return its :class:`StaticReport`."""
    return Analyzer(path, source).run()
