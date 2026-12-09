"""界面主题：配色、字体与全局样式表（QSS）。

整体走「深青绿 + 鎏金」的国风路线，取色参考设计稿：
    底色深到能在显示器上压出钟体的青铜质感，金色只用来点缀标题/进度/按钮。
"""

from __future__ import annotations

# 主色板（后面组件里都用这里取，改一处就能整体换肤）
BG = "#07110f"          # 窗口底色
BG_SOFT = "#0b1815"     # 次级底色
CARD = "#102420"        # 卡片
CARD_HI = "#152d27"     # 卡片高亮/悬停
LINE = "rgba(214, 178, 110, 0.18)"     # 金色描边（半透明）
LINE_HI = "rgba(214, 178, 110, 0.42)"  # 更亮的描边
GOLD = "#d9b26a"        # 主金
GOLD_DARK = "#b8893f"   # 暗金（渐变尾色）
GOLD_PALE = "#f0d9a4"   # 浅金（高亮文字）
TEAL = "#4fd1b5"        # 青（状态/波形）
TEXT = "#e9f0ea"        # 主文字
MUTED = "#8fa39b"       # 次要文字
DANGER = "#e0705f"      # 删除

FONT_UI = '"Microsoft YaHei UI", "Microsoft YaHei", "SimHei", sans-serif'
FONT_MONO = '"Cascadia Mono", "Consolas", "Microsoft YaHei", monospace'


