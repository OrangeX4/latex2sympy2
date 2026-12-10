"""Syntax-only LaTeX parsing: no calculator state or SymPy conversion."""
from dataclasses import dataclass

from antlr4 import InputStream, CommonTokenStream, Token
from antlr4.error.ErrorListener import ErrorListener
from .gen.PSLexer import PSLexer
from .gen.PSParser import PSParser

from .normalization import normalize_latex, mark_defined_function_calls, normalize_tex_tokens


@dataclass(frozen=True)
class ParserOptions:
    """Independent syntax policies; v2 defaults to full input consumption."""
    strict: bool = True
    strict_tex_tokens: bool = True


class LatexSyntaxError(ValueError):
    """Invalid or incompletely consumed LaTeX input."""


class MathErrorListener(ErrorListener):
    def __init__(self, source):
        super().__init__()
        self.source = source

    def syntaxError(self, recog, symbol, line, col, msg, e):
        lines = self.source.splitlines()
        src = lines[line - 1] if 0 < line <= len(lines) else self.source
        marker = "~" * col + "^"
        if msg.startswith("missing"):
            reason = msg
        elif msg.startswith("no viable"):
            reason = "I expected something else here"
        elif msg.startswith("mismatched"):
            names = PSParser.literalNames
            expected = [str(names[i]) for i in e.getExpectedTokens() if 0 <= i < len(names) and names[i] is not None] if e else []
            reason = "I expected one of these: " + " ".join(expected) if expected and len(expected) < 10 else "I expected something else here"
        else:
            reason = "I don't understand this"
        raise LatexSyntaxError(f"{reason}\n{src}\n{marker}")


class LatexParser:
    """Stateless, reusable syntax parser; each call creates fresh ANTLR objects."""

    def __init__(self, options=None):
        self.options = options if options is not None else ParserOptions()

    def parse_tree(self, source, *, function_names=()):
        normalized = normalize_latex(source)
        if self.options.strict_tex_tokens:
            normalized = normalize_tex_tokens(normalized)
        return self.parse_normalized(mark_defined_function_calls(normalized, function_names))

    def parse_normalized(self, source):
        listener = MathErrorListener(source)
        lexer = PSLexer(InputStream(source))
        lexer.removeErrorListeners()
        lexer.addErrorListener(listener)
        tokens = CommonTokenStream(lexer)
        parser = PSParser(tokens)
        parser.removeErrorListeners()
        parser.addErrorListener(listener)
        tree = parser.math()
        if self.options.strict:
            token = parser.getCurrentToken()
            if token.type != Token.EOF:
                listener.syntaxError(parser, token, token.line, token.column, "unconsumed input", None)
        return tree
