# Copyright (C) 2026 Hemakanth Natkunaraja
# SPDX-License-Identifier: AGPL-3.0-only (with attribution term, see NOTICE)

"""Edit PDF: home screen and tools on top of pdf_editor.py (keep both files together).
pip install "PyMuPDF>=1.25.5" PySide6 pdf2docx openpyxl
"""
import os, shutil, subprocess, sys
from pathlib import Path
import fitz
from PySide6.QtCore import Qt, QSettings, QSize
from PySide6.QtGui import QAction, QIcon, QImage, QPixmap, QPainter, QColor
from PySide6.QtWidgets import (QApplication, QDockWidget, QFileDialog, QGridLayout, QHBoxLayout,
    QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton,
    QStackedWidget, QTabWidget, QVBoxLayout, QWidget)
from pdf_editor import Editor, spans

STYLE = """
QWidget{background:#f5f7f8;color:#17252a;font-size:14px}
QPushButton{background:white;border:1px solid #d5dee1;border-radius:8px;padding:10px}
QPushButton:hover{border-color:#0f766e;background:#ecf8f6}
QPushButton#main{background:#0f766e;color:white;font-weight:bold}
QToolBar{background:white;spacing:6px;padding:4px}
QToolButton:checked{background:#ccebe6;border-radius:6px}
QListWidget{background:white;border:1px solid #d5dee1}
"""


def pages_from(text, total):
    """'1-3,5' -> [0, 1, 2, 4]"""
    out = []
    for part in text.split(","):
        a, _, b = part.partition("-")
        a, b = int(a), int(b or a)
        if not 1 <= a <= b <= total:
            raise ValueError(f"Pages must be between 1 and {total}.")
        out += range(a - 1, b)
    return out


