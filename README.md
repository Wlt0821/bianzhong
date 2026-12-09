# bianzhong-agent · 钟灵 · AI 编钟乐师

给一首歌（歌名 / 简谱文本 / 谱文件），返回一份**继电器编钟能直接演奏的 `songs.json`**，并落到本地曲库；
再加一个能播、能聊、能听语音、能用摄像头手势敲钟的界面。

![桌面版](docs/ui.png)

> **钟灵｜穿越千年的编钟文化小使者**
>
> 你好呀！我是钟灵，一个诞生于千年编钟文化中的 AI 音乐精灵。
>
> 我可以带你探索中国古代编钟的历史奥秘，了解青铜铸造工艺、音律知识与礼乐文明，还能陪你聆听跨越千年的华夏之音。
>
> 让古老的钟声遇见未来的科技，让中华传统文化在新时代继续回响！

---

## 它能做什么

- **点歌 → 编钟版**：输入歌名或贴一段 123 简谱，自动移调、八度折叠、半音吸附，保证 13 个钟敲得出来。
- **时长有下限**：不足 30 秒会整段循环补足（最多 8 遍），并提示"已循环 N 遍"；模型自我复制会被截到两遍。
- **本地曲库**：结果写进 `out/songs.json`，可试听（服务端合成 WAV）、增删、下载。
- **播放器**：全站单一音频实例，随时切歌、拖动进度、调音量、0.6–2× 变速、播放列表。
- **对话与语音**：四步过程动画（RAG → 推理 → 曲谱 → MCP），支持语音输入；点歌之外的句子会聊天，不会硬生成曲谱。
- **播放器控制走本地**："暂停""下一首""大声点""快一点"直接执行，不发模型请求。
- **手势敲钟**：摄像头识别手的高低，手落一次敲一个音，按简谱顺序走完整首。
- **驱动真硬件**：按旧上位机协议往串口发 Modbus 帧（`0x05/0x0F/0x10` + CRC16），播放到哪个音就敲哪个钟。
- **MCP 服务**：`python -m mcp_server.server` 可被 DSH / Claude / Cursor 等客户端当工具调用。

---

## 快速开始

只需要 Python **3.10+**（开发与验收用的是 3.13.2）。核心功能**零第三方依赖**即可跑。

### 方式一：Web 版（推荐，功能最全）

```bash
python -m webapp.server --port 7790 --open
```

Windows 上也可以直接双击仓库里的 **`start.cmd`**（会自动找 Python、切到项目目录、起服务并打开浏览器）。
默认地址 `http://127.0.0.1:7790/`，端口被占用会自动顺延到 7791…。

### 方式二：桌面版（PyQt5）

```bash
python main.py          # 或双击 start-desktop.cmd
```

VS Code 里打开项目后按 **F5** 即可（`.vscode/launch.json` 已配好四个入口：桌面版 / CLI / MCP / 全部测试）。

### 方式三：命令行

```bash
python -m bianzhong --doctor                  # 自检：模型走哪条线、依赖在不在、音域多大
python -m bianzhong --list                    # 谱库里有什么
python -m bianzhong "茉莉花" --wav            # 生成报文 + 合成试听 WAV
python -m bianzhong "1 1 5 5 | 6 6 5- | 4 4 3 3 | 2 2 1-" --title 小星星
python -m bianzhong "歌唱祖国" --to out/songs.json
```

常用参数：`--beat-ms`（1 拍毫秒，默认 800 ≈ 75 BPM；`500` 复现 120 BPM 原版）、
`--min-gap`（最小敲击间隔，默认 350；`0` 完全放行）、`--engine auto|langgraph|mini`、`--json`。

### 方式四：MCP 服务

```bash
python -m mcp_server.server        # stdio JSON-RPC
```

客户端配置样例：

```json
{
  "mcpServers": {
    "bianzhong": {
      "command": "python",
      "args": ["-m", "mcp_server.server"],
      "cwd": "/绝对路径/bianzhong-agent"
    }
  }
}
```

## 移植到别的电脑

**能跑，但要按顺序做三件事**（已实测：把 `out/` 整个删掉、从零启动，仍能正常生成并自动重建曲库）。

### 1. 准备环境

