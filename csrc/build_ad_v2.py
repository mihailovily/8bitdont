import argparse
import json
import subprocess
import tempfile
from pathlib import Path

import build as bmod
from build import find_gcc, parse_elf
from build_ad_dumper import va_to_file_off_ad

ROOT = Path(__file__).resolve().parent.parent
CSRC = Path(__file__).resolve().parent
OUT_JSON = ROOT / "patches" / "ad_v2_blob.json"

AD_V2_SECTIONS = {
    ".hook_boot":   8,
    ".hook_ep0":    20,
    ".hook_usb":    18,
    ".hook_val":    8,
    ".hook_ep2":    20,
    ".hook_in":     10,
    ".ble1_rodata": None,
    ".ble1_text":   None,
    ".ble2_text":   None,
    ".ram_state":   None,
}


def va_to_file_off_ad_v2(va: int) -> int:
    if 0x20007D74 <= va < 0x200083C0:
        return 0x2ABAC + (va - 0x20007D74)
    return va_to_file_off_ad(va)


def parse_elf_ad_v2(elf_bytes: bytes):
    old = bmod.ALLOWED_SECTIONS
    bmod.ALLOWED_SECTIONS = set(AD_V2_SECTIONS)
    try:
        return parse_elf(elf_bytes)
    finally:
        bmod.ALLOWED_SECTIONS = old


def main():
    parser = argparse.ArgumentParser(description="Compile Adapter v2 (Switchable XInput / USB HID 0B22 + 0xAE)")
    parser.add_argument("--gcc", help="Path to riscv-none-elf-gcc")
    args = parser.parse_args()

    gcc = find_gcc(args.gcc)
    ver_line = subprocess.run([gcc, "--version"], capture_output=True, text=True, check=True).stdout.splitlines()[0]
    print(f"Toolchain: {ver_line}")

    with tempfile.TemporaryDirectory() as td:
        elf_path = Path(td) / "ad_v2.elf"
        cmd = [
            gcc,
            "-march=rv32imc", "-mabi=ilp32", "-mcmodel=medlow", "-Os",
            "-falign-functions=2", "-ffreestanding", "-nostdlib", "-fno-builtin",
            "-fno-tree-loop-distribute-patterns", "-fno-common", "-fno-pic", "-fno-pie",
            "-fno-jump-tables", "-mno-relax", "-ffunction-sections", "-fdata-sections",
            "-Wall", "-Wextra", "-Werror", "-Wl,--gc-sections",
            "-Wl,--print-memory-usage", "-Wl,--no-warn-rwx-segments",
            "-T", str(CSRC / "link_ad_v2.ld"),
            str(CSRC / "hooks_ad_v2.S"),
            str(CSRC / "adapter_v2.c"),
            "-o", str(elf_path),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(f"ad_v2 build failed:\n{res.stderr or res.stdout}")
        sections, symbols = parse_elf_ad_v2(elf_path.read_bytes())

    expected_syms = {
        "hook_boot_entry": 0x2000265C,
        "hook_ep0_entry":  0x20002AE2,
        "hook_usb_entry":  0x2000348A,
        "hook_val_entry":  0x2000389C,
        "hook_ep2_entry":  0x20003BC2,
        "hook_in_entry":   0x20003CDA,
        "g_ad":            0x20008140,
    }
    for sym_name, sym_addr in expected_syms.items():
        if symbols.get(sym_name) != sym_addr:
            raise RuntimeError(f"Bad {sym_name}: {symbols.get(sym_name)} (expected 0x{sym_addr:08X})")

    chunks = []
    for name, pad_len in AD_V2_SECTIONS.items():
        if name not in sections:
            continue
        va, data = sections[name]
        if pad_len is not None:
            if len(data) > pad_len or len(data) % 2 != 0:
                raise RuntimeError(f"Invalid {name} size: {len(data)} (limit {pad_len}, even)")
            data = data + b"\x01\x00" * ((pad_len - len(data)) // 2)
        chunks.append({
            "name": name,
            "va": f"0x{va:08X}",
            "file_off": f"0x{va_to_file_off_ad_v2(va):08X}",
            "data": data.hex(),
        })

    ble1_end = max(va + len(data) for n, (va, data) in sections.items() if n.startswith(".ble1_"))
    ble1_used = ble1_end - 0x0000FB84
    ble2_used = len(sections[".ble2_text"][1])
    ram_used = len(sections[".ram_state"][1])
    if ble1_used > 2590:
        raise RuntimeError(f"DEAD_BLE1 overflow: {ble1_used} > 2590")
    if ble2_used > 566:
        raise RuntimeError(f"DEAD_BLE2 overflow: {ble2_used} > 566")
    if ram_used > 16:
        raise RuntimeError(f"RAM_STATE overflow: {ram_used} > 16")

    print(f"  dead_ble1: {ble1_used}/2590 B (0x0000FB84..0x{ble1_end:08X})")
    print(f"  dead_ble2: {ble2_used}/566 B @ 0x000108A4")
    print(f"  ram_state: {ram_used}/16 B @ 0x20008140")
    if res.stdout.strip():
        print(res.stdout.strip())

    out = {
        "format": 2,
        "target": "3c_plus_ad_r79_v1.02",
        "image_size": 176640,
        "toolchain": ver_line,
        "symbols": {
            k: f"0x{symbols[k]:08X}"
            for k in ("g_ad", "ad_boot_init", "ad_ep0_get_desc", "ad_build_0b22_report", "ad_usb_cmd")
        },
        "chunks": chunks,
    }
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {OUT_JSON.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