class Studio(Editor):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Edit PDF")
        self.resize(1150, 850)
        self.setAcceptDrops(True)
        self.settings = QSettings("EditPDF", "EditPDF")
        self.mode, self.mark, self.found, self.thumb_key = "edit", None, [], None
        self.editor_area = self.takeCentralWidget()
        self.stack = QStackedWidget()
        self.stack.addWidget(self.home_page())
        self.stack.addWidget(self.editor_area)
        self.setCentralWidget(self.stack)

        self.thumbs = QListWidget()
        self.thumbs.setIconSize(QSize(110, 140))
        self.thumbs.currentRowChanged.connect(self.go)
        self.dock = QDockWidget("Pages")
        self.dock.setWidget(self.thumbs)
        self.addDockWidget(Qt.LeftDockWidgetArea, self.dock)

        self.bar = self.addToolBar("Edit tools")
        self.addToolBarBreak()
        self.insertToolBarBreak(self.bar)
        self.modes = {}
        for key, label in [("edit", "Edit text/image"), ("text", "Add text"),
                           ("image", "Add image/signature"), ("mark", "Highlight")]:
            a = self.bar.addAction(label, lambda k=key: self.set_mode(k))
            a.setCheckable(True)
            self.modes[key] = a
        self.bar.addSeparator()
        for label, fn in [("Find", self.find), ("Rotate", self.rotate),
                          ("Delete page", self.delete_page), ("Home", self.home)]:
            self.bar.addAction(label, fn)
        self.set_mode("edit")
        self.home()

    # ---- screens ----
    def button(self, label, fn, name=""):
        b = QPushButton(label)
        b.setObjectName(name)
        b.setCursor(Qt.PointingHandCursor)
        b.clicked.connect(lambda: self.run(fn))
        return b

    def home_page(self):
        page = QWidget()
        row = QHBoxLayout(page)
        left, right = QVBoxLayout(), QVBoxLayout()
        row.addLayout(left, 1)
        row.addLayout(right, 3)
        drop = QLabel("⬇\n\nDrop a PDF here")
        drop.setAlignment(Qt.AlignCenter)
        drop.setStyleSheet("border:2px dashed #0f766e;border-radius:12px;font-size:18px")
        left.addWidget(drop, 1)
        left.addWidget(self.button("Open PDF", self.open, "main"))
        tabs = QTabWidget()
        groups = {
            "Organize": [("Merge PDFs", self.merge), ("Split / extract", self.split),
                         ("Compress", self.compress), ("Password protect", self.protect),
                         ("OCR scanned PDF", self.ocr)],
            "Convert from PDF": [("PDF to Word", self.to_word), ("PDF to Excel", self.to_excel),
                                 ("PDF to PNG", lambda: self.to_images("png")),
                                 ("PDF to JPG", lambda: self.to_images("jpg")),
                                 ("PDF to Text", lambda: self.to_text("text", "txt")),
                                 ("PDF to HTML", lambda: self.to_text("html", "html"))],
            "Convert to PDF": [("Images / TXT to PDF", self.from_files),
                               ("Word / Excel / PPT to PDF", self.from_office)]}
        for title, tools in groups.items():
            w = QWidget()
            grid = QGridLayout(w)
            for i, (label, fn) in enumerate(tools):
                b = self.button(label, fn)
                b.setMinimumHeight(70)
                grid.addWidget(b, i // 3, i % 3)
            grid.setRowStretch(3, 1)
            tabs.addTab(w, title)
        right.addWidget(tabs, 2)
        right.addWidget(QLabel("Recent files (double-click to open)"))
        self.recent = QListWidget()
        self.recent.itemDoubleClicked.connect(lambda i: self.open(i.text()))
        right.addWidget(self.recent, 1)
        right.addWidget(self.button("Clear recent", self.clear_recent))
        return page

    def about(self):
        QMessageBox.about(self, "About Edit PDF",
            "Edit PDF\nCopyright (C) 2026 Hemakanth Natkunaraja\n"
            "https://github.com/hemakanth-56/edit-pdf\n\n"
            "Licensed under AGPL-3.0 with an attribution term (see NOTICE).\n"
            "Provided without any warranty.")
    
    def show_editor(self, on):
        self.stack.setCurrentIndex(int(on))
        for w in [self.dock, self.bar, *[t for t in self.findChildren(type(self.bar))]]:
            w.setVisible(on)

    def home(self):
        self.recent.clear()
        self.recent.addItems(self.settings.value("recent", [], type=list))
        self.show_editor(False)

    def clear_recent(self):
        self.settings.remove("recent")
        self.recent.clear()

    # ---- files ----
    def run(self, fn):
        try:
            fn()
        except Exception as err:
            QMessageBox.warning(self, "Could not finish", str(err))
        finally:
            while QApplication.overrideCursor():
                QApplication.restoreOverrideCursor()

    def busy(self):
        QApplication.setOverrideCursor(Qt.WaitCursor)

    def done(self, message):
        while QApplication.overrideCursor():
            QApplication.restoreOverrideCursor()
        QMessageBox.information(self, "Done", message)

    def dirty(self):
        return bool(self.doc) and (self.history[-1] if self.history else None) is not self.mark

    def keep_changes(self):
        """False if the user cancels, so unsaved edits are never lost silently."""
        if not self.dirty():
            return True
        r = QMessageBox.question(self, "Unsaved changes", "Save your changes first?",
                                 QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        if r == QMessageBox.Save:
            self.save()
            return not self.dirty()
        return r == QMessageBox.Discard

    def closeEvent(self, e):
        e.accept() if self.keep_changes() else e.ignore()

    def open(self, path=None):
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Open", "", "PDF (*.pdf)")
        if not path or not self.keep_changes():
            return
        old = self.doc
        super().open(path)
        if self.doc is old:
            return
        self.path, self.mark, self.thumb_key, self.found = Path(path), None, None, []
        recent = self.settings.value("recent", [], type=list)
        self.settings.setValue("recent", [path] + [p for p in recent if p != path][:9])
        self.show_editor(True)
        self.render()

    def ready(self):
        if not self.doc:
            self.open()
        return bool(self.doc)

    def target(self, suffix, label):
        start = str(self.path.with_name(self.path.stem + suffix))
        return QFileDialog.getSaveFileName(self, label, start)[0]

    def save(self):
        if self.doc and (out := self.target("_edited.pdf", "Save As")):
            self.run(lambda: (self.doc.save(out, garbage=3, deflate=True),
                              setattr(self, "mark", self.history[-1] if self.history else None)))

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        path = e.mimeData().urls()[0].toLocalFile()
        if path.lower().endswith(".pdf"):
            self.open(path)

    # ---- viewing and editing ----
    def render(self):
        if not self.doc:
            return
        self.index = min(self.index, len(self.doc) - 1)
        super().render()
        if self.found:
            pix = self.view.pixmap().copy()
            p = QPainter(pix)
            for r in self.found:
                q = r * self.doc[self.index].rotation_matrix * self.zoom
                p.fillRect(int(q.x0), int(q.y0), int(q.width), int(q.height), QColor(255, 210, 0, 90))
            p.end()
            self.view.setPixmap(pix)
        key = (id(self.doc), len(self.history), id(self.history[-1]) if self.history else 0)
        self.thumbs.blockSignals(True)
        if key != self.thumb_key:
            self.thumb_key = key
            self.thumbs.clear()
            for n, page in enumerate(self.doc):
                s = page.get_pixmap(matrix=fitz.Matrix(.2, .2), alpha=False)
                img = QImage(s.samples, s.width, s.height, s.stride, QImage.Format_RGB888)
                self.thumbs.addItem(QListWidgetItem(QIcon(QPixmap.fromImage(img.copy())), str(n + 1)))
        self.thumbs.setCurrentRow(self.index)
        self.thumbs.blockSignals(False)

    def go(self, row):
        if row >= 0 and row != self.index:
            self.index, self.found = row, []
            self.render()

    def set_mode(self, mode):
        self.mode = mode
        for key, a in self.modes.items():
            a.setChecked(key == mode)

    def change(self, fn):
        before = self.doc.tobytes()
        fn()
        self.history.append(before)
        self.found = []
        self.render()

    def click(self, px, py):
        if not self.doc:
            return
        if self.mode == "edit":
            return super().click(px, py)
        page = self.doc[self.index]
        pt = fitz.Point(px / self.zoom, py / self.zoom) * page.derotation_matrix
        if self.mode == "text":
            text, ok = QInputDialog.getText(self, "Add text", "Text:")
            if ok and text:
                self.change(lambda: page.insert_text(pt, text, fontsize=12, rotate=page.rotation))
        elif self.mode == "image":
            f, _ = QFileDialog.getOpenFileName(self, "Image", "", "Images (*.png *.jpg *.jpeg)")
            if f:
                box = fitz.Rect(pt, pt + (160, 80))
                self.run(lambda: self.change(
                    lambda: page.insert_image(box, filename=f, rotate=page.rotation)))
        else:
            for s, _ in spans(page):
                if fitz.Rect(s["bbox"]).contains(pt):
                    return self.change(lambda: page.add_highlight_annot(fitz.Rect(s["bbox"])))

    def find(self):
        text, ok = QInputDialog.getText(self, "Find", "Search for:")
        if not (ok and text and self.doc):
            return
        for step in range(1, len(self.doc) + 1):
            n = (self.index + step) % len(self.doc)
            if hits := self.doc[n].search_for(text):
                self.index, self.found = n, hits
                return self.render()
        self.statusBar().showMessage("No match found.")

    def rotate(self):
        page = self.doc[self.index]
        self.change(lambda: page.set_rotation((page.rotation + 90) % 360))

    def delete_page(self):
        if len(self.doc) > 1:
            self.change(lambda: self.doc.delete_page(self.index))

    # ---- tools ----
    def merge(self):
        files, _ = QFileDialog.getOpenFileNames(self, "PDFs to merge (in name order)", "", "PDF (*.pdf)")
        if len(files) < 2:
            return
        out, _ = QFileDialog.getSaveFileName(self, "Save merged PDF", "merged.pdf", "PDF (*.pdf)")
        if out:
            result = fitz.open()
            for f in sorted(files):
                with fitz.open(f) as src:
                    result.insert_pdf(src)
            result.save(out, garbage=3, deflate=True)
            self.done(f"Saved {out}")

    def split(self):
        if not self.ready():
            return
        text, ok = QInputDialog.getText(self, "Split", "Pages such as 1-3,5 (blank = every page):")
        if not ok:
            return
        folder = QFileDialog.getExistingDirectory(self, "Output folder")
        if not folder:
            return
        groups = [pages_from(text, len(self.doc))] if text else [[i] for i in range(len(self.doc))]
        for g in groups:
            part = fitz.open()
            for i in g:
                part.insert_pdf(self.doc, from_page=i, to_page=i)
            name = "extract" if text else f"page{g[0] + 1}"
            part.save(os.path.join(folder, f"{self.path.stem}_{name}.pdf"))
        self.done(f"Saved to {folder}")

    def compress(self):
        if self.ready() and (out := self.target("_small.pdf", "Save compressed PDF")):
            self.busy()
            copy = fitz.open("pdf", self.doc.tobytes())
            copy.rewrite_images(dpi_threshold=160, dpi_target=120, quality=70)
            copy.save(out, garbage=4, deflate=True)
            self.done(f"Original: {self.path.stat().st_size // 1024} KB\n"
                      f"New: {os.path.getsize(out) // 1024} KB")

    def protect(self):
        if not self.ready():
            return
        pw, ok = QInputDialog.getText(self, "Protect", "Password:", QLineEdit.Password)
        if ok and pw and (out := self.target("_locked.pdf", "Save protected PDF")):
            self.doc.save(out, encryption=fitz.PDF_ENCRYPT_AES_256, user_pw=pw, owner_pw=pw)
            self.done(f"Saved {out}")

    def ocr(self):
        if self.ready() and (out := self.target("_ocr.pdf", "Save searchable PDF")):
            self.busy()
            result = fitz.open()
            for page in self.doc:  # needs Tesseract installed
                data = page.get_pixmap(dpi=300).pdfocr_tobytes(language="eng")
                result.insert_pdf(fitz.open("pdf", data))
            result.save(out, deflate=True)
            self.done(f"Saved {out}")

    def to_word(self):
        if self.ready() and (out := self.target(".docx", "Save Word file")):
            from pdf2docx import Converter
            self.busy()
            c = Converter(stream=self.doc.tobytes())
            c.convert(out)
            c.close()
            self.done(f"Saved {out}")

    def to_excel(self):
        if not self.ready():
            return
        from openpyxl import Workbook
        book = Workbook()
        book.remove(book.active)
        for n, page in enumerate(self.doc):
            for k, table in enumerate(page.find_tables().tables):
                sheet = book.create_sheet(f"p{n + 1}_table{k + 1}")
                for row in table.extract():
                    sheet.append(row)
        if not book.sheetnames:
            raise ValueError("No tables were detected.")
        if out := self.target(".xlsx", "Save Excel file"):
            book.save(out)
            self.done(f"Saved {out}")

    def to_images(self, ext):
        if self.ready() and (folder := QFileDialog.getExistingDirectory(self, "Output folder")):
            self.busy()
            for n, page in enumerate(self.doc):
                page.get_pixmap(dpi=200).save(os.path.join(folder, f"{self.path.stem}_{n + 1}.{ext}"))
            self.done(f"Saved to {folder}")

    def to_text(self, kind, ext):
        if self.ready() and (out := self.target("." + ext, "Save")):
            Path(out).write_text("\n".join(p.get_text(kind) for p in self.doc), encoding="utf-8")
            self.done(f"Saved {out}")

    def from_files(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Files", "", "Images or text (*.png *.jpg *.jpeg *.txt)")
        if not files:
            return
        out, _ = QFileDialog.getSaveFileName(self, "Save PDF", "converted.pdf", "PDF (*.pdf)")
        if out:
            result = fitz.open()
            for f in files:
                with fitz.open(f) as src:
                    result.insert_pdf(fitz.open("pdf", src.convert_to_pdf()))
            result.save(out, deflate=True)
            self.done(f"Saved {out}")

    def from_office(self):
        win = r"C:\Program Files\LibreOffice\program\soffice.exe"
        office = shutil.which("soffice") or (win if os.path.exists(win) else None)
        if not office:
            raise ValueError("Install LibreOffice to convert Office files.")
        f, _ = QFileDialog.getOpenFileName(self, "File", "", "Office (*.doc *.docx *.xls *.xlsx *.ppt *.pptx)")
        if f and (folder := QFileDialog.getExistingDirectory(self, "Output folder")):
            self.busy()
            subprocess.run([office, "--headless", "--convert-to", "pdf", "--outdir", folder, f],
                           check=True, timeout=180)
            self.done(f"Saved to {folder}")


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyleSheet(STYLE)
    from word_tools import PreciseStudio
    window = PreciseStudio()
    window.show()
    if len(sys.argv) > 1:
        window.open(sys.argv[1])
    sys.exit(app.exec())