| 项 | 要求 |
|---|---|
| Python | **3.10+**（验收用 3.13.2）；Windows 建议 3.12/3.13 官方安装包 |
| 操作系统 | Windows 10/11 最稳；macOS / Linux 可跑 CLI、Web、MCP（见下方平台差异） |
| 磁盘 | 约 60MB（项目 37MB + 依赖）；`PyQt5` 另占约 200MB，只有桌面版需要 |
| 网络 | 只有"没命中谱库、要走模型"时才需要联网 |

### 2. 拿到项目并装依赖

```bash
# 解压 bianzhong-agent-0.3.0.zip，或 git clone 后 cd 进目录
python -m pip install -r requirements.txt
```

**不需要 npm / Node**：Vue 与 MediaPipe 已随仓库提供（26MB），浏览器端直接加载。

### 3. 配模型 key（可选）并启动

- 最省事：启动后进「设置 → 识谱模型」填 Key（只写本机 `out/settings.json`）。
- 命令行：`copy .env.example .env`，填 `DEEPSEEK_API_KEY=sk-...`。
- 不配也能跑：谱库命中的歌照常生成；`--doctor` 会显示当前走哪条线。

```bash
python -m webapp.server --port 7790 --open     # Web（推荐）
python main.py                                 # 桌面版（需要 PyQt5）
python -m bianzhong --doctor                   # 只做环境自检
```

首次启动会自动创建 `out/`（曲库 `songs.json`、音频缓存、`settings.json`），**不需要预置任何文件**。

### 4. 换机器时不要拷贝的东西

| 不要拷 | 原因 |
|---|---|
| `vendor/` | 203MB 的 PyQt5 便携包，绑定了平台与 Python 版本；目标机器用 `pip install PyQt5` 即可 |
| `out/` | 运行产物，里面可能有你的 API Key 与音频缓存；自动重建 |
| `.env` | 里面有 key，用 `.env.example` 重新生成一份 |

### 5. 平台差异

| 能力 | Windows | macOS / Linux |
|---|---|---|
| CLI / Web / MCP | ✅ | ✅ |
| 桌面版（PyQt5） | ✅ | ✅（需 `pip install PyQt5`，字体自动回退） |
| 真串口驱动 | ✅ 内置 ctypes 串口，无需 pyserial | 需要 `pip install pyserial` |
| 语音输入 | Chrome / Edge | Chrome / Safari（需 `localhost` 或 HTTPS） |
| 手势敲钟 | 需要摄像头；页面必须是 `http://127.0.0.1` 或 HTTPS | 同左（`getUserMedia` 的安全上下文要求） |
| `start.cmd` / `start-desktop.cmd` | ✅ | ❌ 用 `python -m ...` 命令 |

其他注意：

- 项目路径**可以含中文**（`assets`、`corpus` 都是相对路径；已在本机中文路径下验证）。
- 端口被占用会自动 +1 顺延；护眼做法是显式 `--port 7791`。
- 手势/语音在**局域网 IP 访问时会被浏览器拦**（非安全上下文），本地演示请用 `127.0.0.1`。

### 6. 换机器后的自检清单

```bash
python -m bianzhong --doctor                   # 显示 Python / 模型路线 / 音域 / 引擎
python -m unittest discover -s tests           # 期望 25 项 OK
python -m webapp.server --port 7791            # 另开一个窗口，然后：
curl http://127.0.0.1:7791/api/state           # 期望 200，含 bells=13 / library
```

---

---

## 依赖与版本

核心（CLI / 曲谱生成 / MCP / Web）**只用标准库**；下面这些"有就更好"，缺失时会自动退化。

| 依赖 | 版本（实测） | 用途 | 缺失时的行为 |
|---|---|---|---|
| Python | **3.13.2**（最低 3.10） | 运行时 | — |
| `langgraph` | **1.2.20** | 官方编排引擎 | 自动改用内置 `bianzhong/_mini.py`，功能一致 |
| `langchain-core` | 1.7.6 | langgraph 的依赖，随它自动装 | — |
| `pydantic` | 2.14.3 | langgraph 的依赖 | — |
| `PyQt5` | **5.15.11** | 桌面版界面 | 只影响 `python main.py`；Web 版不需要 |
| `PyQt5-Qt5` | 5.15.2 | Qt 运行时，随 PyQt5 装 | — |
| `Pillow` | **12.3.0** | `tools/make_assets.py` 裁素材 | 只影响重新生成 `assets/` |
| `pyserial` | **3.5** | 真串口 | 自动改用内置 ctypes 串口 `WinSerial`（Windows 可用） |
| `chromadb` | 未安装（可选） | 向量检索 | 用内置词法检索 |

