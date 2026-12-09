# -*- coding: utf-8 -*-
"""乐谱层：带节奏的简谱文本 <-> Score。

支持两种输入格式：

1) 记号谱（推荐，也是 LLM 的输出格式）
       ``1 1 5 5 | 6 6 5- | ,5 ,5 1 ,5``
   - 音高：``1``-``7``，前缀 ``,`` 表示低八度、后缀 ``'`` 表示高八度，可叠加
     （``,5`` = 低音Sol，``1''`` = 高两个八度），``0`` 为休止
   - 时值（可选，紧跟音高，可链式叠加，默认 1 拍）：
       ``-`` 加 1 拍   ``_`` 减半   ``.`` 附点(×1.5)   ``:1.5`` 直接指定拍数
   - ``|`` 小节线，只用于校验小节时值，不产生音符

2) 通道谱（兼容用户手写的 .txt）
       ``7 7 4 7 11 12 | 11 stop 7``
   数字直接是继电器通道号（1-16），``stop`` 为休止，其余中文/英文词当作歌词
   贴到前一个音上。这种谱没有时值信息，统一按 1 拍处理。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .core import DO_MIDI, SEMITONE, degree_to_midi, render_jianpu

DEFAULT_BEATS_PER_BAR = 4
_TOKEN_RE = re.compile(r"^(,*)([0-7])(\'*)((?:[-_.]|:[0-9.]+)*)$")


@dataclass
class Score:
    title: str
    notes: list = field(default_factory=list)      # list[Note]
    beats_per_bar: int = DEFAULT_BEATS_PER_BAR
    tempo_bpm: float = 120.0
    source: str = "jianpu"                         # jianpu / channel / rag / llm
    warnings: list = field(default_factory=list)

    @property
    def total_beats(self) -> float:
        return max((n.onset + n.dur for n in self.notes), default=0.0)

    @property
    def bars(self) -> float:
        return self.total_beats / self.beats_per_bar

    def text(self) -> str:
        return " ".join(render_jianpu(n.midi) if n.midi is not None else "0"
                        for n in self.notes)


def _parse_duration(mods: str) -> float:
    if not mods:
        return 1.0
    m = re.search(r":([0-9.]+)", mods)
    if m:
        return float(m.group(1))
    dur = 1.0
    for ch in mods:
        if ch == "-":
            dur += 1.0
        elif ch == "_":
            dur *= 0.5
        elif ch == ".":
            dur *= 1.5
    return dur


def _parse_chord(raw: str, score: Score, cursor: float, bar_beats: float,
                 do_midi: int):
    """解析 `1+5` 这种和音记号，返回 (新 cursor, 新 bar_beats)。

    时值只能写在最后一个音上：`1+5:2` = 一拍里同时敲 1 和 5，各 2 拍。
    """
    parts = raw.split("+")
    midis, mods = [], ""
    for i, part in enumerate(parts):
        m = _TOKEN_RE.match(part)
        if not m:
            score.warnings.append(f"和音里有无法识别的记号 {part!r}")
            continue
        low, digit, high, part_mods = m.groups()
        if i == len(parts) - 1:
            mods = part_mods
        elif part_mods:
            score.warnings.append(f"和音 {raw!r}：时值修饰只认最后一个音，{part!r} 的已忽略")
        deg, octv = int(digit), len(high) - len(low)
        midis.append(None if deg == 0 else degree_to_midi(deg, octv, do_midi))
    if not midis:
        return cursor, bar_beats
    dur = _parse_duration(mods)
    if dur <= 0:
        score.warnings.append(f"时值非法 {raw!r}")
        return cursor, bar_beats
    from .core import Note
    for midi in midis:
        score.notes.append(Note(onset=cursor, dur=dur, midi=midi))
    return cursor + dur, bar_beats + dur


def parse_jianpu(text: str, title: str = "", beats_per_bar: int = DEFAULT_BEATS_PER_BAR,
                 tempo_bpm: float = 120.0, do_midi: int = DO_MIDI) -> Score:
    """记号谱 -> Score。无法识别的记号会被跳过并记入 warnings。"""
    score = Score(title=title, beats_per_bar=beats_per_bar, tempo_bpm=tempo_bpm)
    cursor = 0.0
    bar_beats, bar_idx, saw_bar = 0.0, 1, False
    for raw in text.replace("\n", " ").split():
        if raw == "|":
            saw_bar = True
            if abs(bar_beats - beats_per_bar) > 0.01:
                score.warnings.append(
                    f"第 {bar_idx} 小节 {bar_beats:g} 拍（应为 {beats_per_bar}）")
            bar_idx += 1
            bar_beats = 0.0
            continue
        m = _TOKEN_RE.match(raw)
        if not m and "+" in raw:
            # 和音：`1+5`、`,5+1:2` —— 同一个 onset 上多个音，一次敲响多口钟
            cursor, bar_beats = _parse_chord(raw, score, cursor, bar_beats, do_midi)
            continue
        if not m:
            score.warnings.append(f"跳过无法识别的记号 {raw!r}")
            continue
        low, digit, high, mods = m.groups()
        dur = _parse_duration(mods)
        if dur <= 0:
            score.warnings.append(f"时值非法 {raw!r}")
            continue
        octv = len(high) - len(low)
        deg = int(digit)
        midi = None if deg == 0 else degree_to_midi(deg, octv, do_midi)
        from .core import Note
        score.notes.append(Note(onset=cursor, dur=dur, midi=midi))
        cursor += dur
        bar_beats += dur
    if saw_bar and score.notes and abs(bar_beats - beats_per_bar) > 0.01:
        score.warnings.append(f"末小节 {bar_beats:g} 拍（应为 {beats_per_bar}）")
    return score


def parse_channel_text(text: str, title: str = "", tempo_bpm: float = 120.0) -> Score:
    """用户手写通道谱 -> Score（无时值信息，统一 1 拍；`stop` 为休止）。"""
    from .core import CHANNELS, Note
    score = Score(title=title, tempo_bpm=tempo_bpm, source="channel")
    cursor = 0.0
    last = None
    for raw in text.replace("\n", " ").replace("|", " ").split():
        if raw.lower() in ("stop", "0"):
            score.notes.append(Note(onset=cursor, dur=1.0, midi=None))
            cursor += 1.0
            last = None
            continue
        if raw.isdigit():
            ch = int(raw)
            if ch in CHANNELS:
                n = Note(onset=cursor, dur=1.0, midi=CHANNELS[ch]["midi"])
                score.notes.append(n)
                cursor += 1.0
                last = n
            else:
                score.warnings.append(f"通道 {ch} 没有对应的钟")
            continue
        if last is not None and not last.lyric:
            last.lyric = raw                      # 紧跟在音符后的词 = 歌词
    return score


def auto_parse(text: str, title: str = "", tempo_bpm: float = 120.0) -> Score:
    """自动判别记号谱还是通道谱。"""
    body = text.replace("|", " ")
    has_ch = any(t.isdigit() and int(t) > 7 for t in body.split())
    return (parse_channel_text if has_ch else parse_jianpu)(text, title, tempo_bpm=tempo_bpm)


def validate(score: Score) -> list:
    """乐谱级硬校验。返回错误列表（空 = 通过）。"""
    errs = []
    if not score.notes:
        errs.append("谱是空的")
        return errs
    if any(n.dur <= 0 for n in score.notes):
        errs.append("存在时值 <= 0 的音符")
    if score.total_beats < 4:
        errs.append(f"总时值只有 {score.total_beats:g} 拍，太短")
    if score.total_beats > 4096:
        errs.append(f"总时值 {score.total_beats:g} 拍，异常过长")
    sounding = [n for n in score.notes if n.midi is not None]
    if not sounding:
        errs.append("整首都是休止")
    elif len(sounding) > 512:
        errs.append(f"音符数 {len(sounding)} 过多")
    if score.warnings and all("小节" not in w for w in score.warnings):
        pass
    return errs


def to_jianpu_with_lyrics(score: Score) -> str:
    """渲染成「记号 + 歌词」两行，方便人工核对。"""
    top = " ".join(render_jianpu(n.midi) if n.midi is not None else "0" for n in score.notes)
    bot = " ".join((n.lyric[:2] or "·") for n in score.notes)
    return f"{top}\n{bot}"
