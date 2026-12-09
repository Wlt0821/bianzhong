# -*- coding: utf-8 -*-
"""流水线节点：每首歌 = 一次状态推进。

    resolve -> compose -> parse -> (repair -> parse)* -> arrange -> emit

每个节点都是纯函数 state -> 部分 state，方便单测、也方便换成 LangGraph 官方节点。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from . import llm, protocol
from .core import MIDI_TO_CH, Note, arrange, render_jianpu, suggest_beat_ms
from .rag import get_kb
from .score import parse_jianpu, validate

MAX_ATTEMPTS = 2

SYSTEM_PROMPT = """你是「编钟谱师」，把歌曲改写成编钟能演奏的记号谱。

## 编钟音集（硬约束）
只有 13 个音，构成 G3..E5 的纯七声音阶（1=Do=C4），**没有任何半音**：
  低音区: ,5(Sol) ,6(La) ,7(Si)      中音区: 1(Do) 2(Re) 3(Mi) 4(Fa) 5(Sol) 6(La) 7(Si)
  高音区: 1'(Do) 2'(Re) 3'(Mi)
超出这个范围的音必须八度折叠；带 #/b 的音必须改成相邻的自然音。

## 记号谱格式
- 音高：1-7；低音在**前面**加逗号 ,5；高音在**后面**加撇 1'；休止写 0
- 时值紧跟音高，可叠加：`-` 加一拍，`_` 减半，`.` 附点(×1.5)，`:1.5` 直接指定拍数
- 默认每个音 1 拍；用 `|` 分小节，每小节 4 拍
- 例（小星星）：`1 1 5 5 | 6 6 5- | 4 4 3 3 | 2 2 1-`

## 输出要求
只输出**一行**记号谱，不要解释、不要代码块、不要歌词。
旋律要准确（这是评判标准），宁可节奏简单也不要写错音。