安装：

```bash
python -m pip install -r requirements.txt          # 装全套（Web + 桌面）
python -m pip install -e ".[graph]"                # 或者只装编排
```

**前端依赖已随仓库提供，不需要 npm / Node**：

- `webapp/static/vendor/vue.global.prod.js` —— Vue **3.5.45** 全局构建
- `webapp/static/vendor/mediapipe/` —— MediaPipe Tasks Vision **0.10.14**（wasm + bundle）
- `webapp/static/models/hand_landmarker.task` —— 手势识别模型

如果这几样被删了，运行 `python tools/fetch_mediapipe.py` 重新下载（模型文件需要另备）。

---

## 目录与文件说明

```
bianzhong-agent/
├── main.py                 桌面版入口（PyQt5，F5 直接跑）
├── start.cmd / start-desktop.cmd   Windows 双击启动（Web / 桌面）
├── pyproject.toml           打包元数据与命令入口
├── requirements.txt         依赖清单（含版本）
├── config/narrative.json    钟灵的人设、台词、四步动画文案与节奏
├── corpus/                  内置谱库与编钟知识
├── samples/                 真实硬件曲库快照（对拍基准）
├── assets/ assets_src/      界面素材（抠好的图 / 设计原图）
├── docs/                    README 用的截图
├── bianzhong/               核心引擎（与界面无关，可单独 import）
├── mcp_server/              MCP 服务与串口硬件层
├── ui_qt/                   PyQt5 桌面界面
├── webapp/                  Vue 3 Web 版（标准库 HTTP 服务 + 单页前端）
├── tools/                   一次性脚本与自检工具
└── tests/                   25 项自动化测试
```

### 核心引擎 `bianzhong/`

| 文件 | 作用 |
|---|---|
| `__init__.py` | 包入口，导出 `run()` / `arrange()` / `render_jianpu()` 与版本号 |
| `__main__.py` | `python -m bianzhong` 时转发到 `cli.main` |
| `core.py` | 13 钟音集、简谱↔MIDI 换算、可演奏判定、半音吸附、八度折叠、移调搜索（代价函数）、速度建议 |
| `score.py` | 三种谱面解析（记号谱 / 通道谱 / 自动判断）、和音 `+`、附点与加拍语法、校验 |
| `protocol.py` | 生成硬件报文：同 onset 合并成一次多通道敲击、`interval_ms` 与收尾 `ALL_OFF`、落盘与校验 |
| `graph.py` | 六节点编排 `resolve → compose → parse → repair → arrange → emit`；LangGraph 适配器；无 langgraph 时退 `_mini` |
| `nodes.py` | 各节点实现：输入判定、RAG 命中、模型识谱、长度守卫（≥30 秒 / 去自我复制）、小节不齐降级为警告 |
| `llm.py` | 模型路由：DeepSeek 官方 / 任意 OpenAI 兼容 / DSH 登录态（`x-dsh-auth-token`）；`.env` 加载、空正文重试、网络重试 |
| `rag.py` | 词法检索（精确 / 包含 / 歌词 / 相似度），装了 `chromadb` 自动切向量检索 |
| `cli.py` | 命令行入口与 `--doctor` 自检 |
| `_mini.py` | 零依赖状态机（与 LangGraph 同 API 子集），保证"什么都不装也能跑" |

### MCP 与硬件 `mcp_server/`

| 文件 | 作用 |
|---|---|
| `hardware.py` | 串口硬件层：CRC16-Modbus、`0x05/0x0F/0x10` 帧、pyserial 或 ctypes `WinSerial`、端口枚举、时序调度、`Player`、`simulate`、WAV 合成 |
| `server.py` | 手写 MCP stdio 服务：`initialize / tools/list / tools/call / resources`，工具 `list_ports/list_songs/convert/save_song/play/stop/status/render_wav` |
| `__init__.py` | 包标记 |

### 桌面界面 `ui_qt/`

| 文件 | 作用 |
|---|---|
| `window.py` | 主窗口：四页（首页/对话/创作空间/设置）、转换线程、曲库增删、播放联动 |
| `widgets.py` | 全部自绘控件：卡片（磨砂玻璃 + 四角回纹）、导航、图标按钮、歌单行、角色横幅、播放条、钟灯带、平滑滚动 |
| `theme.py` | 配色、字体、QSS 样式表 |
| `player.py` | 音频播放封装（`QMediaPlayer`，缺多媒体时退 `winsound`） |
| `library.py` | 曲库读写（`out/songs.json`）、单曲概要、WAV 指纹缓存 |

