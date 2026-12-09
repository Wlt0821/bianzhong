# -*- coding: utf-8 -*-
"""命令行入口：python -m bianzhong "歌唱祖国" --out out

分三档用法：
    1. 查环境      python -m bianzhong --doctor
    2. 生成报文    python -m bianzhong 小星星 --wav
    3. 写进硬件库  python -m bianzhong 歌唱祖国 --to songs.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__, graph, llm, protocol
from .core import render_jianpu
from .graph import run
from .rag import get_kb


def _print_trace(trace):
    for i, line in enumerate(trace, 1):
        print(f"  [{i}] {line}")


def _print_preview(steps, limit: int = 8):
    timeline = protocol.steps_to_text(steps).splitlines()
    for line in timeline[:limit]:
        print(line)
    if len(timeline) > limit:
        print(f"  ... 共 {len(timeline)} 次敲击")


def cmd_list(_args):
    kb = get_kb()
    stats = kb.stats()
    print(f"知识库后端: {stats['backend']}  文档 {stats['total']} 条  {stats['kinds']}")
    for d in kb.docs:
        if d.kind == "score":
            print(f"  [谱] {d.title:<10} {d.meta.get('beats_per_bar', 4)}/4  "
                  f"{len(d.meta.get('aliases', []))} 个别名")
    for d in kb.docs:
        if d.kind == "knowledge":
            print(f"  [知] {d.title}")


def cmd_doctor(_args):
    from .core import CHANNELS, HIGH_MIDI, LOW_MIDI
    print(f"bianzhong-agent {__version__}")
    print(f"LLM: {llm.describe()}")
    try:
        import langgraph  # type: ignore
        from importlib.metadata import version
        try:
            ver = version("langgraph")
        except Exception:
            ver = getattr(langgraph, "__version__", "?")
        print(f"LangGraph: 已安装 {ver}（engine=auto 时自动启用）")
    except Exception:
        print("LangGraph: 未安装（使用内置等价引擎，功能一致）")
    for mod in ("mcp", "serial", "chromadb", "pydantic", "openai"):
        try:
            __import__(mod)
            print(f"{mod}: 已安装")
        except Exception:
            print(f"{mod}: 缺失" + ("（MCP 服务用内置实现，不装也能跑）" if mod == "mcp" else ""))
    print(f"钟: {len(CHANNELS)} 个，音域 {render_jianpu(LOW_MIDI)}..{render_jianpu(HIGH_MIDI)}"
          f"（MIDI {LOW_MIDI}..{HIGH_MIDI}）")


def cmd_run(args):
    # 节拍优先级：--beat-ms（直接给毫秒）> --bpm（换算）> None（让流水线按编钟默认 800ms 走）
    beat_ms = args.beat_ms or (int(round(60000 / args.bpm)) if args.bpm else None)
    state = run(args.song, out_dir=args.out, beat_ms=beat_ms,
                tempo_bpm=args.bpm or 120, engine=args.engine, title=args.title,
                min_gap_ms=args.min_gap)
    errs = state.get("errors") or []

    # --json：给程序/智能体调用，stdout 只有一行干净 JSON，不掺任何提示文字
    if args.json:
        if errs:
            print(json.dumps({"ok": False, "errors": errs}, ensure_ascii=False))
            return 1
        print(json.dumps({"ok": True, **state["result"],
                          "steps": state["steps"]}, ensure_ascii=False, indent=2))
        return 0

    # 人类可读模式：先报用了哪套引擎、模型是否可用（这两件事决定了结果从哪来）
    print(f"《{state.get('title')}》  引擎 {graph.ENGINE}  LLM {llm.describe()}")
    if state.get("trace"):
        print("流程:")
        _print_trace(state["trace"])
    if errs:
        print("\n失败:")
        for e in errs:
            print(f"  - {e}")
        return 1

    # 中间结果：识别/生成出来的乐谱 + 为了适配 13 钟做了哪些改动
    score = state["score"]
    arr = state["arranged"]
    print(f"\n乐谱: {len(score.notes)} 音 / {score.total_beats:g} 拍 / "
          f"{score.total_beats / score.beats_per_bar:g} 小节")
    print(f"  简谱: {score.text()}")
    if arr.transpose:
        print(f"  移调: {arr.transpose:+d} 半音（代价 {arr.score:.1f}）")
    if arr.warnings:
        print(f"  改编处理: {arr.warnings}")

    # 最终产物：songs.json 里的指令组，先预览前几次敲击
    print(f"\n报文: 1 拍 = {state['beat_ms']}ms  "
          f"{len(state['steps'])} 组指令")
    _print_preview(state["steps"])
    print(f"\n已写入 {state['out_path']}")

    # --to：直接合并进硬件机现用的 songs.json（按曲名覆盖，不动别的曲目）
    if args.to:
        dst = Path(args.to)
        protocol.save_song(dst, state["title"], state["steps"], merge=True)
        print(f"已合并进 {dst}（现有曲目: "
              f"{list(json.loads(dst.read_text(encoding='utf-8')))}）")
    # --wav：不想插硬件时，先听一遍合成的钟声（合成器只是模拟，实际以真钟为准）
    if args.wav:
        from mcp_server.hardware import render_wav
        out = Path(args.out) / f"{state['title']}.wav"
        render_wav(state["steps"], out)
        print(f"试听: {out}")
    return 0


def main(argv=None) -> int:
    # Windows 控制台默认 GBK，中文帮助会变乱码；显式切成 UTF-8（失败也不影响运行）
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    p = argparse.ArgumentParser("bianzhong", description="给一首歌，回一份编钟能播的 songs.json")
    p.add_argument("song", nargs="?", help="歌名 / 记号谱文本 / 谱文件路径")
    p.add_argument("--out", default="out", help="输出目录（默认 out）")
    p.add_argument("--to", help="把结果合并进指定的 songs.json（不传则写到 <out>/songs.json）")
    p.add_argument("--title", default="", help="覆盖曲名")
    p.add_argument("--bpm", type=float, default=0, help="速度（默认按 1 拍=800ms 的编钟速度）")
    p.add_argument("--beat-ms", type=int, default=0, help="直接指定 1 拍的毫秒数（优先于 --bpm）")
    p.add_argument("--min-gap", type=int, default=350,
                   help="两次敲击的最小间隔，低于它会自动降速（0=不降速，复现既有曲目用）")
    p.add_argument("--engine", choices=["auto", "langgraph", "mini"], default="auto")
    p.add_argument("--json", action="store_true", help="只输出 JSON")
    p.add_argument("--wav", action="store_true", help="额外渲染一份钟声 WAV 试听")
    p.add_argument("--list", action="store_true", help="列出知识库里的谱与知识")
    p.add_argument("--doctor", action="store_true", help="环境自检")
    args = p.parse_args(argv)

    if args.list:
        cmd_list(args)
        return 0
    if args.doctor:
        cmd_doctor(args)
        return 0
    # 不带任何参数 = 自检 + 用法速查
    if not args.song:
        cmd_doctor(args)
        print("""
用法:
  python -m bianzhong 小星星 --wav                生成 + 试听
  python -m bianzhong "1 1 5 5 | 6 6 5-"          直接给记号谱
  python -m bianzhong ./歌唱祖国.txt               从谱文件
  python -m bianzhong 歌唱祖国 --to songs.json     合并进硬件曲库
  python -m bianzhong 歌唱祖国 --beat-ms 500 --min-gap 0   复现 120BPM 原版
  python -m bianzhong --list                       看谱库
  python -m bianzhong --doctor                     只看环境
Web 界面: python main.py --open     MCP: python -m mcp_server.server""")
        return 0
    return cmd_run(args)


if __name__ == "__main__":
    sys.exit(main())
