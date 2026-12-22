"""Pinned four-player Mikiri files shared by the installer and the review engine."""
from pathlib import Path

ENGINE = Path(__file__).resolve().parent / "weights" / "miai-c-2612"
WEIGHT = "riichi-4p-2612.safetensors"
CHECKSUMS = {
    WEIGHT: "00c647edef44bccef45b5df36ee5f2181fc6070bd26253968461dcb3892bae04",
    "libmikiri_c.dll": "05fbaa7621ad20c2f4413835cef278db6d99e83e970a221d30c8d3fa6fce783e",
    "mikiri-cli.exe": "bb3a63ba9df9982b2ea309442700778f39973a077a33664dda84ab32c0c50e8c",
    "mikiri.json": "7ddfeddcaea83c9843156706a66daade9a5738d6dc29e87ae626b3480c0a3871",
}
