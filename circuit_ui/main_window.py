"""Ventana principal: menús + barra lateral + área de trabajo."""
import dataclasses
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QApplication, QFileDialog, QHBoxLayout, QLabel, QMainWindow, QMessageBox, QVBoxLayout, QWidget,
)

from .blocks import BLOCK_GROUPS, BLOCK_SPECS, make_block_icon
from .dialogs import ParametersDialog, SimulationDialog, show_report
from .examples import EXAMPLES
from .editor_view import EditorView
from .project_io import ProjectFileError, read_csv, write_csv
from .sidebar import ComponentSidebar
from .simulation import SimSettings, format_errors, simulate
from .styles import STYLESHEET

PROJECT_TITLE = "New Project"  # etiqueta estática, como en la referencia

# Qué crea cada botón con imagen de la barra lateral.
COMPONENT_KINDS = {"component_1": "integrator", "component_2": "circle"}


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("DSSIM - PoC de interfaz")
        self.resize(1100, 650)
        self.setMinimumSize(640, 480)
        self.setStyleSheet(STYLESHEET)

        self._settings = SimSettings()   # se recuerdan entre ejecuciones
        self._results_dialog = None
        self._path: Optional[str] = None   # archivo CSV actual (None = proyecto nuevo)
        self._variables: dict = {}         # parámetros del proyecto (g'1, g'2…) para las ganancias

        self._build_central_area()
        self._build_menu_bar()
        self.editor.undo_stack.cleanChanged.connect(lambda _clean: self._update_title())
        self._update_title()

    # --- Menús ---------------------------------------------------------------------
    def _action(self, text: str, slot, shortcut=None, icon=None, checkable: bool = False) -> QAction:
        action = QAction(text, self)
        if icon is not None:
            action.setIcon(icon)
        if shortcut is not None:
            action.setShortcut(QKeySequence(shortcut))
        action.setCheckable(checkable)
        if checkable:
            action.toggled.connect(slot)
        else:
            action.triggered.connect(lambda _checked=False: slot())
        return action

    def _build_menu_bar(self) -> None:
        menu_bar = self.menuBar()
        menu_bar.setNativeMenuBar(False)  # misma apariencia en macOS (sin barra global)
        ed = self.editor

        project = menu_bar.addMenu("Project")
        project.addAction(self._action("New", self._new_project, QKeySequence.StandardKey.New))
        project.addAction(self._action("Open…", self._open_project, QKeySequence.StandardKey.Open))
        project.addAction(self._action("Save", self._save_project, QKeySequence.StandardKey.Save))
        project.addAction(self._action("Save as…", self._save_project_as, QKeySequence.StandardKey.SaveAs))
        examples = project.addMenu("Load example")
        for title, builder in EXAMPLES:
            examples.addAction(self._action(title, lambda b=builder: self._load_example(b)))
        project.addSeparator()
        project.addAction(self._action("Exit", self.close, QKeySequence.StandardKey.Quit))

        edit = menu_bar.addMenu("Edit")
        undo = ed.undo_stack.createUndoAction(self, "Deshacer")
        undo.setShortcut(QKeySequence.StandardKey.Undo)
        redo = ed.undo_stack.createRedoAction(self, "Rehacer")
        redo.setShortcut(QKeySequence.StandardKey.Redo)
        edit.addAction(undo)
        edit.addAction(redo)
        edit.addSeparator()
        edit.addAction(self._action("Rotate 90° clockwise", lambda: ed.rotate_selected(1), "R"))
        edit.addAction(self._action("Rotate 90° counter-clockwise", lambda: ed.rotate_selected(-1), "Shift+R"))
        edit.addAction(self._action("Rotate 180°", lambda: ed.rotate_selected(2)))
        edit.addSeparator()
        edit.addAction(self._action("Delete selected", ed.delete_selected, QKeySequence.StandardKey.Delete))
        edit.addAction(self._action("Select all", ed.select_all, QKeySequence.StandardKey.SelectAll))

        blocks = menu_bar.addMenu("Blocks")
        for title, kinds in BLOCK_GROUPS:
            sub = blocks.addMenu(title)
            for kind in kinds:
                sub.addAction(self._action(
                    BLOCK_SPECS[kind].title, lambda k=kind: ed.add_block(k), icon=make_block_icon(kind)))
        blocks.addSeparator()
        self._connect_action = self._action("Connect blocks (arrow mode)", ed.set_connect_mode, "C", checkable=True)
        blocks.addAction(self._connect_action)

        analysis = menu_bar.addMenu("Analysis")
        analysis.addAction(self._action("Run simulation…", self._on_run_requested, "F5"))
        analysis.addAction(self._action("Simulation settings…", self._open_settings))
        analysis.addAction(self._action("Parameters…", self._edit_parameters, "Ctrl+P"))

        view = menu_bar.addMenu("View")
        view.addAction(self._action("Fit diagram to window", ed.fit_to_view, "F"))
        view.addAction(self._action("Reset zoom", ed.reset_zoom, "Ctrl+0"))
        view.addAction(self._action("Zoom in", lambda: ed.zoom_by(1.25), QKeySequence.StandardKey.ZoomIn))
        view.addAction(self._action("Zoom out", lambda: ed.zoom_by(0.8), QKeySequence.StandardKey.ZoomOut))

        plot = menu_bar.addMenu("Plot")
        self._last_results_action = self._action("Show last results", self._show_last_results)
        self._last_results_action.setEnabled(False)
        plot.addAction(self._last_results_action)

        # Modo flecha: menú <-> editor <-> barra lateral.
        ed.connect_mode_changed.connect(self._connect_action.setChecked)

    # --- Zona central --------------------------------------------------------------
    def _build_central_area(self) -> None:
        central = QWidget()
        central.setObjectName("Central")
        row = QHBoxLayout(central)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)

        self.sidebar = ComponentSidebar()
        self.editor = EditorView()

        work_column = QWidget()
        work_column.setObjectName("WorkColumn")
        column = QVBoxLayout(work_column)
        column.setContentsMargins(8, 6, 0, 0)
        column.setSpacing(4)
        self._title_label = QLabel(PROJECT_TITLE)
        self._title_label.setObjectName("ProjectTitle")
        column.addWidget(self._title_label)
        column.addWidget(self.editor, stretch=1)

        row.addWidget(self.sidebar)                 # ancho fijo
        row.addWidget(work_column, stretch=1)       # absorbe el redimensionamiento
        self.setCentralWidget(central)

        self.editor.variables_provider = lambda: self._variables
        self.sidebar.component_requested.connect(self._on_component_requested)
        self.sidebar.connect_mode_toggled.connect(self.editor.set_connect_mode)
        self.editor.connect_mode_changed.connect(self.sidebar.set_connect_checked)
        self.sidebar.run_requested.connect(self._on_run_requested)

    def _on_component_requested(self, component_key: str) -> None:
        if component_key.startswith("op_"):
            self.editor.add_block(component_key[len("op_"):])
        else:
            self.editor.add_block(COMPONENT_KINDS[component_key])

    # --- Proyecto (CSV) ------------------------------------------------------------
    def _update_title(self) -> None:
        name = Path(self._path).name if self._path else PROJECT_TITLE
        dirty = "" if self.editor.undo_stack.isClean() else " *"
        self._title_label.setText(name + dirty)
        self.setWindowTitle(f"DSSIM - {name}{dirty}")

    def _confirm_discard(self) -> bool:
        """Si hay cambios sin guardar pregunta qué hacer. False = cancelar la acción."""
        if self.editor.undo_stack.isClean():
            return True
        box = QMessageBox.question(
            self, "Cambios sin guardar", "El diagrama tiene cambios sin guardar. ¿Guardarlos?",
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel)
        if box == QMessageBox.StandardButton.Save:
            return self._save_project()
        return box == QMessageBox.StandardButton.Discard

    def _new_project(self) -> None:
        if not self._confirm_discard():
            return
        self.editor.clear_all()
        self._path = None
        self._update_title()

    def _open_project(self) -> None:
        if not self._confirm_discard():
            return
        path, _ = QFileDialog.getOpenFileName(self, "Abrir diagrama", "", "Diagrama CSV (*.csv)")
        if not path:
            return
        try:
            blocks, arrows, settings, variables = read_csv(path)
        except ProjectFileError as error:
            QMessageBox.critical(self, "No se pudo abrir", str(error))
            return
        warnings = self.editor.load_diagram(blocks, arrows)
        valid = {f.name for f in dataclasses.fields(SimSettings)}
        self._settings = SimSettings(**{k: v for k, v in settings.items() if k in valid})
        self._variables = variables
        self._path = path
        self.editor.undo_stack.setClean()
        self._update_title()
        if warnings:
            show_report(self, "Avisos al abrir", "Algunas conexiones no se cargaron:\n\n" + "\n".join(warnings))

    def _load_example(self, builder) -> None:
        if not self._confirm_discard():
            return
        blocks, arrows, variables, settings = builder()
        self.editor.load_diagram(blocks, arrows)
        self._variables = variables
        self._settings = SimSettings(**settings)
        self._path = None
        self.editor.undo_stack.setClean()
        self._update_title()

    def _edit_parameters(self) -> None:
        dialog = ParametersDialog(self, self._variables)
        if dialog.exec() == ParametersDialog.DialogCode.Accepted and dialog.variables() != self._variables:
            self._variables = dialog.variables()
            self.editor.undo_stack.resetClean()   # el proyecto cambió: marcar como sin guardar
            self._update_title()

    def _save_project(self) -> bool:
        return self._write(self._path) if self._path else self._save_project_as()

    def _save_project_as(self) -> bool:
        start = self._path or "diagrama.csv"
        path, _ = QFileDialog.getSaveFileName(self, "Guardar diagrama", start, "Diagrama CSV (*.csv)")
        if not path:
            return False
        if not path.lower().endswith(".csv"):
            path += ".csv"
        return self._write(path)

    def _write(self, path: str) -> bool:
        blocks, arrows = self.editor.export_diagram()
        try:
            write_csv(path, blocks, arrows, dataclasses.asdict(self._settings), self._variables)
        except OSError as error:
            QMessageBox.critical(self, "No se pudo guardar", str(error))
            return False
        self._path = path
        self.editor.undo_stack.setClean()
        self._update_title()
        return True

    def closeEvent(self, event) -> None:
        if self._confirm_discard():
            event.accept()
        else:
            event.ignore()

    # --- Simulación ----------------------------------------------------------------
    def _open_settings(self) -> bool:
        dialog = SimulationDialog(self, self._settings)
        if dialog.exec() != SimulationDialog.DialogCode.Accepted:
            return False
        self._settings = dialog.settings()
        return True

    def _on_run_requested(self) -> None:
        if not self._open_settings():   # ventana de ajustes: muestreo, método de integración, ventana
            return
        nodes, edges, signs = self.editor.build_graph()
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            result = simulate(nodes, edges, signs, self._settings, self._variables)
        finally:
            QApplication.restoreOverrideCursor()
        if result.errors:
            show_report(self, "Resultado", format_errors(result))
            return
        try:
            from .results_dialog import ResultsDialog   # necesita matplotlib
        except ImportError:
            QMessageBox.warning(self, "Falta matplotlib",
                                "Para ver las gráficas instala matplotlib:\n\n    pip install matplotlib")
            return
        self._results_dialog = ResultsDialog(self, result)
        self._last_results_action.setEnabled(True)
        self._show_last_results()

    def _show_last_results(self) -> None:
        if self._results_dialog is not None:
            self._results_dialog.show()
            self._results_dialog.raise_()
            self._results_dialog.activateWindow()
