"""自绘控件集合：卡片、图标按钮、歌单行、顶部横幅、底部播放条、播放列表浮层。

为什么自绘：Qt 自带控件默认样式偏「系统感」，而这套界面的质感主要来自
圆角、描边、渐变和手绘图形，用 QSS 画不出来的部分（三角形、波形、圆角封面）
统一在这里用 QPainter 画，保证不依赖任何图片素材也能看。
"""

from __future__ import annotations

import hashlib
import math
from pathlib import Path

from PyQt5.QtCore import (QEasingCurve, QPoint, QPointF, QPropertyAnimation, QRect, QRectF, QSize,
                          Qt, pyqtProperty, pyqtSignal)
from PyQt5.QtGui import (
    QBrush, QColor, QFont, QFontMetrics, QImage, QLinearGradient, QPainter,
    QPainterPath, QPen, QPixmap, QRadialGradient,
)
from PyQt5.QtWidgets import (
    QFrame, QGraphicsBlurEffect, QGraphicsDropShadowEffect, QGraphicsPixmapItem,
    QGraphicsScene, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy,
    QSlider, QVBoxLayout, QWidget,
)

from . import theme
from .library import fmt_ms

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"

_pix_cache: dict[str, QPixmap] = {}


# ---------------------------------------------------------------- 资源/工具

def asset(name: str) -> Path:
    return ASSETS / name


def pix(name: str) -> QPixmap:
    """读素材（带缓存），读不到给一张纯色占位图，界面不崩。"""
    if name not in _pix_cache:
        p = QPixmap(str(asset(name)))
        if p.isNull():
            p = QPixmap(8, 8)
            p.fill(QColor(theme.CARD_HI))
        _pix_cache[name] = p
    return _pix_cache[name]


def cover_pixmap(pix_: QPixmap, size: int, radius: int = 10) -> QPixmap:
    """把图裁成正方形、切圆角，做歌单缩略图。"""
    d = min(pix_.width(), pix_.height())
    src = pix_.copy((pix_.width() - d) // 2, (pix_.height() - d) // 2, d, d)
    src = src.scaled(size, size, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    out = QPixmap(size, size)
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.Antialiasing)
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, size, size), radius, radius)
    p.setClipPath(path)
    p.drawPixmap(0, 0, src)
    p.end()
    return out


def tint(pix_: QPixmap, key: str, alpha: int = 58) -> QPixmap:
    """按曲名给缩略图叠一层色彩滤镜。

    曲库缩略图都来自同一张横幅，全列出来会显得一模一样；用名字哈希换个色，
    既保持了整体色调，又能一眼区分不同曲目。
    """
    h = hashlib.md5(key.encode("utf-8")).digest()
    hue = h[0] * 360 // 255
    col = QColor.fromHsv(hue, 170, 210, alpha)
    out = QPixmap(pix_.size())
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.drawPixmap(0, 0, pix_)
    p.setCompositionMode(QPainter.CompositionMode_SourceAtop)
    p.fillRect(out.rect(), col)
    p.end()
    return out


def rounded_path(r: QRectF, radius: float) -> QPainterPath:
    """圆角矩形路径（画布裁剪和描边共用）。"""
    path = QPainterPath()
    path.addRoundedRect(r, radius, radius)
    return path


