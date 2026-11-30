"""Simulación híbrida: señales de tiempo continuo + reloj de muestreo (Fs). Sin Qt.

Modelo (el mismo de los scripts sigma-delta):
  * El tiempo avanza en pasos finos dt = Ts / M (M subpasos por periodo de muestreo).
  * Fuentes, ganancias, sumas y DAC son «algebraicos»: su salida depende del instante.
  * El integrador continuo tiene estado y se integra con el método elegido (trapezoidal por defecto).
  * Cuantizador, ADC, integrador digital, convolución y FIR se actualizan solo en cada flanco del
    reloj (n·Ts) y mantienen su salida entre flancos (retención NRZ). Los bloques se calculan en
    orden topológico dentro de cada flanco, como en el script (Q[k+1] usa y[k+1] ya integrado).
"""
import math
from dataclasses import dataclass, field
from typing import Optional

import numpy as np

from . import dsp
from .expr import ExprError, evaluate_expr
from .signal_graph import RULES, Edge, Node, check_structure, natural_key

METHODS = {
    "trapezoidal": "Trapezoidal (por defecto)",
    "euler": "Euler hacia adelante",
    "euler_back": "Euler hacia atrás",
    "rk4": "Runge-Kutta de 4.º orden",
}
DEFAULT_METHOD = "trapezoidal"
_WEIGHTS = {"trapezoidal": (0.5, 0.5), "euler": (1.0, 0.0), "euler_back": (0.0, 1.0)}


@dataclass
class SimSettings:
    fs: float = 1024.0                 # frecuencia de muestreo (Hz)
    samples: int = 4096                # periodos de reloj que se simulan
    substeps: int = 20                 # subpasos de integración por periodo (solo con integrador continuo)
    method: str = DEFAULT_METHOD       # método de integración
    window: str = dsp.DEFAULT_WINDOW   # ventana del análisis espectral
    bandwidth: float = 10.0            # ancho de banda de la señal (Hz) para SNR/ENOB
    signal_freq: float = 0.0           # 0 = detectar automáticamente


@dataclass
class SimSeries:
    name: str
    kind: str
    values: np.ndarray
    is_output: bool
    clocked: bool
    one_bit: bool = False


@dataclass
class SimResult:
    settings: SimSettings
    t: np.ndarray = field(default_factory=lambda: np.zeros(0))
    series: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    errors: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    loop_order: int = 0                # nº de integradores continuos (orden del modulador)
    default_signal: int = 0


# --- Fuentes -----------------------------------------------------------------------
def _make_source(node: Node, tgrid: np.ndarray, ts: float, ns: int) -> np.ndarray:
    kind, p = node.kind, node.params
    if kind in ("sin", "cos"):
        fn = np.sin if kind == "sin" else np.cos
        return p["amplitude"] * fn(2 * np.pi * p["frequency"] * tgrid + p["phase"]) + p["offset"]
    if kind == "pulse":
        tt = tgrid - p["delay"]
        started = tt >= -1e-12
        if p["frequency"] > 0 and p["duty"] < 100:
            period = 1.0 / p["frequency"]
            eps = 1e-9 * period
            phase = np.mod(tt + eps, period)
            high = started & (phase < p["duty"] / 100.0 * period + eps)
        else:
            high = started
        return p["offset"] + p["amplitude"] * high
    if kind == "step":
        return p["offset"] + p["amplitude"] * (tgrid >= p["delay"] - 1e-12)
    if kind == "ramp":
        return p["offset"] + p["slope"] * np.maximum(0.0, tgrid - p["delay"])
    if kind == "impulse":     # una muestra de ancho: vale A en [retardo, retardo + Ts)
        return p["amplitude"] * ((tgrid >= p["delay"] - 1e-12) & (tgrid < p["delay"] + ts - 1e-12))
    if kind == "noise":       # ruido gaussiano blanco, constante durante cada periodo Ts
        rng = np.random.default_rng(int(p["seed"]))
        samples = rng.normal(p["offset"], p["amplitude"], ns + 1)
        idx = np.minimum(np.floor(tgrid / ts + 1e-9).astype(int), ns)
        return samples[idx]
    raise ValueError(kind)


