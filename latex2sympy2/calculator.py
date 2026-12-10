"""Instance calculator: definitions, assumptions, transactions and evaluation."""
from copy import deepcopy
from threading import RLock
from types import MappingProxyType

import sympy
from sympy import simplify

from .converter import SemanticConverter
from .parser import LatexParser, ParserOptions
from .printer import LatexPrinter
from .state import CalculatorState


def _evaluate_result(result, substitutions, max_sub_count=16, solution_lists=()):
    if isinstance(result, list):
        # Compound assignments historically return a list of solution
        # equations. Preserve their unknowns even when the same name already
        # has a session value, as the legacy latex2latex contract does.
        if any(result is solutions for solutions in solution_lists):
            return result
        return [_evaluate_result(x, substitutions, max_sub_count, solution_lists) for x in result]
    if isinstance(result, tuple):
        return tuple(_evaluate_result(x, substitutions, max_sub_count, solution_lists) for x in result)
    if isinstance(result, dict):
        return {k: _evaluate_result(v, substitutions, max_sub_count, solution_lists) for k, v in result.items()}
    if isinstance(result, sympy.core.relational.Relational):
        return result.func(
            _evaluate_result(result.lhs, substitutions, max_sub_count, solution_lists),
            _evaluate_result(result.rhs, substitutions, max_sub_count, solution_lists),
            evaluate=False,
        )
    if isinstance(result, (sympy.Basic, sympy.MatrixBase)):
        current = result
        seen = []
        def substitute(expr):
            # MatrixSymbol substitution uses ordinary SymPy matrix semantics:
            # simultaneous scalar dummy replacements are invalid matrix operands.
            free = expr.free_symbols
            relevant = {k: v for k, v in substitutions.items() if k in free}
            by_name = {k.name: v for k, v in substitutions.items() if isinstance(k, sympy.Symbol)}
            # Stored expressions may predate a change to the symbol's
            # assumptions. A session definition is identified by its name.
            for key in free:
                if isinstance(key, sympy.Symbol) and key not in relevant and key.name in by_name:
                    relevant[key] = by_name[key.name]
            if any(isinstance(k, sympy.MatrixSymbol) for k in relevant):
                matrix_values = {k: v for k, v in relevant.items() if isinstance(k, sympy.MatrixSymbol)}
                return expr.xreplace(matrix_values).subs(
                    {k: v for k, v in relevant.items() if k not in matrix_values}, simultaneous=True
                )
            return expr.subs(relevant, simultaneous=True)
        for _ in range(max_sub_count):
            updated = substitute(current)
            if updated == current:
                break
            if any(updated == prior for prior in seen):
                raise ValueError("Cyclic calculator definitions")
            seen.append(current)
            current = updated
        else:
            if substitute(current) != current:
                raise ValueError("Calculator definitions did not converge")
        return simplify(current.doit().doit())
    return result


