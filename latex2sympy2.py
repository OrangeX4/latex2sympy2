import sympy
from contextvars import ContextVar
from threading import RLock
from copy import deepcopy
from sympy import matrix_symbols, simplify, factor, expand, apart, expand_trig
from antlr4 import InputStream, CommonTokenStream

try:
    from latex2sympy2_normalization import normalize_latex, mark_defined_function_calls, split_function_arguments
except ImportError:
    from .latex2sympy2_normalization import normalize_latex, mark_defined_function_calls, split_function_arguments
from antlr4.error.ErrorListener import ErrorListener

try:
    from gen.PSParser import PSParser
    from gen.PSLexer import PSLexer
    from gen.PSListener import PSListener
except Exception:
    from .gen.PSParser import PSParser
    from .gen.PSLexer import PSLexer
    from .gen.PSListener import PSListener

from sympy.printing.str import StrPrinter

try:
    from latex2sympy2_values import coerce_placeholder
except ImportError:
    from .latex2sympy2_values import coerce_placeholder

import hashlib
import re

is_real = None

frac_type = r'\frac'

variances = {}
var = {}

VARIABLE_VALUES = {}


_active_session = ContextVar("latex2sympy2_session", default=None)
_active_values = ContextVar("latex2sympy2_variable_values", default=None)


def _get_state(name):
    session = _active_session.get()
    return globals()[name] if session is None else getattr(session, name)


def _set_state(name, value):
    session = _active_session.get()
    if session is None:
        globals()[name] = value
    else:
        setattr(session, name, value)


def _symbol(name):
    session = _active_session.get()
    assumptions = {"real": _get_state("is_real")}
    if session is not None:
        explicit = session.assumptions.get(name, {})
        # A specific assumption (e.g. positive or imaginary) takes precedence
        # over the session-wide real-symbol default if it implies realness.
        if explicit and sympy.Symbol(name, **explicit).is_real is not None:
            assumptions.pop("real", None)
        assumptions.update(explicit)
    return sympy.Symbol(name, **assumptions)


def _store_definition(symbol, value):
    """Update one name consistently, retaining legacy global assignment semantics."""
    context = _active_session.get()
    if context is None:
        _get_state("variances")[symbol] = value
        _get_state("var")[str(symbol)] = value
        return
    name = symbol.name
    for key in list(context.variances):
        if getattr(key, "name", None) == name:
            del context.variances[key]
    context.variances[_symbol(name)] = value
    if getattr(value, "is_Matrix", False):
        context.variances[sympy.MatrixSymbol(name, *value.shape)] = value
    context.var[name] = value


def _variable_values():
    values = _active_values.get()
    return {} if values is None else values


def _fraction_style(text):
    for style in (r"\tfrac", r"\dfrac", r"\frac", r"\sfrac"):
        if style in text:
            _set_state("frac_type", r"\frac" if style == r"\sfrac" else style)
            return


