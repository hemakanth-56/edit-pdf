"""Word-level editing, original-font matching and LibreOffice-style image placement."""
import os, re, sys
from pathlib import Path
import fitz
from PySide6.QtCore import Qt, QRect, QPoint
from PySide6.QtGui import QPainter, QPixmap, QColor, QPen
from PySide6.QtWidgets import QWidget, QInputDialog, QFileDialog
from pdf_editor import cells, spans
from edit_pdf import Studio

BASE = {"helvetica": "helv", "helveticabold": "hebo", "helveticaoblique": "heit",
        "helveticaboldoblique": "hebi", "timesroman": "tiro", "timesbold": "tibo",
        "timesitalic": "tiit", "timesbolditalic": "tibi", "courier": "cour",
        "courierbold": "cobo", "courieroblique": "coit", "courierboldoblique": "cobi"}
system_fonts = {}


def key(name):
    name = re.sub(r"[^a-z0-9]", "", name.split("+")[-1].lower())
    return re.sub(r"(psmt|mt|ps|regular)", "", name)


def installed():
    if not system_fonts:
        home = Path.home()
        for root in [Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts",
                     home / "AppData/Local/Microsoft/Windows/Fonts", Path("/usr/share/fonts"),
                     home / ".fonts", Path("/Library/Fonts"), Path("/System/Library/Fonts")]:
            for f in root.rglob("*"):
                if f.suffix.lower() in (".ttf", ".otf"):
                    try:
                        system_fonts[key(fitz.Font(fontfile=str(f)).name)] = str(f)
                    except Exception:
                        pass  # skip unreadable font files
    return system_fonts


def has_all(font, text):
    return all(c == " " or font.has_glyph(ord(c)) for c in text)


def original_font(doc, page, name, text):
    """Return (insert_font arguments, Font) for the SAME font, never a look-alike."""
    want = key(name)
    for f in page.get_fonts(full=True):
        if key(f[3]) == want and (buf := doc.extract_font(f[0])[3]):
            font = fitz.Font(fontbuffer=buf)
            if has_all(font, text):
                return {"fontbuffer": buf}, font
    if want in BASE and has_all(font := fitz.Font(BASE[want]), text):
        return None, font
    if (path := installed().get(want)) and has_all(font := fitz.Font(fontfile=path), text):
        return {"fontfile": path}, font
    raise ValueError(f"The PDF does not contain all these letters for '{name}'. "
                     "Install that font and restart the app. Nothing was changed.")


def words(page):
    for block in page.get_text("rawdict")["blocks"]:
        for line in block.get("lines", []):
            run = []
            for span in line["spans"]:
                for ch in span["chars"] + [{"c": " "}]:
                    if not ch["c"].isspace():
                        run.append(ch)
                    elif run:
                        box = fitz.Rect(run[0]["bbox"])
                        for c in run[1:]:
                            box |= fitz.Rect(c["bbox"])
                        yield {"text": "".join(c["c"] for c in run), "box": box, "span": span,
                               "origin": run[0]["origin"], "line": line}
                        run = []


def replace_word(doc, page, word, new):
    if word["line"]["dir"] != (1.0, 0.0):
        raise ValueError("Angled or vertical text is not supported yet.")
    span, box = word["span"], word["box"]
    size, (x, y) = span["size"], word["origin"]
    spec, font = original_font(doc, page, span["font"], new)
    mid = (box.tl + box.br) / 2
    same_line = [w for w in words(page) if abs(w["origin"][1] - y) < 1 and w["box"] != box]
    nxt = min((w["box"].x0 for w in same_line if w["box"].x0 >= box.x1 - .5), default=None)
    cell = next((c for c in cells(page) if c.contains(mid)), None)
    edge = cell.x1 - 2 if cell else page.cropbox.width - 20
    limit = max(box.width, (nxt - size * .15 if nxt else edge) - x)
    width = font.text_length(new, fontsize=size)
    squeeze = min(1, limit / width) if width else 1
    if cell and not any(cell.x0 <= w["box"].x0 < cell.x1 for w in same_line):
        left, right = box.x0 - cell.x0, cell.x1 - box.x1
        if abs(left - right) < 2:
            x = (box.x0 + box.x1 - width) / 2
        elif right < left:
            x, squeeze = box.x1 - width, 1
    page.add_redact_annot(fitz.Rect(box.x0 + .5, mid.y - 1, box.x1 - .5, mid.y + 1), fill=False)
    page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE,
                          graphics=fitz.PDF_REDACT_LINE_ART_NONE)
    if new:
        name = BASE.get(key(span["font"]), "helv")
        if spec:
            name = f"W{doc.xref_length()}"
            page.insert_font(fontname=name, **spec)
        rgb = tuple(((span["color"] >> n) & 255) / 255 for n in (16, 8, 0))
        point = fitz.Point(x, y)
        # Size stays the same; long words are only narrowed to avoid overlapping
        page.insert_text(point, new, fontname=name, fontsize=size, color=rgb,
                         morph=(point, fitz.Matrix(squeeze, 1)))


