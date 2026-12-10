"""Primary v2 API and selectively adapted upstream notation regressions.

Design references: OrangeX4/typst-sympy-calculator (TypstCalculator), and
purdue-tlt/latex2sympy commits 80e11ab, 22a38a7, 6d36fd2, 8131ce6, a02f792.
The existing 1.10 compatibility corpus remains unchanged.
"""
from concurrent.futures import ThreadPoolExecutor

import pytest
import sympy

import latex2sympy2 as legacy
from latex2sympy2 import CalculatorSession, LatexCalculator, LatexParser, LatexPrinter, LatexSyntaxError


def test_pure_parse_vs_execute_and_resolve():
    calc = LatexCalculator()
    x, y = sympy.symbols("x y")
    assert calc.parse("x=2") == sympy.Eq(x, 2)
    assert calc.parse("x==2") == sympy.Eq(x, 2)
    assert "x" not in calc.variables
    assert calc.execute("x=2") == 2
    assert calc.variables["x"] == 2
    calc.define("y", 4)
    equation = calc.parse("x+y=6")
    assert equation == sympy.Eq(x+y, 6)
    assert calc.resolve(equation, exclude=(x,)) == sympy.Eq(x+4, 6)
    assert calc.resolve(equation, exclude=("x",)) == sympy.Eq(x+4, 6)
    result = calc.execute("x^2=4")
    assert {eq.lhs for eq in result} == {x}
    assert {eq.rhs for eq in result} == {-2, 2}


def test_pure_parser_does_not_change_fraction_style_or_definitions():
    calc = LatexCalculator()
    calc.calculate(r"\dfrac{1}{2}")
    assert calc.render(sympy.Rational(1, 2)) == r"\dfrac{1}{2}"
    calc.parse(r"\tfrac{1}{2}")
    assert calc.render(sympy.Rational(1, 2)) == r"\dfrac{1}{2}"
    result = calc.parse(r"A\in\mathbb{R}^{2\times3}")
    assert result == sympy.MatrixSymbol("A", 2, 3)
    assert "A" not in calc.variables
    calc.execute(r"A\in\mathbb{R}^{2\times3}")
    assert calc.variables["A"] == result


def test_read_only_detached_snapshots_and_reset():
    calc = LatexCalculator()
    matrix = sympy.Matrix([[1, 2], [3, 4]])
    calc.define("A", matrix)
    matrix[0, 0] = 99
    snapshot = calc.variables
    with pytest.raises(TypeError):
        snapshot["x"] = sympy.Integer(2)
    snapshot["A"][0, 0] = 42
    assert calc.execute("A")[0, 0] == 1
    with pytest.raises(TypeError):
        calc.bindings[sympy.Symbol("x")] = sympy.Integer(2)
    calc.set_assumptions("x", positive=True)
    with pytest.raises(TypeError):
        calc.assumptions["x"]["positive"] = False
    calc.define_function("f", ["t"], "t+1")
    with pytest.raises(TypeError):
        calc.functions["f"] = None
    calc.reset()
    assert "A" not in calc.variables and "f" not in calc.functions
    assert calc.assumptions == {}
    assert calc.variables["i"] == sympy.I


