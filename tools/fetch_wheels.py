"""把 PyQt5 的 wheel 下下来并解到 vendor/（绕过 pip 的临时目录权限问题）。

背景：本机 pip 在写临时目录时会踩到 sandbox 的 ACL 限制（tempfile.mkdtemp 收紧了权限），
所以这里直接用 urllib 从镜像的 simple 索引抓 wheel 链接，下载后当 zip 解压 ——
wheel 就是一个 zip，解出来的目录结构正好可以 sys.path 直接 import。

用法：
    python tools/fetch_wheels.py
产物：
    wheels/*.whl    下载的包
    vendor/PyQt5/   可直接 import 的 Qt 绑定（含 Qt5 运行库）
"""

from __future__ import annotations

import re
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WHEELS = ROOT / "wheels"
VENDOR = ROOT / "vendor"

MIRROR = "https://pypi.tuna.tsinghua.edu.cn/simple"

# 需要哪些包：名字 -> 挑选 wheel 的正则（只取 Windows 64 位、适配 CPython 3.13 的）
TARGETS = {
    "pyqt5": r"PyQt5-[0-9.]+-cp3[0-9]+-abi3-win_amd64\.whl",
    "pyqt5-qt5": r"PyQt5_Qt5-[0-9.]+-py3-none-win_amd64\.whl",
    "pyqt5-sip": r"PyQt5_sip-[0-9.]+-cp313-cp313-win_amd64\.whl",
}


def index_links(pkg: str) -> list[str]:
    """读 simple 索引页，返回所有 wheel 的绝对链接。"""
    url = f"{MIRROR}/{pkg}/"
    req = urllib.request.Request(url, headers={"User-Agent": "wheels/1.0"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        html = resp.read().decode("utf-8", "replace")
    # 链接形如 ../../packages/xx/yy/<file>.whl#sha256=...，要同时容忍 # 片段
    links = re.findall(r'href="([^"#]+\.whl)(?:#[^"]*)?"', html)
    return [urllib.request.urljoin(url, l) for l in links]


def pick(links: list[str], pattern: str) -> str:
    """按正则挑最新一个（索引页按上传顺序，取最后一个匹配）。"""
    hits = [l for l in links if re.search(pattern, l.rsplit("/", 1)[-1])]
    if not hits:
        raise SystemExit(f"没有匹配的 wheel：{pattern}\n候选样例：" + "\n  ".join(links[-5:]))
    return hits[-1]


def download(url: str) -> Path:
    WHEELS.mkdir(exist_ok=True)
    name = url.rsplit("/", 1)[-1]
    dest = WHEELS / name
    if dest.exists() and dest.stat().st_size > 100_000:
        print(f"已存在 {name}")
        return dest
    print(f"下载 {name} ...")
    req = urllib.request.Request(url, headers={"User-Agent": "wheels/1.0"})
    with urllib.request.urlopen(req, timeout=300) as resp, open(dest, "wb") as f:
        while True:
            chunk = resp.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
    print(f"  {dest.stat().st_size // 1024} KB")
    return dest


def extract(whl: Path) -> None:
    """wheel 就是 zip，直接解到 vendor/。"""
    VENDOR.mkdir(exist_ok=True)
    with zipfile.ZipFile(whl) as z:
        names = z.namelist()
        # 只解 PyQt5 / PyQt5_sip 相关的包目录，跳过 dist-info 元数据
        keep = [n for n in names if n.startswith(("PyQt5/", "PyQt5_sip/"))]
        print(f"解压 {whl.name} → {len(keep)} 个文件")
        for n in keep:
            z.extract(n, VENDOR)


def main() -> int:
    for pkg, pattern in TARGETS.items():
        links = index_links(pkg)
        url = pick(links, pattern)
        extract(download(url))
    print("\n完成。vendor 下现有：")
    for p in sorted(VENDOR.glob("*")):
        print("  ", p.name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
