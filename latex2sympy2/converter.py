"""Semantic conversion from ANTLR syntax to SymPy with explicit calculator state."""
import hashlib
import re
import sympy
from sympy.printing.str import StrPrinter
from .gen.PSLexer import PSLexer
from .normalization import split_function_arguments
from .values import coerce_placeholder
from .parser import LatexParser


class _DerivativeOperator:
    def __init__(self, *variables):
        self.variables = variables


_PARTIAL_NUMERATOR = re.compile(
    r"^\\partial(?![A-Za-z])(?:\s*\^\s*(?:\{([1-9][0-9]*)\}|([1-9])))?\s*(.*)$",
    re.DOTALL,
)


_PARTIAL_DENOMINATOR = re.compile(
    r"\\partial(?![A-Za-z])\s*"
    r"([A-Za-z]|\\[A-Za-z]+)(?:\s*_\s*(?:\{[A-Za-z0-9]+\}|[A-Za-z0-9]))?"
    r"(?:\s*\^\s*(?:\{([1-9][0-9]*)\}|([1-9])))?"
)


class SemanticConverter:
    """One conversion owns its state reference, options and placeholder values."""
    def __init__(self, parser, state, variable_values=None, *, assignments=True):
        self.parser = parser
        self.state = state
        self.variable_values = {} if variable_values is None else dict(variable_values)
        self.assignments = assignments
        self.solution_lists = []

    def convert(self, source):
        return self.convert_tree(self.parser.parse_tree(source, function_names=self.state.function_spellings))

    def _parse_latex(self, source):
        return self.convert_tree(self.parser.parse_normalized(source))

    def convert_tree(self, math):
        if math.relation_list():
            relation_list = math.relation_list().relation_list_content()
            return [self.convert_relation(item) for item in relation_list.relation()]
        return self.convert_relation(math.relation())

    def convert_relation(self, rel):
        if rel.expr():
            return self.convert_expr(rel.expr())

        lh = self.convert_relation(rel.relation(0))
        rh = self.convert_relation(rel.relation(1))
        if rel.LT():
            return sympy.StrictLessThan(lh, rh, evaluate=False)
        elif rel.LTE():
            return sympy.LessThan(lh, rh, evaluate=False)
        elif rel.GT():
            return sympy.StrictGreaterThan(lh, rh, evaluate=False)
        elif rel.GTE():
            return sympy.GreaterThan(lh, rh, evaluate=False)
        elif rel.EQUAL():
            return sympy.Eq(lh, rh, evaluate=False)
        elif rel.ASSIGNMENT():
            if not self.assignments:
                return sympy.Eq(lh, rh, evaluate=False)
            # Use the active calculator definitions
            if lh.is_Symbol or (not self.state.legacy and isinstance(lh, sympy.MatrixSymbol)):
                # set value
                self.state.store_definition(lh, rh)
                return rh
            else:
                # find the symbols in lh - rh
                equation = lh - rh
                syms = equation.atoms(sympy.Symbol)
                if len(syms) > 0:
                    # Solve equation
                    result = []
                    for sym in syms:
                        values = sympy.solve(equation, sym)
                        for value in values:
                            result.append(sympy.Eq(sym, value, evaluate=False))
                    self.solution_lists.append(result)
                    return result
                else:
                    return sympy.Eq(lh, rh, evaluate=False)
        elif rel.IN():
            # Use the active calculator definitions
            if hasattr(rh, 'is_Pow') and rh.is_Pow and hasattr(rh.exp, 'is_Mul'):
                n = rh.exp.args[0]
                m = rh.exp.args[1]
                if n in self.state.variances:
                    n = self.state.variances[n]
                if m in self.state.variances:
                    m = self.state.variances[m]
                rh = sympy.MatrixSymbol(lh if self.state.legacy else lh.name, n, m)
                if not self.assignments:
                    return rh
                self.state.store_definition(lh, rh)
            else:
                raise Exception("Don't support this form of definition of matrix symbol.")
            return lh
        elif rel.UNEQUAL():
            return sympy.Ne(lh, rh, evaluate=False)


    def convert_expr(self, expr):
        if expr.additive():
            return self.convert_add(expr.additive())


    def convert_elementary_transform(self, matrix, transform):
        if transform.transform_scale():
            transform_scale = transform.transform_scale()
            transform_atom = transform_scale.transform_atom()
            k = None
            num = int(transform_atom.NUMBER().getText()) - 1
            if transform_scale.expr():
                k = self.convert_expr(transform_scale.expr())
            elif transform_scale.group():
                k = self.convert_expr(transform_scale.group().expr())
            elif transform_scale.SUB():
                k = -1
            else:
                k = 1
            if transform_atom.LETTER_NO_E().getText() == 'r':
                matrix = matrix.elementary_row_op(op='n->kn', row=num, k=k)
            elif transform_atom.LETTER_NO_E().getText() == 'c':
                matrix = matrix.elementary_col_op(op='n->kn', col=num, k=k)
            else:
                raise Exception('Row and col don\'s match')

        elif transform.transform_swap():
            first_atom = transform.transform_swap().transform_atom()[0]
            second_atom = transform.transform_swap().transform_atom()[1]
            first_num = int(first_atom.NUMBER().getText()) - 1
            second_num = int(second_atom.NUMBER().getText()) - 1
            if first_atom.LETTER_NO_E().getText() != second_atom.LETTER_NO_E().getText():
                raise Exception('Row and col don\'s match')
            elif first_atom.LETTER_NO_E().getText() == 'r':
                matrix = matrix.elementary_row_op(op='n<->m', row1=first_num, row2=second_num)
            elif first_atom.LETTER_NO_E().getText() == 'c':
                matrix = matrix.elementary_col_op(op='n<->m', col1=first_num, col2=second_num)
            else:
                raise Exception('Row and col don\'s match')

        elif transform.transform_assignment():
            first_atom = transform.transform_assignment().transform_atom()
            second_atom = transform.transform_assignment().transform_scale().transform_atom()
            transform_scale = transform.transform_assignment().transform_scale()
            k = None
            if transform_scale.expr():
                k = self.convert_expr(transform_scale.expr())
            elif transform_scale.group():
                k = self.convert_expr(transform_scale.group().expr())
            elif transform_scale.SUB():
                k = -1
            else:
                k = 1
            first_num = int(first_atom.NUMBER().getText()) - 1
            second_num = int(second_atom.NUMBER().getText()) - 1
            if first_atom.LETTER_NO_E().getText() != second_atom.LETTER_NO_E().getText():
                raise Exception('Row and col don\'s match')
            elif first_atom.LETTER_NO_E().getText() == 'r':
                matrix = matrix.elementary_row_op(op='n->n+km', k=k, row1=first_num, row2=second_num)
            elif first_atom.LETTER_NO_E().getText() == 'c':
                matrix = matrix.elementary_col_op(op='n->n+km', k=k, col1=first_num, col2=second_num)
            else:
                raise Exception('Row and col don\'s match')

        return matrix


    def convert_matrix(self, matrix):
        # build matrix
        row = matrix.matrix_row()
        tmp = []
        rows = 0
        mat = None

        for r in row:
            tmp.append([])
            for expr in r.expr():
                tmp[rows].append(self.convert_expr(expr))
            rows = rows + 1

        mat = sympy.Matrix(tmp)

        if hasattr(matrix, 'MATRIX_XRIGHTARROW') and matrix.MATRIX_XRIGHTARROW():
            transforms_list = matrix.elementary_transforms()
            if len(transforms_list) == 1:
                for transform in transforms_list[0].elementary_transform():
                    mat = self.convert_elementary_transform(mat, transform)
            elif len(transforms_list) == 2:
                # firstly transform top of xrightarrow
                for transform in transforms_list[1].elementary_transform():
                    mat = self.convert_elementary_transform(mat, transform)
                # firstly transform bottom of xrightarrow
                for transform in transforms_list[0].elementary_transform():
                    mat = self.convert_elementary_transform(mat, transform)

        return mat


    def add_flat(self, lh, rh):
        if hasattr(lh, 'is_Add') and lh.is_Add or hasattr(rh, 'is_Add') and rh.is_Add:
            args = []
            if hasattr(lh, 'is_Add') and lh.is_Add:
                args += list(lh.args)
            else:
                args += [lh]
            if hasattr(rh, 'is_Add') and rh.is_Add:
                args = args + list(rh.args)
            else:
                args += [rh]
            return sympy.Add(*args, evaluate=False)
        else:
            return sympy.Add(lh, rh, evaluate=False)


    def mat_add_flat(self, lh, rh):
        if hasattr(lh, 'is_MatAdd') and lh.is_MatAdd or hasattr(rh, 'is_MatAdd') and rh.is_MatAdd:
            args = []
            if hasattr(lh, 'is_MatAdd') and lh.is_MatAdd:
                args += list(lh.args)
            else:
                args += [lh]
            if hasattr(rh, 'is_MatAdd') and rh.is_MatAdd:
                args = args + list(rh.args)
            else:
                args += [rh]
            return sympy.MatAdd(*[arg.doit() for arg in args], evaluate=False)
        else:
            return sympy.MatAdd(lh.doit(), rh.doit(), evaluate=False)


    def mul_flat(self, lh, rh):
        if hasattr(lh, 'is_Mul') and lh.is_Mul or hasattr(rh, 'is_Mul') and rh.is_Mul:
            args = []
            if hasattr(lh, 'is_Mul') and lh.is_Mul:
                args += list(lh.args)
            else:
                args += [lh]
            if hasattr(rh, 'is_Mul') and rh.is_Mul:
                args = args + list(rh.args)
            else:
                args += [rh]
            return sympy.Mul(*args, evaluate=False)
        else:
            return sympy.Mul(lh, rh, evaluate=False)


    def mat_mul_flat(self, lh, rh):
        if hasattr(lh, 'is_MatMul') and lh.is_MatMul or hasattr(rh, 'is_MatMul') and rh.is_MatMul:
            args = []
            if hasattr(lh, 'is_MatMul') and lh.is_MatMul:
                args += list(lh.args)
            else:
                args += [lh]
            if hasattr(rh, 'is_MatMul') and rh.is_MatMul:
                args = args + list(rh.args)
            else:
                args += [rh]
            return sympy.MatMul(*[arg.doit() for arg in args], evaluate=False)
        else:
            if hasattr(lh, 'doit') and hasattr(rh, 'doit'):
                return sympy.MatMul(lh.doit(), rh.doit(), evaluate=False)
            elif hasattr(lh, 'doit') and not hasattr(rh, 'doit'):
                return sympy.MatMul(lh.doit(), rh, evaluate=False)
            elif not hasattr(lh, 'doit') and hasattr(rh, 'doit'):
                return sympy.MatMul(lh, rh.doit(), evaluate=False)
            else:
                return sympy.MatMul(lh, rh, evaluate=False)


    def convert_add(self, add):
        if add.ADD():
            lh = self.convert_add(add.additive(0))
            rh = self.convert_add(add.additive(1))

            if lh.is_Matrix or rh.is_Matrix:
                return self.mat_add_flat(lh, rh)
            else:
                return self.add_flat(lh, rh)
        elif add.SUB():
            lh = self.convert_add(add.additive(0))
            rh = self.convert_add(add.additive(1))

            if lh.is_Matrix or rh.is_Matrix:
                return self.mat_add_flat(lh, self.mat_mul_flat(-1, rh))
            else:
                # If we want to force ordering for variables this should be:
                # return Sub(lh, rh, evaluate=False)
                if not rh.is_Matrix and rh.func.is_Number:
                    rh = -rh
                else:
                    rh = self.mul_flat(-1, rh)
                return self.add_flat(lh, rh)
        else:
            return self.convert_mp(add.mp())


    def convert_mp(self, mp):
        if hasattr(mp, 'mp'):
            mp_left = mp.mp(0)
            mp_right = mp.mp(1)
        else:
            mp_left = mp.mp_nofunc(0)
            mp_right = mp.mp_nofunc(1)

        if mp.MUL() or mp.CMD_TIMES() or mp.CMD_CDOT():
            lh = self.convert_mp(mp_left)
            rh = self.convert_mp(mp_right)

            if lh.is_Matrix or rh.is_Matrix:
                return self.mat_mul_flat(lh, rh)
            else:
                return self.mul_flat(lh, rh)
        elif mp.DIV() or mp.CMD_DIV() or mp.COLON():
            lh = self.convert_mp(mp_left)
            rh = self.convert_mp(mp_right)
            if lh.is_Matrix or rh.is_Matrix:
                return sympy.MatMul(lh, sympy.Pow(rh, -1, evaluate=False), evaluate=False)
            else:
                return sympy.Mul(lh, sympy.Pow(rh, -1, evaluate=False), evaluate=False)
        elif mp.CMD_MOD():
            lh = self.convert_mp(mp_left)
            rh = self.convert_mp(mp_right)
            if rh.is_Matrix:
                raise Exception("Cannot perform modulo operation with a matrix as an operand")
            else:
                return sympy.Mod(lh, rh, evaluate=False)
        else:
            if hasattr(mp, 'unary'):
                return self.convert_unary(mp.unary())
            else:
                return self.convert_unary(mp.unary_nofunc())


    def convert_unary(self, unary):
        if hasattr(unary, 'unary'):
            nested_unary = unary.unary()
        else:
            nested_unary = unary.unary_nofunc()
        if hasattr(unary, 'postfix_nofunc'):
            first = unary.postfix()
            tail = unary.postfix_nofunc()
            postfix = [first] + tail
        else:
            postfix = unary.postfix()

        if unary.ADD():
            return self.convert_unary(nested_unary)
        elif unary.SUB():
            tmp_convert_nested_unary = self.convert_unary(nested_unary)
            if tmp_convert_nested_unary.is_Matrix:
                return self.mat_mul_flat(-1, tmp_convert_nested_unary)
            else:
                if tmp_convert_nested_unary.func.is_Number:
                    return -tmp_convert_nested_unary
                else:
                    return self.mul_flat(-1, tmp_convert_nested_unary)
        elif postfix:
            return self.convert_postfix_list(postfix)


    def convert_postfix_list(self, arr, i=0):
        if i >= len(arr):
            raise Exception("Index out of bounds")

        res = self.convert_postfix(arr[i])

        if isinstance(res, _DerivativeOperator):
            if i == len(arr) - 1:
                raise Exception("Expected expression for derivative")
            expr = self.convert_postfix_list(arr, i + 1)
            return sympy.Derivative(expr, *res.variables)

        if isinstance(res, sympy.Expr) or isinstance(res, sympy.Matrix) or res is sympy.S.EmptySet:
            if i == len(arr) - 1:
                return res  # nothing to multiply by
            else:
                # multiply by next
                rh = self.convert_postfix_list(arr, i + 1)

                if res.is_Matrix or rh.is_Matrix:
                    return self.mat_mul_flat(res, rh)
                else:
                    return self.mul_flat(res, rh)
        elif isinstance(res, tuple) or isinstance(res, list) or isinstance(res, dict):
            return res
        else:
            raise TypeError(f"Unexpected postfix result: {type(res).__name__}")


    def do_subs(self, expr, at):
        if at.expr():
            at_expr = self.convert_expr(at.expr())
            syms = at_expr.atoms(sympy.Symbol)
            if len(syms) == 0:
                return expr
            elif len(syms) > 0:
                sym = next(iter(syms))
                return expr.subs(sym, at_expr)
        elif at.equality():
            lh = self.convert_expr(at.equality().expr(0))
            rh = self.convert_expr(at.equality().expr(1))
            return expr.subs(lh, rh)


    def convert_postfix(self, postfix):
        if hasattr(postfix, 'exp'):
            exp_nested = postfix.exp()
        else:
            exp_nested = postfix.exp_nofunc()

        exp = self.convert_exp(exp_nested)
        for op in postfix.postfix_op():
            if op.BANG():
                if isinstance(exp, _DerivativeOperator):
                    raise Exception("Cannot apply postfix to derivative")
                exp = sympy.factorial(exp, evaluate=False)
            elif op.eval_at():
                ev = op.eval_at()
                at_b = None
                at_a = None
                if ev.eval_at_sup():
                    at_b = self.do_subs(exp, ev.eval_at_sup())
                if ev.eval_at_sub():
                    at_a = self.do_subs(exp, ev.eval_at_sub())
                if at_b is not None and at_a is not None:
                    exp = self.add_flat(at_b, self.mul_flat(at_a, -1))
                elif at_b is not None:
                    exp = at_b
                elif at_a is not None:
                    exp = at_a
            elif op.transpose():
                try:
                    exp = exp.T
                except:
                    try:
                        exp = sympy.transpose(exp)
                    except:
                        pass
                    pass

        return exp


    def convert_exp(self, exp):
        if hasattr(exp, 'exp'):
            exp_nested = exp.exp()
        else:
            exp_nested = exp.exp_nofunc()

        if exp_nested:
            base = self.convert_exp(exp_nested)
            if isinstance(base, _DerivativeOperator):
                raise Exception("Cannot raise derivative to power")
            if exp.atom():
                exponent = self.convert_atom(exp.atom())
            elif exp.expr():
                exponent = self.convert_expr(exp.expr())
            if not self.state.legacy and getattr(base, "is_Matrix", False):
                return sympy.MatPow(base, exponent, evaluate=False)
            return sympy.Pow(base, exponent, evaluate=False)
        else:
            if hasattr(exp, 'comp'):
                return self.convert_comp(exp.comp())
            else:
                return self.convert_comp(exp.comp_nofunc())


    def convert_comp(self, comp):
        if comp.group():
            return self.convert_expr(comp.group().expr())
        elif comp.norm_group():
            return self.convert_expr(comp.norm_group().expr()).norm()
        elif comp.abs_group():
            return sympy.Abs(self.convert_expr(comp.abs_group().expr()), evaluate=False)
        elif comp.floor_group():
            return self.handle_floor(self.convert_expr(comp.floor_group().expr()))
        elif comp.ceil_group():
            return self.handle_ceil(self.convert_expr(comp.ceil_group().expr()))
        elif comp.atom():
            return self.convert_atom(comp.atom())
        elif comp.frac():
            return self.convert_frac(comp.frac())
        elif comp.binom():
            return self.convert_binom(comp.binom())
        elif comp.matrix():
            return self.convert_matrix(comp.matrix())
        elif comp.det():
            # Use the active calculator definitions
            return self.convert_matrix(comp.det()).subs(self.state.variances).det()
        elif comp.func():
            return self.convert_func(comp.func())


    def convert_atom(self, atom):
        if atom.atom_expr():
            atom_expr = atom.atom_expr()

            # find the atom's text
            atom_text = ''
            if atom_expr.LETTER_NO_E():
                atom_text = atom_expr.LETTER_NO_E().getText()
                if atom_text == "I":
                    return sympy.I
            elif atom_expr.GREEK_CMD():
                atom_text = atom_expr.GREEK_CMD().getText()[1:].strip()
            elif atom_expr.OTHER_SYMBOL_CMD():
                atom_text = atom_expr.OTHER_SYMBOL_CMD().getText().strip()
                if atom_text in (r'\emptyset', r'\varnothing'):
                    return sympy.S.EmptySet
            elif atom_expr.accent():
                atom_accent = atom_expr.accent()
                # get name for accent
                name = atom_accent.start.text
                # name = atom_accent.start.text[1:]
                # exception: check if bar or overline which are treated both as bar
                # if name in ["bar", "overline"]:
                #     name = "bar"
                # if name in ["vec", "overrightarrow"]:
                #     name = "vec"
                # if name in ["tilde", "widetilde"]:
                #     name = "tilde"
                # get the base (variable)
                base = atom_accent.base.getText()
                # set string to base+name
                atom_text = name + '{' + base + '}'

            # find atom's subscript, if any
            subscript_text = ''
            if atom_expr.subexpr():
                subexpr = atom_expr.subexpr()
                subscript = None
                if subexpr.expr():  # subscript is expr
                    subscript = subexpr.expr().getText().strip()
                elif subexpr.atom():  # subscript is atom
                    subscript = subexpr.atom().getText().strip()
                elif subexpr.args():  # subscript is args
                    subscript = subexpr.args().getText().strip()
                subscript_inner_text = StrPrinter().doprint(subscript)
                if len(subscript_inner_text) > 1:
                    subscript_text = '_{' + subscript_inner_text + '}'
                else:
                    subscript_text = '_' + subscript_inner_text

            # construct the symbol using the text and optional subscript
            atom_symbol = self.state.symbol(atom_text + subscript_text)
            # for matrix symbol
            matrix_symbol = None
            if atom_text + subscript_text in self.state.var:
                try:
                    rh = self.state.var[atom_text + subscript_text]
                    shape = sympy.shape(rh)
                    matrix_symbol = sympy.MatrixSymbol(atom_text + subscript_text, shape[0], shape[1])
                    self.state.variances[matrix_symbol] = self.state.variances[atom_symbol]
                except:
                    pass

            # find the atom's superscript, and return as a Pow if found
            if atom_expr.supexpr():
                supexpr = atom_expr.supexpr()
                func_pow = None
                if supexpr.expr():
                    func_pow = self.convert_expr(supexpr.expr())
                else:
                    func_pow = self.convert_atom(supexpr.atom())
                if matrix_symbol is not None and not self.state.legacy:
                    return sympy.MatPow(matrix_symbol, func_pow, evaluate=False)
                return sympy.Pow(atom_symbol, func_pow, evaluate=False)

            return atom_symbol if not matrix_symbol else matrix_symbol
        elif atom.SYMBOL():
            s = atom.SYMBOL().getText().replace("\\$", "").replace("\\%", "")
            if s == "\\infty":
                return sympy.oo
            elif s == '\\pi':
                return sympy.pi
            elif s == '\\emptyset':
                return sympy.S.EmptySet
            elif s in (r'\imaginaryI', r'\imaginaryJ'):
                return sympy.I
            else:
                raise Exception("Unrecognized symbol")
        elif atom.NUMBER():
            s = atom.NUMBER().getText().replace(",", "")
            try:
                sr = sympy.Rational(s)
                return sr
            except (TypeError, ValueError):
                return sympy.Number(s)
        elif atom.E_NOTATION():
            text = atom.E_NOTATION().getText()
            if r"\variable" in text:
                # The exponent separator is outside the placeholder braces.
                # Names containing E or commas retain their exact identity.
                depth = 0
                for index, char in enumerate(text):
                    if char == "{":
                        depth += 1
                    elif char == "}":
                        depth -= 1
                    elif char == "E" and depth == 0:
                        base = self._parse_latex(text[:index])
                        exponent = self._parse_latex(text[index + 1:])
                        return sympy.Mul(base, sympy.Pow(10, exponent, evaluate=False), evaluate=False)
                raise ValueError("Expected scientific notation exponent")
            s = text.replace(",", "")
            try:
                sr = sympy.Rational(s)
                return sr
            except (TypeError, ValueError):
                return sympy.Number(s)
        elif atom.POLAR_DEGREES():
            text = atom.POLAR_DEGREES().getText()
            angle = self._parse_latex(text[len(r"\angle"):-len(r"\degree")].strip())
            return sympy.exp(sympy.Mul(sympy.I, sympy.pi, angle, sympy.Rational(1, 180), evaluate=False), evaluate=False)
        elif atom.DIFFERENTIAL():
            vari = self.get_differential_var(atom.DIFFERENTIAL())
            return self.state.symbol('d' + vari.name)
        elif atom.mathit():
            text = self.rule2text(atom.mathit().mathit_text())
            return self.state.symbol(text)
        elif atom.VARIABLE():
            text = atom.VARIABLE().getText()
            is_percent = text.endswith("\\%")
            trim_amount = 3 if is_percent else 1
            name = text[10:]
            name = name[0:len(name) - trim_amount]

            # add hash to distinguish from regular symbols
            hash = hashlib.md5(name.encode()).hexdigest()
            symbol_name = name + hash

            # replace the variable for already known variable values
            if name in self.variable_values:
                symbol = coerce_placeholder(self.variable_values[name])
            else:
                symbol = self.state.symbol(symbol_name)

            if is_percent:
                return sympy.Mul(symbol, sympy.Pow(100, -1, evaluate=False), evaluate=False)

            # return the symbol
            return symbol

        elif atom.PERCENT_NUMBER():
            text = atom.PERCENT_NUMBER().getText().replace("\\%", "").replace(",", "")
            try:
                number = sympy.Rational(text)
            except (TypeError, ValueError):
                number = sympy.Number(text)
            percent = sympy.Rational(number, 100)
            return percent


    def rule2text(self, ctx):
        stream = ctx.start.getInputStream()
        # starting index of starting token
        startIdx = ctx.start.start
        # stopping index of stopping token
        stopIdx = ctx.stop.stop

        return stream.getText(startIdx, stopIdx)


    def _strip_outer_parentheses(self, text):
        stripped = text.strip()
        if not (stripped.startswith("(") and stripped.endswith(")")):
            return stripped
        depth = 0
        for i, char in enumerate(stripped):
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
                if depth == 0:
                    return stripped[1:-1].strip() if i == len(stripped) - 1 else stripped
        return stripped


    def _partial_fraction(self, frac):
        """Recognize only order-consistent, explicit partial derivative notation."""
        numerator = _PARTIAL_NUMERATOR.fullmatch(self.rule2text(frac.upper).strip())
        if not numerator:
            return None
        denominator = self._strip_outer_parentheses(self.rule2text(frac.lower))
        if not denominator.startswith(r"\partial"):
            return None
        variables = []
        order = 0
        pos = 0
        while pos < len(denominator):
            match = _PARTIAL_DENOMINATOR.match(denominator, pos)
            if not match:
                raise ValueError("Unsupported partial-derivative denominator")
            # Exclude the power from the source token, but retain its subscript.
            token = match.group(0).split(r"\partial", 1)[1].split("^", 1)[0].strip()
            variable = self._parse_latex(token)
            if not isinstance(variable, sympy.Symbol):
                raise ValueError("Expected a symbol in the partial derivative")
            degree = int(match.group(2) or match.group(3) or "1")
            order += degree
            if order > 100:
                raise ValueError("Partial derivative order exceeds 100")
            variables.append((variable, degree))
            pos = match.end()
            while pos < len(denominator) and denominator[pos].isspace():
                pos += 1
        numerator_order = int(numerator.group(1) or numerator.group(2) or "1")
        if numerator_order != order:
            raise ValueError("Partial derivative numerator and denominator orders differ")
        body = numerator.group(3).strip()
        if body:
            expression = self._parse_latex(body)
            return sympy.Derivative(expression, *variables)
        return _DerivativeOperator(*variables)


    def convert_frac(self, frac):
        partial = self._partial_fraction(frac)
        if partial is not None:
            return partial
        diff_op = False
        partial_op = False
        lower_itv = frac.lower.getSourceInterval()
        lower_itv_len = lower_itv[1] - lower_itv[0] + 1
        if (frac.lower.start == frac.lower.stop and
                frac.lower.start.type == PSLexer.DIFFERENTIAL):
            wrt = self.get_differential_var_str(frac.lower.start.text)
            diff_op = True
        elif (lower_itv_len == 2 and
              frac.lower.start.type == PSLexer.SYMBOL and
              frac.lower.start.text == '\\partial' and
              (frac.lower.stop.type == PSLexer.LETTER_NO_E or frac.lower.stop.type == PSLexer.SYMBOL)):
            partial_op = True
            wrt = frac.lower.stop.text
            if frac.lower.stop.type == PSLexer.SYMBOL:
                wrt = wrt[1:]

        if diff_op or partial_op:
            wrt = self.state.symbol(wrt)
            if (diff_op and frac.upper.start == frac.upper.stop and
                frac.upper.start.type == PSLexer.LETTER_NO_E and
                    frac.upper.start.text == 'd'):
                return _DerivativeOperator(wrt)
            elif (partial_op and frac.upper.start == frac.upper.stop and
                  frac.upper.start.type == PSLexer.SYMBOL and
                  frac.upper.start.text == '\\partial'):
                return _DerivativeOperator(wrt)
            upper_text = self.rule2text(frac.upper)

            expr_top = None
            if diff_op and upper_text.startswith('d'):
                expr_top = self._parse_latex(upper_text[1:])
            elif partial_op and frac.upper.start.text == '\\partial':
                expr_top = self._parse_latex(upper_text[len('\\partial'):])
            if expr_top:
                return sympy.Derivative(expr_top, wrt)

        expr_top = self.convert_expr(frac.upper)
        expr_bot = self.convert_expr(frac.lower)
        if expr_top.is_Matrix or expr_bot.is_Matrix:
            inverse = (sympy.MatPow(expr_bot, -1, evaluate=False)
                       if expr_bot.is_Matrix and not self.state.legacy
                       else sympy.Pow(expr_bot, -1, evaluate=False))
            return sympy.MatMul(expr_top, inverse, evaluate=False)
        else:
            return sympy.Mul(expr_top, sympy.Pow(expr_bot, -1, evaluate=False), evaluate=False)


    def convert_binom(self, binom):
        expr_top = self.convert_expr(binom.upper)
        expr_bot = self.convert_expr(binom.lower)
        return sympy.binomial(expr_top, expr_bot)


    def _convert_argument_list(self, ctx):
        # Commas inside grouped numeric literals have historically been argument
        # separators in function calls (e.g. gcd(830,450)); retain that contract,
        # but do not split nested calls, matrices or braced subscripts.
        return [self._parse_latex(arg) for arg in split_function_arguments(self.rule2text(ctx))]


    def convert_func(self, func):
        if func.func_normal_single_arg():
            if func.L_PAREN():  # function called with parenthesis
                arg = self.convert_func_arg(func.func_single_arg())
            else:
                arg = self.convert_func_arg(func.func_single_arg_noparens())

            name = func.func_normal_single_arg().start.text[1:]

            # Explicit complex operators do not reserve bare variable names.
            if name.startswith("operatorname{"):
                operator_name = name[len("operatorname{"):-1]
                operator = {"re": sympy.re, "im": sympy.im, "arg": sympy.arg,
                            "conj": sympy.conjugate, "conjugate": sympy.conjugate,
                            "abs": sympy.Abs}[operator_name]
                expr = operator(arg, evaluate=False)
            # change arc<trig> -> a<trig>
            elif name in ["arcsin", "arccos", "arctan", "arccsc", "arcsec",
                        "arccot"]:
                name = "a" + name[3:]
                expr = getattr(sympy.functions, name)(arg, evaluate=False)
            elif name in ["arsinh", "arcosh", "artanh"]:
                name = "a" + name[2:]
                expr = getattr(sympy.functions, name)(arg, evaluate=False)
            elif name in ["arcsinh", "arccosh", "arctanh"]:
                name = "a" + name[3:]
                expr = getattr(sympy.functions, name)(arg, evaluate=False)
            elif name == "operatorname":
                operatorname = func.func_normal_single_arg().func_operator_name.getText()

                if operatorname in ["arsinh", "arcosh", "artanh"]:
                    operatorname = "a" + operatorname[2:]
                    expr = getattr(sympy.functions, operatorname)(arg, evaluate=False)
                elif operatorname in ["arcsinh", "arccosh", "arctanh"]:
                    operatorname = "a" + operatorname[3:]
                    expr = getattr(sympy.functions, operatorname)(arg, evaluate=False)
                elif operatorname == "floor":
                    expr = self.handle_floor(arg)
                elif operatorname == "ceil":
                    expr = self.handle_ceil(arg)
                elif operatorname == 'eye':
                    expr = sympy.eye(arg)
                elif operatorname == 'rank':
                    expr = sympy.Integer(arg.rank())
                elif operatorname in ['trace', 'tr']:
                    expr = arg.trace()
                elif operatorname == 'rref':
                    expr = arg.rref()[0]
                elif operatorname == 'nullspace':
                    expr = arg.nullspace()
                elif operatorname == 'norm':
                    expr = arg.norm()
                elif operatorname == 'cols':
                    expr = [arg.col(i) for i in range(arg.cols)]
                elif operatorname == 'rows':
                    expr = [arg.row(i) for i in range(arg.rows)]
                elif operatorname in ['eig', 'eigen', 'diagonalize']:
                    expr = arg.diagonalize()
                elif operatorname in ['eigenvals', 'eigenvalues']:
                    expr = arg.eigenvals()
                elif operatorname in ['eigenvects', 'eigenvectors']:
                    expr = arg.eigenvects()
                elif operatorname in ['svd', 'SVD']:
                    expr = arg.singular_value_decomposition()
            elif name in ["log", "ln"]:
                if func.subexpr():
                    if func.subexpr().atom():
                        base = self.convert_atom(func.subexpr().atom())
                    else:
                        base = self.convert_expr(func.subexpr().expr())
                elif name == "log":
                    base = 10
                elif name == "ln":
                    base = sympy.E
                expr = sympy.log(arg, base, evaluate=False)
            elif name in ["exp", "exponentialE"]:
                expr = sympy.exp(arg)
            elif name == "floor":
                expr = self.handle_floor(arg)
            elif name == "ceil":
                expr = self.handle_ceil(arg)
            elif name == 'det':
                expr = arg.det()

            func_pow = None
            should_pow = True
            if func.supexpr():
                if func.supexpr().expr():
                    func_pow = self.convert_expr(func.supexpr().expr())
                else:
                    func_pow = self.convert_atom(func.supexpr().atom())

            if name in ["sin", "cos", "tan", "csc", "sec", "cot", "sinh", "cosh", "tanh"]:
                if func_pow == -1:
                    name = "a" + name
                    should_pow = False
                expr = getattr(sympy.functions, name)(arg, evaluate=False)

            if func_pow and should_pow:
                expr = sympy.Pow(expr, func_pow, evaluate=False)

            return expr

        elif func.func_normal_multi_arg():
            if func.func_multi_arg():
                args = self._convert_argument_list(func.func_multi_arg())
            else:
                args = [self.convert_mp(func.func_multi_arg_noparens().mp_nofunc())]
            name = func.func_normal_multi_arg().start.text[1:]

            if name == "operatorname":
                operatorname = func.func_normal_multi_arg().func_operator_name.getText()
                if operatorname in ["gcd", "lcm"]:
                    expr = self.handle_gcd_lcm(operatorname, args)
                elif operatorname == 'zeros':
                    expr = sympy.zeros(*args)
                elif operatorname == 'ones':
                    expr = sympy.ones(*args)
                elif operatorname == 'diag':
                    expr = sympy.diag(*args)
                elif operatorname == 'hstack':
                    expr = sympy.Matrix.hstack(*args)
                elif operatorname == 'vstack':
                    expr = sympy.Matrix.vstack(*args)
                elif operatorname in ['orth', 'ortho', 'orthogonal', 'orthogonalize']:
                    if len(args) == 1:
                        arg = args[0]
                        expr = sympy.matrices.GramSchmidt([arg.col(i) for i in range(arg.cols)], True)
                    else:
                        expr = sympy.matrices.GramSchmidt(args, True)
            elif name in ["gcd", "lcm"]:
                expr = self.handle_gcd_lcm(name, args)
            elif name in ["max", "min"]:
                name = name[0].upper() + name[1:]
                expr = getattr(sympy.functions, name)(*args, evaluate=False)

            func_pow = None
            should_pow = True
            if func.supexpr():
                if func.supexpr().expr():
                    func_pow = self.convert_expr(func.supexpr().expr())
                else:
                    func_pow = self.convert_atom(func.supexpr().atom())

            if func_pow and should_pow:
                expr = sympy.Pow(expr, func_pow, evaluate=False)

            return expr
        elif func.atom_expr_no_supexpr():
            # define a function
            name = func.atom_expr_no_supexpr().getText()
            session = self.state if not self.state.legacy else None
            if session is not None:
                parsed_name = self._parse_latex(name)
                normalized_name = getattr(parsed_name, "name", name)
                f = session.functions.get(normalized_name)
            else:
                f = None
            if f is None:
                f = sympy.Function(name)
            # args
            args = self._convert_argument_list(func.func_common_args())
            # supexpr
            if func.supexpr():
                if func.supexpr().expr():
                    expr = self.convert_expr(func.supexpr().expr())
                else:
                    expr = self.convert_atom(func.supexpr().atom())
                return sympy.Pow(f(*args), expr, evaluate=False)
            else:
                return f(*args)
        elif func.FUNC_INT():
            return self.handle_integral(func)
        elif func.FUNC_SQRT():
            expr = self.convert_expr(func.base)
            if func.root:
                r = self.convert_expr(func.root)
                return sympy.Pow(expr, 1 / r, evaluate=False)
            else:
                return sympy.Pow(expr, sympy.S.Half, evaluate=False)
        elif func.FUNC_SUM():
            return self.handle_sum_or_prod(func, "summation")
        elif func.FUNC_PROD():
            return self.handle_sum_or_prod(func, "product")
        elif func.FUNC_LIM():
            return self.handle_limit(func)
        elif func.EXP_E():
            return self.handle_exp(func)


    def convert_func_arg(self, arg):
        if hasattr(arg, 'expr'):
            return self.convert_expr(arg.expr())
        else:
            return self.convert_mp(arg.mp_nofunc())


    def handle_integral(self, func):
        if func.additive():
            integrand = self.convert_add(func.additive())
        elif func.frac():
            integrand = self.convert_frac(func.frac())
        else:
            integrand = 1

        int_var = None
        if func.DIFFERENTIAL():
            int_var = self.get_differential_var(func.DIFFERENTIAL())
        else:
            for sym in integrand.atoms(sympy.Symbol):
                s = str(sym)
                if len(s) > 1 and s[0] == 'd':
                    if s[1] == '\\':
                        int_var = self.state.symbol(s[2:])
                    else:
                        int_var = self.state.symbol(s[1:])
                    int_sym = sym
            if int_var:
                integrand = integrand.subs(int_sym, 1)
            else:
                # Assume dx by default
                int_var = self.state.symbol('x')

        if func.subexpr():
            if func.subexpr().atom():
                lower = self.convert_atom(func.subexpr().atom())
            else:
                lower = self.convert_expr(func.subexpr().expr())
            if func.supexpr().atom():
                upper = self.convert_atom(func.supexpr().atom())
            else:
                upper = self.convert_expr(func.supexpr().expr())
            return sympy.Integral(integrand, (int_var, lower, upper))
        else:
            return sympy.Integral(integrand, int_var)


    def handle_sum_or_prod(self, func, name):
        val = self.convert_mp(func.mp())
        iter_var = self.convert_expr(func.subeq().equality().expr(0))
        start = self.convert_expr(func.subeq().equality().expr(1))
        if func.supexpr().expr():  # ^{expr}
            end = self.convert_expr(func.supexpr().expr())
        else:  # ^atom
            end = self.convert_atom(func.supexpr().atom())

        if name == "summation":
            return sympy.Sum(val, (iter_var, start, end))
        elif name == "product":
            return sympy.Product(val, (iter_var, start, end))


    def handle_limit(self, func):
        sub = func.limit_sub()
        if sub.LETTER_NO_E():
            vari = self.state.symbol(sub.LETTER_NO_E().getText())
        elif sub.GREEK_CMD():
            vari = self.state.symbol(sub.GREEK_CMD().getText()[1:].strip())
        elif sub.OTHER_SYMBOL_CMD():
            vari = self.state.symbol(sub.OTHER_SYMBOL_CMD().getText().strip())
        else:
            vari = self.state.symbol('x')
        if sub.SUB():
            direction = "-"
        else:
            direction = "+"
        approaching = self.convert_expr(sub.expr())
        content = self.convert_mp(func.mp())

        return sympy.Limit(content, vari, approaching, direction)


    def handle_exp(self, func):
        if func.supexpr():
            if func.supexpr().expr():  # ^{expr}
                exp_arg = self.convert_expr(func.supexpr().expr())
            else:  # ^atom
                exp_arg = self.convert_atom(func.supexpr().atom())
        else:
            exp_arg = 1
        return sympy.exp(exp_arg)


    def handle_gcd_lcm(self, f, args):
        """
        Return the result of gcd() or lcm(), as UnevaluatedExpr

        f: str - name of function ("gcd" or "lcm")
        args: List[Expr] - list of function arguments
        """

        args = tuple(map(sympy.nsimplify, args))

        # gcd() and lcm() don't support evaluate=False
        return sympy.UnevaluatedExpr(getattr(sympy, f)(args))


    def handle_floor(self, expr):
        """
        Apply floor() then return the floored expression.

        expr: Expr - sympy expression as an argument to floor()
        """
        return sympy.functions.floor(expr, evaluate=False)


    def handle_ceil(self, expr):
        """
        Apply ceil() then return the ceil-ed expression.

        expr: Expr - sympy expression as an argument to ceil()
        """
        return sympy.functions.ceiling(expr, evaluate=False)


    def get_differential_var(self, d):
        text = self.get_differential_var_str(d.getText())
        return self.state.symbol(text)


    def get_differential_var_str(self, text):
        token = text[1:].strip()
        if "_" in token:
            symbol = self._parse_latex(token)
            if not isinstance(symbol, sympy.Symbol):
                raise ValueError("Expected a symbol as a differential variable")
            return symbol.name
        return token[1:] if token.startswith("\\") else token
