"""Concrete calculator contributor/reporter examples from extension #26–28."""
import hashlib

import pytest
import sympy

from latex2sympy2 import CalculatorSession, latex2sympy
from latex2sympy2_normalization import normalize_latex


@pytest.mark.parametrize("source,expected", [
    (r"\frac12", "1/2"),
    (r"$\frac12$", "1/2"),
    (r"\frac1{2}", "1/2"),
    (r"\frac{a+b}2", "(a+b)/2"),
    (r"\frac ab", "a/b"),
    (r"\frac{\frac12}3", "1/6"),
    (r"\sfrac{1}{2}", "1/2"),
    (r"\num{1.2e3}", "1200"),
    (r"\num{-1.2e-3}", "-3/2500"),
    (r"2\num{1.2e3}", "2400"),
])
def test_reported_fraction_and_siunitx_forms(source, expected):
    session = CalculatorSession()
    assert session.evaluate(source) == session.evaluate(expected)


@pytest.mark.parametrize("source", [r"\num{1.23(4)}", r"\num{1,2}", r"\num[round-mode=places]{2}"])
def test_ambiguous_siunitx_forms_are_not_silently_reinterpreted(source):
    with pytest.raises(ValueError):
        latex2sympy(source)


def test_fraction_normalization_uses_single_tokens_and_preserves_existing_groups():
    assert normalize_latex(r"\frac123") == r"\frac{1}{2}3"
    assert normalize_latex(r"\frac{a+b}{c+d}") == r"\frac{a+b}{c+d}"
    assert normalize_latex(r"\frac\alpha\beta") == r"\frac{\alpha}{\beta}"
    with pytest.raises(Exception):
        latex2sympy(r"\frac1")


@pytest.mark.parametrize("source,expected", [
    (r"\frac{\partial}{\partial x}x^2", "2x"),
    (r"\frac{\partial^2}{\partial x^2}x^3", "6x"),
    (r"\frac{\partial^2}{(\partial x^2)}x^3", "6x"),
    (r"\frac{\partial^2}{\partial x\partial y}x^2y^3", "6xy^2"),
    (r"\frac{\partial}{\partial\theta}\theta^2", r"2\theta"),
    (r"\frac{\partial^2}{\partial x_1^2}x_1^3", "6x_1"),
])
def test_partial_derivative_operator_orders(source, expected):
    session = CalculatorSession()
    parsed = session.latex2sympy(source)
    assert isinstance(parsed, sympy.Derivative)
    assert session.evaluate(source) == session.evaluate(expected)


def test_partial_derivative_body_in_numerator():
    session = CalculatorSession()
    derivative = session.latex2sympy(r"\frac{\partial^2 f(x)}{\partial x^2}")
    x = sympy.Symbol("x")
    assert derivative == sympy.Derivative(sympy.Function("f")(x), x, x)


def test_partial_derivative_requires_compatible_orders_and_operand():
    with pytest.raises(ValueError, match="orders differ"):
        latex2sympy(r"\frac{\partial^2}{\partial x^3}x^2")
    with pytest.raises(Exception, match="Expected expression"):
        latex2sympy(r"\frac{\partial^2}{\partial x^2}")


def test_corrected_reporter_operator_expression():
    # Original #27 lacks an operand for the derivative and has a mismatched
    # closing parenthesis. Use an explicit wavefunction and q rather than the
    # parser's reserved Euler-constant spelling e for a charge symbol.
    source = (r"\frac{-h^2}{(8*\pi^2*m_e )}*\frac{\partial^2}{(\partial x^2 )}\psi(x)"
              r"-\frac{(C*q^2)}{(4*\pi*\epsilon_0*x)}\psi(x)")
    result = latex2sympy(source)
    assert result.has(sympy.Derivative)
    assert any(symbol.name == "m_e" for symbol in result.free_symbols)


def test_ungrouped_e_subscript_preserves_placeholder_identity():
    assert latex2sympy("m_e") == latex2sympy("m_{e}")
    name = "x_e"
    assert latex2sympy(r"\variable{x_e}").name == name + hashlib.md5(name.encode()).hexdigest()
