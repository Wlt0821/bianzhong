"""主窗口：侧边栏 + 横幅 + 曲库 + 生成面板 + 播放条。

页面结构（对齐设计稿）：

    ┌───────────┬─────────────────────────────────────────────┐
    │  侧边栏   │  顶部横幅（山水 + 角色 + 气泡）              │
    │  徽标     ├──────────────────────────┬──────────────────┤
    │  导航     │  我的歌单（列表）        │  生成音乐         │
    │           ├──────────────────────────┴──────────────────┤
    │           │  底部播放条                                 │
    └───────────┴─────────────────────────────────────────────┘

数据全部走本地：曲库 out/songs.json，音频 out/.cache/*.wav，
生成直接调用 bianzhong.graph.run（不起 HTTP 服务）。
"""

from __future__ import annotations

import shutil
from pathlib import Path

from PyQt5.QtCore import (QEasingCurve, QPoint, QPropertyAnimation, QSize, Qt, QThread, QTimer,
                          pyqtSignal)
from PyQt5.QtGui import QColor, QFont, QLinearGradient, QPainter, QPixmap
from PyQt5.QtWidgets import (
    QButtonGroup, QComboBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout,
    QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox, QPlainTextEdit,
    QPushButton, QSizePolicy, QSpinBox, QStackedWidget,
    QTextBrowser, QTextEdit, QVBoxLayout, QWidget,
)

from bianzhong import core, graph, nodes, protocol, score

from . import library, theme
from .player import Player
from .widgets import (blurred, 
    BellLights, Card, Chip, Glyph, GlyphButton, HeroPanel, NavButton, PlayerBar, SongRow,
    SmoothScrollArea,
    cover_pixmap, glow, pix,
)

OUT = library.OUT

# 推荐灵感：给第一次用的人一点起手式
SUGGESTIONS = ["古风雅韵", "大气磅礴", "轻松治愈", "禅意空灵", "国风节奏", "梦回千年"]


