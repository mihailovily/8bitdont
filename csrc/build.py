import argparse
import json
import os
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CSRC = Path(__file__).resolve().parent
OUT_JSON = ROOT / "patches" / "ble_blobs.json"

ALLOWED_SECTIONS = {".hook_rumble", ".rmap", ".tail_text", ".input_slot"}

PROFILE_SPECS = {
    "0b13": {
        "define": "PROFILE_0B13",
        "name": "Xbox Series X|S",
        "vid_pid": "045E:0B13",
        "pnp_id": "025e04130b0905",
        "payload_len": 16,
        "dedup_len": 17,
        "suffix": "_XboxBLE",
        "desc": "Native XInput (Win) + iOS/macOS • 16-bit Sticks • 4-Ch Rumble",
    },
    "0b22": {
        "define": "PROFILE_0B22",
        "name": "Xbox Elite Series 2",
        "vid_pid": "045E:0B22",
        "pnp_id": "025e04220b1305",
        "payload_len": 19,
        "dedup_len": 20,
        "suffix": "_XboxElite2",
        "desc": "Native XInput + P1-P4 Paddles (Steam Input) • 16-bit Sticks • 4-Ch Rumble",
    },
}


def find_gcc(explicit: str | None) -> str:
    candidates = []
    if explicit:
        candidates.append(explicit)
    if os.environ.get("RISCV_GCC"):
        candidates.append(os.environ["RISCV_GCC"])
    candidates.extend([
        "riscv-none-elf-gcc",
        "riscv32-unknown-elf-gcc",
        "riscv64-unknown-elf-gcc",
        "riscv64-elf-gcc",
        r"C:\tools\riscv-gcc\bin\riscv-none-elf-gcc.exe",
    ])
    for c in candidates:
        found = shutil.which(c)
        if found:
            return found
        if Path(c).is_file():
            return c
    raise FileNotFoundError("RISC-V GCC not found. Pass --gcc or set RISCV_GCC.")


def va_to_file_off(va: int) -> int:
    if 0x20000000 <= va < 0x200092F8:
        return 4 + (va - 0x20000000)
    if 0x00006000 <= va < 0x00039400:
        return va - 0x00006000
    raise ValueError(f"Unmapped VA: 0x{va:08X}")


def parse_elf(elf_bytes: bytes, allowed_sections: set[str] | frozenset[str] | None = None):
    allowed = ALLOWED_SECTIONS if allowed_sections is None else allowed_sections
    if elf_bytes[:4] != b"\x7fELF" or elf_bytes[4] != 1 or elf_bytes[5] != 1:
        raise RuntimeError("Invalid 32-bit little-endian ELF output")
    e_machine = struct.unpack_from("<H", elf_bytes, 18)[0]
    if e_machine != 243:
        raise RuntimeError(f"Unexpected ELF machine: {e_machine} (expected EM_RISCV=243)")
    e_shoff = struct.unpack_from("<I", elf_bytes, 32)[0]
    e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<HHH", elf_bytes, 46)

    shdrs = [
        struct.unpack_from("<10I", elf_bytes, e_shoff + i * e_shentsize)
        for i in range(e_shnum)
    ]
    str_off, str_sz = shdrs[e_shstrndx][4], shdrs[e_shstrndx][5]
    shstr = elf_bytes[str_off : str_off + str_sz]

    def get_str(tbl: bytes, idx: int) -> str:
        end = tbl.index(b"\x00", idx)
        return tbl[idx:end].decode("ascii")

    sections = {}
    symbols = {}
    for sh_name, sh_type, sh_flags, sh_addr, sh_offset, sh_size, sh_link, _, _, _ in shdrs:
        name = get_str(shstr, sh_name)
        if sh_type == 2:
            st_off, st_sz = shdrs[sh_link][4], shdrs[sh_link][5]
            strtab = elf_bytes[st_off : st_off + st_sz]
            for pos in range(sh_offset, sh_offset + sh_size, 16):
                sn, sv, _, _, _, shndx = struct.unpack_from("<IIIBBH", elf_bytes, pos)
                if sn and shndx != 0:
                    symbols[get_str(strtab, sn)] = sv
        if (sh_flags & 0x2) and sh_size > 0:
            if name not in allowed:
                raise RuntimeError(f"Unexpected allocated section {name!r} ({sh_size}B @ 0x{sh_addr:08X})")
            if sh_type == 8:
                raise RuntimeError(f"Unexpected NOBITS section {name!r}")
            sections[name] = (sh_addr, elf_bytes[sh_offset : sh_offset + sh_size])

    return sections, symbols


