import argparse
import json
import subprocess
import tempfile
from pathlib import Path

import build as bmod
from build import find_gcc, parse_elf

ROOT = Path(__file__).resolve().parent.parent
CSRC = Path(__file__).resolve().parent
OUT_JSON = ROOT / "patches" / "ad_dumper_blob.json"

AD_SECTIONS = {".hook_usb": 18, ".tail_text": None}


def va_to_file_off_ad(va: int) -> int:
    if 0x20000000 <= va < 0x20007D74:
        return 4 + (va - 0x20000000)
    if 0x00006000 <= va < 0x00031200:
        return va - 0x00006000
    raise ValueError(f"Unmapped adapter VA: 0x{va:08X}")


def parse_elf_ad(elf_bytes: bytes):
    old = bmod.ALLOWED_SECTIONS
    bmod.ALLOWED_SECTIONS = set(AD_SECTIONS)
    try:
        return parse_elf(elf_bytes)
    finally:
        bmod.ALLOWED_SECTIONS = old


def main():
    parser = argparse.ArgumentParser(description="Compile stock-size 0xAE dumper for 2.4G adapter")
    parser.add_argument("--gcc", help="Path to riscv-none-elf-gcc")
    args = parser.parse_args()

    gcc = find_gcc(args.gcc)
    ver_line = subprocess.run([gcc, "--version"], capture_output=True, text=True, check=True).stdout.splitlines()[0]
    print(f"Toolchain: {ver_line}")

    with tempfile.TemporaryDirectory() as td:
        elf_path = Path(td) / "ad_dumper_0xae.elf"
        cmd = [
            gcc,
            "-march=rv32imc", "-mabi=ilp32", "-mcmodel=medlow", "-Os",
            "-falign-functions=2", "-ffreestanding", "-nostdlib", "-fno-builtin",
            "-fno-tree-loop-distribute-patterns", "-fno-common", "-fno-pic", "-fno-pie",
            "-fno-jump-tables", "-mno-relax", "-ffunction-sections", "-fdata-sections",
            "-Wall", "-Wextra", "-Werror", "-Wl,--gc-sections", "-Wl,--no-warn-rwx-segments",
            "-T", str(CSRC / "link_ad_dumper.ld"),
            str(CSRC / "hooks_ad_dumper.S"),
            str(CSRC / "dumper_0xae.c"),
            "-o", str(elf_path),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(f"ad_dumper build failed:\n{res.stderr or res.stdout}")
        sections, symbols = parse_elf_ad(elf_path.read_bytes())

    if symbols.get("hook_usb_entry") != 0x2000348A:
        raise RuntimeError(f"Bad hook_usb_entry: {symbols.get('hook_usb_entry')}")
    if symbols.get("usb_dumper_cmd") != 0x0001097E:
        raise RuntimeError(f"Bad usb_dumper_cmd: {symbols.get('usb_dumper_cmd')}")

    chunks = []
    for name, pad_len in AD_SECTIONS.items():
        va, data = sections[name]
        if pad_len is not None:
            if len(data) > pad_len or len(data) % 2 != 0:
                raise RuntimeError(f"Invalid {name} size: {len(data)} (limit {pad_len}, even)")
            data = data + b"\x01\x00" * ((pad_len - len(data)) // 2)
        chunks.append({
            "name": name,
            "va": f"0x{va:08X}",
            "file_off": f"0x{va_to_file_off_ad(va):08X}",
            "data": data.hex(),
        })

    used = len(sections[".tail_text"][1])
    if used > 348:
        raise RuntimeError(f"Adapter dead-BLE slot overflow: {used} > 348")
    print(f"  [ad_dumper] hook_usb=18B @ 0x2000348A, dead_ble={used}/348B @ 0x0001097E")

    out = {
        "format": 3,
        "target": "3c_plus_ad_r79_v1.02",
        "image_size": 176640,
        "toolchain": ver_line,
        "symbols": {k: f"0x{symbols[k]:08X}" for k in ("hook_usb_entry", "usb_dumper_cmd")},
        "chunks": chunks,
    }
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {OUT_JSON.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
