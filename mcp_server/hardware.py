# -*- coding: utf-8 -*-
"""硬件层：Modbus 帧构造 + 串口播放 + 无硬件时的模拟/WAV 渲染。

协议来自用户现有 relay_command.py（保持字节级兼容）：
  slave 0xFE，CRC16-Modbus(0xA001) 小端追加
  ON       06? 否 —— 0x05 写单线圈：reg=ch-1, value=0xFF00
  OFF      0x05 写单线圈：reg=ch-1, value=0x0000
  ALL_ON   0x0F reg 0x0000 count 0x0010 data FF FF
  ALL_OFF  0x0F reg 0x0000 count 0x0010 data 00 00
  FLASH_ON 0x10 reg 3+5*(ch-1) count 0x0002 data 00 02 hi lo
  FLASH_OFF0x10 reg 3+5*(ch-1) count 0x0002 data 00 04 hi lo
  time_value = int(ms / 100)
"""
from __future__ import annotations

import threading
import time
import wave
from pathlib import Path

from bianzhong.core import MIDI_TO_CH, render_jianpu

SLAVE = 0xFE
SLOT_BASE = 3          # 每通道 5 个寄存器，从 3 开始
SLOT_SIZE = 5


# ---------------------------------------------------------------- Modbus
def crc16(data: bytes) -> bytes:
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 1:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
    return bytes([crc & 0xFF, (crc >> 8) & 0xFF])


def _frame(pdu: bytes, slave: int = SLAVE) -> bytes:
    body = bytes([slave]) + pdu
    return body + crc16(body)


def _hi_lo(value: int) -> bytes:
    value = max(0, int(value))
    return bytes([(value >> 8) & 0xFF, value & 0xFF])


def frame_coil(ch: int, on: bool, slave: int = SLAVE) -> bytes:
    return _frame(bytes([0x05, 0x00, (ch - 1) & 0xFF,
                         0xFF if on else 0x00, 0x00]), slave)


def frame_all(on: bool, slave: int = SLAVE) -> bytes:
    return _frame(bytes([0x0F, 0x00, 0x00, 0x00, 0x10, 0x02,
                         0xFF if on else 0x00, 0xFF if on else 0x00]), slave)


def frame_flash(ch: int, ms: int, on: bool, slave: int = SLAVE) -> bytes:
    reg = SLOT_BASE + SLOT_SIZE * (ch - 1)
    raw = int(ms / 100)
    return _frame(bytes([0x10, (reg >> 8) & 0xFF, reg & 0xFF, 0x00, 0x02, 0x04,
                         0x00, 0x02 if on else 0x04]) + _hi_lo(raw), slave)


def frames_for(cmd: dict, slave: int = SLAVE) -> list:
    action = str(cmd.get("action", "")).upper()
    chans = cmd.get("channels") or []
    flash = int(cmd.get("flash_time_ms") or 100)
    out = []
    if action == "ALL_ON":
        return [frame_all(True, slave)]
    if action == "ALL_OFF":
        return [frame_all(False, slave)]
    for ch in chans:
        if action == "ON":
            out.append(frame_coil(int(ch), True, slave))
        elif action == "OFF":
            out.append(frame_coil(int(ch), False, slave))
        elif action == "FLASH_ON":
            out.append(frame_flash(int(ch), flash, True, slave))
        elif action == "FLASH_OFF":
            out.append(frame_flash(int(ch), flash, False, slave))
    return out


# ---------------------------------------------------------------- 串口
def _ports_from_registry():
    r"""没有 pyserial 时，从 HKLM\HARDWARE\DEVICEMAP\SERIALCOMM 读串口名。

    这个键是 Windows 的串口映射表，插拔 USB 转串口后会实时更新，
    够用来在界面上给人做选择（拿不到描述字符串）。
    """
    try:
        import winreg
    except Exception:  # 非 Windows
        return []
    out = []
    try:
        key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                             r"HARDWARE\DEVICEMAP\SERIALCOMM")
    except OSError:
        return []
    try:
        i = 0
        while True:
            try:
                _name, value, _kind = winreg.EnumValue(key, i)
            except OSError:
                break
            out.append({"device": value, "description": "", "hwid": ""})
            i += 1
    finally:
        key.Close()
    return out


