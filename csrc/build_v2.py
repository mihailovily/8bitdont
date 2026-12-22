import argparse
import json
import subprocess
import tempfile
from pathlib import Path

from build import find_gcc, parse_elf

ROOT = Path(__file__).resolve().parent.parent
CSRC = Path(__file__).resolve().parent
OUT_JSON = ROOT / "patches" / "ble_v2_blob.json"

V2_SECTIONS = {
    ".hook_led":        4,
    ".hook_snv":        4,
    ".hook_mfg":        4,
    ".hook_rumble":     44,
    ".hook_disc":       8,
    ".hook_ble_conn":   4,
    ".hook_bond":       4,
    ".hook_name":       4,
    ".hook_gatt":       4,
    ".hook_rptm":       4,
    ".hook_boot":       6,
    ".hook_wipe":       4,
    ".hook_bond_erase": 6,
    ".hook_tmos":       8,
    ".hook_usb":        18,
    ".hook_cmd58":      4,
    ".hook_rf_rumble":  10,
    ".hook_rcurve":     4,
    ".hook_rf14":       8,
    ".tail_rodata":     None,
    ".tail_text":       None,
    ".hook_pad":        4,
    ".input_slot":      None,
    ".ram_helper":      None,
    ".ram_state":       None,
}


def va_to_file_off_v2(va: int) -> int:
    if 0x20000000 <= va < 0x200092F8:
        return 4 + (va - 0x20000000)
    if 0x00006000 <= va < 0x0003E000:
        return va - 0x00006000
    raise ValueError(f"Unmapped VA: 0x{va:08X}")


def parse_elf_v2(elf_bytes: bytes):
    import build as bmod
    old = bmod.ALLOWED_SECTIONS
    bmod.ALLOWED_SECTIONS = set(V2_SECTIONS)
    try:
        return parse_elf(elf_bytes)
    finally:
        bmod.ALLOWED_SECTIONS = old


def main():
    parser = argparse.ArgumentParser(description="Compile v2 multi-profile firmware patch")
    parser.add_argument("--gcc", help="Path to riscv-none-elf-gcc")
    args = parser.parse_args()

    gcc = find_gcc(args.gcc)
    ver_line = subprocess.run([gcc, "--version"], capture_output=True, text=True, check=True).stdout.splitlines()[0]
    print(f"Toolchain: {ver_line}")

    with tempfile.TemporaryDirectory() as td:
        elf_path = Path(td) / "ble_v2.elf"
        cmd = [
            gcc,
            "-march=rv32imc",
            "-mabi=ilp32",
            "-mcmodel=medlow",
            "-Os",
            "-falign-functions=2",
            "-ffreestanding",
            "-nostdlib",
            "-fno-builtin",
            "-fno-tree-loop-distribute-patterns",
            "-fno-common",
            "-fno-pic",
            "-fno-pie",
            "-fno-jump-tables",
            "-mno-relax",
            "-ffunction-sections",
            "-fdata-sections",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-Wl,--gc-sections",
            "-Wl,--print-memory-usage",
            "-Wl,--no-warn-rwx-segments",
            "-T", str(CSRC / "link_v2.ld"),
            str(CSRC / "hooks_v2.S"),
            str(CSRC / "xbox_ble_v2.c"),
            "-o", str(elf_path),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(f"v2 build failed:\n{res.stderr or res.stdout}")

        sections, symbols = parse_elf_v2(elf_path.read_bytes())

    expected_syms = {
        "hook_led_entry":        0x00010334,
        "hook_snv_entry":        0x00010954,
        "hook_mfg_entry":        0x000120A2,
        "hook_rumble_entry":     0x000126FC,
        "hook_disc_entry":       0x00012884,
        "hook_ble_conn_entry":   0x00012982,
        "hook_bond_entry":       0x000129CC,
        "hook_name_entry":       0x00012A72,
        "hook_gatt_entry":       0x00012B34,
        "hook_rptm_entry":       0x00012B98,
        "hook_boot_entry":       0x00013666,
        "hook_wipe_entry":       0x00013692,
        "hook_bond_erase_entry": 0x00013956,
        "hook_tmos_entry":       0x00013C14,
        "hook_usb_entry":        0x00014590,
        "hook_cmd58_entry":      0x00014674,
        "hook_rf_rumble_entry":  0x00014D6C,
        "hook_rcurve_entry":     0x0001514E,
        "hook_rf14_entry":       0x200047AC,
        "hook_pad_entry":        0x200036FC,
        "build_input_report":    0x200037FE,
        "g_v2":                  0x20003880,
    }
    for sym_name, sym_addr in expected_syms.items():
        if symbols.get(sym_name) != sym_addr:
            raise RuntimeError(f"Bad {sym_name}: {symbols.get(sym_name)} (expected 0x{sym_addr:08X})")

    chunks = []
    for name, pad_len in V2_SECTIONS.items():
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
            "file_off": f"0x{va_to_file_off_v2(va):08X}",
            "data": data.hex(),
        })

    tail_end = max(va + len(data) for n, (va, data) in sections.items() if n.startswith(".tail_"))
    tail_used = tail_end - 0x0003922C
    if tail_used > 19920:
        raise RuntimeError(f"MultiV2 tail overflow: {tail_used} > 19920")
    ram_used = len(sections[".ram_state"][1])
    if ram_used > 484:
        raise RuntimeError(f"MultiV2 RAM_STATE overflow: {ram_used} > 484")
    input_used = len(sections[".input_slot"][1])
    if input_used > 10:
        raise RuntimeError(f"MultiV2 INPUT_SLOT overflow: {input_used} > 10")
    helper_used = len(sections[".ram_helper"][1]) if ".ram_helper" in sections else 0
    if helper_used > 120:
        raise RuntimeError(f"MultiV2 RAM_HELPER overflow: {helper_used} > 120")

    print(f"  tail:       {tail_used}/19920 B (0x0003922C..0x{tail_end:08X})")
    print(f"  ram_state:  {ram_used}/484 B @ 0x20003880")
    print(f"  input_slot: {input_used}/10 B @ 0x200037FE")
    print(f"  ram_helper: {helper_used}/120 B @ 0x20003808")
    if res.stdout.strip():
        print(res.stdout.strip())

    out = {
        "format": 2,
        "target": "3c_plus_r79_v1.02",
        "image_size": 0x38000,
        "toolchain": ver_line,
        "symbols": {
            k: f"0x{symbols[k]:08X}"
            for k in (
                "g_v2",
                "hid_report_map_0b22",
                "v2_boot_init",
                "v2_hidemu_name_hook",
                "ble_rumble_handler",
                "usb_custom_cmd",
                "build_input_report",
            )
        },
        "chunks": chunks,
    }
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {OUT_JSON.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
