# -*- coding: utf-8 -*-
"""LLM 接入层：只依赖标准库（urllib），任何 OpenAI 兼容端点都能用。

三条可用路线，按下面的顺序自动探测（也可以显式指定）：

    1. deepseek  官方 sk- API key（OpenAI 兼容 /chat/completions）
    2. openai    任意 OpenAI 兼容服务（含中转）
    3. harness   借用本机 DSH 桌面版已登录的账号凭证 —— 不需要任何 sk- key

环境变量：
    BIANZHONG_LLM       deepseek | openai | harness | offline（默认自动探测）
    DEEPSEEK_API_KEY    DeepSeek 官方 key（国产模型，比赛叙事一条线）
    DEEPSEEK_BASE_URL   默认 https://api.deepseek.com/v1
    DEEPSEEK_MODEL      默认 deepseek-chat
    OPENAI_API_KEY / OPENAI_BASE_URL / OPENAI_MODEL   任意 OpenAI 兼容服务
    BIANZHONG_HARNESS_CREDS  可选，改 DSH 凭证文件位置（默认 ~/.dsh/.credentials.yaml）
    BIANZHONG_HARNESS_MODEL  可选，默认 deepseek-flash

harness 路线说明（重要）：DSH 的 `deepseek-account` 路由不发 sk- key，而是把一条
账号会话 token 明文存在凭证文件里，请求时用 `x-dsh-auth-token` 头打到官方
Anthropic Messages 端点 `https://api.deepseek.com/anthropic/v1/messages`。
所以这条路线不是 OpenAI 兼容协议，报文体和鉴权头都不同（见 _chat_messages）。

三条路线都没配时 available() 返回 False，上层自动退到本地谱库（RAG），
所以整条流水线在断网机器上也能跑通、能演示。
"""
from __future__ import annotations

import json
import os
import time
import re
import urllib.error
import urllib.request
from pathlib import Path


def load_dotenv() -> None:
    """把仓库根目录 / 当前目录的 .env 读进 os.environ（已有的变量不覆盖）。

    没有 python-dotenv 也能用：只认 `KEY=值` 和 `# 注释` 两种行，够用了。
    这样「复制 .env.example 为 .env 填 key」和「系统环境变量」两条路都通。
    """
    for root in (Path(__file__).resolve().parents[1], Path.cwd()):
        p = root / ".env"
        if not p.is_file():
            continue
        try:
            text = p.read_text(encoding="utf-8-sig")
        except OSError:
            continue
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key, val = key.strip(), val.strip().strip('"').strip("'")
            if key and val and key not in os.environ:
                os.environ[key] = val


load_dotenv()


class LLMError(RuntimeError):
    pass


# DSH 桌面版存放凭据的默认位置。里面是明文 YAML，结构大致是：
#   records:
#     deepseek-account-platform/default:
#       kind: grant
#       payload:
#         version: 1
#         token: <64 字符>
#         issuer: https://api.deepseek.com
# 我们只抠 token 这一个字段，不解析整份 YAML（免得为了一个字段引入 PyYAML）。
def _harness_creds_file() -> Path:
    override = os.getenv("BIANZHONG_HARNESS_CREDS", "").strip()
    if override:
        return Path(override).expanduser()
    return Path.home() / ".dsh" / ".credentials.yaml"


def harness_token() -> str:
    """读出 DSH 账号 token；没登录 / 文件不在就返回空串。"""
    p = _harness_creds_file()
    if not p.is_file():
        return ""
    try:
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    inside = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("deepseek-account-platform/default"):
            inside = True
            continue
        if not inside:
            continue
        # 走到下一个顶层记录（如 deepseek-account-platform/device）就收工
        if stripped and not line.startswith("    ") and stripped.endswith(":"):
            break
        if stripped.startswith("token:"):
            token = stripped.split("token:", 1)[1].strip().strip('"').strip("'")
            return token
    return ""


