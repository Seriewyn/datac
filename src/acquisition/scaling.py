"""Parse and evaluate the mathematical subset used by custom sensor scaling."""

import ast
import math
import operator
from typing import Callable

from localization import tr


DEFAULT_SCALING = """def scaling(x):
    a = 0
    b = 0
    c = 0
    return a + b*x + c*x**2
"""

BINARY_OPERATORS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.Mod: operator.mod, ast.Pow: math.pow,
}
UNARY_OPERATORS = {ast.UAdd: operator.pos, ast.USub: operator.neg}
FUNCTIONS = {
    "abs": abs, "sqrt": math.sqrt, "exp": math.exp, "log": math.log,
    "log10": math.log10, "sin": math.sin, "cos": math.cos, "tan": math.tan,
}
CONSTANTS = {"pi": math.pi, "e": math.e}


def parse_scaling(source: str) -> tuple[str, Callable[[float], float]]:
    """Return the displayed expression and a callable for the validated formula."""
    if len(source) > 4000:
        raise ValueError(tr("The formula is too long."))
    try:
        tree = ast.parse(source.strip())
    except (SyntaxError, RecursionError) as exc:
        raise ValueError(tr("Enter a valid scaling function.")) from exc

    invalid_function = tr("Use def scaling(x): with optional assignments followed by one return.")
    if len(tree.body) != 1 or not isinstance(tree.body[0], ast.FunctionDef):
        raise ValueError(invalid_function)
    function = tree.body[0]
    args = function.args
    if (function.name != "scaling" or function.decorator_list or function.returns
            or args.posonlyargs or args.kwonlyargs or args.vararg or args.kwarg or args.defaults
            or [arg.arg for arg in args.args] not in ([], ["x"])
            or any(arg.annotation for arg in args.args)
            or not isinstance(function.body[-1], ast.Return)
            or function.body[-1].value is None):
        raise ValueError(invalid_function)
    if sum(1 for _ in ast.walk(tree)) > 250:
        raise ValueError(tr("The formula is too long."))

    names = {"x", *CONSTANTS}

    def compile_expression(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            try:
                value = float(node.value)
            except OverflowError as exc:
                raise ValueError(tr("Use finite numeric constants.")) from exc
            if not math.isfinite(value):
                raise ValueError(tr("Use finite numeric constants."))
            return lambda values: value
        if isinstance(node, ast.Name) and node.id in names:
            return lambda values: values[node.id]
        if isinstance(node, ast.BinOp) and type(node.op) in BINARY_OPERATORS:
            operation = BINARY_OPERATORS[type(node.op)]
            left = compile_expression(node.left)
            right = compile_expression(node.right)
            return lambda values: operation(left(values), right(values))
        if isinstance(node, ast.UnaryOp) and type(node.op) in UNARY_OPERATORS:
            operation = UNARY_OPERATORS[type(node.op)]
            operand = compile_expression(node.operand)
            return lambda values: operation(operand(values))
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id in FUNCTIONS and len(node.args) == 1 and not node.keywords):
            call = FUNCTIONS[node.func.id]
            argument = compile_expression(node.args[0])
            return lambda values: call(argument(values))
        raise ValueError(tr("Use only numbers, defined variables and supported math operations."))

    assignments = []
    for statement in function.body[:-1]:
        if (not isinstance(statement, ast.Assign) or len(statement.targets) != 1
                or not isinstance(statement.targets[0], ast.Name)):
            raise ValueError(invalid_function)
        name = statement.targets[0].id
        if name in {"x", *CONSTANTS, *FUNCTIONS}:
            raise ValueError(tr("Cannot assign to {name}.", name=name))
        assignments.append((name, compile_expression(statement.value)))
        names.add(name)

    result = function.body[-1].value
    evaluate_result = compile_expression(result)

    def evaluate(x: float) -> float:
        values = {**CONSTANTS, "x": x}
        for name, expression in assignments:
            values[name] = expression(values)
        value = evaluate_result(values)
        if not math.isfinite(value):
            raise ValueError(tr("The formula returned a non-finite value."))
        return value

    return ast.unparse(result), evaluate
