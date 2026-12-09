from pathlib import Path
import shutil, urllib.request

ROOT = Path.cwd()
OUT = ROOT / "webapp" / "static" / "vendor" / "mediapipe"
(OUT / "wasm").mkdir(parents=True, exist_ok=True)
UA = {"User-Agent": "Mozilla/5.0"}
BASE = "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.14"

files = [
    ("vision_bundle.mjs", OUT / "vision_bundle.mjs"),
    ("wasm/vision_wasm_internal.js", OUT / "wasm" / "vision_wasm_internal.js"),
    ("wasm/vision_wasm_internal.wasm", OUT / "wasm" / "vision_wasm_internal.wasm"),
    ("wasm/vision_wasm_nosimd_internal.js", OUT / "wasm" / "vision_wasm_nosimd_internal.js"),
    ("wasm/vision_wasm_nosimd_internal.wasm", OUT / "wasm" / "vision_wasm_nosimd_internal.wasm"),
]
for rel, dst in files:
    if dst.exists() and dst.stat().st_size > 1000:
        print("skip", rel, dst.stat().st_size)
        continue
    try:
        with urllib.request.urlopen(urllib.request.Request(BASE + "/" + rel, headers=UA), timeout=60) as r:
            data = r.read()
        dst.write_bytes(data)
        print("ok", rel, len(data))
    except Exception as e:
        print("ERR", rel, e)

# 手势模型：直接用旧上位机那份
src = Path(r"F:\bianzhong\bianzhong\bianzhong\hand_landmarker.task")
dst = ROOT / "webapp" / "static" / "models" / "hand_landmarker.task"
dst.parent.mkdir(parents=True, exist_ok=True)
if src.exists():
    shutil.copyfile(src, dst)
    print("model", dst.stat().st_size)
else:
    print("model missing")