def list_ports():
    try:
        from serial.tools import list_ports as lp  # type: ignore
        return [{"device": p.device, "description": p.description,
                 "hwid": p.hwid} for p in lp.comports()]
    except Exception:
        return _ports_from_registry()


class WinSerial:
    """只用标准库的 Windows 串口写入器（没有 pyserial 时的备胎）。

    只实现我们真正用到的部分：打开、写、读回显、清缓冲、关闭。
    参数与旧上位机一致：8 数据位 / 无校验 / 1 停止位，默认 9600。
    """

    def __init__(self, port: str = "COM7", baud: int = 9600, timeout: float = 0.3):
        import ctypes
        from ctypes import wintypes

        if not port.upper().startswith("COM"):
            port = "\\\\.\\" + port          # COM10 以上必须走 \\.\ 前缀
        else:
            port = "\\\\.\\" + port

        self._ct = ctypes
        self._w = wintypes
        self._k32 = ctypes.WinDLL("kernel32", use_last_error=True)

        class DCB(ctypes.Structure):
            _fields_ = [
                ("DCBlength", wintypes.DWORD),
                ("BaudRate", wintypes.DWORD),
                ("fFlags", wintypes.DWORD),
                ("wReserved", wintypes.WORD),
                ("XonLim", wintypes.WORD),
                ("XoffLim", wintypes.WORD),
                ("ByteSize", wintypes.BYTE),
                ("Parity", wintypes.BYTE),
                ("StopBits", wintypes.BYTE),
                ("XonChar", ctypes.c_char),
                ("XoffChar", ctypes.c_char),
                ("ErrorChar", ctypes.c_char),
                ("EofChar", ctypes.c_char),
                ("EvtChar", ctypes.c_char),
                ("wReserved1", wintypes.WORD),
            ]

        self._k32.CreateFileW.restype = wintypes.HANDLE
        self._k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD,
                                          wintypes.DWORD, wintypes.LPVOID,
                                          wintypes.DWORD, wintypes.DWORD,
                                          wintypes.HANDLE]
        # 64 位下句柄必须声明成 HANDLE，否则会被截成 32 位 → 直接崩掉进程
        self._k32.SetCommState.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
        self._k32.SetCommState.restype = wintypes.BOOL
        self._k32.SetCommTimeouts.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
        self._k32.SetCommTimeouts.restype = wintypes.BOOL
        self._k32.PurgeComm.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        self._k32.PurgeComm.restype = wintypes.BOOL
        self._k32.WriteFile.argtypes = [wintypes.HANDLE, wintypes.LPCVOID,
                                        wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
                                        wintypes.LPVOID]
        self._k32.WriteFile.restype = wintypes.BOOL
        self._k32.ReadFile.argtypes = [wintypes.HANDLE, wintypes.LPVOID,
                                       wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
                                       wintypes.LPVOID]
        self._k32.ReadFile.restype = wintypes.BOOL
        self._k32.CloseHandle.argtypes = [wintypes.HANDLE]
        self._k32.CloseHandle.restype = wintypes.BOOL
        GENERIC_READ, GENERIC_WRITE = 0x80000000, 0x40000000
        OPEN_EXISTING = 3
        handle = self._k32.CreateFileW(port, GENERIC_READ | GENERIC_WRITE,
                                       0, None, OPEN_EXISTING, 0, None)
        if handle in (None, wintypes.HANDLE(-1).value):
            err = ctypes.get_last_error()
            raise OSError(err, f"打不开串口 {port}（错误码 {err}，检查是否被占用/插好）")
        self._h = handle
        self.port, self.baud = port, baud

        dcb = DCB()
        dcb.DCBlength = ctypes.sizeof(DCB)
        dcb.BaudRate = baud
        # fBinary=1；DTR/RTS 都使能（多数 USB 转串口模块需要，否则不上电）
        dcb.fFlags = 0x0001 | (1 << 4) | (1 << 12)
        dcb.ByteSize, dcb.Parity, dcb.StopBits = 8, 0, 0      # 8N1
        if not self._k32.SetCommState(handle, ctypes.byref(dcb)):
            err = ctypes.get_last_error()
            self.close()
            raise OSError(err, f"设置串口参数失败（错误码 {err}）")

        class COMMTIMEOUTS(ctypes.Structure):
            _fields_ = [(n, wintypes.DWORD) for n in
                        ("ReadIntervalTimeout", "ReadTotalTimeoutMultiplier",
                         "ReadTotalTimeoutConstant", "WriteTotalTimeoutMultiplier",
                         "WriteTotalTimeoutConstant")]
        to = COMMTIMEOUTS()
        to.ReadIntervalTimeout = 50
        to.ReadTotalTimeoutConstant = int(timeout * 1000)
        to.WriteTotalTimeoutConstant = 1000
        self._k32.SetCommTimeouts(handle, ctypes.byref(to))

    def reset_buffers(self) -> None:
        self._k32.PurgeComm(self._h, 0x0001 | 0x0002 | 0x0004 | 0x0008)

    def write(self, data: bytes) -> int:
        buf = self._ct.create_string_buffer(bytes(data), len(data))
        written = self._w.DWORD(0)
        ok = self._k32.WriteFile(self._h, buf, len(data),
                                 self._ct.byref(written), None)
        if not ok:
            err = self._ct.get_last_error()
            raise OSError(err, f"串口写失败（错误码 {err}）")
        return int(written.value)

    def read_all(self) -> bytes:
        out = bytearray()
        while True:
            buf = self._ct.create_string_buffer(256)
            got = self._w.DWORD(0)
            ok = self._k32.ReadFile(self._h, buf, 256,
                                    self._ct.byref(got), None)
            if not ok or got.value == 0:
                break
            out += buf.raw[:got.value]
        return bytes(out)

    def close(self) -> None:
        if getattr(self, "_h", None):
            self._k32.CloseHandle(self._h)
            self._h = None


