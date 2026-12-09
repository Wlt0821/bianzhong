"""曲库读写 + 音频渲染（给 Qt 界面用，不依赖 HTTP 服务）。

约定与命令行/网页版一致：
    out/songs.json        曲库，结构 {"歌名": [step, ...]}
    out/.cache/*.wav      渲染缓存，文件名带 step 指纹，改动后自动重算
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from mcp_server import hardware  # 复用模拟器：算敲击次数/时长/事件表

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "out"
LIB = OUT / "songs.json"
CACHE = OUT / ".cache"


# ---------------------------------------------------------------- 曲库

def load_songs() -> dict[str, list]:
    """读曲库；文件不存在或坏了都当空曲库，不让界面崩。"""
    try:
        data = json.loads(LIB.read_text(encoding="utf-8"))
        return {k: v for k, v in data.items() if isinstance(v, list)}
    except (OSError, json.JSONDecodeError):
        return {}


def write_songs(songs: dict[str, list]) -> None:
    """整份写回（缩进 2、中文不转义，和手工维护的格式一致）。"""
    OUT.mkdir(exist_ok=True)
    LIB.write_text(json.dumps(songs, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def save_song(name: str, steps: list) -> None:
    songs = load_songs()
    songs[name] = steps
    write_songs(songs)


def delete_song(name: str) -> bool:
    """删掉一首（同时清理它的音频缓存）。返回是否真的删到了。"""
    songs = load_songs()
    if name not in songs:
        return False
    songs.pop(name)
    write_songs(songs)
    for p in CACHE.glob(f"song_*.wav"):
        p.unlink(missing_ok=True)
    return True


# ---------------------------------------------------------------- 元信息

def info(steps: list) -> dict:
    """一首歌的概要：敲击次数、时长、事件表（给播放高亮用）。"""
    try:
        _lines, events = hardware.simulate(steps)
        duration = 0
        if events:
            duration = events[-1]["at"] + 800  # 末音留一点余响
        hits = sum(len(ev.get("channels") or []) for ev in events)
        return {"hits": hits, "duration_ms": duration, "events": events}
    except Exception:  # 数据坏了也不要崩，返回空概要
        return {"hits": 0, "duration_ms": 0, "events": []}


def library() -> list[dict]:
    """曲库列表，按名字排序，附带概要信息。"""
    out = []
    for name, steps in sorted(load_songs().items()):
        meta = info(steps)
        out.append({"name": name, "steps": steps, **meta})
    return out


def wav_of(name: str, steps: list) -> Path:
    """渲染（或复用）这首歌的 WAV，返回路径。"""
    CACHE.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha1(json.dumps(steps, ensure_ascii=False).encode("utf-8")).hexdigest()[:10]
    path = CACHE / f"song_{_safe(name)}_{digest}.wav"
    if not path.exists() or path.stat().st_size < 1024:
        hardware.render_wav(steps, str(path))
    return path


def _safe(name: str) -> str:
    """文件名里去掉 Windows 不认的字符。"""
    return "".join(c for c in name if c not in '\\/:*?"<>|')[:40] or "song"


def fmt_ms(ms: int) -> str:
    """毫秒 → mm:ss。"""
    ms = max(0, int(ms))
    return f"{ms // 60000}:{ms // 1000 % 60:02d}"
