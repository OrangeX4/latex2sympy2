"""Compatibility regressions for contributor PRs #5, #6 and #7."""
import pytest
import sympy

from latex2sympy2 import latex2sympy, set_variances
from latex2sympy2_normalization import normalize_latex


@pytest.mark.parametrize("left,right", [
    (r"\bigl(", r"\bigr)"),
    (r"\Bigl(", r"\Bigr)"),
    (r"\biggl (", r"\biggr )"),
    (r"\Biggl(", r"\Biggr)"),
    (r"\left(", r"\right)"),
])
def test_sized_parentheses(left, right):
    assert sympy.simplify(latex2sympy(left + "1+2" + right)) == 3


def test_matrix_normalization_preserves_matrix():
    source = r"\left[\begin{matrix}1&2\\3&4\end{matrix}\right]"
    assert latex2sympy(source) == sympy.Matrix([[1, 2], [3, 4]])


def test_normalization_does_not_remove_other_commands():
    assert normalize_latex(r"\bigcup A") == r"\bigcup A"


def test_differential_does_not_corrupt_variable_table():
    set_variances({})
    try:
        assert latex2sympy("dx").name == "dx"
        assert latex2sympy("x").name == "x"
        assert latex2sympy("y").name == "y"
    finally:
        set_variances({})


def test_sympy_matrix_variable_value():
    value = sympy.Matrix([1, 2])
    assert latex2sympy(r"\variable{v}", {"v": value}) == value
