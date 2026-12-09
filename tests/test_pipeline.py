# -*- coding: utf-8 -*-
"""端到端验收（纯标准库 unittest，不需要 pytest）：

    cd bianzhong-agent
    python -m unittest discover -s tests -v
"""
from __future__ import annotations

import contextlib
import json
import os
import shutil
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bianzhong import protocol  # noqa: E402
from bianzhong.core import MIDI_TO_CH, arrange  # noqa: E402
from bianzhong.graph import run  # noqa: E402
from bianzhong.rag import get_kb  # noqa: E402
from bianzhong.score import parse_jianpu  # noqa: E402
from mcp_server import hardware, server  # noqa: E402

# 逐字节对拍的基准：samples/demo_songs.json 是一份真实硬件曲库快照（《歌唱祖国》）。
# 想换自己的曲库：BIANZHONG_DEMO_SONGS=/path/to/songs.json
USER_SONGS = Path(os.environ.get("BIANZHONG_DEMO_SONGS") or ROOT / "samples" / "demo_songs.json")


_counter = iter(range(1, 10000))


@contextlib.contextmanager
def _tmp():
    """测试用临时目录。

    不用 tempfile.mkdtemp：它会以 0o700 建目录并收紧 ACL，
    在受限沙箱里后续写入会被拒绝。这里用普通 mkdir（继承权限）。
    """
    d = ROOT / f"_tmp_{os.getpid()}_{next(_counter)}"
    d.mkdir(parents=True, exist_ok=True)
    try:
        yield str(d)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def _corpus(name: str) -> dict:
    data = json.loads((ROOT / "corpus" / "scores.json").read_text(encoding="utf-8"))
    return data[name]


class TestCore(unittest.TestCase):
    def test_small_star_is_playable(self):
        score = parse_jianpu("1 1 5 5 | 6 6 5- | 4 4 3 3 | 2 2 1-")
        arr = arrange(score.notes)
        self.assertTrue(arr.playable, arr.warnings)
        self.assertEqual(arr.transpose, 0)
        self.assertEqual(arr.score, 0.0)

    def test_out_of_range_folds_back(self):
        score = parse_jianpu("1'' 2'' 3''")
        arr = arrange(score.notes)
        self.assertTrue(arr.playable)
        self.assertTrue(all(n.midi in MIDI_TO_CH for n in arr.notes))

    def test_semitone_snaps(self):
        # 4-5 之间是 #4，没有钟，应吸附到相邻自然音
        arr = arrange(parse_jianpu("4 5").notes)
        self.assertTrue(arr.playable)


class TestScore(unittest.TestCase):
    def test_corpus_parses_clean(self):
        for name in ("歌唱祖国", "小星星", "两只老虎"):
            score = parse_jianpu(_corpus(name)["jianpu"], title=name)
            skipped = [w for w in score.warnings if "跳过" in w]
            self.assertFalse(skipped, f"{name}: {skipped}")
            self.assertGreater(len(score.notes), 10, name)

    def test_gechang_beats(self):
        score = parse_jianpu(_corpus("歌唱祖国")["jianpu"], title="歌唱祖国")
        self.assertEqual(len(score.notes), 41)
        self.assertAlmostEqual(score.total_beats, 60.0)

    def test_high_octave_suffix(self):
        score = parse_jianpu("1' 2' 3'")
        self.assertEqual(len(score.notes), 3)
        self.assertTrue(all(n.midi > 71 for n in score.notes))


