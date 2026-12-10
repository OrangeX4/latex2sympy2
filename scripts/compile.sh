#!/bin/sh
set -eu

root="$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)"
cd "$root"
"${JAVA:-java}" -jar antlr-4.11.1-complete.jar PS.g4 -o latex2sympy2/gen
