from .context import assert_equal
import pytest
from sympy import sin, Symbol

x = Symbol('x', real=True)


def test_overline():
    assert_equal("\\frac{\\sin(x)}{\\overline{x}_n}", sin(x) / Symbol(r'\overline{x}_n', real=True))
