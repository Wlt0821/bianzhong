# -*- coding: utf-8 -*-
"""从已有 songs.json 反向生成语料（保证与硬件报文完全一致）。

用法：python tools/make_corpus.py [songs.json 路径]
      默认读 samples/demo_songs.json（一份真实硬件曲库快照）。

把 songs.json 里每首曲子的 step 数组还原成「带节奏的记号谱」，写进
corpus/scores.json（保留已有的 lyrics/tags 等元数据）。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from bianzhong.core import CHANNELS, render_jianpu  # noqa: E402

DEFAULT_SRC = ROOT / "samples" / "demo_songs.json"
BEAT_MS = 500          # 用户 demo：1 拍 = 500ms


def hits_of(steps):
    """step 数组 -> [(channel, 间隔ms)]，只取真正敲击的指令。"""
    out = []
    for step in steps:
        for cmd in step:
            chans = cmd.get("channels") or []
            if not chans:
                continue
            for ch in chans:
                out.append((int(ch), int(cmd.get("interval_ms") or 0)))
    return out


def to_jianpu(hits, beat_ms: int = BEAT_MS) -> str:
    toks = []
    for ch, gap in hits:
        midi = CHANNELS[ch]["midi"]
        dur = (gap if gap > 0 else beat_ms) / beat_ms
        tok = render_jianpu(midi)
        if abs(dur - 1.0) > 1e-9:
            tok += f":{dur:g}"
        toks.append(tok)
    return " ".join(toks)


def main(argv):
    src = Path(argv[1]) if len(argv) > 1 else DEFAULT_SRC
    data = json.loads(src.read_text(encoding="utf-8"))
    corpus_path = ROOT / "corpus" / "scores.json"
    corpus = json.loads(corpus_path.read_text(encoding="utf-8"))

    for name, steps in data.items():
        hits = hits_of(steps)
        if not hits:
            print(f"跳过 {name}：没有敲击指令")
            continue
        title = name.replace("Auto", "").strip() or name
        jianpu = to_jianpu(hits)
        beats = sum(gap or BEAT_MS for _, gap in hits) / BEAT_MS
        entry = corpus.setdefault(title, {
            "title": title, "kind": "score", "aliases": [], "lyrics": "",
            "tags": [], "beats_per_bar": 4, "tempo_bpm": 120, "verified": False,
        })
        entry["jianpu"] = jianpu
        entry["beats_per_bar"] = 4
        entry["verified"] = True
        entry["note"] = f"由 {name} 的报文逐字节反推（1 拍 = {BEAT_MS}ms）"
        if name not in entry["aliases"]:
            entry["aliases"].append(name)
        print(f"{title}: {len(hits)} 音 / {beats:g} 拍 -> {len(jianpu.split())} 个记号")
        print(f"  {jianpu}")

    corpus_path.write_text(json.dumps(corpus, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")
    print(f"\n写入 {corpus_path}")


if __name__ == "__main__":
    main(sys.argv)
