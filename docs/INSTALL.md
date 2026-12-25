# 在 Windows 上安装喵之一手

[返回首页](../README.md) · [下载项目 ZIP](https://github.com/austinzheguo/miao-yi-shou/archive/refs/heads/main.zip) · [双击安装](#双击安装) · [手动安装](#手动安装) · [模型文件](#模型文件) · [常见问题](#常见问题)

首次安装需要联网。安装完成后，何切、本地对战和示例题均可离线使用。无需购买服务、配置 API Key、登录雀魂或安装 Miai Riichi Viewer。

## 环境准备

| 项目 | 要求 | 如何确认 |
| --- | --- | --- |
| 系统 | Windows x64 | Windows 设置 → 系统 → 系统信息 → 系统类型。当前加载的是 Windows x64 原生库。 |
| 显卡 | NVIDIA，计算能力 8.0 或更高，驱动兼容 CUDA 12.8 版 PyTorch | 在任务管理器的「性能 → GPU」查看完整型号，再查 [NVIDIA 计算能力表](https://developer.nvidia.com/cuda/gpus)。有双显卡时检查独立显卡。 |
| Python | CPython 3.12，64 位 | 运行 `py -3.12 --version` 或 `python --version`。3.11 和 3.13 无法直接使用本项目的 cp312 扩展。 |
| 网络和磁盘 | 需访问 GitHub、PyPI 和 PyTorch 下载站 | 首次下载中最大的文件约 2.75 GB。项目盘和系统临时目录都要留出解压空间，建议预留 12 GB 以上。 |

**没有 Python 3.12？** 可以用 [Python 官方安装管理器](https://www.python.org/downloads/windows/) 安装 3.12，安装管理器支持时运行 `py install 3.12`。也可从 [Python 3.12.10 发布页](https://www.python.org/downloads/release/python-31210/) 选择 **Windows installer (64-bit)**。使用传统安装器时勾选添加到 PATH，保留 Python Launcher。安装后重新打开终端。

**已有 Python？** 在 PowerShell 中运行下列命令。结果应含 `3.12` 和 `64`。若系统只提供 `python`，且它就是 3.12 x64，可把本页的 `py -3.12` 换成 `python`。

```powershell
py -3.12 -c "import sys, struct; print(sys.version); print(struct.calcsize('P') * 8)"
```

> [!IMPORTANT]
> 本版走 NVIDIA CUDA 推理。只有 CPU、AMD 或 Intel 显卡的电脑，以及计算能力低于 8.0 的显卡，暂时无法完整运行。本项目的自动安装路径使用 [PyTorch 2.11.0 的 CUDA 12.8 预编译版](https://pytorch.org/get-started/previous-versions/)。先检查[显卡驱动](https://www.nvidia.com/Download/index.aspx)，通常无需自行编译 PyTorch 或安装完整的 CUDA Toolkit。

## 双击安装

1. [下载最新版](https://github.com/austinzheguo/miao-yi-shou/archive/refs/heads/main.zip)，右键选择「全部提取」。建议使用较短、可写的本地目录，例如 `D:\Games\miao-yi-shou`。打开能看到 `server.py` 和两个批处理文件的那一层。不要在压缩包内直接运行。
2. 双击 **`安装喵之一手.bat`**。它优先使用当前项目的 `.venv`，否则寻找 `py -3.12` 或 `python` 来创建环境。Python 依赖只安装到项目内。脚本会安装 CUDA 版 PyTorch、检查显卡、安装其余依赖、下载模型和运行库，再校验并测试推理。
3. 等待窗口出现 **「推理自检通过」** 和 **「安装检查完成」**。首次下载 PyTorch 可能需要几分钟。底层日麻组件输出的免费开源提示属于正常信息。下载中断可重新运行，已验证的本机模型会复用。未下载完的文件可能从头下载。
4. 双击 **`启动喵之一手.bat`**。平时只需这一步。服务默认在 [127.0.0.1:8765](http://127.0.0.1:8765/) 打开，若已占用，以启动器打开的地址为准。使用时保留服务窗口，结束时在窗口按 `Ctrl+C`。

### 先试首页这一手

打开「牌谱复盘 → 导入」，选中解压目录里的 [`docs\examples\east-1-turn-9.json`](examples/east-1-turn-9.json)，也可以直接把这个 JSON 文件拖到牌桌。它只保存演示牌局的起始信息和走到第 9 巡的动作，答案由本机模型计算。

- **还原牌面**　东一局，自己是庄家，桌上还剩 37 枚，对家已立直。
- **检查解析**　选一索后打开「决策分析 → 试切」。本版首选切西，权重约 61.4%。再试切八索，查看向听变化。无需等满 200 组才能看建议。
- **检查对战**　点「接管」，展开「即时提示」。在这手示例中实际切出一索会进入和了结算，可以用「错题何切」返回第 9 巡。
- **检查推演**　保持题目打开，进度会逐步到 200 组。推演含随机采样，净点和放铳次数不必与截图完全相同。

[回看截图与这手牌的分析](../README.md) · [功能说明](GUIDE.md)

## 手动安装

已按上面双击安装成功的用户可跳过本节。在项目目录打开 PowerShell，以下命令逐行执行，前一步报错时先排错。全程不需要激活环境或更改 PowerShell 执行策略。

### 1. 创建本机环境

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip --version
```

### 2. 先安装 CUDA 版 PyTorch，再安装应用依赖

```powershell
.\.venv\Scripts\python.exe -m pip install --no-cache-dir torch==2.11.0+cu128 --index-url https://download.pytorch.org/whl/cu128
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -c "import torch; print(torch.__version__, torch.version.cuda, torch.cuda.is_available()); print(torch.cuda.get_device_name(), torch.cuda.get_device_capability()) if torch.cuda.is_available() else None"
```

正常输出包含 `2.11.0+cu128`、`12.8` 和 `True`。例如 RTX 3070 的计算能力显示为 `(8, 6)`。`pip check` 应报告 `No broken requirements found.`。

### 3. 单独下载模型与原生运行库

```powershell
.\.venv\Scripts\python.exe install_miai.py
```

脚本从作者的固定版本下载，核对安装包与每个核心文件的 SHA-256，保留引擎及模型许可。已有文件与指定版本冲突时会停止，保留原文件。只能通过浏览器下载时，按下方表格手动放置文件。

## 模型文件

**Miai C 是四人权重配上策略 C。** 程序会传入 `players=4` 和 `bot="C"`。无需重命名权重、修改 `mikiri.json` 或寻找文件名带 C 的模型。

| [官方 v2612 发布页](https://github.com/nanomena/mikiri/releases/tag/v2612) | 文件用途和放置方法 |
| --- | --- |
| [Mikiri-2612-win-x64.zip](https://github.com/nanomena/mikiri/releases/download/v2612/Mikiri-2612-win-x64.zip) · 约 1.15 MB | 解压，进入里面的同名文件夹，把 `libmikiri_c.dll`、`mikiri-cli.exe`、`mikiri.json` 和 `LICENSE` 复制到下方目录。 |
| [riichi-4p-2612.safetensors](https://github.com/nanomena/mikiri/releases/download/v2612/riichi-4p-2612.safetensors) · 约 51.5 MB | 原样保存。`riichi-3p-2612` 用于三人麻将，`riichi-4p-H-2612` 是另一份四人权重，两者均与本版校验值不符。 |
| [MODEL-LICENSE.txt](https://github.com/nanomena/mikiri/releases/download/v2612/MODEL-LICENSE.txt) | 与模型放在一起，保留作者及许可说明。 |
| [SHA256SUMS](https://github.com/nanomena/mikiri/releases/download/v2612/SHA256SUMS) | 可选。用于手动核对发布文件，解压后的运行文件校验值见 [miai_files.py](../miai_files.py)。 |

```text
miao-yi-shou/
├── 启动喵之一手.bat
├── 安装喵之一手.bat
├── server.py
├── .venv/
└── weights/
    └── miai-c-2612/
        ├── libmikiri_c.dll
        ├── mikiri-cli.exe
        ├── mikiri.json
        ├── riichi-4p-2612.safetensors
        ├── LICENSE
        └── MODEL-LICENSE.txt
```

四个核心文件应直接位于 `miai-c-2612` 下。注意检查 Windows 是否隐藏了文件扩展名，目录中不应再嵌套一层 `Mikiri-2612-win-x64`。

### 4. 离线自检与启动

```powershell
.\.venv\Scripts\python.exe install_miai.py --check
.\.venv\Scripts\python.exe install_windows.py --check
.\启动喵之一手.bat
```

第一条只核对四个文件。第二条还检查当前显卡、依赖关系、原生库加载及真实的四人推理。两项检查都不会登录雀魂或读取历史牌谱。

## 个人牌谱与账号

- 练习示例、随机何切、全局对战都不需要账号。已有牌谱可以从[文件或报告导入](GUIDE.md#已有检讨报告或文件)。
- 要启用个人图表，先关掉已启动的本机服务。在项目目录的 PowerShell 中设置本人雀魂的**数字账号编号**后，从同一个窗口启动。可选昵称用于训练档案，建议固定使用同一昵称。
- 此处只填写编号和昵称。邮箱、密码、验证码均不属于配置项。下列环境变量仅对当前终端和它启动的应用生效。

```powershell
$env:MIAO_ACCOUNT_ID = Read-Host "本人雀魂数字账号编号"
$env:MIAO_NICKNAME = Read-Host "训练昵称（可留空）"
.\启动喵之一手.bat
```

图表、动态训练需要本机已有对应玩家、房间和座位可核实的牌谱。固定课题还需要匹配的本机索引。公开源码不附带私人题库或独立的「玉南批量补谱」客户端。缺少该客户端时请使用手动导入，详见[账号同步说明](ACCOUNT_SYNC.md)。

## 常见问题

| 现象 | 建议按顺序排查 |
| --- | --- |
| 双击后提示找不到 Python，或跳转应用商店 | 确认已安装 64 位 3.12。重新打开终端，执行 `py -3.12 --version`。若只有 `python` 可用，确认版本后按手动步骤创建环境。 |
| `No matching distribution` 或 `not a supported wheel` | 核对系统是 Windows x64，`.\.venv\Scripts\python.exe --version` 输出 3.12。若环境从其他电脑复制而来，按下方方法重建。 |
| `torch.cuda.is_available()` 返回 `False` | 检查显卡型号、驱动和 `torch.version.cuda`。若输出 `None`，在项目环境中重新执行第 2 步指定 CUDA 版的命令。驱动更新后重启电脑。 |
| 下载超时或校验失败 | 检查报错的文件来自哪个下载站。模型可使用上方的官方直链。把冲突文件移到模型目录外备份，再重试。不要跳过校验。 |
| 模型已下载，仍提示找不到或无法加载 DLL | 先用 `install_miai.py --check` 区分文件问题和加载问题。检查是否多套一层目录，再确认 Python 位数和 NVIDIA 驱动。 |
| `127.0.0.1` 拒绝连接，或打开的是旧页面 | 保留启动窗口并查看最后几行提示。关闭旧版后用当前文件夹的启动脚本重新打开，按 `Ctrl+F5`。油猴脚本更新地址固定使用 8765 端口。 |
| 能出题，但训练显示原谱不足 | 这是个人训练样本的状态。先用首页示例确认模型可用，再导入并核实自己的玉南牌谱。普通何切与全局可以直接使用。 |

## 更新与备份

1. 关闭本机服务，备份旧目录的 `replays/` 和 `.local/`（若存在）。前者包含原谱、索引和训练数据库。保留浏览器中本机地址的站点数据，错题本等记录随浏览器用户和端口保存。
2. ZIP 用户将新版解压到**单独目录**，不要直接覆盖旧目录。可以复制已校验的 `weights/miai-c-2612/` 以节省下载时间。在新目录运行安装脚本，重新创建 `.venv`。
3. 保持服务关闭，将已备份的个人数据复制到全新的空目录。已有同名数据库时先各自备份，避免覆盖。启动后核对牌谱数量与训练进度，再处理旧目录。
4. 仅环境损坏时，先关闭程序，把 `.venv` 改名为 `.venv-backup`，再运行安装脚本。保留 `replays/`、`.local/` 和 `weights/`。

## 开发与测试

安装完成后在项目根目录运行。完整测试需要本机模型和 CUDA，前端测试另需支持 `node --test` 的 Node.js。

```powershell
$env:MIAI_GPU_TESTS = "1"
.\.venv\Scripts\python.exe -B -m unittest discover -s tests
node --test (Get-ChildItem -File tests -Filter '*.cjs').FullName
```

牌面和图标已预构建。重新生成分别运行 `node scripts/build_sumi_tiles.mjs` 与 `node scripts/build_brand.mjs`。图标脚本另需带 librsvg 的 FFmpeg。

[Miai Mahjong by nanomena](https://riichi.miai.moe/) · [Mikiri v2612](https://github.com/nanomena/mikiri/releases/tag/v2612) · [来源与许可](../NOTICE.md)
