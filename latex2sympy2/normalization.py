"""Presentation-only LaTeX normalization before parsing.

Inspired by delimiter normalization in the MIT-licensed
https://github.com/huggingface/latex2sympy2_extended and PR #5.
"""
import re


_BOX = re.compile(r"\\(?:boxed|fbox)(?![A-Za-z])\s*\{")


def normalize_latex(text: str) -> str:
    text = unwrap_math_delimiters(text)
    text = normalize_boxes(text)
    text = normalize_numbers(text)
    text = normalize_e_subscripts(text)
    text = text.replace(r'\dfrac', r'\frac')
    text = text.replace(r'\tfrac', r'\frac')
    text = re.sub(r'\\sfrac(?![A-Za-z])', r'\\frac', text)
    # Translate Transpose
    text = text.replace(r'\mathrm{T}', 'T', -1)
    # Translate Derivative
    text = re.sub(r"\\differentialD(?![A-Za-z])", "d", text)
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
    return normalize_shorthand_fractions(text)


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


_FRAC = re.compile(r"\\frac(?![A-Za-z])")
_NUM_COMMAND = re.compile(r"\\num(?![A-Za-z])")
_NUM = re.compile(r"\\num(?![A-Za-z])\s*\{")
_NUMERIC_LITERAL = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
_ATOMIC_CONTROL = re.compile(r"\\(?:alpha|beta|gamma|delta|epsilon|varepsilon|zeta|eta|theta|vartheta|iota|kappa|lambda|mu|nu|xi|omicron|pi|varpi|rho|varrho|sigma|varsigma|tau|upsilon|phi|varphi|chi|psi|omega|Gamma|Delta|Theta|Lambda|Xi|Pi|Sigma|Upsilon|Phi|Psi|Omega|infty)(?![A-Za-z])")


def normalize_numbers(text):
    """Accept only unambiguous numeric siunitx macros; do not drop uncertainty."""
    parts = []
    start = 0
    for command in _NUM_COMMAND.finditer(text):
        match = _NUM.match(text, command.start())
        if match is None:
            raise ValueError("Expected a single braced siunitx numeric argument")
        end = _matching_brace(text, match.end() - 1)
        if end is None:
            raise ValueError("Incomplete siunitx numeric argument")
        content = text[match.end():end].strip()
        if _NUMERIC_LITERAL.fullmatch(content) is None:
            raise ValueError("Unsupported siunitx number format")
        parts.append(text[start:match.start()])
        parts.append("{" + content.replace("e", "E") + "}")
        start = end + 1
    parts.append(text[start:])
    return "".join(parts)


def _read_fraction_argument(text, pos):
    while pos < len(text) and text[pos].isspace():
        pos += 1
    if pos >= len(text):
        return None
    if text[pos] == "{":
        end = _matching_brace(text, pos)
        return None if end is None else (pos, end + 1, True)
    if text[pos].isascii() and text[pos].isalnum():
        return (pos, pos + 1, False)
    control = _ATOMIC_CONTROL.match(text, pos)
    return (pos, control.end(), False) if control else None


def normalize_shorthand_fractions(text):
    """Brace TeX's single-token fraction arguments without guessing boundaries.

    Based on the shorthand support in latex2sympy2_extended, while extending
    it to the mixed braced/unbraced form reported in issue #26. Compound
    commands and malformed arguments remain for the parser to diagnose.
    """
    insertions = []
    for match in _FRAC.finditer(text):
        first = _read_fraction_argument(text, match.end())
        if first is None:
            continue
        second = _read_fraction_argument(text, first[1])
        if second is None:
            continue
        for begin, end, grouped in (first, second):
            if not grouped:
                insertions.append((begin, "{"))
                insertions.append((end, "}"))
    # Stable offset ordering matters for adjacent, single-token arguments.
    # At the shared boundary, close the first operand before opening the next.
    for pos, char in sorted(insertions, key=lambda item: (item[0], item[1] == "{"), reverse=True):
        text = text[:pos] + char + text[pos:]
    return text


def normalize_e_subscripts(text):
    """Brace ungrouped e-subscript tokens, without changing placeholder names."""
    # The lexer reserves e as the exponential constant, so an unbraced e is
    # not an atom in a subscript although the grouped form is valid.
    placeholder = re.compile(r"\\variable\s*\{")
    pieces = []
    start = 0
    for match in placeholder.finditer(text):
        end = _matching_brace(text, match.end() - 1)
        if end is None:
            break
        pieces.append(re.sub(r"(?<!\\)_e", "_{e}", text[start:match.start()]))
        pieces.append(text[match.start():end + 1])
        start = end + 1
    pieces.append(re.sub(r"(?<!\\)_e", "_{e}", text[start:]))
    return "".join(pieces)


def normalize_tex_tokens(text):
    """Treat unbraced single-token superscripts/subscripts as TeX specifies.

    Preserve placeholder names verbatim, which are application identifiers
    rather than ordinary TeX syntax.
    """
    placeholder = re.compile(r"\\variable\s*\{")
    output = []
    start = 0
    for match in placeholder.finditer(text):
        end = _matching_brace(text, match.end() - 1)
        if end is None:
            break
        output.append(re.sub(r"(?<!\\)([\^_])\s*([A-Za-z0-9])", r"\1{\2}", text[start:match.start()]))
        output.append(text[match.start():end + 1])
        start = end + 1
    output.append(re.sub(r"(?<!\\)([\^_])\s*([A-Za-z0-9])", r"\1{\2}", text[start:]))
    return "".join(output)
