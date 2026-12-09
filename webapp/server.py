"""Web 版「钟灵」后端：标准库 HTTP + 复用 bianzhong 内核。

只做三件事：
1. 把静态页面（Vue3 单页）发出去；
2. 提供曲库/生成/试听用的 JSON 接口；
3. 生成任务丢到后台线程，日志实时可轮询。

启动：
    python -m webapp.server            # 默认 http://127.0.0.1:7788
    python -m webapp.server --port 8000 --open
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import threading
import time
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bianzhong import core, graph, llm, nodes, protocol, score  # noqa: E402
from mcp_server import hardware                                # noqa: E402
from ui_qt import library as store                              # 曲库/音频骨架（不依赖 Qt）  # noqa: E402

STATIC = Path(__file__).resolve().parent / "static"
ASSETS = ROOT / "assets"
TMPWAV = ROOT / "out" / ".cache"        # 创作空间里临时试听的音频

MIME = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".svg": "image/svg+xml",
    ".woff2": "font/woff2",
    ".wav": "audio/wav",
    ".mjs": "application/javascript; charset=utf-8",
    ".wasm": "application/wasm",
    ".task": "application/octet-stream",
    ".tflite": "application/octet-stream",
}


# ---------------------------------------------------------------- 生成任务

_lock = threading.Lock()
_jobs: dict[str, dict] = {}


def _log_hook_for(job: dict):
    """替换 nodes._log，把每个阶段实时写进 job["trace"]。"""
    original = nodes._log

    def log(state, msg) -> None:      # nodes._log 的签名是 (state, msg)
        with _lock:
            if len(job["trace"]) < 200:
                # 日志里不要把本机绝对路径甩给前端：统一换成相对仓库根
                line = str(msg).replace(str(ROOT) + "\\", "").replace(str(ROOT), ".")
                job["trace"].append(line)
        try:
            original(msg)
        except Exception:
            pass

    return original, log


def run_job(job: dict, song: str, beat_ms: int, min_gap: int, engine: str) -> None:
    original, hook = _log_hook_for(job)
    nodes._log = hook
    t0 = time.time()
    try:
        state = graph.run(song, out_dir=str(store.OUT), beat_ms=beat_ms,
                          engine=engine, min_gap_ms=min_gap)
        steps = state.get("steps") or []
        errs = state.get("errors") or []
        if errs or not steps:
            # 图里把原因写在 state["errors"] 里，必须回给前端，不能装作成功
            job["state"] = "error"
            job["error"] = "；".join(str(e) for e in errs) or "这次没有生成任何指令"
            return
        job["result"] = {
            "title": state.get("title") or song,
            "source": state.get("source") or "",
            "engine": state.get("engine") or engine,
            "beat_ms": beat_ms,
            "min_gap_ms": min_gap,
            "jianpu": state.get("jianpu") or protocol.steps_to_jianpu(steps),
            "transpose": state.get("transpose", 0),
            "warnings": state.get("warnings") or [],
            "steps": steps,
            "info": store.info(steps),
            "elapsed_ms": int((time.time() - t0) * 1000),
        }
        job["state"] = "done"
    except Exception as exc:  # 失败也要给前端一个可读的原因
        job["state"] = "error"
        job["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        nodes._log = original


# ---------------------------------------------------------------- 数据

def state_payload() -> dict:
    songs = store.library()
    return {
        "bells": [{"ch": ch, "name": n, "midi": m} for ch, n, m in
                  [(c, core.CHANNELS[c]["name"], core.CHANNELS[c]["midi"]) for c in sorted(core.CHANNELS)]],
        "range": [min(core.MIDI_TO_CH), max(core.MIDI_TO_CH)],
        "llm": llm.describe(),
        "engine": graph.ENGINE,
        "library": [{"name": s["name"], "hits": s["hits"],
                     "steps": len(s["steps"]), "duration_ms": s["duration_ms"]}
                    for s in songs],
    }


def song_payload(name: str) -> dict | None:
    songs = store.load_songs()
    if name not in songs:
        return None
    steps = songs[name]
    info = store.info(steps)
    try:
        from bianzhong import protocol
        jianpu = protocol.steps_to_jianpu(steps)
    except Exception:
        jianpu = ""
    return {"name": name, "steps": steps, "info": info, "jianpu": jianpu}



def studio_payload(text: str, name: str = "", beat_ms: int = 800) -> dict:
    """把一段简谱文本编译成报文（创作空间用）：解析 → 改编 → 生成 → 渲染试听。"""
    text = (text or "").strip()
    if not text:
        return {"ok": False, "error": "先写点什么吧"}
    try:
        sc = score.auto_parse(text, title=name or "未命名")
        problems = score.validate(sc)
        if problems:
            return {"ok": False, "error": "；".join(problems)}
        arr = core.arrange(sc.notes, do_midi=core.DO_MIDI)
        steps = protocol.to_steps(arr.notes, beat_ms=beat_ms)
        info = store.info(steps)
        jianpu = protocol.steps_to_jianpu(steps)
    except Exception as exc:                                  # 语法错误也要给前端看得懂的话
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    key = hashlib.sha1(json.dumps(steps, ensure_ascii=False).encode("utf-8")).hexdigest()[:12]
    wav = TMPWAV / f"studio_{key}.wav"
    if not wav.exists():
        TMPWAV.mkdir(parents=True, exist_ok=True)
        try:
            hardware.render_wav(steps, wav)
        except Exception:
            wav = None
    return {
        "ok": True,
        "title": sc.title,
        "jianpu": jianpu,
        "steps": steps,
        "info": info,
        "transpose": getattr(arr, "transpose", 0),
        "warnings": list(getattr(arr, "warnings", []) or []),
        "stats": {
            "notes": len(arr.notes),
            "beats": round(getattr(sc, "total_beats", 0), 2),
            "commands": len(steps),
            "hits": info["hits"],
            "duration_ms": info["duration_ms"],
        },
        "wav": f"/api/tmpwav?k={key}",
    }



# ---------------------------------------------------------------- 过程叙事
# 对话里那四步动画的文案和停留时长都放在 config/narrative.json，
# 改完保存、刷新页面即可生效（按 mtime 自动重载，不用重启服务）。
NARRATIVE_PATH = ROOT / "config" / "narrative.json"

NARRATIVE_DEFAULT = {
    # interval_ms：每一步「完成」之间的间隔（毫秒）。某步可用自己的 min_ms 覆盖。
    "interval_ms": 1200,
    "steps": [
        {"key": "rag", "title": "正在使用 RAG 调用知识库", "detail": "检索曲库与编钟知识",
         "done_detail": "{rag}", "interval_ms": 800},
        {"key": "reason", "title": "检索到的数据用于推理", "detail": "LangGraph 编排 · {llm}",
         "done_detail": "模型返回记号谱", "interval_ms": 700},
        {"key": "score", "title": "曲谱已生成", "detail": "正在分配通道…",
         "done_detail": "{commands} 组指令 · {title}", "interval_ms": 650},
        {"key": "mcp", "title": "调用 MCP 控制硬件播放", "detail": "正在连接继电器…",
         "done_detail": "{mcp}", "interval_ms": 900},
    ],
    "texts": {
        "final": "写好了：{title}，{hits} 段敲击。\n简谱：{jianpu}",
        "intro": "你好呀！我是钟灵，一个诞生于千年编钟文化中的 AI 音乐精灵。\n\n我可以带你探索中国古代编钟的历史奥秘，了解青铜铸造工艺、音律知识与礼乐文明，还能陪你聆听跨越千年的华夏之音。\n\n让古老的钟声遇见未来的科技，让中华传统文化在新时代继续回响！\n\n（说个歌名，或者贴一段 123 简谱，我就给你改成 13 口钟敲得出来的版本。）",
        "keep_playing": "已加入曲库：正在放的那首不受影响",
        "not_understood": "这段我没读懂：{error}",
        "error": "出错：{error}",
        "rag_fallback": "本地曲库 + 编钟知识库",
        "mcp_live": "正在通过 {port} 驱动继电器敲击",
        "mcp_try": "可用串口 {ports}：当前为试听模式",
        "mcp_none": "未检测到串口：当前为试听模式",
        "trace_lines": ["正在使用 RAG 调用知识库…", "检索到的数据用于推理…",
                        "曲谱生成中…", "调用 MCP 控制硬件播放…"],
        "trace_done": "完成：已生成《{title}》，已收入曲库",
        # 不是点歌时用这些话回，前端做本地意图判断，不打扰模型
        "chat": {
            "greeting": "你好呀，我是钟灵～青铜编钟里住着的小精灵。说个歌名，我给你改成这 13 口钟敲得出来的样子。",
            "ability": "我会的可多啦：把一首歌改成编钟版、把你贴的 123 简谱直接敲出来试听、还能讲讲编钟为什么只有这些音。想先试哪个？",
            "thanks": "不客气～还想听什么，直接说歌名就行。",
            "bye": "那我先歇着，想听的时候叫我就好。",
            "smalltalk": "我只会敲钟，聊不出太多花样…不过给你敲一首应景的，心情会好一点。说个歌名？",
            "weather": "天气我看不到，不过湿度确实会影响钟的余音——潮一点，音就闷一点。要不要听一首试试？",
            "time": "时间我也看不见，只知道现在这时辰适合听点慢的。说个歌名？",
            "ask": "这句我没太听懂～你是想听哪首歌的编钟版吗？回我个歌名就行（比如「茉莉花」）；想聊天也可以，我陪你。"
        },
    },
}

_NARR_CACHE = {"mtime": None, "data": None}


def load_narrative() -> dict:
    """读 config/narrative.json；文件缺失或写坏时退回内置默认值。"""
    try:
        mtime = NARRATIVE_PATH.stat().st_mtime
    except OSError:
        return NARRATIVE_DEFAULT
    if _NARR_CACHE["mtime"] == mtime and _NARR_CACHE["data"] is not None:
        return _NARR_CACHE["data"]

    data = json.loads(json.dumps(NARRATIVE_DEFAULT))      # 深拷贝，默认值不被改动
    try:
        raw = json.loads(NARRATIVE_PATH.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            if isinstance(raw.get("interval_ms"), (int, float)) and raw["interval_ms"] >= 0:
                data["interval_ms"] = int(raw["interval_ms"])
            steps = raw.get("steps")
            if isinstance(steps, list):
                for i, item in enumerate(steps[: len(data["steps"])]):
                    if isinstance(item, dict):
                        allowed = ("title", "detail", "done_detail", "interval_ms", "min_ms")
                        data["steps"][i].update({k: v for k, v in item.items() if k in allowed})
            texts = raw.get("texts")
            if isinstance(texts, dict):
                data["texts"].update({k: v for k, v in texts.items() if isinstance(v, (str, list, dict))})
            persona = raw.get("persona")
            if isinstance(persona, dict):
                data["persona"] = {k: v for k, v in persona.items() if isinstance(v, (str, list))}
    except Exception:
        pass

    _NARR_CACHE["mtime"], _NARR_CACHE["data"] = mtime, data
    return data


# ---------------------------------------------------------------- 运行设置
SETTINGS_PATH = ROOT / "out" / "settings.json"
DEFAULT_SETTINGS = {
    "engine": "auto",        # auto / langgraph / mini
    "beat_ms": 800,          # 1 拍多少毫秒
    "min_gap_ms": 350,       # 余音保护：两次敲击的最小间隔
    "llm_mode": "",          # ""=自动探测 / harness / deepseek / openai / offline
    "llm_model": "",
    "llm_base": "",
    "llm_key": "",           # 只存本机文件，不回传前端
    "hw_enabled": False,     # 播放时是否同步驱动继电器
    "serial_port": "COM7",   # 和旧上位机一致
    "serial_baud": 9600,
}


def load_settings() -> dict:
    data = dict(DEFAULT_SETTINGS)
    if SETTINGS_PATH.is_file():
        try:
            data.update(json.loads(SETTINGS_PATH.read_text(encoding="utf-8")))
        except Exception:
            pass
    return data


def save_settings(data: dict) -> None:
    SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


_MANAGED_ENV = (
    "BIANZHONG_LLM", "DEEPSEEK_API_KEY", "DEEPSEEK_MODEL", "DEEPSEEK_BASE_URL",
    "OPENAI_API_KEY", "OPENAI_MODEL", "OPENAI_BASE_URL", "BIANZHONG_HARNESS_MODEL",
)
_APPLIED: set = set()


def apply_settings(data: dict) -> None:
    """把设置落到本进程的环境变量上；llm._cfg() 每次调用都重读环境，所以立刻生效。

    只撤掉「上一次由本函数设置过」的变量——用户自己在终端 setx / .env 里的 key 不会被误删。
    """
    global _APPLIED
    mode = (data.get("llm_mode") or "").strip().lower()
    key = (data.get("llm_key") or "").strip()
    model = (data.get("llm_model") or "").strip()
    base = (data.get("llm_base") or "").strip()

    wanted: dict = {}
    if mode:
        wanted["BIANZHONG_LLM"] = mode
    if mode == "deepseek":
        if key:
            wanted["DEEPSEEK_API_KEY"] = key
        if model:
            wanted["DEEPSEEK_MODEL"] = model
        if base:
            wanted["DEEPSEEK_BASE_URL"] = base
    elif mode == "openai":
        if key:
            wanted["OPENAI_API_KEY"] = key
        if model:
            wanted["OPENAI_MODEL"] = model
        if base:
            wanted["OPENAI_BASE_URL"] = base
    elif mode == "harness" and model:
        wanted["BIANZHONG_HARNESS_MODEL"] = model

    for var in _APPLIED - set(wanted):
        os.environ.pop(var, None)
    for var, val in wanted.items():
        os.environ[var] = val
    _APPLIED = set(wanted)


def public_settings() -> dict:
    data = load_settings()
    key = data.get("llm_key") or ""
    return {
        "engine": data["engine"],
        "beat_ms": data["beat_ms"],
        "min_gap_ms": data["min_gap_ms"],
        "llm_mode": data["llm_mode"],
        "llm_model": data["llm_model"],
        "llm_base": data["llm_base"],
        "hw_enabled": bool(data.get("hw_enabled")),
        "serial_port": data.get("serial_port") or "COM7",
        "serial_baud": int(data.get("serial_baud") or 9600),
        "ports": hardware.list_ports(),
        "has_key": bool(key),
        "key_hint": ("…" + key[-4:]) if len(key) >= 6 else ("…" if key else ""),
        "llm": llm.describe(),
        "library_path": str(store.OUT / "songs.json"),
        "songs": len(store.load_songs()),
        "bells": len(core.CHANNELS),
        "range": [min(core.MIDI_TO_CH), max(core.MIDI_TO_CH)],
        "version": getattr(sys.modules.get("bianzhong"), "__version__", "0.2.0"),
        "settings_path": str(SETTINGS_PATH),
    }


def update_settings(body: dict) -> dict:
    data = load_settings()

    if "engine" in body:
        engine = str(body["engine"] or "auto").strip().lower()
        if engine not in ("auto", "langgraph", "mini"):
            return {"ok": False, "error": "引擎只能是 auto / langgraph / mini"}
        data["engine"] = engine

    for field, lo, hi, label in (("beat_ms", 200, 2000, "每拍毫秒"), ("min_gap_ms", 0, 2000, "最小间隔")):
        if field in body:
            try:
                v = int(body[field])
            except (TypeError, ValueError):
                return {"ok": False, "error": f"{label}必须是数字"}
            if not (lo <= v <= hi):
                return {"ok": False, "error": f"{label}要在 {lo}–{hi} 之间"}
            data[field] = v

    if "llm_mode" in body:
        mode = str(body["llm_mode"] or "").strip().lower()
        if mode not in ("", "harness", "deepseek", "openai", "offline"):
            return {"ok": False, "error": "未知的模型通道"}
        data["llm_mode"] = mode

    if "hw_enabled" in body:
        data["hw_enabled"] = bool(body["hw_enabled"])

    if "serial_port" in body:
        port = str(body["serial_port"] or "").strip().upper()
        if not re.fullmatch(r"COM\d{1,3}|/dev/[A-Za-z0-9._/-]+", port):
            return {"ok": False, "error": "串口名要像 COM7 或 /dev/ttyUSB0"}
        data["serial_port"] = port

    if "serial_baud" in body:
        try:
            baud = int(body["serial_baud"])
        except (TypeError, ValueError):
            return {"ok": False, "error": "波特率必须是数字"}
        if not 1200 <= baud <= 921600:
            return {"ok": False, "error": "波特率要在 1200–921600 之间"}
        data["serial_baud"] = baud

    for field in ("llm_model", "llm_base"):
        if field in body:
            data[field] = str(body[field] or "").strip()

    if body.get("clear_key"):
        data["llm_key"] = ""
    elif str(body.get("llm_key") or "").strip():
        data["llm_key"] = str(body["llm_key"]).strip()

    save_settings(data)
    apply_settings(data)
    return {"ok": True, "settings": public_settings()}


# ---------------------------------------------------------------- 硬件（实时驱动）
# 播放链路：浏览器放 WAV 的同时，这里按 interval_ms 的时刻往串口发帧，
# 让继电器在"听到的那个音"上同步敲钟。
_HW = {
    "player": hardware.Player(),
    "relay": None,
    "port": None,
    "song": None,
    "error": None,
}
_hw_lock = threading.Lock()


def _open_relay(port: str, baud: int):
    """复用已打开的串口；换口就关旧的。"""
    with _hw_lock:
        if _HW["relay"] is not None and _HW["port"] == port:
            return _HW["relay"]
        if _HW["relay"] is not None:
            try:
                _HW["relay"].close()
            except Exception:
                pass
            _HW["relay"] = None
        relay = hardware.Relay(port, baud)
        relay.open()
        _HW["relay"] = relay
        _HW["port"] = port
        return relay


def hw_state() -> dict:
    cfg = load_settings()
    player = _HW["player"]
    return {
        "playing": player.playing,
        "song": _HW["song"] if player.playing else None,
        "port": _HW["port"],
        "error": _HW["error"],
        "enabled": bool(cfg.get("hw_enabled")),
        "settings_port": cfg.get("serial_port"),
        "baud": cfg.get("serial_baud"),
        "ports": hardware.list_ports(),
    }


SPEED_MIN, SPEED_MAX = 0.5, 2.0


def clamp_speed(value) -> float:
    """把前端传来的速度收进 0.5–2.0，非法值当 1.0。"""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return 1.0
    if v != v:                     # NaN
        return 1.0
    return round(min(SPEED_MAX, max(SPEED_MIN, v)), 3)


def scale_steps(steps: list, speed: float) -> list:
    """按速度缩放报文里的间隔。

    只改 interval_ms（时值），flash_time_ms 是继电器脉冲宽度，跟速度无关。
    单个间隔下限 80ms：再快继电器也来不及动作，编钟余音更是糊成一片。
    """
    if abs(speed - 1.0) < 1e-6:
        return steps
    out = []
    for step in steps:
        cmds = []
        for cmd in step:
            c = dict(cmd)
            if "interval_ms" in c:
                c["interval_ms"] = max(80, int(round(c["interval_ms"] * speed)))
            cmds.append(c)
        out.append(cmds)
    return out


def hw_play(body: dict) -> dict:
    cfg = load_settings()
    name = (body.get("name") or "").strip()
    songs = store.load_songs()
    if name not in songs:
        return {"ok": False, "error": f"曲库里没有《{name}》"}
    port = (body.get("port") or cfg.get("serial_port") or "COM7").strip()
    baud = int(body.get("baud") or cfg.get("serial_baud") or 9600)
    offset = max(0, int(body.get("offset_ms") or 0))
    speed = clamp_speed(body.get("speed"))
    try:
        relay = _open_relay(port, baud)
    except Exception as exc:
        _HW["error"] = str(exc)
        return {"ok": False, "error": str(exc), "port": port}

    _HW["player"].stop()                       # 同一时刻只驱动一首
    try:
        info = _HW["player"].play(scale_steps(songs[name], speed), name,
                                  relay=relay, offset_ms=offset)
    except Exception as exc:
        _HW["error"] = str(exc)
        return {"ok": False, "error": str(exc)}
    _HW["song"] = name
    _HW["error"] = None
    return {"ok": True, "port": port, "speed": speed, **info}


def hw_stop() -> dict:
    _HW["player"].stop()
    _HW["song"] = None
    return {"ok": True, **hw_state()}


def note_wav(ch: int = 4) -> Path:
    """单个钟的"敲一下"音频（互动模式用）。同一个通道缓存一份。"""
    steps = [
        [{"channels": [int(ch)], "action": "FLASH_OFF", "flash_time_ms": 100, "interval_ms": 1200}],
        [{"channels": [], "action": "ALL_OFF"}],
    ]
    path = store.CACHE / f"note_{int(ch)}.wav"
    if not path.is_file() or path.stat().st_size < 1024:
        hardware.render_wav(steps, str(path))
    return path


def hw_test(body: dict) -> dict:
    """点一下：给指定通道发一次 FLASH_ON（默认 150ms），用来确认接线/串口通。"""
    cfg = load_settings()
    port = (body.get("port") or cfg.get("serial_port") or "COM7").strip()
    baud = int(body.get("baud") or cfg.get("serial_baud") or 9600)
    ch = int(body.get("ch") or 4)
    ms = int(body.get("ms") or 150)
    try:
        relay = _open_relay(port, baud)
        frame = hardware.frame_flash(ch, ms, True)
        relay.send_many([frame])          # FLASH_ON：闭合 ms 毫秒后硬件自己断开
        relay.send_many(hardware.frames_for({"action": "ALL_OFF"}))
    except Exception as exc:
        _HW["error"] = str(exc)
        return {"ok": False, "error": str(exc), "port": port}
    _HW["error"] = None
    return {"ok": True, "port": port, "ch": ch, "frame": frame.hex().upper()}


# ---------------------------------------------------------------- HTTP

class Handler(BaseHTTPRequestHandler):
    server_version = "bianzhong-web/0.1"

    def log_message(self, *_a):          # 终端别被访问日志刷屏
        pass

    # ---- 基础响应
    def _send(self, code: int, body: bytes, ctype: str, extra: dict | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _json(self, data, code: int = 200) -> None:
        self._send(code, json.dumps(data, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def _read_json(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if not n:
            return {}
        try:
            return json.loads(self.rfile.read(n).decode("utf-8"))
        except Exception:
            return {}

    def _file(self, path: Path) -> None:
        if not path.is_file():
            self._json({"error": "not found", "path": str(path)}, 404)
            return
        ctype = MIME.get(path.suffix.lower(), "application/octet-stream")
        data = path.read_bytes()
        rng = self.headers.get("Range")
        if rng and ctype.startswith("audio/"):
            m = re.match(r"bytes=(\d*)-(\d*)", rng)
            if m:
                total = len(data)
                a = int(m.group(1)) if m.group(1) else 0
                b = int(m.group(2)) if m.group(2) else total - 1
                a, b = max(0, a), min(total - 1, b)
                chunk = data[a:b + 1]
                self._send(206, chunk, ctype, {
                    "Accept-Ranges": "bytes",
                    "Content-Range": f"bytes {a}-{b}/{total}",
                })
                return
        self._send(200, data, ctype, {"Accept-Ranges": "bytes"})

    # ---- 路由
    def do_GET(self) -> None:                     # noqa: N802
        u = urlparse(self.path)
        q = parse_qs(u.query)
        p = u.path

        if p in ("/", "/index.html"):
            return self._file(STATIC / "index.html")
        if p.startswith("/static/"):
            rel = p[len("/static/"):].replace("\\", "/")
            target = (STATIC / rel).resolve()
            if STATIC.resolve() not in target.parents and target != STATIC.resolve():
                return self._json({"error": "bad path"}, 400)
            return self._file(target)
        if p.startswith("/assets/"):
            target = (ASSETS / p[len("/assets/"):]).resolve()
            if ASSETS.resolve() not in target.parents:
                return self._json({"error": "bad path"}, 400)
            return self._file(target)

        if p == "/api/narrative":
            return self._json(load_narrative())
        if p == "/api/settings":
            return self._json(public_settings())
        if p == "/api/state":
            return self._json(state_payload())
        if p == "/api/tmpwav":
            key = (q.get("k") or [""])[0]
            if not re.fullmatch(r"[0-9a-f]{12}", key):
                return self._json({"error": "bad key"}, 400)
            return self._file(TMPWAV / f"studio_{key}.wav")
        if p == "/api/library":
            return self._json({"library": state_payload()["library"]})
        if p == "/api/song":
            name = (q.get("name") or [""])[0]
            data = song_payload(name)
            return self._json(data or {"error": "no such song"}, 200 if data else 404)
        if p == "/api/wav":
            name = (q.get("name") or [""])[0]
            songs = store.load_songs()
            if name not in songs:
                return self._json({"error": "no such song"}, 404)
            speed = clamp_speed((q.get("speed") or ["1"])[0])
            return self._file(store.wav_of(name, scale_steps(songs[name], speed)))
        if p == "/api/note":
            try:
                ch = int((q.get("ch") or ["4"])[0])
            except ValueError:
                ch = 4
            if ch not in {1, 2, 3, 4, 5, 6, 7, 11, 12, 13, 14, 15, 16}:
                ch = 4
            return self._file(note_wav(ch))
        if p == "/api/hw/state":
            return self._json(hw_state())
        if p.startswith("/api/job/"):
            job = _jobs.get(p.rsplit("/", 1)[-1])
            if not job:
                return self._json({"error": "no such job"}, 404)
            return self._json(job)

        self._json({"error": "not found"}, 404)

    def do_POST(self) -> None:                    # noqa: N802
        u = urlparse(self.path)
        body = self._read_json()

        if u.path == "/api/convert":
            cfg = load_settings()
            song = (body.get("song") or "").strip()
            if not song:
                return self._json({"error": "空输入"}, 400)
            job = {
                "id": uuid.uuid4().hex[:12],
                "state": "running",
                "trace": [],
                "result": None,
                "error": None,
                "started": time.time(),
            }
            with _lock:
                _jobs[job["id"]] = job
                if len(_jobs) > 40:                       # 只留最近 40 个
                    for k in sorted(_jobs, key=lambda k: _jobs[k]["started"])[:-40]:
                        _jobs.pop(k, None)
            threading.Thread(
                target=run_job,
                args=(job, song, int(body.get("beat_ms") or cfg["beat_ms"]),
                      int(body.get("min_gap_ms") or cfg["min_gap_ms"]),
                      body.get("engine") or cfg["engine"]),
                daemon=True,
            ).start()
            return self._json({"job": job["id"]})

        if u.path == "/api/settings":
            return self._json(update_settings(body))

        if u.path == "/api/studio":
            return self._json(studio_payload(body.get("text") or "",
                                             body.get("name") or "",
                                             int(body.get("beat_ms") or load_settings()["beat_ms"])))

        if u.path == "/api/studio/save":
            data = studio_payload(body.get("text") or "", body.get("name") or "",
                                  int(body.get("beat_ms") or load_settings()["beat_ms"]))
            if not data.get("ok"):
                return self._json(data, 400)
            name = (body.get("name") or data.get("title") or "未命名").strip() or "未命名"
            store.save_song(name, data["steps"])
            return self._json({"ok": True, "name": name,
                               "library": state_payload()["library"]})

        if u.path == "/api/hw/play":
            return self._json(hw_play(body))
        if u.path == "/api/hw/stop":
            return self._json(hw_stop())
        if u.path == "/api/hw/test":
            return self._json(hw_test(body))

        if u.path == "/api/delete":
            name = body.get("name") or ""
            ok = store.delete_song(name)
            return self._json({"ok": ok, "library": state_payload()["library"]})

        self._json({"error": "not found"}, 404)


def serve(host: str = "127.0.0.1", port: int = 7788, open_browser: bool = False) -> None:
    apply_settings(load_settings())
    for i in range(10):
        try:
            httpd = ThreadingHTTPServer((host, port + i), Handler)
            break
        except OSError:
            continue
    else:
        raise SystemExit("端口都占用了，换一个 --port")

    url = f"http://{host}:{port if httpd.server_port == port else httpd.server_port}"
    print(f"钟灵（Web）→ {url}")
    print("按 Ctrl+C 停止")
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
    finally:
        httpd.server_close()


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(prog=None, description="钟灵 · 编钟智能体 Web 版")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=7788)
    ap.add_argument("--open", action="store_true", help="启动后自动打开浏览器")
    args = ap.parse_args(argv)
    serve(args.host, args.port, args.open)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
