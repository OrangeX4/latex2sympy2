"""Public v2 calculator API and a deprecated, isolated v1 module facade.

Use LatexCalculator for new integrations. Module-level mutable state is retained
only for applications written against the original procedural API.
"""
import sympy
from sympy import matrix_symbols, simplify, factor, expand, apart, expand_trig

from .calculator import LatexCalculator, CalculatorSession
from .converter import SemanticConverter
from .parser import LatexParser, LatexSyntaxError, ParserOptions, MathErrorListener
from .printer import LatexPrinter
from .state import CalculatorState, initial_definitions


# Deprecated compatibility state; the instance calculator never reads it.
is_real = None
frac_type = r"\frac"
variances, var = initial_definitions()
VARIABLE_VALUES = {}


def set_real(value):
    global is_real
    is_real = value


def set_variances(vars):
    global variances, var
    variances = vars
    var = {str(key): value for key, value in vars.items()}


def latex2sympy(sympy: str, variable_values=None):
    """Deprecated compatibility facade preserving the historical keyword."""
    global VARIABLE_VALUES, frac_type
    values = {} if variable_values is None else variable_values
    VARIABLE_VALUES = values
    printer = LatexPrinter(frac_type)
    printer.observe(sympy)
    frac_type = printer.fraction_style
    state = CalculatorState(is_real=is_real, variances=variances, var=var, legacy=True)
    parser = LatexParser(ParserOptions(strict=False, strict_tex_tokens=False))
    return SemanticConverter(parser, state, values).convert(sympy)


def latex(tex):
    return LatexPrinter(frac_type).render(tex)


def latex2latex(tex, variable_values=None):
    result = latex2sympy(tex, variable_values)
    if isinstance(result, (list, tuple, dict)):
        return latex(result)
    return latex(simplify(result.subs(variances).doit().doit()))
