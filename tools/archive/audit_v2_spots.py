import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from r79_tool import decrypt_dat, load_seed_table

_, gp = decrypt_dat(ROOT / "firmware" / "Ultimate_3C_Plus_r79_V1.02.dat", load_seed_table())


def dump(va: int, n: int, label: str):
    o = (4 + va - 0x20000000) if va >= 0x20000000 else (va - 0x6000)
    print(f"\n=== {label} @ 0x{va:08X} ({n}B) ===")
    b = gp[o : o + n]
    for i in range(0, len(b), 16):
        print(f"  {va + i:08X}: {b[i : i + 16].hex(' ')}")


def sext(v: int, b: int) -> int:
    return v - (1 << b) if (v & (1 << (b - 1))) else v


dump(0x0001450A, 0x9C, "USB vendor dispatcher + 0x14562 epilogue + 0x14590 hook")
dump(0x00012A22, 0x54, "HidEmu_Init before 0x12A72")

print("\n=== XREFs to adv/scan (0x200094A4..E0) & INPUT_SLOT (0x200037FE..3A64) ===")
for name, base, buf in [("HIGH", 0x20000000, gp[4 : 4 + 0x92F8]), ("TEXT", 0x0000F2FC, gp[0x92FC:0x32C04])]:
    off, hi = 0, {}
    while off + 2 <= len(buf):
        hw = struct.unpack_from("<H", buf, off)[0]
        va = base + off
        if (hw & 3) == 3 and off + 4 <= len(buf):
            ins = struct.unpack_from("<I", buf, off)[0]
            op, rd, rs1 = ins & 0x7F, (ins >> 7) & 31, (ins >> 15) & 31
            if op == 0x17:
                hi[rd] = (va + (ins & 0xFFFFF000)) & 0xFFFFFFFF
            elif op == 0x37:
                hi[rd] = ins & 0xFFFFF000
            elif op in (0x03, 0x13, 0x23, 0x67) and rs1 in hi:
                imm = sext(((ins >> 25) << 5) | rd, 12) if op == 0x23 else sext(ins >> 20, 12)
                tgt = (hi[rs1] + imm) & 0xFFFFFFFF
                if 0x200094A4 <= tgt <= 0x200094E0 or 0x200037FE <= tgt <= 0x20003A64:
                    print(f"  XREF {name} 0x{va:08X} -> 0x{tgt:08X} (op=0x{op:02X})")
                if op != 0x23:
                    hi.pop(rd, None)
            elif op == 0x6F:
                imm = sext(
                    (((ins >> 31) & 1) << 20)
                    | (((ins >> 12) & 0xFF) << 12)
                    | (((ins >> 20) & 1) << 11)
                    | (((ins >> 21) & 0x3FF) << 1),
                    21,
                )
                tgt = (va + imm) & 0xFFFFFFFF
                if 0x200037FE <= tgt <= 0x20003A64:
                    print(f"  JAL  {name} 0x{va:08X} -> 0x{tgt:08X}")
            elif op not in (0x63, 0x23):
                hi.pop(rd, None)
            off += 4
        else:
            q, f3 = hw & 3, (hw >> 13) & 7
            if q == 1 and f3 in (1, 5):
                imm = sext(
                    (((hw >> 12) & 1) << 11)
                    | (((hw >> 8) & 1) << 10)
                    | (((hw >> 9) & 3) << 8)
                    | (((hw >> 6) & 1) << 7)
                    | (((hw >> 7) & 1) << 6)
                    | (((hw >> 2) & 1) << 5)
                    | (((hw >> 11) & 1) << 4)
                    | (((hw >> 3) & 7) << 1),
                    12,
                )
                tgt = (va + imm) & 0xFFFFFFFF
                if 0x200037FE <= tgt <= 0x20003A64:
                    print(f"  CJAL {name} 0x{va:08X} -> 0x{tgt:08X}")
            off += 2