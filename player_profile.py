"""Read the local training identity without shipping account data."""
import os
import re


def account_id(value):
    if not re.fullmatch(r"[1-9][0-9]{0,9}", value):
        return 0
    n = int(value)
    return n if n < 2**32 else 0


OWNER = account_id(os.environ.get("MIAO_ACCOUNT_ID", ""))
PLAYER = os.environ.get("MIAO_NICKNAME", "").strip() or "本机玩家"