def _cfg():
    provider = os.getenv("BIANZHONG_LLM", "").strip().lower()
    if not provider:
        # 自动探测顺序：官方 key > 通用 OpenAI 兼容 > 本机 DSH 账号 > 离线。
        # 把 harness 放最后，是因为它借用的是别人（DSH）的登录态，能用但优先级最低。
        if os.getenv("DEEPSEEK_API_KEY"):
            provider = "deepseek"
        elif os.getenv("OPENAI_API_KEY"):
            provider = "openai"
        elif harness_token():
            provider = "harness"
        else:
            provider = "offline"
    if provider == "deepseek":
        return dict(provider=provider,
                    base=os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1").rstrip("/"),
                    key=os.getenv("DEEPSEEK_API_KEY", ""),
                    model=os.getenv("DEEPSEEK_MODEL", "deepseek-chat"))
    if provider == "openai":
        return dict(provider=provider,
                    base=os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/"),
                    key=os.getenv("OPENAI_API_KEY", ""),
                    model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"))
    if provider == "harness":
        return dict(provider=provider,
                    base="https://api.deepseek.com/anthropic",
                    key=harness_token(),
                    model=os.getenv("BIANZHONG_HARNESS_MODEL", "deepseek-flash"))
    return dict(provider="offline", base="", key="", model="")


def available() -> bool:
    c = _cfg()
    return c["provider"] != "offline" and bool(c["key"])


def describe() -> str:
    c = _cfg()
    return f"{c['provider']}:{c['model']}" if c["provider"] != "offline" else "offline(本地谱库)"


def _urlopen_retry(req, timeout: int, attempts: int = 3) -> bytes:
    """带退避重试的 urlopen。

    推理型模型一次请求要几十秒，中途被网关掐断（10054）很常见，
    这种是瞬断、重试一次通常就过；HTTPError 是服务端明确拒绝，不重试。
    """
    last: Exception | None = None
    for i in range(attempts):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError:
            raise
        except Exception as e:                     # URLError / 超时 / 连接重置
            last = e
            if i < attempts - 1:
                time.sleep(1.2 * (i + 1))
    raise last if last else RuntimeError("请求失败")


def chat(messages, temperature: float = 0.2, max_tokens: int = 1500, timeout: int = 90) -> str:
    """最简 chat completion。失败抛 LLMError，上层据此决定是否回退。"""
    c = _cfg()
    if c["provider"] == "offline":
        raise LLMError("未配置 LLM（设置 DEEPSEEK_API_KEY，或登录 DSH 桌面版走 harness 路线）")
    if not c["key"]:
        raise LLMError(f"{c['provider']} 缺少凭据")
    if c["provider"] == "harness":
        return _chat_messages(c, messages, temperature, max_tokens, timeout)
    # 推理型模型（deepseek-flash 等）会把输出额度全花在 reasoning_content 上，
    # 正文字段为空、finish_reason=length。遇到这种就把额度放大再试一次。
    last_note = ""
    for budget in (max_tokens, min(8192, max(2048, max_tokens * 4))):
        body = json.dumps({
            "model": c["model"],
            "messages": messages,
            "temperature": temperature,
            "max_tokens": budget,
            "stream": False,
        }).encode("utf-8")
        req = urllib.request.Request(
            c["base"] + "/chat/completions", data=body,
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {c['key']}"})
        # 额度放大后的那次请求本来就慢，把超时也放宽，免得刚放大就被掐断
        budget_timeout = timeout if budget == max_tokens else max(timeout, 180)
        try:
            payload = json.loads(_urlopen_retry(req, budget_timeout).decode("utf-8"))
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:300]
            # 配的 key 被服务端拒了，但本机 DSH 桌面版是登录状态 —— 自动改走账号路线，
            # 免得一个填错的 key 把整条流水线拖死。（只对 401/403 生效，不会掩盖别的问题）
            if e.code in (401, 403):
                token = harness_token()
                if token:
                    fallback = dict(provider="harness",
                                    base="https://api.deepseek.com/anthropic",
                                    key=token,
                                    model=os.getenv("BIANZHONG_HARNESS_MODEL", "deepseek-flash"))
                    return _chat_messages(fallback, messages, temperature, max_tokens, timeout)
            raise LLMError(f"{e.code} {e.reason}: {detail}") from e
        except Exception as e:                       # 网络/解析
            hint = "（网络中断，已自动重试 3 次仍失败）" if "urlopen" in f"{e}" or isinstance(e, urllib.error.URLError) else ""
            raise LLMError(f"{type(e).__name__}: {e}{hint}") from e

        choice = (payload.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        text = (msg.get("content") or "").strip()
        if text:
            return text
        reasoning = len(msg.get("reasoning_content") or "")
        finish = choice.get("finish_reason")
        last_note = (f"模型没有正文（finish={finish}，reasoning {reasoning} 字，"
                     f"输出上限 {budget}）。看起来是推理型模型把额度花在思考上了，"
                     "请把模型换成非推理模型（如 deepseek-chat）")
        if finish != "length":
            break
    raise LLMError(last_note or "模型返回了空内容")


def _chat_messages(c, messages, temperature, max_tokens, timeout) -> str:
    """Anthropic Messages 协议（DSH 账号路线）。

    和 OpenAI 兼容协议有两点硬差异：
      1. 鉴权头是 `x-dsh-auth-token: <账号 token>`，不是 `Authorization: Bearer sk-...`；
      2. system 提示词必须提到顶层 `system` 字段，混在 messages 里会被忽略。
    回复是内容块数组（可能带 thinking 块），只拼 type=text 的块。
    加 `thinking: disabled` 是为了省 token —— 我们只要那一行简谱，不需要它思考。
    """
    system_parts: list[str] = []
    turns: list[dict] = []
    for m in messages:
        role = m.get("role")
        content = m.get("content") or ""
        if role == "system":
            system_parts.append(content)
        else:
            turns.append({"role": "assistant" if role == "assistant" else "user",
                          "content": content})
    if not turns:                                  # 理论上不会发生，兜底
        turns = [{"role": "user", "content": " ".join(system_parts) or "你好"}]
    body: dict = {"model": c["model"], "max_tokens": max_tokens,
                  "messages": turns, "thinking": {"type": "disabled"}}
    if system_parts:
        body["system"] = "\n\n".join(system_parts)
    if temperature is not None:
        body["temperature"] = temperature
    req = urllib.request.Request(
        c["base"] + "/v1/messages",
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json",
                 "x-dsh-auth-token": c["key"],
                 "User-Agent": "bianzhong-agent/0.1"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            payload = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        hint = ""
        if e.code in (401, 403):
            hint = "（harness 账号 token 可能已失效：在 DSH 客户端重新登录，或改用官方 sk- key）"
        raise LLMError(f"{e.code} {e.reason}: {detail}{hint}") from e
    except Exception as e:
        raise LLMError(f"{type(e).__name__}: {e}") from e
    text = "".join(b.get("text", "") for b in (payload.get("content") or [])
                   if b.get("type") == "text").strip()
    if not text:
        raise LLMError("Messages 响应里没有文本块: " + json.dumps(payload, ensure_ascii=False)[:200])
    return text


_FENCE = re.compile(r"```[a-zA-Z]*\n(.*?)```", re.S)
# 只认「记号谱字符」的一行：0-7、低音逗号、高音撇、时值修饰 - _ . :、小节线 |、和音加号 +。
# 缺了 + 会把「1+3+5」这种和音行当成解释文字滤掉，所以字符类里必须有它。
_TOKEN_LINE = re.compile(r"^[\s0-7,'+|:_\-.]+$")


def extract_jianpu(text: str) -> str:
    """从模型自由发挥的回复里抠出记号谱那一行。"""
    if not text:
        return ""
    for block in _FENCE.findall(text):
        for line in block.splitlines():
            if line.strip() and _TOKEN_LINE.match(line.strip()) and any(ch.isdigit() for ch in line):
                return line.strip()
    best = ""
    for line in text.splitlines():
        s = line.strip()
        if s and _TOKEN_LINE.match(s) and any(c.isdigit() for c in s) and len(s) > len(best):
            best = s
    return best
