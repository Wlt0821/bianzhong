# -*- coding: utf-8 -*-
"""复音演示：和音记号 -> 一次敲响多口钟。

    python tools/demo_poly.py

和音写法：`1+3+5` 表示同一拍同时敲 1、3、5 三个音；时值写在最后一个音上
（`1+3+5:2` = 三个音各 2 拍）。生成的报文里，这三个通道在**同一个 step**
的 channels 数组内 —— 硬件一次吸合多个继电器即可同时发声。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from bianzhong import protocol                      # noqa: E402
from bianzhong.core import arrange                  # noqa: E402
from bianzhong.score import parse_jianpu            # noqa: E402

SCORE = "1+3+5:2 2+4+6:2 3+5+7:2 | 1:2 4+6:2 5+7:2 | 1+3+5:4"


def main() -> int:
    score = parse_jianpu(SCORE, title="和弦示范")
    arr = arrange(score.notes)
    steps = protocol.to_steps(arr.notes, beat_ms=800)
    errs = protocol.validate_steps(steps)
    print(f"记谱: {SCORE}")
    print(f"移调: {arr.transpose:+d}  代价 {arr.score:.1f}  可演奏 {arr.playable}")
    print(f"简谱还原: {protocol.steps_to_jianpu(steps)}")
    print("报文:")
    for i, step in enumerate(steps, 1):
        cmds = ", ".join(f"ch{c['channels']}" for c in step)
        ms = step[0].get("interval_ms", 0)
        print(f"  {i:>2}. {cmds:<14} +{ms}ms" if ms else f"  {i:>2}. {cmds}")
    print(f"校验: {'通过' if not errs else errs}")
    return 0 if not errs else 1


if __name__ == "__main__":
    raise SystemExit(main())