### Web 版 `webapp/`

| 文件 | 作用 |
|---|---|
| `server.py` | 标准库 HTTP 服务：静态文件、`/api/*`、后台任务队列、设置持久化、硬件接口、叙事配置热读 |
| `static/index.html` | Vue in-DOM 模板：四个页签 + 悬浮钟灵 + 播放条 + 手势页 |
| `static/app.js` | 前端全部逻辑：生成、播放器、四步动画、意图识别、语音输入、手势敲钟、设置表单 |
| `static/style.css` | 视觉样式（磨砂玻璃、鎏金描边、动效） |
| `static/vendor/` `static/models/` | Vue 与 MediaPipe 的本地副本（不需要 npm） |

### 配置、语料与工具

| 文件 | 作用 |
|---|---|
| `config/narrative.json` | 钟灵人设（`persona`）、开场白与聊天文案（`texts`）、四步动画的标题/文案/`interval_ms`（`steps`）——改完刷新即生效 |
| `corpus/scores.json` | 内置简谱（《歌唱祖国》《小星星》《两只老虎》…），命中就不调模型 |
| `corpus/knowledge.json` | 编钟知识条目（音集、余音、无力度、曾侯乙双音钟、改编四步） |
| `samples/demo_songs.json` | 一份真实继电器曲库快照，测试用它做逐字节对拍 |
| `assets/` | `logo/character/hero/cover/character_web.png`，界面实际使用的图 |
| `assets_src/` | 设计原图（`design.png`、`sheet.png`）与用户提供的角色原图，`tools/make_assets.py` 从这里裁图 |
| `tools/make_assets.py` | 从设计稿裁出 `assets/` 的各个图（Pillow） |
| `tools/make_corpus.py` | 从报文反推简谱，重建 `corpus/scores.json` |
| `tools/fetch_mediapipe.py` | 下载 MediaPipe 前端依赖到 `webapp/static/vendor/` |
| `tools/fetch_wheels.py` | 没有 pip 网络时，手动抓 PyQt5 wheel 解到 `vendor/` |
| `tools/check_llm.py` | 模型连通性探针（打印最终走哪条线） |
| `tools/check_serial.py` | 串口帧逐字节校验 + 假串口时序测试 |
| `tools/shot_qt.py` | 离屏渲染桌面版截图（无显示器也能跑） |
| `tools/smoke_qt.py` | 离屏冒烟：播放 → 生成 → 创作空间 → 保存 |
| `tools/demo_poly.py` | 复音（多钟齐鸣）演示 |
| `tools/probe_harness_token.py` | 探测 DSH 桌面版登录态能否直连模型 |
| `tests/test_pipeline.py` | 25 项测试：逐字节对拍、复音、移调/折叠/吸附、CRC 与帧长、调度、WAV、MCP 往返、长度守卫、硬件播放 |

---

## 架构与数据流

```
             ┌──────────────── LangGraph ────────────────┐
歌名/简谱/文件 →  resolve → compose → parse ─┬→ arrange → emit → out/songs.json
                 ↑        ↑             └→ repair ─┐
                 │        └────────────── retry ←───┘
              RAG 检索（谱库/知识库）   LLM 识谱
                                          │
                        MCP server ───────┴→ play(port="COM3") → 继电器 → 编钟
```

- 每个节点都是纯函数 `state -> 部分 state`；`graph._node()` 把它们包成 LangGraph 节点（LangGraph 1.x 只认返回值，不认原地修改）。
- 没有 `langgraph` 时自动退回 `_mini.py`，同一套测试两条路径都跑。
- 生成结果先经过 `protocol.to_steps()`：同一时刻的多个音合并成一个 `step` 的多通道，`interval_ms` 是到下一次敲击的间隔。

---

## 报文格式（硬件侧）

```json
{
  "歌唱祖国": [
    [{ "channels": [4], "action": "FLASH_OFF", "flash_time_ms": 100, "interval_ms": 2000 }],
    [{ "channels": [], "action": "ALL_OFF" }]
  ]
}
```

