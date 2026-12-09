"""离屏截图：把窗口渲染成 PNG，方便在没有显示器/沙箱里检查版面。

用法：
    python tools/shot_qt.py                 # 默认 out/ui_qt_shot.png，1440x880
    python tools/shot_qt.py --page 1 --out out/chat.png
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for _p in (ROOT / "vendor", ROOT):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "out" / "ui_qt_shot.png"))
    ap.add_argument("--page", type=int, default=0, help="0 首页 / 1 对话 / 2 创作空间 / 3 设置")
    ap.add_argument("--w", type=int, default=1440)
    ap.add_argument("--h", type=int, default=880)
    ap.add_argument("--song", default="", help="先载入一首（曲库里的名字），用于截有内容的图")
    args = ap.parse_args()

    from PyQt5.QtCore import Qt
    from PyQt5.QtGui import QFont
    from PyQt5.QtWidgets import QApplication

    from ui_qt import theme
    from ui_qt.window import MainWindow

    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, False)
    app = QApplication(sys.argv)
    app.setFont(QFont("Microsoft YaHei UI", 10))
    app.setStyleSheet(theme.qss())

    win = MainWindow()
    win.resize(args.w, args.h)
    win.show()
    if args.page:
        win.goto_page(args.page)
    if args.song:
        win.play_song(args.song)
        win.player.stop()
    for _ in range(10):         # 让布局、滚动区域和切页淡入动画都跑完
        app.processEvents()
        time.sleep(0.02)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    ok = win.grab().save(str(out))
    print(f"{'wrote' if ok else 'failed'} {out} ({args.w}x{args.h}, page={args.page})")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
