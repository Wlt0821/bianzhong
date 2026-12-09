"""「钟灵」桌面版入口。

用法：
    python main.py          # 或者 VS Code 里直接按 F5

依赖 PyQt5。如果本机没装，仓库里的 ``vendor/`` 目录（由 ``tools/fetch_wheels.py``
准备的便携版）会优先加进 ``sys.path``，所以不装也能跑。

另有两个非图形入口，见 README：
    python -m bianzhong "茉莉花"       # 命令行转换
    python -m mcp_server.server        # MCP 服务（给外部智能体调用）
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent

# vendor 里是便携版 PyQt5；仓库根目录用于 import bianzhong / ui_qt
for _p in (ROOT / "vendor", ROOT):
    _s = str(_p)
    if _s not in sys.path:
        sys.path.insert(0, _s)


def main() -> int:
    """启动主窗口。返回进程退出码。"""
    try:
        from PyQt5.QtCore import Qt
        from PyQt5.QtGui import QFont
        from PyQt5.QtWidgets import QApplication
    except ImportError as exc:  # 给出可执行的提示，而不是一屏 traceback
        print("需要 PyQt5：\n  python -m pip install PyQt5\n"
              "或者运行 python tools/fetch_wheels.py 准备 vendor/ 便携版\n"
              f"（原始错误：{exc}）", file=sys.stderr)
        return 2

    from ui_qt import theme
    from ui_qt.window import MainWindow

    # 高分屏按物理像素渲染，圆角和细线才不发虚
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)

    app = QApplication(sys.argv)
    app.setApplicationName("钟灵")
    app.setApplicationDisplayName("钟灵 · 聆听千年之音")
    app.setFont(QFont("Microsoft YaHei UI", 10))
    app.setStyleSheet(theme.qss())

    win = MainWindow()
    win.show()

    # --selftest：把窗口建起来、渲染一帧就退出，用来在 CI/沙箱里验证入口没坏
    if "--selftest" in sys.argv:
        from PyQt5.QtCore import QTimer
        from PyQt5.QtWidgets import QApplication as _App
        print("selftest: window built ok")
        QTimer.singleShot(400, _App.instance().quit)

    return app.exec_()


if __name__ == "__main__":
    raise SystemExit(main())