class TestPolyphony(unittest.TestCase):
    """复音：channels 数组里放多个通道 = 多口钟同时敲。"""

    def test_chord_token_parses(self):
        score = parse_jianpu("1+5:2 3 | 4 4 4 4")
        self.assertEqual(len(score.notes), 7)                 # 1+5 两音 + 3 + 4×4
        first, second, third = score.notes[0], score.notes[1], score.notes[2]
        self.assertEqual((first.onset, second.onset), (0.0, 0.0))  # 同一拍
        self.assertEqual(first.dur, 2.0)
        self.assertEqual(third.onset, 2.0)                    # 和音只推进一次时值
        self.assertAlmostEqual(score.total_beats, 7.0)

    def test_chord_becomes_one_step(self):
        score = parse_jianpu("1+5:1 2:1 3:1 1:1 | 1+5:1 2:1 3:1 1:1")
        arr = arrange(score.notes)
        steps = protocol.to_steps(arr.notes, beat_ms=500)
        chord = steps[0][0]
        self.assertEqual(len(steps[0]), 1)                    # 一次 step
        self.assertEqual(len(chord["channels"]), 2)            # 两个通道
        self.assertEqual(chord["channels"], sorted(chord["channels"]))
        self.assertEqual(len(steps), 8 + 3)                   # 8 个 onset + 3 ALL_OFF

    def test_no_polyphony_still_single(self):
        arr = arrange(parse_jianpu("1 2 3 4 | 5 6 7 1'").notes)
        steps = protocol.to_steps(arr.notes, beat_ms=500)
        self.assertTrue(all(len(s[0]["channels"]) <= 1 for s in steps))


class TestAcceptance(unittest.TestCase):
    """《歌唱祖国》在 1 拍=500ms 下必须与用户手写 songs.json 逐字节一致。"""

    @unittest.skipUnless(USER_SONGS.exists(), "用户 songs.json 不在本机")
    def test_matches_user_demo(self):
        user = json.loads(USER_SONGS.read_text(encoding="utf-8"))["歌唱祖国Auto"]
        with _tmp() as tmp:
            state = run("歌唱祖国", out_dir=tmp, beat_ms=500, min_gap_ms=0)
            self.assertFalse(state.get("errors"), state.get("errors"))
            mine = state["steps"]
        self.assertEqual(len(mine), len(user), "指令组数不同")
        for i, (a, b) in enumerate(zip(mine, user), 1):
            self.assertEqual(a, b, f"第 {i} 组不一致")

    def test_all_corpus_emit_valid(self):
        for name in ("小星星", "两只老虎"):
            with _tmp() as tmp:
                state = run(name, out_dir=tmp, beat_ms=800)
                self.assertFalse(state.get("errors"), (name, state.get("errors")))
                self.assertEqual(protocol.validate_steps(state["steps"]), [])
                self.assertEqual(state["steps"][-1][0]["action"], "ALL_OFF")


class TestRag(unittest.TestCase):
    def test_retrieves_ring_constraint(self):
        hits = get_kb().search("为什么编钟不能弹快", k=3)
        self.assertTrue(hits)
        blob = hits[0].title + hits[0].text
        self.assertTrue("慢速" in blob or "余音" in blob, blob[:80])

    def test_song_by_alias(self):
        hits = get_kb().search("一闪一闪亮晶晶", kind="score", k=3)
        self.assertTrue(hits and hits[0].score >= 0.8)
        self.assertEqual(hits[0].title, "小星星")


class TestProtocolAndHardware(unittest.TestCase):
    def test_crc16(self):
        self.assertEqual(len(hardware.crc16(b"\xfe\x05\x00\x03\xff\x00")), 2)

    def test_frames(self):
        self.assertEqual(len(hardware.frame_coil(4, True)), 8)
        self.assertEqual(len(hardware.frame_all(False)), 11)
        self.assertEqual(len(hardware.frame_flash(7, 100, False)), 13)
        f = hardware.frame_flash(7, 750, True)
        self.assertEqual(f[-2:], hardware.crc16(f[:-2]))

    def test_schedule_timeline(self):
        steps = [[{"channels": [4], "action": "FLASH_OFF",
                   "flash_time_ms": 100, "interval_ms": 500}],
                 [{"channels": [11], "action": "FLASH_OFF",
                   "flash_time_ms": 100, "interval_ms": 0}],
                 [{"channels": [], "action": "ALL_OFF"}]]
        plan = hardware.schedule(steps)
        self.assertEqual([t for t, _ in plan], [0, 500, 500])

    def test_wav_renders(self):
        with _tmp() as tmp:
            path = hardware.render_wav(
                [[{"channels": [4], "action": "FLASH_OFF",
                   "flash_time_ms": 100, "interval_ms": 600}],
                 [{"channels": [11], "action": "FLASH_OFF",
                   "flash_time_ms": 100, "interval_ms": 0}],
                 [{"channels": [], "action": "ALL_OFF"}]],
                Path(tmp) / "a.wav")
            self.assertGreater(Path(path).stat().st_size, 10000)


