import argparse
import json
import subprocess
import tempfile
from pathlib import Path

import build as bmod
from build import find_gcc, parse_elf

ROOT = Path(__file__).resolve().parent.parent
CSRC = Path(__file__).resolve().parent
OUT_JSON = ROOT / "patches" / "ad_v2_blob.json"

AD_V2_SECTIONS = {
    ".hook_boot":   8,
    ".hook_msos":   20,
    ".hook_ep0":    20,
    ".hook_setcfg": 8,
    ".hook_reset":  8,
    ".hook_usb":    18,
    ".hook_val":    8,
    ".hook_loop":   10,
    ".hook_ep2":    8,
    ".hook_in":     10,
    ".tail_rodata": None,
    ".tail_text":   None,
    ".ram_state":   None,
}


def va_to_file_off_ad_v2(va: int) -> int:
    if 0x20007D74 <= va < 0x200083C0:
        return 0x2ABAC + (va - 0x20007D74)
    if 0x20000000 <= va < 0x20007D74:
        return 4 + (va - 0x20000000)
    if 0x00006000 <= va < 0x00036000:
        return va - 0x00006000
    raise ValueError(f"Unmapped adapter v2 VA: 0x{va:08X}")


def parse_elf_ad_v2(elf_bytes: bytes):
    old = bmod.ALLOWED_SECTIONS
    bmod.ALLOWED_SECTIONS = set(AD_V2_SECTIONS)
    try:
        return parse_elf(elf_bytes)
    finally:
        bmod.ALLOWED_SECTIONS = old


def main():
    parser = argparse.ArgumentParser(description="Compile Adapter v2.1 (48-sector XInput / USB HID 0B22 / Native Xbox Elite 2 GIP 0B00 + 0xAE)")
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
        "hook_boot_entry":   0x2000265C,
        "hook_msos_entry":   0x20002864,
        "hook_ep0_entry":    0x20002AE2,
        "hook_setcfg_entry": 0x20002C8C,
        "hook_reset_entry":  0x20002E2E,
        "hook_usb_entry":    0x2000348A,
        "hook_val_entry":    0x20003894,
        "hook_loop_entry":   0x20003B84,
        "hook_ep2_entry":    0x20003BA6,
        "hook_in_entry":     0x20003CDA,
        "g_ad":              0x20008140,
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

    tail_end = max(va + len(data) for n, (va, data) in sections.items() if n.startswith(".tail_"))
    tail_used = tail_end - 0x00031200
    ram_used = len(sections[".ram_state"][1])
    if tail_used > 19964:
        raise RuntimeError(f"Adapter TAIL overflow: {tail_used} > 19964")
    if ram_used > 16:
        raise RuntimeError(f"RAM_STATE overflow: {ram_used} > 16")

    print(f"  tail:      {tail_used}/19964 B (0x00031200..0x{tail_end:08X})")
    print(f"  ram_state: {ram_used}/16 B @ 0x20008140")
    if res.stdout.strip():
        print(res.stdout.strip())

    out = {
        "format": 2,
        "target": "3c_plus_ad_r79_v1.02",
        "image_size": 0x30000,
        "toolchain": ver_line,
        "symbols": {
            k: f"0x{symbols[k]:08X}"
            for k in (
                "g_ad",
                "ad_boot_init",
                "ad_ep0_msos",
                "ad_ep0_get_desc",
                "ad_on_set_config",
                "ad_on_usb_reset",
                "ad_ep1_validate",
                "ad_ep2_out",
                "ad_build_0b22_report",
                "ad_gip_on_rf14",
                "ad_gip_tick",
                "ad_usb_cmd",
            )
        },
        "chunks": chunks,
    }
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {OUT_JSON.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