- 一个 `step` = **一次敲击**；`channels` 放多个通道就是多钟齐鸣（复音）。
- `flash_time_ms` 是继电器**脉冲宽度**（固定 100ms），不代表时值。
- `interval_ms` 是**本次敲击到下次敲击的间隔**，也就是这个音的时值，同时充当"止音旋钮"。
- 收尾固定 `ALL_OFF`；`action` 白名单：`ON/OFF/ALL_ON/ALL_OFF/FLASH_ON/FLASH_OFF`。

串口帧（与旧上位机逐字节一致）：从站 `0xFE`，功能码 `0x05 / 0x0F / 0x10`，
单通道线圈地址 `ch-1`，闪断寄存器 `3 + 5*(ch-1)`，时间寄存器 `int(ms/100)`，
CRC16-Modbus（多项式 `0xA001`，初值 `0xFFFF`）小端追加。

---

## Web API（也可用 curl / Postman 直接调）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/state` | 钟表、音域、曲库、引擎与模型状态 |
| GET | `/api/narrative` | 人设、文案、四步节奏（热读 `config/narrative.json`） |
| GET/POST | `/api/settings` | 读 / 改生成默认值、模型与串口设置（key 只回末 4 位） |
| POST | `/api/convert` | `{song}` → `{job}`，进度轮询 `/api/job/<id>` |
| GET | `/api/library` `/api/song?name=` | 曲库列表 / 单曲报文 |
| POST | `/api/delete` | `{name}` 从曲库删除 |
| GET | `/api/wav?name=&speed=` | 整首试听（支持 `Range`、0.6–2× 变速） |
| POST | `/api/studio` `/api/studio/save` | 简谱解析预览 / 保存到曲库 |
| GET | `/api/note?ch=` | 单钟试听（手势敲钟用） |
| GET | `/api/hw/state` | 串口列表与播放状态 |
| POST | `/api/hw/play|stop|test` | 驱动真硬件 / 停止 / 单帧测试 |

### MCP 工具

`list_ports` / `list_songs` / `convert` / `save_song` / `play` / `stop` / `status` / `render_wav`；
资源 `bianzhong://songs/<曲名>`。`play` 默认 dry-run，显式传 `port` 且 `dry_run=false` 才会真的驱动继电器。

---

## 配置

两种来源：**环境变量** > 仓库根 `.env`（`bianzhong/llm.py` 启动时自动加载）。

### 新机器第一次跑：模型怎么配

仓库里**不带任何 key**（`out/settings.json`、`.env` 都在 `.gitignore` 里，也不会进压缩包）。三条路，选一条：

1. **界面里填（最省事）**：打开 Web 版 →「设置」→「识谱模型」→ 填 `API Key` → 保存。
   会写到你本机的 `out/settings.json`（首次保存时自动生成），**不会进 Git**，前端只能看到末 4 位。
2. **`.env`（推荐给命令行/桌面版）**：
   ```bash
   cp .env.example .env        # Windows: copy .env.example .env
   # 编辑 .env，填 DEEPSEEK_API_KEY=sk-...
   ```
   模型在进程启动时读取；改完重启服务（Web/桌面）生效。
3. **系统环境变量**：`setx DEEPSEEK_API_KEY "sk-..."`（要重开终端），适合长期使用。

优先级（实际实现）：**在界面里填了 Key 就优先**（保存时会写进当前进程的环境变量，立刻生效）；界面没填 Key 时，**系统环境变量 > 仓库根 `.env`**（`.env` 只在变量还不存在时补位，不会覆盖已有值）；两者都没有则继续探测 DSH 登录态。

**没有 key 也能跑**：自动探测顺序是 `DEEPSEEK_API_KEY` → `OPENAI_API_KEY` → DSH 桌面版登录态 → `offline`。
走到 `offline` 时，`corpus/scores.json` 里已有的歌照常生成（不调模型），没命中的歌会**明确报错**而不是瞎编；
`python -m bianzhong --doctor` 会直接告诉你当前走哪条线。

| 变量 | 默认 | 说明 |
|---|---|---|
| `BIANZHONG_LLM` | 自动探测 | `harness` / `deepseek` / `openai` / `offline` |
| `DEEPSEEK_API_KEY` | — | 官方 key（platform.deepseek.com） |
| `DEEPSEEK_BASE_URL` | `https://api.deepseek.com/v1` | 换中转改这里 |
| `DEEPSEEK_MODEL` | `deepseek-chat` | 也可用 `deepseek-flash`（推理型，慢但稳） |
| `OPENAI_API_KEY` / `OPENAI_BASE_URL` / `OPENAI_MODEL` | — | 任意 OpenAI 兼容服务 |
| `BIANZHONG_HARNESS_CREDS` | `~/.dsh/.credentials.yaml` | 复用 DSH 桌面版登录态时的凭证位置 |
| `BIANZHONG_LIBRARY` | `out/songs.json` | 曲库位置 |

