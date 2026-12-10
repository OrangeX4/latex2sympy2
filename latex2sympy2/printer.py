"""Independent SymPy-to-LaTeX presentation state."""
import sympy


class LatexPrinter:
    def __init__(self, fraction_style=r"\frac"):
        self.fraction_style = fraction_style

    def observe(self, text):
        for style in (r"\tfrac", r"\dfrac", r"\frac", r"\sfrac"):
            if style in text:
                self.fraction_style = r"\frac" if style == r"\sfrac" else style
                return

    def render(self, expr):
        result = sympy.latex(expr)
        result = result.replace(r"\frac", self.fraction_style).replace(r"\dfrac", self.fraction_style).replace(r"\tfrac", self.fraction_style)
        result = result.replace(r"\left[\begin{matrix}", r"\begin{bmatrix}").replace(r"\end{matrix}\right]", r"\end{bmatrix}")
        result = result.replace(r"\left", "").replace(r"\right", "")
        result = result.replace(" )", ")").replace(r"\log", r"\ln")
        return result
