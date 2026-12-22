import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from tools.archive.find_paddles import dis32, sext

BIN_PATH = ROOT / "firmware" / "3c_plus_ad.bin"
raw = BIN_PATH.read_bytes()
FLASH_BASE = 0x00006000
GP = 0x20008A38


def dump_dis(title: str, file_off: int, va_base: int, length: int) -> None:
    print(f"\n=== {title} (VA 0x{va_base:08X}, file 0x{file_off:05X}, {length}B) ===")
    off = 0
    buf = raw[file_off : file_off + length]
    while off + 2 <= len(buf):
        va = va_base + off
        hw = struct.unpack_from("<H", buf, off)[0]
        if (hw & 3) == 3 and off + 4 <= len(buf):
            ins = struct.unpack_from("<I", buf, off)[0]
            print(f"  {va:08X}: {ins:08x}  {dis32(va, ins)}")
            off += 4
        else:
            print(f"  {va:08X}: {hw:04x}      .half 0x{hw:04x}")
            off += 2


dump_dis("stage2_init", 0x0154, 0x20000150, 0xB0)

print("\n=== Candidate 33B HID Report Descriptors (Usage Page 0xFFA0) ===")
for pat_name, pat in [("FFA0", b"\x06\xa0\xff"), ("FF00", b"\x06\x00\xff"), ("Gamepad", b"\x05\x01\x09\x05")]:
    pos = 0
    while True:
        idx = raw.find(pat, pos)
        if idx < 0:
            break
        print(f"  [{pat_name}] file 0x{idx:05X} (VA 0x{FLASH_BASE+idx:08X}): {raw[idx:idx+36].hex(' ')}")
        pos = idx + 1

print("\n=== XREFs to USB Descriptors (0x2FC0C, 0x2FC8C, 0x2FCDC) & Vendor Cmds (0x50/0x77) ===")
targets = {
    0x0002FC0C: "cfg_xinput_80B",
    0x0002FC8C: "cfg_idle_41B",
    0x0002FCDC: "dev_207D",
    0x0002FD74: "str_product",
}

regions = [
    ("HIGH", 0x20000000, raw[4 : 0x7D78]),
    ("TEXT", 0x0000DD78, raw[0x7D78 : 0x2A000]),
]

cmd_hits = []
for rname, base, buf in regions:
    off, hi = 0, {}
    recent_imms = []
    while off + 2 <= len(buf):
        hw = struct.unpack_from("<H", buf, off)[0]
        va = base + off
        if (hw & 3) == 3 and off + 4 <= len(buf):
            ins = struct.unpack_from("<I", buf, off)[0]
            op, rd, f3, rs1 = ins & 0x7F, (ins >> 7) & 31, (ins >> 12) & 7, (ins >> 15) & 31
            if op == 0x17:
                hi[rd] = (va + (ins & 0xFFFFF000)) & 0xFFFFFFFF
            elif op == 0x37:
                hi[rd] = ins & 0xFFFFF000
            elif op in (0x03, 0x13, 0x23, 0x67) and rs1 in hi:
                imm = sext(((ins >> 25) << 5) | rd, 12) if op == 0x23 else sext(ins >> 20, 12)
                tgt = (hi[rs1] + imm) & 0xFFFFFFFF
                if tgt in targets:
                    print(f"  XREF {rname} 0x{va:08X} -> 0x{tgt:08X} ({targets[tgt]})")
                if op != 0x23:
                    hi.pop(rd, None)
            elif op == 0x13 and f3 == 0 and rs1 == 0:
                imm = sext(ins >> 20, 12)
                if imm in (0x1F, 0x21, 0x36, 0x50, 0x51, 0x58, 0x77):
                    recent_imms.append((va, imm))
            elif op not in (0x63, 0x23):
                hi.pop(rd, None)
            off += 4
        else:
            off += 2
    for i, (va, imm) in enumerate(recent_imms):
        if imm == 0x50:
            near = [(v, x) for v, x in recent_imms if abs(v - va) <= 0xC0]
            if len({x for _, x in near}) >= 3:
                cmd_hits.append((rname, va, sorted({hex(x) for _, x in near})))

print("\n=== Candidate USB Vendor Dispatchers (cluster around 0x50) ===")
for rname, va, imms in cmd_hits:
    print(f"  {rname} 0x{va:08X}: {imms}")

print("\n=== Boot Magic 0x5A5AA5A5 Search ===")
pos = 0
while True:
    idx = raw.find(b"\xa5\xa5\x5a\x5a", pos)
    if idx < 0:
        break
    print(f"  file 0x{idx:05X} (VA 0x{FLASH_BASE+idx:08X})")
    pos = idx + 1