class TestMcp(unittest.TestCase):
    def test_tools_list(self):
        resp = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        names = [t["name"] for t in resp["result"]["tools"]]
        for need in ("convert", "play", "stop", "list_songs"):
            self.assertIn(need, names)

    def test_convert_then_play_dry_run(self):
        with _tmp() as tmp:
            resp = server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                                  "params": {"name": "convert",
                                             "arguments": {"song": "小星星",
                                                           "beat_ms": 800,
                                                           "out_dir": tmp}}})
            payload = json.loads(resp["result"]["content"][0]["text"])
            self.assertTrue(payload["ok"], payload)
            self.assertGreater(payload["hits"], 5)
            server.STATE["library"] = payload["out_path"]
            play = server.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                                  "params": {"name": "play",
                                             "arguments": {"name": "小星星",
                                                           "dry_run": True,
                                                           "preview": 3}}})
            info = json.loads(play["result"]["content"][0]["text"])
            self.assertTrue(info["dry_run"])
            self.assertEqual(len(info["preview"]), 3)
            server.PLAYER.stop()

    def test_initialize(self):
        resp = server.handle({"jsonrpc": "2.0", "id": 0, "method": "initialize"})
        self.assertIn("protocolVersion", resp["result"])
        self.assertEqual(resp["result"]["serverInfo"]["name"], "bianzhong")



class TestHardwarePlayback(unittest.TestCase):
    """播放链路：报文 → 串口帧 → 时刻，全部不碰真硬件。"""

    def test_schedule_merges_repeated_all_off(self):
        """末尾多个 ALL_OFF 合并成一个：重复发没有意义。"""
        steps = [
            [{"channels": [4], "action": "FLASH_OFF", "flash_time_ms": 100, "interval_ms": 200}],
            [{"channels": [11], "action": "FLASH_OFF", "flash_time_ms": 100, "interval_ms": 300}],
            [{"channels": [], "action": "ALL_OFF"}],
            [{"channels": [], "action": "ALL_OFF"}],
        ]
        plan = hardware.schedule(steps)
        self.assertEqual([at for at, _ in plan], [0, 200, 500])

    def test_player_offset_skips_past_events(self):
        steps = [[{"channels": [ch], "action": "FLASH_OFF",
                   "flash_time_ms": 100, "interval_ms": 200}] for ch in (4, 11, 5, 6)]
        sent = []

        class Fake:
            connected = True

            def send_many(self, frames):
                sent.append(b"".join(frames))

        player = hardware.Player()
        player.play(steps, "t", relay=Fake(), offset_ms=400)
        player.wait(3.0)
        # 400ms 起播：只剩第 3、4 次敲击；收尾的 ALL_OFF 由播放器补发
        self.assertEqual(len(sent), 3)

    def test_frames_match_legacy_pc(self):
        """与 F:\\bianzhong\\...\\com7_test.py 里写死的开关帧逐字节一致。"""
        self.assertEqual(hardware.frame_coil(1, True).hex().upper(), "FE050000FF009835")
        self.assertEqual(hardware.frame_coil(1, False).hex().upper(), "FE0500000000D9C5")



if __name__ == "__main__":
    unittest.main()

class TestLengthGuard(unittest.TestCase):
    """短旋律要自动循环到 30 秒左右，并且如实给警告。"""

    def test_short_melody_is_repeated(self):
        from bianzhong.nodes import arrange_node
        from bianzhong.score import parse_jianpu

        score = parse_jianpu("1 1 5 5 6 6 5-", title="短")
        state = {"score": score, "beat_ms": 800, "title": "短"}
        out = arrange_node(state)
        steps = out["steps"]
        total_ms = sum(c.get("interval_ms", 0) for st in steps for c in st)
        self.assertGreater(total_ms, 20000, msg=f"只有 {total_ms}ms")
        self.assertTrue(any("循环" in w for w in out["arranged"].warnings))

    def test_bar_mismatch_is_warning_not_error(self):
        from bianzhong.nodes import parse

        # 故意写成 3 拍一小节
        state = {"score_text": "1 2 3 | 4 5 6 | 1 2 3 |", "title": "散拍"}
        out = parse(state)
        self.assertEqual(out["errors"], [])

