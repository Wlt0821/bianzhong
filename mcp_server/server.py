# -*- coding: utf-8 -*-
"""手写 MCP 服务器（stdio, JSON-RPC 2.0），把编钟能力暴露给任何智能体。

不依赖 `mcp` 包：`python -m mcp_server.server` 即可作为 stdio MCP 服务器运行，
也能被 DSH 的 dsh-mcp-client 以 `mcp__bianzhong__*` 工具名接入。

工具：list_ports / list_songs / convert / save_song / play / stop / status / render_wav
资源：bianzhong://songs/<name>
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

if __package__ in (None, ""):  # 允许 `python mcp_server/server.py`
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    __package__ = "mcp_server"

from bianzhong import __version__, llm, protocol
from bianzhong.graph import run as run_pipeline
from bianzhong.rag import get_kb
from mcp_server import hardware

PROTOCOL_VERSION = "2025-06-18"
DEFAULT_LIBRARY = Path("out/songs.json")
PLAYER = hardware.Player()
RELAY = None
STATE = {"library": None, "last_song": None}


def _json(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=2)


def library_path() -> Path:
    """曲库位置：显式指定的 > $BIANZHONG_LIBRARY > 仓库内 out/songs.json。"""
    if STATE["library"]:
        return Path(STATE["library"])
    env = os.environ.get("BIANZHONG_LIBRARY")
    if env:
        return Path(env)
    return Path(__file__).resolve().parent.parent / "out" / "songs.json"


def load_library(path: Path | None = None) -> dict:
    p = Path(path) if path else library_path()
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


# ---------------------------------------------------------------- tools
def t_list_ports(_args):
    ports = hardware.list_ports()
    try:
        import serial  # noqa: F401
        pyserial = True
    except Exception:
        pyserial = False
    return _json({"pyserial": pyserial, "ports": ports,
                  "hint": "无端口且 pyserial=False 时，先用 dry_run 模拟播放"})


def t_list_songs(args):
    lib = load_library(args.get("path"))
    items = []
    for name, steps in lib.items():
        hits = sum(1 for s in steps if any(c.get("channels") for c in s))
        total = sum(int(c.get("interval_ms") or 0) for s in steps for c in s
                    if c.get("channels"))
        items.append({"name": name, "steps": len(steps), "hits": hits,
                      "duration_ms": total})
    return _json({"library": str(library_path()), "songs": items})


def t_convert(args):
    song = (args.get("song") or "").strip()
    if not song:
        raise ValueError("song 不能为空（歌名 / 记号谱 / 谱文件路径）")
    beat_ms = int(args.get("beat_ms") or 0) or None
    bpm = float(args.get("bpm") or 0) or None
    state = run_pipeline(song, out_dir=args.get("out_dir") or "out",
                         beat_ms=beat_ms, tempo_bpm=bpm or 120,
                         engine=args.get("engine") or "auto",
                         title=args.get("title") or "",
                         min_gap_ms=int(args.get("min_gap_ms", 350)))
    if state.get("errors"):
        raise ValueError("; ".join(state["errors"]))
    res = state["result"]
    STATE["last_song"] = state["title"]
    payload = {"ok": True, "title": state["title"], "out_path": state["out_path"],
               "hits": len(state["steps"]) - 3, "beat_ms": state["beat_ms"],
               "jianpu": state.get("score").text() if state.get("score") else "",
               "transpose": res.get("transpose", 0),
               "warnings": res.get("warnings", []),
               "trace": state.get("trace", []),
               "steps": state["steps"]}
    if args.get("save"):
        target = Path(args.get("library") or library_path())
        protocol.save_song(target, args.get("save_name") or state["title"],
                           state["steps"], merge=True)
        payload["saved_to"] = str(target)
    return _json(payload)


def t_save_song(args):
    name = args.get("name") or STATE.get("last_song")
    steps = args.get("steps")
    if not name or not steps:
        raise ValueError("需要 name 与 steps")
    errs = protocol.validate_steps(steps)
    if errs:
        raise ValueError("; ".join(errs))
    target = Path(args.get("path") or library_path())
    protocol.save_song(target, name, steps, merge=True)
    return _json({"ok": True, "saved_to": str(target), "name": name,
                  "steps": len(steps)})


def t_play(args):
    global RELAY
    name = args.get("name") or STATE.get("last_song")
    if not name:
        raise ValueError("需要 name")
    lib = load_library(args.get("path"))
    if name not in lib:
        raise ValueError(f"曲库里没有《{name}》；现有：{list(lib)}")
    steps = lib[name]
    errs = protocol.validate_steps(steps)
    if errs:
        raise ValueError("; ".join(errs))

    port = args.get("port")
    dry = bool(args.get("dry_run", not port))
    if port and not dry:
        RELAY = hardware.Relay(port, int(args.get("baud") or 9600)).open()
    player = PLAYER
    if player.playing:
        player.stop()
    info = player.play(steps, name, None if dry else RELAY,
                       speed=float(args.get("speed") or 1.0))
    lines, _ = hardware.simulate(steps, limit=int(args.get("preview") or 10))
    info.update({"ok": True, "steps": len(steps), "dry_run": dry,
                 "preview": lines, "song": name})
    return _json(info)


def t_stop(_args):
    PLAYER.stop()
    if RELAY is not None and RELAY.connected:
        try:
            RELAY.send_many(hardware.frames_for({"action": "ALL_OFF"}))
        except Exception:
            pass
    return _json({"ok": True, "stopped": True})


def t_status(_args):
    try:
        import serial  # noqa: F401
        pyserial = True
    except Exception:
        pyserial = False
    return _json({"server": "bianzhong", "version": __version__,
                  "library": str(library_path()), "last_song": STATE["last_song"],
                  "playing": PLAYER.playing, "current": PLAYER.current,
                  "hardware": bool(RELAY and RELAY.connected),
                  "pyserial": pyserial, "llm": llm.describe(),
                  "kb": get_kb().stats()})


def t_render(args):
    name = args.get("name") or STATE.get("last_song")
    lib = load_library(args.get("path"))
    if not name or name not in lib:
        raise ValueError(f"曲库里没有《{name}》；现有：{list(lib)}")
    out = Path(args.get("out") or f"out/{name}.wav")
    path = hardware.render_wav(lib[name], out, sr=int(args.get("sr") or 22050))
    return _json({"ok": True, "wav": path})


TOOLS = [
    ("list_ports", "列出串口。没有 pyserial 时返回 pyserial=false。",
     {"type": "object", "properties": {}}, t_list_ports),
    ("list_songs", "列出本地曲库 out/songs.json 里的曲目与时长。",
     {"type": "object", "properties": {"path": {"type": "string"}}}, t_list_songs),
    ("convert", "给一首歌（歌名/简谱/谱文件），编排成编钟报文，返回 songs.json 的 steps。",
     {"type": "object", "required": ["song"], "properties": {
         "song": {"type": "string", "description": "歌名，或记号谱，或谱文件路径"},
         "beat_ms": {"type": "integer", "description": "1 拍毫秒数，默认 800（编钟速度）"},
         "bpm": {"type": "number", "description": "每分钟拍数，优先于 beat_ms 的默认值"},
         "out_dir": {"type": "string"},
         "title": {"type": "string"},
         "engine": {"type": "string", "enum": ["auto", "langgraph", "mini"]},
         "min_gap_ms": {"type": "integer",
                        "description": "最小敲击间隔，默认 350；0 表示不自动降速"},
         "save": {"type": "boolean", "description": "是否写入曲库"},
         "save_name": {"type": "string"},
         "library": {"type": "string"}}}, t_convert),
    ("save_song", "把 steps 存进本地曲库 songs.json（按曲名合并）。",
     {"type": "object", "required": ["name", "steps"], "properties": {
         "name": {"type": "string"}, "steps": {"type": "array"},
         "path": {"type": "string"}}}, t_save_song),
    ("play", "播放曲库里的一首（默认 dry_run 模拟；给 port 且 dry_run=false 才驱动硬件）。",
     {"type": "object", "required": ["name"], "properties": {
         "name": {"type": "string"}, "port": {"type": "string"},
         "baud": {"type": "integer"}, "dry_run": {"type": "boolean"},
         "speed": {"type": "number"}, "preview": {"type": "integer"},
         "path": {"type": "string"}}}, t_play),
    ("stop", "停止播放并复位所有继电器。",
     {"type": "object", "properties": {}}, t_stop),
    ("status", "服务器状态：曲库、正在播放、硬件、LLM、知识库。",
     {"type": "object", "properties": {}}, t_status),
    ("render_wav", "把曲目渲染成钟声 WAV，便于试听。",
     {"type": "object", "required": ["name"], "properties": {
         "name": {"type": "string"}, "out": {"type": "string"},
         "sr": {"type": "integer"}, "path": {"type": "string"}}}, t_render),
]

TOOL_INDEX = {name: (desc, schema, fn) for name, desc, schema, fn in TOOLS}
SERVER_INFO = {"name": "bianzhong", "version": __version__}


# ---------------------------------------------------------------- dispatch
def list_resources():
    lib = load_library()
    return [{"uri": f"bianzhong://songs/{n}",
             "name": n, "mimeType": "application/json",
             "description": f"编钟报文，{len(s)} 组指令"}
            for n, s in lib.items()]


def read_resource(uri: str):
    name = uri.split("bianzhong://songs/")[-1]
    lib = load_library()
    if name not in lib:
        raise ValueError(f"没有资源 {uri}")
    return [{"uri": uri, "mimeType": "application/json",
             "text": json.dumps(lib[name], ensure_ascii=False)}]


def handle(req: dict) -> dict | None:
    method = req.get("method", "")
    rid = req.get("id")
    params = req.get("params") or {}
    try:
        if method == "initialize":
            return _ok(rid, {"protocolVersion": PROTOCOL_VERSION,
                             "capabilities": {"tools": {"listChanged": False},
                                              "resources": {"listChanged": False}},
                             "serverInfo": SERVER_INFO,
                             "instructions": "钟灵：convert 一首歌 → play 播放。"})
        if method in ("notifications/initialized", "notifications/cancelled",
                      "logging/setLevel"):
            return None
        if method == "ping":
            return _ok(rid, {})
        if method == "server/discover":
            return _ok(rid, {"protocolVersion": PROTOCOL_VERSION,
                             "serverInfo": SERVER_INFO,
                             "capabilities": {"tools": {}, "resources": {}}})
        if method == "tools/list":
            return _ok(rid, {"tools": [{"name": n, "description": d,
                                        "inputSchema": s} for n, d, s, _ in TOOLS]})
        if method == "tools/call":
            name = params.get("name")
            if name not in TOOL_INDEX:
                raise KeyError(f"未知工具 {name}")
            fn = TOOL_INDEX[name][2]
            text = fn(params.get("arguments") or {})
            return _ok(rid, {"content": [{"type": "text", "text": text}],
                             "isError": False})
        if method == "resources/list":
            return _ok(rid, {"resources": list_resources()})
        if method == "resources/read":
            return _ok(rid, {"contents": read_resource(params.get("uri", ""))})
        if method == "resources/templates/list":
            return _ok(rid, {"resourceTemplates": [
                {"uriTemplate": "bianzhong://songs/{name}",
                 "name": "编钟曲目", "mimeType": "application/json"}]})
        raise _RpcError(-32601, f"Method not found: {method}")
    except _RpcError:
        raise
    except KeyError as exc:
        return _err(rid, -32602, str(exc))
    except (ValueError, RuntimeError) as exc:
        return _err(rid, -32602, str(exc))
    except Exception as exc:  # pragma: no cover
        return _err(rid, -32603, f"{type(exc).__name__}: {exc}")


class _RpcError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code, self.message = code, message


def _ok(rid, result):
    return {"jsonrpc": "2.0", "id": rid, "result": result}


def _err(rid, code, message):
    return {"jsonrpc": "2.0", "id": rid, "error": {"code": code, "message": message}}


# ---------------------------------------------------------------- transport
def _read_message(stream):
    """同时兼容换行分隔（MCP stdio 规范）与 LSP 风格 Content-Length 分帧。"""
    line = stream.readline()
    if not line:
        return None
    stripped = line.strip()
    if not stripped:
        return _read_message(stream)
    if stripped.lower().startswith("content-length:"):
        length = int(stripped.split(":", 1)[1].strip())
        while True:
            h = stream.readline()
            if not h or not h.strip():
                break
        return json.loads(stream.read(length).decode("utf-8"))
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        return {"jsonrpc": "2.0", "id": None, "method": "__bad__",
                "params": {"raw": stripped[:200]}}


def serve(stdin=None, stdout=None) -> int:
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    for raw in iter(lambda: _read_message(stdin), None):
        if not isinstance(raw, dict):
            continue
        if raw.get("method") == "__bad__":
            resp = _err(None, -32700, "Parse error")
        else:
            try:
                resp = handle(raw)
            except _RpcError as exc:
                resp = _err(raw.get("id"), exc.code, exc.message)
        if resp is None or ("id" not in raw and "error" not in resp):
            continue
        stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
        stdout.flush()
    return 0


def main(argv=None) -> int:
    try:
        sys.stdin.reconfigure(encoding="utf-8")
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    print(json.dumps({"jsonrpc": "2.0", "method": "server/ready",
                      "params": {"server": "bianzhong", "version": __version__}},
                     ensure_ascii=False), file=sys.stderr)
    return serve()


if __name__ == "__main__":
    sys.exit(main())
