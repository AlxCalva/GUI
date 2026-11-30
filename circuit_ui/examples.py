"""Diagramas de ejemplo que se cargan desde Project → Load example."""
from .signal_graph import default_params, default_value


def _block(ident, kind, name, x, y, **params):
    p = default_params(kind)
    if p is not None:
        p.update(params)
    return {"id": ident, "kind": kind, "name": name, "x": float(x), "y": float(y),
            "rotation": 0, "value": default_value(kind), "params": p}


def _arrow(source, target, sign=1, waypoints=()):
    return {"source": source, "target": target, "sign": sign, "waypoints": [(float(x), float(y)) for x, y in waypoints]}


def second_order_discrete_sdm():
    """Modulador sigma-delta de 2.º orden en tiempo discreto con integradores z⁻¹/(1−z⁻¹),
    ganancias g'1·g2/g'2 y g'2, ADC de 1 bit (salida Y) y un DAC que realimenta ambos sumadores."""
    blocks = [
        _block(0, "sin", "Entrada X", 100, 200, amplitude=0.5, frequency=2.0),
        _block(1, "sum", "Suma 1", 200, 200),
        _block(2, "gain", "Multiplicación 1", 300, 200, expr="g'1*g2/g'2"),
        _block(3, "integrator", "Integrador 1", 420, 200),
        _block(4, "sum", "Suma 2", 540, 200),
        _block(5, "gain", "Multiplicación 2", 640, 200, expr="g'2"),
        _block(6, "integrator", "Integrador 2", 760, 200),
        _block(7, "adc", "ADC (Y)", 880, 200, bits=1.0, vref=1.0),
        _block(8, "dac", "DAC 1", 880, 340, bits=1.0, vref=1.0),
    ]
    arrows = [
        _arrow(0, 1), _arrow(1, 2), _arrow(2, 3), _arrow(3, 4), _arrow(4, 5), _arrow(5, 6),
        _arrow(6, 7), _arrow(7, 8),
        _arrow(8, 4, -1, [(540, 340)]),                    # el DAC se resta en el segundo sumador
        _arrow(8, 1, -1, [(880, 400), (200, 400)]),        # y en el primero
    ]
    variables = {"g'1": 0.5, "g'2": 0.5, "g2": 0.5}        # ganancias 0.5 y 0.5 (Boser-Wooley)
    settings = {"fs": 1024.0, "samples": 4096, "bandwidth": 10.0}
    return blocks, arrows, variables, settings


EXAMPLES = (("2nd-order discrete-time \u03a3\u0394 (test setup)", second_order_discrete_sdm),)