## 长度要求（重要）
至少写满 **32 小节 / 64 拍**（按 1 拍 800ms 算约 50 秒），要包含歌曲最有辨识度的完整乐段：
主歌两句 + 副歌两句；如果原曲本来就短，就把同一段旋律重复写两遍，不要只写开头一两句。"""


def _log(state: dict, msg: str):
    state.setdefault("trace", []).append(msg)


# ---------------- 1. 解析输入 ----------------
def resolve(state: dict) -> dict:
    raw = (state.get("input") or "").strip()
    state["trace"] = []
    state.setdefault("attempts", 0)
    state["errors"] = []
    if not raw:
        return {"errors": ["输入为空"]}
    p = Path(raw)
    if p.exists() and p.suffix.lower() in (".txt", ".jianpu", ".score"):
        state["score_text"] = p.read_text(encoding="utf-8")
        state["title"] = state.get("title") or p.stem
        state["source"] = "file"
        _log(state, f"读到谱文件 {p.name}")
        return {}
    if re.fullmatch(r"[0-7,'+|:_\-. \n]+", raw) and any(c.isdigit() for c in raw):
        state["score_text"] = raw
        state["title"] = state.get("title") or "未命名"
        state["source"] = "inline"
        _log(state, "输入被识别为记号谱，跳过识谱")
        return {}
    state["query"] = raw
    state["title"] = state.get("title") or raw
    hits = get_kb().search(raw, kind="score", k=3)
    state["hits"] = [h.as_dict() for h in hits]
    if hits and hits[0].score >= 0.8:
        state["score_text"] = hits[0].text
        state["title"] = hits[0].title
        state["source"] = "rag"
        _log(state, f"谱库命中《{hits[0].title}》(相似度 {hits[0].score:.2f})，省掉识谱")
        return {}
    _log(state, f"谱库未命中（最高 {hits[0].score:.2f}）" if hits else "谱库为空，交给模型识谱")
    return {}


# ---------------- 2. 识谱 / 生成 ----------------
def compose(state: dict) -> dict:
    if state.get("score_text"):
        return {}
    kb = get_kb()
    knowledge = kb.search(state["title"], kind="knowledge", k=2)
    ctx = "\n".join(f"- {d.title}: {d.text[:200]}" for d in knowledge) or "（无）"
    user = (f"把《{state['title']}》的主旋律写成记号谱。\n"
            f"可用的音：{' '.join(render_jianpu(m) for m in _bell_midis())}\n"
            f"参考知识：\n{ctx}\n\n只输出一行记号谱。")
    try:
        out = llm.chat([{"role": "system", "content": SYSTEM_PROMPT},
                        {"role": "user", "content": user}], temperature=0.2)
        text = llm.extract_jianpu(out)
        if not text:
            return {"errors": ["模型没有给出可解析的记号谱"],
                    "trace": [f"识谱失败（原始回复 {len(out)} 字）"]}
        _log(state, f"模型识谱完成（{len(text.split())} 个记号）")
        return {"score_text": text, "source": "llm"}
    except llm.LLMError as e:
        return {"errors": [f"识谱失败：{e}"], "trace": [f"LLM 不可用：{e}"]}


def _bell_midis():
    return sorted(MIDI_TO_CH)


# ---------------- 3. 解析 + 校验 ----------------
def parse(state: dict) -> dict:
    if state.get("errors"):
        return {}
    text = state.get("score_text") or ""
    score = parse_jianpu(text, title=state.get("title", ""),
                         tempo_bpm=state.get("tempo_bpm", 120))
    errs = validate(score)
    # 小节拍数不齐只记警告：编钟按时间轴演奏，小节线画得不准不影响出声，
    # 而《义勇军进行曲》这类带三连音/散板的曲子几乎必然对不齐，不该因此判失败。
    bars = [w for w in score.warnings if "小节" in w]
    if bars:
        _log(state, f"小节时值有 {len(bars)} 处不齐（不影响演奏，按警告处理）")
    _log(state, f"解析出 {len(score.notes)} 个音符 / {score.total_beats:g} 拍"
                + (f"，问题 {errs}" if errs else "，校验通过"))
    return {"score": score, "errors": errs}


# ---------------- 4. 修谱 ----------------
def repair(state: dict) -> dict:
    attempts = state.get("attempts", 0) + 1
    prev = state.get("score_text", "")
    errs = state.get("errors", [])
    user = (f"上一版《{state['title']}》的记号谱有错误：\n- " + "\n- ".join(errs) +
            f"\n\n上一版：{prev[:600]}\n\n请修正，只输出一行记号谱。")
    try:
        out = llm.chat([{"role": "system", "content": SYSTEM_PROMPT},
                        {"role": "user", "content": user}], temperature=0.1)
        text = llm.extract_jianpu(out)
        if not text:
            return {"attempts": attempts, "errors": ["修谱没有产出记号谱"]}
        _log(state, f"第 {attempts} 次修谱：{_diff(prev, text)}")
        return {"attempts": attempts, "score_text": text, "errors": []}
    except llm.LLMError as e:
        return {"attempts": attempts, "errors": [f"修谱失败：{e}"]}


def _diff(a: str, b: str) -> str:
    ta, tb = a.split(), b.split()
    if ta == tb:
        return "无变化"
    return f"{len(ta)} -> {len(tb)} 个记号"


# ---------------- 5. 编配 ----------------
MIN_SECONDS = 30


def _trim_loop(notes: list) -> tuple[list, bool]:
    """模型有时会把一句旋律复制几十遍。找到最小重复周期，只保留两遍。"""
    idx = [i for i, n in enumerate(notes) if n.midi is not None]
    if len(idx) < 16:
        return notes, False
    pitches = [notes[i].midi for i in idx]
    period = None
    for p in range(4, len(pitches) // 2 + 1):
        same = sum(1 for i in range(len(pitches) - p) if pitches[i] == pitches[i + p])
        if same / (len(pitches) - p) >= 0.8 and len(pitches) >= p * 3:
            period = p
            break
    if not period:
        return notes, False
    keep = idx[period * 2 - 1]
    cut = keep + 1
    trimmed = notes[:cut]
    if len(trimmed) < 8:
        return notes, False
    return trimmed, True


def _repeat_to_seconds(notes: list, beats: float, seconds: float) -> tuple[list, int]:
    """把整段旋律循环若干遍，直到够长。返回 (音符, 循环遍数)。"""
    if not notes or beats <= 0:
        return notes, 1
    max_rep = 8
    rep = 1
    while rep < max_rep and beats * rep * 0.8 < seconds:   # 0.8s 是一拍的保守下界
        rep += 1
    if rep == 1:
        return notes, 1

    out = []
    for i in range(rep):
        off = beats * i
        for n in notes:
            out.append(Note(onset=n.onset + off, dur=n.dur, midi=n.midi,
                            lyric=n.lyric, warn=n.warn))
    return out, rep


def _looks_looped(notes: list) -> bool:
    """粗略判断旋律是不是「同一句原地循环」：4 音一组，重复率过高就提醒。"""
    pitches = [n.midi for n in notes if n.midi is not None]
    if len(pitches) < 16:
        return False
    grams = [tuple(pitches[i:i + 4]) for i in range(0, len(pitches) - 3, 4)]
    if not grams:
        return False
    return len(set(grams)) <= max(2, len(grams) // 5)


def arrange_node(state: dict) -> dict:
    score = state.get("score")
    if score is None:
        return {}
    beat_ms = int(state.get("beat_ms") or protocol.BELL_BEAT_MS)
    notes, trimmed = _trim_loop(score.notes)
    beats = sum(n.dur for n in notes)
    notes, rep = _repeat_to_seconds(notes, beats, MIN_SECONDS)
    if trimmed:
        _log(state, f"模型的旋律在自身重复（{len(score.notes)} → {len(notes)} 音），已截到两遍")
    if rep > 1:
        secs = beats * beat_ms / 1000
        _log(state, f"可用旋律只有 {beats:g} 拍（约 {secs:.0f} 秒），循环 {rep} 遍补足时长")
    arr = arrange(notes)
    beat_ms, slowed = suggest_beat_ms(arr, beat_ms, min_gap_ms=state.get("min_gap_ms", 350))
    if rep > 1:
        arr.warnings.append(f"原曲较短，已循环 {rep} 遍补足时长")
        if beats * rep * 0.8 < MIN_SECONDS:
            arr.warnings.append("循环到上限仍不足 30 秒，模型给的片段太短")
    if _looks_looped(arr.notes):
        arr.warnings.append("旋律像是同一句在循环，模型可能没写全，建议换首歌或人工核对")
    steps = protocol.to_steps(arr.notes, beat_ms=beat_ms)
    errs = protocol.validate_steps(steps)
    _log(state, f"移调 {arr.transpose:+d}（代价 {arr.score:.1f}），"
                f"1 拍 = {beat_ms}ms" + ("，已降速" if slowed else "") +
                (f"，处理 {len(arr.warnings)} 处" if arr.warnings else ""))
    if not arr.playable:
        errs.append("仍有音落不到钟上")
    return {"arranged": arr, "steps": steps, "beat_ms": beat_ms, "errors": errs}


# ---------------- 6. 落盘 ----------------
def emit(state: dict) -> dict:
    steps = state.get("steps") or []
    out_dir = Path(state.get("out_dir") or "out")
    name = state.get("title") or "未命名"
    path = protocol.save_song(out_dir / "songs.json", name, steps)
    _log(state, f"写入 {path}（{len(steps)} 组指令）")
    return {"out_path": str(path),
            "result": {"title": name, "source": state.get("source"),
                       "steps": len(steps), "beat_ms": state.get("beat_ms"),
                       "transpose": getattr(state.get("arranged"), "transpose", 0),
                       "warnings": getattr(state.get("arranged"), "warnings", []),
                       "path": str(path)}}
