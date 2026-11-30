"""Bloques y flechas del diagrama (Qt gráfico; las reglas viven en signal_graph, el cálculo en simulation)."""
import math
from typing import Callable, NamedTuple

from PySide6.QtCore import QLineF, QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush, QColor, QFont, QFontMetricsF, QIcon, QPainter, QPainterPath, QPainterPathStroker,
    QPen, QPixmap, QPolygonF,
)
from PySide6.QtWidgets import (
    QGraphicsItem, QGraphicsPathItem, QGraphicsRectItem, QStyle, QStyleOptionGraphicsItem,
)

from .signal_graph import default_params, default_value, describe

BLOCK_SIZE = 40.0            # diámetro / lado / altura en escala 1:1
OUTLINE_WIDTH = 1.5
COLOR_NORMAL = QColor("#000000")
COLOR_SELECTED = QColor("#2F6FDE")


# --- Contornos (sin rotar) ---------------------------------------------------------
def _circle() -> QPolygonF:
    r = BLOCK_SIZE / 2
    return QPolygonF([QPointF(r * math.cos(2 * math.pi * i / 64), r * math.sin(2 * math.pi * i / 64))
                      for i in range(64)])


def _square() -> QPolygonF:
    h = BLOCK_SIZE / 2
    return QPolygonF([QPointF(-h, -h), QPointF(h, -h), QPointF(h, h), QPointF(-h, h)])


def _rectangle() -> QPolygonF:  # 60 x 40
    return QPolygonF([QPointF(-30, -20), QPointF(30, -20), QPointF(30, 20), QPointF(-30, 20)])


def _triangle() -> QPolygonF:  # apunta a la derecha (símbolo de ganancia / multiplicación)
    return QPolygonF([QPointF(-15, -20), QPointF(-15, 20), QPointF(25, 0)])


# --- Símbolos interiores (siempre derechos, no giran con el bloque) ----------------
Polyline = list[tuple[float, float]]


def _plus() -> list[Polyline]:
    return [[(-9, 0), (9, 0)], [(0, -9), (0, 9)]]


def _asterisk() -> list[Polyline]:
    out = []
    for deg in (90, 30, 150):
        a = math.radians(deg)
        out.append([(-9 * math.cos(a), 9 * math.sin(a)), (9 * math.cos(a), -9 * math.sin(a))])
    return out


def _wave(is_sin: bool) -> list[Polyline]:
    steps, pts = 32, []
    for i in range(steps + 1):
        u = i / steps
        y = -8 * (math.sin(2 * math.pi * u) if is_sin else math.cos(2 * math.pi * u))
        pts.append((-12 + 24 * u, y))
    return [pts]


def _pulse() -> list[Polyline]:
    return [[(-12, 6), (-6, 6), (-6, -6), (3, -6), (3, 6), (12, 6)]]


def _step() -> list[Polyline]:
    return [[(-12, 6), (0, 6), (0, -6), (12, -6)]]


def _ramp() -> list[Polyline]:
    return [[(-12, 6), (-4, 6), (10, -8)]]


def _impulse() -> list[Polyline]:
    return [[(-12, 7), (12, 7)], [(0, 7), (0, -9)], [(-3, -5), (0, -9), (3, -5)]]


def _noise() -> list[Polyline]:
    return [[(-12, 0), (-9, 5), (-6, -4), (-3, 6), (0, -6), (3, 3), (6, -5), (9, 4), (12, 0)]]


def _staircase() -> list[Polyline]:
    return [[(-11, 8), (-11, 3), (-4, 3), (-4, -2), (3, -2), (3, -7), (11, -7)]]


class BlockSpec(NamedTuple):
    title: str
    polygon: Callable[[], QPolygonF]
    symbol: Callable[[], list[Polyline]]


