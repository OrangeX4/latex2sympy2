"""Presentation-only LaTeX normalization before parsing.

Inspired by delimiter normalization in the MIT-licensed
https://github.com/huggingface/latex2sympy2_extended and PR #5.
"""
import re


def normalize_latex(text: str) -> str:
    text = text.replace(r'\dfrac', r'\frac')
    text = text.replace(r'\tfrac', r'\frac')
    # Translate Transpose
    text = text.replace(r'\mathrm{T}', 'T', -1)
    # Translate Derivative
    text = text.replace(r'\mathrm{d}', 'd', -1).replace(r'{\rm d}', 'd', -1)
    # Translate Matrix
    text = text.replace(r'\left[\begin{matrix}', r'\begin{bmatrix}', -1).replace(r'\end{matrix}\right]', r'\end{bmatrix}', -1)
    # Translate Permutation
    text = re.sub(r"\(([a-zA-Z0-9+\-*/\\ ]+?)\)_{([a-zA-Z0-9+\-*/\\ ]+?)}", r"\\frac{(\1)!}{((\1)-(\2))!}", text)
    # Remove \displaystyle
    text = text.replace(r'\displaystyle', ' ', -1)
    # Remove \quad
    text = text.replace(r'\quad', ' ', -1).replace(r'\qquad', ' ', -1).replace(r'~', ' ', -1).replace(r'\,', ' ', -1)
    # Remove $
    text = re.sub(r'(?<!\\)\$', ' ', text)
    # Explicitly sized delimiters are presentation-only; retain the delimiter.
    # Unlike dynamic left/right delimiters, these do not need a matched pair.
    text = re.sub(r"\\(?:big|Big|bigg|Bigg)[lrm]?(?=\s*[()\[\]|])", "", text)
    return text
