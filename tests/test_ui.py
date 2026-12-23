"""Real Qt widget and event tests, runnable without a display server."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
try:
    from PySide6.QtCore import Qt, QTimer, QPoint, QPointF, QCoreApplication, QEvent
    from PySide6.QtGui import QImage, QWheelEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from annotator.ui import MainWindow, NotesDialog
    from annotator.settings import SettingsDialog
    QT_AVAILABLE = True
except ImportError:
    QT_AVAILABLE = False
from annotator.session import Session
from tests.test_core import all_fields

@unittest.skipUnless(QT_AVAILABLE, 'Install requirements.txt to run Qt tests')
class UITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    @classmethod
    def tearDownClass(cls):
        # Dispose Qt before Python tears down modules and worker infrastructure.
        cls.app.closeAllWindows()
        cls.app.processEvents()
        cls.app.quit()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.folder = self.root/'images'
        self.folder.mkdir()
        im = QImage(160, 100, QImage.Format_RGB32)
        im.fill(Qt.GlobalColor.darkCyan)
        for n in range(3):
            im.save(str(self.folder/f'image_{n}.png'))
        self.session = Session.create(self.root/'session.sqlite', all_fields(), self.folder, 'reviewer')
        self.window = MainWindow()
        self.window.show()
        self.window.activateWindow()
        self.window.attach(self.session)
        self.app.processEvents()

    def tearDown(self):
        self.window.close()
        self.app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.tmp.cleanup()

    def key(self, key, modifier=None):
        QTest.keyClick(self.app.focusWidget() or self.window, key, Qt.NoModifier if modifier is None else modifier)
        self.settle()

    def settle(self):
        for _ in range(200):
            self.app.processEvents()
            if not self.window.busy:
                break
            QTest.qWait(10)
        self.app.processEvents()
        self.assertFalse(self.window.busy, 'Persistence did not finish')

    def field(self, index):
        self.window.remember()
        self.window.field_index = index
        self.window.render()
        self.app.processEvents()

    def test_single_shortcut_multi_toggle_commit_and_focus(self):
        self.key(Qt.Key_1)
        self.assertEqual(self.session.get(self.session.images[0]['id'], 'category'), 'Yes')
        self.assertEqual(self.window.field_index, 1)
        self.key(Qt.Key_2)
        self.assertIsNone(self.session.get(self.session.images[0]['id'], 'tags'))
        self.key(Qt.Key_Return)
        self.assertEqual(self.session.get(self.session.images[0]['id'], 'tags'), ['B'])
        self.assertEqual(self.window.field_index, 2)
        self.assertEqual(self.app.focusWidget(), self.window.slider)

    def test_keypad_digits_share_category_shortcuts_with_top_row(self):
        self.key(Qt.Key_2, Qt.KeypadModifier)
        self.assertEqual(self.session.get(self.window.image['id'], 'category'), 'No')
        self.assertEqual(self.window.field_index, 1)
        self.key(Qt.Key_1)
        self.key(Qt.Key_2, Qt.KeypadModifier)
        self.assertIsNone(self.session.get(self.window.image['id'], 'tags'))
        self.key(Qt.Key_Return, Qt.KeypadModifier)
        self.assertEqual(self.session.get(self.window.image['id'], 'tags'), ['A', 'B'])

    def test_tab_skip_reverse_and_image_navigation(self):
        self.key(Qt.Key_Tab)
        self.assertIsNone(self.session.get(self.session.images[0]['id'], 'category'))
        self.assertEqual(self.window.field_index, 1)
        self.key(Qt.Key_Backtab)
        self.assertEqual(self.window.field_index, 0)
        self.field(4)
        self.key(Qt.Key_Tab)
        self.assertEqual((self.window.image_index, self.window.field_index), (1, 0))
        self.key(Qt.Key_Backtab)
        self.assertEqual((self.window.image_index, self.window.field_index), (0, 4))

    def test_slider_starts_missing_steps_and_commit(self):
        self.field(2)
        self.key(Qt.Key_Return)
        self.assertIsNone(self.session.get(self.window.image['id'], 'rating'))
        self.assertEqual(self.window.field_index, 2)
        self.key(Qt.Key_Up)
        self.assertEqual(self.window.slider.value(), 1)
        self.assertIsNone(self.session.get(self.window.image['id'], 'rating'))
        self.key(Qt.Key_Return)
        self.assertEqual(self.session.get(self.window.image['id'], 'rating'), '0.1')
        self.assertEqual(self.window.field_index, 3)

    def test_numeric_and_text_keys_not_global_shortcuts(self):
        self.field(3)
        QTest.keyClicks(self.window.editor, '-1.234567890123456789')
        self.key(Qt.Key_2, Qt.KeypadModifier)
        self.assertEqual(self.window.editor.text(), '-1.2345678901234567892')
        self.key(Qt.Key_Return)
        self.assertEqual(self.session.get(self.window.image['id'], 'number'), '-1.2345678901234567892')
        self.assertEqual(self.window.field_index, 4)
        QTest.keyClicks(self.window.editor, 'N 123, plain text!')
        self.key(Qt.Key_Left)
        self.assertEqual(self.window.image_index, 0)
        self.key(Qt.Key_Return)
        self.assertEqual(self.session.get(self.session.images[0]['id'], 'text'), 'N 123, plain text!')
        self.assertEqual(self.window.image_index, 1)

    def test_numeric_invalid_keeps_focus_and_drafts_survive_navigation(self):
        self.field(3)
        QTest.keyClicks(self.window.editor, 'NaN')
        self.key(Qt.Key_Return)
        self.assertEqual(self.window.field_index, 3)
        self.assertIsNone(self.session.get(self.window.image['id'], 'number'))
        self.assertTrue(self.window.message.text())
        self.key(Qt.Key_Tab)
        self.key(Qt.Key_Backtab)
        self.assertEqual(self.window.editor.text(), 'NaN')

    def test_click_selection_clear_and_undo(self):
        QTest.mouseClick(self.window.options[1][1], Qt.LeftButton)
        self.settle()
        self.assertEqual(self.session.get(self.window.image['id'], 'category'), 'No')
        self.field(0)
        self.key(Qt.Key_Backspace)
        self.assertIsNone(self.session.get(self.window.image['id'], 'category'))
        self.key(Qt.Key_Z, Qt.ControlModifier)
        self.assertEqual(self.session.get(self.window.image['id'], 'category'), 'No')

    def test_notes_save_cancel_restore_focus(self):
        self.field(3)
        QTest.keyClicks(self.window.editor, '42')
        image = self.window.image['id']
        def save():
            dialog = self.app.activeModalWidget()
            self.assertIsInstance(dialog, NotesDialog)
            QTest.keyClicks(dialog.editor, 'N 123 notes')
            QTest.keyClick(dialog.editor, Qt.Key_Return, Qt.ControlModifier)
        QTimer.singleShot(20, save)
        self.window.notes()
        self.settle()
        self.assertEqual(self.session.note(image), 'N 123 notes')
        self.assertEqual(self.window.editor.text(), '42')
        self.assertEqual(self.app.focusWidget(), self.window.editor)
        def cancel():
            dialog = self.app.activeModalWidget()
            QTest.keyClicks(dialog.editor, 'discard')
            QTest.keyClick(dialog.editor, Qt.Key_Escape)
        QTimer.singleShot(20, cancel)
        self.window.notes()
        self.assertEqual(self.session.note(image), 'N 123 notes')

    def test_zoom_wheel_pan_reset_on_image_change(self):
        view = self.window.view
        event = QWheelEvent(QPointF(80, 50), QPointF(80, 50), QPoint(0, 0), QPoint(0, 120), Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
        self.app.sendEvent(view.viewport(), event)
        self.assertGreater(view.zoom, 1)
        QTest.mousePress(view.viewport(), Qt.LeftButton, pos=QPoint(80, 50))
        QTest.mouseMove(view.viewport(), QPoint(100, 60))
        QTest.mouseRelease(view.viewport(), Qt.LeftButton, pos=QPoint(100, 60))
        self.window.change_image(1)
        self.assertEqual(view.zoom, 1)
        self.assertTrue(view.fitted)
        self.app.sendEvent(view.viewport(), event)
        QTest.mouseDClick(view.viewport(), Qt.LeftButton, pos=QPoint(80, 50))
        self.assertTrue(view.fitted)

    def test_rating_buttons_and_empty_multi(self):
        self.field(1)
        self.key(Qt.Key_Return)
        self.assertEqual(self.session.get(self.window.image['id'], 'tags'), [])
        # A separate session is needed to alter scale presentation after beginning annotation.
        self.window.close()
        p = all_fields()
        p['fields'][2]['style'] = 'buttons'
        self.session = Session.create(self.root/'buttons.sqlite', p, self.folder, 'R2')
        self.window = MainWindow()
        self.window.show()
        self.window.activateWindow()
        self.window.attach(self.session)
        self.field(2)
        from PySide6.QtWidgets import QPushButton
        button = next(b for b in self.window.response_area.widget().findChildren(QPushButton) if b.text() == '0.3')
        QTest.mouseClick(button, Qt.LeftButton)
        self.settle()
        self.assertEqual(self.session.get(self.window.image['id'], 'rating'), '0.3')

    def test_settings_all_types_roundtrip(self):
        dialog = SettingsDialog(self.session.project, parent=self.window)
        for row in range(5):
            dialog.list.setCurrentRow(row)
        self.assertEqual(dialog.collect(), self.session.project)
        dialog.deleteLater()

    def test_incomplete_jump_and_explicit_export(self):
        from PySide6.QtWidgets import QListWidget, QDialog, QMessageBox
        def choose_missing():
            dialog = self.app.activeModalWidget()
            dialog.findChild(QListWidget).setCurrentRow(2)
            dialog.accept()
        QTimer.singleShot(20, choose_missing)
        self.window.review_missing()
        self.app.processEvents()
        self.assertEqual((self.window.image_index, self.window.field_index), (0, 2))
        destination = self.root/'research_reviewer_annotations.csv'
        def approve_incomplete():
            dialog = self.app.activeModalWidget()
            button = next(b for b in dialog.buttons() if b.text() == 'Export incomplete')
            button.click()
        QTimer.singleShot(20, approve_incomplete)
        with patch('annotator.ui.QFileDialog.getSaveFileName', return_value=(str(destination), 'CSV (*.csv)')):
            self.window.export()
        import csv
        with destination.open(encoding='utf-8-sig', newline='') as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(len(rows), 3)
        self.assertTrue(all(row['rating'] == '' for row in rows))

    def test_inventory_warning_and_resume_saved_image_field(self):
        (self.folder/'added.png').write_bytes(b'corrupt')
        with patch('annotator.ui.QMessageBox.warning') as warning:
            self.window.check_inventory()
            self.assertIn('1 new files ignored', warning.call_args.args[2])
        frozen = copy.deepcopy(self.session.images)
        self.window.change_image(1)
        self.field(3)
        self.window.close()
        self.session = Session(self.root/'session.sqlite')
        self.window = MainWindow()
        self.window.show()
        self.window.activateWindow()
        self.window.attach(self.session)
        self.app.processEvents()
        self.assertEqual((self.window.image_index, self.window.field_index), (1, 3))
        self.assertEqual(self.session.images, frozen)

    def test_corrupt_image_placeholder_keeps_identity(self):
        path = self.folder/self.window.image['path']
        image_id = self.window.image['id']
        path.write_bytes(b'corrupted fixture')
        self.window.render(True)
        self.assertIsNone(self.window.view.item)
        self.assertEqual(self.window.image['id'], image_id)
        self.assertEqual(len(self.session.images), 3)

    def test_save_worker_leaves_event_loop_responsive(self):
        import time
        original = self.session.commit
        ticks = []
        def slow_commit(*args):
            time.sleep(0.1)
            return original(*args)
        with patch.object(self.session, 'commit', side_effect=slow_commit):
            self.window.commit('Yes', True)
            self.assertTrue(self.window.busy)
            self.assertEqual(self.window.field_index, 0)
            QTimer.singleShot(10, lambda: ticks.append(True))
            self.settle()
        self.assertEqual(ticks, [True])
        self.assertEqual(self.window.field_index, 1)

    def test_locked_settings_preserve_numeric_schema_and_allow_category_keys(self):
        p = all_fields()
        p['fields'][3]['min'] = 0
        dialog = SettingsDialog(p, locked=True, parent=self.window)
        for row in range(5):
            dialog.list.setCurrentRow(row)
        self.assertEqual(dialog.collect(), p)
        edit = dialog.field_key_edits['category']
        edit.setText('A, S')
        edit.setModified(True)
        self.assertEqual(dialog.collect()['fields'][0]['shortcuts'], ['A', 'S'])
        dialog.deleteLater()

if __name__ == '__main__':
    unittest.main()