def _evaluate_result(result, substitutions, max_sub_count=16):
    if isinstance(result, list):
        # Compound assignments historically return a list of solution
        # equations. Preserve their unknowns even when the same name already
        # has a session value, as the legacy latex2latex contract does.
        if result and all(isinstance(x, sympy.Equality) for x in result):
            return result
        return [_evaluate_result(x, substitutions, max_sub_count) for x in result]
    if isinstance(result, tuple):
        return tuple(_evaluate_result(x, substitutions, max_sub_count) for x in result)
    if isinstance(result, dict):
        return {k: _evaluate_result(v, substitutions, max_sub_count) for k, v in result.items()}
    if isinstance(result, sympy.core.relational.Relational):
        return result.func(
            _evaluate_result(result.lhs, substitutions, max_sub_count),
            _evaluate_result(result.rhs, substitutions, max_sub_count),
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


class CalculatorSession:
    """An independent calculator with per-session state and transactional operations."""
    _allowed_assumptions = frozenset({
        "real", "positive", "negative", "nonnegative", "nonpositive",
        "integer", "rational", "irrational", "complex", "finite", "zero",
        "nonzero", "even", "odd", "imaginary",
    })

    def __init__(self, real=None, max_sub_count=16):
        if real is not None and not isinstance(real, bool):
            raise TypeError("real must be True, False or None")
        if type(max_sub_count) is not int or not 1 <= max_sub_count <= 100:
            raise ValueError("max_sub_count must be between 1 and 100")
        self.max_sub_count = max_sub_count
        self._lock = RLock()
        self._initial_real = real
        self.reset()

    def reset(self):
        with self._lock:
            self.is_real = self._initial_real
            self.frac_type = r"\frac"
            self.assumptions = {}
            self.functions = {}
            self.function_spellings = {}
            self.variances, self.var = _initial_definitions()

    def _run(self, operation):
        with self._lock:
            snapshot = (
                self.is_real, self.frac_type, self.variances.copy(),
                self.var.copy(), deepcopy(self.assumptions), self.functions.copy(), self.function_spellings.copy(),
            )
            token = _active_session.set(self)
            try:
                return operation()
            except Exception:
                (self.is_real, self.frac_type, self.variances, self.var,
                 self.assumptions, self.functions, self.function_spellings) = snapshot
                raise
            finally:
                _active_session.reset(token)

    def latex2sympy(self, tex, variable_values=None):
        return self._run(lambda: latex2sympy(tex, variable_values))

    def latex2latex(self, tex, variable_values=None):
        return self._run(lambda: latex(_evaluate_result(latex2sympy(tex, variable_values), self.variances, self.max_sub_count)))

    def evaluate(self, tex, variable_values=None):
        return self._run(lambda: _evaluate_result(latex2sympy(tex, variable_values), self.variances, self.max_sub_count))

    def latex(self, expr):
        return self._run(lambda: latex(expr))

    def set_real(self, value):
        if value is not None and not isinstance(value, bool):
            raise TypeError("real must be True, False or None")
        def operation():
            self.is_real = value
            self.variances = {
                (_symbol(key.name) if isinstance(key, sympy.Symbol) else key): item
                for key, item in self.variances.items()
            }
        self._run(operation)

    def set_variances(self, mapping):
        with self._lock:
            self.variances = dict(mapping)
            self.var = {str(key): value for key, value in self.variances.items()}

    def _name(self, text):
        parsed = latex2sympy(text)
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
                self.assumptions[symbol_name] = dict(assumptions)
            else:
                self.assumptions.pop(symbol_name, None)
            for key in list(self.variances):
                if isinstance(key, sympy.Symbol) and key.name == symbol_name:
                    value = self.variances.pop(key)
                    self.variances[_symbol(symbol_name)] = value
        self._run(operation)

    def define(self, name, expression):
        def operation():
            symbol_name = self._name(name)
            value = latex2sympy(expression) if isinstance(expression, str) else expression
            if not isinstance(value, (sympy.Basic, sympy.MatrixBase)):
                if isinstance(value, (int, float, complex)):
                    value = sympy.sympify(value)
                else:
                    raise TypeError("Expected a mathematical expression")
            _store_definition(_symbol(symbol_name), value)
            return value
        return self._run(operation)

    def define_function(self, name, parameters, expression):
        """Store a symbolic Lambda from LaTeX parameters and body, never Python code."""
        def operation():
            function_name = self._name(name)
            params = [latex2sympy(p) for p in parameters]
            if not all(isinstance(p, sympy.Symbol) for p in params) or len(set(params)) != len(params):
                raise ValueError("Function parameters must be distinct symbols")
            body = latex2sympy(expression) if isinstance(expression, str) else expression
            if not isinstance(body, sympy.Expr):
                raise TypeError("Expected a mathematical function body")
            function = sympy.Lambda(tuple(params), body)
            self.functions[function_name] = function
            self.function_spellings[name.strip()] = function_name
            return function
        return self._run(operation)

    def undefine(self, name):
        def operation():
            symbol_name = self._name(name)
            self.var.pop(symbol_name, None)
            self.assumptions.pop(symbol_name, None)
            self.functions.pop(symbol_name, None)
            self.function_spellings = {k: v for k, v in self.function_spellings.items() if v != symbol_name}
            for key in list(self.variances):
                if getattr(key, "name", None) == symbol_name:
                    del self.variances[key]
        self._run(operation)


def set_real(value):
    global is_real
    is_real = value


def set_variances(vars):
    global variances
    variances = vars
    global var
    var = {}
    for variance in vars:
        var[str(variance)] = vars[variance]


def latex2sympy(sympy: str, variable_values=None):
    """Parse LaTeX using the historical assignment/conversion contract."""
    global VARIABLE_VALUES
    tex = sympy  # Preserve the historical keyword argument.
    _fraction_style(tex)
    values = _active_values.get() if variable_values is None else variable_values
    if values is None:
        values = {}
    if _active_session.get() is None and _active_values.get() is None:
        VARIABLE_VALUES = values
    token = _active_values.set(values)
    try:
        normalized = normalize_latex(tex)
        session = _active_session.get()
        if session is not None:
            normalized = mark_defined_function_calls(normalized, session.function_spellings)
        return _parse_latex(normalized)
    finally:
        _active_values.reset(token)


def _parse_latex(sympy):
    # setup listener
    matherror = MathErrorListener(sympy)

    # stream input
    stream = InputStream(sympy)
    lex = PSLexer(stream)
    lex.removeErrorListeners()
    lex.addErrorListener(matherror)

    tokens = CommonTokenStream(lex)
    parser = PSParser(tokens)

    # remove default console error listener
    parser.removeErrorListeners()
    parser.addErrorListener(matherror)

    # process the input
    return_data = None
    math = parser.math()

    # if a list
    if math.relation_list():
        return_data = []

        # go over list items
        relation_list = math.relation_list().relation_list_content()
        for list_item in relation_list.relation():
            expr = convert_relation(list_item)
            return_data.append(expr)

    # if not, do default
    else:
        relation = math.relation()
        return_data = convert_relation(relation)

    return return_data


class MathErrorListener(ErrorListener):
    def __init__(self, src):
        super(ErrorListener, self).__init__()
        self.src = src

    def syntaxError(self, recog, symbol, line, col, msg, e):
        fmt = "%s\n%s\n%s"
        marker = "~" * col + "^"

        if msg.startswith("missing"):
            err = fmt % (msg, self.src, marker)
        elif msg.startswith("no viable"):
            err = fmt % ("I expected something else here", self.src, marker)
        elif msg.startswith("mismatched"):
            names = PSParser.literalNames
            expected = [names[i] for i in e.getExpectedTokens() if i < len(names)]
            if len(expected) < 10:
                expected = " ".join(expected)
                err = (fmt % ("I expected one of these: " + expected,
                              self.src, marker))
            else:
                err = (fmt % ("I expected something else here", self.src, marker))
        else:
            err = fmt % ("I don't understand this", self.src, marker)
        raise Exception(err)


def convert_relation(rel):
    if rel.expr():
        return convert_expr(rel.expr())

    lh = convert_relation(rel.relation(0))
    rh = convert_relation(rel.relation(1))
    if rel.LT():
        return sympy.StrictLessThan(lh, rh, evaluate=False)
    elif rel.LTE():
        return sympy.LessThan(lh, rh, evaluate=False)
    elif rel.GT():
        return sympy.StrictGreaterThan(lh, rh, evaluate=False)
    elif rel.GTE():
        return sympy.GreaterThan(lh, rh, evaluate=False)
    elif rel.EQUAL():
        return sympy.Eq(lh, rh, evaluate=False)
    elif rel.ASSIGNMENT():
        # Use the active calculator definitions
        if lh.is_Symbol or (_active_session.get() is not None and isinstance(lh, sympy.MatrixSymbol)):
            # set value
            _store_definition(lh, rh)
            return rh
        else:
            # find the symbols in lh - rh
            equation = lh - rh
            syms = equation.atoms(sympy.Symbol)
            if len(syms) > 0:
                # Solve equation
                result = []
                for sym in syms:
                    values = sympy.solve(equation, sym)
                    for value in values:
                        result.append(sympy.Eq(sym, value, evaluate=False))
                return result
            else:
                return sympy.Eq(lh, rh, evaluate=False)
    elif rel.IN():
        # Use the active calculator definitions
        if hasattr(rh, 'is_Pow') and rh.is_Pow and hasattr(rh.exp, 'is_Mul'):
            n = rh.exp.args[0]
            m = rh.exp.args[1]
            if n in _get_state("variances"):
                n = _get_state("variances")[n]
            if m in _get_state("variances"):
                m = _get_state("variances")[m]
            rh = sympy.MatrixSymbol(lh, n, m)
            _store_definition(lh, rh)
        else:
            raise Exception("Don't support this form of definition of matrix symbol.")
        return lh
    elif rel.UNEQUAL():
        return sympy.Ne(lh, rh, evaluate=False)


def convert_expr(expr):
    if expr.additive():
        return convert_add(expr.additive())


def convert_elementary_transform(matrix, transform):
    if transform.transform_scale():
        transform_scale = transform.transform_scale()
        transform_atom = transform_scale.transform_atom()
        k = None
        num = int(transform_atom.NUMBER().getText()) - 1
        if transform_scale.expr():
            k = convert_expr(transform_scale.expr())
        elif transform_scale.group():
            k = convert_expr(transform_scale.group().expr())
        elif transform_scale.SUB():
            k = -1
        else:
            k = 1
        if transform_atom.LETTER_NO_E().getText() == 'r':
            matrix = matrix.elementary_row_op(op='n->kn', row=num, k=k)
        elif transform_atom.LETTER_NO_E().getText() == 'c':
            matrix = matrix.elementary_col_op(op='n->kn', col=num, k=k)
        else:
            raise Exception('Row and col don\'s match')

    elif transform.transform_swap():
        first_atom = transform.transform_swap().transform_atom()[0]
        second_atom = transform.transform_swap().transform_atom()[1]
        first_num = int(first_atom.NUMBER().getText()) - 1
        second_num = int(second_atom.NUMBER().getText()) - 1
        if first_atom.LETTER_NO_E().getText() != second_atom.LETTER_NO_E().getText():
            raise Exception('Row and col don\'s match')
        elif first_atom.LETTER_NO_E().getText() == 'r':
            matrix = matrix.elementary_row_op(op='n<->m', row1=first_num, row2=second_num)
        elif first_atom.LETTER_NO_E().getText() == 'c':
            matrix = matrix.elementary_col_op(op='n<->m', col1=first_num, col2=second_num)
        else:
            raise Exception('Row and col don\'s match')

    elif transform.transform_assignment():
        first_atom = transform.transform_assignment().transform_atom()
        second_atom = transform.transform_assignment().transform_scale().transform_atom()
        transform_scale = transform.transform_assignment().transform_scale()
        k = None
        if transform_scale.expr():
            k = convert_expr(transform_scale.expr())
        elif transform_scale.group():
            k = convert_expr(transform_scale.group().expr())
        elif transform_scale.SUB():
            k = -1
        else:
            k = 1
        first_num = int(first_atom.NUMBER().getText()) - 1
        second_num = int(second_atom.NUMBER().getText()) - 1
        if first_atom.LETTER_NO_E().getText() != second_atom.LETTER_NO_E().getText():
            raise Exception('Row and col don\'s match')
        elif first_atom.LETTER_NO_E().getText() == 'r':
            matrix = matrix.elementary_row_op(op='n->n+km', k=k, row1=first_num, row2=second_num)
        elif first_atom.LETTER_NO_E().getText() == 'c':
            matrix = matrix.elementary_col_op(op='n->n+km', k=k, col1=first_num, col2=second_num)
        else:
            raise Exception('Row and col don\'s match')

    return matrix


def convert_matrix(matrix):
    # build matrix
    row = matrix.matrix_row()
    tmp = []
    rows = 0
    mat = None

    for r in row:
        tmp.append([])
        for expr in r.expr():
            tmp[rows].append(convert_expr(expr))
        rows = rows + 1

    mat = sympy.Matrix(tmp)

    if hasattr(matrix, 'MATRIX_XRIGHTARROW') and matrix.MATRIX_XRIGHTARROW():
        transforms_list = matrix.elementary_transforms()
        if len(transforms_list) == 1:
            for transform in transforms_list[0].elementary_transform():
                mat = convert_elementary_transform(mat, transform)
        elif len(transforms_list) == 2:
            # firstly transform top of xrightarrow
            for transform in transforms_list[1].elementary_transform():
                mat = convert_elementary_transform(mat, transform)
            # firstly transform bottom of xrightarrow
            for transform in transforms_list[0].elementary_transform():
                mat = convert_elementary_transform(mat, transform)

    return mat


def add_flat(lh, rh):
    if hasattr(lh, 'is_Add') and lh.is_Add or hasattr(rh, 'is_Add') and rh.is_Add:
        args = []
        if hasattr(lh, 'is_Add') and lh.is_Add:
            args += list(lh.args)
        else:
            args += [lh]
        if hasattr(rh, 'is_Add') and rh.is_Add:
            args = args + list(rh.args)
        else:
            args += [rh]
        return sympy.Add(*args, evaluate=False)
    else:
        return sympy.Add(lh, rh, evaluate=False)


def mat_add_flat(lh, rh):
    if hasattr(lh, 'is_MatAdd') and lh.is_MatAdd or hasattr(rh, 'is_MatAdd') and rh.is_MatAdd:
        args = []
        if hasattr(lh, 'is_MatAdd') and lh.is_MatAdd:
            args += list(lh.args)
        else:
            args += [lh]
        if hasattr(rh, 'is_MatAdd') and rh.is_MatAdd:
            args = args + list(rh.args)
        else:
            args += [rh]
        return sympy.MatAdd(*[arg.doit() for arg in args], evaluate=False)
    else:
        return sympy.MatAdd(lh.doit(), rh.doit(), evaluate=False)


def mul_flat(lh, rh):
    if hasattr(lh, 'is_Mul') and lh.is_Mul or hasattr(rh, 'is_Mul') and rh.is_Mul:
        args = []
        if hasattr(lh, 'is_Mul') and lh.is_Mul:
            args += list(lh.args)
        else:
            args += [lh]
        if hasattr(rh, 'is_Mul') and rh.is_Mul:
            args = args + list(rh.args)
        else:
            args += [rh]
        return sympy.Mul(*args, evaluate=False)
    else:
        return sympy.Mul(lh, rh, evaluate=False)


def mat_mul_flat(lh, rh):
    if hasattr(lh, 'is_MatMul') and lh.is_MatMul or hasattr(rh, 'is_MatMul') and rh.is_MatMul:
        args = []
        if hasattr(lh, 'is_MatMul') and lh.is_MatMul:
            args += list(lh.args)
        else:
            args += [lh]
        if hasattr(rh, 'is_MatMul') and rh.is_MatMul:
            args = args + list(rh.args)
        else:
            args += [rh]
        return sympy.MatMul(*[arg.doit() for arg in args], evaluate=False)
    else:
        if hasattr(lh, 'doit') and hasattr(rh, 'doit'):
            return sympy.MatMul(lh.doit(), rh.doit(), evaluate=False)
        elif hasattr(lh, 'doit') and not hasattr(rh, 'doit'):
            return sympy.MatMul(lh.doit(), rh, evaluate=False)
        elif not hasattr(lh, 'doit') and hasattr(rh, 'doit'):
            return sympy.MatMul(lh, rh.doit(), evaluate=False)
        else:
            return sympy.MatMul(lh, rh, evaluate=False)


def convert_add(add):
    if add.ADD():
        lh = convert_add(add.additive(0))
        rh = convert_add(add.additive(1))

        if lh.is_Matrix or rh.is_Matrix:
            return mat_add_flat(lh, rh)
        else:
            return add_flat(lh, rh)
    elif add.SUB():
        lh = convert_add(add.additive(0))
        rh = convert_add(add.additive(1))

        if lh.is_Matrix or rh.is_Matrix:
            return mat_add_flat(lh, mat_mul_flat(-1, rh))
        else:
            # If we want to force ordering for variables this should be:
            # return Sub(lh, rh, evaluate=False)
            if not rh.is_Matrix and rh.func.is_Number:
                rh = -rh
            else:
                rh = mul_flat(-1, rh)
            return add_flat(lh, rh)
    else:
        return convert_mp(add.mp())


def convert_mp(mp):
    if hasattr(mp, 'mp'):
        mp_left = mp.mp(0)
        mp_right = mp.mp(1)
    else:
        mp_left = mp.mp_nofunc(0)
        mp_right = mp.mp_nofunc(1)

    if mp.MUL() or mp.CMD_TIMES() or mp.CMD_CDOT():
        lh = convert_mp(mp_left)
        rh = convert_mp(mp_right)

        if lh.is_Matrix or rh.is_Matrix:
            return mat_mul_flat(lh, rh)
        else:
            return mul_flat(lh, rh)
    elif mp.DIV() or mp.CMD_DIV() or mp.COLON():
        lh = convert_mp(mp_left)
        rh = convert_mp(mp_right)
        if lh.is_Matrix or rh.is_Matrix:
            return sympy.MatMul(lh, sympy.Pow(rh, -1, evaluate=False), evaluate=False)
        else:
            return sympy.Mul(lh, sympy.Pow(rh, -1, evaluate=False), evaluate=False)
    elif mp.CMD_MOD():
        lh = convert_mp(mp_left)
        rh = convert_mp(mp_right)
        if rh.is_Matrix:
            raise Exception("Cannot perform modulo operation with a matrix as an operand")
        else:
            return sympy.Mod(lh, rh, evaluate=False)
    else:
        if hasattr(mp, 'unary'):
            return convert_unary(mp.unary())
        else:
            return convert_unary(mp.unary_nofunc())


def convert_unary(unary):
    if hasattr(unary, 'unary'):
        nested_unary = unary.unary()
    else:
        nested_unary = unary.unary_nofunc()
    if hasattr(unary, 'postfix_nofunc'):
        first = unary.postfix()
        tail = unary.postfix_nofunc()
        postfix = [first] + tail
    else:
        postfix = unary.postfix()

    if unary.ADD():
        return convert_unary(nested_unary)
    elif unary.SUB():
        tmp_convert_nested_unary = convert_unary(nested_unary)
        if tmp_convert_nested_unary.is_Matrix:
            return mat_mul_flat(-1, tmp_convert_nested_unary, evaluate=False)
        else:
            if tmp_convert_nested_unary.func.is_Number:
                return -tmp_convert_nested_unary
            else:
                return mul_flat(-1, tmp_convert_nested_unary)
    elif postfix:
        return convert_postfix_list(postfix)


class _DerivativeOperator:
    def __init__(self, *variables):
        self.variables = variables


def convert_postfix_list(arr, i=0):
    if i >= len(arr):
        raise Exception("Index out of bounds")

    res = convert_postfix(arr[i])

    if isinstance(res, _DerivativeOperator):
        if i == len(arr) - 1:
            raise Exception("Expected expression for derivative")
        expr = convert_postfix_list(arr, i + 1)
        return sympy.Derivative(expr, *res.variables)

    if isinstance(res, sympy.Expr) or isinstance(res, sympy.Matrix) or res is sympy.S.EmptySet:
        if i == len(arr) - 1:
            return res  # nothing to multiply by
        else:
            # multiply by next
            rh = convert_postfix_list(arr, i + 1)

            if res.is_Matrix or rh.is_Matrix:
                return mat_mul_flat(res, rh)
            else:
                return mul_flat(res, rh)
    elif isinstance(res, tuple) or isinstance(res, list) or isinstance(res, dict):
        return res
    else:
        raise TypeError(f"Unexpected postfix result: {type(res).__name__}")


def do_subs(expr, at):
    if at.expr():
        at_expr = convert_expr(at.expr())
        syms = at_expr.atoms(sympy.Symbol)
        if len(syms) == 0:
            return expr
        elif len(syms) > 0:
            sym = next(iter(syms))
            return expr.subs(sym, at_expr)
    elif at.equality():
        lh = convert_expr(at.equality().expr(0))
        rh = convert_expr(at.equality().expr(1))
        return expr.subs(lh, rh)


def convert_postfix(postfix):
    if hasattr(postfix, 'exp'):
        exp_nested = postfix.exp()
    else:
        exp_nested = postfix.exp_nofunc()

    exp = convert_exp(exp_nested)
    for op in postfix.postfix_op():
        if op.BANG():
            if isinstance(exp, _DerivativeOperator):
                raise Exception("Cannot apply postfix to derivative")
            exp = sympy.factorial(exp, evaluate=False)
        elif op.eval_at():
            ev = op.eval_at()
            at_b = None
            at_a = None
            if ev.eval_at_sup():
                at_b = do_subs(exp, ev.eval_at_sup())
            if ev.eval_at_sub():
                at_a = do_subs(exp, ev.eval_at_sub())
            if at_b is not None and at_a is not None:
                exp = add_flat(at_b, mul_flat(at_a, -1))
            elif at_b is not None:
                exp = at_b
            elif at_a is not None:
                exp = at_a
        elif op.transpose():
            try:
                exp = exp.T
            except:
                try:
                    exp = sympy.transpose(exp)
                except:
                    pass
                pass

    return exp


def convert_exp(exp):
    if hasattr(exp, 'exp'):
        exp_nested = exp.exp()
    else:
        exp_nested = exp.exp_nofunc()

    if exp_nested:
        base = convert_exp(exp_nested)
        if isinstance(base, _DerivativeOperator):
            raise Exception("Cannot raise derivative to power")
        if exp.atom():
            exponent = convert_atom(exp.atom())
        elif exp.expr():
            exponent = convert_expr(exp.expr())
        return sympy.Pow(base, exponent, evaluate=False)
    else:
        if hasattr(exp, 'comp'):
            return convert_comp(exp.comp())
        else:
            return convert_comp(exp.comp_nofunc())


def convert_comp(comp):
    if comp.group():
        return convert_expr(comp.group().expr())
    elif comp.norm_group():
        return convert_expr(comp.norm_group().expr()).norm()
    elif comp.abs_group():
        return sympy.Abs(convert_expr(comp.abs_group().expr()), evaluate=False)
    elif comp.floor_group():
        return handle_floor(convert_expr(comp.floor_group().expr()))
    elif comp.ceil_group():
        return handle_ceil(convert_expr(comp.ceil_group().expr()))
    elif comp.atom():
        return convert_atom(comp.atom())
    elif comp.frac():
        return convert_frac(comp.frac())
    elif comp.binom():
        return convert_binom(comp.binom())
    elif comp.matrix():
        return convert_matrix(comp.matrix())
    elif comp.det():
        # Use the active calculator definitions
        return convert_matrix(comp.det()).subs(_get_state("variances")).det()
    elif comp.func():
        return convert_func(comp.func())


def convert_atom(atom):
    if atom.atom_expr():
        atom_expr = atom.atom_expr()

        # find the atom's text
        atom_text = ''
        if atom_expr.LETTER_NO_E():
            atom_text = atom_expr.LETTER_NO_E().getText()
            if atom_text == "I":
                return sympy.I
        elif atom_expr.GREEK_CMD():
            atom_text = atom_expr.GREEK_CMD().getText()[1:].strip()
        elif atom_expr.OTHER_SYMBOL_CMD():
            atom_text = atom_expr.OTHER_SYMBOL_CMD().getText().strip()
            if atom_text in (r'\emptyset', r'\varnothing'):
                return sympy.S.EmptySet
        elif atom_expr.accent():
            atom_accent = atom_expr.accent()
            # get name for accent
            name = atom_accent.start.text
            # name = atom_accent.start.text[1:]
            # exception: check if bar or overline which are treated both as bar
            # if name in ["bar", "overline"]:
            #     name = "bar"
            # if name in ["vec", "overrightarrow"]:
            #     name = "vec"
            # if name in ["tilde", "widetilde"]:
            #     name = "tilde"
            # get the base (variable)
            base = atom_accent.base.getText()
            # set string to base+name
            atom_text = name + '{' + base + '}'

        # find atom's subscript, if any
        subscript_text = ''
        if atom_expr.subexpr():
            subexpr = atom_expr.subexpr()
            subscript = None
            if subexpr.expr():  # subscript is expr
                subscript = subexpr.expr().getText().strip()
            elif subexpr.atom():  # subscript is atom
                subscript = subexpr.atom().getText().strip()
            elif subexpr.args():  # subscript is args
                subscript = subexpr.args().getText().strip()
            subscript_inner_text = StrPrinter().doprint(subscript)
            if len(subscript_inner_text) > 1:
                subscript_text = '_{' + subscript_inner_text + '}'
            else:
                subscript_text = '_' + subscript_inner_text

        # construct the symbol using the text and optional subscript
        atom_symbol = _symbol(atom_text + subscript_text)
        # for matrix symbol
        matrix_symbol = None
        if atom_text + subscript_text in _get_state("var"):
            try:
                rh = _get_state("var")[atom_text + subscript_text]
                shape = sympy.shape(rh)
                matrix_symbol = sympy.MatrixSymbol(atom_text + subscript_text, shape[0], shape[1])
                _get_state("variances")[matrix_symbol] = _get_state("variances")[atom_symbol]
            except:
                pass

        # find the atom's superscript, and return as a Pow if found
        if atom_expr.supexpr():
            supexpr = atom_expr.supexpr()
            func_pow = None
            if supexpr.expr():
                func_pow = convert_expr(supexpr.expr())
            else:
                func_pow = convert_atom(supexpr.atom())
            return sympy.Pow(atom_symbol, func_pow, evaluate=False)

        return atom_symbol if not matrix_symbol else matrix_symbol
    elif atom.SYMBOL():
        s = atom.SYMBOL().getText().replace("\\$", "").replace("\\%", "")
        if s == "\\infty":
            return sympy.oo
        elif s == '\\pi':
            return sympy.pi
        elif s == '\\emptyset':
            return sympy.S.EmptySet
        else:
            raise Exception("Unrecognized symbol")
    elif atom.NUMBER():
        s = atom.NUMBER().getText().replace(",", "")
        try:
            sr = sympy.Rational(s)
            return sr
        except (TypeError, ValueError):
            return sympy.Number(s)
    elif atom.E_NOTATION():
        s = atom.E_NOTATION().getText().replace(",", "")
        try:
            sr = sympy.Rational(s)
            return sr
        except (TypeError, ValueError):
            return sympy.Number(s)
    elif atom.DIFFERENTIAL():
        vari = get_differential_var(atom.DIFFERENTIAL())
        return _symbol('d' + vari.name)
    elif atom.mathit():
        text = rule2text(atom.mathit().mathit_text())
        return _symbol(text)
    elif atom.VARIABLE():
        text = atom.VARIABLE().getText()
        is_percent = text.endswith("\\%")
        trim_amount = 3 if is_percent else 1
        name = text[10:]
        name = name[0:len(name) - trim_amount]

        # add hash to distinguish from regular symbols
        hash = hashlib.md5(name.encode()).hexdigest()
        symbol_name = name + hash

        # replace the variable for already known variable values
        if name in _variable_values():
            symbol = coerce_placeholder(_variable_values()[name])
        else:
            symbol = _symbol(symbol_name)

        if is_percent:
            return sympy.Mul(symbol, sympy.Pow(100, -1, evaluate=False), evaluate=False)

        # return the symbol
        return symbol

    elif atom.PERCENT_NUMBER():
        text = atom.PERCENT_NUMBER().getText().replace("\\%", "").replace(",", "")
        try:
            number = sympy.Rational(text)
        except (TypeError, ValueError):
            number = sympy.Number(text)
        percent = sympy.Rational(number, 100)
        return percent


def rule2text(ctx):
    stream = ctx.start.getInputStream()
    # starting index of starting token
    startIdx = ctx.start.start
    # stopping index of stopping token
    stopIdx = ctx.stop.stop

    return stream.getText(startIdx, stopIdx)



_PARTIAL_NUMERATOR = re.compile(
    r"^\\partial(?![A-Za-z])(?:\s*\^\s*(?:\{([1-9][0-9]*)\}|([1-9])))?\s*(.*)$",
    re.DOTALL,
)
_PARTIAL_DENOMINATOR = re.compile(
    r"\\partial(?![A-Za-z])\s*"
    r"([A-Za-z]|\\[A-Za-z]+)(?:\s*_\s*(?:\{[A-Za-z0-9]+\}|[A-Za-z0-9]))?"
    r"(?:\s*\^\s*(?:\{([1-9][0-9]*)\}|([1-9])))?"
)


def _strip_outer_parentheses(text):
    stripped = text.strip()
    if not (stripped.startswith("(") and stripped.endswith(")")):
        return stripped
    depth = 0
    for i, char in enumerate(stripped):
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                return stripped[1:-1].strip() if i == len(stripped) - 1 else stripped
    return stripped


def _partial_fraction(frac):
    """Recognize only order-consistent, explicit partial derivative notation."""
    numerator = _PARTIAL_NUMERATOR.fullmatch(rule2text(frac.upper).strip())
    if not numerator:
        return None
    denominator = _strip_outer_parentheses(rule2text(frac.lower))
    if not denominator.startswith(r"\partial"):
        return None
    variables = []
    order = 0
    pos = 0
    while pos < len(denominator):
        match = _PARTIAL_DENOMINATOR.match(denominator, pos)
        if not match:
            raise ValueError("Unsupported partial-derivative denominator")
        # Exclude the power from the source token, but retain its subscript.
        token = match.group(0).split(r"\partial", 1)[1].split("^", 1)[0].strip()
        variable = _parse_latex(token)
        if not isinstance(variable, sympy.Symbol):
            raise ValueError("Expected a symbol in the partial derivative")
        degree = int(match.group(2) or match.group(3) or "1")
        order += degree
        if order > 100:
            raise ValueError("Partial derivative order exceeds 100")
        variables.append((variable, degree))
        pos = match.end()
        while pos < len(denominator) and denominator[pos].isspace():
            pos += 1
    numerator_order = int(numerator.group(1) or numerator.group(2) or "1")
    if numerator_order != order:
        raise ValueError("Partial derivative numerator and denominator orders differ")
    body = numerator.group(3).strip()
    if body:
        expression = _parse_latex(body)
        return sympy.Derivative(expression, *variables)
    return _DerivativeOperator(*variables)

def convert_frac(frac):
    partial = _partial_fraction(frac)
    if partial is not None:
        return partial
    diff_op = False
    partial_op = False
    lower_itv = frac.lower.getSourceInterval()
    lower_itv_len = lower_itv[1] - lower_itv[0] + 1
    if (frac.lower.start == frac.lower.stop and
            frac.lower.start.type == PSLexer.DIFFERENTIAL):
        wrt = get_differential_var_str(frac.lower.start.text)
        diff_op = True
    elif (lower_itv_len == 2 and
          frac.lower.start.type == PSLexer.SYMBOL and
          frac.lower.start.text == '\\partial' and
          (frac.lower.stop.type == PSLexer.LETTER_NO_E or frac.lower.stop.type == PSLexer.SYMBOL)):
        partial_op = True
        wrt = frac.lower.stop.text
        if frac.lower.stop.type == PSLexer.SYMBOL:
            wrt = wrt[1:]

    if diff_op or partial_op:
        wrt = _symbol(wrt)
        if (diff_op and frac.upper.start == frac.upper.stop and
            frac.upper.start.type == PSLexer.LETTER_NO_E and
                frac.upper.start.text == 'd'):
            return _DerivativeOperator(wrt)
        elif (partial_op and frac.upper.start == frac.upper.stop and
              frac.upper.start.type == PSLexer.SYMBOL and
              frac.upper.start.text == '\\partial'):
            return _DerivativeOperator(wrt)
        upper_text = rule2text(frac.upper)

        expr_top = None
        if diff_op and upper_text.startswith('d'):
            expr_top = _parse_latex(upper_text[1:])
        elif partial_op and frac.upper.start.text == '\\partial':
            expr_top = _parse_latex(upper_text[len('\\partial'):])
        if expr_top:
            return sympy.Derivative(expr_top, wrt)

    expr_top = convert_expr(frac.upper)
    expr_bot = convert_expr(frac.lower)
    if expr_top.is_Matrix or expr_bot.is_Matrix:
        return sympy.MatMul(expr_top, sympy.Pow(expr_bot, -1, evaluate=False), evaluate=False)
    else:
        return sympy.Mul(expr_top, sympy.Pow(expr_bot, -1, evaluate=False), evaluate=False)


def convert_binom(binom):
    expr_top = convert_expr(binom.upper)
    expr_bot = convert_expr(binom.lower)
    return sympy.binomial(expr_top, expr_bot)


def _convert_argument_list(ctx):
    # Commas inside grouped numeric literals have historically been argument
    # separators in function calls (e.g. gcd(830,450)); retain that contract,
    # but do not split nested calls, matrices or braced subscripts.
    return [_parse_latex(arg) for arg in split_function_arguments(rule2text(ctx))]


def convert_func(func):
    if func.func_normal_single_arg():
        if func.L_PAREN():  # function called with parenthesis
            arg = convert_func_arg(func.func_single_arg())
        else:
            arg = convert_func_arg(func.func_single_arg_noparens())

        name = func.func_normal_single_arg().start.text[1:]

        # change arc<trig> -> a<trig>
        if name in ["arcsin", "arccos", "arctan", "arccsc", "arcsec",
                    "arccot"]:
            name = "a" + name[3:]
            expr = getattr(sympy.functions, name)(arg, evaluate=False)
        elif name in ["arsinh", "arcosh", "artanh"]:
            name = "a" + name[2:]
            expr = getattr(sympy.functions, name)(arg, evaluate=False)
        elif name in ["arcsinh", "arccosh", "arctanh"]:
            name = "a" + name[3:]
            expr = getattr(sympy.functions, name)(arg, evaluate=False)
        elif name == "operatorname":
            operatorname = func.func_normal_single_arg().func_operator_name.getText()

            if operatorname in ["arsinh", "arcosh", "artanh"]:
                operatorname = "a" + operatorname[2:]
                expr = getattr(sympy.functions, operatorname)(arg, evaluate=False)
            elif operatorname in ["arcsinh", "arccosh", "arctanh"]:
                operatorname = "a" + operatorname[3:]
                expr = getattr(sympy.functions, operatorname)(arg, evaluate=False)
            elif operatorname == "floor":
                expr = handle_floor(arg)
            elif operatorname == "ceil":
                expr = handle_ceil(arg)
            elif operatorname == 'eye':
                expr = sympy.eye(arg)
            elif operatorname == 'rank':
                expr = sympy.Integer(arg.rank())
            elif operatorname in ['trace', 'tr']:
                expr = arg.trace()
            elif operatorname == 'rref':
                expr = arg.rref()[0]
            elif operatorname == 'nullspace':
                expr = arg.nullspace()
            elif operatorname == 'norm':
                expr = arg.norm()
            elif operatorname == 'cols':
                expr = [arg.col(i) for i in range(arg.cols)]
            elif operatorname == 'rows':
                expr = [arg.row(i) for i in range(arg.rows)]
            elif operatorname in ['eig', 'eigen', 'diagonalize']:
                expr = arg.diagonalize()
            elif operatorname in ['eigenvals', 'eigenvalues']:
                expr = arg.eigenvals()
            elif operatorname in ['eigenvects', 'eigenvectors']:
                expr = arg.eigenvects()
            elif operatorname in ['svd', 'SVD']:
                expr = arg.singular_value_decomposition()
        elif name in ["log", "ln"]:
            if func.subexpr():
                if func.subexpr().atom():
                    base = convert_atom(func.subexpr().atom())
                else:
                    base = convert_expr(func.subexpr().expr())
            elif name == "log":
                base = 10
            elif name == "ln":
                base = sympy.E
            expr = sympy.log(arg, base, evaluate=False)
        elif name in ["exp", "exponentialE"]:
            expr = sympy.exp(arg)
        elif name == "floor":
            expr = handle_floor(arg)
        elif name == "ceil":
            expr = handle_ceil(arg)
        elif name == 'det':
            expr = arg.det()

        func_pow = None
        should_pow = True
        if func.supexpr():
            if func.supexpr().expr():
                func_pow = convert_expr(func.supexpr().expr())
            else:
                func_pow = convert_atom(func.supexpr().atom())

        if name in ["sin", "cos", "tan", "csc", "sec", "cot", "sinh", "cosh", "tanh"]:
            if func_pow == -1:
                name = "a" + name
                should_pow = False
            expr = getattr(sympy.functions, name)(arg, evaluate=False)

        if func_pow and should_pow:
            expr = sympy.Pow(expr, func_pow, evaluate=False)

        return expr

    elif func.func_normal_multi_arg():
        if func.func_multi_arg():
            args = _convert_argument_list(func.func_multi_arg())
        else:
            args = [convert_mp(func.func_multi_arg_noparens().mp_nofunc())]
        name = func.func_normal_multi_arg().start.text[1:]

        if name == "operatorname":
            operatorname = func.func_normal_multi_arg().func_operator_name.getText()
            if operatorname in ["gcd", "lcm"]:
                expr = handle_gcd_lcm(operatorname, args)
            elif operatorname == 'zeros':
                expr = sympy.zeros(*args)
            elif operatorname == 'ones':
                expr = sympy.ones(*args)
            elif operatorname == 'diag':
                expr = sympy.diag(*args)
            elif operatorname == 'hstack':
                expr = sympy.Matrix.hstack(*args)
            elif operatorname == 'vstack':
                expr = sympy.Matrix.vstack(*args)
            elif operatorname in ['orth', 'ortho', 'orthogonal', 'orthogonalize']:
                if len(args) == 1:
                    arg = args[0]
                    expr = sympy.matrices.GramSchmidt([arg.col(i) for i in range(arg.cols)], True)
                else:
                    expr = sympy.matrices.GramSchmidt(args, True)
        elif name in ["gcd", "lcm"]:
            expr = handle_gcd_lcm(name, args)
        elif name in ["max", "min"]:
            name = name[0].upper() + name[1:]
            expr = getattr(sympy.functions, name)(*args, evaluate=False)

        func_pow = None
        should_pow = True
        if func.supexpr():
            if func.supexpr().expr():
                func_pow = convert_expr(func.supexpr().expr())
            else:
                func_pow = convert_atom(func.supexpr().atom())

        if func_pow and should_pow:
            expr = sympy.Pow(expr, func_pow, evaluate=False)

        return expr
    elif func.atom_expr_no_supexpr():
        # define a function
        name = func.atom_expr_no_supexpr().getText()
        session = _active_session.get()
        if session is not None:
            parsed_name = latex2sympy(name)
            normalized_name = getattr(parsed_name, "name", name)
            f = session.functions.get(normalized_name)
        else:
            f = None
        if f is None:
            f = sympy.Function(name)
        # args
        args = _convert_argument_list(func.func_common_args())
        # supexpr
        if func.supexpr():
            if func.supexpr().expr():
                expr = convert_expr(func.supexpr().expr())
            else:
                expr = convert_atom(func.supexpr().atom())
            return sympy.Pow(f(*args), expr, evaluate=False)
        else:
            return f(*args)
    elif func.FUNC_INT():
        return handle_integral(func)
    elif func.FUNC_SQRT():
        expr = convert_expr(func.base)
        if func.root:
            r = convert_expr(func.root)
            return sympy.Pow(expr, 1 / r, evaluate=False)
        else:
            return sympy.Pow(expr, sympy.S.Half, evaluate=False)
    elif func.FUNC_SUM():
        return handle_sum_or_prod(func, "summation")
    elif func.FUNC_PROD():
        return handle_sum_or_prod(func, "product")
    elif func.FUNC_LIM():
        return handle_limit(func)
    elif func.EXP_E():
        return handle_exp(func)


def convert_func_arg(arg):
    if hasattr(arg, 'expr'):
        return convert_expr(arg.expr())
    else:
        return convert_mp(arg.mp_nofunc())


def handle_integral(func):
    if func.additive():
        integrand = convert_add(func.additive())
    elif func.frac():
        integrand = convert_frac(func.frac())
    else:
        integrand = 1

    int_var = None
    if func.DIFFERENTIAL():
        int_var = get_differential_var(func.DIFFERENTIAL())
    else:
        for sym in integrand.atoms(sympy.Symbol):
            s = str(sym)
            if len(s) > 1 and s[0] == 'd':
                if s[1] == '\\':
                    int_var = _symbol(s[2:])
                else:
                    int_var = _symbol(s[1:])
                int_sym = sym
        if int_var:
            integrand = integrand.subs(int_sym, 1)
        else:
            # Assume dx by default
            int_var = _symbol('x')

    if func.subexpr():
        if func.subexpr().atom():
            lower = convert_atom(func.subexpr().atom())
        else:
            lower = convert_expr(func.subexpr().expr())
        if func.supexpr().atom():
            upper = convert_atom(func.supexpr().atom())
        else:
            upper = convert_expr(func.supexpr().expr())
        return sympy.Integral(integrand, (int_var, lower, upper))
    else:
        return sympy.Integral(integrand, int_var)


def handle_sum_or_prod(func, name):
    val = convert_mp(func.mp())
    iter_var = convert_expr(func.subeq().equality().expr(0))
    start = convert_expr(func.subeq().equality().expr(1))
    if func.supexpr().expr():  # ^{expr}
        end = convert_expr(func.supexpr().expr())
    else:  # ^atom
        end = convert_atom(func.supexpr().atom())

    if name == "summation":
        return sympy.Sum(val, (iter_var, start, end))
    elif name == "product":
        return sympy.Product(val, (iter_var, start, end))


def handle_limit(func):
    sub = func.limit_sub()
    if sub.LETTER_NO_E():
        vari = _symbol(sub.LETTER_NO_E().getText())
    elif sub.GREEK_CMD():
        vari = _symbol(sub.GREEK_CMD().getText()[1:].strip())
    elif sub.OTHER_SYMBOL_CMD():
        vari = _symbol(sub.OTHER_SYMBOL_CMD().getText().strip())
    else:
        vari = _symbol('x')
    if sub.SUB():
        direction = "-"
    else:
        direction = "+"
    approaching = convert_expr(sub.expr())
    content = convert_mp(func.mp())

    return sympy.Limit(content, vari, approaching, direction)


def handle_exp(func):
    if func.supexpr():
        if func.supexpr().expr():  # ^{expr}
            exp_arg = convert_expr(func.supexpr().expr())
        else:  # ^atom
            exp_arg = convert_atom(func.supexpr().atom())
    else:
        exp_arg = 1
    return sympy.exp(exp_arg)


def handle_gcd_lcm(f, args):
    """
    Return the result of gcd() or lcm(), as UnevaluatedExpr

    f: str - name of function ("gcd" or "lcm")
    args: List[Expr] - list of function arguments
    """

    args = tuple(map(sympy.nsimplify, args))

    # gcd() and lcm() don't support evaluate=False
    return sympy.UnevaluatedExpr(getattr(sympy, f)(args))


def handle_floor(expr):
    """
    Apply floor() then return the floored expression.

    expr: Expr - sympy expression as an argument to floor()
    """
    return sympy.functions.floor(expr, evaluate=False)


def handle_ceil(expr):
    """
    Apply ceil() then return the ceil-ed expression.

    expr: Expr - sympy expression as an argument to ceil()
    """
    return sympy.functions.ceiling(expr, evaluate=False)


def get_differential_var(d):
    text = get_differential_var_str(d.getText())
    return _symbol(text)


def get_differential_var_str(text):
    for i in range(1, len(text)):
        c = text[i]
        if not (c == " " or c == "\r" or c == "\n" or c == "\t"):
            idx = i
            break
    text = text[idx:]
    if text[0] == "\\":
        text = text[1:]
    return text


def latex(tex):
    frac_type = _get_state("frac_type")
    result = sympy.latex(tex)
    result = result.replace(r'\frac', frac_type, -1).replace(r'\dfrac', frac_type, -1).replace(r'\tfrac', frac_type, -1)
    result = result.replace(r'\left[\begin{matrix}', r'\begin{bmatrix}', -1).replace(r'\end{matrix}\right]', r'\end{bmatrix}', -1)
    result = result.replace(r'\left', r'', -1).replace(r'\right', r'', -1)
    result = result.replace(r' )', r')', -1)
    result = result.replace(r'\log', r'\ln', -1)
    return result


def latex2latex(tex, variable_values=None):
    result = latex2sympy(tex, variable_values)
    # if result is a list or tuple or dict
    if isinstance(result, list) or isinstance(result, tuple) or isinstance(result, dict):
        return latex(result)
    else:
        return latex(simplify(result.subs(_get_state("variances")).doit().doit()))


def _initial_definitions():
    definitions = {sympy.Symbol(name): sympy.I for name in ("i", "j")}
    named = {name: sympy.I for name in ("i", "j")}
    for size in range(1, 10):
        name = r"\bm{I}_" + str(size)
        value = sympy.Identity(size).as_mutable()
        definitions[sympy.Symbol(name, real=False)] = value
        definitions[sympy.MatrixSymbol(name, size, size)] = value
        named[name] = value
    return definitions, named


variances, var = _initial_definitions()

if __name__ == '__main__':
    # latex2latex(r'A_1=\begin{bmatrix}1 & 2 & 3 & 4 \\ 5 & 6 & 7 & 8\end{bmatrix}')
    # latex2latex(r'b_1=\begin{bmatrix}1 \\ 2 \\ 3 \\ 4\end{bmatrix}')
    # tex = r"(x+2)|_{x=y+1}"
    # tex = r"\operatorname{zeros}(3)"
    tex = r"\operatorname{rows}(\begin{bmatrix}1 & 2 \\ 3 & 4\end{bmatrix})"
    # print("latex2latex:", latex2latex(tex))
    math = latex2sympy(tex)
    # math = math.subs(variances)
    print("latex:", tex)
    # print("var:", variances)
    print("raw_math:", math)
    # print("math:", latex(math.doit()))
    # print("math_type:", type(math.doit()))
    # print("shape:", (math.doit()).shape)
    print("cal:", latex2latex(tex))
