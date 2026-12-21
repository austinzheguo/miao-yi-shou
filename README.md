# <img src="static/brand/miao-64.png" width="40" alt=""> 喵之一手 · v5.10.2

四人日麻的本地训练工具。何切、对战、逐巡复盘和模拟推演共用 Miai C 2612。可以在牌谱里点「错题何切」，回到当时的牌桌，先独立作答，再对照解释。

[使用说明](docs/GUIDE.md) · [两周训练计划](docs/ADAPTIVE_PLAN.md) · [账号同步](docs/ACCOUNT_SYNC.md) · [来源与许可](NOTICE.md) · [English](README_EN.md) · [日本語](README_JA.md)

![白瓷彩绘的 37 种牌面，含三张赤五](docs/tiles-preview.png)

## 功能

- **何切训练**　试切比较向听、进张与安全牌，查看牌河高亮和错因。两周计划根据本机已核实的最近 200 场玉南和答题表现调整。
- **全局对战**　三名电脑默认魂天难度。小局结算后可以按巡回看分歧，也可以从当巡接管牌局。
- **牌谱复盘**　按开局时间倒序排列，展示操作分、运气分和逐巡建议。图表诊断显示 38 项指标、移动平均和参考线。
- **模拟推演**　小局与终局各按 200 组有效配对统计。推演结果与模型的动作偏好分开显示。
- **界面**　默认使用白瓷彩绘，另有颜体多宝塔、靛蓝白瓷、青瓷原版和本地导入。网页、Windows 图标和油猴脚本统一使用猫爪与赤五筒。

## 从源码启动

本版使用 Windows x64、Python 3.12、支持 CUDA 的 PyTorch 2.11 和计算能力 8.0 或更高的 NVIDIA 显卡。旧版的 Prism 安装方式只适用于 [v4.7.1 源码](https://github.com/austinzheguo/konten-dojo-prism/tree/eba564d01097d91051e61c558971574892593b0c)。

1. 在项目根目录打开 PowerShell，创建本机环境并安装依赖。请选用与显卡驱动兼容的 CUDA 版 PyTorch。

   ```powershell
   py -3.12 -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   .\.venv\Scripts\python.exe -c "import torch; print(torch.cuda.is_available())"
   ```

2. 从 [Miai](https://riichi.miai.moe/) 和 [Mikiri v2612](https://github.com/nanomena/mikiri/tree/v2612) 项目按各自许可另行准备匹配的模型和运行库。仓库不含这些文件。四个文件都放在 `weights/miai-c-2612/` 下。

   ```text
   libmikiri_c.dll
   mikiri-cli.exe
   mikiri.json
   riichi-4p-2612.safetensors
   ```

3. 在根目录校验文件并启动。校验值见 [miai_review.py](miai_review.py)。如果要启用个人图表，请在启动前将环境变量 `MIAO_ACCOUNT_ID` 设为本人雀魂账号的数字编号。可选的 `MIAO_NICKNAME` 用于训练档案。请勿在这些变量中填写密码。

   ```powershell
   .\.venv\Scripts\python.exe -c "import miai_review; miai_review.check_engine()"
   .\启动喵之一手.bat
   ```

本机服务默认使用 [127.0.0.1:8765](http://127.0.0.1:8765/)。端口被占用时，以启动器打开的地址为准。

## 本机数据与可选组件

- 首次使用可以从「牌谱」手动导入自己的对局。仓库保留训练模板和匿名讲解，未附带个人对局、原题索引、逐巡缓存或训练成绩。固定实战题需要对应的本机原谱和索引。
- [雀魂增量同步](docs/ACCOUNT_SYNC.md) 还需要独立的「玉南批量补谱」组件，仓库未附带该组件。没有组件时仍可手动导入牌谱。
- 更新前请关闭服务并备份 `replays/` 和 `.local/`。保留原浏览器站点数据。不应把模型、登录信息、牌谱或训练数据库提交到仓库。

## 开发与验证

牌面和图标已预先构建。重新生成牌面运行 `node scripts/build_sumi_tiles.mjs`，重新生成图标运行 `node scripts/build_brand.mjs`。图标构建需要带 librsvg 的 FFmpeg。

完整的对战测试需要本机模型和 CUDA。同步测试使用模拟数据，无需登录雀魂。

```powershell
$env:MIAI_GPU_TESTS = "1"
.\.venv\Scripts\python.exe -B -m unittest discover -s tests
node --test (Get-ChildItem -File tests -Filter '*.cjs').FullName
```

本项目基于 iqichen 的魂天道场独立改编。代码、素材与外部组件的来源和许可见 [NOTICE.md](NOTICE.md)。
