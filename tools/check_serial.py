"""对着旧上位机（F:\\bianzhong\\...\\relay_command.py、com7_test.py）核对串口帧与播放时序。

旧上位机里写死的几个帧就是"金标准"，这里逐字节比对：
    ON  ch1  → FE 05 00 00 FF 00 98 35
    OFF ch1  → FE 05 00 00 00 00 D9 C5
    FLASH   → 见 relay_data.py 里的注释值
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mcp_server import hardware  # noqa: E402

OK, BAD = "[ok]", "[!!]"
fails = []


def check(name, got, want):
    g = got.hex().upper() if isinstance(got, (bytes, bytearray)) else str(got)
    w = want.hex().upper() if isinstance(want, (bytes, bytearray)) else str(want)
    if g == w:
        print(f"{OK} {name}: {g}")
    else:
        fails.append(name)
        print(f"{BAD} {name}: got {g} want {w}")


def main() -> int:
    print("── 帧格式（与旧上位机逐字节比对）")
    check("ON  ch1", hardware.frame_coil(1, True), bytes.fromhex("FE050000FF009835"))
    check("OFF ch1", hardware.frame_coil(1, False), bytes.fromhex("FE0500000000D9C5"))
    check("FLASH_ON  ch1 100ms",
          hardware.frame_flash(1, 100, True),
          bytes.fromhex("FE10000300020400020001E0AD"))
    print("   （最后一条按 relay_command 的规则手算，下面单独打印给人核对）")

    for ch in (1, 4, 11, 16):
        f_on = hardware.frame_flash(ch, 100, True)
        reg = 3 + 5 * (ch - 1)
        print(f"   FLASH_ON  ch{ch:<2} reg=0x{reg:04X}  {f_on.hex().upper()}")

    print("\n── 播放时序（假串口，只记录不真发）")

    class FakeRelay:
        connected = True

        def __init__(self):
            self.log = []

        def send_many(self, frames):
            self.log.append((time.perf_counter(), b"".join(frames)))

        def send(self, data):
            self.log.append((time.perf_counter(), data))

    steps = [
        [{"channels": [4], "action": "FLASH_OFF", "flash_time_ms": 100, "interval_ms": 200}],
        [{"channels": [4], "action": "FLASH_OFF", "flash_time_ms": 100, "interval_ms": 200}],
        [{"channels": [11], "action": "FLASH_OFF", "flash_time_ms": 100, "interval_ms": 400}],
        [{"channels": [], "action": "ALL_OFF"}],
    ]
    relay = FakeRelay()
    player = hardware.Player()
    info = player.play(steps, "t", relay=relay, speed=1.0)
    player.wait(3.0)
    log = relay.log
    print(f"   {info['hits']} 次敲击 / {info['events']} 帧，实发 {len(log)} 帧组")
    if len(log) != info["events"]:
        fails.append("帧数")
        print(f"{BAD} 帧数不符：期望 {info['events']}，实际 {len(log)}")
    if log and log[-1][1][1:2] != b"\x0f":
        fails.append("收尾")
        print(f"{BAD} 最后一帧不是 ALL_OFF")

    if log:
        t0 = log[0][0]
        gaps = [round((t - t0) * 1000) for t, _ in log]
        print(f"   相对时刻(ms): {gaps}")
        want = [0, 200, 400]
        got = gaps[:3]
        if all(abs(a - b) <= 40 for a, b in zip(got, want)):
            print(f"{OK} 三次敲击的时刻与 interval_ms 一致（±40ms）")
        else:
            fails.append("时序")
            print(f"{BAD} 时刻偏差过大：{got} vs {want}")

    print("\n── 端口枚举 / 打开")
    ports = hardware.list_ports()
    print(f"   检测到 {len(ports)} 个串口: " +
          (", ".join(p["device"] for p in ports) if ports else "（无）"))
    try:
        hardware.Relay("COM7").open()
        print(f"{OK} COM7 打开成功")
    except Exception as exc:
        print(f"   打不开 COM7（正常，本机没接硬件）：{type(exc).__name__}: {exc}")

    if fails:
        print("\n失败：" + "、".join(fails))
        return 1
    print("\n全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
