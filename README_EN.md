# 喵之一手 · Miao Yi Shou

[中文](README.md) · [日本語](README_JA.md) · [Download ZIP](https://github.com/austinzheguo/miao-yi-shou/archive/refs/heads/main.zip) · [Installation guide in Chinese](docs/INSTALL.md)

A local four-player riichi mahjong trainer. Practice discard decisions, take over a position against three bots, or replay a mistake from the hand summary. The interface is in Chinese. All modes use Miai C 2612.

![A turn-nine defense problem from the included practice game](docs/screenshots/today514.jpg)

In **v5.15.0**, play an East-only or East–South match against three bots. Switch between competitive and guided play without restarting. Tile sounds and Japanese calls have separate controls. Completed matches are saved locally. Open **牌谱复盘 → 本地 AI 对战 → 整场回放** to [replay a decision](docs/screenshots/replay.jpg) or jump to a marked mistake.

## Windows setup

1. Check for **Windows x64, 64-bit Python 3.12 and an NVIDIA GPU with [compute capability](https://developer.nvidia.com/cuda/gpus) 8.0 or higher**. The driver must support PyTorch with CUDA 12.8. Install [Python](https://www.python.org/downloads/windows/) with the launcher or add it to PATH.
2. Extract the entire ZIP. Run **`安装喵之一手.bat`** in the folder containing `server.py`. The installer creates a local virtual environment, installs PyTorch and the app dependencies, downloads the [official Mikiri runtime and Miai model](https://github.com/nanomena/mikiri/releases/tag/v2612), checks file hashes and runs a test decision on the GPU. PyTorch alone is about 2.75 GB.
3. After `推理自检通过` appears, run **`启动喵之一手.bat`**. Keep the console open while you play. The browser opens on localhost.
4. Drag [`docs/examples/east-1-turn-9.json`](docs/examples/east-1-turn-9.json) onto the table. Choose a discard, open `决策分析 → 试切` to explore alternatives, then click `接管` to play from that turn. No Mahjong Soul account is needed.

For an offline check, run `.\.venv\Scripts\python.exe install_windows.py --check` in PowerShell. The required model is `riichi-4p-2612.safetensors`. The application selects bot C at runtime. The 3-player and 4-player H weights are incompatible.

The source tree excludes model binaries, private games, credentials and the optional external account sync client. Back up `replays/` and `.local/` before updating. [Miai Mahjong by nanomena](https://riichi.miai.moe/) · [Credits and licenses](NOTICE.md)

The replay library now offers recovery, private match backups and public action summaries. Only verified decisions count toward review scores. [Upgrade notes](CHANGELOG.md).

Use 今日训练 for practice, 牌谱复盘 for replays, 实战模拟 for matches and 我的进步 for progress. Switch from 简洁 to 专业 for full decision details. Sound settings, tile artwork and sync are under 设置.
