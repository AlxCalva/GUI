"""Evaluador seguro de expresiones numéricas para las ganancias (p. ej. g'1*g2/g'2). Sin Qt.
Admite números, + − * / ** (o ^), paréntesis, pi, e y los parámetros del proyecto."""
import ast
import math
import operator

_BIN = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
        ast.Div: operator.truediv, ast.Pow: operator.pow}
_UNARY = {ast.UAdd: operator.pos, ast.USub: operator.neg}
CONSTANTS = {"pi": math.pi, "e": math.e}


class ExprError(ValueError):
    """Expresión o parámetro no válido (el mensaje se muestra al usuario)."""


def normalize(text: str) -> str:
    """El apóstrofo de g'1 pasa a _p (g_p1) para que sea un identificador válido."""
    return text.strip().replace("'", "_p").replace("\u2019", "_p").replace("\u00b7", "*").replace("^", "**")


def is_valid_name(name: str) -> bool:
    norm = normalize(name)
    return norm.isidentifier() and norm not in CONSTANTS


def evaluate_expr(text: str, variables: dict) -> float:
    source = normalize(text)
    if not source:
        raise ExprError("La expresión está vacía.")
    names = dict(CONSTANTS)
    names.update({normalize(k): float(v) for k, v in variables.items()})
    try:
        tree = ast.parse(source, mode="eval")
    except SyntaxError:
        raise ExprError(f"Expresión no válida: «{text}».")

    def ev(node) -> float:
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return float(node.value)
        if isinstance(node, ast.Name):
            if node.id not in names:
                raise ExprError(f"Parámetro desconocido «{node.id.replace('_p', chr(39))}». "
                                f"Defínelo en Analysis → Parameters.")
            return names[node.id]
        if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY:
            return _UNARY[type(node.op)](ev(node.operand))
        if isinstance(node, ast.BinOp) and type(node.op) in _BIN:
            left, right = ev(node.left), ev(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > 100:
                raise ExprError("Exponente demasiado grande.")
            try:
                return float(_BIN[type(node.op)](left, right))
            except ZeroDivisionError:
                raise ExprError("División entre cero.")
            except (OverflowError, ValueError):
                raise ExprError("Resultado fuera de rango.")
        raise ExprError(f"Expresión no válida: «{text}».")

    return ev(tree)
