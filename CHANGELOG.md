# Changelog

## 1.9.2 (unreleased)

First maintenance release since 1.9.1.

- Retain the `latex2sympy2` import and public calculator API, including assignment and explicit equality semantics.
- Fix differential parsing corrupting the variable table ([#6](https://github.com/OrangeX4/latex2sympy2/pull/6)).
- Support explicitly sized delimiters ([#5](https://github.com/OrangeX4/latex2sympy2/pull/5)).
- Upgrade the generated parser and ANTLR runtime to 4.11.1 (the compatible portion of [#7](https://github.com/OrangeX4/latex2sympy2/pull/7)).
- Restore compatibility with current SymPy matrix placeholders; correct derivative operator handling, escaped dollar signs and empty sets.
- Split normalization into a separate module, retaining unevaluated expression trees and the established calculator semantics.
- Refresh dependency locks, including patched mpmath; target Python 3.9 or later. Automated tests cover Python 3.10, 3.12 and 3.14.

The original contributor commits and the complete maintenance baseline are in [#9](https://github.com/OrangeX4/latex2sympy2/pull/9).
