import copy
import json
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QTabWidget, QWidget, QFormLayout,
    QLineEdit, QComboBox, QCheckBox, QListWidget, QPushButton, QPlainTextEdit, QDialogButtonBox,
    QMessageBox, QFileDialog, QKeySequenceEdit, QLabel)
from . import config

class SettingsDialog(QDialog):
    def __init__(self, project, locked=False, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Project settings')
        self.resize(760, 650)
        self.project = copy.deepcopy(project)
        self.locked = locked
        self.current = -1
        layout = QVBoxLayout(self)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)
        fields = QWidget()
        outer = QVBoxLayout(fields)
        identity = QFormLayout()
        self.project_id = QLineEdit(project['id'])
        self.project_name = QLineEdit(project['name'])
        identity.addRow('Project ID', self.project_id)
        identity.addRow('Project name', self.project_name)
        outer.addLayout(identity)
        self.field_area = QWidget()
        fl = QHBoxLayout(self.field_area)
        left = QVBoxLayout()
        self.list = QListWidget()
        left.addWidget(self.list)
        actions = QHBoxLayout()
        for text, callback in [('Add', self.add), ('Remove', self.remove), ('↑', lambda: self.move(-1)), ('↓', lambda: self.move(1))]:
            button = QPushButton(text)
            button.clicked.connect(callback)
            actions.addWidget(button)
        left.addLayout(actions)
        fl.addLayout(left, 1)
        form = QFormLayout()
        self.fid, self.label = QLineEdit(), QLineEdit()
        self.kind = QComboBox()
        self.kind.addItems(config.TYPES)
        self.required = QCheckBox('Required')
        self.category_options = QPlainTextEdit()
        self.category_options.setPlaceholderText('One category label per line')
        self.category_options.setMaximumHeight(140)
        self.category_keys = QLineEdit()
        self.category_keys.setPlaceholderText('Optional: 1, 2, 3, …, A, S')
        self.minimum, self.maximum, self.interval = QLineEdit(), QLineEdit(), QLineEdit()
        self.minimum.setPlaceholderText('Optional for numeric entry')
        self.maximum.setPlaceholderText('Optional for numeric entry')
        self.integer = QCheckBox('Whole numbers only')
        self.style = QComboBox()
        self.style.addItems(['slider', 'buttons'])
        form.addRow('Stable ID', self.fid)
        form.addRow('Label', self.label)
        form.addRow('Input type', self.kind)
        form.addRow(self.required)
        self.type_widgets = []
        for label, widget, kinds in [('Categories', self.category_options, ('single', 'multi')), ('Category shortcuts', self.category_keys, ('single', 'multi')), ('Minimum', self.minimum, ('rating', 'numeric')), ('Maximum', self.maximum, ('rating', 'numeric')), ('Interval', self.interval, ('rating',)), ('Rating display', self.style, ('rating',)), ('Numeric entry', self.integer, ('numeric',))]:
            form.addRow(label, widget)
            self.type_widgets.append((form.labelForField(widget), widget, kinds))
        self.kind.currentTextChanged.connect(self.type_changed)
        fl.addLayout(form, 2)
        outer.addWidget(self.field_area)
        if locked:
            outer.addWidget(QLabel('Fields are locked because annotation has begun. Use a new session for a different schema.'))
            self.field_area.setEnabled(False)
        self.tabs.addTab(fields, 'Annotation fields')
        self.display_checks = {}
        display, df = self.tab('Display')
        for key, text in [('filenames', 'Show filenames'), ('options', 'Show option labels (shortcuts remain visible)'), ('progress', 'Show completion progress'), ('fit', 'Fit images to window')]:
            box = QCheckBox(text)
            box.setChecked(project['display'].get(key, True))
            self.display_checks[key] = box
            df.addRow(box)
        controls, cf = self.tab('Controls')
        self.key_edits = {}
        for action, key in project['controls']['bindings'].items():
            edit = QKeySequenceEdit(QKeySequence(key))
            self.key_edits[action] = edit
            cf.addRow(action.replace('_', ' ').title(), edit)
        self.advance = QCheckBox('Automatically advance after immediate category / rating button commit')
        self.advance.setChecked(project['controls']['auto_advance'])
        self.auto_image = QCheckBox('Automatically move to next image after last field commit')
        self.auto_image.setChecked(project['controls']['auto_image'])
        cf.addRow(self.advance)
        cf.addRow(self.auto_image)
        self.field_key_edits = {}
        for f in project['fields']:
            if f['type'] in ('single', 'multi'):
                edit = QLineEdit(', '.join(f.get('shortcuts', list('1234567890')[:len(f['options'])])))
                self.field_key_edits[f['id']] = edit
                cf.addRow(f'{f["label"]} category keys', edit)
        cf.addRow(QLabel('Tab / Shift+Tab, Enter, Up / Down and application menu shortcuts are reserved.\nPrintable shortcuts are suspended while typing.'))
        session, sf = self.tab('Session / export')
        self.reviewer = QLineEdit(project['session']['reviewer_id'])
        self.output = QLineEdit(project['session']['output_directory'])
        self.convention = QLineEdit(project['session']['filename_convention'])
        self.incomplete = QCheckBox('Allow export of incomplete reviews after confirmation')
        self.incomplete.setChecked(project['session']['allow_incomplete'])
        self.order = QComboBox()
        self.order.addItems(['natural', 'random'])
        self.order.setCurrentText(project.get('ordering', 'natural'))
        self.recursive = QCheckBox('Include subfolders for new sessions')
        self.recursive.setChecked(project.get('recursive', False))
        for label, widget in [('Default reviewer ID', self.reviewer), ('Default export directory', self.output), ('CSV filename convention', self.convention), ('Initial ordering', self.order)]:
            sf.addRow(label, widget)
        sf.addRow(self.incomplete)
        sf.addRow(self.recursive)
        sf.addRow(QLabel('Folder, reviewer and image ordering in an existing session remain fixed.'))
        self.recursive.setEnabled(not locked)
        bar = QHBoxLayout()
        for text, callback in [('Import JSON…', self.import_json), ('Export JSON…', self.export_json)]:
            button = QPushButton(text)
            button.clicked.connect(callback)
            bar.addWidget(button)
        bar.addStretch()
        layout.addLayout(bar)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.list.currentRowChanged.connect(self.select)
        self.refresh(0)

    def tab(self, name):
        widget = QWidget()
        form = QFormLayout(widget)
        self.tabs.addTab(widget, name)
        return widget, form

    def store_field(self):
        if self.current >= 0 and not self.locked:
            kind = self.kind.currentText()
            details = {}
            if kind in ('single', 'multi'):
                details['options'] = [line.strip() for line in self.category_options.toPlainText().splitlines() if line.strip()]
                if self.category_keys.text().strip():
                    details['shortcuts'] = [key.strip() for key in self.category_keys.text().split(',')]
            if kind in ('rating', 'numeric'):
                details.update({key: widget.text().strip() or None for key, widget in [('min', self.minimum), ('max', self.maximum)]})
            if kind == 'rating':
                details.update(interval=self.interval.text().strip(), style=self.style.currentText())
            if kind == 'numeric':
                details['integer'] = self.integer.isChecked()
            self.project['fields'][self.current] = {**details, 'id': self.fid.text(), 'label': self.label.text(), 'type': self.kind.currentText(), 'required': self.required.isChecked()}

    def type_changed(self, kind):
        for label, widget, kinds in self.type_widgets:
            label.setVisible(kind in kinds)
            widget.setVisible(kind in kinds)

    def select(self, row):
        previous = self.current
        try:
            self.store_field()
        except (ValueError, TypeError) as exc:
            QMessageBox.warning(self, 'Invalid field settings', str(exc))
            self.list.blockSignals(True)
            self.list.setCurrentRow(previous)
            self.list.blockSignals(False)
            return
        self.current = row
        if row < 0:
            return
        f = self.project['fields'][row]
        self.fid.setText(f['id'])
        self.label.setText(f['label'])
        self.kind.setCurrentText(f['type'])
        self.required.setChecked(f.get('required', False))
        self.category_options.setPlainText('\n'.join(f.get('options', [])))
        self.category_keys.setText(', '.join(f.get('shortcuts', [])))
        self.minimum.setText(str(f['min']) if f.get('min') is not None else ('1' if f['type'] != 'numeric' else ''))
        self.maximum.setText(str(f['max']) if f.get('max') is not None else ('5' if f['type'] != 'numeric' else ''))
        self.interval.setText(str(f.get('interval', 1)))
        self.style.setCurrentText(f.get('style', 'slider'))
        self.integer.setChecked(f.get('integer', False))
        self.type_changed(f['type'])

    def refresh(self, row):
        self.current = -1
        self.list.blockSignals(True)
        self.list.clear()
        self.list.addItems([f['label'] for f in self.project['fields']])
        self.list.blockSignals(False)
        self.list.setCurrentRow(row)

    def add(self):
        try:
            self.store_field()
            number = len(self.project['fields'])+1
            ids = {f['id'] for f in self.project['fields']}
            while f'field_{number}' in ids:
                number += 1
            self.project['fields'].append({'id': f'field_{number}', 'label': f'Field {number}', 'type': 'text', 'required': False})
            self.refresh(len(self.project['fields'])-1)
        except ValueError as exc:
            QMessageBox.warning(self, 'Invalid field settings', str(exc))

    def remove(self):
        if self.current >= 0:
            del self.project['fields'][self.current]
            self.refresh(min(self.current, len(self.project['fields'])-1))

    def move(self, delta):
        try:
            self.store_field()
            row = self.current
            dest = row+delta
            if row >= 0 and 0 <= dest < len(self.project['fields']):
                self.project['fields'][row], self.project['fields'][dest] = self.project['fields'][dest], self.project['fields'][row]
                self.refresh(dest)
        except ValueError as exc:
            QMessageBox.warning(self, 'Invalid field settings', str(exc))

    def collect(self):
        self.store_field()
        p = copy.deepcopy(self.project)
        p.update(id=self.project_id.text(), name=self.project_name.text())
        p['display'] = {k: v.isChecked() for k, v in self.display_checks.items()}
        p['controls'] = {'bindings': {k: e.keySequence().toString(QKeySequence.PortableText) for k, e in self.key_edits.items()}, 'auto_advance': self.advance.isChecked(), 'auto_image': self.auto_image.isChecked()}
        for f in p['fields']:
            edit = self.field_key_edits.get(f['id'])
            if edit and edit.isModified():
                f['shortcuts'] = [k.strip() for k in edit.text().split(',')] if edit.text().strip() else []
        p['session'] = {'reviewer_id': self.reviewer.text(), 'output_directory': self.output.text(), 'filename_convention': self.convention.text(), 'allow_incomplete': self.incomplete.isChecked()}
        p['ordering'] = self.order.currentText()
        p['recursive'] = self.recursive.isChecked()
        return config.validate(p)

    def accept(self):
        try:
            self.result_project = self.collect()
            super().accept()
        except (ValueError, TypeError, KeyError) as exc:
            QMessageBox.warning(self, 'Invalid project', str(exc))

    def import_json(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Import project', '', 'JSON (*.json)')
        if not path:
            return
        try:
            p = config.load(path)
            if not self.field_area.isEnabled() and config.schema(p) != config.schema(self.project):
                raise ValueError('Fields are locked in this session. Import this project in a new session.')
            replacement = SettingsDialog(p, not self.field_area.isEnabled(), self)
            if replacement.exec():
                self.result_project = replacement.result_project
                super().accept()
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, 'Import failed', str(exc))

    def export_json(self):
        try:
            p = self.collect()
            path, _ = QFileDialog.getSaveFileName(self, 'Export project', p['id']+'.json', 'JSON (*.json)')
            if path:
                config.save(path, p)
        except (ValueError, OSError, TypeError) as exc:
            QMessageBox.warning(self, 'Export failed', str(exc))
