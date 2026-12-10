"""Session regressions inspired by TypstCalculator's independent state."""
from concurrent.futures import ThreadPoolExecutor

import pytest
import sympy

import latex2sympy2 as legacy
from latex2sympy2 import CalculatorSession


def test_independent_state_and_legacy_module():
    previous = legacy.variances.copy()
    previous_real = legacy.is_real
    left = CalculatorSession(real=True)
    right = CalculatorSession()
    left.define("x", "2")
    right.define("x", "7")
    assert left.evaluate("x+1") == 3
    assert right.evaluate("x+1") == 8
    assert left.latex2sympy("y").is_real is True
    assert right.latex2sympy("y").is_real is None
    assert legacy.variances == previous
    assert legacy.is_real == previous_real


def test_concurrent_sessions_do_not_mix_definitions_or_placeholders():
    def worker(value):
        session = CalculatorSession()
        session.define("x", value)
        session.define_function("f", ["t"], "t+x")
        return [session.evaluate(r"f(\variable{a}+1)", {"a": value}) for _ in range(5)]

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert list(pool.map(worker, range(1, 5))) == [[2 * value + 1] * 5 for value in range(1, 5)]


def test_dynamic_definitions_and_reset():
    session = CalculatorSession()
    session.define("x", "3")
    session.define("y", "x+1")
    assert session.evaluate("y") == 4
    session.define("x", "5")
    assert session.evaluate("y") == 6
    session.undefine("x")
    assert session.evaluate("y") == sympy.Symbol("x") + 1
    session.set_variances({})
    assert session.variances == {} and session.var == {}
    session.reset()
    assert session.var["i"] == sympy.I
    assert "y" not in session.var


def test_matrix_definitions_and_shape():
    session = CalculatorSession()
    matrix = sympy.Matrix([[1, 2], [3, 4]])
    session.define("A", matrix)
    assert session.evaluate("A+A") == 2 * matrix
    assert session.evaluate(r"\det(A)") == -2


def test_assumptions_and_equations():
    session = CalculatorSession()
    session.set_assumptions("x", positive=True)
    assert session.evaluate(r"\sqrt{x^2}") == sympy.Symbol("x", positive=True)
    equation = session.latex2sympy("x==2")
    assert isinstance(equation, sympy.Equality)
    solution = session.latex2sympy("x^2=4")
    assert isinstance(solution, list) and len(solution) == 1
    assert solution[0].rhs == 2
    session.set_assumptions("x")
    assert session.latex2sympy("x").is_positive is None
    session.define("x", 7)
    session.set_real(True)
    assert session.evaluate("x") == 7


def test_failed_operation_rolls_back_and_recovers():
    session = CalculatorSession()
    session.define("x", "2")
    before = session.variances.copy()
    with pytest.raises(ValueError):
        session.define("x=5", "7")
    assert session.variances == before
    assert session.evaluate("x") == 2
    session.define("a", "b")
    session.define("b", "a")
    with pytest.raises(ValueError, match="Cyclic"):
        session.evaluate("a")
    assert session.evaluate("x") == 2


def test_custom_functions_support_compound_nested_and_multiple_arguments():
    session = CalculatorSession()
    session.define_function("f", ["x"], "x^2")
    session.define_function("g", ["x", "y"], "x+y")
    assert session.evaluate("f(3+4)") == 49
    assert session.evaluate("f(f(2))") == 16
    assert session.evaluate(r"f\left(2+3\right)") == 25
    assert session.evaluate("g(f(2),f(3))") == 13
    # Unregistered functions retain legacy implicit multiplication semantics.
    assert session.evaluate("h(2+3)") == 5 * sympy.Symbol("h")
    session.undefine("f")
    assert session.evaluate("f(2+3)") == 5 * sympy.Symbol("f")


