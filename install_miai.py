"""Install the pinned Mikiri runtime and four-player Miai model using Python 3.12."""
import argparse
import hashlib
from pathlib import Path
import shutil
import sys
import tempfile
from urllib.request import Request, urlopen
from zipfile import ZipFile, BadZipFile

from miai_files import CHECKSUMS, ENGINE, WEIGHT

RELEASE = "https://github.com/nanomena/mikiri/releases/download/v2612/"
ZIP = "Mikiri-2612-win-x64.zip"
ZIP_SHA = "07421c270583463349ce7e20b0ec4358b713fd714bf07536cb8a0a32977876fa"
LICENSE = "MODEL-LICENSE.txt"
FILES = {**CHECKSUMS, LICENSE: "b11e4bdff0567412fb02aa0825bf3b4ffed9e3bde3f2703544c394a20b8e2f3b",
         "LICENSE": "146dec692dfc2633370efc9c7412d3c319e4085c40cd67a6fbbe8428e5b7a3f3"}


def verify(path, expected):
    with path.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != expected:
            raise ValueError(f"{path.name} 的 SHA-256 校验失败。请检查版本或移走错误文件后重试。")


def download(target, expected):
    print(f"下载 {target.name} …", flush=True)
    request = Request(RELEASE + target.name, headers={"User-Agent": "miao-yi-shou-installer"})
    with urlopen(request, timeout=60) as response, target.open("xb") as dest:
        if not response.geturl().startswith("https://"):
            raise ValueError("下载地址必须为 HTTPS。")
        while chunk := response.read(1024 * 1024):
            dest.write(chunk)
            if dest.tell() > 60 * 1024 * 1024:
                raise ValueError(f"{target.name} 大小异常。")
            if dest.tell() % (10 * 1024 * 1024) == 0:
                print(f"  {dest.tell() // 1048576} MiB", flush=True)
    verify(target, expected)


def install(directory=ENGINE):
    directory.mkdir(parents=True, exist_ok=True)
    if directory.is_symlink() or directory.is_junction():
        raise ValueError("请使用普通模型目录。")
    missing = []
    for name, digest in FILES.items():
        path = directory / name
        if path.is_symlink():
            raise ValueError(f"请先检查符号链接 {path}")
        if path.exists():
            verify(path, digest)
        else:
            missing.append(name)
    if not missing:
        print("已校验本机文件，无需下载。")
        return
    with tempfile.TemporaryDirectory(prefix=".install-", dir=directory) as tmp:
        stage = Path(tmp)
        native = [name for name in missing if name not in (WEIGHT, LICENSE)]
        if native:
            download(stage / ZIP, ZIP_SHA)
            with ZipFile(stage / ZIP) as archive:
                for name in native:
                    data = archive.read(f"{ZIP[:-4]}/{name}")
                    (stage / name).write_bytes(data)
        for name in (LICENSE, WEIGHT):
            if name in missing:
                download(stage / name, FILES[name])
        # Check every component before publishing any of them. Never replace an existing file.
        for name in missing:
            verify(stage / name, FILES[name])
        for name in missing:
            with (stage / name).open("rb") as src, (directory / name).open("xb") as dest:
                try:
                    shutil.copyfileobj(src, dest)
                    dest.flush()
                except BaseException:
                    dest.close()
                    (directory / name).unlink(missing_ok=True)
                    raise
    print(f"Miai C 2612 已安装到 {directory}")


def check(directory=ENGINE):
    for name, digest in CHECKSUMS.items():
        if not (directory / name).is_file():
            raise ValueError(f"缺少 {directory / name}，请运行 install_miai.py。")
        verify(directory / name, digest)
        print(f"  OK  {name}")
    print("Mikiri 与 Miai 四人模型文件校验通过。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="只校验本机文件，全程离线")
    args = parser.parse_args()
    try:
        if not args.check:
            print("Miai Mahjong by nanomena · https://riichi.miai.moe/")
            print("发布页 https://github.com/nanomena/mikiri/releases/tag/v2612")
            install()
        check()
    except (OSError, ValueError, KeyError, BadZipFile) as error:
        sys.exit(f"模型安装检查失败。{error}\n手动安装请参考 docs/INSTALL.md。")
