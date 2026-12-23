"""Qt desktop interface. Draft controls never write until explicitly committed."""
import sqlite3
from pathlib import Path
from PySide6.QtCore import Qt, QEvent, QTimer
from PySide6.QtGui import QAction, QKeySequence, QPixmap, QShortcut, QImageReader
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QLineEdit, QSlider, QCheckBox, QScrollArea, QGraphicsView,
    QGraphicsScene, QDialog, QPlainTextEdit, QDialogButtonBox, QMessageBox, QFileDialog,
    QInputDialog, QComboBox, QFormLayout, QListWidget, QAbstractItemView)
from . import config
from .session import Session
from .export import export_csv, filename
from .settings import SettingsDialog

class ImageView(QGraphicsView):
    def __init__(self):
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setBackgroundBrush(Qt.GlobalColor.darkGray)
        self.setAccessibleName('Image viewer; wheel zoom, drag pan, double-click fit')
        self.setFocusPolicy(Qt.NoFocus)
        self.item = None
        self.fitted = True
        self.zoom = 1.0
        self.fit_default = True

    def load(self, path):
        self.scene().clear()
        self.item = None
        self.resetTransform()
        reader = QImageReader(str(path))
        reader.setAutoTransform(True)
        image = reader.read()
        if image.isNull():
            self.scene().addText('Image unavailable or unsupported.\nAnnotations remain associated with its frozen relative path.')
        else:
            self.item = self.scene().addPixmap(QPixmap.fromImage(image))
        self.scene().setSceneRect(self.scene().itemsBoundingRect())
        if self.fit_default:
            self.reset_fit()
        else:
            self.fitted = False
            self.zoom = 1.0

    def reset_fit(self):
        self.resetTransform()
        if self.item:
            self.fitInView(self.item, Qt.KeepAspectRatio)
        self.fitted = True
        self.zoom = 1.0

    def wheelEvent(self, event):
        if self.item:
            factor = 1.2 if event.angleDelta().y() > 0 else 1/1.2
            if 0.1 <= self.zoom*factor <= 40:
                self.scale(factor, factor)
                self.zoom *= factor
                self.fitted = False
        event.accept()

    def mouseDoubleClickEvent(self, event):
        self.reset_fit()
        event.accept()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.fitted:
            self.reset_fit()

class NotesDialog(QDialog):
    def __init__(self, text, parent):
        super().__init__(parent)
        self.setWindowTitle('Image notes — Ctrl+Enter to save, Escape to discard')
        self.resize(580, 340)
        layout = QVBoxLayout(self)
        self.editor = QPlainTextEdit(text)
        self.editor.setAccessibleName('Image notes')
        layout.addWidget(self.editor)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        shortcut = QShortcut(QKeySequence('Ctrl+Return'), self)
        shortcut.activated.connect(self.accept)
        self.editor.setFocus()