def qss() -> str:
    """返回全局样式表。

    Qt 的 QSS 支持子集：选择器、伪状态、qlineargradient、rgba 都能用；
    不支持的阴影效果统一在代码里用 QGraphicsDropShadowEffect 补。
    """
    return f"""
    * {{
        font-family: {FONT_UI};
        color: {TEXT};
        outline: none;
    }}
    QMainWindow {{
        background: {BG};
    }}
    /* 根容器留空，让主窗口把山水背景画在底下 */
    #Root {{ background: transparent; }}

    /* ---------- 侧边栏 ---------- */
    #Sidebar {{
        background: rgba(5, 13, 11, 0.62);
        border-right: 1px solid {LINE};
    }}
    #BrandTitle {{ font-size: 17px; font-weight: 700; color: {GOLD_PALE}; }}
    #BrandSub   {{ font-size: 11px; color: {MUTED}; }}

    QPushButton#Nav {{
        text-align: left;
        padding-left: 44px;
        padding-right: 12px;
        height: 44px;
        border: 1px solid transparent;
        border-radius: 12px;
        background: transparent;
        color: {MUTED};
        font-size: 14px;
    }}
    QPushButton#Nav:hover {{
        background: rgba(217, 178, 106, 0.08);
        color: {TEXT};
    }}
    QPushButton#Nav:checked {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                    stop:0 #e0bc7a, stop:0.55 #cb9d54, stop:1 rgba(203,157,84,0.55));
        border: 1px solid {GOLD_DARK};
        color: #10201a;
        font-weight: 600;
    }}

    /* ---------- 卡片 ---------- */
    #PlayBar {{ background: transparent; border: none; }}
    #Card {{
        background: transparent;   /* 底色/描边由 Card.paintEvent 画（含磨砂玻璃） */
        border: none;
        border-radius: 18px;
    }}
    #CardSoft {{
        background: transparent;
        border: none;
        border-radius: 16px;
    }}
    #CardTitle {{ font-size: 15px; font-weight: 700; color: {GOLD_PALE}; }}
    #CardSub   {{ font-size: 11px; color: {MUTED}; }}
    #CountPill {{
        background: rgba(217, 178, 106, 0.14);
        border: 1px solid {LINE};
        border-radius: 9px;
        padding: 1px 8px;
        font-size: 11px;
        color: {GOLD};
    }}

    /* ---------- 通用按钮 ---------- */
    QPushButton#Ghost {{
        background: rgba(217, 178, 106, 0.06);
        border: 1px solid {LINE};
        border-radius: 10px;
        padding: 5px 12px;
        color: {MUTED};
        font-size: 12px;
    }}
    QPushButton#Ghost:hover {{ color: {GOLD_PALE}; border-color: {LINE_HI};
                               background: rgba(217,178,106,0.12); }}
    QPushButton#Ghost:pressed {{ background: rgba(217,178,106,0.2); }}

    QPushButton#Chip {{
        background: rgba(16, 36, 32, 0.8);
        border: 1px solid {LINE};
        border-radius: 12px;
        padding: 5px 10px;
        font-size: 12px;
        color: {MUTED};
    }}
    QPushButton#Chip:hover {{ color: {GOLD_PALE}; border-color: {LINE_HI}; }}

    /* 圆形图标按钮：播放/上一首/下一首/列表 */
    QPushButton#Icon {{
        background: transparent;
        border: 1px solid transparent;
        border-radius: 16px;
        color: {MUTED};
        font-size: 14px;
    }}
    QPushButton#Icon:hover {{ background: rgba(217,178,106,0.12); color: {GOLD_PALE}; }}

    QPushButton#PlayBig {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                    stop:0 {GOLD}, stop:1 {GOLD_DARK});
        border: none;
        border-radius: 22px;
        color: #14200f;
        font-size: 16px;
        font-weight: 700;
    }}
    QPushButton#PlayBig:hover {{
        background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                    stop:0 {GOLD_PALE}, stop:1 {GOLD});
    }}
    QPushButton#PlayBig:pressed {{ background: {GOLD_DARK}; }}

    /* ---------- 输入 ---------- */
    QTextEdit#Prompt, QLineEdit#Input {{
        background: rgba(7, 17, 15, 0.75);
        border: 1px solid {LINE};
        border-radius: 12px;
        padding: 8px 10px;
        font-size: 13px;
        selection-background-color: rgba(217,178,106,0.35);
    }}
    QTextEdit#Prompt:focus, QLineEdit#Input:focus {{ border-color: {LINE_HI}; }}

    /* 下拉框（创作空间里选曲库里的歌）：默认是系统白底，必须自己画 */
    QComboBox#Input {{
        background: rgba(7, 17, 15, 0.75);
        border: 1px solid {LINE};
        border-radius: 12px;
        padding: 7px 10px;
        font-size: 13px;
        color: {TEXT};
        min-height: 20px;
    }}
    QComboBox#Input:hover {{ border-color: {LINE_HI}; }}
    QComboBox#Input::drop-down {{ border: none; width: 22px; }}
    QComboBox#Input::down-arrow {{
        image: none;
        border-left: 4px solid transparent;
        border-right: 4px solid transparent;
        border-top: 5px solid {GOLD};
        width: 0px; height: 0px;
        margin-right: 8px;
    }}
    QComboBox QAbstractItemView {{
        background: {CARD};
        border: 1px solid {LINE_HI};
        border-radius: 10px;
        padding: 4px;
        color: {TEXT};
        selection-background-color: rgba(217,178,106,0.28);
        outline: none;
    }}

    QPlainTextEdit#Log {{
        background: rgba(6, 16, 14, 0.52);
        border: 1px solid {LINE};
        border-radius: 10px;
        padding: 6px 8px;
        font-family: {FONT_MONO};
        font-size: 11px;
        color: {MUTED};
    }}

    /* ---------- 滚动区 ---------- */
    QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}
    QScrollBar:vertical {{
        background: transparent; width: 10px; margin: 4px 2px 4px 2px;
    }}
    QScrollBar::handle:vertical {{
        background: rgba(217, 178, 106, 0.28);
        border-radius: 4px; min-height: 28px;
    }}
    QScrollBar::handle:vertical:hover {{ background: rgba(217, 178, 106, 0.5); }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
    QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px 4px; }}
    QScrollBar::handle:horizontal {{
        background: rgba(217, 178, 106, 0.28); border-radius: 4px; min-width: 28px;
    }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}

    /* ---------- 进度条 / 音量条 ---------- */
    QSlider::groove:horizontal {{
        height: 4px; border-radius: 2px;
        background: rgba(217, 178, 106, 0.16);
    }}
    QSlider::sub-page:horizontal {{
        height: 4px; border-radius: 2px;
        background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {GOLD_DARK}, stop:1 {GOLD});
    }}
    QSlider::handle:horizontal {{
        width: 12px; height: 12px; margin: -5px 0;
        border-radius: 6px; background: {GOLD_PALE};
    }}
    QSlider::handle:horizontal:hover {{ background: #fff3d6; }}

    /* ---------- 播放列表浮层 ---------- */
    #QueuePopup {{
        background: {CARD};
        border: 1px solid {LINE_HI};
        border-radius: 14px;
    }}
    QLabel#QueueItem {{ font-size: 12px; padding: 4px 0; color: {TEXT}; }}
    QLabel#Hint {{ color: {MUTED}; font-size: 12px; }}

    /* ---------- 菜单 ---------- */
    QMenu {{
        background: {CARD};
        border: 1px solid {LINE_HI};
        border-radius: 10px;
        padding: 6px;
    }}
    QMenu::item {{ padding: 6px 18px; border-radius: 6px; font-size: 12px; }}
    QMenu::item:selected {{ background: rgba(217,178,106,0.16); color: {GOLD_PALE}; }}

    QToolTip {{
        background: {CARD_HI}; color: {TEXT}; border: 1px solid {LINE_HI};
        padding: 4px 6px; border-radius: 6px;
    }}
    """
