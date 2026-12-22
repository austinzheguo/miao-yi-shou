"""Local Windows setup. Only install packages in the project's own .venv."""
import argparse
from importlib import metadata
import json
import math
from pathlib import Path
import platform
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
PYTHON = VENV / "Scripts" / "python.exe"
CUDA_INDEX = "https://download.pytorch.org/whl/cu128"


def run(*args):
    subprocess.run(args, cwd=ROOT, check=True)


def check_python():
    if (sys.platform != "win32" or platform.machine().lower() not in ("amd64", "x86_64")
            or struct.calcsize("P") != 8 or sys.version_info[:2] != (3, 12)
            or platform.python_implementation() != "CPython"):
        raise RuntimeError("需要 Windows x64 和 64 位 CPython 3.12。请查看 docs/INSTALL.md。")


def cuda_package():
    try:
        version = metadata.version("torch")
    except metadata.PackageNotFoundError:
        return False
    return version.startswith("2.11.") and "+cu" in version


def check_gpu():
    import torch
    if not torch.__version__.startswith("2.11.") or not torch.version.cuda:
        raise RuntimeError("需要支持 CUDA 的 PyTorch 2.11。请参考手动安装步骤。")
    if not torch.cuda.is_available():
        raise RuntimeError("无法使用 CUDA。请检查 NVIDIA 显卡和驱动，重启后再运行安装脚本。")
    major, minor = torch.cuda.get_device_capability()
    print(f"PyTorch {torch.__version__} · {torch.cuda.get_device_name()} · 计算能力 {major}.{minor}")
    if major < 8:
        raise RuntimeError("当前模型需要计算能力 8.0 或更高的 NVIDIA 显卡。")


def smoke_test():
    # Real four-player projection and CUDA forward pass, without accessing saved games.
    import miai_policy
    start = dict(type="start_kyoku", bakaze="E", dora_marker="3p", kyoku=1,
                 honba=0, kyotaku=0, oya=0, scores=[25000] * 4,
                 tehais=[["1m", "2m", "3m", "4p", "5p", "6p", "2s", "3s",
                          "4s", "E", "E", "7p", "9p"]] + [["?"] * 13 for _ in range(3)])
    draw = dict(type="tsumo", actor=0, pai="S")
    result = miai_policy.trace([(0, [json.dumps(start), json.dumps(draw)])], False)
    rows = result[0].get("2", [])
    if not rows or not all(math.isfinite(value) for value, _ in rows):
        raise RuntimeError("Miai C 没有返回有效的候选动作。")
    print(f"推理自检通过 · Miai C 2612 返回 {len(rows)} 个候选动作。")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="离线检查已安装的环境和模型")
    args = parser.parse_args()
    check_python()
    if Path(sys.prefix).resolve() != VENV.resolve() or sys.prefix == sys.base_prefix:
        if not PYTHON.is_file():
            if args.check:
                raise RuntimeError("缺少 .venv，请先运行安装喵之一手.bat。")
            if VENV.exists() and any(VENV.iterdir()):
                raise RuntimeError(".venv 目录不完整，请先关闭程序并移走旧环境。")
            print("正在创建项目专用 Python 环境…", flush=True)
            run(sys.executable, "-m", "venv", str(VENV))
        if Path(sys.executable) == PYTHON:
            raise RuntimeError("请检查 .venv 中的 Python 环境。")
        run(str(PYTHON), "-B", str(Path(__file__).resolve()), *sys.argv[1:])
        return

    import install_miai
    pip = [sys.executable, "-m", "pip", "--require-virtualenv", "--disable-pip-version-check"]
    if not args.check:
        if not cuda_package():
            print("正在安装 PyTorch CUDA 12.8 版，下载约 2.75 GB，请勿关闭窗口。", flush=True)
            run(*pip, "install", "--no-cache-dir", "torch==2.11.0+cu128", "--index-url", CUDA_INDEX)
        check_gpu()
        print("正在安装日麻与网页服务依赖…", flush=True)
        run(*pip, "install", "-r", "requirements.txt")
        print("Miai Mahjong by nanomena · https://riichi.miai.moe/", flush=True)
        print("发布页 https://github.com/nanomena/mikiri/releases/tag/v2612", flush=True)
        install_miai.install()
    else:
        check_gpu()
    run(*pip, "check")
    install_miai.check()
    smoke_test()
    print("安装检查完成。双击「启动喵之一手.bat」开始训练。")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as error:
        sys.exit(f"上一步执行失败（退出码 {error.returncode}）。请查看上方提示和 docs/INSTALL.md。")
    except (OSError, RuntimeError, ValueError, ImportError) as error:
        sys.exit(f"安装检查失败。{error}\n请查看 docs/INSTALL.md。")