def test_fraction_style_per_session_and_nested_arguments():
    first, second = CalculatorSession(), CalculatorSession()
    assert first.latex2latex(r"\dfrac{1}{2}") == r"\dfrac{1}{2}"
    assert second.latex2latex(r"\tfrac{1}{2}") == r"\tfrac{1}{2}"
    assert first.latex(sympy.Rational(3, 2)) == r"\dfrac{3}{2}"
    assert second.latex(sympy.Rational(3, 2)) == r"\tfrac{3}{2}"


@pytest.mark.parametrize("value,expected", [
    ("3/2", sympy.Rational(3, 2)), ("sqrt(2)", sympy.sqrt(2)),
    ("Rational('1/3')", sympy.Rational(1, 3)),
    ("Matrix([[1,2],[3,4]])", sympy.Matrix([[1, 2], [3, 4]])),
])
def test_safe_mathematical_placeholder_values(value, expected):
    session = CalculatorSession()
    assert session.evaluate(r"\variable{x}", {"x": value}) == expected


@pytest.mark.parametrize("value", ["unlisted(1)", "x.attr", "[1,2]", {"x": 2}])
def test_unsupported_placeholder_shapes_are_rejected(value):
    session = CalculatorSession()
    with pytest.raises((ValueError, TypeError)):
        session.evaluate(r"\variable{x}", {"x": value})


def test_assumption_changes_preserve_dynamic_definitions():
    session = CalculatorSession()
    session.define("x", "3")
    session.define("y", "x+1")
    session.set_real(True)
    assert session.evaluate("y") == 4
    session.set_real(False)
    session.set_assumptions("z", positive=True)
    assert session.latex2sympy("z").is_real is True


def test_original_keyword_api_and_assignment_return_contract():
    assert legacy.latex2sympy(sympy="2") == 2
    session = CalculatorSession()
    raw = session.latex2sympy("x^2=4")
    assert isinstance(raw, list)
    assert all(isinstance(eq, sympy.Equality) for eq in raw)
    assert {eq.rhs for eq in raw} == {-2, 2}
    assert isinstance(session.evaluate("x==2"), sympy.Equality)


def test_session_constructor_validation():
    with pytest.raises(TypeError):
        CalculatorSession(real="real")
    with pytest.raises(ValueError):
        CalculatorSession(max_sub_count=True)
    with pytest.raises(ValueError):
        CalculatorSession(max_sub_count=0)


def test_nested_derivative_preserves_outer_fraction_style_and_values():
    session = CalculatorSession()
    parsed = session.latex2sympy(r"\dfrac{d\frac{\variable{a} x^2}{2}}{dx}", {"a": 3})
    assert parsed.doit() == 3 * parsed.variables[0]
    assert session.latex(sympy.Rational(1, 2)) == r"\dfrac{1}{2}"


def test_compatible_textual_symbol_assumptions_and_float_spelling():
    session = CalculatorSession()
    assert session.latex2sympy(r"\variable{x}", {"x": "Symbol('theta', positive=True)"}) == sympy.Symbol("theta", positive=True)
    assert session.latex2sympy(r"\variable{x}", {"x": "1.123456789123456789"}) == sympy.Float("1.123456789123456789")


def test_solution_equations_keep_unknowns_even_if_session_has_definition():
    session = CalculatorSession()
    session.define("x", 2)
    solutions = session.evaluate("x^2=4")
    x = sympy.Symbol("x")
    assert {eq.lhs for eq in solutions} == {x}
    assert {eq.rhs for eq in solutions} == {-2, 2}
    assert "x" in session.latex2latex("x^2=4")


def test_redefining_matrix_clears_old_shape_and_symbol_keys():
    session = CalculatorSession()
    session.define("A", sympy.eye(2))
    assert session.evaluate("A+A") == 2 * sympy.eye(2)
    session.define("A", 3)
    assert session.evaluate("A+A") == 6
    assert not any(isinstance(key, sympy.MatrixSymbol) and key.name == "A" for key in session.variances)
    session.define("A", sympy.eye(2))
    session.latex2sympy(r"A=\begin{bmatrix}1&2\\3&4\end{bmatrix}")
    assert session.evaluate("A") == sympy.Matrix([[1, 2], [3, 4]])
