# -*- coding: utf-8 -*-
"""探针：能不能用 DSH 自己保存的账号 token 调官方 Messages 端点。

背景：DSH 的 `deepseek-account` 路由不走 sk- API key，而是把一条账号会话 token
放在 `%USERPROFILE%\\.dsh\\.credentials.yaml` 里，请求时以 `x-dsh-auth-token` 头发出。
本脚本只做一次最小往返，用来判断这条路能不能给 bianzhong 复用。

用法：
    python tools/probe_harness_token.py
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

CRED = Path(os.path.expanduser("~")) / ".dsh" / ".credentials.yaml"


def read_account_token() -> str | None:
    """从 .credentials.yaml 里抠出 deepseek-account-platform/default 的 token。

    只解析本文件实际用到的那一小撮 YAML 结构（records -> 名字 -> payload.token），
    不引入 PyYAML 依赖。
    """
    if not CRED.exists():
        return None
    lines = CRED.read_text(encoding="utf-8", errors="replace").splitlines()
    in_target = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("deepseek-account-platform/default"):
            in_target = True
            continue
        if in_target:
            # 下一层记录的键以两个空格缩进且顶格冒号结束；遇到就说明越界了
            if stripped and not line.startswith("    ") and stripped.endswith(":"):
                break
            if stripped.startswith("token:"):
                token = stripped.split("token:", 1)[1].strip().strip('"\'')
                return token or None
    return None


def call(url: str, token: str, extra: dict | None = None) -> tuple[int, str]:
    body = {
        "model": "deepseek-flash",
        "max_tokens": 32,
        "messages": [{"role": "user", "content": "只回复两个字：收到"}],
    }
    headers = {
        "content-type": "application/json",
        "accept": "application/json",
        "user-agent": "bianzhong-probe/0.1",
        "x-dsh-auth-token": token,
    }
    if extra:
        headers.update(extra)
    req = urllib.request.Request(
        url, data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers=headers, method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except Exception as e:  # 网络层问题
        return 0, f"{type(e).__name__}: {e}"


def main() -> int:
    token = read_account_token()
    if not token:
        print("没找到账号 token，先确认 %s 存在且已登录" % CRED)
        return 2
    print(f"token: {len(token)} 字符，前 4 = {token[:4]}…，后 4 = …{token[-4:]}")
    print(f"凭证文件: {CRED}")

    url = "https://api.deepseek.com/anthropic/v1/messages"
    for label, extra in [
        ("裸奔（只带 x-dsh-auth-token）", None),
        ("+ anthropic-version", {"anthropic-version": "2023-06-01"}),
    ]:
        code, text = call(url, token, extra)
        print(f"\n[{label}] HTTP {code}")
        print(text[:600])
        if code == 200:
            return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
