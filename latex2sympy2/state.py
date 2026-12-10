"""Explicit instance-owned mathematical state used by the converter."""
from dataclasses import dataclass, field
from copy import deepcopy

import sympy


def initial_definitions():
    definitions = {sympy.Symbol(name): sympy.I for name in ("i", "j")}
    named = {name: sympy.I for name in ("i", "j")}
    for size in range(1, 10):
        name = r"\bm{I}_" + str(size)
        value = sympy.Identity(size).as_mutable()
        definitions[sympy.Symbol(name, real=False)] = value
        definitions[sympy.MatrixSymbol(name, size, size)] = value
        named[name] = value
    return definitions, named


@dataclass
class CalculatorState:
    is_real: object = None
    variances: dict = field(default_factory=dict)
    var: dict = field(default_factory=dict)
    assumptions: dict = field(default_factory=dict)
    functions: dict = field(default_factory=dict)
    function_spellings: dict = field(default_factory=dict)
    legacy: bool = False

    @classmethod
    def with_defaults(cls, real=None):
        definitions, named = initial_definitions()
        return cls(is_real=real, variances=definitions, var=named)

    def copy(self):
        return deepcopy(self)

    def symbol(self, name):
        assumptions = {"real": self.is_real}
        explicit = self.assumptions.get(name, {})
        if explicit and sympy.Symbol(name, **explicit).is_real is not None:
            assumptions.pop("real", None)
        assumptions.update(explicit)
        return sympy.Symbol(name, **assumptions)

    def store_definition(self, symbol, value):
        if self.legacy:
            self.variances[symbol] = value
            self.var[str(symbol)] = value
            return
        name = symbol.name
        for key in list(self.variances):
            if getattr(key, "name", None) == name:
                del self.variances[key]
        value = deepcopy(value)
        self.variances[self.symbol(name)] = value
        if getattr(value, "is_Matrix", False):
            self.variances[sympy.MatrixSymbol(name, *value.shape)] = value
        self.var[name] = value
