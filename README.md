<p align="center">
  <img src="static/brand/miao.png" width="88" height="88" alt="猫爪、立直棒与赤五筒">
</p>

<h1 align="center">喵之一手</h1>

<p align="center"><strong>从一手何切开始，打完这局，再回到犹豫的那一巡。</strong><br>
四人日麻训练与牌谱复盘　·　Miai C 2612　·　v5.12.0</p>

<p align="center">
  <a href="https://github.com/austinzheguo/miao-yi-shou/archive/refs/heads/main.zip"><strong>下载最新版 ZIP</strong></a>　·　
  <a href="docs/INSTALL.md"><strong>安装与排错</strong></a>　·　
  <a href="docs/GUIDE.md">使用说明</a>　·　
  <a href="README_EN.md">English</a>　·　
  <a href="README_JA.md">日本語</a>
</p>

**东一局，第 9 巡。** 你是庄家，手里一向听，对家立直，没有一张现物。切一索、八索、西还是中？

[![何切练习，东一局第 9 巡，无现物时从一索、八索、西和中里选择](docs/screenshots/puzzle.png)](docs/screenshots/puzzle.png)

<details>
<summary><strong>想好再点开　·　看 Miai C 怎么选，比较 200 组推演</strong></summary>

这一巡 Miai C 首选切西，策略权重为 **61.4%**。这个数字表示模型对动作的偏好。判断放铳风险，还得看当巡信息和推演结果。

| 试切 | 打完后的牌形 | 本次 200 组中的放铳次数 | 平均净点 |
| --- | --- | ---: | ---: |
| 一索 | 两向听，5 种 14 枚进张 | 23 | −2,118 |
| 西 | 两向听，5 种 14 枚进张 | 13 | −1,858 |

两种切法都要拆对子，也都退到两向听。**既然速度相同，哪张牌能避开更多听牌形？** 西是字牌，不会放铳给顺子听牌。一索还可能撞上二三索的两面。两张牌都没有被确认安全，仍要留意单骑和双碰。

再试切八索，看看保住一向听需要承担什么风险。在「为什么 · 试切」里点手牌就能换方案，原来的作答成绩会保留。

![试切一索与西，比较两组进张、牌河、对手压力和 200 组推演](docs/screenshots/compare.png)

同一组候选共用采样牌山。表中数字来自这一次运行，重新推演会有波动，200 组仍可能无法可靠区分候选。讲解依据可见牌和规则生成，不能还原模型内部思路。

</details>

## 在自己的电脑上试一手

**Windows x64 · Python 3.12 x64 · NVIDIA 显卡，计算能力 ≥ 8.0**

