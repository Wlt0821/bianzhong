/* 钟灵 · 编钟智能体 Web 版前端逻辑
 * 单文件 Vue 3（全局构建，无构建工具）。要点：
 *   · 一个 <audio> 元素管所有播放——点钟、整首、播完接着下一首，永不叠音
 *   · 生成走 POST /api/convert 建任务，再轮询 /api/job/<id> 拿实时 trace
 *   · 封面与波形都由曲名哈希算出来，所以每首歌看起来都不一样
 */
const { createApp } = Vue;

/* 过程叙事的内置默认值；服务端 /api/narrative 会用它覆盖（config/narrative.json 是可改的） */
const NARR_DEFAULT = {
  interval_ms: 1200,
  steps: [
    { title: '正在使用 RAG 调用知识库', detail: '检索曲库与编钟知识', done_detail: '{rag}', interval_ms: 800 },
    { title: '检索到的数据用于推理', detail: 'LangGraph 编排 · {llm}', done_detail: '模型返回记号谱', interval_ms: 700 },
    { title: '曲谱已生成', detail: '正在分配通道…', done_detail: '{commands} 组指令 · {title}', interval_ms: 650 },
    { title: '调用 MCP 控制硬件播放', detail: '正在连接继电器…', done_detail: '{mcp}', interval_ms: 900 },
  ],
  texts: {
    final: '写好了：{title}，{hits} 段敲击。\n简谱：{jianpu}',
    intro: '你好呀！我是钟灵，一个诞生于千年编钟文化中的 AI 音乐精灵。\n\n我可以带你探索中国古代编钟的历史奥秘，了解青铜铸造工艺、音律知识与礼乐文明，还能陪你聆听跨越千年的华夏之音。\n\n让古老的钟声遇见未来的科技，让中华传统文化在新时代继续回响！\n\n（说个歌名，或者贴一段 123 简谱，我就给你改成 13 口钟敲得出来的版本。）',
    keep_playing: '已加入曲库：正在放的那首不受影响',
    not_understood: '这段我没读懂：{error}',
    error: '出错：{error}',
    rag_fallback: '本地曲库 + 编钟知识库',
    mcp_live: '正在通过 {port} 驱动继电器敲击',
    mcp_try: '可用串口 {ports}：当前为试听模式',
    mcp_none: '未检测到串口：当前为试听模式',
    trace_lines: ['正在使用 RAG 调用知识库…', '检索到的数据用于推理…', '曲谱生成中…', '调用 MCP 控制硬件播放…'],
    trace_done: '完成：已生成《{title}》，已收入曲库',
    chat: {
      greeting: '你好呀，我是钟灵～青铜编钟里住着的小精灵。说个歌名，我给你改成这 13 口钟敲得出来的样子。',
      ability: '我会的可多啦：把一首歌改成编钟版、把你贴的 123 简谱直接敲出来试听、还能讲讲编钟为什么只有这些音。想先试哪个？',
      thanks: '不客气～还想听什么，直接说歌名就行。',
      bye: '那我先歇着，想听的时候叫我就好。',
      smalltalk: '我只会敲钟，聊不出太多花样…不过给你敲一首应景的，心情会好一点。说个歌名？',
      weather: '天气我看不到，不过湿度确实会影响钟的余音——潮一点，音就闷一点。要不要听一首试试？',
      time: '时间我也看不见，只知道现在这时辰适合听点慢的。说个歌名？',
      ask: '这句我没太听懂～你是想听哪首歌的编钟版吗？回我个歌名就行（比如「茉莉花」）；想聊天也可以，我陪你。',
    },
  },
};

const CHIPS = ['古风雅韵', '大气磅礴', '轻松治愈', '禅意空灵', '国风节奏', '梦回千年'];

/* 六种封面取景：(横向占比, 纵向占比, 缩放)。和设计稿里的楼阁/山峦/钟架对得上 */
const THUMBS = [
  [0.02, 0.55, 280],
  [0.34, 0.42, 300],
  [0.62, 0.38, 260],
  [0.80, 0.62, 320],
  [0.16, 0.20, 340],
  [0.50, 0.78, 300],
];

/* 名字 -> 稳定的 32 位哈希，保证同一首歌每次配色一致 */
function hash(s) {
  let h = 2166136261;
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return h >>> 0;
}

function fmt(ms) {
  const total = Math.max(0, Math.round((ms || 0) / 1000));
  const m = Math.floor(total / 60);
  const s = total % 60;
  return `${m}:${String(s).padStart(2, '0')}`;
}

