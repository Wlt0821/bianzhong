"""界面冒烟测试：离屏把主窗口跑起来，走一遍「生成 → 播放 → 列表 → 删除」。

不联网也能过：默认用曲库里已有的《小星星》，走 RAG 命中，不调模型。

    python tools/smoke_qt.py
    python tools/smoke_qt.py --song 茉莉花     # 会真的让模型识谱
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

OK, BAD = "[ok]", "[!!]"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--song", default="小星星")
    ap.add_argument("--shot", default=str(ROOT / "out" / "ui_qt_smoke.png"))
    ap.add_argument("--keep", action="store_true", help="保留生成出来的那首歌")
    args = ap.parse_args()

    from PyQt5.QtCore import QEventLoop, QTimer, Qt
    from PyQt5.QtGui import QFont
    from PyQt5.QtWidgets import QApplication

    from ui_qt import library, theme
    from ui_qt.window import MainWindow

    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, False)
    app = QApplication(sys.argv)
    app.setFont(QFont("Microsoft YaHei UI", 10))
    app.setStyleSheet(theme.qss())

    win = MainWindow()
    win.resize(1440, 880)
    win.show()
    app.processEvents()

    problems: list[str] = []

    # 1) 曲库行数与数据一致
    names = [it["name"] for it in library.library()]
    if len(win.rows) == len(names):
        print(f"{OK} 曲库 {len(names)} 首，界面 {len(win.rows)} 行")
    else:
        problems.append(f"曲库行数不一致：数据 {len(names)} 行 / 界面 {len(win.rows)} 行")

    # 2) 播放第一首：应渲染出音频、总时长 > 0
    if names:
        win.play_song(names[0])
        for _ in range(40):
            app.processEvents()
            time.sleep(0.02)
        if win.player.total > 0:
            print(f"{OK} 播放《{names[0]}》，总时长 {library.fmt_ms(win.player.total)}")
        else:
            problems.append("播放后总时长仍为 0（音频没渲染出来？）")
        # 3) 跳转
        win.player.seek(win.player.total // 2)
        app.processEvents()
        print(f"{OK} 跳转到 {win.player.current()} ms")
        win.player.stop()

    # 4) 列表增删
    win.add_to_queue(names[0] if names else "小星星")
    if win.queue:
        print(f"{OK} 加入列表，当前 {len(win.queue)} 首")
        win.remove_from_queue(win.queue[-1])
    else:
        problems.append("加入列表失败")

    # 5) 生成：走 RAG 命中的歌名，不联网
    win.prompt.setPlainText(args.song)
    loop = QEventLoop()
    result: dict = {}

    def done(res):
        result.update(res or {})
        loop.quit()

    win.start_convert()
    worker = getattr(win, "_worker", None)
    if worker is None:
        problems.append("start_convert 没有起线程")
    else:
        worker.done.connect(done)
        worker.failed.connect(lambda msg: (result.update({"error": msg}), loop.quit()))
        QTimer.singleShot(180_000, loop.quit)   # 防挂死
        loop.exec_()
    app.processEvents()

    if result.get("error"):
        problems.append(f"生成失败：{result['error']}")
    elif result.get("steps_list"):
        print(f"{OK} 生成《{result.get('title')}》，{len(result['steps_list'])} 组指令")
        for _ in range(30):
            app.processEvents()
            time.sleep(0.02)
        if getattr(win.bar, "title", None) == result.get("title"):
            print(f"{OK} 生成后自动播放 / 播放条已切换")
        else:
            problems.append(f"播放条没跟上：{getattr(win.bar, 'title', None)!r} != {result.get('title')!r}")
        if not args.keep and result.get("title") not in names:
            library.delete_song(result["title"])
            win.refresh_library()
            print(f"{OK} 清理测试曲目《{result['title']}》")
    else:
        problems.append("生成没有返回 steps_list")

    # 6) 创作空间：写谱 → 解析 → 试听 → 保存 → 清理
    studio_name = "冒烟·创作空间"
    win.goto_page(2)
    win.studio_name.setText(studio_name)
    win.studio_edit.setPlainText("1 1 5 5 | 6 6 5- | 4 4 3 3 | 2 2 1-")
    win.studio_parse()
    app.processEvents()
    if win.studio_steps:
        print(f"{OK} 创作空间解析：{win.studio_steps and len(win.studio_steps)} 组指令 / {win.studio_stats.text()}")
    else:
        problems.append(f"创作空间解析失败：{win.studio_warn.text()}")

    win.studio_play()
    for _ in range(30):
        app.processEvents()
        time.sleep(0.02)
    if win.player.total > 0:
        print(f"{OK} 创作空间试听，时长 {library.fmt_ms(win.player.total)}")
    else:
        problems.append("创作空间试听没有声音（总时长 0）")
    win.studio_stop()

    # 语法错误要给出红字提示而不是崩
    win.studio_edit.setPlainText("这不是谱子 abc")
    win.studio_parse()
    app.processEvents()
    if not win.studio_steps and win.studio_warn.text():
        print(f"{OK} 错误输入被拦住：{win.studio_warn.text()[:30]}")
    else:
        problems.append("错误输入没有被拦住")

    # 合法内容 → 保存进曲库
    win.studio_edit.setPlainText("1 1 5 5 | 6 6 5- | 4 4 3 3 | 2 2 1-")
    win.studio_parse()
    win.studio_save()
    app.processEvents()
    if studio_name in library.load_songs():
        print(f"{OK} 保存到曲库《{studio_name}》")
        library.delete_song(studio_name)
        win.refresh_library()
        win._sync_studio_picker()
    else:
        problems.append("保存到曲库失败")

    # 7) 截图
    win.goto_page(2)
    for _ in range(6):
        app.processEvents()
    shot = Path(args.shot)
    shot.parent.mkdir(parents=True, exist_ok=True)
    win.grab().save(str(shot))
    print(f"{OK} 截图 {shot}")

    if problems:
        print()
        for p in problems:
            print(f"{BAD} {p}")
        return 1
    print("\n全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