def _quantize(x: float, bits: int, vref: float) -> float:
    """2^bits niveles uniformes entre −Vref y +Vref (ambos incluidos); satura; empate => nivel alto."""
    intervals = (1 << bits) - 1
    step = 2.0 * vref / intervals
    k = math.floor((x + vref) / step + 0.5)
    k = 0 if k < 0 else (intervals if k > intervals else k)
    return -vref + k * step


_CONST, _SRC, _GAIN, _SUM, _DAC, _HELD, _STATE = range(7)


def simulate(nodes: dict[int, Node], edges: list[Edge], signs: dict, settings: SimSettings,
             variables: Optional[dict] = None) -> SimResult:
    res = SimResult(settings=settings)
    st = check_structure(nodes, edges)
    res.errors, res.warnings = list(st.errors), list(st.warnings)
    fs, ns = float(settings.fs), int(settings.samples)
    for node in nodes.values():
        if node.kind == "fir" and node.params["cutoff"] >= fs / 2:
            res.errors.append(f"«{node.name}»: la frecuencia de corte debe ser menor que Fs/2 ({fs / 2:g} Hz).")
    gains: dict[int, float] = {}
    for nid, node in nodes.items():
        if node.kind == "gain":
            try:
                gains[nid] = evaluate_expr(node.params["expr"], variables or {})
            except ExprError as error:
                res.errors.append(f"«{node.name}»: {error}")
    if res.errors:
        return res

    order = st.order
    n = len(order)
    pos = {nid: i for i, nid in enumerate(order)}
    kinds = [nodes[nid].kind for nid in order]
    ins = [[(pos[s], signs.get((s, nid), 1)) for s in st.incoming[nid]] for nid in order]
    ct = [i for i, k in enumerate(kinds) if k == "integrator_ct"]
    m = max(1, int(settings.substeps)) if ct else 1
    ts = 1.0 / fs
    dt = ts / m
    tgrid = np.arange(2 * (ns - 1) * m + 1) * (dt / 2.0)     # rejilla de medio paso (para RK4)

    # --- Compilación de los bloques ---
    ops, params = [], [None] * n
    conv_hist, fir_hist, fir_taps = {}, {}, {}
    for i, nid in enumerate(order):
        node, kind = nodes[nid], kinds[i]
        if kind == "circle":
            ops.append((_CONST, float(node.value), None))
        elif RULES[kind].is_source:
            ops.append((_SRC, _make_source(node, tgrid, ts, ns), None))
        elif kind == "gain":
            ops.append((_GAIN, ins[i][0][0], gains[nid]))
        elif kind == "sum":
            ops.append((_SUM, tuple(ins[i]), None))
        elif kind == "dac":
            p = node.params
            ops.append((_DAC, ins[i][0][0], (int(round(p["bits"])), p["vref"], p["gain"], p["offset"])))
        elif kind == "integrator_ct":
            ops.append((_STATE, i, None))
        else:
            ops.append((_HELD, i, None))
            p = node.params
            if kind == "quantizer":
                params[i] = p["level"]
            elif kind == "adc":
                params[i] = (int(round(p["bits"])), p["vref"])
            elif kind == "convolution":
                conv_hist[i] = (np.zeros(ns), np.zeros(ns))
            elif kind == "fir":
                fir_taps[i] = dsp.fir_lowpass(int(round(p["taps"])), p["cutoff"], fs, p["window"])
                fir_hist[i] = np.zeros(ns)

    held, vals, prev_in = [0.0] * n, [0.0] * n, [0.0] * n
    digital_int = [i for i, k in enumerate(kinds) if k == "integrator"]

    def evaluate(h: int, state: list) -> None:
        """Calcula las salidas algebraicas en el instante h (índice de la rejilla de medio paso)."""
        for i, (op, a, b) in enumerate(ops):
            if op == _SUM:
                total = 0.0
                for j, sign in a:
                    total += sign * vals[j]
                vals[i] = total
            elif op == _GAIN:
                vals[i] = b * vals[a]
            elif op == _SRC:
                vals[i] = a[h]
            elif op == _STATE:
                vals[i] = state[a]
            elif op == _HELD:
                vals[i] = held[a]
            elif op == _DAC:
                bits, vref, gain, offset = b
                vals[i] = _quantize(vals[a], bits, vref) * gain + offset
            else:
                vals[i] = a

    def tick(k: int, h: int, state: list) -> None:
        """Flanco de reloj k: actualiza los bloques sincronizados en orden topológico."""
        for i, (op, a, b) in enumerate(ops):
            if op != _HELD:
                if op == _SUM:
                    total = 0.0
                    for j, sign in a:
                        total += sign * vals[j]
                    vals[i] = total
                elif op == _GAIN:
                    vals[i] = b * vals[a]
                elif op == _SRC:
                    vals[i] = a[h]
                elif op == _STATE:
                    vals[i] = state[a]
                elif op == _DAC:
                    bits, vref, gain, offset = b
                    vals[i] = _quantize(vals[a], bits, vref) * gain + offset
                else:
                    vals[i] = a
                continue
            kind = kinds[i]
            if kind == "quantizer":
                held[i] = params[i] if vals[ins[i][0][0]] >= 0 else -params[i]
            elif kind == "adc":
                held[i] = _quantize(vals[ins[i][0][0]], *params[i])
            elif kind == "integrator":                      # y[n] = y[n−1] + x[n−1]
                held[i] = 0.0 if k == 0 else held[i] + prev_in[i]
            elif kind == "convolution":                     # y[n] = Σ x1[j]·x2[n−j]
                x1, x2 = conv_hist[i]
                x1[k], x2[k] = vals[ins[i][0][0]], vals[ins[i][1][0]]
                held[i] = float(np.dot(x1[:k + 1], x2[:k + 1][::-1]))
            elif kind == "fir":                             # y[n] = Σ h[j]·x[n−j]
                xs, taps = fir_hist[i], fir_taps[i]
                xs[k] = vals[ins[i][0][0]]
                used = min(len(taps), k + 1)
                held[i] = float(np.dot(taps[:used], xs[k - used + 1:k + 1][::-1]))
            vals[i] = held[i]
        for i in digital_int:
            prev_in[i] = vals[ins[i][0][0]]

    # --- Orden de integración de los integradores continuos (aguas arriba primero) ---
    ct_src = {i: ins[i][0][0] for i in ct}
    algebraic = {_CONST, _SRC, _GAIN, _SUM, _DAC}

    def upstream(i: int) -> set:
        found, stack, seen = set(), [ct_src[i]], set()
        while stack:
            j = stack.pop()
            if j in seen:
                continue
            seen.add(j)
            if ops[j][0] == _STATE:
                found.add(j)
            elif ops[j][0] in algebraic:
                stack.extend(src for src, _ in ins[j])
        return found

    deps = {i: upstream(i) - {i} for i in ct}
    ct_order: list = []
    while len(ct_order) < len(ct):
        ready = [i for i in ct if i not in ct_order and deps[i] <= set(ct_order)]
        ct_order.append(ready[0] if ready else next(i for i in ct if i not in ct_order))

    w0 = [nodes[order[i]].params["k"] for i in ct_order]
    src_of = [ct_src[i] for i in ct_order]
    method = settings.method if settings.method in METHODS else DEFAULT_METHOD
    state = [0.0] * n

    def advance(k: int, state: list) -> list:
        """Integra desde el flanco k−1 hasta el k con m subpasos."""
        base = 2 * (k - 1) * m
        if method == "rk4":
            def deriv(h: int, x: list) -> list:
                evaluate(h, x)
                return [w0[c] * vals[src_of[c]] for c in range(len(ct_order))]

            def shifted(delta: list, scale: float) -> list:
                moved = state[:]
                for c, i in enumerate(ct_order):
                    moved[i] = state[i] + scale * delta[c]
                return moved

            for s in range(m):
                h0 = base + 2 * s
                k1 = deriv(h0, state)
                k2 = deriv(h0 + 1, shifted(k1, 0.5 * dt))
                k3 = deriv(h0 + 1, shifted(k2, 0.5 * dt))
                k4 = deriv(h0 + 2, shifted(k3, dt))
                new = state[:]
                for c, i in enumerate(ct_order):
                    new[i] = state[i] + dt / 6.0 * (k1[c] + 2 * k2[c] + 2 * k3[c] + k4[c])
                state = new
            return state
        wa, wb = _WEIGHTS[method]
        gains = [dt * w for w in w0]
        for s in range(m):
            h0 = base + 2 * s
            if wa:
                evaluate(h0, state)
                u0 = [vals[j] for j in src_of]
            new = state[:]
            for c, i in enumerate(ct_order):
                u1 = 0.0
                if wb:
                    evaluate(h0 + 2, new)           # con los integradores ya actualizados (Gauss-Seidel)
                    u1 = vals[src_of[c]]
                new[i] = state[i] + gains[c] * ((wa * u0[c] if wa else 0.0) + wb * u1)
            state = new
        return state

    rec = np.zeros((n, ns))
    for k in range(ns):
        if k > 0 and ct:
            state = advance(k, state)
        tick(k, 2 * k * m, state)
        rec[:, k] = vals

    # --- Resultados ---
    res.t = np.arange(ns) * ts
    res.loop_order = len(ct) + len(digital_int)    # nº de integradores (orden estimado del lazo)
    shown = [i for i, nid in enumerate(order) if not (RULES[kinds[i]].is_source and not st.outgoing[nid])]
    shown.sort(key=lambda i: (not RULES[kinds[i]].is_source, natural_key(nodes[order[i]].name)))
    for i in shown:
        nid, kind = order[i], kinds[i]
        node = nodes[nid]
        one_bit = kind == "quantizer" or (kind == "adc" and int(round(node.params["bits"])) == 1)
        res.series.append(SimSeries(
            node.name, kind, rec[i].copy(),
            is_output=not RULES[kind].is_source and not st.outgoing[nid],
            clocked=RULES[kind].clocked, one_bit=one_bit))
    for idx, s in enumerate(res.series):
        if s.kind in ("quantizer", "adc"):
            res.default_signal = idx
            break
    else:
        outputs = [idx for idx, s in enumerate(res.series) if s.is_output]
        res.default_signal = outputs[0] if outputs else len(res.series) - 1

    if ct:
        res.notes.append(f"Integradores continuos: método {METHODS[method]}, {m} subpasos por muestra (dt = Ts/{m}).")
    for nid in sorted(gains, key=lambda i: natural_key(nodes[i].name)):
        res.notes.append(f"{nodes[nid].name}: {nodes[nid].params['expr']} = {gains[nid]:.6g}")
    res.notes.append(f"Fs = {fs:g} Hz, {ns} muestras ({ns / fs:g} s).")
    kinds_used = {s.kind for s in res.series}
    if "integrator" in kinds_used:
        res.notes.append("Integrador digital z⁻¹/(1−z⁻¹): y[n] = y[n−1] + x[n−1], condiciones iniciales = 0.")
    if "convolution" in kinds_used:
        res.notes.append("Convolución: y[n] = Σ x₁[k]·x₂[n−k], k = 0…n (señales causales, muestreadas con Fs).")
    return res


def format_errors(res: SimResult) -> str:
    lines = ["No se pudo ejecutar:"] + [f"  • {e}" for e in res.errors]
    if res.warnings:
        lines += ["", "Advertencias:"] + [f"  • {w}" for w in res.warnings]
    return "\n".join(lines)
