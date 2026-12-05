"""Cross-reference scan over the unpacked firmware: which module mentions what.

Extracts printable ASCII / UTF-16LE strings of length >= 4 from every unpacked
file and matches them against keyword groups (UI resource containers, library
files, firmware/upgrade, chip/board, config). Output is a JSON report that is
used to pick reverse-engineering targets.

Usage: python scan_module_strings.py <unpacked_dir> [--json out.json]
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

GROUPS = {
    "ui_container": [".sty", ".mcg", "ru3", "v100"],
    "library": [".lib", "allsong", "album", "artist", "genre", "playlist", "m3u"],
    "upgrade": ["firmware", "upgrade", "update", "checksum", "verify", "flash", "nand", "lfi", "fw"],
    "board": ["mb_m3", "215a", "us215", "mrobo", "atj", "version"],
    "fs": ["fat32", "exfat", "fat16", "vfs", "open", "read", "write", "seek"],
    "usb": ["usb", "msc", "mtp", "adfu", "winusb", "disk"],
    "bt": ["bluetooth", "a2dp", "avrcp", "btstack", "beken"],
}

ASCII_RE = re.compile(rb"[\x20-\x7e]{4,}")
UTF16_RE = re.compile(rb"(?:[\x20-\x7e]\x00|[\x00-\xff][\x4e-\x9f]){4,}")


def strings_of(blob: bytes) -> list[tuple[str, int, str]]:
    out = []
    for m in ASCII_RE.finditer(blob):
        out.append((m.group().decode("latin1"), m.start(), "ascii"))
    for m in UTF16_RE.finditer(blob):
        try:
            txt = m.group().decode("utf-16le")
        except UnicodeDecodeError:
            continue
        if len(txt) >= 4:
            out.append((txt, m.start(), "utf16le"))
    return out


def main() -> int:
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    root = Path(sys.argv[1])
    out_path = None
    if "--json" in sys.argv:
        out_path = Path(sys.argv[sys.argv.index("--json") + 1])

    report = {}
    for path in sorted(root.iterdir()):
        if not path.is_file():
            continue
        blob = path.read_bytes()
        hits = {g: [] for g in GROUPS}
        for text, off, enc in strings_of(blob):
            low = text.lower()
            for group, needles in GROUPS.items():
                if any(n in low for n in needles):
                    hits[group].append({"text": text[:120], "offset": off, "enc": enc})
        hits = {g: v[:40] for g, v in hits.items() if v}
        if hits:
            report[path.name] = {"bytes": len(blob), "hits": hits}

    summary = {}
    for name, info in report.items():
        groups = {g: len(v) for g, v in info["hits"].items()}
        summary[name] = groups
    print(json.dumps(summary, indent=1, ensure_ascii=False))
    if out_path:
        out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False),
                            encoding="utf-8")
        print("written:", out_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
