"""Diálogos: valores enteros, parámetros de bloque, signo de una suma, ajustes de simulación e informes."""
from typing import Optional

from PySide6.QtCore import QRegularExpression, Qt
from PySide6.QtGui import QFontDatabase, QRegularExpressionValidator
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QLabel, QLineEdit,
    QMessageBox, QPlainTextEdit, QPushButton, QSpinBox, QVBoxLayout, QWidget,
)

from .dsp import WINDOWS
from .signal_graph import MAX_DIGITS, RULES, default_params
from .simulation import METHODS, SimSettings


def _ok_cancel(dialog: QDialog, ok_text: str = "Aceptar") -> QDialogButtonBox:
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    buttons.button(QDialogButtonBox.StandardButton.Ok).setText(ok_text)
    buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancelar")
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    return buttons


def _plain(dialog: QDialog) -> None:
    dialog.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)


def ask_value(parent: QWidget, title: str, prompt: str, current: int) -> Optional[int]:
    """Pide un entero de hasta MAX_DIGITS dígitos. Devuelve None si se cancela."""
    dialog = QDialog(parent)
    dialog.setWindowTitle(title)
    _plain(dialog)

    layout = QVBoxLayout(dialog)
    layout.addWidget(QLabel(prompt))

    edit = QLineEdit(str(current))
    edit.setMaxLength(MAX_DIGITS)
    edit.setValidator(QRegularExpressionValidator(QRegularExpression(rf"\d{{0,{MAX_DIGITS}}}"), edit))
    edit.selectAll()
    layout.addWidget(edit)

    buttons = _ok_cancel(dialog)
    ok_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
    ok_button.setEnabled(bool(edit.text()))
    edit.textChanged.connect(lambda text: ok_button.setEnabled(bool(text)))
    layout.addWidget(buttons)

    edit.setFocus()
    if dialog.exec() == QDialog.DialogCode.Accepted and edit.text():
        return int(edit.text())
    return None


def ask_params(parent: QWidget, kind: str, name: str, current: dict) -> Optional[dict]:
    """Edita los parámetros de un bloque según RULES[kind].fields. None si se cancela."""
    rules = RULES[kind]
    dialog = QDialog(parent)
    dialog.setWindowTitle(rules.name)
    _plain(dialog)
    layout = QVBoxLayout(dialog)
    layout.addWidget(QLabel(f"Parámetros de «{name}»"))

    form = QFormLayout()
    widgets: dict[str, QWidget] = {}

    def fill(values: dict) -> None:
        for f in rules.fields:
            w = widgets[f.key]
            if f.choices:
                w.setCurrentIndex(max(0, w.findData(values[f.key])))
            else:
                w.setValue(float(values[f.key]))

    for f in rules.fields:
        if f.choices:
            w = QComboBox()
            for value, label in f.choices:
                w.addItem(label, value)
        else:
            w = QDoubleSpinBox()
            w.setDecimals(f.decimals)
            w.setRange(f.lo, f.hi)
            w.setSingleStep(f.step)
        widgets[f.key] = w
        form.addRow(f.label, w)
    fill(current)
    layout.addLayout(form)

    reset = QPushButton("Restablecer estándar")
    reset.setAutoDefault(False)   # que Intro no lo active
    reset.clicked.connect(lambda: fill(default_params(kind)))
    layout.addWidget(reset)
    layout.addWidget(_ok_cancel(dialog))

    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    return {f.key: (widgets[f.key].currentData() if f.choices else widgets[f.key].value()) for f in rules.fields}


