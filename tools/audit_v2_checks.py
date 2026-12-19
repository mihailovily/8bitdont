import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from r79_tool import decrypt_dat, load_seed_table

DAT_PATH = ROOT / "firmware" / "Ultimate_3C_Plus_r79_V1.02.dat"


def va_to_off(va: int) -> int:
    if 0x20000000 <= va < 0x200092F8:
        return 4 + (va - 0x20000000)
    return va - 0x6000


def dump_hex(gp: bytes, va: int, n: int, label: str):
    print(f"\n=== {label} @ 0x{va:08X} ({n}B) ===")
    off = va_to_off(va)
    data = gp[off : off + n]
    for i in range(0, len(data), 16):
        print(f"  {va + i:08X}: {data[i:i+16].hex(' ')}")


def decode_jal(gp: bytes, off: int, va: int) -> int | None:
    hw = struct.unpack_from("<H", gp, off)[0]
    if (hw & 3) == 3:
        ins = struct.unpack_from("<I", gp, off)[0]
        if (ins & 0x7F) == 0x6F:
            imm = ((((ins>>31)&1)<<20)|(((ins>>12)&0xFF)<<12)|(((ins>>20)&1)<<11)|(((ins>>21)&0x3FF)<<1))
            if imm & (1 << 20): imm -= 1 << 21
            return (va + imm) & 0xFFFFFFFF
    return None


def main():
    _, gp = decrypt_dat(DAT_PATH, load_seed_table())

    dump_hex(gp, 0x200038BE, 0x1B0, "stock input builder tail 0x200038BE..0x20003A6E")
    dump_hex(gp, 0x200036F0, 0x58,  "sibling remap reader 0x200036F0..0x20003748")

    print("\n=== main() calls 0x00013710..0x00013780 ===")
    off = 0x00013710 - 0x6000
    end = 0x00013780 - 0x6000
    while off < end:
        va = 0x6000 + off
        tgt = decode_jal(gp, off, va)
        if tgt is not None:
            print(f"  0x{va:08X} -> 0x{tgt:08X}")
        hw = struct.unpack_from("<H", gp, off)[0]
        off += 4 if (hw & 3) == 3 else 2

    print("\n=== Any sw/addi to 0x2000DB80..0x2000DC40 (lui 0x2000E) ===")
    for region, start, stop, bva in [
        ("highcode", 0x0004, 0x92FC, 0x20000000 - 4),
        ("xip_text", 0x92FC, 0x32C04, 0x00006000),
    ]:
        for o in range(start, stop - 4, 2):
            ins = struct.unpack_from("<I", gp, o)[0]
            if (ins & 0xFFFFF07F) == 0x2000E037:
                rd = (ins >> 7) & 31
                for d in range(4, 32, 2):
                    if o + d + 4 > stop:
                        break
                    ins2 = struct.unpack_from("<I", gp, o + d)[0]
                    op2 = ins2 & 0x7F
                    rs1 = (ins2 >> 15) & 31
                    if rs1 == rd and op2 in (0x13, 0x23):
                        imm = ((ins2 >> 20) & 0xFFF) if op2 == 0x13 else ((((ins2 >> 25) & 0x7F) << 5) | ((ins2 >> 7) & 31))
                        if imm >= 0x800: imm -= 0x1000
                        tgt = (0x2000E000 + imm) & 0xFFFFFFFF
                        if 0x2000DB80 <= tgt <= 0x2000DC40:
                            print(f"  [{region}] 0x{bva + o:08X} (+{d}B op=0x{op2:02X}) -> 0x{tgt:08X}")
                            break


if __name__ == "__main__":
    main()