class NewSessionDialog(QDialog):
    def __init__(self, project, parent):
        super().__init__(parent)
        self.project = project
        self.setWindowTitle('New reviewer session')
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.project_label = QLabel(project['name'])
        form.addRow('Project', self.project_label)
        row = QHBoxLayout()
        for label, callback in [('Open project JSON…', self.open_project), ('Create / edit project…', self.edit_project)]:
            button = QPushButton(label)
            button.clicked.connect(callback)
            row.addWidget(button)
        form.addRow(row)
        self.folder = QLineEdit()
        row = QHBoxLayout()
        row.addWidget(self.folder)
        button = QPushButton('Choose folder…')
        button.clicked.connect(self.choose_folder)
        row.addWidget(button)
        form.addRow('Image folder', row)
        self.reviewer = QLineEdit(project['session']['reviewer_id'])
        form.addRow('Reviewer ID', self.reviewer)
        self.order = QComboBox()
        self.order.addItems(['natural', 'random'])
        self.order.setCurrentText(project.get('ordering', 'natural'))
        form.addRow('Image order', self.order)
        self.recursive = QCheckBox('Include subfolders')
        self.recursive.setChecked(project.get('recursive', False))
        form.addRow(self.recursive)
        layout.addLayout(form)
        layout.addWidget(QLabel('Next, choose where to save the SQLite session. Source images are read only.'))
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def choose_folder(self):
        path = QFileDialog.getExistingDirectory(self, 'Choose any local image folder')
        if path:
            self.folder.setText(path)

    def open_project(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Open project', '', 'JSON (*.json)')
        if path:
            try:
                self.set_project(config.load(path))
            except (ValueError, OSError, TypeError, KeyError) as exc:
                QMessageBox.warning(self, 'Project error', str(exc))

    def set_project(self, project):
        self.project = project
        self.project_label.setText(project['name'])
        self.reviewer.setText(project['session']['reviewer_id'])
        self.order.setCurrentText(project.get('ordering', 'natural'))
        self.recursive.setChecked(project.get('recursive', False))

    def edit_project(self):
        dialog = SettingsDialog(self.project, parent=self)
        if dialog.exec():
            self.set_project(dialog.result_project)

    def accept(self):
        if not self.reviewer.text().strip() or not Path(self.folder.text()).is_dir():
            QMessageBox.warning(self, 'Session details', 'Choose an accessible image folder and enter a reviewer ID.')
            return
        self.project['recursive'] = self.recursive.isChecked()
        super().accept()

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle('Research Image Annotator')
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.resize(1220, 850)
        self.session = None
        self.project = config.validate(config.default_project())
        self.image_index = self.field_index = 0
        self.drafts = {}
        self.note_drafts = {}
        self.editor = self.slider = None
        self.options = []
        self.shortcut_map = {}
        self.render_token = 0
        self.busy = False
        widget = QWidget()
        self.setCentralWidget(widget)
        layout = QVBoxLayout(widget)
        top = QHBoxLayout()
        self.progress = QLabel('Open a project and image folder to start, or resume a saved session.')
        top.addWidget(self.progress, 1)
        self.notes_button = QPushButton('Notes')
        self.notes_button.clicked.connect(self.notes)
        top.addWidget(self.notes_button)
        self.incomplete_button = QPushButton('Review incomplete…')
        self.incomplete_button.clicked.connect(self.review_missing)
        top.addWidget(self.incomplete_button)
        layout.addLayout(top)
        self.filename_label = QLabel()
        self.filename_label.setTextFormat(Qt.PlainText)
        layout.addWidget(self.filename_label)
        self.view = ImageView()
        layout.addWidget(self.view, 1)
        zoom = QHBoxLayout()
        reset = QPushButton('Reset to fit')
        reset.clicked.connect(self.view.reset_fit)
        zoom.addWidget(reset)
        zoom.addWidget(QLabel('Wheel: zoom · Drag: pan · Double-click: fit'), 1)
        layout.addLayout(zoom)
        self.field_label = QLabel('No session')
        self.field_label.setTextFormat(Qt.PlainText)
        self.field_label.setStyleSheet('font-size: 18px; font-weight: 600; padding: 6px;')
        layout.addWidget(self.field_label)
        self.response_area = QScrollArea()
        self.response_area.setWidgetResizable(True)
        self.response_area.setMinimumHeight(150)
        self.response_area.setMaximumHeight(260)
        layout.addWidget(self.response_area)
        self.message = QLabel()
        self.message.setTextFormat(Qt.PlainText)
        self.message.setStyleSheet('color: #a04d00; padding: 4px;')
        layout.addWidget(self.message)
        nav = QHBoxLayout()
        for label, callback in [('← Previous image', lambda: self.change_image(-1)), ('Previous field', lambda: self.traverse(-1)), ('Next field', lambda: self.traverse(1)), ('Next image →', lambda: self.change_image(1)), ('Clear response', self.clear), ('Undo', self.undo)]:
            button = QPushButton(label)
            button.clicked.connect(callback)
            nav.addWidget(button)
        layout.addLayout(nav)
        self.menu('File', [('New session…', 'Ctrl+N', self.new_session), ('Resume session…', 'Ctrl+O', self.resume), ('Export CSV…', 'Ctrl+E', self.export), ('Quit', 'Ctrl+Q', self.close)])
        self.menu('Project', [('Settings…', 'Ctrl+,', self.settings), ('Export project JSON…', '', self.save_project), ('Relink image folder…', '', self.relink)])
        QApplication.instance().installEventFilter(self)
        self.setStyleSheet('QPushButton { padding: 7px 12px; } QLineEdit { padding: 8px; font-size: 16px; } QPushButton:focus, QLineEdit:focus, QSlider:focus, QCheckBox:focus { border: 2px solid #2778bd; }')

    def menu(self, title, items):
        menu = self.menuBar().addMenu(title)
        for label, key, callback in items:
            action = QAction(label, self)
            if key:
                action.setShortcut(key)
            action.triggered.connect(callback)
            menu.addAction(action)

    def failure(self, exc):
        QMessageBox.warning(self, 'Operation failed', str(exc)+'\nCommitted data remains in the session file. Retry the operation after resolving the problem.')

    def persist(self, operation, done=None, busy=True):
        """Report success only after the worker has durably committed the transaction."""
        session = self.session
        if busy:
            self.busy = True
            self.centralWidget().setEnabled(False)
            self.menuBar().setEnabled(False)
            self.statusBar().showMessage('Saving…')
        future = session.submit(operation)
        def poll():
            if self.session is not session:
                return
            if not future.done():
                QTimer.singleShot(10, poll)
                return
            if busy:
                self.busy = False
                self.centralWidget().setEnabled(True)
                self.menuBar().setEnabled(True)
                self.statusBar().showMessage('Saved', 1500)
            try:
                result = future.result()
            except (ValueError, OSError, sqlite3.Error) as exc:
                self.statusBar().showMessage('Save failed — retry required')
                self.failure(exc)
                if busy:
                    self.render()
                return
            if done:
                done(result)
        QTimer.singleShot(0, poll)

    def new_session(self):
        dialog = NewSessionDialog(self.project, self)
        if not dialog.exec():
            return
        suggested = config.safe_name(dialog.project['id'])+'_'+config.safe_name(dialog.reviewer.text())+'.sqlite'
        path, _ = QFileDialog.getSaveFileName(self, 'Save new SQLite session', suggested, 'SQLite session (*.sqlite)')
        if not path:
            return
        try:
            # A session is never replaced; select a fresh name even if the native picker confirmed replacement.
            if Path(path).exists():
                raise ValueError('An existing session cannot be replaced. Choose a new filename or resume it.')
            session = Session.create(path, dialog.project, dialog.folder.text(), dialog.reviewer.text(), dialog.order.currentText() == 'random')
            self.attach(session)
        except (OSError, ValueError, sqlite3.Error) as exc:
            self.failure(exc)

    def resume(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Resume SQLite session', '', 'SQLite session (*.sqlite *.db);;All files (*)')
        if not path:
            return
        try:
            session = Session(path)
            self.attach(session)
            self.check_inventory()
        except (OSError, ValueError, sqlite3.Error, KeyError, TypeError) as exc:
            self.failure(exc)

    def attach(self, session):
        if self.session:
            self.session.close()
        self.session = session
        self.project = session.project
        self.drafts.clear()
        self.note_drafts.clear()
        i, j = session.meta('position')
        self.image_index = max(0, min(i, len(session.images)-1))
        self.field_index = max(0, min(j, len(self.project['fields'])-1))
        self.setWindowTitle(f'{self.project["name"]} — {session.meta("reviewer")} — {session.path}')
        self.render(True)

    @property
    def image(self):
        return self.session.images[self.image_index]

    @property
    def field(self):
        return self.project['fields'][self.field_index]

    @property
    def draft_key(self):
        return self.image['id'], self.field['id']

    def remember(self, touched=False):
        if not self.session:
            return
        saved = self.session.get(self.image['id'], self.field['id'])
        draft = saved
        if self.editor:
            draft = self.editor.text()
            if draft == '' and saved is None:
                draft = None
        elif self.field['type'] == 'multi':
            if not touched and self.draft_key not in self.drafts:
                return
            draft = [o for o, b in self.options if b.isChecked()]
        elif self.slider and self.slider_dirty:
            draft = self.scale[self.slider.value()]
        if draft == saved:
            self.drafts.pop(self.draft_key, None)
        else:
            self.drafts[self.draft_key] = draft

    def render(self, image_changed=False):
        if not self.session:
            return
        self.render_token += 1
        self.editor = self.slider = None
        self.options = []
        self.shortcut_map = {}
        self.message.clear()
        if image_changed:
            self.view.fit_default = self.project['display']['fit']
            self.view.load(Path(self.session.meta('folder')) / self.image['path'])
        self.filename_label.setText(self.image['path'] if self.project['display']['filenames'] else '')
        missing = self.session.missing()
        complete = len(self.session.images)-len({i for i, _ in missing})
        self.progress.setText(f'Image {self.image_index+1} / {len(self.session.images)}'+(f'   ·   {complete} complete   ·   Reviewer: {self.session.meta("reviewer")}' if self.project['display']['progress'] else ''))
        f = self.field
        committed = self.session.get(self.image['id'], f['id'])
        value = self.drafts.get(self.draft_key, committed)
        state = 'draft · not saved' if self.draft_key in self.drafts else ('missing' if committed is None else 'saved')
        self.field_label.setText(f'{self.field_index+1} / {len(self.project["fields"])}   {f["label"]}   ·   {"required" if f.get("required") else "optional"}   ·   {state}')
        body = QWidget()
        box = QVBoxLayout(body)
        kind = f['type']
        focus = body
        if kind in ('single', 'multi'):
            keys = f.get('shortcuts', list('1234567890')[:len(f['options'])])
            for i, option in enumerate(f['options']):
                key = keys[i] if i < len(keys) else ''
                label = (f'[{key}] ' if key else '') + (option if self.project['display']['options'] else f'Option {i+1}')
                button = QCheckBox(label) if kind == 'multi' else QPushButton(label)
                button.setAccessibleName(option)
                button.setCheckable(True)
                button.setChecked(option in (value or []) if kind == 'multi' else value == option)
                if kind == 'single':
                    button.clicked.connect(lambda checked=False, v=option: self.commit(v, True))
                else:
                    button.toggled.connect(self.mark_draft)
                box.addWidget(button)
                self.options.append((option, button))
                if key:
                    self.shortcut_map[QKeySequence(key).toString()] = i
            focus = self.options[0][1]
        elif kind == 'rating':
            self.scale = config.rating_values(f)
            if f.get('style', 'slider') == 'buttons':
                for v in self.scale:
                    button = QPushButton(v)
                    button.setCheckable(True)
                    button.setChecked(v == value)
                    button.clicked.connect(lambda checked=False, v=v: self.commit(v, True))
                    box.addWidget(button)
                    if focus is body:
                        focus = button
            else:
                self.slider = QSlider(Qt.Horizontal)
                self.slider.setRange(0, len(self.scale)-1)
                self.slider.setValue(self.scale.index(value) if value in self.scale else 0)
                self.slider.setAccessibleName(f['label'])
                self.slider_dirty = value is not None
                self.scale_label = QLabel('No response — adjust then press Enter' if value is None else str(value))
                self.slider.valueChanged.connect(self.slider_change)
                self.slider.sliderPressed.connect(self.slider_touch)
                box.addWidget(self.scale_label)
                box.addWidget(self.slider)
                focus = self.slider
        else:
            self.editor = QLineEdit('' if value is None else str(value))
            self.editor.setAccessibleName(f['label'])
            self.editor.setPlaceholderText('Type a number' if kind == 'numeric' else 'Type annotation text')
            self.editor.textEdited.connect(self.mark_draft)
            self.editor.returnPressed.connect(self.confirm)
            box.addWidget(self.editor)
            focus = self.editor
            if kind == 'numeric':
                box.addWidget(QLabel(f'{"Whole numbers" if f.get("integer") else "Decimal numbers"} · minimum: {f.get("min", "none")} · maximum: {f.get("max", "none")}'))
        if kind in ('multi', 'numeric', 'text') or self.slider:
            button = QPushButton('Confirm and continue (Enter)')
            button.clicked.connect(self.confirm)
            box.addWidget(button)
        box.addStretch()
        old = self.response_area.takeWidget()
        if old:
            old.deleteLater()
        self.response_area.setWidget(body)
        body.setFocusPolicy(Qt.StrongFocus)
        focus.setFocus(Qt.OtherFocusReason)
        # Reapply focus after modal/file dialogs unwind, but never focus an obsolete control.
        token = self.render_token
        QTimer.singleShot(0, lambda: focus.setFocus(Qt.OtherFocusReason) if token == self.render_token and not QApplication.activeModalWidget() else None)
        session, i, j = self.session, self.image_index, self.field_index
        self.persist(lambda: session.navigate(i, j), busy=False)

    def mark_draft(self, *args):
        self.remember(touched=True)
        state = 'draft · not saved' if self.draft_key in self.drafts else ('missing' if self.session.get(self.image['id'], self.field['id']) is None else 'saved')
        self.field_label.setText(f'{self.field_index+1} / {len(self.project["fields"])}   {self.field["label"]}   ·   {state}')

    def slider_touch(self):
        self.slider_change(self.slider.value())

    def slider_change(self, value):
        self.slider_dirty = True
        self.scale_label.setText(self.scale[value]+' · Enter to save')
        self.mark_draft()

    def commit(self, value, immediate=False):
        if not self.session or self.busy:
            return
        try:
            value = config.response(self.field, value) if value is not None else None
        except ValueError as exc:
            self.message.setText(str(exc))
            return
        session, image, fid = self.session, self.image['id'], self.field['id']
        self.persist(lambda: session.commit(image, fid, value), lambda _: self.after_commit(immediate))

    def after_commit(self, immediate):
        self.drafts.pop(self.draft_key, None)
        if self.field.get('required') and self.session.get(self.image['id'], self.field['id']) is None:
            self.render()
            self.message.setText('A blank value remains missing. Enter a response to complete this required field.')
            return
        if not immediate or self.project['controls']['auto_advance']:
            if self.field_index < len(self.project['fields'])-1 or self.project['controls']['auto_image']:
                self.traverse(1, remember=False)
                return
        self.render()

    def confirm(self):
        if not self.session:
            return
        if self.editor:
            self.commit(self.editor.text())
        elif self.field['type'] == 'multi':
            self.commit([o for o, b in self.options if b.isChecked()])
        elif self.slider:
            if not self.slider_dirty:
                self.message.setText('Adjust the slider to choose a response before confirming.')
                return
            self.commit(self.scale[self.slider.value()])

    def traverse(self, delta, remember=True):
        if not self.session:
            return
        if remember:
            self.remember()
        previous = self.image_index
        target = self.field_index+delta
        if target >= len(self.project['fields']):
            if self.image_index < len(self.session.images)-1:
                self.image_index += 1
                target = self.session.first_field(self.image_index)
            else:
                target = len(self.project['fields'])-1
        elif target < 0:
            if self.image_index > 0:
                self.image_index -= 1
                target = len(self.project['fields'])-1
            else:
                target = 0
        self.field_index = target
        self.render(previous != self.image_index)

    def change_image(self, delta):
        if not self.session:
            return
        self.remember()
        previous = self.image_index
        self.image_index = max(0, min(self.image_index+delta, len(self.session.images)-1))
        if previous != self.image_index:
            self.field_index = self.session.first_field(self.image_index)
        self.render(previous != self.image_index)

    def clear(self):
        if self.session and not self.busy:
            session, image, fid = self.session, self.image['id'], self.field['id']
            def done(_):
                self.drafts.pop(self.draft_key, None)
                self.render()
            self.persist(lambda: session.commit(image, fid, None), done)

    def undo(self):
        if self.session and not self.busy:
            def done(changed):
                if changed:
                    image, field = changed
                    previous = self.image_index
                    self.image_index = next(i for i, im in enumerate(self.session.images) if im['id'] == image)
                    self.field_index = next(j for j, f in enumerate(self.project['fields']) if f['id'] == field)
                    self.drafts.pop((image, field), None)
                    self.render(previous != self.image_index)
                else:
                    self.render()
            self.persist(self.session.undo, done)

    def notes(self):
        if not self.session:
            return
        self.remember()
        dialog = NotesDialog(self.note_drafts.get(self.image['id'], self.session.note(self.image['id'])), self)
        if dialog.exec():
            self.activateWindow()
            session, image, text = self.session, self.image['id'], dialog.editor.toPlainText()
            self.note_drafts[image] = text
            def done(_):
                self.note_drafts.pop(image, None)
                self.render()
            self.persist(lambda: session.save_note(image, text), done)
        else:
            self.note_drafts.pop(self.image['id'], None)
            self.activateWindow()
            self.render()

    def eventFilter(self, obj, event):
        if event.type() != QEvent.KeyPress or not self.session or QApplication.activeModalWidget() or QApplication.activePopupWidget() or not self.isActiveWindow():
            return super().eventFilter(obj, event)
        if self.busy:
            return True
        if event.key() in (Qt.Key_Tab, Qt.Key_Backtab):
            self.traverse(-1 if event.key() == Qt.Key_Backtab or event.modifiers() & Qt.ShiftModifier else 1)
            return True
        focused = QApplication.focusWidget()
        editing = isinstance(focused, (QLineEdit, QPlainTextEdit))
        combination = event.keyCombination().toCombined()
        if Qt.Key_0 <= event.key() <= Qt.Key_9:
            # Num Lock digits share category bindings with the top number row.
            combination &= ~Qt.KeypadModifier.value
        sequence = QKeySequence(combination).toString()
        if editing:
            # Native cursor, selection, clipboard, number keypad and undo work normally.
            return super().eventFilter(obj, event)
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            if self.field['type'] in ('multi', 'numeric', 'text') or self.slider:
                self.confirm()
                return True
        if self.slider and event.key() in (Qt.Key_Up, Qt.Key_Down):
            self.slider.setValue(max(0, min(self.slider.maximum(), self.slider.value()+(1 if event.key() == Qt.Key_Up else -1))))
            self.slider_touch()
            return True
        actions = {'previous_image': lambda: self.change_image(-1), 'next_image': lambda: self.change_image(1), 'notes': self.notes, 'clear': self.clear, 'undo': self.undo}
        for action, key in self.project['controls']['bindings'].items():
            if sequence == QKeySequence(key).toString():
                actions[action]()
                return True
        if sequence in self.shortcut_map:
            option, button = self.options[self.shortcut_map[sequence]]
            if self.field['type'] == 'single':
                self.commit(option, True)
            else:
                button.toggle()
            return True
        return super().eventFilter(obj, event)

    def settings(self):
        if self.session:
            self.remember()
        dialog = SettingsDialog(self.project, bool(self.session and self.session.meta('started')), self)
        dialog.recursive.setEnabled(not bool(self.session))
        if dialog.exec():
            changed_schema = config.schema(self.project) != config.schema(dialog.result_project)
            def done(_=None):
                self.project = dialog.result_project
                if self.session:
                    self.field_index = min(self.field_index, len(self.project['fields'])-1)
                    if changed_schema:
                        self.drafts.clear()
                    self.render(True)
            if self.session:
                session = self.session
                self.persist(lambda: session.update_project(dialog.result_project), done)
            else:
                done()

    def save_project(self):
        path, _ = QFileDialog.getSaveFileName(self, 'Export reusable project JSON', config.safe_name(self.project['id'])+'.json', 'JSON (*.json)')
        if path:
            try:
                config.save(path, self.project)
            except (OSError, ValueError) as exc:
                self.failure(exc)

    def check_inventory(self):
        try:
            missing, added = self.session.inventory()
            if missing or added:
                QMessageBox.warning(self, 'Image folder changed', f'{len(missing)} indexed files missing; {len(added)} new files ignored.\nThe frozen index and responses are retained. Use Project → Relink image folder for a moved folder.\n\n'+ '\n'.join(['Missing: '+p for p in missing[:10]]+['New: '+p for p in added[:10]]))
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, 'Image folder unavailable', str(exc)+'\nUse Project → Relink image folder to locate it.')

    def relink(self):
        if not self.session:
            return
        folder = QFileDialog.getExistingDirectory(self, 'Locate moved image folder')
        if folder:
            def done(_):
                self.render(True)
                self.check_inventory()
            session = self.session
            self.persist(lambda: session.relink(folder), done)

    def review_missing(self):
        if not self.session:
            return
        missing = self.session.missing()
        if not missing:
            QMessageBox.information(self, 'Review complete', 'All required fields are complete.')
            return
        dialog = QDialog(self)
        dialog.setWindowTitle('Incomplete review — choose a missing field')
        dialog.resize(580, 420)
        layout = QVBoxLayout(dialog)
        items = QListWidget()
        hide_names = not self.project['display']['filenames']
        items.addItems([f'Image {i+1}'+('' if hide_names else ' · '+self.session.images[i]['path'])+' · '+self.project['fields'][j]['label'] for i, j in missing])
        items.setCurrentRow(0)
        layout.addWidget(items)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        items.itemDoubleClicked.connect(lambda item: dialog.accept())
        layout.addWidget(buttons)
        if dialog.exec() and items.currentRow() >= 0:
            self.remember()
            previous = self.image_index
            self.image_index, self.field_index = missing[items.currentRow()]
            self.render(previous != self.image_index)

    def export(self):
        if not self.session:
            return
        missing = self.session.missing()
        incomplete = len({i for i, _ in missing})
        dialog = QMessageBox(self)
        dialog.setWindowTitle('Export review')
        dialog.setText(f'{len(self.session.images)-incomplete} complete images; {incomplete} incomplete images; {len(missing)} missing required responses.\nEvery indexed image is exported. Draft edits are not exported.')
        jump = dialog.addButton('Review missing', QMessageBox.ActionRole) if missing else None
        export_button = dialog.addButton('Export incomplete' if missing else 'Export CSV', QMessageBox.AcceptRole) if not missing or self.project['session']['allow_incomplete'] else None
        dialog.addButton(QMessageBox.Cancel)
        dialog.exec()
        if jump and dialog.clickedButton() == jump:
            self.review_missing()
            return
        if not export_button or dialog.clickedButton() != export_button:
            return
        suggested = str(Path(self.project['session']['output_directory'] or self.session.path.parent) / filename(self.session))
        path, _ = QFileDialog.getSaveFileName(self, 'Export CSV (reviewer ID included in filename)', suggested, 'CSV (*.csv)')
        if not path:
            return
        # Preserve the naming invariant even when a custom destination filename is entered.
        if config.safe_name(self.session.meta('reviewer')) not in Path(path).stem or config.safe_name(self.project['id']) not in Path(path).stem:
            QMessageBox.warning(self, 'Export filename', 'Filename must include the sanitized project ID and reviewer ID: '+filename(self.session))
            return
        try:
            export_csv(self.session, path, overwrite=Path(path).exists())
            self.statusBar().showMessage('Exported '+path, 10000)
        except (OSError, sqlite3.Error) as exc:
            self.failure(exc)

    def closeEvent(self, event):
        self.render_token += 1
        QApplication.instance().removeEventFilter(self)
        if self.session:
            self.session.close()
            self.session = None
        event.accept()

def main():
    app = QApplication([])
    app.setApplicationName('Research Image Annotator')
    window = MainWindow()
    window.show()
    return app.exec()