自动探测顺序：`DEEPSEEK_API_KEY` → `OPENAI_API_KEY` → DSH 登录态 → `offline`。
Web 版还可以在「设置」页里直接改这些值（写入 `out/songs.json` 同级的 `out/settings.json`，key 不回传前端）。

界面文案与节奏在 `config/narrative.json`：`persona` 是人设，`texts` 是台词，`steps[i].interval_ms` 是四步动画每一步的停留时间。改完刷新页面即可，不用重启。

---

## 测试

```bash
python -m unittest discover -s tests -v      # 25 项，纯标准库，不需要 pytest
python tools/smoke_qt.py                     # 桌面版离屏冒烟（需要 PyQt5）
python tools/check_serial.py                 # 串口帧与调度（无需真硬件）
```

覆盖：**逐字节对拍**（《歌唱祖国》在 `--beat-ms 500 --min-gap 0` 下与 `samples/demo_songs.json` 完全一致）、
复音合并、移调 / 八度折叠 / 半音吸附、CRC16 与帧长、调度时间线、WAV 渲染、
MCP 工具往返、长度守卫（<30 秒补齐、小节不齐不报错）、硬件播放（`offset_ms` 跳段、收尾不重复发 `ALL_OFF`）。

---

## 打包到 GitHub

仓库已经配好 `.gitignore`，**会排除**：`out/`（运行产物，含带本机绝对路径的设置和音频缓存）、
`vendor/`（PyQt5 便携包，200MB+）、`tmp*/`、`__pycache__/`、`.env`。

```bash
git init
git add .
git commit -m "钟灵：AI 编钟乐师（Web + 桌面 + MCP + 手势互动）"
git branch -M main
git remote add origin https://github.com/<你的账号>/bianzhong-agent.git
git push -u origin main
```

提交前自检：

```bash
git status --short          # 确认没有 out/、vendor/、.env
git ls-files | Measure-Object -Line    # 文件数（预计 85 上下）
```

仓库体积参考：不含 `vendor/` 与 `out/` 约 **37MB / 85 个文件**（其中 MediaPipe 的 wasm + 手势模型 + Vue 共 26MB，`assets_src/` 5.9MB，`docs/` 截图 1.2MB）。
想更瘦可以：把 `webapp/static/models/hand_landmarker.task` 换成本地下载（见 `tools/fetch_mediapipe.py`），
或把 `assets_src/` 移出仓库——不影响运行，只影响重新裁素材。

建议再补一个 `LICENSE`（MIT 或 Apache-2.0）；`pyproject.toml` 里已声明 MIT，加文件即可对齐。

---

## 已知限制

- **没有半音**：`#4` 只能吸附成相邻音，八度折叠同理。
- **通道 8/9/10** 视为未接钟；若实际可响，补 `bianzhong/core.py` 的 `BELLS` 即可扩音域。
- **余音 2–5 秒且无阻尼**：真机建议 1 拍 800ms 左右、`--min-gap 250~500`；Web 上的 0.6× 到 2× 更适合试听。
- **模型识谱 ≠ 准确旋律**：复杂段落（三连音、变化音）会走简化；要稳定请把权威简谱放进 `corpus/scores.json`。
- **手势识别**：受光照与摄像头角度影响；互动页右侧有"当前手高"读数和两条阈值滑杆，可现场标定。

## 常见问题

- **`run.cmd` / `python` 找不到**：Windows 用 `.\start.cmd`（PowerShell 里运行本目录脚本要带 `.\`）；或 `python -m webapp.server --open`。
- **端口被占**：`serve()` 会自动 +1 顺延；也可以在命令里显式 `--port 7791`。
- **打不开 / 点了没反应**：先确认地址是当前端口（旧标签页会一直连旧端口），再 `Ctrl+F5` 强刷。
- **没有模型**：`--doctor` 会显示 `offline(本地谱库)`；谱库命中的歌照常能生成，未命中的会明确报错而不是瞎编。
- **`tmp*` 空目录删不掉**：沙箱/杀毒软件锁过 ACL 的残留空壳，已在 `.gitignore` 里，不影响运行。