createApp({
  data() {
    return {
      page: 'home',
      navs: [
        { key: 'home', label: '首页', icon: 'M4 11l8-7 8 7v8a1 1 0 0 1-1 1h-5v-6H10v6H5a1 1 0 0 1-1-1z' },
        { key: 'chat', label: '对话', icon: 'M4 6a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H9l-5 4z' },
        { key: 'studio', label: '创作空间', icon: 'M9 18V5l10-2v13M9 18a3 3 0 1 1-3-3 3 3 0 0 1 3 3z' },
        { key: 'gesture', label: '互动', icon: 'M8 13V5.5a1.5 1.5 0 0 1 3 0V12M11 12V4.5a1.5 1.5 0 0 1 3 0V12M14 12V6.5a1.5 1.5 0 0 1 3 0V13M17 13v-2a1.5 1.5 0 0 1 3 0v5a6 6 0 0 1-6 6h-2.5a6 6 0 0 1-6-6v-3.5a1.5 1.5 0 0 1 3 0V13' },
        { key: 'settings', label: '设置', icon: 'M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM4 12h2m12 0h2M12 4v2m0 12v2' },
      ],
      state: { bells: [], range: [], llm: '', engine: 'auto' },
      library: [],
      chips: CHIPS,
      prompt: '',
      trace: [],
      genSteps: [],
      genText: '',
      busy: false,

      narr: NARR_DEFAULT,

    /* ---------------- 悬浮智能体 ---------------- */
    petOpen: false,
    petBelow: false,
    petAuto: false,
    // ---- 互动模式（手势敲钟）
    gestureOn: false,
    gestureState: 'off',        // off / ready / armed / done
    gestureSong: '',
    gestureSteps: [],
    gestureIndex: 0,
    gestureFlash: false,
    gestureErr: '',
    gestureHint: '开启摄像头后，把手抬到画面上方试试',
    _gnote: {},                 // 每个通道一个 Audio，敲的时候直接播
    gestureY: 0,
    gestureHigh: 0.55,          // 抬到这么高（归一化 y 小于它）算"手在高处"
    gestureLow: 0.72,           // 落到这么低算"敲下去"
    petPanelTop: null,
    petX: -1,
    petY: -1,
    petDragging: false,
    petMoved: false,
    petTip: '',
    petMsgs: [{ who: 'ai', text: '我是钟灵～说一首歌名，或者贴一段 123 简谱，我给你改成 13 个钟敲得出来的版本。' }],
    petInput: '',
    petBusy: false,
    petListening: false,
    petVoiceOk: false,
    petVoiceErr: '',
    petTimer: null,
    petTipTimer: null,
    petDrag: { dx: 0, dy: 0 },
      chatMsgs: [{ who: 'ai', text: '你好呀，我是钟灵～\n说一首歌名，或者直接贴一段简谱，我给你改成 13 个钟敲得出来的版本。' }],
      chatInput: '',
      chatBusy: false,

      studioText: '',
      studioName: '',
      studioLoadName: '',
      studioResult: null,
      studioError: '',
      studioBusy: false,
      _studioTimer: null,

      settings: { version: '', llm: '', engine: '', library_path: '', settings_path: '', songs: 0, bells: 13, range: [55, 76], beat_ms: 800, min_gap_ms: 350, has_key: false, key_hint: '' },
      form: { engine: 'auto', beat_ms: 800, min_gap_ms: 350, llm_mode: '', llm_model: '', llm_base: '', llm_key: '',
              hw_enabled: false, serial_port: 'COM7', serial_baud: 9600 },
      hwMessage: '',
      savedMsg: '',
      settingsError: '',

      current: null,          // 当前曲目（library 里的条目）
      playing: false,
      pos: 0,                 // 0..1000 的进度
      posMs: 0,
      durationMs: 0,
      volume: 80,
      speed: (() => { const v = Number(localStorage.getItem('bianzhong.speed')); return v >= 0.5 && v <= 2 ? v : 1; })(),
      loop: false,

      queue: [],
      queueOpen: false,
      toast: '',
      _toastTimer: null,
      _jobTimer: null,
    };
  },

  computed: {
    gestureStateText() {
      const m = { off: '未开启', ready: '等你抬手', armed: '已就绪 · 落手', done: '敲完了' };
      return m[this.gestureState] || '等你抬手';
    },

    petPanelStyle() {
      // 面板默认 bottom:0 贴在角色上方；会顶出视口时改用内联 top 往下压
      return this.petPanelTop === null ? null : { top: this.petPanelTop + 'px', bottom: 'auto' };
    },

    /* 当前曲目在曲库里的序号，给播放条取封面用 */
    indexOfCurrent() {
      if (!this.current) return 0;
      return Math.max(0, this.library.findIndex(s => s.name === this.current.name));
    },
    /* 创作空间的报文预览：前 12 组，超出给个总数 */
    previewRows() {
      const r = this.studioResult;
      if (!r || !r.steps || !r.steps.length) return [];
      const rows = r.steps.slice(0, 12).map((step, i) => {
        const cmd = (step && step[0]) || {};
        const ch = (cmd.channels || []).join('+') || '—';
        const gap = cmd.interval_ms || 0;
        return String(i + 1).padStart(2, '0') + '   ch ' + ch.padEnd(6, ' ') + gap + ' ms';
      });
      if (r.steps.length > 12) rows.push('… 共 ' + r.steps.length + ' 组');
      return rows;
    },
    /* 波形柱高：曲名决定，播放时轻微起伏 */
    wave() {
      const name = this.current ? this.current.name : '';
      const seed = hash(name);
      return Array.from({ length: 6 }, (_, i) => {
        const v = ((seed >>> (i * 5)) & 31) / 31;   // 0..1
        return 4 + Math.round(v * 14);
      });
    },
  },

  mounted() {
    this.loadNarrative();
    this.petInit();
    this.loadState();
    this.setVolume();
    window.addEventListener('keydown', this.onKey);
  },

  beforeUnmount() {
    window.removeEventListener('keydown', this.onKey);
    clearInterval(this._jobTimer);
  },

  methods: {
    fmt,

    async api(path, opt) {
      const r = await fetch(path, opt);
      if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
      return r.json();
    },

    /* ---------------- 数据加载 ---------------- */
    async loadState() {
      try {
        const s = await this.api('/api/state');
        this.state = s;
        this.library = s.library || [];
        this.syncQueue();
      } catch (e) {
        this.say('读取状态失败：' + e.message);
      }
    },

    async loadLibrary() {
      try {
        const s = await this.api('/api/state');
        this.library = s.library || [];
        this.syncQueue();
        this.say('曲库已刷新');
      } catch (e) {
        this.say('刷新失败：' + e.message);
      }
    },

    /* 曲库变了之后：队列里留下仍然存在的，新曲目自动补进来 */
    syncQueue() {
      const names = this.library.map(s => s.name);
      this.queue = this.queue.filter(n => names.includes(n));
      for (const n of names) if (!this.queue.includes(n)) this.queue.push(n);
      if (this.current && !names.includes(this.current.name)) this.stop();
    },

    /* 音频加载/解码出错：说清楚原因，顺便自动重试一次（网络抖动很常见） */
    onAudioError() {
      const a = this.$refs.audio;
      const code = a && a.error ? a.error.code : 0;
      const why = {
        1: '加载被中断',
        2: '网络中断，音频没下载完',
        3: '音频解码失败',
        4: '找不到音频（服务没起来？）',
      }[code] || ('未知错误 ' + code);
      if (!this._audioRetried && this.current) {
        this._audioRetried = true;
        const name = this.current.name;
        const at = (a && a.currentTime) || 0;
        this.say('播放中断（' + why + '），正在重试…');
        setTimeout(() => {
          const src = '/api/wav?name=' + encodeURIComponent(name) + '&speed=' + this.speed + '&r=' + Date.now();
          this.playUrl(src, at * 1000);
        }, 400);
        return;
      }
      this.say('播放失败：' + why + '。刷新页面或换个端口试试（确认地址是 http://127.0.0.1:7790/）。');
    },

    /* ---------------- 过程叙事配置 ---------------- */
    /* 文案和节奏都在 config/narrative.json；这里做个占位符替换 */
    fill(tpl, vars) {
      if (!tpl) return '';
      return String(tpl).replace(/\{(\w+)\}/g, (m, k) => (vars && vars[k] !== undefined && vars[k] !== null ? vars[k] : ''));
    },

    /* 每一步自己的间隔：优先该步的 interval_ms，其次全局 interval_ms，最后 1200ms */
    stepMs(i) {
      const n = this.narr || NARR_DEFAULT;
      const s = (n.steps && n.steps[i]) || {};
      const own = s.interval_ms !== undefined && s.interval_ms !== null ? Number(s.interval_ms) : null;
      const base = Number(n.interval_ms) >= 0 ? Number(n.interval_ms) : 1200;
      const v = own !== null && !Number.isNaN(own) ? own : base;
      return Math.max(0, Math.round(v));
    },

    async loadNarrative() {
      try {
        const n = await this.api('/api/narrative');
        if (n && n.steps && n.texts) this.narr = n;
        // 开场白也跟着配置走：改 config/narrative.json 的 texts.chat.greeting 就能换口吻
        const hi = n && n.texts && (n.texts.intro || (n.texts.chat && n.texts.chat.greeting));
        if (hi) {
          if (this.chatMsgs.length && this.chatMsgs[0].who === 'ai') this.chatMsgs[0].text = hi;
          if (this.petMsgs.length && this.petMsgs[0].who === 'ai') this.petMsgs[0].text = hi;
        }
      } catch (e) {
        this.narr = NARR_DEFAULT;      // 拿不到就用内置文案，功能照常
      }
    },

    /* 播放器现在是空闲的吗？生成新歌时先问一句，避免打断正在放的音乐 */
    isIdle() {
      const audio = this.$refs.audio;
      if (!this.current || !audio) return true;
      return audio.paused || audio.ended;
    },

    /* 换源并从 atMs 处接着播（重试用；正常点歌走 play()） */
    playUrl(src, atMs) {
      const audio = this.$refs.audio;
      if (!audio) return;
      audio.pause();
      audio.src = src;
      audio.volume = Math.max(0, Math.min(1, this.volume / 100));   // 音量跟滑条走
      const resume = () => {
        audio.removeEventListener('loadedmetadata', resume);
        if (atMs > 0) audio.currentTime = atMs / 1000;
        this.safePlay(audio,
          () => { this.playing = true; if (this.form.hw_enabled) this.hwPlay(); },
          (err) => this.say('播放失败：' + (err && err.message ? err.message : err)));
      };
      audio.addEventListener('loadedmetadata', resume);
      audio.load();
    },

    /* ---------------- 播放 ---------------- */
    async play(name) {
      if (this.current && this.current.name === name) {
        this.toggle();
        return;
      }
      const song = this.library.find(s => s.name === name);
      if (!song) return;
      this.current = song;
      this.pos = 0;
      this.posMs = 0;
      this.durationMs = song.duration_ms || 0;

      const audio = this.$refs.audio;
      audio.pause();                       // 换曲前先停，绝不会两首叠着响
      audio.volume = this.volume / 100;
      this._audioRetried = false;
      // 统一走 playUrl：换源 → 开播 → 需要时才驱动继电器
      this.playUrl('/api/wav?name=' + encodeURIComponent(name) + '&speed=' + this.speed, 0);
    },

    /* ---------------- 硬件（串口继电器） ---------------- */
    async hwPlay() {
      if (!this.current) return;
      const offset = Math.round((this.$refs.audio.currentTime || 0) * 1000);
      try {
        const r = await this.api('/api/hw/play', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ name: this.current.name, offset_ms: offset, speed: this.speed }),
        });
        if (!r.ok) {
          this.say('硬件：' + (r.error || '打不开串口'));
          this.form.hw_enabled = false;
          return;
        }
        this.hwMessage = '正在驱动 ' + r.port + ' · ' + r.hits + ' 次敲击';
      } catch (e) {
        this.say('硬件：' + e.message);
        this.form.hw_enabled = false;
      }
    },

    /* ---------------- 节拍速度 ---------------- */
    /* 播放中切速度：换一份按新节拍渲染的 WAV，按"进度比例"接到当前位置；
       继电器也从同一时刻重新起播，声画不会走散。 */
    cycleSpeed() {
      const steps = [0.6, 0.8, 1, 1.2, 1.5, 2];
      const i = steps.findIndex(v => Math.abs(v - this.speed) < 1e-6);
      this.setSpeed(steps[(i + 1) % steps.length]);
    },

    setSpeed(v) {
      const speed = Math.round(Math.min(2, Math.max(0.5, Number(v) || 1)) * 100) / 100;
      if (Math.abs(speed - this.speed) < 1e-6) return;
      const audio = this.$refs.audio;
      const playing = !!(this.current && !audio.paused);
      const frac = (audio.duration && isFinite(audio.duration))
        ? Math.min(1, audio.currentTime / audio.duration) : 0;

      this.speed = speed;
      try { localStorage.setItem('bianzhong.speed', String(speed)); } catch (e) { /* 隐私模式禁写就忽略 */ }
      if (!this.current) return;

      audio.pause();
      audio.src = '/api/wav?name=' + encodeURIComponent(this.current.name) + '&speed=' + speed;
      const resume = () => {
        const d = audio.duration;
        if (d && isFinite(d)) audio.currentTime = Math.max(0, Math.min(d - 0.05, frac * d));
        this.posMs = (audio.currentTime || 0) * 1000;
        if (isFinite(d)) this.durationMs = d * 1000;
        if (!playing) return;
        this.safePlay(audio, () => {
          const go = () => { if (this.form.hw_enabled) this.hwPlay(); };
          if (audio.seeking) audio.addEventListener('seeked', go, { once: true });
          else go();
        }, (e) => this.say('播放失败：' + ((e && e.message) || '未知原因')));
      };
      audio.addEventListener('loadedmetadata', resume, { once: true });
    },

    async hwStop() {
      try { await this.api('/api/hw/stop', { method: 'POST' }); } catch (e) { /* 忽略 */ }
      this.hwMessage = '';
    },

    async toggleHw() {
      this.form.hw_enabled = !this.form.hw_enabled;
      this.savedMsg = '';
      try {
        const r = await this.api('/api/settings', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ hw_enabled: this.form.hw_enabled }),
        });
        if (r.ok) this.settings = r.settings;
      } catch (e) { /* 设置存不上也不影响本次播放 */ }
      if (this.form.hw_enabled) {
        if (this.playing) this.hwPlay();
      } else {
        this.hwStop();
      }
      this.say(this.form.hw_enabled ? '已开启继电器同步，播放时会往串口发指令' : '已关闭继电器同步');
    },

    async testHw() {
      this.hwMessage = '';
      try {
        const r = await this.api('/api/hw/test', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ ch: 4 }),
        });
        this.hwMessage = r.ok
          ? ('已发到 ' + r.port + '：' + r.frame)
          : ('失败：' + (r.error || '未知错误'));
      } catch (e) {
        this.hwMessage = '失败：' + e.message;
      }
    },

    /* 统一封装的播放：play() 返回 Promise，被 pause()/换 src 打断会抛 AbortError，
       那属于正常操作（换曲、停止），不能弹给用户；只有真正被拦/解码失败才提示。 */
    safePlay(audio, onOk, onFail) {
      if (!audio) return;
      let p;
      try {
        p = audio.play();
      } catch (e) {
        this.playing = false;
        if (onFail) onFail(e);
        return;
      }
      if (!p || typeof p.then !== 'function') {
        this.playing = true;
        if (onOk) onOk();
        return;
      }
      p.then(() => {
        this.playing = true;
        if (onOk) onOk();
      }).catch((e) => {
        const msg = (e && e.message) || '';
        if (/interrupted by a call to (pause|load)/i.test(msg) || (e && e.name === 'AbortError')) return;
        this.playing = false;
        if (onFail) onFail(e);
      });
    },

    toggle() {
      const audio = this.$refs.audio;
      // 还没选曲就直接按大头播放键：自动放列表里的第一首，别让人以为坏了
      if (!this.current) {
        const first = (this.queue && this.queue[0]) || (this.library[0] && this.library[0].name);
        if (first) { this.play(first); return; }
        this.say('曲库还是空的：先在右边描述一首，或到「创作空间」贴一段简谱。');
        return;
      }
      if (audio.paused) {
        this.safePlay(audio,
          () => { this.playing = true; if (this.form.hw_enabled) this.hwPlay(); },
          (e) => this.say('播放失败：' + ((e && e.message) || '未知原因')));
      } else {
        audio.pause();
        this.playing = false;
        if (this.form.hw_enabled) this.hwStop();
      }
    },

    stop() {
      const audio = this.$refs.audio;
      audio.pause();
      audio.currentTime = 0;
      this.playing = false;
      this.pos = 0;
      this.posMs = 0;
      if (this.form.hw_enabled) this.hwStop();
    },

    next() {
      if (!this.queue.length) return;
      const at = this.current ? this.queue.indexOf(this.current.name) : -1;
      this.play(this.queue[(at + 1 + this.queue.length) % this.queue.length]);
    },

    prev() {
      if (!this.queue.length) return;
      const at = this.current ? this.queue.indexOf(this.current.name) : 0;
      this.play(this.queue[(at - 1 + this.queue.length) % this.queue.length]);
    },

    /* v-model 与 @input 谁先执行不保证，所以直接从事件里取值 */
    seek(e) {
      const audio = this.$refs.audio;
      const v = e ? Number(e.target.value) : this.pos;
      if (!this.current || !audio.duration) return;
      audio.currentTime = (v / 1000) * audio.duration;
      // 拖到别处后硬件也要跟着跳：停旧的，按新位置重起
      if (this.form.hw_enabled && !audio.paused) {
        this.hwStop().then(() => this.hwPlay());
      }
    },

    setVolume(e) {
      const audio = this.$refs.audio;
      const v = e ? Number(e.target.value) : this.volume;
      if (audio) audio.volume = v / 100;
    },

    /* audio 事件 */
    onTime() {
      const a = this.$refs.audio;
      if (!a.duration) return;
      this.posMs = a.currentTime * 1000;
      this.pos = (a.currentTime / a.duration) * 1000;
    },
    onMeta() {
      const a = this.$refs.audio;
      if (a.duration && isFinite(a.duration)) this.durationMs = a.duration * 1000;
    },
    onEnded() {
      if (this.form.hw_enabled) this.hwStop();
      if (this.loop) {
        const a = this.$refs.audio;
        a.currentTime = 0;
        a.play().catch(() => {});
        return;
      }
      this.playing = false;
      this.next();
    },

    /* 播放列表 */
    enqueue(name) {
      if (!this.queue.includes(name)) {
        this.queue.push(name);
        this.say('已加入播放列表');
      }
    },
    dequeue(name) {
      const at = this.queue.indexOf(name);
      if (at >= 0) this.queue.splice(at, 1);
      if (this.current && this.current.name === name) {
        // 正在播的这首被移出列表：保持播放，但下一首换了目标
        if (!this.queue.length) this.stop();
      }
    },

    /* ---------------- 生成 ---------------- */
    /* 生成：四步过程动画（和对话页同一套文案/节奏），真实任务并行跑 */
    async convert() {
      const song = this.prompt.trim();
      if (!song || this.busy) return;
      const N = this.narr || NARR_DEFAULT;
      const T = N.texts || {};
      this.busy = true;
      this.genText = '';
      this.trace = [];
      this.genSteps = (N.steps || []).map((s) => ({
        title: s.title,
        detail: s.detail || '',
        state: 'idle',
      }));
      const jobP = (async () => {
        const { job } = await this.api('/api/convert', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ song }),
        });
        return this.watchJob(job);
      })();
      try {
        const r = await this.runNarration(this.genSteps, jobP);
        const title = r.title || song;
        const hits = (r.steps || []).length;
        this.genText = this.fill(T.final || '{title}', {
          title, hits, jianpu: r.jianpu || '',
        });
        await this.loadState();
        if (title && this.isIdle()) this.play(title);
      } catch (e) {
        this.genText = '这一段没能生成：' + ((e && e.message) || e);
      } finally {
        this.busy = false;
      }
    },

    /* 四步动画：RAG → 推理 → 曲谱 → MCP；真实任务在 jobP 里并行 */
    async runNarration(steps, jobP) {
      const N = this.narr || NARR_DEFAULT;
      const T = N.texts || {};
      const S = (i) => steps[i];

      // ① 检索知识库
      S(0).state = 'run';
      await this.wait(this.stepMs(0));
      S(0).state = 'done';
      S(0).detail = this.ragLine();

      // ② 模型推理（等真实任务，但至少停留该步的间隔）
      S(1).state = 'run';
      S(1).detail = this.fill((N.steps[1] || {}).detail || '', { llm: this.state.llm });
      let job;
      try {
        job = await Promise.all([jobP, this.wait(this.stepMs(1))]).then((a) => a[0]);
      } catch (e) {
        S(1).state = 'fail';
        throw e;
      }
      if (!job || !job.ok) {
        S(1).state = 'fail';
        throw new Error((job && job.error) || '生成失败');
      }
      const r = job.result || {};
      S(1).state = 'done';
      S(1).detail = (N.steps[1] || {}).done_detail || '';

      // ③ 曲谱生成
      S(2).state = 'run';
      await this.wait(this.stepMs(2));
      S(2).state = 'done';
      S(2).detail = this.fill((N.steps[2] || {}).done_detail || '', {
        commands: (r.steps || []).length,
        title: r.title || '',
      });

      // ④ MCP（这里只演戏，播放由调用方决定）
      S(3).state = 'run';
      let hw = {};
      try { hw = await this.api('/api/hw/state'); } catch (e) { hw = {}; }
      const wantHw = this.form.hw_enabled && this.form.serial_port;
      S(3).detail = hw.playing
        ? this.fill(T.mcp_live || '', { port: hw.port || '' })
        : (wantHw
            ? this.fill(T.mcp_try || '', { port: this.form.serial_port })
            : (T.mcp_none || ''));
      await this.wait(this.stepMs(3));
      S(3).state = 'done';

      return r;
    },

    /* 轮询任务：trace 边跑边长，完成后刷新曲库并自动播放 */
    watch(id) {
      clearInterval(this._jobTimer);
      this._jobTimer = setInterval(async () => {
        let job;
        try {
          job = await this.api('/api/job/' + id);
        } catch (e) {
          clearInterval(this._jobTimer);
          this.busy = false;
          this.trace.push('轮询失败：' + e.message);
          return;
        }
        if (job.trace && job.trace.length) this.trace = job.trace.slice();
        this.scrollTrace();

        if (job.state === 'done') {
          clearInterval(this._jobTimer);
          this.busy = false;
          const title = (job.result && job.result.title) || '';
          const N2 = this.narr || NARR_DEFAULT;
          this.trace.push(this.fill((N2.texts || {}).trace_done, { title }));
          await this.loadLibrary();
          // 播放器独立：正在放歌时不打断，空闲才顺手放一遍新生成的
          if (title && this.isIdle()) this.play(title);
        } else if (job.state === 'error') {
          clearInterval(this._jobTimer);
          this.busy = false;
          this.trace.push('失败：' + (job.error || '未知错误'));
        }
      }, 320);
    },


    /* ---------------- 页面切换 ---------------- */
    setPage(key) {
      if (key !== 'gesture' && this.gestureOn) this.gestureStop();
      if (key === 'gesture' && !this.gestureSteps.length) this.loadGestureSong();
      this.page = key;
      if (key === 'settings') this.loadSettings();
      if (key === 'studio' && !this.studioText.trim()) {
        this.studioText = "1 1 5 5 | 6 6 5- | 4 4 3 3 | 2 2 1-";
        this.studioName = '';
        this.studioParse();
      }
    },

    async loadSettings() {
      try {
        const s = await this.api('/api/settings');
        this.settings = s;
        this.form = {
          engine: s.engine || 'auto',
          beat_ms: s.beat_ms || 800,
          min_gap_ms: (s.min_gap_ms === 0 ? 0 : (s.min_gap_ms || 350)),
          llm_mode: s.llm_mode || '',
          llm_model: s.llm_model || '',
          llm_base: s.llm_base || '',
          llm_key: '',
          hw_enabled: !!s.hw_enabled,
          serial_port: s.serial_port || 'COM7',
          serial_baud: s.serial_baud || 9600,
        };
        this.savedMsg = '';
        this.settingsError = '';
      } catch (e) {
        this.settingsError = '读取设置失败：' + e.message;
      }
    },

    async saveSettings() {
      this.savedMsg = '';
      this.settingsError = '';
      try {
        const r = await this.api('/api/settings', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(this.form),
        });
        if (!r.ok) { this.settingsError = r.error || '保存失败'; return; }
        this.settings = r.settings;
        this.form.llm_key = '';
        this.savedMsg = '已保存 · 当前模型 ' + (r.settings.llm || '—');
        await this.loadState();
      } catch (e) {
        this.settingsError = '保存失败：' + e.message;
      }
    },

    async clearKey() {
      try {
        const r = await this.api('/api/settings', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ clear_key: true }),
        });
        if (r.ok) {
          this.settings = r.settings;
          this.form.llm_key = '';
          this.savedMsg = '已清除本机保存的 key';
        }
      } catch (e) { this.settingsError = e.message; }
    },

    /* ---------------- 对话页 ---------------- */

    /* 小工具：等一会儿（做过程动画用） */
    wait(ms) {
      return new Promise((r) => setTimeout(r, ms));
    },

    /* 从真实任务日志里挑一句，当作 RAG 步骤的说明 */
    ragLine() {
      const line = (this.trace || []).find((x) => /谱库|检索|知识/.test(x));
      const N = this.narr || NARR_DEFAULT;
      return line || (N.texts && N.texts.rag_fallback) || NARR_DEFAULT.texts.rag_fallback;
    },

    /* 让用户"看到"智能体干活：RAG → 推理 → 曲谱 → MCP 播放，演完再出回答 */
    /** 执行播放器控制，返回一句回话。 */
    runControl(act) {
      const a = this.$refs.audio;
      switch (act) {
        case 'pause':
          if (this.playing) { this.toggle(); return '好，先停在这儿。'; }
          return '现在本来就没在放呀。';
        case 'resume':
          if (!this.current) { this.toggle(); return '曲库是空的，先点一首？'; }
          if (!this.playing) { this.toggle(); return '接着放。'; }
          return '正在放着呢。';
        case 'stop':
          if (!this.current) return '现在没在放。';
          this.stop();
          return '停了。';
        case 'next':
          this.next();
          return '换下一首。';
        case 'prev':
          this.prev();
          return '回到上一首。';
        case 'louder':
          this.volume = Math.min(100, (this.volume || 70) + 10);
          this.setVolume();
          return '音量 ' + this.volume + '。';
        case 'quieter':
          this.volume = Math.max(0, (this.volume || 70) - 10);
          this.setVolume();
          return '音量 ' + this.volume + '。';
        case 'faster':
          this.cycleSpeed();
          return '节拍 ' + this.speed + '×。';
        case 'slower':
          this.cycleSpeed();
          return '节拍 ' + this.speed + '×。';
        case 'loop':
          this.loop = !this.loop;
          if (a) a.loop = this.loop;
          return this.loop ? '单曲循环打开了。' : '单曲循环关掉了。';
        default:
          return '';
      }
    },

    /** 先判断这句话是不是"点歌"。不是就聊天，别什么都当曲谱。 */
    classifyInput(raw) {
      const text = String(raw || '').trim();
      const clean = text.replace(/[\s。，、！？；：,.!?;:]+$/g, '');
      if (!clean) return { kind: 'chat', key: 'ask' };

      // 0) 播放器控制：暂停/继续/停止/切歌/音量/速度 —— 这些不该当歌名
      const CTRL = [
        [/^(暂停播放|暂停歌曲|暂停一下|暂停|先停一下|先停|停一下|停一会|停下来|停下|别放了|不要放了|别唱了)/, 'pause'],
        [/^(停止播放|停止|关掉音乐|关掉|结束播放|别播了)/, 'stop'],
        [/^(继续播放|继续播|继续放|接着放|接着播|继续)/, 'resume'],
        [/^(下一首|下一曲|下首|切歌|换一首|换一个|跳下一首|跳过)/, 'next'],
        [/^(上一首|上一曲|上首|前一首)/, 'prev'],
        [/^(大点声|大声点|声音大点|声音大一点|声音再大一点|大声|调大音量|音量加|响一点)/, 'louder'],
        [/^(小点声|小声点|声音小点|声音小一点|声音再小一点|小声|调小音量|音量减|安静点)/, 'quieter'],
        [/^(快一点|快些|加速|快点)/, 'faster'],
        [/^(慢一点|慢些|减速|慢点)/, 'slower'],
        [/^(循环播放|单曲循环|开循环|关循环|列表循环)/, 'loop'],
      ];
      for (const [re, act] of CTRL) {
        const m = clean.match(re);
        if (!m) continue;
        const rest = clean.slice(m[0].length).replace(/[\s。，、！？；：,.!?;:]+$/g, '').trim();
        // "播放 茉莉花" 这种带内容的，交给后面的点歌逻辑
        if (rest && rest.length >= 2) break;
        return { kind: 'control', action: act };
      }

      // 1) 整句就是 123 简谱
      const digits = (clean.match(/[0-7]/g) || []).length;
      if (/^[\s0-7|'.,+:_\-]+$/.test(clean) && digits >= 3) {
        return { kind: 'score', song: clean, title: '' };
      }

      // 2) 曲库里已经有这首
      const hit = (this.library || []).find((s) => s && s.name === clean);
      if (hit) return { kind: 'score', song: hit.name, title: hit.name };

      // 3) 闲聊 / 提问：这些不该被当成歌名
      const low = clean.toLowerCase();
      if (/^(你好|您好|hi|hello|hey|嗨|哈喽|在吗|在不在)/i.test(low)) return { kind: 'chat', key: 'greeting' };
      if (/(你能做什么|你会做什么|你会什么|能干什么|能做什么|怎么用|使用说明|帮助|help|有哪些功能)/i.test(low)) {
        return { kind: 'chat', key: 'ability' };
      }
      if (/(谢谢|多谢|感谢|thanks|thank you)/i.test(low)) return { kind: 'chat', key: 'thanks' };
      if (/(再见|拜拜|拜了个拜|bye|晚安|先这样)/i.test(low)) return { kind: 'chat', key: 'bye' };
      if (/(天气|下雨|气温|多少度|下雪)/.test(low)) return { kind: 'chat', key: 'weather' };
      if (/(几点|现在时间|今天几号|星期几)/.test(low)) return { kind: 'chat', key: 'time' };
      if (/(好累|累死|无聊|难过|不开心|烦|困|吃了吗|睡了吗)/.test(low)) return { kind: 'chat', key: 'smalltalk' };
      if (/(笑话|讲故事|聊聊天|陪我聊|你是谁|你叫什么|介绍一下你)/.test(low)) return { kind: 'chat', key: 'smalltalk' };

      // 4) "给我来一首 / 播放 / 帮我改编…" 这类指令：反复削掉前缀，剩下的是歌名
      const PREFIX = /^(请|麻烦|帮我|帮忙|给我|能不能|能|可不可以|可以|我想听一下|我想听|我要听一下|我要听|想要听|想听一下|想听|要听|我想|我要|来一首|来一段|来一曲|来一个|来首|放一首|放一段|放一下|放首|换一首|换一个|播放一下|播放|敲一首|敲一段|敲一下|敲一敲|敲|演奏一下|演奏|弹一首|弹|改编一下|改编成|改编|改一下|一下|生成|做一首|整一首|搞一个|听一下|听听|听|唱|表演|整)[\s:：]*/;
      let body = clean, guard = 0, hadPrefix = false;
      while (guard++ < 4) {
        const m = body.match(PREFIX);
        if (!m) break;
        const rest = body.slice(m[0].length).trim();
        hadPrefix = true;
        if (!rest) { body = ''; break; }
        body = rest;
      }
      // "把这首改成编钟的" —— 指代当前正在放的那首，别让"这首"当成歌名
      if (hadPrefix && /(这首|这首歌|当前|现在这首|刚才那首|编钟版|编钟的)/.test(body)) {
        const cur = this.current && this.current.name;
        if (cur) return { kind: 'score', song: cur };
        return { kind: 'chat', key: 'ask' };
      }

      // 量词（一首/一段…）与尾巴（的/了/听听/怎么样…）都不算曲名
      const stripUnit = (s) => s.replace(/^(一首|一曲|一段|一个|一支|一个曲|首|曲|段|支|个)/, '').trim();
      const stripTail = (s) => {
        let t = s;
        for (let i = 0; i < 3; i++) {
          const n = t.replace(/(的|了|吧|呢|吗|啊|呀|听听看|听听|听一下|听一遍|一遍|一下|怎么样|好不好|行不行|可以吗|行吗|好吗)$/, '').trim();
          if (n === t || !n) break;
          t = n;
        }
        return t;
      };
      // 句子里如果直接出现了曲库里的歌名，就以它为准（最稳的一条）
      const pickSong = (s) => {
        const pool = (this.library || []).map((x) => x && x.name).filter(Boolean);
        let best = '';
        for (const n of pool) if (s.includes(n) && n.length > best.length) best = n;
        return best;
      };
      if (hadPrefix) {
        body = stripTail(stripUnit(stripTail(body)));
        const found = pickSong(body);
        if (found) return { kind: 'score', song: found };
        // 只剩"首歌 / 一下 / 点"这种残句，说明没说是什么曲子
        if (!body || body.length < 2 || /^(首歌|首|一曲|曲|个|点|一些|段|一下|下|曲子|歌)$/.test(body)) {
          return { kind: 'chat', key: 'ask' };
        }
        return { kind: 'score', song: body };
      }

      // 4.5) 没前缀，但句子里含曲库歌名 → 就是它
      {
        const found = pickSong(clean);
        if (found) return { kind: 'score', song: found };
      }

      // 5) 问句 / 长句：先确认，不硬当歌名（用原文判断，句尾标点别被 clean 吃掉）
      if (/[？?]/.test(text) || /(吗|呢|吧)$/.test(clean) || clean.length > 24) {
        return { kind: 'chat', key: 'ask' };
      }

      // 6) 兜底必须"像歌名"才交给模型，否则一律反问 —— 别把闲聊喂给模型
      const STOP = /^(现在|到现在|刚才|然后|所以|但是|好的|好|嗯|哦|啊|行|可以|继续|再来|重来|再来一遍|再来一次|再放一遍|重放|停|停一下|停下|暂停|开始|结束|不用|算了|没有|不是|对|是的|换一首|下一首|上一首|再来一首|换一个|换一个吧|声音|声音大点|声音小点|大声点|小声点|大点声|小点声|快点|慢点|这个|那个|不错|厉害|牛|帅|棒|好听|不好听)$/;
      const looksLikeTitle = (s) => {
        if (STOP.test(s)) return false;
        if (s.length < 2 || s.length > 12) return false;
        if (/[，。！？；：、,.!?;:]/.test(s)) return false;
        if (/^(我|你|他|她|它|这|那|就|还|在|要|会|能|可以|什么|怎么|为什么|因为|所以|但是|然后|现在|刚才|把|给|让|帮)/.test(s)) return false;
        if (/(吗|呢|吧|啊|呀|哦|嘛|了|着|过|点|遍|次|下)$/.test(s)) return false;
        if (/^(停|继续|重来|再来|换|放|播|听|敲|快|慢|大声|小声)/.test(s)) return false;
        return true;
      };
      if (looksLikeTitle(clean)) return { kind: 'score', song: clean };
      return { kind: 'chat', key: 'ask' };
    },

    chatReply(key) {
      const T = (this.narr && this.narr.texts) || NARR_DEFAULT.texts;
      const chat = (T && T.chat) || (NARR_DEFAULT.texts && NARR_DEFAULT.texts.chat) || {};
      return chat[key] || chat.ask || '这句我拿不准：你是想听某首歌的编钟版吗？说个歌名就行。';
    },

    async chatSend() {
      const text = this.chatInput.trim();
      if (!text || this.chatBusy) return;
      this.chatInput = '';
      this.chatMsgs.push({ who: 'me', text });

      // 先判断意图：不是点歌就直接聊，别硬生成曲谱
      const intent = this.classifyInput(text);
      if (intent.kind === 'control') {
        const said2 = this.runControl(intent.action);
        if (said2) this.chatMsgs.push({ who: 'ai', text: said2 });
        this.scrollChat();
        return;
      }
      if (intent.kind === 'chat') {
        this.chatMsgs.push({ who: 'ai', text: this.chatReply(intent.key) });
        this.scrollChat();
        return;
      }
      const songText = intent.song || text;

      const N = this.narr || NARR_DEFAULT;
      const T = N.texts || NARR_DEFAULT.texts;
      const card = {
        who: 'ai',
        text: '',
        steps: (N.steps || []).map((s) => ({ title: s.title, detail: s.detail || '', state: 'wait' })),
      };
      card.steps[0].state = 'run';
      this.chatMsgs.push(card);
      const view = this.chatMsgs[this.chatMsgs.length - 1];   // 响应式代理，改它才刷新
      const S = (i) => view.steps[i];

      this.chatBusy = true;
      this.trace = ['提交给钟灵…'];
      this.scrollChat();

      // 真实任务并行跑；动画按自己的节奏推进，不空等模型
      const jobP = (async () => {
        const { job } = await this.api('/api/convert', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ song: songText }),
        });
        return this.watchJob(job);
      })().catch((e) => ({ ok: false, error: e.message }));

      let res = null;
      try {
        // ① RAG：本地的，真是一瞬间，但按间隔停留，让用户看见
        await this.wait(this.stepMs(0));
        S(0).state = 'done';
        S(0).detail = this.fill((N.steps[0] || {}).done_detail, { rag: this.ragLine() });
        this.scrollChat();

        // ② 推理：按间隔点亮，然后等真实结果（模型慢时补一句"还在写"）
        S(1).state = 'run';
        S(1).detail = this.fill((N.steps[1] || {}).detail, { llm: this.state.llm || 'deepseek' });
        this.scrollChat();
        await this.wait(this.stepMs(1));
        let settled = false;
        jobP.then(() => { settled = true; });
        await this.wait(80);
        if (!settled) {
          S(1).detail = '模型还在写，稍等…';
          this.scrollChat();
        }
        res = await jobP;
        S(1).state = res && res.ok ? 'done' : 'fail';
        S(1).detail = res && res.ok ? (N.steps[1] || {}).done_detail : (res && res.error) || '这一步没过';
        this.scrollChat();

        if (res && res.ok) {
          const r = res.result || {};
          const n = (r.steps || []).length;

          // ③ 曲谱
          S(2).state = 'run';
          this.scrollChat();
          await this.wait(this.stepMs(2));
          S(2).state = 'done';
          S(2).detail = this.fill((N.steps[2] || {}).done_detail, { commands: n, title: r.title || '未命名' });
          this.scrollChat();

          // ④ MCP：先把这一步演完，全部打勾之后才开始播放（用户要求：等全部完成再响）
          S(3).state = 'run';
          await this.loadLibrary();
          const idle = this.isIdle();
          let hw = null;
          try { hw = await this.api('/api/hw/state'); } catch (e) { /* 没配硬件也不影响 */ }
          await this.wait(this.stepMs(3));

          const wantHw = this.form.hw_enabled && this.form.serial_port;
          const port = (hw && hw.port) || this.form.serial_port || 'COM';
          S(3).state = 'done';
          S(3).detail = !idle ? T.keep_playing
            : (wantHw
              ? this.fill(T.mcp_live, { port })
              : (hw && hw.ports && hw.ports.length
                ? this.fill(T.mcp_try, { ports: hw.ports.map((x) => x.device).join(' / ') })
                : T.mcp_none));
          this.scrollChat();

          // 四步全部完成之后才起播；正在放别的歌就不打扰它
          if (r.title && idle) this.play(r.title);
          await this.wait(200);

          view.text = this.fill(T.final, { title: r.title || '未命名', hits: n, jianpu: r.jianpu || '' });
        } else {
          view.text = this.fill(T.not_understood, { error: (res && res.error) || '未知错误' });
        }
      } catch (e) {
        view.text = this.fill(T.error, { error: e.message });
        const running = view.steps.find((s) => s.state === 'run');
        if (running) running.state = 'fail';
      } finally {
        this.chatBusy = false;
        this.scrollChat();
      }
    },

    scrollChat() {
      this.$nextTick(() => {
        const box = this.$refs.chatBox;
        if (box) box.scrollTop = box.scrollHeight;
      });
    },

    /* 轮询任务，返回 Promise（对话页要等结果再回话） */
    watchJob(id) {
      return new Promise((resolve) => {
        clearInterval(this._jobTimer);
        this._jobTimer = setInterval(async () => {
          let job;
          try {
            job = await this.api('/api/job/' + id);
          } catch (e) {
            clearInterval(this._jobTimer);
            resolve({ ok: false, error: e.message });
            return;
          }
          if (job.trace && job.trace.length) {
            this.trace = job.trace.slice();
            this.scrollTrace();
          }
          if (job.state === 'done') {
            clearInterval(this._jobTimer);
            resolve({ ok: true, result: job.result || {} });
          } else if (job.state === 'error') {
            clearInterval(this._jobTimer);
            resolve({ ok: false, error: job.error || '未知错误' });
          }
        }, 320);
      });
    },

    /* ---------------- 创作空间 ---------------- */
    onStudioInput() {
      clearTimeout(this._studioTimer);
      this._studioTimer = setTimeout(() => this.studioParse(), 400);
    },

    async studioParse() {
      const text = (this.studioText || '').trim();
      if (!text) {
        this.studioResult = null;
        this.studioError = '';
        return;
      }
      this.studioBusy = true;
      try {
        const r = await this.api('/api/studio', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ text, name: this.studioName || '' }),
        });
        if (r.ok) {
          this.studioResult = r;
          this.studioError = '';
        } else {
          this.studioResult = null;
          this.studioError = r.error || '这段谱子还读不通';
        }
      } catch (e) {
        this.studioError = e.message;
      } finally {
        this.studioBusy = false;
      }
    },

    studioPlay() {
      if (!this.studioResult || !this.studioResult.wav) return;
      const a = this.$refs.audio;
      const r = this.studioResult;
      a.pause();
      a.src = r.wav;
      // 让底部播放条也能显示这一首（不进曲库，只是"当前在放的东西"）
      this.current = {
        name: (this.studioName || r.title || '创作空间试听'),
        hits: r.stats.hits,
        duration_ms: r.stats.duration_ms,
      };
      this.durationMs = r.stats.duration_ms;
      this.pos = 0;
      this.posMs = 0;
      this.safePlay(a, null, () => this.say('浏览器拦住了自动播放，点一下播放键就行'));
    },

    studioStop() {
      const a = this.$refs.audio;
      a.pause();
      this.playing = false;
    },

    async studioSave() {
      if (!this.studioResult) return;
      const name = (this.studioName || this.studioResult.title || '未命名').trim();
      try {
        const r = await this.api('/api/studio/save', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ name, text: this.studioText }),
        });
        if (r.ok) {
          this.say('已保存《' + r.name + '》');
          await this.loadLibrary();
        } else {
          this.say(r.error || '保存失败');
        }
      } catch (e) {
        this.say('保存失败：' + e.message);
      }
    },

    async studioLoad(name) {
      if (!name) return;
      try {
        const d = await this.api('/api/song?name=' + encodeURIComponent(name));
        this.studioName = name;
        this.studioText = d.jianpu || '';
        this.studioLoadName = '';
        await this.studioParse();
      } catch (e) {
        this.say('载入失败');
      }
    },

    copyJianpu() {
      const t = (this.studioText || '').trim();
      if (!t) return;
      navigator.clipboard.writeText(t)
        .then(() => this.say('简谱已复制'))
        .catch(() => this.say('复制失败'));
    },

    signed(n) {
      return (n > 0 ? '+' : '') + (n || 0);
    },

    scrollTrace() {
      this.$nextTick(() => {
        const box = this.$refs.traceBox;
        if (box) box.scrollTop = box.scrollHeight;
      });
    },

    /* ---------------- 曲库增删 ---------------- */
    async removeSong(name) {
      if (!confirm(`从曲库删除《${name}》？`)) return;
      try {
        await this.api('/api/delete', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ name }),
        });
        if (this.current && this.current.name === name) this.stop();
        await this.loadLibrary();
        this.say('已删除《' + name + '》');
      } catch (e) {
        this.say('删除失败：' + e.message);
      }
    },

    async clearAll() {
      if (!this.library.length) return;
      if (!confirm(`清空曲库里的 ${this.library.length} 首？此操作不可撤销。`)) return;
      try {
        for (const s of [...this.library]) {
          await this.api('/api/delete', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ name: s.name }),
          });
        }
        this.stop();
        this.current = null;
        await this.loadLibrary();
        this.say('曲库已清空');
      } catch (e) {
        this.say('清空失败：' + e.message);
      }
    },

    /* ---------------- 视觉小工具 ---------------- */
    /* 缩略图取景：按曲名哈希挑一块区域，并把它缩放到合适比例 */
    coverStyle(i, big) {
      const name = (this.current && big ? this.current.name : (this.library[i] && this.library[i].name)) || '';
      const t = THUMBS[hash(name) % THUMBS.length];
      return {
        backgroundPosition: `${(t[0] * 100).toFixed(1)}% ${(t[1] * 100).toFixed(1)}%`,
        backgroundSize: `${t[2]}%`,
      };
    },

    say(text) {
      this.toast = text;
      clearTimeout(this._toastTimer);
      this._toastTimer = setTimeout(() => (this.toast = ''), 2200);
    },

    /* ---------------- 悬浮智能体 ---------------- */
    petInit() {
      const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
      this.petVoiceOk = !!SR;

      // 位置：上次拖动的位置优先，否则贴右下角
      let cfg = null;
      try { cfg = JSON.parse(localStorage.getItem('bianzhong.pet') || 'null'); } catch (e) { cfg = null; }
      const maxX = () => window.innerWidth - 150;
      const maxY = () => window.innerHeight - 190;
      if (cfg && Number.isFinite(cfg.x) && Number.isFinite(cfg.y)) {
        this.petX = Math.min(Math.max(8, cfg.x), maxX());
        this.petY = Math.min(Math.max(8, cfg.y), maxY());
      } else {
        this.petX = Math.max(8, window.innerWidth - 176);
        this.petY = Math.max(8, window.innerHeight - 254);
      }
      // 语音监听开关（同一个浏览器记住上次状态）
      let wantAuto = false;
      try { wantAuto = localStorage.getItem('bianzhong.voice') === '1'; } catch (e) {}
      if (wantAuto && this.petVoiceOk) {
        this.petAuto = true;
        this.$nextTick(() => this.petStartAuto());
      }

      if (cfg && cfg.open) {
        this.petOpen = true;
        this.$nextTick(() => this.placePanel());
      }

      window.addEventListener('resize', () => {
        this.petX = Math.min(this.petX, maxX());
        this.petY = Math.min(this.petY, maxY());
        if (this.petOpen) this.placePanel();
      });

      // 空闲时偶尔自言自语
      const tips = [
        '试试「茉莉花」「小星星」，或者「歌唱祖国」～',
        '拖着我到处走也可以，我不会掉下去的。',
        '点曲库里的任意一首，我就能敲给你听。',
        '喜欢哪首？我还能把它放慢一点，余音更好听。',
        '想自己改谱？去「创作空间」贴一段 123 试试。',
      ];
      this.petTimer = setInterval(() => {
        if (this.petOpen || this.playing || this.petBusy) return;
        this.petTip = tips[Math.floor(Math.random() * tips.length)];
        clearTimeout(this.petTipTimer);
        this.petTipTimer = setTimeout(() => (this.petTip = ''), 6000);
      }, 18000);
    },

    petSave() {
      try {
        localStorage.setItem('bianzhong.pet', JSON.stringify({ x: this.petX, y: this.petY, open: this.petOpen }));
      } catch (e) { /* 隐私模式下忽略 */ }
    },

    petDown(e) {
      if (e.button !== undefined && e.button !== 0) return;
      this.petDragging = true;
      this.petMoved = false;
      this.petDrag = { dx: e.clientX - this.petX, dy: e.clientY - this.petY };
      const move = (ev) => {
        if (!this.petDragging) return;
        const nx = ev.clientX - this.petDrag.dx;
        const ny = ev.clientY - this.petDrag.dy;
        if (Math.abs(nx - this.petX) > 3 || Math.abs(ny - this.petY) > 3) this.petMoved = true;
        this.petX = Math.min(Math.max(8, nx), window.innerWidth - 150);
        this.petY = Math.min(Math.max(8, ny), window.innerHeight - 190);
      };
      const up = () => {
        this.petDragging = false;
        window.removeEventListener('pointermove', move);
        window.removeEventListener('pointerup', up);
        this.petSave();
        if (this.petOpen) this.placePanel();
      };
      window.addEventListener('pointermove', move);
      window.addEventListener('pointerup', up);
    },

    petClick() {
      if (this.petMoved) { this.petMoved = false; return; }
      this.petOpen = !this.petOpen;
      this.petTip = '';
      this.petSave();
      if (!this.petOpen) { this.petPanelTop = null; return; }
      // 先按默认（向上）挂，量一下会不会顶出屏幕；会就挂到下面
      this.petBelow = false;
      this.$nextTick(() => {
        this.petPanelTop = null;      // 先按默认位置量高度
        const tryPlace = (left) => {
          this.$nextTick(() => {
            if (this.placePanel() || left <= 0) { this.scrollPet(); return; }
            requestAnimationFrame(() => tryPlace(left - 1));
          });
        };
        tryPlace(4);
      });
    },

    placePanel() {
      // 注意：模板根节点是 .stage，.pet 是它的兄弟节点，this.$el.querySelector 找不到
      const el = document.querySelector('.pet-panel');
      if (!el) { this.petPanelTop = null; return false; }
      const vh = window.innerHeight;
      const petH = 190;                          // 角色块高度约 14rem
      const h = el.offsetHeight;
      if (!h) return false;                      // 还没渲染出高度，下一帧再来
      // 首选：面板底边对齐角色底（视觉上贴着角色往上长）
      let top = this.petY + petH - h;
      // 不许出可见范围：上下各留 8px，放不下就贴顶（面板内部滚动）
      top = Math.max(8, Math.min(top, vh - Math.min(h, vh - 16) - 8));
      this.petPanelTop = Math.round(top - this.petY);
      this.petBelow = this.petY < 96;            // 角色贴近顶部时，提示气泡改朝下
      return true;
    },

    petSay(text, who = 'ai') {
      this.petMsgs.push({ who, text });
      if (this.petMsgs.length > 40) this.petMsgs.splice(0, this.petMsgs.length - 40);
      this.$nextTick(() => {
        if (this.petOpen) this.placePanel();   // 变高后重新压回可见范围
        this.scrollPet();
      });
    },

    scrollPet() {
      const box = this.$refs.petMsgs;
      if (box) box.scrollTop = box.scrollHeight;
    },

    petToggleAuto() {
      this.petAuto = !this.petAuto;
      try { localStorage.setItem('bianzhong.voice', this.petAuto ? '1' : '0'); } catch (e) {}
      if (this.petAuto) {
        if (!this.petVoiceOk) {
          this.petAuto = false;
          this.petVoiceErr = '这个浏览器不支持语音识别，用文字也行（Chrome / Edge 支持）';
          return;
        }
        this.petStartAuto();
        this.petTip = '我听着呢，说完一句就发给我～';
      } else {
        this.petStopAuto();
        this.petTip = '语音监听已关掉';
      }
      clearTimeout(this.petTipTimer);
      this.petTipTimer = setTimeout(() => (this.petTip = ''), 2600);
    },

    petStartAuto() {
      if (this._autoRec || !this.petVoiceOk) return;
      const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
      if (!SR) { this.petAuto = false; return; }
      const rec = new SR();
      rec.lang = 'zh-CN';
      rec.continuous = true;          // 一直听，不等一次就停
      rec.interimResults = true;      // 中间结果能看到"正在说"
      rec.maxAlternatives = 1;
      rec.onstart = () => { this.petListening = true; this.petVoiceErr = ''; };
      rec.onresult = (ev) => {
        let text = '';
        for (let i = ev.resultIndex; i < ev.results.length; i++) {
          const r = ev.results[i];
          if (r.isFinal) text += (r[0] && r[0].transcript) || '';
        }
        text = text.trim();
        if (!text) return;
        // 一句话说完了 → 直接走和文字一样的流程
        if (this.petBusy) { this.petInput = text; return; }
        this.petAutoSend(text);
      };
      rec.onerror = (ev) => {
        const code = ev.error || '';
        if (code === 'not-allowed' || code === 'service-not-allowed') {
          this.petAuto = false;
          try { localStorage.setItem('bianzhong.voice', '0'); } catch (e) {}
          this.petVoiceErr = '麦克风权限被拒绝了：点地址栏左边的锁图标允许麦克风，再打开监听。';
        } else if (code === 'no-speech') {
          // 静音超时是正常的，onend 会自动重启
        } else if (code !== 'aborted') {
          this.petVoiceErr = '语音识别出错了：' + code;
        }
      };
      rec.onend = () => {
        this.petListening = false;
        if (!this.petAuto || this._autoRec !== rec) return;
        // Chrome 会在静音一会儿后自动结束，这里续上
        setTimeout(() => {
          if (!this.petAuto || this._autoRec !== rec) return;
          try { rec.start(); } catch (e) {}
        }, 320);
      };
      this._autoRec = rec;
      try { rec.start(); } catch (e) { this.petListening = false; }
    },

    petStopAuto() {
      const rec = this._autoRec;
      this._autoRec = null;
      if (rec) { try { rec.abort ? rec.abort() : rec.stop(); } catch (e) {} }
      this.petListening = false;
    },

    petAutoSend(text) {
      if (!this.petOpen) { this.petOpen = true; this.$nextTick(() => this.placePanel()); }
      this.petSend(text);
    },

    petMic() {
      if (this.petAuto) { this.petToggleAuto(); return; }   // 自动监听开着时，点麦克风=关掉
      if (this.petListening) {
        if (this._rec) { try { this._rec.stop(); } catch (e) {} }
        return;
      }
      const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
      if (!SR) {
        this.petVoiceErr = '这个浏览器不支持语音识别，用文字也行（Chrome / Edge 支持）';
        return;
      }
      const rec = new SR();
      rec.lang = 'zh-CN';
      rec.interimResults = false;
      rec.continuous = false;
      rec.maxAlternatives = 1;
      rec.onstart = () => { this.petListening = true; this.petVoiceErr = ''; };
      rec.onresult = (ev) => {
        const text = (ev.results && ev.results[0] && ev.results[0][0] && ev.results[0][0].transcript || '').trim();
        if (!text) return;
        // 先说进输入框，让用户确认/改字，再点发送（不自动提交）
        this.petInput = text;
        this.petVoiceErr = '';
        this.$nextTick(() => {
          const box = this.$refs.petInput;
          if (box) { box.focus(); box.setSelectionRange(text.length, text.length); }
        });
      };
      rec.onerror = (ev) => {
        const code = ev.error || 'unknown';
        this.petVoiceErr = code === 'not-allowed' || code === 'service-not-allowed'
          ? '麦克风权限被拒绝了：点地址栏左边的锁图标，允许麦克风再试。'
          : code === 'no-speech'
            ? '没听清，再说一次试试～'
            : '语音识别出错了：' + code;
      };
      rec.onend = () => { this.petListening = false; };
      this._rec = rec;
      try { rec.start(); } catch (e) { this.petListening = false; }
    },

    async petSend(textArg) {
      const said = (typeof textArg === 'string' ? textArg : this.petInput || '').trim();
      if (!said || this.petBusy) return;
      // 语音输入常带句号/逗号，发给模型前去掉尾部标点
      this.petInput = '';
      this.petSay(said, 'me');

      // 和对话页同一套判断：不是点歌就聊天，不硬生成
      const intent = this.classifyInput(said);
      if (intent.kind === 'control') {
        const said2 = this.runControl(intent.action);
        if (said2) this.petSay(said2, 'ai');
        return;
      }
      if (intent.kind === 'chat') {
        this.petSay(this.chatReply(intent.key), 'ai');
        return;
      }
      const text = intent.song || said.replace(/[\s。，、！？；：,.!?;:]+$/g, '');
      this.petBusy = true;

      // 和对话页同一套四步：RAG → 推理 → 曲谱 → MCP
      const N = this.narr || NARR_DEFAULT;
      const T = (N && N.texts) || {};
      const defs = (N && N.steps) || NARR_DEFAULT.steps;
      const ms = (i) => (typeof this.stepMs === 'function' ? this.stepMs(i) : 800);
      const fill = (tpl, vars) => (typeof this.fill === 'function' ? this.fill(tpl, vars || {}) : tpl || '');

      this.petMsgs.push({
        who: 'ai',
        text: '',
        steps: defs.map((s) => ({ title: s.title, detail: s.detail || '', state: 'idle' })),
      });
      const view = this.petMsgs[this.petMsgs.length - 1];
      const S = (i) => view.steps[i];
      this.scrollPet();

      try {
        // 真实任务与动画并行跑，动画不拖慢生成
        const jobP = (async () => {
          const res = await this.api('/api/convert', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ song: text }),
          });
          if (!res || !res.job) throw new Error('服务没有返回任务号');
          return this.watchJob(res.job);
        })();

        // ① RAG：至少演一小会儿，再换成真实命中行
        S(0).state = 'run';
        this.scrollPet();
        await this.wait(ms(0));
        S(0).state = 'done';
        S(0).detail = this.ragLine();
        this.scrollPet();

        // ② 推理：等真实结果，但至少停够这一步的间隔
        S(1).state = 'run';
        S(1).detail = fill(defs[1].detail, { llm: this.state.llm });
        this.scrollPet();
        const [job] = await Promise.all([jobP, this.wait(ms(1))]);
        if (!job || !job.ok) throw new Error((job && job.error) || '生成失败');
        const r = job.result || {};
        const n = (r.steps || []).length;
        const title = r.title || text;
        S(1).state = 'done';
        S(1).detail = defs[1].done_detail || '模型返回记号谱';
        this.scrollPet();

        // ③ 曲谱
        S(2).state = 'run';
        this.scrollPet();
        await this.wait(ms(2));
        S(2).state = 'done';
        S(2).detail = fill(defs[2].done_detail, { commands: n, title });
        this.scrollPet();

        // ④ MCP：只演动画，四步全部打勾之后才起播
        S(3).state = 'run';
        let hw = { playing: false, ports: [] };
        try { hw = await this.api('/api/hw/state'); } catch (e) {}
        S(3).detail = hw && hw.playing
          ? fill(T.mcp_live, { port: hw.port || '串口' })
          : (hw && hw.ports && hw.ports.length
            ? fill(T.mcp_try, { ports: (hw.ports || [])
                .map((x) => (x && x.device) || x)
                .filter(Boolean)
                .join(' / ') })
            : (T.mcp_none || '未检测到串口：当前为试听模式'));
        this.scrollPet();
        await this.wait(ms(3));
        S(3).state = 'done';
        this.scrollPet();

        const idle = this.isIdle();
        await this.loadLibrary();
        if (r.title && idle) this.play(r.title);

        await this.wait(200);
        view.text = fill(T.final, {
          title: title,
          hits: n,
          jianpu: r.jianpu || '',
        });
        this.scrollPet();
        if (r.title && !idle) this.petSay(T.keep_playing || '已经收进曲库了，正在放的那首不受影响。');
      } catch (e) {
        const msg = String((e && e.message) || e || '').replace(/^Error:\s*/, '');
        const running = view.steps.find((s) => s.state === 'run');
        if (running) running.state = 'fail';
        view.text = fill(T.not_understood || '这段我没读懂：{error}', { error: msg });
        this.scrollPet();
      } finally {
        this.petBusy = false;
      }
    },

    // ─────────────── 互动模式：手势敲钟 ───────────────
    async gestureStart() {
      if (this.gestureOn) return;
      this.gestureErr = '';
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        this.gestureErr = '这个浏览器不给用摄像头：换 Chrome / Edge，或用 https / localhost 打开。';
        return;
      }
      this.gestureOn = true;
      this.gestureState = 'ready';
      this.gestureHint = '正在打开摄像头…';
      try {
        const stream = await navigator.mediaDevices.getUserMedia({
          video: { width: { ideal: 1280 }, height: { ideal: 720 }, facingMode: 'user' },
          audio: false,
        });
        const v = this.$refs.gvideo;
        v.srcObject = stream;
        await v.play();
        if (!this.gestureSteps.length) await this.loadGestureSong();
        await this.gestureLoadModel();
        this.gestureHint = '把手抬到画面上方，然后落下来敲第一下';
        this.gestureLoop();
      } catch (e) {
        this.gestureErr = '打开失败：' + (e && e.message ? e.message : e) + '（检查摄像头是否被别的程序占用、权限是否允许）';
        this.gestureStop();
      }
    },

    async gestureLoadModel() {
      if (this._gdetector) return;
      const mod = await import('/static/vendor/mediapipe/vision_bundle.mjs');
      const fileset = await mod.FilesetResolver.forVisionTasks('/static/vendor/mediapipe/wasm');
      const opts = {
        baseOptions: { modelAssetPath: '/static/models/hand_landmarker.task', delegate: 'GPU' },
        runningMode: 'VIDEO',
        numHands: 1,
        minHandDetectionConfidence: 0.5,
        minHandPresenceConfidence: 0.5,
        minTrackingConfidence: 0.5,
      };
      try {
        this._gdetector = await mod.HandLandmarker.createFromOptions(fileset, opts);
      } catch (e) {
        // 有些显卡/驱动不给用 GPU，退回 CPU
        opts.baseOptions.delegate = 'CPU';
        this._gdetector = await mod.HandLandmarker.createFromOptions(fileset, opts);
      }
    },

    gestureLoop() {
      const v = this.$refs.gvideo;
      const c = this.$refs.gcanvas;
      if (!v || !c) return;
      const tick = () => {
        if (!this.gestureOn) return;
        this._graf = requestAnimationFrame(tick);
        const now = performance.now();
        if (now - this._glast < 33) return;      // ~30fps 就够，省 CPU
        this._glast = now;
        if (v.videoWidth && c.width !== v.videoWidth) {
          c.width = v.videoWidth;
          c.height = v.videoHeight;
        }
        let hands = [];
        try {
          const res = this._gdetector.detectForVideo(v, now);
          hands = (res && res.landmarks) || [];
        } catch (e) {
          return;
        }
        this.gestureUpdate(hands);
        this.gestureDraw(hands, c);
      };
      this._graf = requestAnimationFrame(tick);
    },

    gestureUpdate(hands) {
      if (this.gestureState === 'done') return;
      const lm = hands && hands[0];
      if (!lm) {
        this.gestureHint = '看不到手：把整只手放进画面里，别离得太远';
        return;
      }
      // 手腕(0) 与中指根(9) 的平均高度，比单点稳
      const raw = (lm[0].y + lm[9].y) / 2;
      // 指数平滑，手抖不会连着触发
      this._gy = this._gy ? this._gy * 0.6 + raw * 0.4 : raw;
      const y = this._gy;
      this.gestureY = y;
      const now = performance.now();
      if (this.gestureState === 'ready') {
        if (y < this.gestureHigh) {
          this.gestureState = 'armed';
          this._garmedAt = now;
          this._garmedY = y;
          this.gestureHint = '抬到位了 — 往下落，敲！';
        } else {
          this.gestureHint = '把手抬到画面上方那条虚线以上';
        }
      } else if (this.gestureState === 'armed') {
        // 落下判据：低于"落手线"，且比抬手那一刻至少低 10% 画面高（防抖、防小抖动误触）
        const mustDrop = Math.max(this.gestureLow, (this._garmedY || 0) + 0.10);
        if (y > mustDrop && now - (this._gcooldown || 0) > 320) {
          this._gcooldown = now;
          this.gestureState = 'ready';
          this.gestureHit();
        }
      }
    },

    gestureHit() {
      if (!this.gestureSteps.length) {
        this.gestureHint = '先在右边选一首曲子';
        return;
      }
      if (this.gestureIndex >= this.gestureSteps.length) {
        this.gestureDone();
        return;
      }
      const step = this.gestureSteps[this.gestureIndex];
      (step.channels || []).forEach((ch) => {
        const a = this._gnote[ch] || (this._gnote[ch] = new Audio('/api/note?ch=' + ch));
        try { a.currentTime = 0; a.play().catch(() => {}); } catch (e) {}
      });
      this.gestureIndex += 1;
      this.gestureFlash = true;
      clearTimeout(this._gflashTimer);
      this._gflashTimer = setTimeout(() => (this.gestureFlash = false), 260);
      if (this.gestureIndex >= this.gestureSteps.length) this.gestureDone();
      else this.gestureHint = '敲了 ' + step.text + ' — 手抬回上方，继续';
    },

    gestureDone() {
      this.gestureState = 'done';
      this.gestureHint = '整首敲完了！想再来一遍点「重新开始」';
    },

    gestureDraw(hands, c) {
      const ctx = c.getContext('2d');
      if (!ctx) return;
      const w = c.width, h = c.height;
      ctx.clearRect(0, 0, w, h);

      // 摄像头画面自己画：按原始比例完整铺进 canvas（镜像），不再被 CSS 裁切
      const v = this.$refs.gvideo;
      if (v && v.videoWidth) {
        ctx.save();
        ctx.translate(w, 0);
        ctx.scale(-1, 1);
        ctx.drawImage(v, 0, 0, w, h);
        ctx.restore();
      }
      // 两条阈值线
      const line = (y, color, text) => {
        ctx.save();
        ctx.setLineDash([10, 8]);
        ctx.strokeStyle = color;
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.moveTo(0, y * h);
        ctx.lineTo(w, y * h);
        ctx.stroke();
        ctx.setLineDash([]);
        ctx.fillStyle = color;
        ctx.font = '16px "Microsoft YaHei UI", sans-serif';
        ctx.fillText(text, 12, y * h - 8);
        ctx.restore();
      };
      line(this.gestureHigh, 'rgba(240,217,164,0.85)', '抬到这里以上');
      line(this.gestureLow, 'rgba(120,220,205,0.8)', '落到这里以下');
      // 手部关键点（画面是镜像的，x 要反过来）
      const lm = hands && hands[0];
      if (!lm) return;
      ctx.save();
      ctx.fillStyle = 'rgba(240,217,164,0.9)';
      lm.forEach((pt) => {
        ctx.beginPath();
        ctx.arc((1 - pt.x) * w, pt.y * h, 3.2, 0, Math.PI * 2);
        ctx.fill();
      });
      const y = ((lm[0].y + lm[9].y) / 2) * h;
      ctx.beginPath();
      ctx.arc((1 - lm[0].x) * w, y, 12, 0, Math.PI * 2);
      ctx.strokeStyle = this.gestureState === 'armed' ? '#f0d9a4' : '#7fd6c4';
      ctx.lineWidth = 3;
      ctx.stroke();
      ctx.restore();
    },

    gestureStop() {
      if (this._graf) cancelAnimationFrame(this._graf);
      this._graf = 0;
      const v = this.$refs.gvideo;
      if (v && v.srcObject) {
        v.srcObject.getTracks().forEach((t) => t.stop());
        v.srcObject = null;
      }
      if (this._gdetector && this._gdetector.close) {
        try { this._gdetector.close(); } catch (e) {}
        this._gdetector = null;
      }
      this.gestureOn = false;
      this.gestureState = 'off';
      this.gestureHint = '开启摄像头后，把手抬到画面上方试试';
    },

    gestureReset() {
      this.gestureIndex = 0;
      this._gcooldown = 0;
      this._gy = 0;
      this.gestureY = 0;
      this.gestureState = this.gestureOn ? 'ready' : 'off';
      this.gestureHint = this.gestureOn ? '手抬到上方，重新开始' : '开启摄像头后，把手抬到画面上方试试';
    },

    gestureDemo() {
      if (!this.gestureSteps.length) { this.loadGestureSong(); return; }
      if (this.gestureIndex >= this.gestureSteps.length) this.gestureIndex = 0;
      this.gestureHit();
    },

    async loadGestureSong() {
      const name = this.gestureSong || (this.current && this.current.name) || (this.library[0] && this.library[0].name);
      if (!name) { this.gestureSteps = []; return; }
      try {
        const d = await this.api('/api/song?name=' + encodeURIComponent(name));
        const LABEL = { 1: '4', 2: '3', 3: '2', 4: '1', 5: ',7', 6: ',6', 7: ',5',
                        11: '5', 12: '6', 13: '7', 14: "1'", 15: "2'", 16: "3'" };
        const steps = (d.steps || []).map((cmds) => {
          const chs = [];
          (cmds || []).forEach((c) => (c.channels || []).forEach((ch) => chs.push(ch)));
          return { channels: chs, text: chs.length ? chs.map((ch) => LABEL[ch] || ('ch' + ch)).join('+') : '·' };
        });
        this.gestureSteps = steps;
        this.gestureIndex = 0;
        this.gestureState = this.gestureOn ? 'ready' : 'off';
        this.gestureHint = this.gestureOn ? '手抬到上方，开始敲' : '开启摄像头后，把手抬到画面上方试试';
      } catch (e) {
        this.gestureSteps = [];
      }
    },

    onKey(e) {
      const tag = (e.target.tagName || '').toLowerCase();
      if (tag === 'textarea' || tag === 'input') return;
      if (e.code === 'Space') { e.preventDefault(); this.toggle(); }
      else if (e.code === 'ArrowRight') this.next();
      else if (e.code === 'ArrowLeft') this.prev();
    },
  },
}).mount('#app');
