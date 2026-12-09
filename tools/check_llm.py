# -*- coding: utf-8 -*-
"""一次性探针：确认 key + 网络能真正打到 DeepSeek。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # 让 tools/ 里也能 import bianzhong

from bianzhong import llm

print("provider:", llm.describe(), "available:", llm.available())
try:
    out = llm.chat([{"role": "user", "content": "只回复两个字：可以"}], max_tokens=8, timeout=25)
    print("往返成功，回复:", out.strip()[:60])
except Exception as exc:
    print("调用失败:", type(exc).__name__, exc)