class FloatingImage(QWidget):
    """Drag to move, corners resize (ratio kept), sides stretch. Enter places, Esc cancels."""
    M = 5

    def __init__(self, view, path, center, place, cancel):
        super().__init__(view)
        self.pix, self.path = QPixmap(path), path
        if self.pix.isNull():
            raise ValueError("Could not read that image.")
        self.place, self.cancel, self.drag = place, cancel, None
        w = min(250, self.pix.width())
        h = max(10, w * self.pix.height() // self.pix.width())
        self.setGeometry(center.x() - w // 2, center.y() - h // 2, w + 10, h + 10)
        self.setStyleSheet("background:transparent")
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.show()
        self.setFocus()

    def image_rect(self):
        return self.rect().adjusted(self.M, self.M, -self.M, -self.M)

    def handles(self):
        r, m = self.rect(), self.M
        xs, ys = [0, r.width() // 2 - m, r.width() - 2 * m], [0, r.height() // 2 - m, r.height() - 2 * m]
        return {(i - 1, j - 1): QRect(x, y, 2 * m, 2 * m)
                for i, x in enumerate(xs) for j, y in enumerate(ys) if (i, j) != (1, 1)}

    def paintEvent(self, _):
        p = QPainter(self)
        p.drawPixmap(self.image_rect(), self.pix)
        p.setPen(QPen(QColor("#555"), 1, Qt.DashLine))
        p.drawRect(self.image_rect())
        for h in self.handles().values():
            p.fillRect(h, QColor("#18a303"))

    def mousePressEvent(self, e):
        pos = e.position().toPoint()
        side = next((k for k, h in self.handles().items() if h.contains(pos)), (0, 0))
        self.drag = side, e.globalPosition().toPoint(), self.geometry()

    def mouseMoveEvent(self, e):
        if not self.drag:
            return self.setCursor(Qt.SizeAllCursor)
        (sx, sy), start, g = self.drag
        d = e.globalPosition().toPoint() - start
        if (sx, sy) == (0, 0):
            return self.move(g.topLeft() + d)
        w = max(30, g.width() + sx * d.x())
        h = max(30, g.height() + sy * d.y())
        if sx and sy:
            h = round((w - 10) * (g.height() - 10) / (g.width() - 10)) + 10
        x = g.right() + 1 - w if sx < 0 else g.x()
        y = g.bottom() + 1 - h if sy < 0 else g.y()
        self.setGeometry(x, y, w, h)

    def mouseReleaseEvent(self, _):
        self.drag = None

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.place()
        elif e.key() in (Qt.Key_Escape, Qt.Key_Delete):
            self.cancel()


class PreciseStudio(Studio):
    floating = None

    def set_mode(self, mode):
        if mode != "image":
            return super().set_mode(mode)
        super().set_mode("edit")
        self.place()
        if not self.doc:
            return
        path, _ = QFileDialog.getOpenFileName(self, "Insert image", "", "Images (*.png *.jpg *.jpeg)")
        if path:
            center = self.view.visibleRegion().boundingRect().center()
            def insert():
                self.floating = FloatingImage(self.view, path, center, self.place, self.cancel)
                self.floating.where = self.index, self.zoom
                self.statusBar().showMessage("Drag to move or resize. Enter places it, Esc cancels.")
            self.run(insert)

    def cancel(self):
        if f := self.floating:
            self.floating = None
            f.hide()
            f.deleteLater()

    def place(self):
        f = self.floating
        if not f:
            return
        index, zoom = f.where
        r = f.image_rect().translated(f.pos())
        self.cancel()
        page = self.doc[index]
        box = fitz.Rect(r.x(), r.y(), r.x() + r.width(), r.y() + r.height()) / zoom
        before = self.doc.tobytes()
        page.insert_image(box * page.derotation_matrix, filename=f.path,
                          rotate=page.rotation, keep_proportion=False)
        self.history.append(before)
        self.render()

    def click(self, px, py):
        if self.floating:
            return self.place()
        if not self.doc or self.mode != "edit":
            return super().click(px, py)
        page = self.doc[self.index]
        pt = fitz.Point(px / self.zoom, py / self.zoom) * page.derotation_matrix
        word = next((w for w in words(page) if w["box"].contains(pt)), None)
        if not word:
            if not any(fitz.Rect(s["bbox"]).contains(pt) for s, _ in spans(page)):
                super().click(px, py)  # image replacement
            return
        self.found = [word["box"]]
        self.render()
        new, ok = QInputDialog.getText(self, "Edit word", "Word:", text=word["text"])
        self.found = []
        if ok and new != word["text"]:
            before = self.doc.tobytes()
            try:
                self.busy()
                replace_word(self.doc, page, word, new)
                self.history.append(before)
            except Exception as err:
                self.doc = fitz.open("pdf", before)
                def fail(e=err):
                    raise e
                self.run(fail)
            finally:
                self.run(lambda: None)  # restore the cursor
        self.render()

    def render(self):
        self.place()
        super().render()

    def save(self):
        self.place()
        super().save()

    def keep_changes(self):
        self.place()
        return super().keep_changes()

    def undo(self):
        if self.floating:
            return self.cancel()
        super().undo()

    def rotate(self):
        self.place()
        super().rotate()

    def delete_page(self):
        self.place()
        super().delete_page()