先[核对显卡](https://developer.nvidia.com/cuda/gpus)并安装驱动。首次安装需要联网，CUDA 版 PyTorch 约 2.75 GB，四人模型约 51.5 MB。日常何切和本地对战无需登录雀魂。

1. [下载项目 ZIP](https://github.com/austinzheguo/miao-yi-shou/archive/refs/heads/main.zip) 并完整解压。没有 Python 3.12 时，先按[环境准备](docs/INSTALL.md#环境准备)安装。
2. 双击 **`安装喵之一手.bat`**。脚本在项目目录建立独立环境，安装依赖，从 [Mikiri v2612](https://github.com/nanomena/mikiri/releases/tag/v2612) 下载四人模型与运行库，校验文件并实际运行一次推理。
3. 看到「推理自检通过」后，双击 **`启动喵之一手.bat`**。浏览器会自动打开本机牌桌。
4. 在「牌谱」点「导入」，选择项目内的 [`docs/examples/east-1-turn-9.json`](docs/examples/east-1-turn-9.json)。也可以把文件直接拖进页面。先自己选一次，再打开「为什么 · 试切」。

> [!TIP]
> **下载中断、显卡未识别、想自己放模型？** 查看[分步安装、官方直链、目录结构与离线自检](docs/INSTALL.md)。本版使用 `riichi-4p-2612.safetensors`，程序在运行时选择策略 C。下载页的三人版和四人 H 版均不适用。

## 从作答到复盘

### 何切　·　把两个选择放在一起看

从 **4 选 1** 或 **自由切** 开始，按牌效、鸣牌、立直、无现物防守、南四决胜或南四避四选题。答完后，手牌会标出本次选择和模型首选。点选其他切牌，可比较进张、向听、现物和牌河。小局推演从第一组结算起显示初估，逐步更新至 200 组。样本少时，先看牌形和进张，别急着按一次收支下结论。

[![何切解析，显示本次选择、首选动作、单手分和已完成的 200 组推演](docs/screenshots/analysis.png)](docs/screenshots/analysis.png)

### 全局　·　打完一场，再看关键一手

从「全局 → 开新场」选择东风或半庄，默认对手是三家魂天。**对战**收起提示、悔棋和暗牌，切到**教学**可以在同一局面继续练习。右侧可分别开关牌桌音效和日语报牌，选择动作后点「试听」。

[![四人半庄实战，右侧显示顺位、最近动作和声音设置](docs/screenshots/match.jpg)](docs/screenshots/match.jpg)

**终局自动保存。** 在结算页或「牌谱 → 全局」点「整场回放」，用左右键逐步回看，也能拖动进度条。点红色「恶手」或金色「可改进」回到决策前，再点「看讲解」。中途要换场，先点「存局」保留进度。

[![整场回放，选中本局的一手恶手并查看出牌前的局面](docs/screenshots/replay.jpg)](docs/screenshots/replay.jpg)

<details>
<summary>从一道何切接管牌局，打开教学提示</summary>

点「接管」后切到「教学」，保留当前手牌、牌河、点数和巡目，继续和三名默认魂天难度的电脑对战。想独立判断就收起提示，想验证思路就展开「即时提示」，或用「转何切」回到候选比较。

[![同一手牌切换到全局对战，右侧同时显示牌效、立直现物和即时提示](docs/screenshots/hint.jpg)](docs/screenshots/hint.jpg)

</details>

### 错题　·　从结算返回出错前

在这次接管中，切一索让对家荣和，自己损失 8,000 点。**单局输赢和决策评分分开看。** 本手在出牌时就有评分，结算后可以点「错题何切」重新选，再点「返回结算」继续下一局。

<p align="center">
  <a href="docs/screenshots/settlement.png"><img src="docs/screenshots/settlement.png" width="680" alt="小局结算，显示四家操作分、运气分及第 9 巡的错题何切入口"></a>
</p>

<details>
<summary>查看从结算跳回第 9 巡的画面</summary>

![同一巡的错题何切，保留返回结算入口](docs/screenshots/retry.jpg)

</details>

### 牌谱与训练　·　用自己的对局找弱项

在「何切 → 训练」开启[分步推理](docs/喵之一手v5.11.md)，先判断要不要鸣、鸣后切什么，或先找共同现物，再选攻守路线。交卷后可逐步核对。标记为犹豫的题，即使答对也能安排复习。

| 想解决的问题 | 从哪里开始 | 可以看到什么 |
| --- | --- | --- |
| 哪些决策最值得回看？ | 牌谱 → 逐巡复盘 | 也可以直接点击某场的「恶手」或「可改进」，分别查看和重练。对比鸣牌与跳过、立直与默听、受压时的押退。可重打本巡或转成错题。 |
| 最近的打法变了吗？ | 牌谱 → 图表诊断 | 38 项指标、10 至 100 场移动平均，默认对比本人前期，可选魂天参考线。默认跳过未对局日期，可单独看副露后的放铳率。 |
| 今天练什么？ | 何切 → 训练 | 按最近 200 场已核实的玉南逐巡记录和答题表现安排 [14 天、28 组训练](docs/ADAPTIVE_PLAN.md)。已开组的题目和成绩保留。 |
| 做过的题能否再练？ | 何切 → 错题本 | 到期后用自由切重练。连续答好会拉长复练间隔，提前练习不会推进进度。 |
| 怎么验证代价？ | 牌谱 → 后台精算 | 每手 200 组有效配对。小局看净收支，终局看四位率。可查看阶段结果，后台分批计算。 |

**个人数据从哪里来？** 可以[手动导入牌谱、对局文件和检讨报告](docs/GUIDE.md#雀魂取谱)。个人图表和排课需要配置本人的数字账号编号及可核实的对局。公开版不附带他人牌谱、固定实战题索引、训练成绩或登录凭据。[自动同步](docs/ACCOUNT_SYNC.md)另需独立的「玉南批量补谱」组件，首次体验和手动导入都用不到它。

<details>
<summary><strong>牌桌外观　·　白瓷彩绘预览与水彩日麻安装</strong></summary>

![白瓷彩绘全套牌面，含赤五万、赤五筒和赤五索](docs/tiles-preview.png)

点牌桌左下角「牌面」可以切换白瓷彩绘、颜体多宝塔、靛蓝白瓷、青瓷原版，或导入本地牌组。桌布和牌背可以单独调整。

**水彩日麻 · 靛蓝白瓷牌身**　公开版附带立体牌身，水彩原图需自行准备。将有权使用的 37 张水彩日麻 v5 竖版 PNG（720 × 960）放入项目下的 `static/tiles/watercolor-v5/`，文件直接放在该目录内。

- 万、筒、索分别用 `1m.png` 到 `9m.png`、`1p.png` 到 `9p.png`、`1s.png` 到 `9s.png`。赤五用 `0m.png`、`0p.png`、`0s.png`。
- 东、南、西、北、白、发、中依次用 `1z.png` 到 `7z.png`。
- 刷新页面，点「牌面 → 水彩日麻」。文件齐全时才会显示这个选项。已有的牌面偏好会保留。普通「导入牌图」适用于已经自带牌身的完整图片。

</details>

## 更新、备份与来源

- **更新前**关闭本机服务，备份 `replays/` 和 `.local/`，保留原浏览器站点数据。详见[迁移与恢复](docs/INSTALL.md#更新与备份)。
- **开发与测试**见[开发者说明](docs/INSTALL.md#开发与测试)。[历史版本 v4.7.1](https://github.com/austinzheguo/miao-yi-shou/tree/eba564d01097d91051e61c558971574892593b0c)。
- 基于 [iqichen 的魂天道场](https://github.com/iqichen/konten-dojo) 独立改编。模型来自 [Miai Mahjong by nanomena](https://riichi.miai.moe/)，推理组件来自 [Mikiri](https://github.com/nanomena/mikiri)。代码、模型与素材分别适用各自许可，详见 [NOTICE](NOTICE.md)。
