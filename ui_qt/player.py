"""音频播放：一层薄封装，界面只跟这里打交道。

优先用 QtMultimedia（支持拖动进度条、时长、暂停）；
如果这台机器缺多媒体后端（QMediaPlayer 报错），自动退回 winsound：
    - 还能整首播放/停止，只是不能拖动进度（进度条仍按时间走，靠定时器估算）。
"""

from __future__ import annotations

import time
from pathlib import Path

from PyQt5.QtCore import QObject, QTimer, pyqtSignal

try:
    from PyQt5.QtCore import QUrl
    from PyQt5.QtMultimedia import QMediaContent, QMediaPlayer
    _HAS_QT_MEDIA = True
except Exception:  # pragma: no cover - 只有缺多媒体模块时才会走到
    _HAS_QT_MEDIA = False

try:
    import winsound
    _HAS_WINSOUND = True
except Exception:  # pragma: no cover - 非 Windows
    _HAS_WINSOUND = False


class Player(QObject):
    """播放器状态机。

    信号：
        position(int ms)  当前进度
        duration(int ms)  总时长
        state(str)        'playing' / 'paused' / 'stopped'
    """

    position = pyqtSignal(int)
    duration = pyqtSignal(int)
    state = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.path: Path | None = None
        self._total = 0
        self._started = 0.0        # winsound 兜底时的起播时刻
        self._mode = "stopped"

        self._backend = "none"
        if _HAS_QT_MEDIA:
            self._qt = QMediaPlayer(self)
            self._qt.setNotifyInterval(100)
            self._qt.positionChanged.connect(self._on_pos)
            self._qt.durationChanged.connect(self._on_dur)
            self._qt.stateChanged.connect(self._on_state)
            self._backend = "qt"
        else:
            self._tick = QTimer(self)
            self._tick.setInterval(200)
            self._tick.timeout.connect(self._estimate)

    # ------------------------------------------------------------ 状态

    @property
    def total(self) -> int:
        return self._total

    @property
    def playing(self) -> bool:
        return self._mode == "playing"

    def current(self) -> int:
        """当前播放位置（毫秒）。"""
        if self._backend == "qt":
            return self._qt.position()
        if self._mode == "playing":
            return min(self._total, int((time.monotonic() - self._started) * 1000))
        return 0

    # ------------------------------------------------------------ 控制

    def load(self, path: str | Path, autoplay: bool = True) -> None:
        """切换曲目。会先停掉上一首，保证同一时刻只有一首在响。"""
        path = Path(path)
        self.stop()
        self.path = path
        if self._backend == "qt":
            self._qt.setMedia(QMediaContent(QUrl.fromLocalFile(str(path))))
            if autoplay:
                self._qt.play()
        elif _HAS_WINSOUND and autoplay:
            try:
                winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_ASYNC)
                self._started = time.monotonic()
                self._mode = "playing"
                self.state.emit("playing")
                self._tick.start()
            except RuntimeError:
                pass

    def toggle(self) -> None:
        """播放/暂停。"""
        if self._backend == "qt":
            if self._qt.state() == QMediaPlayer.PlayingState:
                self._qt.pause()
            else:
                if self._qt.media().isNull() and self.path:
                    self._qt.setMedia(QMediaContent(QUrl.fromLocalFile(str(self.path))))
                self._qt.play()
        else:
            # winsound 没有暂停，只能停/从头放
            if self._mode == "playing":
                self.stop()
            elif self.path:
                self.load(self.path)

    def stop(self) -> None:
        if self._backend == "qt":
            self._qt.stop()
        else:
            if _HAS_WINSOUND:
                try:
                    winsound.PlaySound(None, winsound.SND_PURGE)
                except RuntimeError:
                    pass
            if hasattr(self, "_tick"):
                self._tick.stop()
            self._mode = "stopped"
            self.state.emit("stopped")

    def seek(self, ms: int) -> None:
        if self._backend == "qt":
            self._qt.setPosition(max(0, int(ms)))
        else:
            # 兜底后端不支持跳转，只更新估算起点（体验上相当于重新计时）
            self._started = time.monotonic() - ms / 1000.0
            self.position.emit(ms)

    # ------------------------------------------------------------ 内部回调

    def _on_pos(self, ms: int) -> None:
        self.position.emit(ms)

    def _on_dur(self, ms: int) -> None:
        self._total = max(0, ms)
        self.duration.emit(self._total)

    def _on_state(self, st) -> None:
        mode = {
            QMediaPlayer.PlayingState: "playing",
            QMediaPlayer.PausedState: "paused",
            QMediaPlayer.StoppedState: "stopped",
        }.get(st, "stopped")
        self._mode = mode
        self.state.emit(mode)

    def _estimate(self) -> None:
        pos = self.current()
        self.position.emit(pos)
        if pos >= self._total:
            self.stop()