def blurred(pm: QPixmap, radius: float = 9) -> QPixmap:
    """把一张图整体模糊（缩小→模糊→放大，速度比直接大图模糊快很多）。

    卡片靠它做「透过玻璃看背景」的效果：纯色块是最容易显塑料的地方。
    """
    if pm.isNull():
        return pm
    small = pm.scaled(max(1, pm.width() // 3), max(1, pm.height() // 3),
                      Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    scene = QGraphicsScene()
    item = QGraphicsPixmapItem(small)
    eff = QGraphicsBlurEffect()
    eff.setBlurRadius(radius)
    eff.setBlurHints(QGraphicsBlurEffect.QualityHint)
    item.setGraphicsEffect(eff)
    scene.addItem(item)

    img = QImage(small.size(), QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    scene.render(p)
    p.end()
    return QPixmap.fromImage(img).scaled(pm.size(), Qt.IgnoreAspectRatio,
                                         Qt.SmoothTransformation)


_THUMB_AREAS = [
    (0.02, 0.04, 0.40),   # 左侧楼阁
    (0.26, 0.00, 0.34),   # 中部山峦
    (0.56, 0.02, 0.38),   # 编钟架
    (0.72, 0.16, 0.28),   # 钟体特写
    (0.10, 0.18, 0.24),   # 远山云海
    (0.42, 0.30, 0.30),   # 云雾与塔
]


def song_thumb(name: str, size: int = 88) -> QPixmap:
    """按曲名从横幅里裁一块当封面。

    曲库每行都用同一张图会显得很假；按名字哈希挑不同的区域和缩放，
    再叠一层色相，看起来就像各自不同的唱片封面。
    """
    src = pix("hero.png")
    if src.isNull():
        return src
    h = hashlib.md5(name.encode("utf-8")).digest()
    fx, fy, fz = _THUMB_AREAS[h[0] % len(_THUMB_AREAS)]
    side = int(src.width() * (fz + (h[1] % 7) * 0.01))
    x = min(max(0, int(src.width() * fx)), src.width() - side)
    y = min(max(0, int(src.height() * fy)), src.height() - side)
    crop = src.copy(x, y, side, side).scaled(size, size, Qt.IgnoreAspectRatio,
                                             Qt.SmoothTransformation)
    crop = tint(crop, name, alpha=74)

    # 暗角 + 一点金色反光，缩略图看起来才像一张独立的封面
    out = QPixmap(crop.size())
    out.fill(Qt.transparent)
    q = QPainter(out)
    q.setRenderHint(QPainter.Antialiasing)
    q.drawPixmap(0, 0, crop)
    vg = QRadialGradient(QPointF(size * 0.5, size * 0.42), size * 0.78)
    vg.setColorAt(0.55, QColor(0, 0, 0, 0))
    vg.setColorAt(1.0, QColor(0, 0, 0, 105))
    q.fillRect(out.rect(), QBrush(vg))
    gloss = QLinearGradient(0, 0, size * 0.7, size)
    gloss.setColorAt(0.0, QColor(255, 232, 190, 28))
    gloss.setColorAt(0.6, QColor(255, 232, 190, 0))
    q.fillRect(out.rect(), QBrush(gloss))
    q.end()
    return out


def glow(widget: QWidget, color: str = "#000000", blur: int = 26, dy: int = 8) -> None:
    """给控件加一层柔和投影，制造「浮在背景上」的层次。"""
    eff = QGraphicsDropShadowEffect(widget)
    eff.setBlurRadius(blur)
    eff.setOffset(0, dy)
    eff.setColor(QColor(color))
    widget.setGraphicsEffect(eff)


def draw_cover_ring(p: QPainter, r: QRectF) -> None:
    """封面外的金色细环（设计稿里每张小图都有）。"""
    p.setPen(QPen(QColor(217, 178, 106, 90), 1))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), 10, 10)


# ---------------------------------------------------------------- 基础控件

class Card(QFrame):
    """磨砂玻璃卡片。

    设计稿里的面板不是一块纯色：底图会透过面板，四角还有鎏金纹样。
    做法是先把窗口背景的模糊副本铺进来，再叠青绿玻璃、暖光和双道金边。
    """

    RADIUS = 18

    def __init__(self, parent=None, soft: bool = False):
        super().__init__(parent)
        self.setObjectName("CardSoft" if soft else "Card")
        self._soft = soft

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = rounded_path(r, self.RADIUS)
        p.setClipPath(path)

        # ① 背景的模糊副本：玻璃感的关键
        layer = getattr(self.window(), "background_layer", None)
        pm = layer() if callable(layer) else None
        if pm is not None and not pm.isNull():
            g = self.mapTo(self.window(), QPoint(0, 0))
            p.drawPixmap(0, 0, self.width(), self.height(), pm,
                         g.x(), g.y(), self.width(), self.height())
        else:
            p.fillPath(path, QColor(10, 24, 21))

        # ② 青绿玻璃染色：上浅下深，底部沉下去
        grad = QLinearGradient(0, 0, 0, self.height())
        if self._soft:
            grad.setColorAt(0.0, QColor(14, 38, 33, 186))
            grad.setColorAt(1.0, QColor(4, 13, 11, 220))
        else:
            grad.setColorAt(0.0, QColor(12, 34, 29, 206))
            grad.setColorAt(0.55, QColor(7, 21, 18, 228))
            grad.setColorAt(1.0, QColor(4, 12, 10, 238))
        p.fillPath(path, QBrush(grad))

        # ③ 右上角暖光：油灯从画面外照进来
        warm = QRadialGradient(QPointF(self.width() * 0.88, -self.height() * 0.12),
                               max(120.0, self.width() * 0.9))
        warm.setColorAt(0.0, QColor(232, 186, 108, 30))
        warm.setColorAt(1.0, QColor(232, 186, 108, 0))
        p.fillPath(path, QBrush(warm))

        # ④ 顶部一道冷高光
        sheen = QLinearGradient(0, 0, 0, 58)
        sheen.setColorAt(0.0, QColor(255, 255, 255, 24))
        sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.fillPath(path, QBrush(sheen))

        p.setClipping(False)
        self._frame(p, r)
        p.end()

    def _frame(self, p: QPainter, r: QRectF) -> None:
        p.setBrush(Qt.NoBrush)
        # 外圈金线
        p.setPen(QPen(QColor(217, 178, 106, 88 if self._soft else 108), 1.0))
        p.drawRoundedRect(r, self.RADIUS, self.RADIUS)
        # 内圈极淡的冷线，边框看起来有厚度
        p.setPen(QPen(QColor(255, 240, 205, 20), 1.0))
        p.drawRoundedRect(r.adjusted(2.5, 2.5, -2.5, -2.5),
                          self.RADIUS - 2, self.RADIUS - 2)
        if not self._soft:
            self._corners(p, r)

    def _corners(self, p: QPainter, r: QRectF) -> None:
        """四角鎏金回纹：外层长角 + 内层短角。"""
        gold = QColor(226, 188, 118, 205)
        faint = QColor(226, 188, 118, 105)
        pad, outer, inner, off = 12, 22, 11, 5
        for x, y, dx, dy in ((r.left() + pad, r.top() + pad, 1, 1),
                             (r.right() - pad, r.top() + pad, -1, 1),
                             (r.left() + pad, r.bottom() - pad, 1, -1),
                             (r.right() - pad, r.bottom() - pad, -1, -1)):
            p.setPen(QPen(gold, 1.6, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(x, y), QPointF(x + outer * dx, y))
            p.drawLine(QPointF(x, y), QPointF(x, y + outer * dy))

            p.setPen(QPen(faint, 1.2, Qt.SolidLine, Qt.RoundCap))
            ix, iy = x + off * dx, y + off * dy
            p.drawLine(QPointF(ix, iy), QPointF(ix + inner * dx, iy))
            p.drawLine(QPointF(ix, iy), QPointF(ix, iy + inner * dy))


class NavButton(QPushButton):
    """侧边栏导航项：左边一个手绘小图标，右边文字。

    底色/选中态交给 QSS（padding-left 留出图标位），图标在本类里补画。
    """

    def __init__(self, glyph: str, text: str, parent=None):
        super().__init__(text, parent)
        self.setObjectName("Nav")
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(44)
        self._glyph = glyph
        self._hover = False
        self._press = 0.0

    def enterEvent(self, e):
        self._hover = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False
        self.update()
        super().leaveEvent(e)

    def _get_press(self) -> float:
        return getattr(self, "_press", 0.0)

    def _set_press(self, v: float) -> None:
        self._press = v
        self.update()

    press = pyqtProperty(float, _get_press, _set_press)

    def _anim_press(self, to: float, ms: int) -> None:
        anim = QPropertyAnimation(self, b"press", self)
        anim.setDuration(ms)
        anim.setStartValue(float(self._get_press()))
        anim.setEndValue(float(to))
        anim.setEasingCurve(QEasingCurve.OutCubic)
        anim.start(QPropertyAnimation.DeleteWhenStopped)
        self._anim_ref = anim

    def mousePressEvent(self, e):
        self._anim_press(1.0, 70)
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        self._anim_press(0.0, 220)
        super().mouseReleaseEvent(e)

    def paintEvent(self, e):
        super().paintEvent(e)  # 先让 QSS 把底和文字画好
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        # 按下时整条略微内缩 + 压暗，松手弹回
        pr = self._get_press()
        if pr > 0.01:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, int(46 * pr)))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 12, 12)
        col = QColor("#10201a" if self.isChecked()
                     else (theme.TEXT if self._hover else theme.MUTED))
        p.translate(14, (self.height() - 18) / 2)
        paint_glyph(p, self._glyph, 18, 18, col)
        # 选中项右侧的小折角，呼应设计稿
        if self.isChecked():
            cy = self.height() / 2
            x = self.width() - 24
            p.setPen(QPen(QColor('#10201a'), 1.6, Qt.SolidLine, Qt.RoundCap))
            p.drawPolyline(QPointF(x, cy - 5), QPointF(x + 4, cy), QPointF(x, cy + 5))
        p.end()


