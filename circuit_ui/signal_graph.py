"""Reglas del diagrama: tipos de bloque, parámetros, conexiones válidas y estructura.
Python puro (sin Qt). El cálculo vive en simulation.py."""
import re
from dataclasses import dataclass, field
from typing import Optional

# Límite de los valores enteros editables (señal constante y factor de multiplicación).
MAX_DIGITS = 3
MIN_VALUE = 0
MAX_VALUE = 10 ** MAX_DIGITS - 1  # 999

FIR_WINDOWS = (("hamming", "Hamming"), ("hann", "Hann"), ("blackman", "Blackman"), ("rect", "Rectangular"))


@dataclass(frozen=True)
class Field:
    """Un parámetro editable de un bloque (se muestra en el diálogo de valores)."""
    key: str
    label: str
    default: object
    lo: float = -999.0
    hi: float = 999.0
    decimals: int = 3
    step: float = 0.1
    choices: tuple = ()          # ((valor, etiqueta), …) -> lista desplegable
    is_text: bool = False        # campo de texto (expresión)


@dataclass(frozen=True)
class KindRules:
    name: str                              # nombre base mostrado («Señal 1», «Suma 2»…)
    min_inputs: int
    max_inputs: Optional[int]              # None = ilimitadas; 0 = no admite flechas entrantes
    default_value: Optional[int] = None    # valor entero configurable (constante / factor)
    fields: tuple = ()                     # parámetros reales configurables
    is_source: bool = False                # genera señal sin entradas
    is_delay: bool = False                 # su salida no depende de su entrada en el mismo instante
    clocked: bool = False                  # se actualiza solo en los flancos del reloj de muestreo
    dynamic: bool = False                  # integrador de tiempo continuo (tiene estado continuo)


_AMP = Field("amplitude", "Amplitud (A)", 1.0)
_OFFSET = Field("offset", "Desplazamiento vertical (C)", 0.0)
_DELAY = Field("delay", "Retardo (s)", 0.0, 0.0, 1e6, 4, 0.01)
_FREQ = Field("frequency", "Frecuencia (f, Hz)", 1.0, 0.0, 1e6, 3, 0.1)
_WAVE = (_AMP, _FREQ, Field("phase", "Fase (φ, rad)", 0.0), _OFFSET)
_BITS = Field("bits", "Resolución (bits)", 8.0, 1.0, 24.0, 0, 1.0)
_VREF = Field("vref", "Tensión de referencia (Vref)", 1.0, 0.001, 999.0)

RULES: dict[str, KindRules] = {
    # --- Fuentes (no admiten flechas entrantes) ---
    "circle": KindRules("Señal", 0, 0, default_value=0, is_source=True),            # constante
    "sin": KindRules("Seno", 0, 0, fields=_WAVE, is_source=True),
    "cos": KindRules("Coseno", 0, 0, fields=_WAVE, is_source=True),
    "pulse": KindRules("Pulso", 0, 0, is_source=True, fields=(
        _AMP, _FREQ, Field("duty", "Ciclo de trabajo (%)", 50.0, 0.0, 100.0, 1, 1.0), _DELAY, _OFFSET)),
    "step": KindRules("Escalón", 0, 0, fields=(_AMP, _DELAY, _OFFSET), is_source=True),
    "ramp": KindRules("Rampa", 0, 0, is_source=True, fields=(
        Field("slope", "Pendiente (unidades/s)", 1.0), _DELAY, _OFFSET)),
    "impulse": KindRules("Impulso", 0, 0, fields=(_AMP, _DELAY), is_source=True),   # una muestra de ancho
    "noise": KindRules("Ruido", 0, 0, is_source=True, fields=(
        Field("amplitude", "Desviación estándar (σ)", 0.1, 0.0, 999.0), _OFFSET,
        Field("seed", "Semilla", 0.0, 0.0, 999999.0, 0, 1.0))),
    # --- Operaciones ---
    "gain": KindRules("Multiplicación", 1, 1, fields=(                               # triángulo
        Field("expr", "Ganancia (número o expresión)", "1", is_text=True),)),
    "sum": KindRules("Suma", 1, None),                       # el signo (+/−) va en cada flecha de entrada
    "convolution": KindRules("Convolución", 2, 2, clocked=True),
    "integrator": KindRules("Integrador", 1, 1, is_delay=True, clocked=True),        # z⁻¹/(1−z⁻¹)
    "integrator_ct": KindRules("Integrador continuo", 1, 1, is_delay=True, dynamic=True, fields=(
        Field("k", "Ganancia K  (H(s) = K/s)", 1.0, 0.001, 1e6, 3, 1.0),)),
    # --- Conversores ---
    "quantizer": KindRules("Cuantizador", 1, 1, clocked=True, fields=(
        Field("level", "Nivel de salida (±)", 1.0, 0.001, 999.0),)),
    "adc": KindRules("ADC", 1, 1, clocked=True, fields=(_BITS, _VREF)),
    "dac": KindRules("DAC", 1, 1, fields=(
        _BITS, _VREF, Field("gain", "Ganancia", 1.0, -999.0, 999.0, 4, 0.01),
        Field("offset", "Offset", 0.0, -999.0, 999.0, 4, 0.01))),
    # --- Filtros ---
    "fir": KindRules("Filtro FIR", 1, 1, clocked=True, fields=(
        Field("cutoff", "Frecuencia de corte (Hz)", 10.0, 0.001, 1e6, 3, 1.0),
        Field("taps", "Número de coeficientes", 101.0, 3.0, 4001.0, 0, 2.0),
        Field("window", "Ventana de diseño", "hamming", choices=FIR_WINDOWS))),
}


