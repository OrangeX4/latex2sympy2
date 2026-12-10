"""Presentation-only LaTeX normalization before parsing.

Inspired by delimiter normalization in the MIT-licensed
https://github.com/huggingface/latex2sympy2_extended and PR #5.
"""
import re


_BOX = re.compile(r"\\(?:boxed|fbox)(?![A-Za-z])\s*\{")


def normalize_latex(text: str) -> str:
    text = unwrap_math_delimiters(text)
    text = normalize_boxes(text)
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
    text = re.sub(r"\\(?:displaystyle|textstyle|scriptstyle|scriptscriptstyle)(?![A-Za-z])", " ", text)
    # Remove \quad
    text = text.replace(r'\quad', ' ', -1).replace(r'\qquad', ' ', -1).replace(r'~', ' ', -1).replace(r'\,', ' ', -1)
    # Remove $
    text = re.sub(r'(?<!\\)\$', ' ', text)
    # Normalize ordinary scalable parentheses, which are presentation-only.
    # Preserve invisible/other delimiters and matrix syntax.
    text = re.sub(r"\\m?left(?=\s*\()", "", text)
    text = re.sub(r"\\m?right(?=\s*\))", "", text)
    text = re.sub(r"\\[!;:]", " ", text)
    # Explicitly sized delimiters are presentation-only; retain the delimiter.
    # Unlike dynamic left/right delimiters, these do not need a matched pair.
    text = re.sub(r"\\(?:big|Big|bigg|Bigg)[lrm]?(?=\s*[()\[\]|])", "", text)
    return text


def mark_defined_function_calls(text, function_names):
    """Disambiguate explicitly registered calls from implicit multiplication.

    The legacy grammar treats a compound single parenthesized expression as
    multiplication unless the argument ends in a comma. Add that comma only
    for a function explicitly configured in a session. Nested arguments and
    commas inside brackets or braces retain their existing grammar meaning.
    """
    if not function_names:
        return text
    alternatives = "|".join(re.escape(name) for name in sorted(function_names, key=len, reverse=True))
    pattern = re.compile(r"(?<![A-Za-z\\])(?:" + alternatives + r")\s*\(")
    insertions = set()
    for match in pattern.finditer(text):
        stack = ["("]
        top_level_comma = False
        for pos in range(match.end(), len(text)):
            char = text[pos]
            if char in "([{":
                stack.append(char)
            elif char in ")]}":
                if not stack or stack[-1] != {")": "(", "]": "[", "}": "{"}[char]:
                    break
                stack.pop()
                if not stack:
                    if not top_level_comma and text[match.end():pos].strip():
                        insertions.add(pos)
                    break
            elif char == "," and len(stack) == 1:
                top_level_comma = True
    for pos in sorted(insertions, reverse=True):
        text = text[:pos] + "," + text[pos:]
    return text


def split_function_arguments(text):
    """Split only top-level commas, including legacy grouped-number arguments."""
    stack = []
    start = 0
    parts = []
    for pos, char in enumerate(text):
        if char in "([{":
            stack.append(char)
        elif char in ")]}":
            if stack and stack[-1] == {")": "(", "]": "[", "}": "{"}[char]:
                stack.pop()
        elif char == "," and not stack:
            parts.append(text[start:pos])
            start = pos + 1
    if text[start:].strip():
        parts.append(text[start:])
    return parts


def unwrap_math_delimiters(text):
    stripped = text.strip()
    for left, right in ((r"\(", r"\)"), (r"\[", r"\]")):
        if stripped.startswith(left) and stripped.find(right, len(left)) == len(stripped) - len(right):
            return stripped[len(left):-len(right)]
    return text


def normalize_boxes(text):
    """Normalize balanced boxes without extracting or discarding neighboring math.

    Inspired by the boxed-answer support in Hugging Face's MIT-licensed
    latex2sympy2_extended. A box covering the entire expression is unwrapped
    (including equations); other boxes retain their grouping braces. An
    incomplete box is left for the parser to reject.
    """
    stripped = text.strip()
    while True:
        match = _BOX.match(stripped)
        if not match:
            break
        end = _matching_brace(stripped, match.end() - 1)
        if end != len(stripped) - 1:
            break
        stripped = stripped[match.end():end].strip()
    text = stripped
    removals = []
    for match in _BOX.finditer(text):
        if _matching_brace(text, match.end() - 1) is not None:
            removals.append((match.start(), match.end() - 1))
    for start, end in reversed(removals):
        text = text[:start] + text[end:]
    return text


def _matching_brace(text, opening):
    level = 0
    for i in range(opening, len(text)):
        if text[i] == "{":
            level += 1
        elif text[i] == "}":
            level -= 1
            if level == 0:
                return i
    return None
