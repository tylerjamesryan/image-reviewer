"""Generate a desktop preview using a temporary synthetic image."""
import os
os.environ['QT_QPA_PLATFORM'] = 'offscreen'
from pathlib import Path
import tempfile
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QTimer
from PySide6.QtGui import QColor, QFontDatabase, QFont, QImage
from annotator import config
from annotator.session import Session
from annotator.ui import MainWindow

def main():
    root = Path(__file__).resolve().parents[1]
    app = QApplication([])
    # The offscreen plugin does not discover Windows system fonts automatically.
    QFontDatabase.addApplicationFont('C:/Windows/Fonts/segoeui.ttf')
    app.setFont(QFont('Segoe UI', 10))
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        sample = QImage(640, 480, QImage.Format.Format_RGB32)
        sample.fill(QColor('steelblue'))
        if not sample.save(str(folder / 'sample.png')):
            raise RuntimeError('Could not create preview image')
        session = Session.create(folder / 'preview.sqlite', config.load(root / 'example-project.json'), folder, 'Preview')
        window = MainWindow()
        window.attach(session)
        window.show()
        def capture():
            window.grab().save(str(root/'app-preview.png'))
            print(f'Preview: {len(session.images)} indexed images; current image decoded: {window.view.item is not None}')
            window.close()
            app.quit()
        QTimer.singleShot(250, capture)
        app.exec()

if __name__ == '__main__':
    main()
