"""Local-only Windows credential storage for one explicit Mahjong Soul sign-in.

The protocol proof is as sensitive as a password. Neither it nor the email goes
through the web app, logging, the task pipe, or any application file.
"""
from __future__ import annotations

import ctypes as ct
from ctypes import wintypes as wt
import os
import re

from player_profile import OWNER
_TARGET = f"MiaoYiShou/MahjongSoul/IntlChinese/{OWNER}/v1"
_GENERIC, _LOCAL, _NOT_FOUND = 1, 2, 1168


class Unavailable(Exception):
    """Never propagate a system or input error containing a credential."""
    def __init__(self):
        super().__init__("无法使用 Windows 凭据管理器，请手动登录。")


class _Credential(ct.Structure):
    _fields_ = [
        ("Flags", wt.DWORD), ("Type", wt.DWORD), ("TargetName", wt.LPWSTR),
        ("Comment", wt.LPWSTR), ("LastWritten", wt.FILETIME),
        ("CredentialBlobSize", wt.DWORD), ("CredentialBlob", ct.c_void_p),
        ("Persist", wt.DWORD), ("AttributeCount", wt.DWORD), ("Attributes", ct.c_void_p),
        ("TargetAlias", wt.LPWSTR), ("UserName", wt.LPWSTR),
    ]


def _api():
    if os.name!="nt":
        raise Unavailable()
    lib = ct.WinDLL("advapi32",use_last_error=True)
    ptr = ct.POINTER(_Credential)
    lib.CredWriteW.argtypes = [ptr,wt.DWORD]
    lib.CredReadW.argtypes = [wt.LPCWSTR,wt.DWORD,wt.DWORD,ct.POINTER(ptr)]
    lib.CredDeleteW.argtypes = [wt.LPCWSTR,wt.DWORD,wt.DWORD]
    lib.CredFree.argtypes = [ct.c_void_p]
    lib.CredFree.restype = None
    for func in (lib.CredWriteW,lib.CredReadW,lib.CredDeleteW):
        func.restype = wt.BOOL
    return lib


def _validate(account, proof):
    if not (isinstance(account,str) and re.fullmatch(r"[^\s@\x00]+@[^\s@\x00]+\.[^\s@\x00]+",account)
            and isinstance(proof,str) and re.fullmatch("[0-9a-f]{64}",proof)):
        raise Unavailable()


class Vault:
    target = _TARGET

    def _read(self, inspect_only):
        lib = _api()
        ptr = ct.POINTER(_Credential)()
        if not lib.CredReadW(self.target,_GENERIC,0,ct.byref(ptr)):
            if ct.get_last_error()==_NOT_FOUND:
                return None
            raise Unavailable()
        rec = ptr.contents
        try:
            if inspect_only:
                return True
            if not rec.CredentialBlob or not 65<rec.CredentialBlobSize<=2560 or rec.Persist!=_LOCAL:
                raise Unavailable()
            try:
                raw = ct.string_at(rec.CredentialBlob,rec.CredentialBlobSize)
                account,proof = raw.decode("utf-8").split("\x00")
            except (UnicodeError,ValueError):
                raise Unavailable() from None
            _validate(account,proof)
            return account,proof
        finally:
            if rec.CredentialBlob and rec.CredentialBlobSize:
                ct.memset(rec.CredentialBlob,0,rec.CredentialBlobSize)
            lib.CredFree(ptr)

    def exists(self):
        return bool(self._read(True))

    def load(self):
        return self._read(False)

    def forget(self):
        if not _api().CredDeleteW(self.target,_GENERIC,0) and ct.get_last_error()!=_NOT_FOUND:
            raise Unavailable()

    def save(self, account, proof):
        _validate(account, proof)
        buf = ct.create_string_buffer((account+"\x00"+proof).encode("utf-8"))
        try:
            size = ct.sizeof(buf)-1
            if size>2560:
                raise Unavailable()
            cred = _Credential(Type=_GENERIC,TargetName=self.target,UserName="本机玩家",
                               Comment="喵之一手 · 雀魂国际中文服",Persist=_LOCAL,
                               CredentialBlobSize=size,CredentialBlob=ct.addressof(buf))
            if not _api().CredWriteW(ct.byref(cred),0):
                raise Unavailable()
        finally:
            ct.memset(buf,0,ct.sizeof(buf))