class ConvertWorker(QThread):
    """后台跑一次「描述 → 编钟报文」，避免界面卡住。"""

    log = pyqtSignal(str)
    done = pyqtSignal(dict)
    failed = pyqtSignal(str)

    def __init__(self, text: str, beat_ms: int, min_gap: int, engine: str):
        super().__init__()
        self.text = text
        self.beat_ms = beat_ms
        self.min_gap = min_gap
        self.engine = engine

    def run(self) -> None:
        # 借 nodes._log 做主线程回调：每个阶段都会打一行 trace
        original = nodes._log

        def hook(state, msg):
            original(state, msg)
            self.log.emit(str(msg))

        nodes._log = hook
        try:
            state = graph.run(self.text, out_dir=str(OUT), beat_ms=self.beat_ms,
                              engine=self.engine, min_gap_ms=self.min_gap)
        except Exception as exc:  # 网络/解析/写盘都可能炸，统一兜住
            self.failed.emit(f"{type(exc).__name__}: {exc}")
            return
        finally:
            nodes._log = original

        errors = state.get("errors") or []
        if errors or not state.get("steps"):
            self.failed.emit(errors[-1] if errors else "没有生成任何指令")
            return
        result = dict(state.get("result") or {})
        result["steps_list"] = state.get("steps") or []
        result["trace"] = state.get("trace") or []
        result["warnings"] = (state.get("arranged") and state["arranged"].warnings) or []
        self.done.emit(result)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("钟灵 · 聆听千年之音")
        self.resize(1440, 880)
        self.setMinimumSize(1180, 720)

        self.current: str | None = None          # 正在播放的曲名
        self.queue: list[str] = []               # 播放列表（可增删）
        self._worker: ConvertWorker | None = None
        self._dirty_ui = False                   # 生成中锁输入

        root = QWidget()
        root.setObjectName("Root")
        self.setCentralWidget(root)
        row = QHBoxLayout(root)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        row.addWidget(self._build_sidebar())

        body = QVBoxLayout()
        body.setContentsMargins(18, 16, 18, 12)
        body.setSpacing(14)
        row.addLayout(body, 1)

        self.hero = HeroPanel()
        body.addWidget(self.hero)

        # 页面栈：首页 / 对话 / 创作空间 / 设置
        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_home())
        self.stack.addWidget(self._build_chat())
        self.stack.addWidget(self._build_studio())
        self.stack.addWidget(self._build_settings())
        body.addWidget(self.stack, 1)

        # 播放条
        self._bg_blur = None
        self.player = Player(self)
        self.bar = PlayerBar()
        body.addWidget(self.bar)
        self._wire_player()

        # 数据初始化
        self.refresh_library()
        self.refresh_llm_badge()
        self.bar.set_volume(70)

    # ================================================================ 侧边栏

    def _build_sidebar(self) -> QWidget:
        side = QFrame()
        side.setObjectName("Sidebar")
        side.setFixedWidth(238)
        v = QVBoxLayout(side)
        v.setContentsMargins(16, 20, 16, 16)
        v.setSpacing(6)

        logo = QLabel()
        logo.setFixedSize(64, 64)
        logo.setPixmap(cover_pixmap(pix("logo.png"), 64, 32))
        glow(logo, "#d9b26a66", 30, 6)
        lbox = QHBoxLayout()
        lbox.addWidget(logo)
        lbox.addStretch(1)
        v.addLayout(lbox)
        v.addSpacing(10)

        title = QLabel("钟灵")
        title.setObjectName("BrandTitle")
        sub = QLabel("聆听千年之音")
        sub.setObjectName("BrandSub")
        v.addWidget(title)
        v.addWidget(sub)
        v.addSpacing(18)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        navs = [("Home", "逛一逛"), ("Chat", "对话"), ("Studio", "创作空间"), ("Settings", "设置")]
        glyphs = ["home", "chat", "music", "gear"]
        for i, ((_, text), g) in enumerate(zip(navs, glyphs)):
            btn = NavButton(g, text)
            btn.setChecked(i == 0)
            btn.clicked.connect(lambda _=False, idx=i: self.goto_page(idx))
            self.nav_group.addButton(btn, i)
            v.addWidget(btn)

        v.addStretch(1)

        tip = QLabel("13 口编钟 · 音域 ,5 ~ 3'")
        tip.setObjectName("Hint")
        tip.setWordWrap(True)
        v.addWidget(tip)
        return side

    # ---------------------------------------------------------------- 背景
    def background_layer(self):
        """整窗背景的模糊副本（卡片拿它做磨砂玻璃），尺寸变了才重算。"""
        size = self.size()
        if self._bg_blur is not None and self._bg_blur.size() == size:
            return self._bg_blur
        if size.width() <= 0 or size.height() <= 0:
            return None
        src = pix("hero.png")
        if src.isNull():
            return None
        scaled = src.scaled(size, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        scaled = scaled.copy((scaled.width() - size.width()) // 2,
                             (scaled.height() - size.height()) // 2,
                             size.width(), size.height())
        self._bg_blur = blurred(scaled, 9.0)
        return self._bg_blur

    def resizeEvent(self, e):
        self._bg_blur = None          # 尺寸变了，模糊层作废
        super().resizeEvent(e)

    def goto_page(self, index: int) -> None:
        if index == self.stack.currentIndex():
            return
        self.stack.setCurrentIndex(index)
        self.nav_group.button(index).setChecked(True)
        self._fade_in(self.stack.currentWidget())

    # ================================================================ 背景与动效

    def paintEvent(self, e) -> None:
        """整窗山水背景 + 自下而上的暗色渐变。

        卡片是半透明的，背景会从它们下面透出来，接近设计稿那种「照片打底」的观感。
        """
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        hero = pix("hero.png")
        if not hero.isNull() and self.width() > 0 and self.height() > 0:
            sw = max(self.width() / hero.width(), self.height() / hero.height())
            pw, ph = int(hero.width() * sw), int(hero.height() * sw)
            p.drawPixmap((self.width() - pw) // 2, (self.height() - ph) // 2, pw, ph, hero)
        g = QLinearGradient(0, 0, 0, self.height())
        g.setColorAt(0.00, QColor(5, 12, 10, 116))
        g.setColorAt(0.42, QColor(4, 10, 9, 214))
        g.setColorAt(1.00, QColor(3, 8, 7, 244))
        p.fillRect(self.rect(), g)
        p.end()

    def _fade_in(self, widget: QWidget, ms: int = 200) -> None:
        """切页淡入，制造 iOS 那种轻快的转场。"""
        from PyQt5.QtWidgets import QGraphicsOpacityEffect

        eff = QGraphicsOpacityEffect(widget)
        eff.setOpacity(0.0)
        widget.setGraphicsEffect(eff)
        anim = QPropertyAnimation(eff, b"opacity", widget)
        anim.setDuration(ms)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.OutCubic)
        anim.finished.connect(lambda: widget.setGraphicsEffect(None))
        anim.start(QPropertyAnimation.DeleteWhenStopped)
        self._fade = anim          # 留住引用，防止动画被回收

    # ================================================================ 首页

    def _build_home(self) -> QWidget:
        page = QWidget()
        h = QHBoxLayout(page)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(14)
        h.addWidget(self._build_library_card(), 7)
        h.addWidget(self._build_gen_card(), 4)
        return page

    def _build_library_card(self) -> QWidget:
        card = Card()
        v = QVBoxLayout(card)
        v.setContentsMargins(16, 14, 12, 10)
        v.setSpacing(10)

        head = QHBoxLayout()
        head.setSpacing(8)
        ic = Glyph("music", 20)
        t = QLabel("我的歌单")
        t.setObjectName("CardTitle")
        self.lb_count = QLabel("共 0 首")
        self.lb_count.setObjectName("CountPill")
        head.addWidget(ic)
        head.addWidget(t)
        head.addWidget(self.lb_count)
        head.addStretch(1)

        btn_refresh = QPushButton("刷新")
        btn_refresh.setObjectName("Ghost")
        btn_refresh.setCursor(Qt.PointingHandCursor)
        btn_refresh.clicked.connect(self.refresh_library)
        btn_clear = QPushButton("清空列表")
        btn_clear.setObjectName("Ghost")
        btn_clear.setCursor(Qt.PointingHandCursor)
        btn_clear.clicked.connect(self.clear_all)
        head.addWidget(btn_refresh)
        head.addWidget(btn_clear)
        v.addLayout(head)

        self.scroll = SmoothScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        holder = QWidget()
        self.rows_box = QVBoxLayout(holder)
        self.rows_box.setContentsMargins(0, 0, 6, 0)
        self.rows_box.setSpacing(2)
        self.rows_box.addStretch(1)
        self.scroll.setWidget(holder)
        v.addWidget(self.scroll, 1)
        return card

    def _build_gen_card(self) -> QWidget:
        card = Card()
        v = QVBoxLayout(card)
        v.setContentsMargins(16, 14, 16, 12)
        v.setSpacing(10)

        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(Glyph("spark", 18))
        t = QLabel("生成音乐")
        t.setObjectName("CardTitle")
        head.addWidget(t)
        head.addStretch(1)
        self.lb_engine = QLabel("自动")
        self.lb_engine.setObjectName("CountPill")
        head.addWidget(self.lb_engine)
        v.addLayout(head)

        self.prompt = QTextEdit()
        self.prompt.setObjectName("Prompt")
        self.prompt.setPlaceholderText("描述你想要的音乐吧...\n例如：一首古风的编钟旋律")
        self.prompt.setFixedHeight(104)
        self.prompt.textChanged.connect(self._on_prompt_changed)
        v.addWidget(self.prompt)

        foot = QHBoxLayout()
        self.lb_chars = QLabel("0/200")
        self.lb_chars.setObjectName("Hint")
        foot.addWidget(self.lb_chars)
        foot.addStretch(1)
        self.btn_send = GlyphButton("send", 42, accent=True)
        self.btn_send.clicked.connect(self.start_convert)
        foot.addWidget(self.btn_send)
        v.addLayout(foot)

        lb = QLabel("推荐灵感")
        lb.setObjectName("Hint")
        v.addWidget(lb)
        grid = QGridLayout()
        grid.setSpacing(6)
        for i, text in enumerate(SUGGESTIONS):
            chip = Chip(text)
            chip.clicked.connect(lambda _=False, s=text: self._use_suggestion(s))
            grid.addWidget(chip, i // 3, i % 3)
        v.addLayout(grid)

        lb2 = QLabel("钟灵在想什么")
        lb2.setObjectName("Hint")
        v.addWidget(lb2)
        self.log = QPlainTextEdit()
        self.log.setObjectName("Log")
        self.log.setReadOnly(True)
        self.log.setFixedHeight(112)
        self.log.setPlaceholderText("生成时会在这里实时显示每一步：识谱 → 适配音域 → 分配通道")
        v.addWidget(self.log)
        v.addStretch(1)
        return card

    # ================================================================ 对话页

    def _build_chat(self) -> QWidget:
        card = Card()
        v = QVBoxLayout(card)
        v.setContentsMargins(16, 14, 16, 14)
        v.setSpacing(10)
        t = QLabel("和钟灵聊聊")
        t.setObjectName("CardTitle")
        v.addWidget(t)

        self.chat = QTextBrowser()
        self.chat.setObjectName("Log")
        self.chat.setStyleSheet(
            f"QTextBrowser{{background:rgba(7,17,15,0.55);border:1px solid {theme.LINE};"
            f"border-radius:12px;padding:10px;font-size:13px}}")
        v.addWidget(self.chat, 1)
        # 先放一句开场白，空白页看起来才不像是坏了
        self.chat.append(
            f"<div style='color:{theme.GOLD_PALE};font-weight:600;margin-bottom:4px'>钟灵</div>"
            f"<div style='color:{theme.TEXT};line-height:1.7'>你好呀！我是钟灵～<br>"
            f"说一首歌名，或者贴一段简谱，我把它们改成这 13 口钟敲得出来的样子。</div>"
            f"<div style='color:{theme.MUTED};margin-top:10px'>试试：茉莉花 · 小星星 · 歌唱祖国</div>")

        row = QHBoxLayout()
        self.chat_input = QLineEdit()
        self.chat_input.setObjectName("Input")
        self.chat_input.setPlaceholderText("说一首曲子，或描述你想要的氛围…")
        self.chat_input.returnPressed.connect(self.start_convert)
        btn = QPushButton("发送")
        btn.setObjectName("Ghost")
        btn.clicked.connect(self.start_convert)
        row.addWidget(self.chat_input, 1)
        row.addWidget(btn)
        v.addLayout(row)
        return card

    # ================================================================ 创作空间

    def _build_studio(self) -> QWidget:
        """简谱编辑器：写谱 → 实时校验 → 试听 → 存进曲库。

        左边是编辑器（等宽字体，支持和音/附点/小节线），右边是解析状态和 13 口钟的灯带；
        每次改动 400ms 后自动重解析，状态栏会告诉你能不能演奏、移调了多少。
        """
        card = Card()
        v = QVBoxLayout(card)
        v.setContentsMargins(16, 14, 16, 14)
        v.setSpacing(10)

        # ---- 标题行：名称 + 从曲库载入 + 复制
        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(Glyph("music", 20))
        t = QLabel("创作空间")
        t.setObjectName("CardTitle")
        head.addWidget(t)
        head.addSpacing(6)

        self.studio_name = QLineEdit("未命名")
        self.studio_name.setObjectName("Input")
        self.studio_name.setFixedWidth(180)
        self.studio_name.setToolTip("保存时用这个名字")
        head.addWidget(self.studio_name)

        self.studio_pick = QComboBox()
        self.studio_pick.setObjectName("Input")
        self.studio_pick.setFixedWidth(150)
        self.studio_pick.setToolTip("从曲库载入一首来改")
        self.studio_pick.activated[str].connect(self.load_studio)
        head.addWidget(self.studio_pick)

        head.addStretch(1)
        btn_copy = QPushButton("复制简谱")
        btn_copy.setObjectName("Ghost")
        btn_copy.clicked.connect(self.copy_jianpu)
        head.addWidget(btn_copy)
        v.addLayout(head)

        # ---- 主体：左编辑器 / 右状态 + 灯带
        body = QHBoxLayout()
        body.setSpacing(12)

        left = QVBoxLayout()
        left.setSpacing(6)
        self.studio_edit = QPlainTextEdit()
        self.studio_edit.setObjectName("Log")
        self.studio_edit.setPlaceholderText(
            "在这里写简谱，例如：\n\n"
            "1 1 5 5 | 6 6 5- | 4 4 3 3 | 2 2 1-\n\n"
            "支持：,5 低音 · 1' 高音 · - 延一拍 · _ 减半 · . 附点\n"
            "      :2 指定拍数 · 1+3 和音（多钟齐鸣）· | 小节线")
        self.studio_edit.setStyleSheet(
            f"QPlainTextEdit{{background:rgba(7,17,15,0.55);border:1px solid {theme.LINE};"
            f"border-radius:12px;padding:12px;font-family:{theme.FONT_MONO};font-size:13px}}")
        self.studio_edit.textChanged.connect(self._studio_changed)
        left.addWidget(self.studio_edit, 1)

        hint = QLabel("语法：1-7 音级 · ,5 低音 · 1' 高音 · - 加一拍 · _ 减半 · . 附点 · :2 两拍 · 1+3 和音 · | 小节线")
        hint.setObjectName("Hint")
        hint.setWordWrap(True)
        left.addWidget(hint)
        body.addLayout(left, 3)

        right = QVBoxLayout()
        right.setSpacing(8)

        self.studio_stats = QLabel("等待输入…")
        self.studio_stats.setObjectName("Hint")
        self.studio_stats.setWordWrap(True)
        self.studio_stats.setStyleSheet(f"color:{theme.TEXT};font-size:12px")
        right.addWidget(self.studio_stats)

        self.studio_warn = QLabel("")
        self.studio_warn.setWordWrap(True)
        self.studio_warn.setStyleSheet(f"color:{theme.DANGER};font-size:12px")
        right.addWidget(self.studio_warn)

        self.studio_msg = QLabel("")
        self.studio_msg.setObjectName("Hint")
        self.studio_msg.setWordWrap(True)
        right.addWidget(self.studio_msg)

        lb_flow = QLabel("报文预览（前 12 组）")
        lb_flow.setObjectName("Hint")
        right.addWidget(lb_flow)
        self.studio_flow = QPlainTextEdit()
        self.studio_flow.setObjectName("Log")
        self.studio_flow.setReadOnly(True)
        self.studio_flow.setFixedHeight(190)
        right.addWidget(self.studio_flow)
        right.addStretch(1)

        body.addLayout(right, 2)
        v.addLayout(body, 1)

        # 13 口钟的灯带：横跨整张卡片，试听时按时间线亮
        bells = [(ch, core.render_jianpu(meta["midi"])) for ch, meta in core.CHANNELS.items()]
        self.studio_bells = BellLights(bells)
        v.addWidget(self.studio_bells)

        # ---- 底部：试听 / 停止 / 保存
        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.btn_studio_play = GlyphButton("play", 36, accent=True)
        self.btn_studio_play.setToolTip("试听当前编辑的内容")
        self.btn_studio_play.clicked.connect(self.studio_play)
        foot.addWidget(self.btn_studio_play)

        self.btn_studio_stop = GlyphButton("stop", 30)
        self.btn_studio_stop.setToolTip("停止")
        self.btn_studio_stop.clicked.connect(self.studio_stop)
        foot.addWidget(self.btn_studio_stop)

        foot.addSpacing(8)
        btn_save = QPushButton("保存到曲库")
        btn_save.setObjectName("Ghost")
        btn_save.clicked.connect(self.studio_save)
        foot.addWidget(btn_save)

        btn_restore = QPushButton("还原")
        btn_restore.setObjectName("Ghost")
        btn_restore.setToolTip("丢掉修改，恢复成载入时的样子")
        btn_restore.clicked.connect(self.studio_restore)
        foot.addWidget(btn_restore)

        foot.addStretch(1)
        self.studio_tip = QLabel("改完直接试听；满意了就存进曲库")
        self.studio_tip.setObjectName("Hint")
        foot.addWidget(self.studio_tip)
        v.addLayout(foot)

        # 编辑器状态
        self.studio_steps: list = []
        self._studio_loaded = ""      # 载入时的原始文本，用于「还原」
        self._studio_name0 = ""
        self._studio_timer = QTimer(self)
        self._studio_timer.setSingleShot(True)
        self._studio_timer.setInterval(400)
        self._studio_timer.timeout.connect(self.studio_parse)
        self._sync_studio_picker()
        return card

    # ---------------------------------------------------------------- 创作空间逻辑

    def _sync_studio_picker(self) -> None:
        """把曲库名字灌进「载入」下拉框（保持当前选择）。"""
        if not hasattr(self, "studio_pick"):
            return
        cur = self.studio_pick.currentText()
        self.studio_pick.blockSignals(True)
        self.studio_pick.clear()
        self.studio_pick.addItem("从曲库载入…")
        for it in library.library():
            self.studio_pick.addItem(it["name"])
        if cur:
            i = self.studio_pick.findText(cur)
            if i > 0:
                self.studio_pick.setCurrentIndex(i)
        self.studio_pick.blockSignals(False)

    def load_studio(self, name: str) -> None:
        """从曲库载入一首：转回简谱，放进编辑器。"""
        if not name or name.endswith("载入…"):
            return
        steps = library.load_songs().get(name)
        if steps is None:
            return
        self.current = name
        self._fill_studio(name, steps)
        self.studio_pick.setCurrentText(name)
        for row in getattr(self, "rows", {}).values():
            row.set_active(row.name == name)

    def _studio_changed(self) -> None:
        """输入变化：400ms 去抖后重解析，避免每敲一个字都算一遍。"""
        if hasattr(self, "_studio_timer"):
            self._studio_timer.start()

    def studio_parse(self, quiet: bool = False) -> None:
        """解析编辑器文本 → 报文；顺手更新状态栏、警告和灯带。"""
        text = self.studio_edit.toPlainText().strip()
        if not text:
            self.studio_steps = []
            self.studio_stats.setText("等待输入…")
            self.studio_warn.setText("")
            self.studio_bells.set_steps([])
            self.btn_studio_play.setEnabled(False)
            return

        title = self.studio_name.text().strip() or "未命名"
        try:
            sc = score.auto_parse(text, title=title)
            errs = score.validate(sc)
            if errs:
                raise ValueError(errs[0])
            arr = core.arrange(sc.notes)
            steps = protocol.to_steps(arr.notes, beat_ms=self.spin_beat.value())
        except Exception as exc:  # 用户写错了很正常，红字提示而不是崩
            self.studio_steps = []
            self.studio_stats.setText("解析失败")
            self.studio_warn.setText(str(exc))
            self.studio_bells.set_steps([])
            self.btn_studio_play.setEnabled(False)
            self.studio_msg.setText("")
            return

        meta = library.info(steps)
        self.studio_steps = steps
        self.studio_stats.setText(
            f"{len([n for n in arr.notes if not n.is_rest])} 个音 · {sc.total_beats:g} 拍 · "
            f"移调 {arr.transpose:+d} · {len(steps)} 组指令 · {library.fmt_ms(meta['duration_ms'])}")
        warns = list(arr.warnings or []) + list(sc.warnings or [])
        self.studio_warn.setText("；".join(warns))
        self.studio_warn.setStyleSheet(
            f"color:{theme.GOLD_PALE if warns else theme.DANGER};font-size:12px")
        self.studio_bells.set_steps(steps)
        self.btn_studio_play.setEnabled(bool(steps))
        self._studio_preview(steps)
        if not quiet:
            self.studio_msg.setText("可以试听，或保存到曲库")

    def _studio_preview(self, steps: list) -> None:
        """右栏报文预览：每一组是谁在敲、间隔多久，方便对着硬件排查。"""
        if not hasattr(self, "studio_flow"):
            return
        lines = []
        for i, step in enumerate(steps[:12]):
            chans, gap = [], 0
            for cmd in step or []:
                if not isinstance(cmd, dict):
                    continue
                chans.extend(cmd.get("channels") or [])
                gap = max(gap, int(cmd.get("interval_ms") or 0))
            head = f"{i + 1:02d}  ch {','.join(str(c) for c in chans) or '-':<9}"
            lines.append(f"{head} {gap:>5} ms")
        if len(steps) > 12:
            lines.append(f"… 共 {len(steps)} 组")
        self.studio_flow.setPlainText("\n".join(lines))

    def studio_play(self) -> None:
        """试听：把当前解析结果渲染成 WAV 交给共用的播放器。"""
        self.studio_parse(quiet=True)
        if not self.studio_steps:
            self._toast("还没解析出可演奏的内容")
            return
        name = self.studio_name.text().strip() or "未命名"
        steps = self.studio_steps
        meta = library.info(steps)
        path = library.wav_of("_studio_" + name, steps)

        # 不指向曲库曲目，免得曲库行高亮错乱
        self.current = ""
        for row in getattr(self, "rows", {}).values():
            row.set_active(False)
        self.bar.set_song(name, f"创作空间 · {meta['hits']} 次敲击 · {library.fmt_ms(meta['duration_ms'])}")
        self.bar.set_duration(meta["duration_ms"])
        self.player.load(path)
        self.studio_bells.clear()

    def studio_stop(self) -> None:
        self.player.stop()
        self.studio_bells.clear()

    def studio_save(self) -> None:
        """保存到曲库：重名会问一句，存完刷新歌单并给我一个反馈。"""
        self.studio_parse(quiet=True)
        if not self.studio_steps:
            self._toast("先让谱子能解析通过")
            return
        name = self.studio_name.text().strip()
        if not name:
            self._toast("给这首起个名字")
            return
        exists = name in library.load_songs()
        if exists:
            ok = QMessageBox.question(self, "覆盖确认", f"曲库里已经有《{name}》，覆盖它吗？",
                                      QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if ok != QMessageBox.Yes:
                return
        library.save_song(name, self.studio_steps)
        self.refresh_library()
        self._sync_studio_picker()
        self.current = name
        self.studio_msg.setText(f"已保存《{name}》· {len(self.studio_steps)} 组指令")
        self._toast("已保存" if not exists else "已覆盖")

    def studio_restore(self) -> None:
        """还原到载入时的内容（手滑改坏了用）。"""
        if not self._studio_loaded:
            return
        self.studio_name.setText(self._studio_name0)
        self.studio_edit.setPlainText(self._studio_loaded)
        self.studio_parse()

    def _tick_lights(self, pos: int) -> None:
        """播放进度 → 灯带（任何一首在放都会带动它）。"""
        if getattr(self, "studio_bells", None) is not None:
            self.studio_bells.tick(pos)

    # ================================================================ 设置页

    def _build_settings(self) -> QWidget:
        card = Card()
        v = QVBoxLayout(card)
        v.setContentsMargins(20, 18, 20, 18)
        v.setSpacing(14)
        t = QLabel("设置")
        t.setObjectName("CardTitle")
        v.addWidget(t)

        def field(label: str, widget: QWidget) -> QHBoxLayout:
            row = QHBoxLayout()
            lb = QLabel(label)
            lb.setFixedWidth(150)
            lb.setStyleSheet(f"color:{theme.MUTED};font-size:12px")
            row.addWidget(lb)
            row.addWidget(widget)
            row.addStretch(1)
            return row

        self.cmb_engine = QComboBox()
        self.cmb_engine.addItems(["auto（有 LangGraph 就用）", "langgraph", "mini（内置引擎）"])
        self.cmb_engine.setStyleSheet(
            f"QComboBox{{background:{theme.BG_SOFT};border:1px solid {theme.LINE};"
            f"border-radius:8px;padding:4px 8px;font-size:12px}}")
        self.cmb_engine.currentIndexChanged.connect(self._on_engine_changed)
        v.addLayout(field("生成引擎", self.cmb_engine))

        self.spin_beat = QSpinBox()
        self.spin_beat.setRange(400, 1600)
        self.spin_beat.setSingleStep(50)
        self.spin_beat.setValue(800)
        self.spin_beat.setSuffix(" ms / 拍")
        self.spin_beat.setStyleSheet(
            f"QSpinBox{{background:{theme.BG_SOFT};border:1px solid {theme.LINE};"
            f"border-radius:8px;padding:4px 8px;font-size:12px}}")
        v.addLayout(field("每拍时长", self.spin_beat))

        self.spin_gap = QSpinBox()
        self.spin_gap.setRange(0, 800)
        self.spin_gap.setSingleStep(50)
        self.spin_gap.setValue(350)
        self.spin_gap.setSuffix(" ms")
        self.spin_gap.setStyleSheet(self.spin_beat.styleSheet())
        v.addLayout(field("余音保护（间隔）", self.spin_gap))

        self.lb_llm_setting = QLabel("…")
        self.lb_llm_setting.setStyleSheet(f"color:{theme.GOLD};font-size:12px")
        v.addLayout(field("识谱模型", self.lb_llm_setting))

        self.lb_lib = QLabel(str(library.LIB))
        self.lb_lib.setStyleSheet(f"color:{theme.MUTED};font-size:12px")
        v.addLayout(field("曲库文件", self.lb_lib))

        v.addStretch(1)
        hint = QLabel("提示：改完这些参数后重新生成即可生效；曲库存在本地 JSON 里，"
                      "可以直接拷给别人。")
        hint.setObjectName("Hint")
        hint.setWordWrap(True)
        v.addWidget(hint)
        return card

    def _on_engine_changed(self, idx: int) -> None:
        self.lb_engine.setText(["自动", "LangGraph", "内置"][idx])
        self.engine_name = ["auto", "langgraph", "mini"][idx]

    engine_name = "auto"

    # ================================================================ 播放器接线

    def _wire_player(self) -> None:
        self.player.position.connect(self.bar.set_position)
        self.player.position.connect(self._tick_lights)
        self.player.duration.connect(self.bar.set_duration)
        self.player.state.connect(self._on_player_state)
        self.bar.toggle.connect(self.player.toggle)
        self.bar.seek.connect(self.player.seek)
        self.bar.volume.connect(self.player_seek_volume)
        self.bar.volume.connect(lambda v: self.player_volume(v))
        self.bar.prev.connect(lambda: self.step_track(-1))
        self.bar.next.connect(lambda: self.step_track(1))
        self.bar.show_queue.connect(self.show_queue)
        self.bar.loop_changed.connect(self._on_loop)

    def player_seek_volume(self, v: int) -> None:
        pass

    def player_volume(self, v: int) -> None:
        try:
            self.player._qt.setVolume(v)          # Qt 后端才有音量
        except Exception:
            pass

    def _on_loop(self, on: bool) -> None:
        self._loop = on

    _loop = False

    def _on_player_state(self, state: str) -> None:
        playing = state == "playing"
        self.bar.set_playing(playing)
        for row in getattr(self, "rows", {}).values():
            row.set_playing(playing and row.name == self.current)
        if state == "stopped" and self._loop and self.current:
            self.play_song(self.current)

    # ================================================================ 曲库

    def refresh_library(self) -> None:
        """重建歌单列表（数量不多，整体重建最省心）。"""
        items = library.library()
        self.items = {it["name"]: it for it in items}
        self.lb_count.setText(f"共 {len(items)} 首")

        # 清空旧行：先脱离布局再 deleteLater，否则同一帧内会和新行叠在一起
        while self.rows_box.count() > 1:
            item = self.rows_box.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

        self.rows: dict[str, SongRow] = {}
        cover = pix("cover.png")
        for i, it in enumerate(items):
            row = SongRow(i + 1, it, cover)
            row.play.connect(self.on_row_play)
            row.queue.connect(self.add_to_queue)
            row.download.connect(self.download_song)
            row.menu.connect(self.show_row_menu)
            row.set_active(it["name"] == self.current)
            self.rows[it["name"]] = row
            self.rows_box.insertWidget(self.rows_box.count() - 1, row)

        if not items:
            empty = QLabel("还没有曲子。在右边描述一首，钟灵就来敲。")
            empty.setObjectName("Hint")
            empty.setAlignment(Qt.AlignCenter)
            self.rows_box.insertWidget(0, empty)

        # 播放列表跟着曲库走：新歌自动加入，删掉的自动移除
        names = [it["name"] for it in items]
        self.queue = [n for n in self.queue if n in names] or names
        for n in names:
            if n not in self.queue:
                self.queue.append(n)

    def on_row_play(self, name: str) -> None:
        if name == self.current and self.player.playing:
            self.player.toggle()
            return
        self.play_song(name)

    def play_song(self, name: str) -> None:
        steps = library.load_songs().get(name)
        if steps is None:
            return
        path = library.wav_of(name, steps)
        meta = library.info(steps)
        self.current = name
        self.bar.set_song(name, f"钟灵改编 · {meta['hits']} 次敲击 · {library.fmt_ms(meta['duration_ms'])}")
        self.bar.set_duration(meta["duration_ms"])
        self.player.load(path)
        for row in getattr(self, "rows", {}).values():
            row.set_active(row.name == name)
        # 只在创作空间页时切换编辑内容，免得用户正在改谱被覆盖
        if self.stack.currentIndex() == 2:
            self._fill_studio(name, steps)

    def _fill_studio(self, name: str, steps: list) -> None:
        """把一首曲子的报文还原成简谱，放进编辑器（创作空间的入口）。"""
        try:
            jianpu = protocol.steps_to_jianpu(steps)
        except Exception:
            jianpu = ""
        self.studio_name.setText(name)
        self.studio_edit.setPlainText(jianpu)
        # 记下原始内容，供「还原」按钮使用
        self._studio_loaded = jianpu
        self._studio_name0 = name
        self.studio_parse()
        self.studio_pick.blockSignals(True)
        i = self.studio_pick.findText(name)
        self.studio_pick.setCurrentIndex(i if i > 0 else 0)
        self.studio_pick.blockSignals(False)

    def copy_jianpu(self) -> None:
        """复制编辑器里的简谱（没载入时退回当前曲目）。"""
        from PyQt5.QtWidgets import QApplication
        text = self.studio_edit.toPlainText().strip() if hasattr(self, "studio_edit") else ""
        if not text and self.current:
            steps = library.load_songs().get(self.current, [])
            try:
                text = protocol.steps_to_jianpu(steps)
            except Exception:
                return
        if text:
            QApplication.clipboard().setText(text)
            self._toast("简谱已复制")

    def step_track(self, delta: int) -> None:
        """上一首/下一首：按播放列表顺序走。"""
        if not self.queue:
            return
        if self.current not in self.queue:
            self.play_song(self.queue[0])
            return
        idx = self.queue.index(self.current) + delta
        if self._loop and delta > 0:
            idx = idx % len(self.queue)
        if 0 <= idx < len(self.queue):
            self.play_song(self.queue[idx])

    def download_song(self, name: str) -> None:
        steps = library.load_songs().get(name)
        if steps is None:
            return
        src = library.wav_of(name, steps)
        dst, _ = QFileDialog.getSaveFileName(self, "导出 WAV", f"{name}.wav", "WAV 音频 (*.wav)")
        if dst:
            try:
                shutil.copyfile(src, dst)
                self._toast(f"已导出 {Path(dst).name}")
            except OSError as exc:
                QMessageBox.warning(self, "导出失败", str(exc))

    def show_row_menu(self, name: str, pos) -> None:
        menu = QMenu(self)
        act_play = menu.addAction("播放")
        act_queue = menu.addAction("＋  加入播放列表")
        act_copy = menu.addAction("⧉  复制简谱")
        menu.addSeparator()
        act_del = menu.addAction("🗑  从曲库删除")
        act = menu.exec_(pos)
        if act == act_play:
            self.play_song(name)
        elif act == act_queue:
            self.add_to_queue(name)
        elif act == act_copy:
            self.current = name
            self.copy_jianpu()
        elif act == act_del:
            self.delete_song(name)

    def delete_song(self, name: str) -> None:
        if QMessageBox.question(self, "删除曲目",
                                f"从曲库里删掉《{name}》？\n（文件 out/songs.json 里的这一条会被移除）",
                                QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
            return
        if self.current == name:
            self.player.stop()
            self.current = None
        library.delete_song(name)
        self.queue = [n for n in self.queue if n != name]
        self.refresh_library()
        self._toast(f"已删除《{name}》")
        self._menu_rebuild()

    def clear_all(self) -> None:
        if not self.items:
            return
        if QMessageBox.question(self, "清空列表", "清空后曲库里的所有曲目都会被删除，继续？",
                                QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
            return
        self.player.stop()
        self.current = None
        library.write_songs({})
        self.queue = []
        self.refresh_library()
        self._toast("曲库已清空")

    def _menu_rebuild(self) -> None:
        pass

    def _toast(self, text: str) -> None:
        """轻提示：用窗口标题栏临时显示，不打断操作。"""
        self.setWindowTitle(f"钟灵 · {text}")
        from PyQt5.QtCore import QTimer
        QTimer.singleShot(2200, lambda: self.setWindowTitle("钟灵 · 聆听千年之音"))

    # ================================================================ 播放列表

    def add_to_queue(self, name: str) -> None:
        if name in self.queue:
            self._toast(f"《{name}》已在列表里")
            return
        self.queue.append(name)
        self._toast(f"已加入播放列表：{name}")

    def remove_from_queue(self, name: str) -> None:
        if name in self.queue:
            self.queue.remove(name)
            if name == self.current:
                self.step_track(1)
            self._queue_refresh()

    def show_queue(self) -> None:
        """播放列表浮层（点外部自动关闭）。"""
        pop = QFrame(self, Qt.Popup)
        pop.setObjectName("QueuePopup")
        pop.setMinimumWidth(320)
        glow(pop, "#00000099", 30, 10)
        v = QVBoxLayout(pop)
        v.setContentsMargins(12, 10, 12, 10)
        v.setSpacing(6)

        head = QHBoxLayout()
        t = QLabel("播放列表")
        t.setObjectName("CardTitle")
        head.addWidget(t)
        head.addStretch(1)
        btn_clear = QPushButton("清空")
        btn_clear.setObjectName("Ghost")
        btn_clear.clicked.connect(lambda: (self.queue.clear(), pop.close()))
        head.addWidget(btn_clear)
        v.addLayout(head)

        scroll = SmoothScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFixedHeight(min(300, 42 * max(1, len(self.queue)) + 8))
        holder = QWidget()
        vb = QVBoxLayout(holder)
        vb.setContentsMargins(0, 0, 0, 0)
        vb.setSpacing(2)
        self._queue_box = vb
        scroll.setWidget(holder)
        v.addWidget(scroll)
        self._queue_popup = pop
        self._queue_refresh()
        pop.move(self.bar.mapToGlobal(self.bar.rect().topRight()) + QPoint(-340, -320))
        pop.show()

    def _queue_refresh(self) -> None:
        box = getattr(self, "_queue_box", None)
        if box is None:
            return
        while box.count():
            it = box.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        for i, name in enumerate(self.queue):
            row = QWidget()
            h = QHBoxLayout(row)
            h.setContentsMargins(4, 2, 4, 2)
            cur = "" if name == self.current else f"{i + 1:02d} "
            lb = QLabel(cur + name)
            lb.setObjectName("QueueItem")
            lb.setStyleSheet(f"color:{theme.GOLD_PALE if name == self.current else theme.TEXT}")
            lb.setCursor(Qt.PointingHandCursor)
            lb.mousePressEvent = lambda e, n=name: self.play_song(n)
            btn = GlyphButton("trash", 24)
            btn.setToolTip("移出列表")
            btn.setStyleSheet(f"color:{theme.DANGER}")
            btn.clicked.connect(lambda _=False, n=name: self.remove_from_queue(n))
            h.addWidget(lb, 1)
            h.addWidget(btn)
            box.addWidget(row)
        box.addStretch(1)

    # ================================================================ 生成

    def _on_prompt_changed(self) -> None:
        text = self.prompt.toPlainText()
        if len(text) > 200:
            self.prompt.setPlainText(text[:200])
            text = text[:200]
        self.lb_chars.setText(f"{len(text)}/200")

    def _use_suggestion(self, text: str) -> None:
        base = self.prompt.toPlainText().strip()
        self.prompt.setPlainText((base + "，" + text) if base else text)
        self.prompt.moveCursor(self.prompt.textCursor().End)

    def _read_prompt(self) -> str:
        if self.stack.currentIndex() == 1:      # 对话页的输入框
            return self.chat_input.text().strip()
        return self.prompt.toPlainText().strip()

    def start_convert(self) -> None:
        if self._dirty_ui:
            return
        text = self._read_prompt()
        if not text:
            self._toast("先说说你想听什么")
            return

        self._dirty_ui = True
        self.btn_send.setEnabled(False)
        self.log.clear()
        self.log.appendPlainText(f"> {text}")
        if self.stack.currentIndex() == 1:
            self.chat.append(f"<p style='color:{theme.GOLD}'>你：{text}</p>")

        self.hero.set_status("钟灵正在谱曲…")
        worker = ConvertWorker(text, self.spin_beat.value(), self.spin_gap.value(), self.engine_name)
        worker.log.connect(self._on_worker_log)
        worker.done.connect(self._on_worker_done)
        worker.failed.connect(self._on_worker_failed)
        worker.finished.connect(worker.deleteLater)
        self._worker = worker
        worker.start()

    def _on_worker_log(self, line: str) -> None:
        self.log.appendPlainText("  " + line)

    def _on_worker_done(self, result: dict) -> None:
        self._dirty_ui = False
        self.btn_send.setEnabled(True)
        title = result.get("title") or "未命名"
        self.log.appendPlainText(f"完成：已生成《{title}》（{len(result.get('steps_list') or [])} 组指令）")
        for w in result.get("warnings") or []:
            self.log.appendPlainText(f"! 提醒：{w}")
        if self.stack.currentIndex() == 1:
            trace = "".join(f"<div style='color:{theme.MUTED}'>· {t}</div>"
                            for t in result.get("trace") or [])
            self.chat.append(f"<div style='color:{theme.MUTED}'>{trace}</div>")
            self.chat.append(f"<p>钟灵：谱好了《{title}》，正在敲给你听。</p>")
            self.chat_input.clear()
        self.hero.set_status("钟灵 13 音 · 就绪")
        self.refresh_library()
        self.play_song(title)
        self._fill_studio(title, result.get("steps_list") or [])
        self.prompt.clear()

    def _on_worker_failed(self, msg: str) -> None:
        self._dirty_ui = False
        self.btn_send.setEnabled(True)
        self.hero.set_status("钟灵 13 音 · 生成失败")
        self.log.appendPlainText("✗ " + msg)
        if self.stack.currentIndex() == 1:
            self.chat.append(f"<p style='color:{theme.DANGER}'>钟灵：这次没谱出来 —— {msg}</p>")
            self.chat_input.clear()

    # ================================================================ 状态

    def refresh_llm_badge(self) -> None:
        """顶部胶囊与设置页显示当前识谱模型。"""
        from bianzhong import llm
        try:
            desc = llm.describe()
        except Exception:
            desc = "offline"
        self.hero.set_status(f"钟灵 13 音 · {desc}")
        if hasattr(self, "lb_llm_setting"):
            self.lb_llm_setting.setText(desc)
