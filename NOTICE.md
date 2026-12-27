# Source and licenses / 来源与许可 / 原作とライセンス

喵之一手 is an independent, unofficial adaptation of **魂天道场**. Local release 5.15.0 uses Miai C 2612.

| Component | Source and terms |
| --- | --- |
| Original application, artwork, replay tools and userscript | [iqichen/konten-dojo v3.9.1, commit 7436798](https://github.com/iqichen/konten-dojo/tree/74367980f8fad35ee2869bb072bee339e59314b9). Copyright © 2026 iqichen. The original [MIT notice](LICENSE) is retained. The changes to the Python application, web UI and documentation in this edition are also offered under MIT. |
| Training and performance improvements | The v5.1.0 changes draw on [iqichen/konten-dojo v4.0.2](https://github.com/iqichen/konten-dojo/tree/ac4d78f22263a4340aebf21556c636102467ef64), including tile efficiency comparisons, batched review and prefetching. Copyright © 2026 iqichen, MIT. The Miai C integration, paired income estimates and training workflow are specific to this adaptation. |
| Miai C 2612 | [Mikiri](https://github.com/nanomena/mikiri/tree/v2612) and [Miai Mahjong by nanomena](https://riichi.miai.moe/). The installer downloads the unmodified four-player model, native runtime and licenses from the [official release](https://github.com/nanomena/mikiri/releases/tag/v2612). See the licenses supplied with the native projector, bindings and original weights. The local PyTorch inference path does not modify the model file. |

## Artwork

The paw icon and porcelain sheet use artwork supplied for this edition. The optional Duobaota face set uses a small set of glyph outlines from Aa颜真卿多宝塔碑 (非商业使用), © 2023 HanMeiHutong (XiaMen) Technology Co., Ltd. See [glyph credits](scripts/sumi_duobaota.mjs). The font archive and font file are not included. The MIT license for the application code does not grant additional rights to these assets.

## Table audio

The tile sounds and Japanese action calls in `static/audio/table/` were generated with OpenAI Sound for this edition. The application plays the bundled WAV clips locally.

## Replay sources

The report importer reads game records from [mjai-reviewer](https://github.com/Equim-chan/mjai-reviewer) and [KillerDucky](https://github.com/killerducky/killer_mortal_gui) reports. The [public conversion fixtures](https://github.com/Equim-chan/mjai-reviewer/tree/master/convlog/tests/testdata) helped verify Tenhou 6 compatibility. No third-party scores, report pages or external test games are bundled.

## Other dependencies

The application uses [Akagi’s libriichi Python binding](https://github.com/shinkuan/Akagi/releases/tag/v0.1.1-libriichi) for game state and legal actions, [RiichiEnv](https://pypi.org/project/riichienv/) for simulation, and the dependencies in [requirements.txt](requirements.txt). External libraries, PyTorch and the Mikiri projector remain subject to their own licenses. No player records, installed runtimes or model binaries are included in the source distribution.

## 手机配对二维码

随程序附带 [Segno 1.6.6](https://pypi.org/project/segno/1.6.6/) 的 Python 源码，用于在本机生成局域网地址二维码。版权归 Lars Heuer 所有，保留 [BSD 许可文本](segno/LICENSE)。原始 wheel 的 SHA-256 为 28c7d081ed0cf935e0411293a465efd4d500704072cdb039778a2ab8736190c7。无需连接二维码网站或另行安装。
