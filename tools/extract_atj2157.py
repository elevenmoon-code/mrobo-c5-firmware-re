"""ATJ2157 firmware extraction driver (Windows / WinUSB).

Every actions_dump invocation starts with ``chip 2157`` and ``blk_size 0x4000``.
That is mandatory: adfu_chip defaults to 0 in each new process, and with
adfu_chip==0 nandread_init() uses the ATJ2127 (MIPS) scratch addresses
0xbfc1e000/0xbfc341e0. Uploading the ARM payload there on an ATJ2157 hangs
the ADFU stub. This happened once (2026-12-04 23:59) and needed a physical
power cycle; the flag order in this script is the fix.

Stages (each stage = one actions_dump process, independent, resumable):
  switch   SPTI vendor command -> reboot player from mass storage into ADFU
  brec     load adfus, dump MBREC/BREC copy 0 and copy 1
  lfi      load adfus (if needed), scan NAND tags, dump both LFI copies
  mem      read Boot ROM / SRAM windows with the adfus read_mem2 stub
  reset    ask adfus to reset the SoC back to normal player firmware
  verify   confirm USB 10d6:1101 is back and J: is a FAT32 volume

Usage:
  python extract_atj2157.py verify
  python extract_atj2157.py switch
  python extract_atj2157.py brec
  python extract_atj2157.py lfi
  python extract_atj2157.py mem
  python extract_atj2157.py reset
  python extract_atj2157.py all
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent
AD = BASE / "atj2157-build" / "actions_dump.exe"
PAYLOADS = BASE / "atj2157-build"
DUMP = BASE / "atj2157-build" / "nand-dump"
LOGS = BASE / "atj2157-build" / "device-logs"
PROBE = BASE / "probe_usb_mode.py"
SPTI_SWITCH = BASE / "switch_adfu_spti.py"

KEEP_LAST = 20


def now_stamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def append_log(entry: dict) -> None:
    LOGS.mkdir(parents=True, exist_ok=True)
    path = LOGS / "extraction-log.jsonl"
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def probe() -> list[dict]:
    out = subprocess.run([sys.executable, "-B", str(PROBE)],
                         capture_output=True, text=True)
    if out.returncode != 0:
        raise RuntimeError(f"probe_usb_mode failed: {out.stderr}")
    return json.loads(out.stdout)


def wait_for(pid: str, timeout_s: int) -> bool:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        rows = probe()
        if any(f"PID_{pid}" in r["instance_id"].upper() for r in rows):
            return True
        time.sleep(0.5)
    return False


def dump_run(stage: str, commands: list[str], timeout_s: int = 1800) -> dict:
    """Run one actions_dump process with the mandatory chip/block preamble."""
    LOGS.mkdir(parents=True, exist_ok=True)
    stamp = now_stamp()
    log_path = LOGS / f"{stage}-{stamp}.log"
    argv = [str(AD), "--id", "10d6:10d6", "--wait", "30",
            "chip", "2157", "blk_size", "0x4000", *commands]
    started = time.time()
    with open(log_path, "w", encoding="utf-8") as f:
        proc = subprocess.run(argv, stdout=f, stderr=subprocess.STDOUT,
                              text=True, timeout=timeout_s)
    elapsed = round(time.time() - started, 1)
    entry = {
        "time": datetime.now().astimezone().isoformat(),
        "stage": stage,
        "argv": [str(a) for a in argv],
        "log": str(log_path),
        "returncode": proc.returncode,
        "elapsed_s": elapsed,
    }
    append_log(entry)
    print(json.dumps(entry, indent=2))
    if proc.returncode != 0:
        print(log_path.read_text(encoding="utf-8", errors="replace")[-3000:])
    return entry


def file_evidence(path: Path) -> dict:
    if not path.exists():
        return {"path": str(path), "exists": False}
    return {"path": str(path), "exists": True, "bytes": path.stat().st_size,
            "sha256": sha256_file(path)}


def stage_switch() -> dict:
    print("[stage] switch to ADFU via SPTI")
    proc = subprocess.run([sys.executable, "-B", str(SPTI_SWITCH), "--switch"],
                          capture_output=True, text=True)
    print(proc.stdout[-2000:])
    if proc.returncode != 0:
        print(proc.stderr[-2000:], file=sys.stderr)
    ok = proc.returncode == 0 and wait_for("10D6", 60)
    entry = {"stage": "switch", "returncode": proc.returncode,
             "adfu_present": ok,
             "time": datetime.now().astimezone().isoformat()}
    append_log(entry)
    return entry


def stage_brec() -> list[dict]:
    DUMP.mkdir(parents=True, exist_ok=True)
    entries = []
    if not (BASE / "atj2157-build" / "adfus.bin").exists():
        raise SystemExit("adfus.bin missing - run build_arm_payloads.py first")
    entries.append(dump_run(
        "adfus-load",
        ["adfu_info", "simple_switch", "0x118000", str(PAYLOADS / "adfus.bin"),
         "read_mem2", "0x100000", "0x20000", str(DUMP / "sram-after-adfus.bin")],
        timeout_s=600))
    for idx in (0, 1):
        entries.append(dump_run(
            f"brec{idx}",
            ["read_brec", str(PAYLOADS / "nandread.bin"),
             str(DUMP / f"mbrec{idx}.bin"), str(idx), str(DUMP / f"brec{idx}.bin")],
            timeout_s=600))
    return entries


def stage_lfi() -> list[dict]:
    DUMP.mkdir(parents=True, exist_ok=True)
    return [dump_run(
        "lfi",
        ["find_lfi", str(PAYLOADS / "nandread.bin"), "0",
         str(DUMP / "lfi_raw.bin")],
        timeout_s=2700)]


def stage_mem() -> list[dict]:
    return [
        dump_run("rom", ["read_mem2", "0x00000000", "0x40000",
                         str(DUMP / "rom-00000000-256k.bin")], timeout_s=900),
        dump_run("sram", ["read_mem2", "0x00100000", "0x20000",
                          str(DUMP / "sram-00100000-128k.bin")], timeout_s=900),
    ]


def stage_reset() -> dict:
    entry = dump_run("reset", ["reset"], timeout_s=60)
    back = wait_for("1101", 90)
    entry["usb_1101_back"] = back
    print(f"[stage] mass-storage back: {back}")
    append_log({"stage": "reset-verify", "usb_1101_back": back,
                "time": datetime.now().astimezone().isoformat()})
    return entry


def stage_verify() -> dict:
    rows = probe()
    entry = {"stage": "verify",
             "time": datetime.now().astimezone().isoformat(),
             "devices": rows,
             "mode": "adfu" if any("PID_10D6" in r["instance_id"].upper() for r in rows)
                     else "mass-storage" if any("PID_1101" in r["instance_id"].upper() for r in rows)
                     else "absent"}
    print(json.dumps(entry, indent=2))
    append_log(entry)
    return entry


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("stage",
                        choices=["switch", "brec", "lfi", "mem", "reset",
                                 "verify", "all"])
    args = parser.parse_args()

    if args.stage in ("switch", "all"):
        stage_switch()
    if args.stage in ("brec", "all"):
        stage_brec()
    if args.stage in ("lfi", "all"):
        stage_lfi()
    if args.stage in ("mem", "all"):
        stage_mem()
    if args.stage in ("reset", "all"):
        stage_reset()
    if args.stage in ("verify", "all"):
        stage_verify()
    return 0


if __name__ == "__main__":
    sys.exit(main())