BLOCK_SPECS = {
    "circle": BlockSpec("Constant signal", _circle, lambda: []),
    "sin": BlockSpec("Sine function", _circle, lambda: _wave(True)),
    "cos": BlockSpec("Cosine function", _circle, lambda: _wave(False)),
    "pulse": BlockSpec("Pulse train", _circle, _pulse),
    "step": BlockSpec("Step", _circle, _step),
    "ramp": BlockSpec("Ramp", _circle, _ramp),
    "impulse": BlockSpec("Unit sample (impulse)", _circle, _impulse),
    "noise": BlockSpec("Gaussian noise", _circle, _noise),
    "gain": BlockSpec("Gain (multiplication)", _triangle, lambda: []),
    "sum": BlockSpec("Sum / Subtract", _circle, _plus),
    "convolution": BlockSpec("Convolution", _square, _asterisk),
    "integrator": BlockSpec("Digital integrator  z\u207b\u00b9 / (1 \u2212 z\u207b\u00b9)", _rectangle, lambda: []),
    "integrator_ct": BlockSpec("Continuous integrator  K / s", _rectangle, lambda: []),
    "quantizer": BlockSpec("1-bit quantizer", _square, _staircase),
    "adc": BlockSpec("ADC (sample & quantize)", _rectangle, lambda: []),
    "dac": BlockSpec("DAC (NRZ, zero-order hold)", _rectangle, lambda: []),
    "fir": BlockSpec("FIR low-pass filter", _rectangle, lambda: []),
}

# Agrupación para el menú «Blocks» y la barra lateral.
BLOCK_GROUPS = (
    ("Sources", ("circle", "sin", "cos", "pulse", "step", "ramp", "impulse", "noise")),
    ("Operations", ("gain", "sum", "convolution", "integrator", "integrator_ct")),
    ("Converters", ("quantizer", "adc", "dac")),
    ("Filters", ("fir",)),
)


def _rot(x: float, y: float, steps: int) -> tuple[float, float]:
    """Gira (x, y) `steps` cuartos de vuelta en sentido horario (eje y hacia abajo)."""
    for _ in range(steps % 4):
        x, y = -y, x
    return x, y


def _block_path(kind: str, steps: int = 0) -> tuple[QPainterPath, QPolygonF]:
    polygon = QPolygonF([QPointF(*_rot(p.x(), p.y(), steps)) for p in BLOCK_SPECS[kind].polygon()])
    path = QPainterPath()
    path.addPolygon(polygon)
    path.closeSubpath()
    return path, polygon


def _cross(ax: float, ay: float, bx: float, by: float) -> float:
    return ax * by - ay * bx


def _draw_runs(painter: QPainter, base: QFont, runs: list, cx: float, baseline: float, size: int) -> None:
    """Texto con exponentes/subíndices sin depender de la fuente. `runs` = [(texto, modo)] con
    modo 0 normal, 1 exponente, −1 subíndice; el conjunto queda centrado en `cx`."""
    big, small = QFont(base), QFont(base)
    big.setPixelSize(size)
    small.setPixelSize(max(6, int(size * 0.65)))
    widths = [QFontMetricsF(big if mode == 0 else small).horizontalAdvance(text) for text, mode in runs]
    x = cx - sum(widths) / 2
    shift = {0: 0.0, 1: -size * 0.4, -1: size * 0.25}
    for (text, mode), width in zip(runs, widths):
        painter.setFont(big if mode == 0 else small)
        painter.drawText(QPointF(x, baseline + shift[mode]), text)
        x += width


def _text(painter: QPainter, base: QFont, text: str, size: int, cy: float) -> None:
    font = QFont(base)
    font.setPixelSize(size)
    painter.setFont(font)
    painter.drawText(QRectF(-30, cy - 10, 60, 20), Qt.AlignmentFlag.AlignCenter, text)


