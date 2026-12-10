"""Convert mathematical placeholder values without evaluating Python code."""
import ast
import operator
import re

import sympy


_CONSTANTS = {"pi": sympy.pi, "E": sympy.E, "I": sympy.I, "oo": sympy.oo}
_OPERATIONS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.Pow: operator.pow, ast.Mod: operator.mod,
}
_FUNCTIONS = {
    name: getattr(sympy, name)
    for name in (
        "Integer", "Rational", "Float", "Symbol", "Matrix", "ImmutableMatrix",
        "sqrt", "sin", "cos", "tan", "asin", "acos", "atan", "sinh", "cosh",
        "tanh", "exp", "log", "Abs", "floor", "ceiling", "factorial",
        "Add", "Mul", "Pow", "Max", "Min",
    )
}


def coerce_placeholder(value):
    """Accept SymPy objects, numbers and a restricted mathematical string grammar.

    String support covers arithmetic, identifiers, constants, common SymPy
    constructors and functions. Python statements, attribute access, arbitrary
    calls and other non-mathematical forms are not part of this grammar.
    """
    if isinstance(value, (sympy.Basic, sympy.MatrixBase)):
        return value
    if type(value) in (int, float, complex):
        return sympy.sympify(value)
    if not isinstance(value, str):
        raise TypeError("Expected a mathematical placeholder value")
    if len(value) > 10000:
        raise ValueError("Placeholder expression is too long")
    try:
        source = value.strip()
        tree = ast.parse(source, mode="eval")
    except SyntaxError as exc:
        raise ValueError("Invalid mathematical placeholder expression") from exc
    if sum(1 for _ in ast.walk(tree)) > 1000:
        raise ValueError("Placeholder expression is too complex")
    result = _convert(tree.body, source)
    if not isinstance(result, (sympy.Basic, sympy.MatrixBase)):
        raise ValueError("Placeholder must produce a mathematical expression")
    return result


def _convert(node, source):
    if isinstance(node, ast.Constant) and type(node.value) in (int, float, complex):
        if type(node.value) is float:
            # Keep the actual decimal/scientific spelling, including values
            # that would overflow Python's binary float.
            return sympy.Float(ast.get_source_segment(source, node).replace("_", ""))
        return sympy.sympify(node.value)
    if isinstance(node, ast.Name):
        return _CONSTANTS[node.id] if node.id in _CONSTANTS else sympy.Symbol(node.id)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        value = _convert(node.operand, source)
        return value if isinstance(node.op, ast.UAdd) else -value
    if isinstance(node, ast.BinOp) and type(node.op) in _OPERATIONS:
        lhs, rhs = _convert(node.left, source), _convert(node.right, source)
        if isinstance(node.op, ast.Pow) and rhs.is_Integer and abs(rhs) > 10000:
            raise ValueError("Placeholder exponent is too large")
        return _OPERATIONS[type(node.op)](lhs, rhs)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        name = node.func.id
        if name not in _FUNCTIONS:
            raise ValueError("Unsupported mathematical placeholder function")
        allowed_keywords = (
            {"real", "positive", "negative", "nonnegative", "nonpositive",
             "integer", "rational", "irrational", "complex", "finite", "zero",
             "nonzero", "even", "odd", "imaginary"} if name == "Symbol"
            else {"evaluate"} if name in ("Add", "Mul", "Pow") else set()
        )
        kwargs = {}
        for keyword in node.keywords:
            if keyword.arg not in allowed_keywords or not isinstance(keyword.value, ast.Constant) or type(keyword.value.value) is not bool:
                raise ValueError("Unsupported mathematical placeholder keyword")
            kwargs[keyword.arg] = keyword.value.value
        if name in ("Matrix", "ImmutableMatrix") and (
            len(node.args) != 1 or not isinstance(node.args[0], (ast.List, ast.Tuple))
        ):
            raise ValueError("Matrix placeholder requires an explicit list")
        args = []
        for arg in node.args:
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                if name not in ("Integer", "Rational", "Float", "Symbol"):
                    raise ValueError("Unexpected string argument")
                # Numeric constructors receive only numeric text, never a
                # general expression; Symbol receives an ordinary identifier.
                if name != "Symbol" and not _numeric_text(arg.value):
                    raise ValueError("Expected a numeric literal")
                args.append(arg.value)
            elif isinstance(arg, (ast.List, ast.Tuple)) and name in ("Matrix", "ImmutableMatrix"):
                args.append(_matrix_items(arg, source))
            else:
                args.append(_convert(arg, source))
        if name == "Pow" and len(args) == 2 and args[1].is_Integer and abs(args[1]) > 10000:
            raise ValueError("Placeholder exponent is too large")
        if name == "factorial" and len(args) == 1 and args[0].is_Integer and abs(args[0]) > 10000:
            raise ValueError("Placeholder factorial is too large")
        if name == "Float" and len(args) == 2 and args[1].is_Integer and not 1 <= args[1] <= 1000:
            raise ValueError("Unsupported floating-point precision")
        return _FUNCTIONS[name](*args, **kwargs)
    raise ValueError("Unsupported mathematical placeholder expression")


def _matrix_items(node, source):
    return [_matrix_items(item, source) if isinstance(item, (ast.List, ast.Tuple)) else _convert(item, source)
            for item in node.elts]


def _numeric_text(text):
    return re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?(?:/[+-]?\d+)?", text) is not None