class Relay:
    """串口继电器：优先 pyserial，没有就用内置的 WinSerial。"""


    def __init__(self, port: str = "COM7", baud: int = 9600,
                 slave: int = SLAVE, timeout: float = 0.3):
        self.port, self.baud, self.slave, self.timeout = port, baud, slave, timeout
        self._ser = None

    @property
    def connected(self) -> bool:
        return self._ser is not None

    def open(self):
        """打开串口：装了 pyserial 就用它，否则用内置 WinSerial。"""
        try:
            import serial  # type: ignore
        except Exception:
            self._ser = WinSerial(self.port, self.baud, timeout=self.timeout)
            return self
        self._ser = serial.Serial(self.port, self.baud, timeout=self.timeout)
        return self

    def send(self, data: bytes):
        if self._ser is None:
            raise RuntimeError("串口未打开")
        self._ser.write(data)

    def send_many(self, frames):
        for f in frames:
            self.send(f)

    def close(self):
        if self._ser is not None:
            try:
                self._ser.close()
            finally:
                self._ser = None


# ---------------------------------------------------------------- 播放器
def _is_only_all_off(step) -> bool:
    cmds = [c for c in step if c.get("channels")]
    return not cmds and all(c.get("action") == "ALL_OFF" for c in step)


def schedule(steps):
    """把 songs.json 的 step 列表展开成 (时刻ms, cmd)。

    末尾连续的 ALL_OFF 不算"一敲"：播放器收尾本来就会补一次 ALL_OFF，
    这里把它们去掉，免得同一时刻连发两遍导致计数虚高。
    """
    steps = list(steps)
    # 末尾连续多个 ALL_OFF 合并成一个（保留一个，便于收尾；重复发没意义）
    while len(steps) >= 2 and _is_only_all_off(steps[-1]) and _is_only_all_off(steps[-2]):
        steps.pop()

    out, t = [], 0
    for step in steps:
        cmds = [c for c in step if c.get("channels")]
        for c in cmds:
            out.append((t, c))
        if not cmds:
            for c in step:
                out.append((t, c))
        t += int(max((c.get("interval_ms") or 0) for c in cmds) if cmds else 0)
    return out