def build_profile(gcc: str, key: str, spec: dict, tmpdir: Path) -> dict:
    elf_path = tmpdir / f"ble_{key}.elf"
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
        "-mno-relax",
        "-ffunction-sections",
        "-fdata-sections",
        "-Wall",
        "-Wextra",
        "-Werror",
        f"-D{spec['define']}",
        "-Wl,--gc-sections",
        "-Wl,--no-warn-rwx-segments",
        "-T", str(CSRC / "link.ld"),
        str(CSRC / "hooks.S"),
        str(CSRC / "xbox_ble.c"),
        "-o", str(elf_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"Build failed for {key}:\n{res.stderr or res.stdout}")

    sections, symbols = parse_elf(elf_path.read_bytes())

    if symbols.get("hook_rumble_entry") != 0x000126FC:
        raise RuntimeError(f"Bad hook_rumble_entry: {symbols.get('hook_rumble_entry')}")
    if symbols.get("hid_report_map") != 0x0003922C:
        raise RuntimeError(f"Bad hid_report_map: {symbols.get('hid_report_map')}")
    if symbols.get("build_input_report") != 0x200037FE:
        raise RuntimeError(f"Bad build_input_report: {symbols.get('build_input_report')}")

    chunks = []
    for sec_name in (".hook_rumble", ".rmap", ".tail_text", ".input_slot"):
        va, data = sections[sec_name]
        if sec_name == ".hook_rumble":
            if len(data) > 44 or len(data) % 2 != 0:
                raise RuntimeError(f"Invalid .hook_rumble size: {len(data)} (limit 44, even)")
            data = data + b"\x01\x00" * ((44 - len(data)) // 2)
        chunks.append({
            "name": sec_name,
            "va": f"0x{va:08X}",
            "file_off": f"0x{va_to_file_off(va):08X}",
            "data": data.hex(),
        })

    rmap_va, rmap_data = sections[".rmap"]
    tail_va, tail_data = sections[".tail_text"]
    _, input_data = sections[".input_slot"]
    tail_used = (tail_va + len(tail_data)) - 0x0003922C
    if tail_used > 464:
        raise RuntimeError(f"Flash tail overflow: {tail_used} > 464")
    if len(input_data) > 614:
        raise RuntimeError(f"Input slot overflow: {len(input_data)} > 614")

    return {
        "name": spec["name"],
        "vid_pid": spec["vid_pid"],
        "pnp_id": spec["pnp_id"],
        "payload_len": spec["payload_len"],
        "dedup_len": spec["dedup_len"],
        "suffix": spec["suffix"],
        "desc": spec["desc"],
        "rmap_va": f"0x{rmap_va:08X}",
        "rmap_len": len(rmap_data),
        "rumble_va": f"0x{tail_va:08X}",
        "rumble_len": len(tail_data),
        "input_len": len(input_data),
        "tail_used": tail_used,
        "chunks": chunks,
    }


def main():
    parser = argparse.ArgumentParser(description="Compile C patches into patches/ble_blobs.json")
    parser.add_argument("--gcc", help="Path to riscv-none-elf-gcc")
    args = parser.parse_args()

    gcc = find_gcc(args.gcc)
    ver_line = subprocess.run([gcc, "--version"], capture_output=True, text=True, check=True).stdout.splitlines()[0]
    print(f"Toolchain: {ver_line}")

    profiles_out = {}
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        for key, spec in PROFILE_SPECS.items():
            prof = build_profile(gcc, key, spec, tmp)
            profiles_out[key] = prof
            print(
                f"  [{key}] rmap={prof['rmap_len']}B, rumble={prof['rumble_len']}B @ {prof['rumble_va']}, "
                f"tail={prof['tail_used']}/464B, input={prof['input_len']}/614B"
            )

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "format": 1,
        "target": "3c_plus_r79_v1.02",
        "toolchain": ver_line,
        "profiles": profiles_out,
    }
    OUT_JSON.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {OUT_JSON.relative_to(ROOT)}")


if __name__ == "__main__":
    main()