"""PyQt5 桌面界面（编钟智能体）。

模块划分：

- ``theme``    配色、字体与全局 QSS
- ``widgets``  自绘控件（卡片、导航、曲目行、角色横幅、播放条、手绘图标）
- ``library``  曲库读写与音频缓存（复用 ``bianzhong`` 的报文/仿真能力）
- ``player``   播放封装（QMediaPlayer，缺多媒体时退化为 winsound）
- ``window``   主窗口与各页面，把「生成 → 播放」的链路接到界面上

入口见仓库根目录的 ``main_qt.py``。
"""
