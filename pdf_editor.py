# Copyright (C) 2026 Hemakanth Natkunaraja
# SPDX-License-Identifier: AGPL-3.0-only (with attribution term, see NOTICE)

"""Cross-platform PDF editor.
Install: pip install "PyMuPDF>=1.24.2" PySide6
Run:     python pdf_editor.py
"""
import sys
import fitz  # PyMuPDF
from PySide6.QtCore import Qt, QBuffer, QByteArray, QIODevice
from PySide6.QtGui import QImage, QPixmap, QPainter, QPen, QColor, QAction, QKeySequence
from PySide6.QtWidgets import (QApplication, QMainWindow, QLabel, QScrollArea,
                               QFileDialog, QInputDialog, QMessageBox)

BASE14 = {"sans": ["helv", "hebo", "heit", "hebi"],
          "serif": ["tiro", "tibo", "tiit", "tibi"],
          "mono": ["cour", "cobo", "coit", "cobi"]}


def spans(page):
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            for s in line["spans"]:
                if s["text"].strip():
                    yield s, line


def cells(page):
    return [fitz.Rect(c) for t in page.find_tables().tables for c in t.cells if c]


def pick_font(doc, page, span, text):
    """Reuse the embedded font if it has every glyph, else a close standard font."""
    for f in page.get_fonts(full=True):
        if f[3].split("+")[-1] == span["font"]:
            buf = doc.extract_font(f[0])[3]
            if buf:
                font = fitz.Font(fontbuffer=buf)
                if all(font.has_glyph(ord(c)) for c in text):
                    name = f"E{f[0]}"
                    page.insert_font(fontname=name, fontbuffer=buf)
                    return name, font, True
    flags = span["flags"]
    family = "mono" if flags & 8 else "serif" if flags & 4 else "sans"
    name = BASE14[family][bool(flags & 16) + 2 * bool(flags & 2)]
    if any(ord(c) > 255 for c in text):
        raise ValueError("No available font has all of these characters.")
    return name, fitz.Font(name), False


def replace_text(doc, page, span, line, new, grid):
    if line["dir"] != (1.0, 0.0):
        raise ValueError("Angled or vertical text is not supported yet.")
    name, font, exact = pick_font(doc, page, span, new)
    box = fitz.Rect(span["bbox"])
    x, y = span["origin"]
    size = span["size"]
    mid = (box.tl + box.br) / 2
    others = [s for s in line["spans"] if s != span and s["text"].strip()]
    nxt = min((s["bbox"][0] for s in others if s["bbox"][0] >= box.x1 - 1), default=None)
    cell = next((c for c in grid if c.contains(mid)), None)
    align, limit = "left", box.width
    if cell and not others:
        left, right = box.x0 - cell.x0, cell.x1 - box.x1
        align = "center" if abs(left - right) < 2 else "right" if right < left else "left"
        limit = {"left": cell.x1 - x - 2, "right": box.x1 - cell.x0 - 2,
                 "center": cell.width - 4}[align]
    elif nxt is not None:
        limit = max(box.width, nxt - x - 1)
    width = font.text_length(new, fontsize=size)
    if width > limit:  # shrink rather than push into neighbours
        size *= limit / width
        width = limit
    if align == "right":
        x = box.x1 - width
    elif align == "center":
        x = (box.x0 + box.x1 - width) / 2
    # A thin strip through the middle avoids erasing the lines above and below
    page.add_redact_annot(fitz.Rect(box.x0 + .5, mid.y - 1, box.x1 - .5, mid.y + 1), fill=False)
    page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE,
                          graphics=fitz.PDF_REDACT_LINE_ART_NONE)
    if new:
        if exact:  # re-register, as redaction rewrites the page
            pick_font(doc, page, span, new)
        rgb = tuple(((span["color"] >> n) & 255) / 255 for n in (16, 8, 0))
        page.insert_text((x, y), new, fontname=name, fontsize=size, color=rgb,
                         rotate=page.rotation)
    return exact


def fit_image(path, w, h):
    """Pad the new image to the old aspect ratio so it is never stretched."""
    src = QImage(path)
    if src.isNull():
        raise ValueError("Could not read that image.")
    scale = max(src.width() / w, src.height() / h)
    canvas = QImage(round(w * scale), round(h * scale), QImage.Format_ARGB32)
    canvas.fill(Qt.transparent)
    p = QPainter(canvas)
    p.drawImage((canvas.width() - src.width()) // 2, (canvas.height() - src.height()) // 2, src)
    p.end()
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.WriteOnly)
    canvas.save(buf, "PNG")
    return bytes(data)


class PageView(QLabel):
    def __init__(self, on_click):
        super().__init__("Open a PDF to start")
        self.on_click = on_click

    def mousePressEvent(self, e):
        self.on_click(e.position().x(), e.position().y())