def _paint_decor(painter: QPainter, kind: str, steps: int, value, params, color: QColor, icon: bool = False) -> None:
    """Símbolo y texto del interior del bloque. Siempre en orientación normal, aunque el bloque gire."""
    painter.save()
    pen = QPen(color)
    pen.setWidthF(OUTLINE_WIDTH)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    symbol = BLOCK_SPECS[kind].symbol()
    if symbol:
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for line in symbol:
            painter.drawPolyline(QPolygonF([QPointF(x, y) for x, y in line]))
    painter.setPen(color)
    font = painter.font()
    font.setBold(True)
    narrow = steps % 2 == 1          # rectángulo girado: 40 de ancho en vez de 60
    if kind == "integrator":
        size, half = (10, 17) if narrow else (12, 22)
        _draw_runs(painter, font, [("z", 0), ("\u22121", 1)], 0, -4, size)
        painter.drawLine(QLineF(-half, 1, half, 1))
        _draw_runs(painter, font, [("1 \u2212 z", 0), ("\u22121", 1)], 0, 14, size)
    elif kind == "integrator_ct":
        k = (params or {}).get("k", 1.0)
        _draw_runs(painter, font, [("1" if k == 1 else f"{k:.4g}", 0)], 0, -4, 13)
        painter.drawLine(QLineF(-14, 1, 14, 1))
        _draw_runs(painter, font, [("s", 0)], 0, 14, 13)
    elif kind in ("adc", "dac"):
        _text(painter, font, kind.upper(), 13, -3)
        if params:
            _text(painter, font, f"{int(round(params['bits']))} bit", 9, 11)
    elif kind == "fir":
        _text(painter, font, "FIR", 13, -3)
        _text(painter, font, "LP", 9, 11)
    elif not icon and kind == "gain" and params:   # la ganancia se escribe bajo el triángulo
        font.setBold(False)
        font.setPixelSize(10)
        painter.setFont(font)
        label = str(params["expr"]).replace("*", "\u00b7")
        painter.drawText(QRectF(-45, 26, 90, 14), Qt.AlignmentFlag.AlignCenter, label)
    elif not icon and kind == "circle" and value is not None:
        font.setPixelSize(13)
        painter.setFont(font)
        half = BLOCK_SIZE / 2
        painter.drawText(QRectF(-half, -half, BLOCK_SIZE, BLOCK_SIZE), Qt.AlignmentFlag.AlignCenter, str(value))
    painter.restore()


