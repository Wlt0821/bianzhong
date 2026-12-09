# -*- coding: utf-8 -*-
"""硬件协议层：Score -> 继电器报文（用户 songs.json 的格式）+ 校验 + 落盘。

报文语义（由用户 demo 反推，已逐字节对拍）：
  {"歌名": [ step, ... ]}
  step = [cmd, ...]                       # 一次敲击，数组内可多钟齐鸣
  cmd  = {"channels":[7], "action":"FLASH_OFF",
          "flash_time_ms":100, "interval_ms":750}
  cmd  = {"channels":[], "action":"ALL_OFF"}          # 收尾，无时间字段

  flash_time_ms = 继电器脉冲宽度（固定 100ms），不是时值
  interval_ms   = 本次敲击到下次敲击的间隔 -> 等于上一个音的时值
"""
from __future__ import annotations

import json
from pathlib import Path

from .core import MIDI_TO_CH, Note, render_jianpu

FLASH_MS = 100
DEFAULT_BEAT_MS = 500                  # 用户 demo：1 拍 = 500ms（120 BPM）
BELL_BEAT_MS = 800                     # 编钟建议：1 拍 = 800ms（75 BPM）
ACTIONS = ("ON", "OFF", "ALL_ON", "ALL_OFF", "FLASH_ON", "FLASH_OFF")


def _midi_of(ch: int) -> int:
    from .core import CHANNELS
    return CHANNELS[ch]["midi"]


def to_steps(notes, beat_ms: int = BELL_BEAT_MS, flash_ms: int = FLASH_MS,
             tail: int = 3, include_rests: bool = False) -> list:
    """音符序列 -> step 数组。休止不产生指令，只把时间往后推。

    同一 onset 的多个音合并进**同一个 step** 的 channels 数组 —— 这就是复音
    （硬件一次可以吸合多个继电器，数组里的钟同时响）。
    """
    sounding = [n for n in notes if n.midi is not None and n.midi in MIDI_TO_CH]

    # 先按 onset 归组：同一时刻的多个音 = 一次敲击里的多个通道（复音）。
    # 休止符 midi=None，会被上面的过滤丢掉，效果就是「只把时间往后推」。
    groups: dict[float, list[int]] = {}
    durs: dict[float, float] = {}
    for n in sounding:
        key = round(n.onset, 6)          # 浮点数收敛到 1e-6，避免 1.2000000001 分成两组
        ch = MIDI_TO_CH[n.midi]
        chans = groups.setdefault(key, [])
        if ch not in chans:              # 同一个音重复写两次也只敲一次
            chans.append(ch)
        durs[key] = max(durs.get(key, 0.0), n.dur)
    onsets = sorted(groups)

    steps = []
    for i, onset in enumerate(onsets):
        # interval_ms 是「到下一次敲击」的间隔：中间音用下一 onset 减本 onset；
        # 最后一个音没有下一个 onset，就用它自己的时值（至少留 1 拍给钟落音）。
        if i + 1 < len(onsets):
            gap = (onsets[i + 1] - onset) * beat_ms
        else:
            gap = max(durs[onset] * beat_ms, beat_ms)
        steps.append([{
            "channels": sorted(groups[onset], key=_midi_of),   # 低音在前，看着顺
            "action": "FLASH_OFF",
            "flash_time_ms": int(flash_ms),
            "interval_ms": int(round(gap)),
        }])
    # 收尾 3 个 ALL_OFF：与用户 demo 一致，确保所有继电器回到断开态
    steps.extend([[{"channels": [], "action": "ALL_OFF"}]] * tail)
    return steps


def validate_steps(steps) -> list:
    """与用户 SongParser 同规则的校验。返回错误列表。"""
    errs = []
    if not isinstance(steps, list) or not steps:
        return ["报文为空"]
    sounding = 0
    for i, step in enumerate(steps, 1):
        if not isinstance(step, list) or not step:
            errs.append(f"第 {i} 组必须是 list 且非空")
            continue
        for cmd in step:
            if not isinstance(cmd, dict):
                errs.append(f"第 {i} 组含非 dict 指令")
                continue
            if "channels" not in cmd:
                errs.append(f"第 {i} 组缺少 channels")
                continue
            if "action" not in cmd:
                errs.append(f"第 {i} 组缺少 action")
                continue
            for ch in cmd["channels"]:
                if not isinstance(ch, int) or not 1 <= ch <= 16:
                    errs.append(f"第 {i} 组通道 {ch!r} 非法（应为 1-16 整数）")
            if cmd["action"] not in ACTIONS:
                errs.append(f"第 {i} 组 action {cmd['action']!r} 非法")
            for key in ("flash_time_ms", "interval_ms"):
                v = cmd.get(key)
                if v is not None and (not isinstance(v, int) or v < 0):
                    errs.append(f"第 {i} 组 {key}={v!r} 必须是非负整数")
            if cmd["channels"] and cmd["action"] == "FLASH_OFF":
                sounding += 1
    if sounding == 0:
        errs.append("整首没有任何敲击指令")
    return errs


def steps_to_text(steps, indent: int = 2) -> str:
    """步骤可视化：ch  +0ms  750ms 后。"""
    lines, t = [], 0
    for step in steps:
        for cmd in step:
            if cmd.get("channels"):
                if cmd["action"] == "FLASH_OFF":
                    lines.append(f"  ch{','.join(map(str, cmd['channels'])):<8} "
                                 f"@{t:>6}ms  (+{cmd.get('interval_ms', 0)}ms)")
                else:
                    lines.append(f"  {cmd['action']:<8} {cmd['channels']} @{t}ms")
            t += cmd.get("interval_ms", 0) or 0
    return "\n".join(lines)


def save_song(path, name: str, steps, merge: bool = True) -> Path:
    """把一首曲子写进 songs.json（保留其他曲目）。"""
    path = Path(path)
    data = {}
    if merge and path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            data = {}
    data[name] = steps
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def load_song(path, name: str):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if name not in data:
        raise KeyError(f"{path} 里没有《{name}》，现有: {list(data)}")
    return data[name]


def steps_to_jianpu(steps) -> str:
    """报文 -> 简谱串（核对用）。"""
    from .core import CHANNELS
    out = []
    for step in steps:
        for cmd in step:
            if not cmd.get("channels"):
                continue
            if len(cmd["channels"]) == 1:
                out.append(render_jianpu(CHANNELS[cmd["channels"][0]]["midi"]))
            else:
                out.append("+".join(render_jianpu(CHANNELS[c]["midi"])
                                    for c in cmd["channels"]))
    return " ".join(out)
