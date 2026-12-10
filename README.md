![Logo](https://picgo-1258602555.cos.ap-nanjing.myqcloud.com/icon.png)

# [latex2sympy2](https://github.com/OrangeX4/latex2sympy2)

## About

`latex2sympy2` parses **LaTeX math expressions** and converts it into the equivalent **SymPy form**. The latex2sympy2 is adapted from [augustt198/latex2sympy](https://github.com/augustt198/latex2sympy) and [purdue-tlt / latex2sympy](https://github.com/purdue-tlt/latex2sympy).

This project is a part of a VS Code extension called [Latex Sympy Calculator](https://marketplace.visualstudio.com/items?itemName=OrangeX4.latex-sympy-calculator). It is designed for providing people writing in latex or markdown a ability to calculate something when writing math expression.

[ANTLR](http://www.antlr.org/) is used to generate the parser.

## Features

* **Arithmetic:** Add (+), Sub (-), Dot Mul (·), Cross Mul (×), Frac (/), Power (^), Abs (|x|), Sqrt (√), etc...
* **Alphabet:** a - z, A - Z, α - ω, Subscript (x_1), Accent Bar(ā), etc...
* **Common Functions:** gcd, lcm, floor, ceil, max, min, log, ln, exp, sin, cos, tan, csc, sec, cot, arcsin, sinh, arsinh, etc...
* **Funcion Symbol:** f(x), f(x-1,), g(x,y), etc...
* **Calculous:** Limit ($lim_{n\to\infty}$), Derivation ($\frac{d}{dx}(x^2+x)$), Integration ($\int xdx$), etc...
* **Linear Algebra:** Matrix, Determinant, Transpose, Inverse, Elementary Transformation, etc...
* **Other:** Binomial...

**NOTICE:** It will do some irreversible calculations when converting determinants, transposed matrixes and elementary transformations...

## Installation

```
pip install latex2sympy2
```

**Requirements:** `sympy` and `antlr4-python3-runtime` packages.

## Usage

### Basic

In Python:

```python
from latex2sympy2 import latex2sympy, latex2latex

tex = r"\frac{d}{dx}(x^{2}+x)"
# Or you can use '\mathrm{d}' to replace 'd'
latex2sympy(tex)
# => "Derivative(x**2 + x, x)"
latex2latex(tex)
# => "2 x + 1"
```

### Examples

|LaTeX|Converted SymPy|Calculated Latex|
|-----|-----|---------------|
|`x^{3}` $x^{3}$| `x**3`|`x^{3}` $x^{3}$|
|`\frac{d}{dx} tx` $\frac{d}{dx}tx$|`Derivative(x*t, x)`|`t` $t$|
|`\sum_{i = 1}^{n} i` $\sum_{i = 1}^{n} i$|`Sum(i, (i, 1, n))`|`\frac{n \left(n + 1\right)}{2}` $\frac{n \left(n + 1\right)}{2}$|
|`\int_{a}^{b} \frac{dt}{t}`|`Integral(1/t, (t, a, b))`|`-\log{(a)} + \log{(b)}` $-\log{(a)} + \log{(b)}$|
|`(2x^3 - x + z)|_{x=3}` $(2x^3 - x + z)\|_{x=3}$|`z + 51`| `z + 51` $z + 51$ |

If you want to read the math formula, you can click [GitNotes](https://notes.orangex4.cool/?git=github&github=OrangeX4/latex2sympy).

### Solve Equation

``` latex
# Before
x + y = 1

# After
[ y = 1 - x, \  x = 1 - y]
```

### Eval At

``` latex
# Before
(x+2)|_{x=y+1}

# After
y + 3
```

### Matrix

#### Identity matrix

```
tex = r"\bm{I}_3"
latex2sympy(tex)
# => "Matrix([[1, 0, 0], [0, 1, 0], [0, 0, 1]])"
```

#### Determinant

``` python
from latex2sympy2 import latex2sympy

tex = r"\begin{vmatrix} x & 0 & 0 \\ 0 & x & 0 \\ 0 & 0 & x \end{vmatrix}"
latex2sympy(tex)
# => "x^{3}"
```

#### Transpose

``` python
from latex2sympy2 import latex2sympy

tex = r"\begin{pmatrix} 1 & 2 & 3 \\ 4 & 5 & 6 \\ 7 & 8 & 9 \end{pmatrix}^T"
# Or you can use "\begin{pmatrix}1&2&3\\4&5&6\\7&8&9\end{pmatrix}'"
latex2sympy(tex)
# => "Matrix([[1, 4, 7], [2, 5, 8], [3, 6, 9]])"
```

#### Elementary Transformation

``` python
from latex2sympy2 import latex2sympy

matrix = r'''
    \begin{pmatrix}
        1 & 2 & 3 \\ 
        4 & 5 & 6 \\
        7 & 8 & 9 \\ 
    \end{pmatrix}
'''

# Scale the row with grammar "\xrightarrow{kr_n}"
tex = matrix + r'\xrightarrow{3r_1}'
latex2sympy(tex)
# => "Matrix([[3, 6, 9], [4, 5, 6], [7, 8, 9]])"

# Swap the cols with grammar "\xrightarrow{c_1<=>c_2}"
# Of course, you can use "\leftrightarrow" to replace "<=>" 
tex = matrix + r'\xrightarrow{c_1<=>c_2}'
latex2sympy(tex)
# => "Matrix([[2, 1, 3], [5, 4, 6], [8, 7, 9]])"

# Scale the second row and add it to the first row
# with grammar "\xrightarrow{r_1+kr_2}"
tex = matrix + r'\xrightarrow{r_1+kr_2}'
latex2sympy(tex)
# => "Matrix([[4*k + 1, 5*k + 2, 6*k + 3], [4, 5, 6], [7, 8, 9]])"

# You can compose the transform with comma ","
# and grammar "\xrightarrow[4r_3]{2r_1, 3r_2}"
# Remember the priority of "{}" is higher than "[]"
tex = matrix + r'\xrightarrow[4r_3]{2r_1, 3r_2}'
latex2sympy(tex)
# => "Matrix([[2, 4, 6], [12, 15, 18], [28, 32, 36]])"
```

### Variances

``` python
from latex2sympy2 import latex2sympy, variances, var, set_variances

# Assign x a value of 1
latex2sympy(r"x = 1")

# Assign x a matrix symbol with dimension of n x m
latex2sympy(r"x \in \mathbb{R}^{n \times m}")

# Calculate x + y
latex2sympy(r"x + y")
# => "y + 1"

# Get all variances
print(variances)
# => "{x: 1}"

# Get variance of "x"
print(var["x"])
# => "1"

# Reset all variances
set_variances({})
latex2sympy(r"x + y")
# => "x + y"
```

### Complex Number Support

``` python
from latex2sympy2 import set_real

set_real(False)
```


## Independent calculator sessions

Use a session for independent documents, integrations, or concurrent calculations:

```python
from latex2sympy2 import CalculatorSession

calc = CalculatorSession()
calc.define("x", "3")
calc.define("y", "x+1")
assert calc.evaluate("y") == 4

calc.define("x", "5")
assert calc.evaluate("y") == 6  # dependent definitions remain symbolic

calc.define_function("f", ["t"], "t^2+1")
assert calc.evaluate("f(2+3)") == 26
calc.set_assumptions("n", positive=True, integer=True)
print(calc.latex2latex(r"\sqrt{n^2}"))  # n

other = CalculatorSession()
assert "x" not in other.var
```

Session methods:

- `latex2sympy(tex, variable_values=None)` parses an expression without evaluating
  stored definitions. The legacy `=` assignment, compound solve list and
  `==` equality result contracts are unchanged.
- `evaluate(tex, variable_values=None)` evaluates with session definitions,
  preserving list, tuple, dictionary and relational result structures.
  Lists of solution equations retain their symbolic unknowns even if an
  unknown already has a stored value.
  Definitions may refer to previous or later definitions. Substitution is
  bounded (default 16 rounds, configurable as `max_sub_count`); cycles or
  nonconvergent definitions raise an error.
- `latex2latex(tex, variable_values=None)` evaluates and prints LaTeX, and
  `latex(expr)` prints an existing SymPy object using the session's fraction style.
- `define(name, expression)` stores a LaTeX expression, numeric value or SymPy
  object; `define_function(name, parameters, expression)` creates a symbolic
  SymPy Lambda, not executable Python code.
- `set_real(value)` sets the default symbol assumption. `set_assumptions(name,
  **assumptions)` supports Boolean mathematical assumptions such as
  `positive`, `integer`, and `real`. Call with no assumptions to clear that symbol.
- `var`, `variances`, `functions` and `assumptions` expose the session's state
  for integrations. Use `undefine(name)`, `set_variances(mapping)`,
  or `reset()` to change it; method calls, rather than direct dictionary
  mutation, provide synchronization. Reset restores the initial default realness,
  built-in imaginary values and identity matrices.

Names and parameters passed as strings use LaTeX symbol syntax. Each session
owns its state, with serialized operations on the same session and independent
concurrent operation across sessions. Failed operations restore state. Module
functions and their legacy global state remain available for existing callers;
use a session for isolation.

### Presentation normalization and placeholders

The parser accepts whole-expression math wrappers `\( ... \)`, `\[ ... \]`,
balanced `\boxed{...}` and `\fbox{...}`, common TeX style and spacing
commands, and nested function arguments. Boxes embedded in an expression keep
their grouping; the parser does not extract only the final box or discard
neighboring math. Math semantics such as implicit multiplication, assignments,
list syntax, case-sensitive identifiers, and unit symbols remain unchanged.

The calculator also accepts single-token TeX fractions (e.g. `\frac12`,
`\frac{a+b}2`), `\sfrac{1}{2}`, and simple numeric siunitx literals such as
`\num{1.2e3}`. The numeric macro supports signed decimal and scientific
notation, not locale-specific separators, uncertainty notation or optional
formatting arguments; unsupported forms are explicitly rejected instead of
being interpreted as variable products.

Higher and mixed partial derivatives require matching numerator/denominator
orders and an explicit expression, for example `\frac{\partial^2}{\partial x^2}x^3`
or `\frac{\partial^2}{\partial x\partial y}x^2y^3`. Parenthesized denominators
are accepted. A bare derivative operator without a mathematical operand, or
an order mismatch, remains an error. The original reporter's unmatched
parentheses must still be corrected; the parser's lowercase `e` is reserved
for Euler's constant, so use another symbol for a physical charge.

Pass actual SymPy objects or numeric values through `variable_values`, for example:

```python
import sympy
calc.evaluate(r"2\variable{x}", {"x": sympy.Rational(1, 3)})
```

For compatibility, textual values such as `"3/2"`, `"sqrt(2)"`, and
`"Matrix([[1, 2], [3, 4]])"` use a restricted mathematical grammar. The grammar
does not evaluate Python code or accept arbitrary calls. Construct more complex
expressions as SymPy objects and pass those directly.

### Design references

Independent calculator state, bounded substitution and mathematical definitions
are inspired by [OrangeX4/typst-sympy-calculator](https://github.com/OrangeX4/typst-sympy-calculator)
(`TypstCalculator.py`). Presentation-only boxed normalization and independent
conversion configuration draw on the MIT-licensed
[huggingface/latex2sympy2_extended](https://github.com/huggingface/latex2sympy2_extended)
(commit `02999f5d79ec772a2445f3e5d4b02c57a8078022`), including its fraction-shorthand idea (the upstream helper references [hendrycks/math](https://github.com/hendrycks/math)); our token-aware implementation is independent. This is a selective adaptation,
not a wholesale merge. We deliberately do not import answer-extraction, unit
stripping, lowercase conversion, default mixed-fraction reinterpretation,
or different assignment/set semantics. The original MIT license is retained.

## Parser conventions

The parser keeps assignment and equality separate: `x = 2` assigns a value, while
`x == 2` or `x \equiv 2` creates a SymPy equation. Compound assignments, such
as `x^2 = 4`, return a list of solution equations. This is the existing calculator
API, not a general-purpose answer-normalization policy.

Accented symbols retain their LaTeX spelling as their SymPy names, for example
`Symbol(r"\overline{x}")`. Both `\binom{n}{k}` and TeX's
`{n \choose k}` notation are supported. Fractions and products may be unevaluated
SymPy expressions; use `simplify` or `.doit()` if evaluation is desired.

For development, install the package and run the full test suite:

```sh
python -m pip install -e . pytest
python -m pytest -q
```

## Contributing

If you want to add a new grammar, you can fork the code from [OrangeX4/latex2sympy](https://github.com/OrangeX4/latex2sympy2).

* To modify parser grammar, view the existing structure in `PS.g4`.
* To modify the action associated with each grammar, look into `latex2sympy2.py`.

Contributors are welcome! Feel free to open a pull request or an issue.
