from pathlib import Path

path = Path("main.py")
s = path.read_text(encoding="utf-8")
done: list[str] = []
failed: list[str] = []


def rep(label: str, old: str, new: str) -> None:
    global s
    count = s.count(old)
    if count != 1:
        failed.append(f"{label} (matches={count})")
        return
    s = s.replace(old, new)
    done.append(label)


# ---------- импорты ----------
rep(
    "imports_core",
    """    QPoint,
    QRect,""",
    """    QPoint,
    QPointF,
    QRect,""",
)
rep(
    "imports_gui",
    """    QPainter,
    QColor,""",
    """    QPainter,
    QPen,
    QColor,""",
)

# ---------- иконки ----------
rep(
    "icons",
    "def format_duration(seconds) -> str:",
    '''_ICON_CACHE: dict[tuple[str, int, str], QPixmap] = {}


def draw_icon(kind: str, size: int = 20, color: str = "#ffffff") -> QPixmap:
    """Векторная монохромная иконка (рисуется QPainter-ом вместо эмодзи)."""
    key = (kind, size, color)
    cached = _ICON_CACHE.get(key)
    if cached is not None:
        return cached
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    col = QColor(color)
    pen = QPen(col)
    pen.setWidthF(max(1.3, size / 12))
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    u = float(size)

    def pt(x: float, y: float) -> QPointF:
        return QPointF(x * u, y * u)

    def poly(points: list[tuple[float, float]], fill: bool = True) -> None:
        if fill:
            p.setBrush(QBrush(col))
            p.setPen(Qt.PenStyle.NoPen)
        p.drawPolygon([pt(x, y) for x, y in points])
        if fill:
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)

    if kind in ("play", "pause", "stop"):
        if kind == "play":
            poly([(0.34, 0.22), (0.78, 0.5), (0.34, 0.78)])
        elif kind == "pause":
            p.setBrush(QBrush(col))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(QRectF(0.3 * u, 0.24 * u, 0.13 * u, 0.52 * u), 2, 2)
            p.drawRoundedRect(QRectF(0.57 * u, 0.24 * u, 0.13 * u, 0.52 * u), 2, 2)
        else:
            p.setBrush(QBrush(col))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(QRectF(0.3 * u, 0.3 * u, 0.4 * u, 0.4 * u), 2, 2)
    elif kind in ("prev", "next"):
        if kind == "next":
            poly([(0.3, 0.25), (0.64, 0.5), (0.3, 0.75)])
            p.setBrush(QBrush(col))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(QRectF(0.67 * u, 0.25 * u, 0.07 * u, 0.5 * u), 2, 2)
        else:
            poly([(0.7, 0.25), (0.36, 0.5), (0.7, 0.75)])
            p.setBrush(QBrush(col))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(QRectF(0.26 * u, 0.25 * u, 0.07 * u, 0.5 * u), 2, 2)
    elif kind in ("heart", "heart_filled"):
        heart = QPainterPath()
        heart.moveTo(pt(0.5, 0.82))
        heart.cubicTo(pt(0.08, 0.56), pt(0.15, 0.16), pt(0.5, 0.35))
        heart.cubicTo(pt(0.85, 0.16), pt(0.92, 0.56), pt(0.5, 0.82))
        if kind == "heart_filled":
            p.setBrush(QBrush(col))
            p.setPen(Qt.PenStyle.NoPen)
        p.drawPath(heart)
    elif kind == "thumb_down":
        p.drawRoundedRect(QRectF(0.18 * u, 0.22 * u, 0.2 * u, 0.34 * u), 2, 2)
        thumb = QPainterPath()
        thumb.moveTo(pt(0.42, 0.56))
        thumb.lineTo(pt(0.58, 0.82))
        thumb.lineTo(pt(0.72, 0.56))
        thumb.lineTo(pt(0.72, 0.22))
        thumb.lineTo(pt(0.42, 0.22))
        thumb.closeSubpath()
        p.drawPath(thumb)
    elif kind in ("volume", "mute"):
        p.setBrush(QBrush(col))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawPolygon(
            [
                pt(0.14, 0.38),
                pt(0.3, 0.38),
                pt(0.48, 0.22),
                pt(0.48, 0.78),
                pt(0.3, 0.62),
                pt(0.14, 0.62),
            ]
        )
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        if kind == "volume":
            p.drawArc(QRectF(0.4 * u, 0.32 * u, 0.34 * u, 0.36 * u), -60 * 16, 120 * 16)
            p.drawArc(QRectF(0.3 * u, 0.22 * u, 0.54 * u, 0.56 * u), -60 * 16, 120 * 16)
        else:
            p.drawLine(pt(0.62, 0.38), pt(0.82, 0.62))
            p.drawLine(pt(0.82, 0.38), pt(0.62, 0.62))
    elif kind == "cc":
        p.drawRoundedRect(QRectF(0.12 * u, 0.25 * u, 0.76 * u, 0.5 * u), 3, 3)
        font = QFont()
        font.setPixelSize(max(6, int(0.22 * u)))
        font.setBold(True)
        p.setFont(font)
        p.drawText(
            QRectF(0, 0.25 * u, u, 0.5 * u), Qt.AlignmentFlag.AlignCenter, "CC"
        )
    elif kind == "gear":
        import math

        p.drawEllipse(QPointF(0.5 * u, 0.5 * u), 0.13 * u, 0.13 * u)
        for i in range(8):
            ang = i * math.pi / 4
            p.drawLine(
                pt(0.5 + 0.21 * math.cos(ang), 0.5 + 0.21 * math.sin(ang)),
                pt(0.5 + 0.31 * math.cos(ang), 0.5 + 0.31 * math.sin(ang)),
            )
    elif kind in ("expand", "compress"):
        inset = 0.34 if kind == "compress" else 0.16
        sign = -1 if kind == "compress" else 1
        for cx, cy, dx, dy in (
            (inset, inset, 1, 1),
            (1 - inset, inset, -1, 1),
            (inset, 1 - inset, 1, -1),
            (1 - inset, 1 - inset, -1, -1),
        ):
            p.drawLine(pt(cx, cy), pt(cx + sign * dx * 0.18, cy))
            p.drawLine(pt(cx, cy), pt(cx, cy + sign * dy * 0.18))
    elif kind == "repeat":
        p.drawArc(QRectF(0.22 * u, 0.28 * u, 0.56 * u, 0.44 * u), 30 * 16, 300 * 16)
        poly([(0.66, 0.24), (0.82, 0.3), (0.7, 0.44)])
    elif kind == "shuffle":
        p.drawLine(pt(0.2, 0.3), pt(0.78, 0.7))
        p.drawLine(pt(0.2, 0.7), pt(0.78, 0.3))
        poly([(0.7, 0.22), (0.84, 0.3), (0.74, 0.42)])
        poly([(0.7, 0.78), (0.84, 0.7), (0.74, 0.58)])
    elif kind == "mic":
        p.drawRoundedRect(
            QRectF(0.38 * u, 0.16 * u, 0.24 * u, 0.36 * u), 0.12 * u, 0.12 * u
        )
        p.drawArc(QRectF(0.26 * u, 0.32 * u, 0.48 * u, 0.38 * u), 180 * 16, 180 * 16)
        p.drawLine(pt(0.5, 0.7), pt(0.5, 0.84))
    elif kind == "film":
        p.drawRoundedRect(QRectF(0.14 * u, 0.24 * u, 0.72 * u, 0.52 * u), 2, 2)
        p.setBrush(QBrush(col))
        p.setPen(Qt.PenStyle.NoPen)
        for x in (0.2, 0.72):
            for y in (0.3, 0.47, 0.64):
                p.drawRect(QRectF(x * u, y * u, 0.07 * u, 0.07 * u))
    elif kind == "folder":
        folder = QPainterPath()
        folder.moveTo(pt(0.14, 0.3))
        folder.lineTo(pt(0.4, 0.3))
        folder.lineTo(pt(0.46, 0.38))
        folder.lineTo(pt(0.86, 0.38))
        folder.lineTo(pt(0.86, 0.74))
        folder.lineTo(pt(0.14, 0.74))
        folder.closeSubpath()
        p.drawPath(folder)
    elif kind == "radio":
        p.setBrush(QBrush(col))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(0.5 * u, 0.56 * u), 0.09 * u, 0.09 * u)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawArc(QRectF(0.26 * u, 0.32 * u, 0.48 * u, 0.48 * u), 140 * 16, 260 * 16)
        p.drawArc(QRectF(0.14 * u, 0.2 * u, 0.72 * u, 0.72 * u), 140 * 16, 260 * 16)
        p.drawLine(pt(0.38, 0.3), pt(0.68, 0.16))
    elif kind == "search":
        p.drawEllipse(QPointF(0.44 * u, 0.44 * u), 0.22 * u, 0.22 * u)
        p.drawLine(pt(0.6, 0.6), pt(0.82, 0.82))
    elif kind == "clock":
        p.drawEllipse(QPointF(0.5 * u, 0.5 * u), 0.34 * u, 0.34 * u)
        p.drawLine(pt(0.5, 0.3), pt(0.5, 0.52))
        p.drawLine(pt(0.5, 0.52), pt(0.66, 0.6))
    elif kind == "close":
        p.drawLine(pt(0.3, 0.3), pt(0.7, 0.7))
        p.drawLine(pt(0.7, 0.3), pt(0.3, 0.7))
    elif kind == "minus":
        p.drawLine(pt(0.28, 0.5), pt(0.72, 0.5))
    elif kind == "plus":
        p.drawLine(pt(0.28, 0.5), pt(0.72, 0.5))
        p.drawLine(pt(0.5, 0.28), pt(0.5, 0.72))
    p.end()
    _ICON_CACHE[key] = pm
    return pm


class IconButton(QPushButton):
    """Круглая кнопка с векторной иконкой вместо эмодзи."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._icon_size = 18
        self._icon_color = "#ffffff"

    def configure(self, icon_size: int = 18, color: str = "#ffffff") -> "IconButton":
        self._icon_size = icon_size
        self._icon_color = color
        self.setIconSize(QSize(icon_size, icon_size))
        return self

    def set_icon(self, kind: str, color: Optional[str] = None) -> None:
        self.setIcon(QIcon(draw_icon(kind, self._icon_size, color or self._icon_color)))


def style_round_button(
    button: QPushButton,
    diameter: int,
    background: str = "rgba(255,255,255,0.08)",
    hover: str = "rgba(255,255,255,0.20)",
    checked: str = "#ff2d55",
) -> None:
    """Круглая кнопка-иконка в стиле мобильного плеера."""
    button.setFixedSize(diameter, diameter)
    button.setStyleSheet(
        f"""
        QPushButton {{ background: {background}; border: none;
                       border-radius: {diameter // 2}px; padding: 0; }}
        QPushButton:hover {{ background: {hover}; }}
        QPushButton:checked {{ background: {checked}; }}
        """
    )


def format_duration(seconds) -> str:''',
)

path.write_text(s, encoding="utf-8")
print("done:", ", ".join(done))
print("failed:", ", ".join(failed) or "none")
