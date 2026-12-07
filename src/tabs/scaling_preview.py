"""Convert a validated scaling expression into a MathText label."""

import ast
from functools import lru_cache
import re


_INFIX = {
    ast.Add: (1, "+"), ast.Sub: (1, "-"),
    ast.Mult: (2, r"\,"), ast.Div: (2, "/"), ast.Mod: (2, r"\,\mathrm{mod}\,"),
}
_SCIENTIFIC = re.compile(r"(.+)[eE]([+-]?\d+)")


@lru_cache(maxsize=256)
def scaling_mathtext(expression, *, max_stacked_depth=None):
    """Render the return expression while preserving the grouping of its operations."""
    def stacked_depth(node):
        if isinstance(node, ast.BinOp):
            left = stacked_depth(node.left)
            right = stacked_depth(node.right)
            if isinstance(node.op, ast.Pow):
                return max(left, 1 + right)
            return max(left, right)
        if isinstance(node, ast.Call) and node.func.id == "exp":
            return 1 + stacked_depth(node.args[0])
        return max((stacked_depth(child) for child in ast.iter_child_nodes(node)), default=0)

    def render(node, minimum=0):
        precedence = 5
        if isinstance(node, ast.BinOp):
            operation = type(node.op)
            if operation is ast.Pow:
                precedence = 4
                label = f"{render(node.left, 5)}^{{{render(node.right)}}}"
            else:
                precedence, symbol = _INFIX[operation]
                if operation is ast.Mult and isinstance(node.right, ast.Constant):
                    symbol = r"\times "
                label = f"{render(node.left, precedence)}{symbol}{render(node.right, precedence + 1)}"
        elif isinstance(node, ast.UnaryOp):
            precedence = 3
            sign = "-" if isinstance(node.op, ast.USub) else "+"
            label = sign + render(node.operand, precedence)
        elif isinstance(node, ast.Call):
            name = node.func.id
            argument = render(node.args[0])
            if name == "sqrt":
                label = rf"\sqrt{{{argument}}}"
            elif name == "abs":
                label = rf"\left|{argument}\right|"
            elif name == "exp":
                precedence = 4
                label = rf"e^{{{argument}}}"
            elif name == "log10":
                label = rf"\log_{{10}}\left({argument}\right)"
            else:
                label = rf"\operatorname{{{name}}}\left({argument}\right)"
        elif isinstance(node, ast.Name):
            name = node.id.replace("_", r"\_")
            label = name if len(node.id) == 1 else rf"\mathrm{{{name}}}"
        else:
            label = str(node.value)
            scientific = _SCIENTIFIC.fullmatch(label)
            if scientific:
                mantissa, exponent = scientific.groups()
                precedence = 2
                label = rf"{mantissa}\times 10^{{{int(exponent)}}}"

        return rf"\left({label}\right)" if precedence < minimum else label

    root = ast.parse(expression, mode="eval").body
    if max_stacked_depth is not None and stacked_depth(root) > max_stacked_depth:
        return None
    return f"${render(root)}$"