class Editor(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("PDF Editor")
        self.resize(900, 1000)
        self.doc, self.index, self.zoom = None, 0, 1.5
        self.history, self.show_boxes = [], True
        self.view = PageView(self.click)
        area = QScrollArea()
        area.setWidget(self.view)
        self.view.adjustSize()
        self.setCentralWidget(area)
        bar = self.addToolBar("Tools")
        for label, key, fn in [
                ("Open", QKeySequence.Open, self.open),
                ("Save As", QKeySequence.Save, self.save),
                ("Undo", QKeySequence.Undo, self.undo),
                ("◀", "PgUp", lambda: self.turn(-1)),
                ("▶", "PgDown", lambda: self.turn(1)),
                ("Zoom −", QKeySequence.ZoomOut, lambda: self.scale(1 / 1.2)),
                ("Zoom +", QKeySequence.ZoomIn, lambda: self.scale(1.2)),
                ("Boxes", "Ctrl+B", self.toggle)]:
            a = QAction(label, self)
            a.setShortcut(key)
            a.triggered.connect(fn)
            bar.addAction(a)

    def open(self, path=None):
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Open", "", "PDF (*.pdf)")
        if not path:
            return
        try:
            with open(path, "rb") as f:
                doc = fitz.open("pdf", f.read())
            if doc.needs_pass:
                raise ValueError("Password-protected PDFs are not supported yet.")
        except Exception as err:
            return QMessageBox.warning(self, "Open failed", str(err))
        self.doc, self.index, self.history = doc, 0, []
        self.render()

    def render(self):
        if not self.doc:
            return
        page = self.doc[self.index]
        pix = page.get_pixmap(matrix=fitz.Matrix(self.zoom, self.zoom), alpha=False)
        img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888)
        canvas = QPixmap.fromImage(img.copy())
        self.grid = cells(page)
        self.images = page.get_image_info(xrefs=True)
        if self.show_boxes:
            p = QPainter(canvas)
            for color, rects in (("#1a73e8", self.grid),
                                 ("#e8710a", [i["bbox"] for i in self.images])):
                p.setPen(QPen(QColor(color), 1, Qt.DashLine))
                for r in rects:
                    q = fitz.Rect(r) * page.rotation_matrix * self.zoom
                    p.drawRect(int(q.x0), int(q.y0), int(q.width), int(q.height))
            p.end()
        self.view.setPixmap(canvas)
        self.view.resize(canvas.size())
        self.statusBar().showMessage(
            f"Page {self.index + 1}/{len(self.doc)} · {len(self.images)} images · "
            f"{len(self.grid)} table cells · click text or an image to edit")

    def click(self, px, py):
        if not self.doc:
            return
        page = self.doc[self.index]
        pt = fitz.Point(px / self.zoom, py / self.zoom) * page.derotation_matrix
        before = self.doc.tobytes()
        try:
            hit = next(((s, l) for s, l in spans(page) if fitz.Rect(s["bbox"]).contains(pt)), None)
            if hit:
                new, ok = QInputDialog.getText(self, "Edit text", "Text:", text=hit[0]["text"])
                if not ok or new == hit[0]["text"]:
                    return
                exact = replace_text(self.doc, page, *hit, new, self.grid)
                self.history.append(before)
                self.render()
                if not exact:
                    self.statusBar().showMessage("Original font unavailable; used a close substitute.")
                return
            img = next((i for i in reversed(self.images) if fitz.Rect(i["bbox"]).contains(pt)), None)
            if img:
                if not img["xref"]:
                    raise ValueError("This inline image cannot be replaced.")
                path, _ = QFileDialog.getOpenFileName(
                    self, "Replace image (all copies of it)", "", "Images (*.png *.jpg *.jpeg)")
                if path:
                    page.replace_image(img["xref"],
                                       stream=fit_image(path, img["width"], img["height"]))
                    self.history.append(before)
                    self.render()
        except Exception as err:
            self.doc = fitz.open("pdf", before)
            self.render()
            QMessageBox.warning(self, "Edit failed", str(err))

    def save(self):
        if not self.doc:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save As", "edited.pdf", "PDF (*.pdf)")
        if path:
            try:
                self.doc.save(path, garbage=3, deflate=True)
            except Exception as err:
                QMessageBox.warning(self, "Save failed", str(err))

    def undo(self):
        if self.history:
            self.doc = fitz.open("pdf", self.history.pop())
            self.render()

    def turn(self, step):
        if self.doc:
            self.index = max(0, min(len(self.doc) - 1, self.index + step))
            self.render()

    def scale(self, factor):
        self.zoom = max(.5, min(5, self.zoom * factor))
        self.render()

    def toggle(self):
        self.show_boxes = not self.show_boxes
        self.render()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = Editor()
    window.show()
    if len(sys.argv) > 1:  # file passed by "Open with" or the right-click menu
        window.open(sys.argv[1])
    sys.exit(app.exec())