def ask_sign(parent: QWidget, source_name: str, target_name: str) -> Optional[int]:
    """Pregunta si una entrada de una suma suma (+1) o resta (−1). None si se cancela."""
    box = QMessageBox(parent)
    box.setWindowTitle("Entrada de la suma")
    box.setText(f"¿Cómo entra «{source_name}» en «{target_name}»?")
    add = box.addButton("Sumar (+)", QMessageBox.ButtonRole.AcceptRole)
    sub = box.addButton("Restar (\u2212)", QMessageBox.ButtonRole.AcceptRole)
    box.addButton("Cancelar", QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(add)
    box.exec()
    clicked = box.clickedButton()
    return 1 if clicked is add else (-1 if clicked is sub else None)


class SimulationDialog(QDialog):
    """Ajustes que se piden al pulsar Ejecutar: muestreo, método de integración y ventana."""

    def __init__(self, parent: QWidget, settings: SimSettings) -> None:
        super().__init__(parent)
        self.setWindowTitle("Configuración de la simulación")
        _plain(self)
        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.fs = QDoubleSpinBox()
        self.fs.setRange(1.0, 1e7)
        self.fs.setDecimals(1)
        self.fs.setValue(settings.fs)
        form.addRow("Frecuencia de muestreo Fs (Hz)", self.fs)

        self.samples = QSpinBox()
        self.samples.setRange(64, 131072)
        self.samples.setSingleStep(256)
        self.samples.setValue(settings.samples)
        form.addRow("Número de muestras", self.samples)

        self.substeps = QSpinBox()
        self.substeps.setRange(1, 200)
        self.substeps.setValue(settings.substeps)
        self.substeps.setToolTip("Solo se usa si el diagrama tiene integradores continuos (dt = Ts / subpasos).")
        form.addRow("Subpasos de integración por muestra", self.substeps)

        self.method = QComboBox()
        for key, label in METHODS.items():
            self.method.addItem(label, key)
        self.method.setCurrentIndex(max(0, self.method.findData(settings.method)))
        form.addRow("Método de integración", self.method)

        self.window = QComboBox()
        for key, (label, _fn, _lobe) in WINDOWS.items():
            self.window.addItem(label, key)
        self.window.setCurrentIndex(max(0, self.window.findData(settings.window)))
        form.addRow("Ventana del espectro", self.window)

        self.bandwidth = QDoubleSpinBox()
        self.bandwidth.setRange(0.001, 1e6)
        self.bandwidth.setDecimals(3)
        self.bandwidth.setValue(settings.bandwidth)
        form.addRow("Ancho de banda BW (Hz)", self.bandwidth)

        self.fin = QDoubleSpinBox()
        self.fin.setRange(0.0, 1e6)
        self.fin.setDecimals(3)
        self.fin.setSpecialValueText("Auto")
        self.fin.setValue(settings.signal_freq)
        form.addRow("Frecuencia de la señal (Hz)", self.fin)
        layout.addLayout(form)

        hint = QLabel("El método y los subpasos solo afectan a los integradores continuos.\n"
                      "La ventana, BW y la frecuencia de la señal se usan para el espectro y el SNR/ENOB\n"
                      "(también se pueden cambiar después en la ventana de resultados).")
        hint.setStyleSheet("color: #555;")
        layout.addWidget(hint)

        reset = QPushButton("Valores por defecto")
        reset.setAutoDefault(False)
        reset.clicked.connect(self._reset)
        layout.addWidget(reset)
        layout.addWidget(_ok_cancel(self, "Ejecutar"))

    def _reset(self) -> None:
        d = SimSettings()
        self.fs.setValue(d.fs)
        self.samples.setValue(d.samples)
        self.substeps.setValue(d.substeps)
        self.method.setCurrentIndex(self.method.findData(d.method))
        self.window.setCurrentIndex(self.window.findData(d.window))
        self.bandwidth.setValue(d.bandwidth)
        self.fin.setValue(d.signal_freq)

    def settings(self) -> SimSettings:
        return SimSettings(
            fs=self.fs.value(), samples=self.samples.value(), substeps=self.substeps.value(),
            method=self.method.currentData(), window=self.window.currentData(),
            bandwidth=self.bandwidth.value(), signal_freq=self.fin.value())


def show_report(parent: QWidget, title: str, text: str) -> None:
    """Ventana de solo lectura con un texto (errores de la simulación, por ejemplo)."""
    dialog = QDialog(parent)
    dialog.setWindowTitle(title)
    _plain(dialog)
    dialog.resize(560, 320)

    layout = QVBoxLayout(dialog)
    view = QPlainTextEdit()
    view.setReadOnly(True)
    view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
    view.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
    view.setPlainText(text)
    layout.addWidget(view)

    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
    buttons.button(QDialogButtonBox.StandardButton.Close).setText("Cerrar")
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    dialog.exec()