def default_value(kind: str) -> Optional[int]:
    return RULES[kind].default_value


def default_params(kind: str) -> Optional[dict]:
    fields = RULES[kind].fields
    return {f.key: f.default for f in fields} if fields else None


def has_value(kind: str) -> bool:
    return RULES[kind].default_value is not None


def has_params(kind: str) -> bool:
    return bool(RULES[kind].fields)


def wave_formula(kind: str, p: dict) -> str:
    """x(t) = A·sin(2π·f·t + φ) + C, omitiendo los parámetros estándar."""
    amp, freq, phase, offset = p["amplitude"], p["frequency"], p["phase"], p["offset"]
    arg = "2π·t" if freq == 1 else f"2π·{freq:g}·t"
    if phase:
        arg += f" {'+' if phase > 0 else '−'} {abs(phase):g}"
    text = f"{kind}({arg})"
    if amp == -1:
        text = "−" + text
    elif amp != 1:
        text = f"{amp:g}·{text}"
    if offset:
        text += f" {'+' if offset > 0 else '−'} {abs(offset):g}"
    return f"x(t) = {text}"


def describe(kind: str, p: dict) -> str:
    """Texto de ayuda (tooltip) con los parámetros actuales."""
    if kind in ("sin", "cos"):
        return wave_formula(kind, p)
    lines = []
    for f in RULES[kind].fields:
        v = p[f.key]
        if f.choices:
            shown = dict(f.choices).get(v, v)
        elif f.is_text:
            shown = str(v)
        elif f.decimals == 0:
            shown = str(int(round(v)))
        else:
            shown = f"{v:g}"
        lines.append(f"{f.label}: {shown}")
    return "\n".join(lines)


@dataclass
class Node:
    kind: str
    name: str
    value: Optional[int] = None
    params: Optional[dict] = None


Edge = tuple[int, int]  # (id_origen, id_destino)


# --- Validación de conexiones ------------------------------------------------------
def _creates_algebraic_loop(nodes: dict[int, Node], edges: list[Edge], source: int, target: int) -> bool:
    """Un lazo es válido solo si contiene un integrador (digital o continuo): la flecha s→d
    es «instantánea» salvo que d sea un integrador."""
    if RULES[nodes[target].kind].is_delay:
        return False
    outgoing: dict[int, list[int]] = {}
    for s, d in edges:
        if not RULES[nodes[d].kind].is_delay:
            outgoing.setdefault(s, []).append(d)
    stack, seen = [target], set()
    while stack:
        current = stack.pop()
        if current == source:
            return True
        if current in seen:
            continue
        seen.add(current)
        stack.extend(outgoing.get(current, []))
    return False