class Chip(QPushButton):
    """推荐灵感之类的小胶囊按钮。"""

    def __init__(self, text: str, parent=None):
        super().__init__(text, parent)
        self.setObjectName("Chip")
        self.setCursor(Qt.PointingHandCursor)


def paint_glyph(p: QPainter, kind: str, w: int, h: int, col: QColor) -> None:
    """在 (w, h) 区域中心画一个手绘图标（不依赖字体字形，避免出现方块）。"""
    cx, cy = w / 2.0, h / 2.0
    s = w * 0.30
    p.setPen(QPen(col, max(1.3, w / 22), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(col)

    if kind == "play":
        tri = QPainterPath()
        tri.moveTo(cx - s * 0.55, cy - s)
        tri.lineTo(cx + s * 0.95, cy)
        tri.lineTo(cx - s * 0.55, cy + s)
        tri.closeSubpath()
        p.drawPath(tri)
    elif kind == "pause":
        bw = s * 0.55
        p.drawRoundedRect(QRectF(cx - s * 0.95, cy - s, bw, 2 * s), 2, 2)
        p.drawRoundedRect(QRectF(cx + s * 0.40, cy - s, bw, 2 * s), 2, 2)
    elif kind == "stop":
        p.drawRoundedRect(QRectF(cx - s, cy - s, 2 * s, 2 * s), 3, 3)
    elif kind in ("prev", "next"):
        d = -1 if kind == "prev" else 1          # d=-1 指左（上一首），d=+1 指右
        tri = QPainterPath()
        tri.moveTo(cx - d * s, cy - s)           # 竖底边
        tri.lineTo(cx + d * s * 0.72, cy)        # 尖端
        tri.lineTo(cx - d * s, cy + s)
        tri.closeSubpath()
        p.drawPath(tri)
        bar_x = cx + d * s * 1.35 - 0.85
        p.drawRoundedRect(QRectF(bar_x, cy - s, 1.7, 2 * s), 1, 1)
    elif kind == "list":
        for i in (-1, 0, 1):
            y = cy + i * s * 0.95
            p.drawLine(QPointF(cx - s * 1.2, y), QPointF(cx + s * 1.1, y))
            p.drawEllipse(QPointF(cx - s * 1.45, y), 1.1, 1.1)
    elif kind == "loop":
        p.setBrush(Qt.NoBrush)
        p.drawArc(QRectF(cx - s, cy - s, 2 * s, 2 * s), 40 * 16, 280 * 16)
        arrow = QPainterPath()
        ax, ay = cx + s * 0.78, cy - s * 0.72
        arrow.moveTo(ax - 3.2, ay - 3.0)
        arrow.lineTo(ax + 3.8, ay)
        arrow.lineTo(ax - 3.2, ay + 3.0)
        arrow.closeSubpath()
        p.setBrush(col)
        p.drawPath(arrow)
    elif kind == "plus":
        p.drawLine(QPointF(cx - s, cy), QPointF(cx + s, cy))
        p.drawLine(QPointF(cx, cy - s), QPointF(cx, cy + s))
    elif kind == "download":
        p.drawLine(QPointF(cx, cy - s * 1.1), QPointF(cx, cy + s * 0.35))
        arrow = QPainterPath()
        arrow.moveTo(cx - s * 0.62, cy - s * 0.1)
        arrow.lineTo(cx, cy + s * 0.55)
        arrow.lineTo(cx + s * 0.62, cy - s * 0.1)
        arrow.closeSubpath()
        p.drawPath(arrow)
        p.drawLine(QPointF(cx - s * 1.05, cy + s * 1.0), QPointF(cx + s * 1.05, cy + s * 1.0))
    elif kind == "dots":
        for i in (-1, 0, 1):
            p.drawEllipse(QPointF(cx + i * s * 0.85, cy), 1.6, 1.6)
    elif kind == "trash":
        p.setBrush(Qt.NoBrush)
        p.drawLine(QPointF(cx - s, cy - s * 0.7), QPointF(cx + s, cy - s * 0.7))
        p.drawLine(QPointF(cx - s * 0.45, cy - s * 1.15), QPointF(cx + s * 0.45, cy - s * 1.15))
        p.drawRoundedRect(QRectF(cx - s * 0.75, cy - s * 0.7, s * 1.5, s * 1.85), 2, 2)
    elif kind == "send":
        plane = QPainterPath()
        plane.moveTo(cx - s * 1.0, cy - s * 0.55)
        plane.lineTo(cx + s * 1.15, cy)
        plane.lineTo(cx - s * 1.0, cy + s * 0.55)
        plane.lineTo(cx - s * 0.62, cy)
        plane.closeSubpath()
        p.drawPath(plane)
    elif kind == "volume":
        spk = QPainterPath()
        spk.moveTo(cx - s * 1.2, cy - s * 0.42)
        spk.lineTo(cx - s * 0.55, cy - s * 0.42)
        spk.lineTo(cx + s * 0.05, cy - s * 0.95)
        spk.lineTo(cx + s * 0.05, cy + s * 0.95)
        spk.lineTo(cx - s * 0.55, cy + s * 0.42)
        spk.lineTo(cx - s * 1.2, cy + s * 0.42)
        spk.closeSubpath()
        p.drawPath(spk)
        p.setBrush(Qt.NoBrush)
        p.drawArc(QRectF(cx + s * 0.05, cy - s * 0.75, s * 1.1, s * 1.5), -60 * 16, 120 * 16)
        p.drawArc(QRectF(cx - s * 0.05, cy - s * 1.05, s * 1.7, s * 2.1), -60 * 16, 120 * 16)
    elif kind == "refresh":
        p.setBrush(Qt.NoBrush)
        p.drawArc(QRectF(cx - s, cy - s, 2 * s, 2 * s), 30 * 16, 300 * 16)
        arrow = QPainterPath()
        arrow.moveTo(cx + s * 0.95, cy - s * 0.95)
        arrow.lineTo(cx + s * 1.35, cy - s * 0.25)
        arrow.lineTo(cx + s * 0.5, cy - s * 0.35)
        arrow.closeSubpath()
        p.setBrush(col)
        p.drawPath(arrow)
    elif kind == "music":
        p.drawEllipse(QPointF(cx - s * 0.55, cy + s * 0.62), s * 0.62, s * 0.5)
        p.drawLine(QPointF(cx + s * 0.07, cy + s * 0.5), QPointF(cx + s * 0.07, cy - s * 1.05))
        p.setBrush(Qt.NoBrush)
        flag = QPainterPath()
        flag.moveTo(cx + s * 0.07, cy - s * 1.05)
        flag.cubicTo(cx + s * 0.95, cy - s * 0.9, cx + s * 1.0, cy - s * 0.15,
                     cx + s * 0.45, cy + s * 0.15)
        p.drawPath(flag)
    elif kind == "spark":
        star = QPainterPath()
        star.moveTo(cx, cy - s * 1.4)
        star.quadTo(cx + s * 0.24, cy - s * 0.24, cx + s * 1.4, cy)
        star.quadTo(cx + s * 0.24, cy + s * 0.24, cx, cy + s * 1.4)
        star.quadTo(cx - s * 0.24, cy + s * 0.24, cx - s * 1.4, cy)
        star.quadTo(cx - s * 0.24, cy - s * 0.24, cx, cy - s * 1.4)
        star.closeSubpath()
        p.drawPath(star)
    elif kind == "home":
        p.setBrush(Qt.NoBrush)
        roof = QPainterPath()
        roof.moveTo(cx - s * 1.15, cy - s * 0.05)
        roof.lineTo(cx, cy - s * 1.15)
        roof.lineTo(cx + s * 1.15, cy - s * 0.05)
        p.drawPath(roof)
        p.drawRoundedRect(QRectF(cx - s * 0.72, cy - s * 0.05, s * 1.44, s * 1.15), 2, 2)
    elif kind == "chat":
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(QRectF(cx - s * 1.25, cy - s * 0.95, s * 2.5, s * 1.55), 5, 5)
        tail = QPainterPath()
        tail.moveTo(cx - s * 0.55, cy + s * 0.6)
        tail.lineTo(cx - s * 0.85, cy + s * 1.2)
        tail.lineTo(cx + s * 0.05, cy + s * 0.6)
        p.drawPath(tail)
    elif kind == "gear":
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPointF(cx, cy), s * 0.55, s * 0.55)
        for i in range(6):
            a = math.radians(i * 60)
            p.drawLine(QPointF(cx + math.cos(a) * s * 0.85, cy + math.sin(a) * s * 0.85),
                       QPointF(cx + math.cos(a) * s * 1.25, cy + math.sin(a) * s * 1.25))


class Glyph(QWidget):
    """静态图标（不可点），用于卡片标题前的小装饰。"""

    def __init__(self, kind: str, size: int = 20, color: str = theme.GOLD, parent=None):
        super().__init__(parent)
        self.kind = kind
        self.color = color
        self.setFixedSize(size, size)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        paint_glyph(p, self.kind, self.width(), self.height(), QColor(self.color))
        p.end()


class GlyphButton(QPushButton):
    """手绘图标按钮：不用字体图标，避免缺字形显示成方块。

    kind: play / pause / prev / next / stop / list / loop / plus / download
          / dots / trash / send / volume / refresh
    size: 直径（像素）
    accent: True 时用金色描边（用于主操作）
    """

    def __init__(self, kind: str, size: int = 30, accent: bool = False, parent=None):
        super().__init__(parent)
        self.kind = kind
        self.accent = accent
        self.setFixedSize(size, size)
        self.setCursor(Qt.PointingHandCursor)
        self.setObjectName("PlayBig" if accent else "Icon")
        self._hover = False
        self.setToolTip({"prev": "上一首", "next": "下一首", "play": "播放",
                         "pause": "暂停", "stop": "停止", "list": "播放列表",
                         "loop": "单曲循环", "plus": "加入播放列表",
                         "download": "下载 WAV", "dots": "更多",
                         "trash": "从曲库删除", "send": "开始生成",
                         "volume": "音量", "refresh": "刷新"}.get(kind, ""))

    # ---- 交互：悬停提亮 + 按下轻微缩放（iOS 的「手感」）
    @property
    def hovering(self) -> bool:
        return getattr(self, "_hover_v", 0.0) > 0.5

    def _anim(self, prop: bytes, to: float, ms: int) -> None:
        anim = QPropertyAnimation(self, prop, self)
        anim.setDuration(ms)
        anim.setStartValue(float(self.property(prop.decode())))
        anim.setEndValue(float(to))
        anim.setEasingCurve(QEasingCurve.OutCubic)
        anim.start(QPropertyAnimation.DeleteWhenStopped)
        setattr(self, "_anim_ref", anim)          # 防止动画对象被回收

    def _get_hover_v(self) -> float:
        return getattr(self, "_hover_v", 0.0)

    def _set_hover_v(self, v: float) -> None:
        self._hover_v = v
        self.update()

    hover_v = pyqtProperty(float, _get_hover_v, _set_hover_v)

    def _get_press(self) -> float:
        return getattr(self, "_press", 0.0)

    def _set_press(self, v: float) -> None:
        self._press = v
        self.update()

    press = pyqtProperty(float, _get_press, _set_press)

    def enterEvent(self, e):
        self._hover = True
        self._anim(b"hover_v", 1.0, 130)
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False
        self._anim(b"hover_v", 0.0, 180)
        super().leaveEvent(e)

    def mousePressEvent(self, e):
        self._anim(b"press", 1.0, 70)
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        self._anim(b"press", 0.0, 220)
        super().mouseReleaseEvent(e)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()

        # 按下时整枚按钮缩到 94%，松手弹回 —— 这就是「流畅反馈」的来源
        scale = 1.0 - 0.06 * self._get_press()
        if scale != 1.0:
            p.translate(w / 2, h / 2)
            p.scale(scale, scale)
            p.translate(-w / 2, -h / 2)

        if self.kind in ("play", "pause") and not self.accent:
            # 歌单行里的小播放钮：一圈很淡的圆底，悬停时亮一点
            p.setPen(QPen(QColor(217, 178, 106, 64), 1))
            p.setBrush(QColor(255, 255, 255, int(4 + 12 * self._get_hover_v())))
            p.drawEllipse(QRectF(1.5, 1.5, w - 3, h - 3))

        if self.accent:
            g = QLinearGradient(0, 0, w, h)
            g.setColorAt(0, QColor(theme.GOLD_PALE if self.hovering else theme.GOLD))
            g.setColorAt(1, QColor(theme.GOLD if self.hovering else theme.GOLD_DARK))
            p.setPen(Qt.NoPen)
            p.setBrush(g)
            p.drawEllipse(QRectF(0, 0, w, h))
            col = QColor("#1b2a16")
        else:
            if self.hovering:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(217, 178, 106, 34))
                p.drawEllipse(QRectF(1, 1, w - 2, h - 2))
            col = QColor(theme.GOLD_PALE if self.hovering else theme.GOLD)
        paint_glyph(p, self.kind, w, h, col)
        p.end()