class Player:
    def __init__(self):
        self._stop = threading.Event()
        self._thread = None
        self.current = None
        self.error = None

    @property
    def playing(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def play(self, steps, name: str, relay: Relay | None = None,
             speed: float = 1.0, offset_ms: int = 0) -> dict:
        if self.playing:
            raise RuntimeError("正在播放，先 stop()")
        if relay is not None and not relay.connected:
            relay = None
        plan = schedule(steps)
        # offset_ms：从整首的某个时刻开始驱动（音频已经在播时用来对齐）
        base = max(0, int(offset_ms))
        plan = [(at - base, cmd) for at, cmd in plan if at >= base]
        self._stop.clear()
        self.current = name
        self.error = None

        def worker():
            start = time.perf_counter()
            try:
                for at, cmd in plan:
                    if self._stop.is_set():
                        break
                    delay = at / 1000.0 / max(speed, 0.01) - (time.perf_counter() - start)
                    if delay > 0 and self._stop.wait(delay):
                        break
                    if relay is not None:
                        relay.send_many(frames_for(cmd))
            except Exception as exc:  # pragma: no cover
                self.error = str(exc)
            finally:
                already_off = bool(plan) and plan[-1][1].get("action") == "ALL_OFF"
                if relay is not None and not already_off:
                    try:
                        relay.send_many(frames_for({"action": "ALL_OFF"}))
                    except Exception:
                        pass
                self.current = None

        self._thread = threading.Thread(target=worker, daemon=True)
        self._thread.start()
        hits = sum(1 for _at, cmd in plan if cmd.get("channels"))
        return {"playing": True, "song": name, "hits": hits,
                "events": len(plan), "hardware": relay is not None}

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=1.5)
        self._thread = None
        self.current = None

    def wait(self, timeout: float | None = None):
        if self._thread is not None:
            self._thread.join(timeout=timeout)


# ---------------------------------------------------------------- 模拟 / WAV
def simulate(steps, limit: int | None = None):
    """返回 (文字时间线, 事件列表)；不接触任何硬件。"""
    lines, events = [], []
    for at, cmd in schedule(steps):
        chans = [int(c) for c in (cmd.get("channels") or [])]
        names = [_name_of(int(ch)) for ch in chans]
        action = cmd.get("action", "?")
        if not chans:
            text = f"{at:6d}ms  {action}"
        else:
            text = f"{at:6d}ms  {action:<9} ch{chans} {names}"
        events.append({"at": at, "action": action, "channels": chans, "text": text})
        lines.append(text)
    if limit:
        lines = lines[:limit]
    return lines, events


def _name_of(ch: int) -> str:
    for midi, c in MIDI_TO_CH.items():
        if c == ch:
            return render_jianpu(midi)
    return "?"


def render_wav(steps, path, sr: int = 22050, ring: float = 2.4,
               decay: float = 3.2, gain: float = 0.34) -> str:
    """把报文渲染成可试听的 WAV（钟声＝几个非谐分音 + 指数衰减）。"""
    import math
    import array

    plan = schedule(steps)
    total = (plan[-1][0] if plan else 0) / 1000.0 + ring + 0.6
    n = int(total * sr)
    buf = array.array("f", [0.0]) * n

    def add(at_ms, midi, amp):
        f0 = 440.0 * 2 ** ((midi - 69) / 12)
        start = int(at_ms / 1000.0 * sr)
        if start >= n:
            return
        dur = min(int(ring * sr), n - start)
        partials = [(1.0, 1.0), (2.0, 0.5), (2.76, 0.28), (5.4, 0.14), (8.93, 0.07)]
        for k in range(dur):
            t = k / sr
            env = math.exp(-decay * t) * (1 - math.exp(-400 * t))
            s = 0.0
            for mul, w in partials:
                s += w * math.sin(2 * math.pi * f0 * mul * t)
            buf[start + k] += amp * env * s * 0.3

    for at, cmd in plan:
        if cmd.get("action") not in ("FLASH_OFF", "ON", "FLASH_ON"):
            continue
        for ch in cmd.get("channels") or []:
            midi = next((m for m, c in MIDI_TO_CH.items() if c == int(ch)), None)
            if midi is not None:
                add(at, midi, gain)

    peak = max((abs(x) for x in buf), default=0.0) or 1.0
    scale = 0.89 / peak
    pcm = array.array("h", [int(max(-1.0, min(1.0, x * scale)) * 32767) for x in buf])
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())
    return str(path)