class LatexCalculator:
    """A calculator with explicit instance-owned state and reusable syntax/printer components.

    parse() is pure, execute() applies the established calculator assignment
    semantics, and resolve() evaluates a parsed SymPy result. No module-global
    state or context-local switching is used by this class.
    """
    _allowed_assumptions = frozenset({
        "real", "positive", "negative", "nonnegative", "nonpositive",
        "integer", "rational", "irrational", "complex", "finite", "zero",
        "nonzero", "even", "odd", "imaginary",
    })

    def __init__(self, real=None, max_sub_count=16, *, strict=True, strict_tex_tokens=True):
        self._validate_real(real)
        if type(max_sub_count) is not int or not 1 <= max_sub_count <= 100:
            raise ValueError("max_sub_count must be between 1 and 100")
        self.max_sub_count = max_sub_count
        self._lock = RLock()
        self._initial_real = real
        self._parser = LatexParser(ParserOptions(strict, strict_tex_tokens))
        self.reset()

    @staticmethod
    def _validate_real(value):
        if value is not None and not isinstance(value, bool):
            raise TypeError("real must be True, False or None")

    @property
    def options(self):
        return self._parser.options

    @property
    def variables(self):
        with self._lock:
            return MappingProxyType(deepcopy(self._state.var))

    @property
    def bindings(self):
        with self._lock:
            return MappingProxyType(deepcopy(self._state.variances))

    @property
    def functions(self):
        with self._lock:
            return MappingProxyType(deepcopy(self._state.functions))

    @property
    def assumptions(self):
        with self._lock:
            return MappingProxyType({name: MappingProxyType(dict(facts)) for name, facts in self._state.assumptions.items()})

    @property
    def is_real(self):
        with self._lock:
            return self._state.is_real

    @property
    def frac_type(self):
        with self._lock:
            return self._printer.fraction_style

    # Older names remain readable for CalculatorSession integrations.
    @property
    def var(self):
        return self.variables

    @property
    def variances(self):
        return self.bindings

    def reset(self):
        with self._lock:
            self._state = CalculatorState.with_defaults(self._initial_real)
            self._printer = LatexPrinter()

    def _run(self, operation):
        with self._lock:
            snapshot = self._state.copy()
            fraction_style = self._printer.fraction_style
            try:
                return operation()
            except Exception:
                self._state = snapshot
                self._printer.fraction_style = fraction_style
                raise

    def _convert(self, tex, variable_values=None, *, assignments=True, pure=False, with_provenance=False):
        state = self._state.copy() if pure else self._state
        converter = SemanticConverter(self._parser, state, variable_values, assignments=assignments)
        result = converter.convert(tex)
        if not pure:
            self._printer.observe(tex)
        return (result, tuple(converter.solution_lists)) if with_provenance else result

    def parse(self, tex, variable_values=None):
        """Pure mathematical conversion; single and double equals both yield Eq."""
        with self._lock:
            return self._convert(tex, variable_values, assignments=False, pure=True)

    def latex2sympy(self, tex, variable_values=None):
        """Compatibility entry point: raw conversion including assignments."""
        return self._run(lambda: self._convert(tex, variable_values))

    def resolve(self, expr, *, exclude=()):
        """Resolve definitions in an existing SymPy expression, with optional unknowns."""
        with self._lock:
            names = {getattr(item, "name", item) for item in exclude}
            definitions = {key: value for key, value in self._state.variances.items()
                           if getattr(key, "name", None) not in names}
            return _evaluate_result(expr, definitions, self.max_sub_count)

    def _execute_result(self, tex, variable_values):
        result, solution_lists = self._convert(tex, variable_values, with_provenance=True)
        return _evaluate_result(result, self._state.variances, self.max_sub_count, solution_lists)

    def execute(self, tex, variable_values=None):
        """Execute calculator input, applying assignments and evaluating definitions."""
        return self._run(lambda: self._execute_result(tex, variable_values))

    evaluate = execute

    def render(self, expr):
        with self._lock:
            return self._printer.render(expr)

    latex = render

    def calculate(self, tex, variable_values=None):
        """Execute and render in one transaction."""
        return self._run(lambda: self._printer.render(self._execute_result(tex, variable_values)))

    latex2latex = calculate

    def set_default_real(self, value):
        self._validate_real(value)

        def operation():
            self._state.is_real = value
            self._state.variances = {
                (self._state.symbol(key.name) if isinstance(key, sympy.Symbol) else key): item
                for key, item in self._state.variances.items()
            }
        self._run(operation)

    set_real = set_default_real

    def set_variances(self, mapping):
        """Compatibility bulk replace; explicit define/undefine are preferred."""
        with self._lock:
            self._state.variances = deepcopy(dict(mapping))
            self._state.var = {str(key): value for key, value in self._state.variances.items()}

    def _name(self, text):
        parsed = self._convert(text, assignments=False, pure=True)
        if not isinstance(parsed, (sympy.Symbol, sympy.MatrixSymbol)):
            raise ValueError("Expected a single mathematical symbol")
        return parsed.name

    def set_assumptions(self, name, **assumptions):
        if not assumptions.keys() <= self._allowed_assumptions:
            raise ValueError("Unsupported mathematical assumption")
        if any(not isinstance(value, bool) for value in assumptions.values()):
            raise TypeError("Assumptions must be boolean")

        def operation():
            symbol_name = self._name(name)
            sympy.Symbol(symbol_name, **assumptions)
            if assumptions:
                self._state.assumptions[symbol_name] = dict(assumptions)
            else:
                self._state.assumptions.pop(symbol_name, None)
            for key in list(self._state.variances):
                if isinstance(key, sympy.Symbol) and key.name == symbol_name:
                    value = self._state.variances.pop(key)
                    self._state.variances[self._state.symbol(symbol_name)] = value
        self._run(operation)

    def define(self, name, expression):
        def operation():
            symbol_name = self._name(name)
            value = self._convert(expression, assignments=False, pure=True) if isinstance(expression, str) else expression
            if not isinstance(value, (sympy.Basic, sympy.MatrixBase)):
                if isinstance(value, (int, float, complex)):
                    value = sympy.sympify(value)
                else:
                    raise TypeError("Expected a mathematical expression")
            self._state.store_definition(self._state.symbol(symbol_name), value)
            return deepcopy(value)
        return self._run(operation)

    def define_function(self, name, parameters, expression):
        """Create a symbolic Lambda from mathematical input, not executable Python."""
        def operation():
            function_name = self._name(name)
            params = [self._convert(p, assignments=False, pure=True) for p in parameters]
            if not all(isinstance(p, sympy.Symbol) for p in params) or len(set(params)) != len(params):
                raise ValueError("Function parameters must be distinct symbols")
            body = self._convert(expression, assignments=False, pure=True) if isinstance(expression, str) else expression
            if not isinstance(body, sympy.Expr):
                raise TypeError("Expected a mathematical function body")
            function = sympy.Lambda(tuple(params), body)
            self._state.functions[function_name] = function
            self._state.function_spellings[name.strip()] = function_name
            return function
        return self._run(operation)

    def undefine(self, name):
        def operation():
            symbol_name = self._name(name)
            self._state.var.pop(symbol_name, None)
            self._state.assumptions.pop(symbol_name, None)
            self._state.functions.pop(symbol_name, None)
            self._state.function_spellings = {k: v for k, v in self._state.function_spellings.items() if v != symbol_name}
            for key in list(self._state.variances):
                if getattr(key, "name", None) == symbol_name:
                    del self._state.variances[key]
        self._run(operation)


class CalculatorSession(LatexCalculator):
    """Compatibility class retaining v1 token and incomplete-input policies."""
    def __init__(self, real=None, max_sub_count=16, *, strict=False, strict_tex_tokens=False):
        super().__init__(real, max_sub_count, strict=strict, strict_tex_tokens=strict_tex_tokens)