# ---------------------------------------------------------------- 平滑滚动

class SmoothScrollArea(QScrollArea):
    """滚轮带缓动，接近 iOS 的顺滑手感（而不是一格一格跳）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setStyleSheet("QScrollArea{background:transparent}")
        self.viewport().setStyleSheet("background:transparent")
        self._target = 0
        self._anim = None

    def wheelEvent(self, e):
        bar = self.verticalScrollBar()
        if bar.maximum() <= 0:
            return super().wheelEvent(e)
        step = -e.angleDelta().y()
        if not self._anim or self._anim.state() != QPropertyAnimation.Running:
            self._target = bar.value()
        self._target = max(bar.minimum(), min(bar.maximum(), self._target + step))
        anim = QPropertyAnimation(bar, b"value", self)
        anim.setDuration(260)
        anim.setStartValue(bar.value())
        anim.setEndValue(self._target)
        anim.setEasingCurve(QEasingCurve.OutCubic)
        anim.start(QPropertyAnimation.DeleteWhenStopped)
        self._anim = anim
        e.accept()


# ---------------------------------------------------------------- 歌单行

class SongRow(QWidget):
    """曲库里的一行：序号 / 播放钮 / 封面 / 标题+副标题 / 时长 / 操作钮。

    悬停时才显示「加入列表 / 下载 / 更多」，平时保持干净（对齐设计稿）。
    """

    play = pyqtSignal(str)
    queue = pyqtSignal(str)
    download = pyqtSignal(str)
    menu = pyqtSignal(str, object)      # (歌名, 全局坐标)

    def __init__(self, index: int, item: dict, cover: QPixmap, parent=None):
        super().__init__(parent)
        self.name = item["name"]
        self.setFixedHeight(66)
        self.setCursor(Qt.PointingHandCursor)
        self._hover = False
        self._active = False
        self._hover_v = 0.0
        self._press_v = 0.0

        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 6, 12, 6)
        lay.setSpacing(12)

        self.lb_index = QLabel(f"{index:02d}")
        self.lb_index.setFixedWidth(22)
        self.lb_index.setStyleSheet(f"color:{theme.MUTED};font-family:{theme.FONT_MONO};font-size:11px")
        lay.addWidget(self.lb_index)

        self.btn_play = GlyphButton("play", 34)
        self.btn_play.clicked.connect(lambda: self.play.emit(self.name))
        lay.addWidget(self.btn_play)

        lb_cover = QLabel()
        lb_cover.setFixedSize(44, 44)
        lb_cover.setPixmap(cover_pixmap(song_thumb(self.name, 88), 44, 10))
        lay.addWidget(lb_cover)

        box = QVBoxLayout()
        box.setSpacing(2)
        self.lb_title = QLabel(self.name)
        self.lb_title.setStyleSheet("font-size:14px;font-weight:600")
        self.lb_sub = QLabel(self._subtitle(item))
        self.lb_sub.setStyleSheet(f"color:{theme.MUTED};font-size:11px")
        box.addWidget(self.lb_title)
        box.addWidget(self.lb_sub)
        lay.addLayout(box, 1)

        self.lb_dur = QLabel(fmt_ms(item.get("duration_ms", 0)))
        self.lb_dur.setStyleSheet(f"color:{theme.MUTED};font-family:{theme.FONT_MONO};font-size:12px")
        lay.addWidget(self.lb_dur)

        self.btn_queue = GlyphButton("plus", 30)
        self.btn_download = GlyphButton("download", 30)
        self.btn_menu = GlyphButton("dots", 30)
        for b in (self.btn_queue, self.btn_download, self.btn_menu):
            b.setVisible(False)
            lay.addWidget(b)
        self.btn_queue.clicked.connect(lambda: self.queue.emit(self.name))
        self.btn_download.clicked.connect(lambda: self.download.emit(self.name))
        self.btn_menu.clicked.connect(
            lambda: self.menu.emit(self.name, self.btn_menu.mapToGlobal(self.btn_menu.rect().bottomLeft())))

    # ---- 状态
    def _subtitle(self, item: dict) -> str:
        hits = item.get("hits", 0)
        steps = len(item.get("steps", []))
        return f"{hits} 次敲击 · {steps} 组指令"

    def set_active(self, active: bool) -> None:
        self._active = active
        self.btn_play.kind = "pause" if active else "play"
        self.lb_title.setStyleSheet(
            f"font-size:14px;font-weight:600;color:{theme.GOLD_PALE}" if active else "font-size:14px;font-weight:600")
        self.btn_play.update()
        self.update()

    def set_playing(self, playing: bool) -> None:
        """当前曲目在播/暂停时切换按钮图形。"""
        self.btn_play.kind = "pause" if playing else "play"
        self.btn_play.update()

    # ---- 悬停 / 按下：都带过渡，不做瞬间跳变
    def _get_hover_v(self) -> float:
        return getattr(self, "_hover_v", 0.0)

    def _set_hover_v(self, v: float) -> None:
        self._hover_v = v
        self.update()

    hover_v = pyqtProperty(float, _get_hover_v, _set_hover_v)

    def _get_press_v(self) -> float:
        return getattr(self, "_press_v", 0.0)

    def _set_press_v(self, v: float) -> None:
        self._press_v = v
        self.update()

    press_v = pyqtProperty(float, _get_press_v, _set_press_v)

    def _anim(self, prop: bytes, to: float, ms: int) -> None:
        anim = QPropertyAnimation(self, prop, self)
        anim.setDuration(ms)
        anim.setStartValue(float(self.property(prop.decode())))
        anim.setEndValue(float(to))
        anim.setEasingCurve(QEasingCurve.OutCubic)
        anim.start(QPropertyAnimation.DeleteWhenStopped)
        self._anim_ref = anim

    def enterEvent(self, e):
        self._hover = True
        self._anim(b"hover_v", 1.0, 140)
        for b in (self.btn_queue, self.btn_download, self.btn_menu):
            b.setVisible(True)
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False
        self._anim(b"hover_v", 0.0, 200)
        for b in (self.btn_queue, self.btn_download, self.btn_menu):
            b.setVisible(False)
        super().leaveEvent(e)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._anim(b"press_v", 1.0, 80)
            self.play.emit(self.name)
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        self._anim(b"press_v", 0.0, 240)
        super().mouseReleaseEvent(e)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        hv = self._get_hover_v()
        if self._active:
            g = QLinearGradient(r.left(), 0, r.right(), 0)
            g.setColorAt(0, QColor(217, 178, 106, int(34 + 14 * hv)))
            g.setColorAt(1, QColor(217, 178, 106, int(6 + 8 * hv)))
            p.setPen(QPen(QColor(217, 178, 106, 90), 1))
            p.setBrush(g)
            p.drawRoundedRect(r, 12, 12)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.GOLD))
            p.drawRoundedRect(QRectF(r.left(), r.center().y() - 11, 3, 22), 2, 2)
        # 行间一条极淡的分隔线，行与行之间有呼吸感
        if not self._active:
            p.setPen(QPen(QColor(214, 178, 110, 16), 1))
            p.drawLine(QPointF(r.left() + 46, r.bottom() + 2),
                       QPointF(r.right() - 8, r.bottom() + 2))
        if hv > 0.01:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, int(3 + 13 * hv)))
            p.drawRoundedRect(r, 12, 12)

        # 按下时整行轻微内缩，像被指尖压了一下
        if self._get_press_v() > 0.01:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, int(70 * self._get_press_v())))
            p.drawRoundedRect(r, 12, 12)

        # 正在放 / 正悬停的这一行，时长左边亮一串小波形
        if self._active or hv > 0.35:
            self._waveform(p, r, min(1.0, hv if not self._active else 1.0))

        p.end()

    def _waveform(self, p: QPainter, r: QRectF, alpha: float) -> None:
        h = hashlib.md5(self.name.encode("utf-8")).digest()
        n = 6
        bw, gap = 2.4, 2.2
        x0 = self.lb_dur.geometry().left() - (n * (bw + gap) + 12)
        cy = r.center().y()
        p.setPen(Qt.NoPen)
        for i in range(n):
            frac = 0.28 + (h[i % len(h)] / 255.0) * 0.72
            bh = 16 * frac
            col = QColor(theme.GOLD)
            col.setAlpha(int(210 * alpha * (0.55 + 0.45 * frac)))
            p.setBrush(col)
            p.drawRoundedRect(QRectF(x0 + i * (bw + gap), cy - bh / 2, bw, bh), 1.2, 1.2)


# ---------------------------------------------------------------- 顶部横幅

class HeroPanel(QWidget):
    """顶部横幅：山水素材 + 角色 + 对话气泡。

    高度固定 208，内部按宽度自适应：角色贴在左侧，气泡跟在角色右边。
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(208)
        self.bubble_text = "你好呀！我是钟灵～\n说一首曲子，我把它改编成这 13 口钟能敲的样子。"
        self.status = "钟灵 13 音 · 离线谱库"
        self._char_h = 0

    def set_status(self, text: str) -> None:
        self.status = text
        self.update()

    def paintEvent(self, e):
        """角色 + 对话气泡；背景交给主窗口的整窗山水，这里只做局部压暗。"""
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        w, h = self.width(), self.height()

        # 底部压一层暗色，让下面的卡片过渡自然
        g = QLinearGradient(0, h - 90, 0, h)
        g.setColorAt(0, QColor(6, 16, 14, 0))
        g.setColorAt(1, QColor(6, 16, 14, 170))
        p.fillRect(QRectF(0, h - 90, w, 90), g)

        # 角色：贴底、略高出画布，像坐在横幅上
        char = pix("character.png")
        if not char.isNull():
            ch = int(h * 1.06)
            cw = int(char.width() * ch / char.height())
            self._char_h = ch
            cxp = 8
            cyp = h - ch + 36
            p.drawPixmap(QRectF(cxp, cyp, cw, ch), char, QRectF(char.rect()))
            char_right = cxp + cw
        else:
            char_right = 150

        # 气泡：奶油色纸片 + 深色字，贴在设计稿的位置
        bx = char_right + 6
        bw = min(w - bx - 150, 560)
        bh = 100
        by = 34
        bubble = QRectF(bx, by, bw, bh)
        p.setPen(QPen(QColor(255, 244, 214, 120), 1))
        p.setBrush(QColor(238, 226, 197, 240))
        p.drawRoundedRect(bubble, 22, 22)

        # 小尾巴（指向角色）
        tail = QPainterPath()
        tail.moveTo(bx + 26, by + bh - 10)
        tail.lineTo(bx - 12, by + bh + 14)
        tail.lineTo(bx + 52, by + bh - 6)
        tail.closeSubpath()
        p.setBrush(QColor(238, 226, 197, 240))
        p.setPen(Qt.NoPen)
        p.drawPath(tail)

        p.setPen(QColor(58, 46, 33))
        f = QFont(self.font())
        f.setPixelSize(14)
        p.setFont(f)
        p.drawText(bubble.adjusted(22, 14, -22, -14),
                   Qt.AlignLeft | Qt.AlignVCenter | Qt.TextWordWrap, self.bubble_text)

        # 右上角状态胶囊
        f.setPixelSize(11)
        p.setFont(f)
        fm = QFontMetrics(f)
        tw = fm.horizontalAdvance(self.status) + 24
        pill = QRectF(w - tw - 18, 16, tw, 26)
        p.setPen(QPen(QColor(217, 178, 106, 72), 1))
        p.setBrush(QColor(6, 16, 14, 150))
        p.drawRoundedRect(pill, 13, 13)
        p.setPen(QColor(theme.GOLD_PALE))
        p.drawText(pill, Qt.AlignCenter, self.status)
        p.end()