def validate_connection(nodes: dict[int, Node], edges: list[Edge], source: int, target: int) -> Optional[str]:
    """Devuelve el motivo del rechazo (texto para el usuario) o None si la conexión es válida."""
    dst = nodes[target]
    dst_rules = RULES[dst.kind]

    if source == target:
        return "Un bloque no se puede conectar consigo mismo."
    if (source, target) in edges:
        return "Esa conexión ya existe."
    if dst_rules.max_inputs == 0:
        return (f"«{dst.name}» es una fuente de señal: no puede recibir flechas. "
                f"Las flechas solo pueden llegar a un bloque de operación.")
    if dst_rules.max_inputs is not None:
        incoming = sum(1 for _, d in edges if d == target)
        if incoming >= dst_rules.max_inputs:
            plural = "una sola señal" if dst_rules.max_inputs == 1 else f"{dst_rules.max_inputs} señales"
            return f"«{dst.name}» solo acepta {plural} de entrada y ya la tiene conectada."
    if _creates_algebraic_loop(nodes, edges, source, target):
        return ("La conexión crearía un lazo sin retardo. Todo lazo de realimentación debe "
                "pasar por un integrador (digital o continuo).")
    return None


# --- Estructura del diagrama (antes de simular) ------------------------------------
@dataclass
class Structure:
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    order: list = field(default_factory=list)          # orden de cálculo (ids de nodo)
    incoming: dict = field(default_factory=dict)
    outgoing: dict = field(default_factory=dict)


def natural_key(text: str) -> list:
    return [int(p) if p.isdigit() else p for p in re.split(r"(\d+)", text)]


def _arity_text(rules: KindRules) -> str:
    if rules.min_inputs == rules.max_inputs:
        return "exactamente una señal" if rules.min_inputs == 1 else f"exactamente {rules.min_inputs} señales"
    return "al menos una señal"


def _schedule(nodes: dict[int, Node], incoming: dict[int, list[int]]) -> Optional[list[int]]:
    """Orden de cálculo dentro de un mismo instante (solo cuentan las flechas instantáneas)."""
    pending = {nid: 0 for nid in nodes}
    successors: dict[int, list[int]] = {nid: [] for nid in nodes}
    for dst, sources in incoming.items():
        if RULES[nodes[dst].kind].is_delay:
            continue
        for src in sources:
            pending[dst] += 1
            successors[src].append(dst)
    ready = sorted((nid for nid, c in pending.items() if c == 0),
                   key=lambda i: natural_key(nodes[i].name), reverse=True)
    order: list[int] = []
    while ready:
        nid = ready.pop()
        order.append(nid)
        for dst in successors[nid]:
            pending[dst] -= 1
            if pending[dst] == 0:
                ready.append(dst)
    return order if len(order) == len(nodes) else None


def check_structure(nodes: dict[int, Node], edges: list[Edge]) -> Structure:
    st = Structure()
    if not nodes:
        st.errors.append("El área de trabajo está vacía: no hay nada que ejecutar.")
        return st
    st.incoming = {nid: [] for nid in nodes}
    st.outgoing = {nid: [] for nid in nodes}
    for s, d in sorted(edges):
        st.outgoing[s].append(d)
        st.incoming[d].append(s)

    for nid in sorted(nodes, key=lambda i: natural_key(nodes[i].name)):
        node, rules = nodes[nid], RULES[nodes[nid].kind]
        count = len(st.incoming[nid])
        if count < rules.min_inputs:
            st.errors.append(f"«{node.name}» necesita {_arity_text(rules)} de entrada y tiene {count}.")
        elif rules.max_inputs is not None and count > rules.max_inputs:
            st.errors.append(f"«{node.name}» recibe {count} señales y solo admite {rules.max_inputs}.")
        if rules.is_source and not st.outgoing[nid]:
            st.warnings.append(f"«{node.name}» no está conectada y se ignoró.")

    if all(RULES[n.kind].is_source for n in nodes.values()):
        st.errors.append("No hay ninguna operación: conecta una señal a un bloque de operación.")

    order = _schedule(nodes, st.incoming)
    if order is None:
        st.errors.append("Hay un lazo sin retardo: todo lazo de realimentación debe pasar por un integrador.")
    else:
        st.order = order
    return st