def make_block_icon(kind: str, size: int = 60) -> QIcon:
    """Icono de botón/menú dibujado con la misma forma que el bloque."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.translate(size / 2, size / 2)
    scale = size * 0.85 / (60 if BLOCK_SPECS[kind].polygon().boundingRect().width() > 50 else BLOCK_SIZE)
    painter.scale(scale, scale)
    pen = QPen(COLOR_NORMAL)
    pen.setWidthF(OUTLINE_WIDTH * 1.4)
    painter.setPen(pen)
    painter.setBrush(QBrush(QColor("#FFFFFF")))
    painter.drawPath(_block_path(kind)[0])
    _paint_decor(painter, kind, 0, None, default_params(kind), COLOR_NORMAL, icon=True)
    painter.end()
    return QIcon(pixmap)


def _no_selection(option: QStyleOptionGraphicsItem) -> QStyleOptionGraphicsItem:
    """Quita el rectángulo punteado de selección de Qt (usamos el color en su lugar)."""
    clean = QStyleOptionGraphicsItem(option)
    clean.state &= ~QStyle.StateFlag.State_Selected
    return clean


# --- Bloque ------------------------------------------------------------------------
class BlockItem(QGraphicsPathItem):
    """Bloque movible, seleccionable y girable (de 90° en 90°); setPos = centro del bloque."""

    def __init__(self, kind: str = "circle") -> None:
        super().__init__()
        self.kind = kind
        self.rotation_steps = 0                      # 0, 1, 2, 3 = 0°, 90°, 180°, 270° (horario)
        path, self._outline = _block_path(kind, 0)
        self.setPath(path)
        self.setBrush(QBrush(QColor("#FFFFFF")))
        self._apply_pen(False)
        self.setZValue(1)
        self.setFlags(
            QGraphicsItem.GraphicsItemFlag.ItemIsMovable
            | QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
            | QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges
        )
        self.arrows: list["ArrowItem"] = []
        self.name = ""
        self.value = default_value(kind)     # entero (constante / factor) o None
        self.params = default_params(kind)   # dict de parámetros o None

    def set_name(self, name: str) -> None:
        self.name = name
        self._refresh_tooltip()

    def set_value(self, value: int) -> None:
        self.value = value
        self.update()

    def set_params(self, params: dict) -> None:
        self.params = dict(params)
        self._refresh_tooltip()
        self.update()

    def set_rotation(self, steps: int) -> None:
        self.rotation_steps = steps % 4
        path, self._outline = _block_path(self.kind, self.rotation_steps)
        self.setPath(path)
        for arrow in self.arrows:
            arrow.update_geometry()
        self.update()

    def _refresh_tooltip(self) -> None:
        lines = [self.name]
        if self.params is not None:
            lines.append(describe(self.kind, self.params))
        elif self.kind == "integrator":
            lines.append("y[n] = y[n\u22121] + x[n\u22121]")
        elif self.kind == "convolution":
            lines.append("y[n] = \u03a3 x\u2081[k]\u00b7x\u2082[n\u2212k]")
        self.setToolTip("\n".join(lines))

    def _apply_pen(self, selected: bool) -> None:
        pen = QPen(COLOR_SELECTED if selected else COLOR_NORMAL)
        pen.setWidthF(OUTLINE_WIDTH)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        self.setPen(pen)

    def boundary_point(self, towards: QPointF) -> QPointF:
        """Punto del contorno donde el rayo centro→`towards` sale del bloque."""
        center = self.scenePos()
        dx, dy = towards.x() - center.x(), towards.y() - center.y()
        length = math.hypot(dx, dy)
        if length < 1e-9:
            return center
        dx, dy = dx / length, dy / length
        pts = list(self._outline)
        best = None
        for i, p1 in enumerate(pts):
            p2 = pts[(i + 1) % len(pts)]
            ex, ey = p2.x() - p1.x(), p2.y() - p1.y()
            denom = _cross(dx, dy, ex, ey)
            if abs(denom) < 1e-9:
                continue
            t = _cross(p1.x(), p1.y(), ex, ey) / denom
            u = _cross(p1.x(), p1.y(), dx, dy) / denom
            if t > 0 and -1e-9 <= u <= 1 + 1e-9 and (best is None or t < best):
                best = t
        best = best if best is not None else BLOCK_SIZE / 2
        return QPointF(center.x() + dx * best, center.y() + dy * best)

    def itemChange(self, change, value):
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionChange and self.scene() is not None:
            scene = self.scene()
            size = getattr(scene, "grid_size", 0)
            x, y = value.x(), value.y()
            rect = scene.sceneRect()
            margin = BLOCK_SIZE / 2
            x = min(max(x, rect.left() + margin), rect.right() - margin)
            y = min(max(y, rect.top() + margin), rect.bottom() - margin)
            if size:
                x, y = round(x / size) * size, round(y / size) * size
            return QPointF(x, y)
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged:
            for arrow in self.arrows:
                arrow.update_geometry()
        elif change == QGraphicsItem.GraphicsItemChange.ItemSelectedHasChanged:
            self._apply_pen(bool(value))
        return super().itemChange(change, value)

    def boundingRect(self) -> QRectF:
        rect = super().boundingRect()
        return rect.united(QRectF(-46, 25, 92, 16)) if self.kind == "gain" else rect   # sitio de la etiqueta

    def paint(self, painter, option, widget=None) -> None:
        super().paint(painter, _no_selection(option), widget)
        _paint_decor(painter, self.kind, self.rotation_steps, self.value, self.params, self.pen().color())


# --- Articulaciones de las flechas -------------------------------------------------
class WaypointHandle(QGraphicsRectItem):
    """Cuadradito arrastrable en cada articulación de una flecha seleccionada."""

    SIZE = 8.0

    def __init__(self, arrow: "ArrowItem") -> None:
        h = self.SIZE / 2
        super().__init__(-h, -h, self.SIZE, self.SIZE, arrow)
        self.arrow = arrow
        self.setBrush(QBrush(COLOR_SELECTED))
        self.setPen(QPen(QColor("#FFFFFF"), 1))
        self.setZValue(3)
        self.setCursor(Qt.CursorShape.SizeAllCursor)
        self.setFlags(
            QGraphicsItem.GraphicsItemFlag.ItemIsMovable
            | QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges
            | QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations  # tamaño fijo con el zoom
        )

    def itemChange(self, change, value):
        if not self.arrow.syncing:
            if change == QGraphicsItem.GraphicsItemChange.ItemPositionChange and self.scene() is not None:
                size = getattr(self.scene(), "grid_size", 0)
                if size:
                    return QPointF(round(value.x() / size) * size, round(value.y() / size) * size)
            elif change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged:
                self.arrow.handle_moved(self)
        return super().itemChange(change, value)


def _distance_to_segment(p: QPointF, a: QPointF, b: QPointF) -> float:
    abx, aby = b.x() - a.x(), b.y() - a.y()
    length2 = abx * abx + aby * aby
    t = 0.0 if length2 == 0 else max(0.0, min(1.0, ((p.x() - a.x()) * abx + (p.y() - a.y()) * aby) / length2))
    return math.hypot(p.x() - (a.x() + t * abx), p.y() - (a.y() + t * aby))


# --- Flecha ------------------------------------------------------------------------
class ArrowItem(QGraphicsPathItem):
    """Flecha unidireccional (salida de `source` → entrada de `target`) con articulaciones
    opcionales (`waypoints`, en coordenadas de escena). Si `target` es una suma, muestra el
    signo (+/−) con que entra.

    Se dibuja en paint(): la línea (sin relleno) y la cabeza (rellena) por separado. Rellenar
    todo el trazado cerraba implícitamente la poligonal y pintaba un polígono al añadir codos."""

    HEAD_LENGTH = 11.0
    HEAD_HALF_WIDTH = 5.0
    PARALLEL_OFFSET = 5.0   # separación si existen flechas rectas en ambos sentidos
    HIT_WIDTH = 10.0        # zona clicable alrededor de la línea

    def __init__(self, source: BlockItem, target: BlockItem, waypoints=None, sign: int = 1) -> None:
        super().__init__()
        self.source, self.target = source, target
        self.sign = sign
        self.waypoints: list[QPointF] = [QPointF(p) for p in (waypoints or [])]
        self.syncing = False                    # True mientras se recolocan los tiradores
        self._handles: list[WaypointHandle] = []
        self._polyline: list[QPointF] = []
        self._line = QPainterPath()
        self._head = QPolygonF()
        self._has_head = False
        self._label_text = ""
        self._label_rect = QRectF()
        self.setZValue(0.5)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
        self._apply_style(False)
        self._rebuild_handles()
        # El registro en los bloques se hace en attach() (lo llaman los comandos de deshacer).

    def _apply_style(self, selected: bool) -> None:
        color = COLOR_SELECTED if selected else COLOR_NORMAL
        pen = QPen(color)
        pen.setWidthF(OUTLINE_WIDTH)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        self.setPen(pen)
        self.setBrush(QBrush(color))

    def set_sign(self, sign: int) -> None:
        self.sign = sign
        self.update_geometry()

    # --- Articulaciones ---
    def set_waypoints(self, points) -> None:
        self.waypoints = [QPointF(p) for p in points]
        self._rebuild_handles()
        self.update_geometry()

    def _rebuild_handles(self) -> None:
        for handle in self._handles:
            handle.setParentItem(None)
            if handle.scene() is not None:
                handle.scene().removeItem(handle)
        self._handles = []
        for _ in self.waypoints:
            handle = WaypointHandle(self)
            handle.setVisible(self.isSelected())
            self._handles.append(handle)

    def _sync_handles(self) -> None:
        self.syncing = True
        for handle, point in zip(self._handles, self.waypoints):
            if handle.pos() != point:
                handle.setPos(point)
        self.syncing = False

    def handle_index(self, handle: WaypointHandle) -> int:
        return next(i for i, h in enumerate(self._handles) if h is handle)

    def handle_moved(self, handle: WaypointHandle) -> None:
        self.waypoints[self.handle_index(handle)] = QPointF(handle.pos())
        self.update_geometry()

    def insertion_index(self, scene_point: QPointF) -> int:
        """Posición de la lista de articulaciones donde insertar un punto nuevo en `scene_point`."""
        poly = self._polyline
        if len(poly) < 2:
            return len(self.waypoints)
        distances = [_distance_to_segment(scene_point, poly[i], poly[i + 1]) for i in range(len(poly) - 1)]
        return distances.index(min(distances))

    # --- Registro en los bloques ---
    def attach(self) -> None:
        for block in (self.source, self.target):
            if self not in block.arrows:
                block.arrows.append(self)
        for arrow in list(self.source.arrows):  # incluye la inversa, para separarlas
            arrow.update_geometry()

    def detach(self) -> None:
        for block in (self.source, self.target):
            if self in block.arrows:
                block.arrows.remove(self)

    def _has_reverse(self) -> bool:
        return any(o.source is self.target and o.target is self.source and not o.waypoints
                   for o in self.source.arrows)

    # --- Geometría ---
    def update_geometry(self) -> None:
        a, b = self.source.scenePos(), self.target.scenePos()
        wps = self.waypoints
        line, head = QPainterPath(), QPolygonF()
        poly: list[QPointF] = []
        label_text, label_rect = "", QRectF()
        if wps or math.hypot(b.x() - a.x(), b.y() - a.y()) > 1e-6:
            shift = QPointF(0.0, 0.0)
            if not wps and self._has_reverse():
                dist = math.hypot(b.x() - a.x(), b.y() - a.y())
                shift = QPointF(-(b.y() - a.y()) / dist * self.PARALLEL_OFFSET,
                                (b.x() - a.x()) / dist * self.PARALLEL_OFFSET)
            start = self.source.boundary_point(wps[0] if wps else b) + shift
            tip = self.target.boundary_point(wps[-1] if wps else a) + shift
            poly = [start, *wps, tip]
            last_dx, last_dy = tip.x() - poly[-2].x(), tip.y() - poly[-2].y()
            last_len = math.hypot(last_dx, last_dy)
            total = math.hypot(tip.x() - start.x(), tip.y() - start.y())
            if last_len > 1e-6 and (wps or total > self.HEAD_LENGTH + 2):  # bloques pegados: sin flecha
                ux, uy = last_dx / last_len, last_dy / last_len
                nx, ny = -uy, ux
                head_len = min(self.HEAD_LENGTH, last_len)
                base = QPointF(tip.x() - ux * head_len, tip.y() - uy * head_len)
                hw = self.HEAD_HALF_WIDTH
                line.moveTo(poly[0])
                for point in poly[1:-1]:
                    line.lineTo(point)
                line.lineTo(base)
                head = QPolygonF([tip, QPointF(base.x() + nx * hw, base.y() + ny * hw),
                                  QPointF(base.x() - nx * hw, base.y() - ny * hw)])
                if self.target.kind == "sum":     # signo junto a la punta, a un lado
                    label_text = "+" if self.sign >= 0 else "\u2212"
                    lx = tip.x() - ux * (self.HEAD_LENGTH + 9) + nx * 10
                    ly = tip.y() - uy * (self.HEAD_LENGTH + 9) + ny * 10
                    label_rect = QRectF(lx - 7, ly - 8, 14, 16)
            else:
                poly = []
        self._polyline = poly
        self.prepareGeometryChange()
        self._line, self._head = line, head
        self._has_head = len(head) > 0
        self._label_text, self._label_rect = label_text, label_rect
        shape = QPainterPath(line)
        if self._has_head:
            shape.addPolygon(head)
            shape.closeSubpath()
        self.setPath(shape)
        self._sync_handles()

    def boundingRect(self) -> QRectF:
        return super().boundingRect().united(self._label_rect)

    def shape(self) -> QPainterPath:
        stroker = QPainterPathStroker()
        stroker.setWidth(self.HIT_WIDTH)
        return stroker.createStroke(self.path()).united(self.path())

    def itemChange(self, change, value):
        if change == QGraphicsItem.GraphicsItemChange.ItemSelectedHasChanged:
            self._apply_style(bool(value))
            for handle in self._handles:
                handle.setVisible(bool(value))
        return super().itemChange(change, value)

    def paint(self, painter, option, widget=None) -> None:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(self.pen())
        painter.setBrush(Qt.BrushStyle.NoBrush)           # la línea nunca se rellena
        painter.drawPath(self._line)
        if self._has_head:
            painter.setBrush(self.brush())
            painter.drawPolygon(self._head)
        if self._label_text:
            font = painter.font()
            font.setBold(True)
            font.setPixelSize(14)
            painter.setFont(font)
            painter.setPen(self.pen().color())
            painter.drawText(self._label_rect, Qt.AlignmentFlag.AlignCenter, self._label_text)