# ---------------------------------------------------------------- 底部播放条

class PlayerBar(QFrame):
    """底部播放条：封面 / 曲名 / 进度 / 音量 / 传输键。"""

    prev = pyqtSignal()
    toggle = pyqtSignal()
    stop = pyqtSignal()
    next = pyqtSignal()
    seek = pyqtSignal(int)          # 用户拖动进度条（毫秒）
    volume = pyqtSignal(int)        # 0-100
    show_queue = pyqtSignal()
    loop_changed = pyqtSignal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("PlayBar")
        self.setFixedHeight(88)
        self._dragging = False
        self._looping = False

        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 10, 18, 10)
        lay.setSpacing(14)

        self.lb_cover = QLabel()
        self.lb_cover.setFixedSize(52, 52)
        self.lb_cover.setPixmap(cover_pixmap(pix("cover.png"), 52, 12))
        lay.addWidget(self.lb_cover)

        info = QVBoxLayout()
        info.setSpacing(2)
        info.setContentsMargins(0, 0, 0, 0)
        self.lb_title = QLabel("未在播放")
        self.lb_title.setStyleSheet("font-size:13px;font-weight:600")
        self.lb_sub = QLabel("选一首，或让钟灵为你谱一首")
        self.lb_sub.setStyleSheet(f"color:{theme.MUTED};font-size:11px")
        info.addWidget(self.lb_title)
        info.addWidget(self.lb_sub)
        lay.addLayout(info)

        # 进度：一条滑条 + 右侧「当前 / 总长」，与设计稿一致
        prog = QHBoxLayout()
        prog.setSpacing(12)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(0, 1000)
        self.slider.setFixedHeight(18)
        self.slider.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.slider.setCursor(Qt.PointingHandCursor)
        self.lb_time = QLabel("00:00 / 00:00")
        self.lb_time.setStyleSheet(
            f"color:{theme.MUTED};font-family:{theme.FONT_MONO};font-size:12px")
        self.lb_time.setFixedWidth(96)
        prog.addWidget(self.slider, 1)
        prog.addWidget(self.lb_time)
        lay.addLayout(prog, 1)

        # 音量
        self.btn_vol = GlyphButton("volume", 30)
        self.vol = QSlider(Qt.Horizontal)
        self.vol.setRange(0, 100)
        self.vol.setValue(80)
        self.vol.setFixedWidth(78)
        self.vol.setFixedHeight(18)
        lay.addWidget(self.btn_vol)
        lay.addWidget(self.vol)
        self.btn_vol.clicked.connect(lambda: self.vol.setValue(0 if self.vol.value() > 0 else 80))

        # 传输键
        self.btn_prev = GlyphButton("prev", 32)
        self.btn_play = GlyphButton("play", 44, accent=True)
        self.btn_next = GlyphButton("next", 32)
        lay.addWidget(self.btn_prev)
        lay.addWidget(self.btn_play)
        lay.addWidget(self.btn_next)

        self.btn_list = GlyphButton("list", 32)
        self.btn_loop = GlyphButton("loop", 32)
        lay.addWidget(self.btn_list)
        lay.addWidget(self.btn_loop)

        # ---- 信号
        self.btn_prev.clicked.connect(self.prev)
        self.btn_next.clicked.connect(self.next)
        self.btn_play.clicked.connect(self.toggle)
        self.btn_list.clicked.connect(self.show_queue)
        self.btn_loop.clicked.connect(self._toggle_loop)
        self.slider.sliderPressed.connect(self._drag_start)
        self.slider.sliderReleased.connect(self._drag_end)
        self.slider.sliderMoved.connect(self._drag_move)
        self.vol.valueChanged.connect(self.volume)

    # ---- 拖动进度
    def _drag_start(self):
        self._dragging = True

    def _drag_move(self, v: int):
        if self._total:
            self._set_time_text(int(self._total * v / 1000))

    def _drag_end(self):
        self._dragging = False
        if self._total:
            self.seek.emit(int(self._total * self.slider.value() / 1000))

    def _toggle_loop(self):
        self._looping = not self._looping
        self.btn_loop.setStyleSheet(
            f"color:{theme.GOLD}" if self._looping else "")
        self.loop_changed.emit(self._looping)

    _total = 0

    # ---- 对外更新
    def paintEvent(self, _e):
        """和卡片同一套玻璃质感，圆角更大一点（像设计稿底部那条长条）。"""
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = rounded_path(r, 24)
        p.setClipPath(path)
        layer = getattr(self.window(), "background_layer", None)
        pm = layer() if callable(layer) else None
        if pm is not None and not pm.isNull():
            g = self.mapTo(self.window(), QPoint(0, 0))
            p.drawPixmap(0, 0, self.width(), self.height(), pm,
                         g.x(), g.y(), self.width(), self.height())
        else:
            p.fillPath(path, QColor(8, 20, 18))
        grad = QLinearGradient(0, 0, 0, self.height())
        grad.setColorAt(0.0, QColor(13, 36, 31, 200))
        grad.setColorAt(1.0, QColor(4, 12, 10, 232))
        p.fillPath(path, QBrush(grad))
        p.setClipping(False)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(217, 178, 106, 92), 1.0))
        p.drawRoundedRect(r, 24, 24)
        p.end()

    def set_song(self, title: str, subtitle: str) -> None:
        self.title = title            # 记住当前曲名，方便外部读
        self.lb_title.setText(title)
        self.lb_sub.setText(subtitle)

    def _set_time_text(self, now_ms: int) -> None:
        """「01:05 / 03:45」这种合并显示，窄一些也不挤。"""
        self.lb_time.setText(f"{fmt_ms(max(0, now_ms))} / {fmt_ms(self._total)}")

    def set_duration(self, ms: int) -> None:
        self._total = max(0, ms)
        self._set_time_text(0)

    def set_position(self, ms: int) -> None:
        if self._dragging or not self._total:
            return
        self.slider.setValue(int(min(1000, ms * 1000 / self._total)))
        self._set_time_text(ms)

    def set_playing(self, playing: bool) -> None:
        self.btn_play.kind = "pause" if playing else "play"
        self.btn_play.update()

    def set_volume(self, v: int) -> None:
        """同步音量滑条（0-100）。"""
        self.vol.setValue(max(0, min(100, int(v))))

    def set_loop(self, on: bool) -> None:
        self._looping = on
        self.btn_loop.setStyleSheet(f"color:{theme.GOLD}" if on else "")

