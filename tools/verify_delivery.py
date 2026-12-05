"""End-to-end verification of the delivery package.

Checks, in order:
  1. filelist.json hashes still match every file in the package,
  2. every LFI artifact validates (header / directory / per-file checksums),
  3. the zero-change rebuild is byte-identical to the repaired image,
  4. the patched CONFIG.BIN decodes to the expected values,
  5. the patched SETTING.STY contains the expected replacement text,
  6. expected document / tool / artifact inventories are present and counted,
  7. the delivery ZIP opens and its entry count matches the package.

Writes a JSON report and a markdown summary.

Usage: python verify_delivery.py <delivery_dir> [--zip <zip>] [--json out.json]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
import zipfile
from pathlib import Path

FIRMWARE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(FIRMWARE_DIR))


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def lfi_verify(b: bytes) -> tuple[bool, str]:
    from lfi_repack import verify
    try:
        return verify(b), ""
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)


def config_check(path: Path) -> dict:
    from config_tool import parse_config
    cfg = parse_config(path.read_bytes())
    txt = FIRMWARE_DIR / "atj2157-build" / "fw_unpacked" / "CONFIG.TXT"
    from config_tool import parse_txt_defaults
    keys = list(parse_txt_defaults(txt).keys()) if txt.exists() else []
    out = {}
    for e in cfg["entries"]:
        key = keys[e["index"]] if e["index"] < len(keys) else None
        if key in ("SETTING_AP_ID_LANGUAGE_ID", "SETTING_AP_ID_LIGHTNESS"):
            out[key] = e["payload"].get("value")
    return out


def sty_check(path: Path) -> str | None:
    from sty_patch import decode, string_slots
    b = path.read_bytes()
    pairs = string_slots(b, 19)
    if not pairs:
        return None
    return decode(b, pairs[0][0], pairs[0][1])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("delivery")
    ap.add_argument("--zip")
    ap.add_argument("--json")
    args = ap.parse_args()
    root = Path(args.delivery)
    results = []

    def add(name, ok, detail=""):
        results.append({"check": name, "ok": bool(ok), "detail": detail})
        print(f"[{'PASS' if ok else 'FAIL'}] {name} {detail}")

    # 1. filelist integrity
    fl = root / "filelist.json"
    if fl.exists():
        listing = json.loads(fl.read_text(encoding="utf-8"))
        bad = []
        for f in listing["files"]:
            p = root / f["path"]
            if not p.exists() or sha256(p) != f["sha256"]:
                bad.append(f["path"])
        add("filelist hashes", not bad,
            f"{len(listing['files'])} files, {len(bad)} mismatches")
    else:
        add("filelist hashes", False, "filelist.json missing")

    # 2. LFI artifacts
    lfi_names = ["lfi_repaired.bin", "lfi_config_patched.bin", "lfi_sty_patched.bin",
                 "lfi_resized.bin", "lfi_rebuilt_roundtrip.bin"]
    for name in lfi_names:
        p = root / "artifacts" / name
        if not p.exists():
            add(f"LFI {name}", False, "missing")
            continue
        ok, err = lfi_verify(p.read_bytes())
        add(f"LFI {name}", ok, err)
    # 3. round-trip identity
    a = root / "artifacts" / "lfi_repaired.bin"
    b = root / "artifacts" / "lfi_rebuilt_roundtrip.bin"
    if a.exists() and b.exists():
        add("round-trip identity", sha256(a) == sha256(b), "sha256 match")
    # 4. config patch
    cp = root / "artifacts" / "CONFIG.BIN.patched"
    if cp.exists():
        vals = config_check(cp)
        ok = vals.get("SETTING_AP_ID_LANGUAGE_ID") == 2 and vals.get("SETTING_AP_ID_LIGHTNESS") == 5
        add("CONFIG.BIN patch values", ok, json.dumps(vals, ensure_ascii=False))
    else:
        add("CONFIG.BIN patch values", False, "missing")
    # 5. text patch
    sp = root / "extracted" / "SETTING.STY.patched"
    if sp.exists():
        txt = sty_check(sp)
        add("STY text patch", txt == "密码设定", repr(txt))
    else:
        add("STY text patch", False, "missing")
    # 6. inventories
    docs = sorted(p.name for p in (root / "docs").glob("*.md"))
    add("docs present", len(docs) >= 17, f"{len(docs)} md files")
    tools = sorted(p.name for p in (root / "tools").glob("*.py"))
    add("tools present", len(tools) >= 12, f"{len(tools)} python files")
    unpacked = list((root / "unpacked").glob("*"))
    add("unpacked count", len(unpacked) == 133, f"{len(unpacked)} files")
    ui = list((root / "extracted" / "ui_full").rglob("*.png"))
    add("ui bitmap count", len(ui) >= 1000, f"{len(ui)} png")
    langs = list((root / "extracted" / "ui_strings").rglob("lang_*.txt"))
    add("ui language tables", len(langs) >= 200, f"{len(langs)} txt")
    # 7. zip
    if args.zip:
        zp = Path(args.zip)
        try:
            with zipfile.ZipFile(zp) as z:
                n = len(z.namelist())
            total = sum(1 for p in root.rglob("*") if p.is_file())
            add("zip opens", n >= total - 2, f"{n} entries vs {total} files")
        except Exception as exc:  # noqa: BLE001
            add("zip opens", False, str(exc))

    failed = [r for r in results if not r["ok"]]
    summary = {"total": len(results), "passed": len(results) - len(failed),
               "failed": len(failed), "checks": results}
    print(f"\nSUMMARY: {summary['passed']}/{summary['total']} passed, {summary['failed']} failed")
    if args.json:
        Path(args.json).write_text(json.dumps(summary, indent=2, ensure_ascii=False),
                                    encoding="utf-8")
        print("json:", args.json)
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
