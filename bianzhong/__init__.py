# -*- coding: utf-8 -*-
"""编钟智能体 —— 给一首歌，回一份硬件能直接播的 songs.json。

    from bianzhong import run
    res = run("歌唱祖国")
    print(res["result"], res["steps"])
"""
from __future__ import annotations

__version__ = "0.3.0"

from .core import CHANNELS, MIDI_TO_CH, arrange, render_jianpu  # noqa: F401
from .graph import run  # noqa: F401

__all__ = ["run", "arrange", "render_jianpu", "CHANNELS", "MIDI_TO_CH", "__version__"]
