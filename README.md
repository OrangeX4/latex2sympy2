# latex2sympy2

Convert LaTeX mathematical expressions to SymPy, calculate with them, and render the result as LaTeX. The library is the backend of [Latex Sympy Calculator for VS Code](https://marketplace.visualstudio.com/items?itemName=OrangeX4.latex-sympy-calculator).

## Installation

For the v2 release described in this README, install version 2.0.0 from PyPI:

```sh
pip install latex2sympy2==2.0.0
```

If you are developing from a source checkout, or the package index has not yet
received the new release, install directly from the checkout:

```sh
python -m pip install -e .
```

The previous stable version is [1.10.0](https://pypi.org/project/latex2sympy2/1.10.0/).
See the migration guide below before moving an existing integration to v2.

The parser is generated using ANTLR's Python 3 target. The installed package uses Python and SymPy; Java and a native compiler are not needed to use it.

## Quick start

```python
import sympy
from latex2sympy2 import LatexCalculator

calc = LatexCalculator()
x = sympy.Symbol("x")

# Parse mathematics without changing calculator state.
assert calc.parse("x=2") == sympy.Eq(x, 2)
assert "x" not in calc.variables

# Execute calculator input. A single equals sign assigns a simple variable.
assert calc.execute("x=2") == 2
assert calc.execute("x+3") == 5

# Convert, resolve definitions, and print a result.
assert calc.calculate(r"\frac{x}{3}") == r"\frac{2}{3}"

# Another calculator has independent state.
other = LatexCalculator()
assert other.execute("x+3") == x+3
```

### Parse, execute, resolve, render

These operations intentionally have different semantics:

| Operation | Meaning |
| --- | --- |
| `parse(source, variable_values=None)` | Convert LaTeX to SymPy without changing definitions or printer settings. Both `=` and `==` produce equations. |
| `execute(source, variable_values=None)` | Execute calculator input, apply assignments and resolve definitions. |
| `resolve(expr, *, exclude=())` | Resolve definitions and evaluate an existing SymPy expression; optionally leave specified mathematical unknowns unsubstituted. |
| `render(expr)` | Convert a SymPy result into LaTeX using this calculator's fraction style. |
| `calculate(source, variable_values=None)` | Execute and render in one transaction. |

The returned values are normal SymPy objects or the established list, tuple, and dictionary result structures. Parsing preserves unevaluated expressions where the existing converter supports them; some operations, such as determinants, necessarily perform mathematical computation during conversion.

For calculator compatibility, `execute("x=2")` defines a simple symbol, `execute("x^2=4")` returns a list of solution equations, and explicit equality (`x==2` or `x\equiv2`) creates a SymPy relation. Solution lists retain their unknowns even when a symbol with the same name has a stored value. Use pure `parse` and SymPy's dedicated solver for explicit solves.

```python
import sympy
from latex2sympy2 import LatexCalculator

calc = LatexCalculator()
calc.define("x", 3)
calc.define("y", 4)

x = sympy.Symbol("x")
equation = calc.parse("x+y=6")
assert sympy.solve(calc.resolve(equation, exclude=(x,)), x) == [2]
assert {eq.rhs for eq in calc.execute("x^2=4")} == {-2, 2}
```

## Definitions and assumptions

Definitions belong to the instance, not a process-global dictionary. A definition can refer to other variables, including variables defined later. Changes to a dependency are reflected in subsequent calculations.

```python
import sympy
from latex2sympy2 import LatexCalculator

calc = LatexCalculator()
calc.define("x", "3")
calc.define("y", "x+1")
assert calc.execute("y") == 4

calc.define("x", 5)
assert calc.execute("y") == 6

calc.define_function("f", ["t"], "t^2+1")
assert calc.execute("f(2+3)") == 26

calc.set_assumptions("n", positive=True, integer=True)
assert calc.execute(r"\sqrt{n^2}") == sympy.Symbol("n", positive=True, integer=True)

calc.undefine("f")
calc.reset()
assert "x" not in calc.variables and "f" not in calc.functions
```

- `define(name, expression)`: store a LaTeX expression, numeric value, or SymPy object.
- `define_function(name, parameters, expression)`: define a mathematical SymPy Lambda. Compound and nested arguments are supported; no Python code is executed.
- `set_default_real(True | False | None)`: set the default assumption for ordinary symbols. `None` means unspecified.
- `set_assumptions(name, **facts)`: set Boolean mathematical assumptions for a named symbol. Call with no facts to clear them. A more specific symbol assumption takes precedence over the default when it determines realness.
- `undefine(name)`: remove that variable, function and its assumptions.
- `reset()`: restore initial defaults, including imaginary aliases and built-in identity matrices.

Names and parameters use LaTeX symbol syntax. Dynamic substitution is bounded by `max_sub_count` (default 16, range 1–100); cyclic or nonconvergent definitions raise an error.

Read state through the detached, read-only mappings `variables` (name to value), `bindings` (SymPy symbol to value), `functions`, and `assumptions`. Mutating a matrix retrieved from a snapshot cannot change the calculator. Use methods for changes. Operations on the same instance are synchronized and recover their previous state when an operation fails; independent instances can calculate concurrently without sharing state.

## Mathematical notation

The calculator supports arithmetic and exact fractions, Greek and accented symbols, powers/subscripts, common functions, sums, products, limits, differentiation and integration, matrices, determinants, transpose and matrix operations. It also accepts presentational wrappers, including balanced boxes, display delimiters and common spacing or style commands.

```python
import sympy
from latex2sympy2 import LatexCalculator

calc = LatexCalculator()

assert calc.execute(r"\frac12") == sympy.Rational(1, 2)
assert calc.execute(r"\sfrac{1}{2}") == sympy.Rational(1, 2)
assert calc.execute(r"\num{1.2e3}") == 1200
assert calc.execute(r"\boxed{\frac{1}{2}}") == sympy.Rational(1, 2)
assert calc.execute(r"\int x_1 dx_1") == sympy.Symbol("x_1")**2/2
assert calc.execute(r"\frac{\partial^2}{\partial x^2}x^3") == 6*sympy.Symbol("x")

calc.define("A", sympy.Matrix([[1, 2], [3, 4]]))
assert calc.execute(r"\det(A)") == -2
assert calc.execute("A+A") == sympy.Matrix([[2, 4], [6, 8]])
```

Single-token TeX fractions such as `\frac{a+b}2` are supported. The numeric siunitx macro accepts signed decimal and scientific notation; uncertain numbers, locale-specific separators, optional formatting arguments and unit expressions are not guessed. Higher and mixed partial derivatives require matching orders and an explicit operand.

### Explicit complex and scientific notation

```python
import sympy
from latex2sympy2 import LatexCalculator

calc = LatexCalculator()

assert calc.execute(r"\operatorname{conj}(3+4\imaginaryI)") == 3-4*sympy.I
assert calc.execute(r"\operatorname{re}(3+4I)") == 3
assert calc.execute(r"\operatorname{im}(3+4I)") == 4
assert calc.execute(r"\operatorname{arg}(1+I)") == sympy.pi/4

polar = calc.execute(r"50\angle60\degree")
assert sympy.simplify(sympy.expand_complex(polar)-(25+25*sympy.sqrt(3)*sympy.I)) == 0

assert calc.execute(r"\variable{a}E\variable{b}", {"a": 2, "b": 3}) == 2000
```

Explicit `\imaginaryI` and `\imaginaryJ`, complex operators, degree phasors and `\differentialD` are supported without redefining the historical meanings of `e`, `I` or plain `\angle`. Bare symbols remain mathematical symbols, not units. A separate dimensional/unit mode is intentionally deferred: automatic reinterpretation of ordinary variables would be incompatible with calculator input.

### Placeholders

```python
import sympy
from latex2sympy2 import LatexCalculator

calc = LatexCalculator()
assert calc.execute(r"2\variable{x}", {"x": sympy.Rational(1, 3)}) == sympy.Rational(2, 3)
assert calc.execute(r"\variable{x}", {"x": "sqrt(2)"}) == sympy.sqrt(2)
```

Use actual SymPy objects or numbers whenever possible. Mathematical strings allow a restricted arithmetic grammar and selected SymPy constructors; they do not allow arbitrary Python calls. Placeholder names are application identifiers and are preserved verbatim.

## Strict syntax and compatibility

The v2 calculator consumes the full mathematical input, rather than accepting only a valid prefix. It also applies TeX's single-token subscript and superscript rules to unbraced tokens: `x_22` means `x_2*2`, and `4^26^2` means `4^2*6^2`. Write `x_{22}` or `4^{26}` for multiple-character indices or powers.

```python
import sympy
from latex2sympy2 import LatexCalculator, CalculatorSession

assert LatexCalculator().execute("4^26^2") == 576
assert LatexCalculator().execute("x_22") == 2*sympy.Symbol("x_2")
assert CalculatorSession().parse("x_22") == sympy.Symbol("x_{22}")
assert LatexCalculator(strict_tex_tokens=False).parse("x_22") == sympy.Symbol("x_{22}")
```

Strict full-input validation and TeX token normalization can be disabled independently with `strict=False` and `strict_tex_tokens=False`. The 1.10 `CalculatorSession` compatibility class defaults to both permissive policies.

### Migration from 1.x

| Old interface | Recommended v2 interface |
| --- | --- |
| `latex2sympy(source)` | `calc.parse(source)` for pure conversion, or `calc.latex2sympy(source)` for the historical raw assignment behavior |
| `latex2latex(source)` | `calc.calculate(source)` |
| `latex(expr)` | `calc.render(expr)` |
| `set_real(value)` | `calc.set_default_real(value)` |
| `var`, `variances` | `calc.variables`, `calc.bindings` (read-only snapshots) |
| Mutate the global definition table | `calc.define(...)`, `calc.undefine(...)`, `calc.reset()` |
| `set_variances({})` | `calc.set_variances({})` if an entirely empty binding table is needed, or `calc.reset()` to restore built-ins |

The module-level functions and globals remain a **deprecated compatibility facade**. They retain the legacy permissive parsing, assignment and rendering semantics, but are not the implementation of the v2 calculator class and are not recommended for concurrent use. No module-level state swapping or context-local variable is required for the instance API.

`CalculatorSession` remains available, now built on the same explicit instance architecture. Its previous `latex2sympy`, `evaluate`, `latex2latex`, `latex`, `set_real`, `var` and `variances` names remain compatibility aliases; direct mutation of state dictionaries is no longer supported. Internal generated parser modules live in the `latex2sympy2.gen` namespace.

## Architecture and development

- `latex2sympy2.parser.LatexParser`: syntax-only parser, fresh ANTLR objects per call, immutable parser options.
- `latex2sympy2.converter.SemanticConverter`: converts the syntax tree to SymPy with an explicit state and per-operation placeholder mapping.
- `latex2sympy2.calculator.LatexCalculator`: owns state, definitions, assumptions, functions and transactional evaluation.
- `latex2sympy2.printer.LatexPrinter`: independent rendering state.
- `latex2sympy2.state`: explicit internal state model; not a process-wide singleton.

Run the full test suite:

```sh
python -m pip install -e . pytest
python -m pytest -q
```

To regenerate the Python 3 parser after editing `PS.g4`, use a Java runtime and the official ANTLR 4.11.1 generator JAR (included in the Git repository):

```sh
sh scripts/compile.sh
```

Set `JAVA` or `ANTLR_JAR` to select a different Java executable or a copy of the same generator JAR. Normal package installation uses checked-in generated Python files.

## Credits and upstream design

This MIT-licensed project derives from [augustt198/latex2sympy](https://github.com/augustt198/latex2sympy) and [purdue-tlt/latex2sympy](https://github.com/purdue-tlt/latex2sympy). The instance architecture, bounded substitution and definitions draw on [OrangeX4/typst-sympy-calculator](https://github.com/OrangeX4/typst-sympy-calculator). Balanced boxes, presentation normalization and shorthand-fraction ideas draw on the MIT-licensed [huggingface/latex2sympy2_extended](https://github.com/huggingface/latex2sympy2_extended) (commit `02999f5`), including its reference to [hendrycks/math](https://github.com/hendrycks/math).

v2 selectively adapts explicit upstream notation, using the original Python/SymPy architecture:

- [80e11ab](https://github.com/purdue-tlt/latex2sympy/commit/80e11ab): single-token TeX super/subscripts with placeholder-name preservation.
- [22a38a7](https://github.com/purdue-tlt/latex2sympy/commit/22a38a7): variable scientific notation.
- [6d36fd2](https://github.com/purdue-tlt/latex2sympy/commit/6d36fd2) and [05cdef5](https://github.com/purdue-tlt/latex2sympy/commit/05cdef5): explicit differentials and subscripted variables.
- [8131ce6](https://github.com/purdue-tlt/latex2sympy/commit/8131ce6) and [a02f792](https://github.com/purdue-tlt/latex2sympy/commit/a02f792): explicit complex notation and conjugates.

The upstream native C++/JSON backend, default positive-real symbols, different equation semantics, aggressive answer extraction and implicit unit reinterpretation are not imported. This preserves ordinary calculator semantics, optional assumptions, and platform-independent wheels.

See [CHANGELOG.md](CHANGELOG.md) for release history and [LICENSE.txt](LICENSE.txt) for licensing.