class BellLights(QWidget):
    """13 口钟的灯带：试听时按时间线亮起，给「正在敲哪口钟」一个直观反馈。

    只依赖报文里的 ``at`` 与 ``channels``，不碰音频，所以拖动进度条也能跟上。
    """

    HOLD_MS = 700          # 一次敲击亮多久（模拟钟的余音）

    def __init__(self, bells, parent=None):
        """bells: [(通道号, 显示名)]，显示名一般用简谱写法（,5 / 1 / 3'）。"""
        super().__init__(parent)
        self.bells = list(bells)
        self._events: list[tuple[int, list[int]]] = []
        self._pos = 0
        self.setMinimumHeight(62)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    # ---- 数据

    def set_steps(self, steps: list) -> None:
        """把报文压成 [(相对时间, [通道...])]，只保留真正敲钟的 step。"""
        events = []
        at = 0
        for step in steps or []:
            chans, gap = [], 0
            for cmd in step or []:
                if not isinstance(cmd, dict):
                    continue
                if cmd.get("action") in ("FLASH_OFF", "FLASH_ON"):
                    chans.extend(cmd.get("channels") or [])
                gap = max(gap, int(cmd.get("interval_ms") or 0))
            if chans:
                events.append((at, chans))
            at += gap
        self._events = events
        self.update()

    def tick(self, pos_ms: int) -> None:
        """播放进度变化时调用（毫秒）。"""
        self._pos = max(0, int(pos_ms))
        self.update()

    def clear(self) -> None:
        self._pos = 0
        self.update()

    # ---- 绘制

    def _lit(self) -> set[int]:
        lit = set()
        for at, chans in self._events:
            if at <= self._pos < at + self.HOLD_MS:
                lit.update(chans)
        return lit

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), Qt.transparent)

        n = max(1, len(self.bells))
        cell = self.width() / n
        lit = self._lit()
        h = 46.0
        y = (self.height() - h) / 2

        for i, (ch, label) in enumerate(self.bells):
            x = cell * i + cell * 0.12
            w = cell * 0.76
            on = ch in lit

            if on:   # 亮起：金色径向渐变 + 描边
                g = QRadialGradient(QPointF(x + w / 2, y + h / 2), w * 0.9)
                g.setColorAt(0.0, QColor("#f7de9f"))
                g.setColorAt(0.7, QColor("#d9b26a"))
                g.setColorAt(1.0, QColor("#a87b33"))
                p.setBrush(g)
                p.setPen(QPen(QColor("#ffe9b8"), 1.4))
            else:
                p.setBrush(QColor(theme.CARD_HI))
                p.setPen(QPen(QColor(214, 178, 110, 60), 1.0))
            p.drawRoundedRect(QRectF(x, y, w, h), 8, 8)

            # 简谱名（,5 / 1 / 3'）居中
            f = QFont(self.font())
            f.setPointSize(11)
            f.setBold(on)
            p.setFont(f)
            p.setPen(QColor("#20160a" if on else theme.MUTED))
            p.drawText(QRectF(x, y + 4, w, h - 16), Qt.AlignCenter, label)

            # 通道号：右下角一个小号数字
            f2 = QFont(self.font())
            f2.setPointSize(7)
            p.setFont(f2)
            p.setPen(QColor("#4d3a18" if on else "rgba(143,163,155,0.55)"))
            p.drawText(QRectF(x, y + 2, w - 5, h - 6), Qt.AlignRight | Qt.AlignBottom, str(ch))

        p.end()
