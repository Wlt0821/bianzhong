# -*- coding: utf-8 -*-
"""编钟内核：音集、简谱记号、可演奏性编配（移调 / 半音吸附 / 八度折叠）。

硬件事实（编钟可发音对应表.xlsx）：
  13 个继电器通道，1-7 与 11-16，8/9/10 未接钟。
  音集 = 低音Sol(G3) .. 高音Mi(E5)，纯七声、无半音。
  基准 1=Do=C4（由用户《歌唱祖国》demo 逐音对拍确认）。
"""
from __future__ import annotations

from dataclasses import dataclass, field

DO_MIDI = 60                      # 1=Do=C4；若实测为 1=G，改成 55 即可
SEMITONE = {1: 0, 2: 2, 3: 4, 4: 5, 5: 7, 6: 9, 7: 11}

# (通道, 音名, 级数, 相对 C4 的八度, 相对本八度 Do 的半音)
BELLS = [
    (1, "Fa", 4, 0, 5), (2, "Mi", 3, 0, 4), (3, "Re", 2, 0, 2),
    (4, "Do", 1, 0, 0), (5, "低音Si", 7, -1, 11), (6, "低音La", 6, -1, 9),
    (7, "低音Sol", 5, -1, 7), (11, "Sol", 5, 0, 7), (12, "La", 6, 0, 9),
    (13, "Si", 7, 0, 11), (14, "高音Do", 1, 1, 0), (15, "高音Re", 2, 1, 2),
    (16, "高音Mi", 3, 1, 4),
]

CHANNELS = {ch: dict(ch=ch, name=name, deg=deg, oct=octv, semi=semi,
                     midi=DO_MIDI + 12 * octv + semi)
            for ch, name, deg, octv, semi in BELLS}
MIDI_TO_CH = {v["midi"]: v["ch"] for v in CHANNELS.values()}
LOW_MIDI, HIGH_MIDI = min(MIDI_TO_CH), max(MIDI_TO_CH)


def degree_to_midi(deg: int, octv: int = 0, do_midi: int = DO_MIDI) -> int:
    return do_midi + 12 * octv + SEMITONE[deg]


def render_jianpu(midi: int) -> str:
    """MIDI -> 简谱记号：高音后缀 '，低音前缀 ,（例：1' / ,5）。"""
    ch = MIDI_TO_CH.get(midi)
    if ch is None:
        return "?"
    v = CHANNELS[ch]
    mark = str(v["deg"])
    return (mark + "'" * v["oct"]) if v["oct"] > 0 else ("," * -v["oct"] + mark)


def playable(midi: int) -> bool:
    return midi in MIDI_TO_CH


def snap(midi: int, max_snap: int = 2):
    """吸附到最近的可发音钟；超出容差返回 (None, 偏差)。"""
    if midi in MIDI_TO_CH:
        return midi, 0
    best = min(MIDI_TO_CH, key=lambda m: (abs(m - midi), m))
    delta = best - midi
    return (best, delta) if abs(delta) <= max_snap else (None, delta)


def fold_octave(midi: int):
    """八度折叠：超音域时尝试 ±1/±2 个八度落回钟内。"""
    for k in (1, -1, 2, -2):
        if midi + 12 * k in MIDI_TO_CH:
            return midi + 12 * k
    return None


@dataclass
class Note:
    onset: float                 # 起始拍
    dur: float                   # 时值（拍）
    midi: int | None             # None = 休止
    lyric: str = ""
    warn: str = ""

    @property
    def is_rest(self) -> bool:
        return self.midi is None


@dataclass
class Arrangement:
    notes: list[Note] = field(default_factory=list)
    transpose: int = 0
    score: float = 0.0
    warnings: list[str] = field(default_factory=list)

    @property
    def playable(self) -> bool:
        return all(n.is_rest or n.midi in MIDI_TO_CH for n in self.notes)


def arrange(notes, do_midi: int = DO_MIDI, max_snap: int = 2,
            transpose_range: range = range(-12, 13), transpose_cost: float = 0.4) -> Arrangement:
    """为一段旋律挑最佳移调，并逐音落地到钟上（节奏原封不动）。

    代价 = |移调|*0.4 + Σ|半音吸附|*3 + 八度折叠*6 + 不可演奏*100
    移调也计代价，保证零代价的多个移调里优先选最靠近原调的那个。
    """
    best: Arrangement | None = None
    for t in transpose_range:
        out: list[Note] = []
        cost = abs(t) * transpose_cost
        warns: list[str] = []
        for n in notes:
            if n.midi is None:
                out.append(Note(n.onset, n.dur, None, n.lyric))
                continue
            m = n.midi + t
            warn = ""
            if m in MIDI_TO_CH:
                target, delta = m, 0
            else:
                target, delta = snap(m, max_snap)
                if target is None:
                    folded = fold_octave(m)
                    if folded is None:
                        cost += 100
                        out.append(Note(n.onset, n.dur, None, n.lyric, f"不可演奏 {m}"))
                        warns.append(f"不可演奏 {render_jianpu(m)}")
                        continue
                    cost += 6
                    target = folded
                    warn = f"八度折叠 {render_jianpu(m)}->{render_jianpu(folded)}"
                else:
                    cost += abs(delta) * 3.0
                    warn = f"半音吸附 {delta:+d}"
            if warn:
                warns.append(warn)
            out.append(Note(n.onset, n.dur, target, n.lyric, warn))
        if best is None or cost < best.score:
            best = Arrangement(out, t, cost, warns)
    return best


def suggest_beat_ms(arr: Arrangement, beat_ms: int, min_gap_ms: int = 350):
    """钟体余音会互相掩盖：最短间隔不足就整体降速。返回 (beat_ms, 是否降速)。"""
    onsets = [n.onset for n in arr.notes if not n.is_rest]
    gaps = [b - a for a, b in zip(onsets, onsets[1:]) if b > a]
    if not gaps:
        return beat_ms, False
    tightest = min(gaps)
    if tightest * beat_ms >= min_gap_ms:
        return beat_ms, False
    return int(round(min_gap_ms / tightest)), True
