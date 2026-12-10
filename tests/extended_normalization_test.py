"""Presentation-only feature corpus inspired by Hugging Face's parser.

Reference: huggingface/latex2sympy2_extended (MIT), commit
02999f5d79ec772a2445f3e5d4b02c57a8078022, math_normalization.py.
"""
import pytest
import sympy

from latex2sympy2 import CalculatorSession, latex2sympy
from latex2sympy2_normalization import normalize_latex


@pytest.mark.parametrize("text,expected", [
    (r"\boxed{\frac{1}{2}}", sympy.Rational(1, 2)),
    (r"\boxed{\boxed{2+3}}", 5),
    (r"2\boxed{1+2}", 6),
    (r"\boxed{2}+\boxed{3}", 5),
    (r"\fbox{\sqrt{9}}", 3),
    (r"\(\textstyle 2+3\)", 5),
    (r"\[\scriptscriptstyle 2+3\]", 5),
    (r"\left(1+2\right)\!\cdot\;4", 12),
    (r"\mleft(1+2\mright)", 3),
])
def test_presentation_wrappers(text, expected):
    assert sympy.simplify(latex2sympy(text)) == expected


def test_boxed_equation_and_adjacent_math():
    session = CalculatorSession()
    assert isinstance(session.latex2sympy(r"\boxed{x==2}"), sympy.Equality)
    assert session.evaluate(r"\boxed{x=2}") == 2
    assert session.evaluate("x") == 2
    assert normalize_latex(r"\boxed{1}+\boxed{2}") == "{1}+{2}"


def test_incomplete_box_not_silently_removed():
    with pytest.raises(Exception):
        latex2sympy(r"\boxed{1+2")


@pytest.mark.parametrize("text,expected", [
    (r"\max(\min(1,2),3)", 3),
    (r"\gcd(830,450)", 10),
    (r"\max(\gcd(12,18),5)", 6),
])
def test_nested_arguments_preserve_legacy_comma_contract(text, expected):
    assert sympy.simplify(latex2sympy(text)) == expected


def test_braced_subscript_comma_not_argument_separator():
    session = CalculatorSession()
    result = session.latex2sympy(r"f(x_{i,j})")
    assert len(result.args) == 1
    assert result.args[0].name == "x_{i,j}"