def test_instance_never_calls_deprecated_facade(monkeypatch):
    def unavailable(*args, **kwargs):
        raise AssertionError("legacy facade was used")
    for name in ("latex2sympy", "latex2latex", "set_real", "set_variances", "latex"):
        monkeypatch.setattr(legacy, name, unavailable)
    def run(n):
        calc = LatexCalculator()
        calc.define("x", n)
        calc.define_function("f", ["t"], "t+x")
        return [calc.execute(r"f(\variable{z}+1)", {"z": n}) for _ in range(4)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert list(pool.map(run, range(1, 5))) == [[2*n+1]*4 for n in range(1, 5)]


def test_transaction_rollback_and_no_global_leakage():
    before = dict(legacy.variances)
    calc = LatexCalculator()
    calc.define("x", 5)
    with pytest.raises(Exception):
        calc.execute("x=2; 1+")
    assert calc.execute("x") == 5
    with pytest.raises(ValueError):
        calc.define("x=9", 3)
    assert calc.execute("x") == 5
    assert legacy.variances == before
    other = LatexCalculator()
    assert other.execute("x") == sympy.Symbol("x")


def test_syntax_only_parser_and_standalone_printer():
    parser = LatexParser()
    tree = parser.parse_tree("x=2")
    assert tree.relation() is not None
    assert tree.relation().ASSIGNMENT() is not None
    a, b = LatexPrinter(), LatexPrinter(r"\tfrac")
    assert a.render(sympy.Rational(1, 2)) == r"\frac{1}{2}"
    assert b.render(sympy.Rational(1, 2)) == r"\tfrac{1}{2}"


def test_strict_tex_tokens_and_legacy_policy():
    calc = LatexCalculator()
    x2 = sympy.Symbol("x_2")
    assert calc.resolve(calc.parse("x_22")) == 2*x2
    assert calc.execute("4^26^2") == 576
    old = CalculatorSession()
    assert old.parse("x_22") == sympy.Symbol("x_{22}")
    permissive = LatexCalculator(strict_tex_tokens=False)
    assert permissive.parse("x_22") == sympy.Symbol("x_{22}")
    # Placeholder identifiers are not reinterpreted as TeX token sequences.
    assert calc.parse(r"\variable{x_1}", {"x_1": 3}) == 3


def test_strict_rejects_unconsumed_suffix():
    calc = LatexCalculator()
    with pytest.raises(LatexSyntaxError):
        calc.parse("x)")
    assert CalculatorSession().parse("x)") == sympy.Symbol("x")


@pytest.mark.parametrize("source,expected", [
    (r"\imaginaryI", sympy.I),
    (r"\imaginaryJ", sympy.I),
    (r"\operatorname{conj}(3+4I)", 3-4*sympy.I),
    (r"\operatorname{conjugate}{3+4\imaginaryI}", 3-4*sympy.I),
    (r"\operatorname{re}(3+4I)", 3),
    (r"\operatorname{im}(3+4I)", 4),
    (r"\operatorname{arg}(1+I)", sympy.pi/4),
    (r"\operatorname{abs}(3+4I)", 5),
])
def test_explicit_complex_operators(source, expected):
    calc = LatexCalculator()
    assert calc.execute(source) == expected


def test_polar_degrees_and_existing_symbol_semantics():
    calc = LatexCalculator()
    value = calc.execute(r"50\angle60\degree")
    assert sympy.simplify(sympy.expand_complex(value) - (25+25*sympy.sqrt(3)*sympy.I)) == 0
    assert calc.parse(r"\angle") == sympy.Symbol(r"\angle")
    assert calc.parse("e").doit() == sympy.E
    assert calc.parse("I") == sympy.I


@pytest.mark.parametrize("source,expected", [
    (r"\int x \differentialD x", "x^2/2"),
    (r"\int x_1 dx_1", "x_1^2/2"),
    (r"\frac{\differentialD}{\differentialD x_1}x_1^2", "2x_1"),
    (r"\int \theta_1 \differentialD \theta_1", r"\theta_1^2/2"),
])
def test_explicit_and_subscripted_differentials(source, expected):
    calc = LatexCalculator()
    assert calc.execute(source) == calc.execute(expected)


@pytest.mark.parametrize("source,values,expected", [
    (r"\variable{a}E3", {"a": 2}, 2000),
    (r"\variable{a}E\variable{b}", {"a": 2, "b": 3}, 2000),
    (r"3E-\variable{b}", {"b": 3}, sympy.Rational(3, 1000)),
    (r"\variable{E_1}E2", {"E_1": 3}, 300),
    ("1E3", {}, 1000),
])
def test_variable_scientific_notation(source, values, expected):
    calc = LatexCalculator()
    assert calc.execute(source, values) == expected


def test_semantic_failure_after_assignment_rolls_back_prior_mutations():
    calc = LatexCalculator()
    calc.define("x", 7)
    with pytest.raises(ValueError, match="orders differ"):
        calc.execute(r"x=2;\frac{\partial^2}{\partial y^3}y")
    assert calc.execute("x") == 7


def test_same_instance_concurrent_operations_commit_independent_definitions():
    calc = LatexCalculator()
    def define(n):
        return calc.execute(f"x_{{{n}}}={n}")
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert list(pool.map(define, range(1, 9))) == list(range(1, 9))
    assert calc.execute("x_1+x_8") == 9


def test_strict_tex_script_tokens_ignore_whitespace():
    calc = LatexCalculator()
    assert calc.execute("4^ 26") == 96
    assert calc.execute("x_ 22") == 2*sympy.Symbol("x_2")
    assert calc.execute(r"\int x_ 1 dx_ 1") == sympy.Symbol("x_1")**2/2


def test_relation_lists_resolve_but_solve_generated_lists_preserve_unknowns():
    calc = LatexCalculator()
    calc.define("x", 2)
    x = sympy.Symbol("x")
    for result in (calc.execute("x==2;x==3"), calc.resolve(calc.parse("x==2;x==3"))):
        assert result == [sympy.Eq(2, 2, evaluate=False), sympy.Eq(2, 3, evaluate=False)]
    solutions = calc.execute("x^2=4")
    assert all(eq.lhs == x for eq in solutions)
    assert {eq.rhs for eq in solutions} == {-2, 2}


def test_matrix_powers_keep_matrix_semantics_inside_compound_expressions():
    calc = LatexCalculator()
    matrix = sympy.Matrix([[1, 2], [3, 4]])
    calc.define("A", matrix)
    assert calc.execute("A^2+A") == matrix**2 + matrix
    assert calc.execute(r"\det(A^2)") == 4
    assert calc.execute("A^{-1}") == matrix.inv()
    assert calc.execute("-A") == -matrix
    assert calc.execute(r"\frac{1}{A}") == matrix.inv()
