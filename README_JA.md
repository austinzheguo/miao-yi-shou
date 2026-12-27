# 喵之一手 · 四人麻雀の練習と牌譜検討

[中文](README.md) · [English](README_EN.md) · [ZIP をダウンロード](https://github.com/austinzheguo/miao-yi-shou/archive/refs/heads/main.zip) · [詳しい導入手順（中国語）](docs/INSTALL.md)

何切る問題で迷った局面を、そのまま三人の AI 相手に打ち進められます。局の終了後はミスをした巡目に戻って解き直せます。画面表示は中国語で、何切る・対局・牌譜検討・シミュレーションには共通の Miai C 2612 を使用します。

![東一局の第9巡。対面のリーチに対して現物がない局面](docs/screenshots/today514.jpg)

**v5.15.0** では、AI 3 人を相手に東風戦や半荘戦を打てます。対局中でも「対战」と「教学」を切り替えられ、打牌音と日本語の発声は個別に設定できます。終局時に牌譜が自動保存されます。「牌谱复盘 → 本地 AI 对战 → 整场回放」で[対局を再生](docs/screenshots/replay.jpg)し、気になる判断の直前まで戻れます。

## Windows での導入

1. **Windows x64、64 ビット版 [Python 3.12](https://www.python.org/downloads/windows/)、[Compute Capability](https://developer.nvidia.com/cuda/gpus) 8.0 以上の NVIDIA GPU** を用意します。CUDA 12.8 版 PyTorch に対応するドライバーが必要です。Python Launcher を有効にするか、Python を PATH に追加してください。
2. ZIP をすべて展開し、`server.py` と同じフォルダーにある **`安装喵之一手.bat`** を実行します。専用の仮想環境を作成し、依存パッケージと [Mikiri 公式配布ファイル](https://github.com/nanomena/mikiri/releases/tag/v2612)を取得します。PyTorch だけで約 2.75 GB あります。
3. ファイル検証と GPU 推論テストが終わり、`推理自检通过` と表示されたら **`启动喵之一手.bat`** を実行します。ブラウザーが開きます。プレイ中は端末を閉じないでください。
4. [`docs/examples/east-1-turn-9.json`](docs/examples/east-1-turn-9.json) を卓にドラッグすると見本の問題を解けます。回答後に「决策分析 → 试切」で候補を比較し、「接管」で対局を引き継げます。雀魂へのログインは不要です。

必要なモデルは `riichi-4p-2612.safetensors` です。アプリが実行時に方策 C を指定します。三人用と四人用 H 版は使用できません。オフラインでの確認は PowerShell で `.\.venv\Scripts\python.exe install_windows.py --check` を実行します。

モデル本体・個人の牌譜・認証情報・任意の外部同期クライアントは同梱していません。更新前に `replays/` と `.local/` をバックアップしてください。[Miai Mahjong by nanomena](https://riichi.miai.moe/) · [出典とライセンス](NOTICE.md)

牌譜を誤って削除した場合はごみ箱から復元できます。個人用の全局バックアップと公開用の行動要約を分け、確認済みの判断だけを集計します。[更新手順](CHANGELOG.md)。

今日训练で練習し、牌谱复盘で牌譜を検討できます。対局は实战模拟、成長の確認は我的进步から開きます。簡潔表示（简洁）から詳細表示（专业）に切り替えても、解答や得点は変わりません。音声・牌の絵柄・同期は设置にあります。
