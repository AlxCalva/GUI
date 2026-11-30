"""Ventana de resultados: señales en el tiempo, espectro con ventana elegible + SNR/ENOB, tabla e información.
Usa matplotlib (pip install matplotlib); main_window la importa solo al ejecutar."""
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg, NavigationToolbar2QT
from matplotlib.figure import Figure
from PySide6.QtCore import Qt
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDoubleSpinBox, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
    QPlainTextEdit, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)

from . import dsp
from .simulation import METHODS, SimResult

TABLE_ROWS = 2000


class ResultsDialog(QDialog):
    def __init__(self, parent: QWidget, result: SimResult) -> None:
        super().__init__(parent)
        self.result = result
        self.setWindowTitle("Resultados de la simulación")
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.resize(1040, 700)
        tabs = QTabWidget(self)
        tabs.addTab(self._build_time_tab(), "Tiempo")
        tabs.addTab(self._build_spectrum_tab(), "Espectro y SNR")
        tabs.addTab(self._build_table_tab(), "Tabla")
        tabs.addTab(self._build_info_tab(), "Información")
        layout = QVBoxLayout(self)
        layout.addWidget(tabs)

    # --- Tiempo ---
    def _build_time_tab(self) -> QWidget:
        res = self.result
        tab = QWidget()
        row = QHBoxLayout(tab)
        self.signal_list = QListWidget()
        self.signal_list.setFixedWidth(200)
        for i, s in enumerate(res.series):
            item = QListWidgetItem(s.name + ("  *" if s.is_output else ""))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            from_source = s.kind in ("circle", "sin", "cos", "pulse", "step", "ramp", "impulse", "noise")
            item.setCheckState(Qt.CheckState.Checked if from_source or i == res.default_signal
                               else Qt.CheckState.Unchecked)
            self.signal_list.addItem(item)
        self.time_fig = Figure()
        self.time_canvas = FigureCanvasQTAgg(self.time_fig)
        right = QVBoxLayout()
        right.addWidget(NavigationToolbar2QT(self.time_canvas, tab))
        right.addWidget(self.time_canvas, 1)
        left = QVBoxLayout()
        left.addWidget(QLabel("Señales (* = salida):"))
        left.addWidget(self.signal_list, 1)
        row.addLayout(left)
        row.addLayout(right, 1)
        self.signal_list.itemChanged.connect(lambda _i: self._draw_time())
        self._draw_time()
        return tab

    def _draw_time(self) -> None:
        res = self.result
        self.time_fig.clear()
        ax = self.time_fig.add_subplot(111)
        for i, s in enumerate(res.series):
            if self.signal_list.item(i).checkState() != Qt.CheckState.Checked:
                continue
            if s.clocked:
                ax.step(res.t, s.values, where="post", linewidth=0.9, label=s.name)
            else:
                ax.plot(res.t, s.values, linewidth=1.4, label=s.name)
        ax.set_xlabel("Tiempo [s]")
        ax.set_ylabel("Amplitud")
        ax.grid(True)
        if ax.get_legend_handles_labels()[0]:
            ax.legend(loc="upper right")
        self.time_fig.tight_layout()
        self.time_canvas.draw_idle()

    # --- Espectro ---
    def _build_spectrum_tab(self) -> QWidget:
        res, cfg = self.result, self.result.settings
        tab = QWidget()
        col = QVBoxLayout(tab)
        controls = QHBoxLayout()
        self.sp_signal = QComboBox()
        for s in res.series:
            self.sp_signal.addItem(s.name)
        self.sp_signal.setCurrentIndex(res.default_signal)
        self.sp_window = QComboBox()
        for key, (label, _fn, _lobe) in dsp.WINDOWS.items():
            self.sp_window.addItem(label, key)
        self.sp_window.setCurrentIndex(max(0, self.sp_window.findData(cfg.window)))
        self.sp_bw = QDoubleSpinBox()
        self.sp_bw.setRange(0.001, max(0.002, cfg.fs / 2))
        self.sp_bw.setDecimals(3)
        self.sp_bw.setValue(min(cfg.bandwidth, cfg.fs / 2))
        self.sp_fin = QDoubleSpinBox()
        self.sp_fin.setRange(0.0, cfg.fs / 2)
        self.sp_fin.setDecimals(3)
        self.sp_fin.setSpecialValueText("Auto")
        self.sp_fin.setValue(min(cfg.signal_freq, cfg.fs / 2))
        for text, w in (("Señal:", self.sp_signal), ("Ventana:", self.sp_window),
                        ("BW (Hz):", self.sp_bw), ("Frecuencia de la señal (Hz):", self.sp_fin)):
            controls.addWidget(QLabel(text))
            controls.addWidget(w)
        controls.addStretch(1)
        col.addLayout(controls)

        self.sp_fig = Figure()
        self.sp_canvas = FigureCanvasQTAgg(self.sp_fig)
        col.addWidget(NavigationToolbar2QT(self.sp_canvas, tab))
        col.addWidget(self.sp_canvas, 1)
        self.sp_text = QPlainTextEdit()
        self.sp_text.setReadOnly(True)
        self.sp_text.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.sp_text.setMaximumHeight(130)
        col.addWidget(self.sp_text)

        self.sp_signal.currentIndexChanged.connect(lambda _i: self._draw_spectrum())
        self.sp_window.currentIndexChanged.connect(lambda _i: self._draw_spectrum())
        self.sp_bw.valueChanged.connect(lambda _v: self._draw_spectrum())
        self.sp_fin.valueChanged.connect(lambda _v: self._draw_spectrum())
        self._draw_spectrum()
        return tab

    def _draw_spectrum(self) -> None:
        res, fs = self.result, self.result.settings.fs
        series = res.series[self.sp_signal.currentIndex()]
        window = self.sp_window.currentData()
        bw, fin = self.sp_bw.value(), self.sp_fin.value()
        length = len(series.values)
        self.sp_fig.clear()
        ax = self.sp_fig.add_subplot(111)
        spec = dsp.compute_spectrum(series.values, fs, window)
        half = length // 2
        ax.semilogx(spec.freq[1:half], spec.db[1:half], linewidth=1)
        ax.grid(True, which="both")
        ax.axvline(bw, color="gray", linestyle="--", linewidth=0.8, label=f"BW = {bw:g} Hz")
        metrics = dsp.band_metrics(spec.mag, fs, bw, fin, window)
        lines = []
        if isinstance(metrics, str):
            lines.append(metrics)
        else:
            ax.plot(spec.freq[metrics.sbin], spec.db[metrics.sbin], "ro", markersize=4, label="Señal")
            lines.append(f"OSR = {metrics.osr:.2f}   (Fs / 2·BW)")
            if series.one_bit and res.loop_order >= 1:
                theory = dsp.theoretical_snr(res.loop_order, metrics.osr)
                lines.append(f"SNR teórico  = {theory:.2f} dB   (ideal, 1 bit, orden {res.loop_order})")
                lines.append(f"ENOB teórico = {(theory - 1.76) / 6.02:.2f} bits")
            lines.append(f"Frecuencia de la señal = {metrics.fin_used:.3f} Hz")
            lines.append(f"SNR  = {metrics.snr:.2f} dB")
            lines.append(f"ENOB = {metrics.enob:.2f} bits")
        self.sp_text.setPlainText("\n".join(lines))
        ax.set_xlabel("Frecuencia (Hz)")
        ax.set_ylabel("PSD (dB)")
        ax.set_title(f"Espectro de «{series.name}» — ventana {dsp.WINDOWS[window][0]}")
        ax.legend(loc="upper right")
        self.sp_fig.tight_layout()
        self.sp_canvas.draw_idle()

    # --- Tabla e información ---
    def _build_table_tab(self) -> QWidget:
        res = self.result
        rows = min(len(res.t), TABLE_ROWS)
        table = QTableWidget(rows, 2 + len(res.series))
        table.setHorizontalHeaderLabels(["n", "t [s]"] + [s.name for s in res.series])
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        for r in range(rows):
            table.setItem(r, 0, QTableWidgetItem(str(r)))
            table.setItem(r, 1, QTableWidgetItem(f"{res.t[r]:.6g}"))
            for c, s in enumerate(res.series):
                table.setItem(r, 2 + c, QTableWidgetItem(f"{s.values[r]:.6g}"))
        tab = QWidget()
        col = QVBoxLayout(tab)
        if len(res.t) > rows:
            col.addWidget(QLabel(f"Se muestran las primeras {rows} de {len(res.t)} muestras."))
        col.addWidget(table)
        return tab

    def _build_info_tab(self) -> QWidget:
        res, cfg = self.result, self.result.settings
        lines = [f"Fs = {cfg.fs:g} Hz   |   muestras = {cfg.samples}   |   duración = {cfg.samples / cfg.fs:g} s",
                 f"Método de integración: {METHODS.get(cfg.method, cfg.method)}   |   subpasos = {cfg.substeps}",
                 f"Ventana inicial del espectro: {dsp.WINDOWS[cfg.window][0]}", ""]
        lines += res.notes
        if res.warnings:
            lines += ["", "Advertencias:"] + [f"  • {w}" for w in res.warnings]
        view = QPlainTextEdit("\n".join(lines))
        view.setReadOnly(True)
        return view
