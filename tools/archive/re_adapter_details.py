import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from r79_tool import decrypt_dat, load_seed_table
from tools.archive.re_adapter_bridge import dump, raw as ad_raw

# 1. Дочитываем адаптер (3c_plus_ad.bin)
dump("AD: XInput builder tail (0x20003DB8..0x20003EA0)", 0x20003DB8, 0xE8)
dump("AD: RF type 34 response handler (0x20003E9A..0x20003F40)", 0x20003E9A, 0xA6)
dump("AD: XInput LED & route=4 (0x00010C0C..0x00010CC0)", 0x00010C0C, 0xB4)
dump("AD: RF TX enqueue 0x20000D44 (0x20000D44..0x20000DF0)", 0x20000D44, 0xAC)

# 2. Ищем в геймпаде (3c_plus_gp.bin) вызовы 0x0001450A (USB vendor dispatcher) и 0x0001531C (set_rumble_4ch)
_, gp = decrypt_dat(ROOT / "firmware" / "Ultimate_3C_Plus_r79_V1.02.dat", load_seed_table())


def sext(v: int, b: int) -> int:
    return v - (1 << b) if (v & (1 << (b - 1))) else v


gp_targets = {
    0x0001450A: "gp_usb_vendor_disp",
    0x0001531C: "gp_set_rumble_4ch",
    0x0001517E: "gp_stop_rumble",
}

print("\n=== GP (3c_plus_gp.bin): Callers of vendor_disp / rumble ===")
for rname, base, buf in [("HIGH", 0x20000000, gp[4 : 4 + 0x92F8]), ("TEXT", 0x0000F2FC, gp[0x92FC : 0x32C04])]:
    i, hi = 0, {}
    while i + 2 <= len(buf):
        hw = struct.unpack_from("<H", buf, i)[0]
        va = base + i
        if (hw & 3) == 3 and i + 4 <= len(buf):
            ins = struct.unpack_from("<I", buf, i)[0]
            op, rd, rs1 = ins & 0x7F, (ins >> 7) & 31, (ins >> 15) & 31
            if op == 0x17:
                hi[rd] = (va + (ins & 0xFFFFF000)) & 0xFFFFFFFF
            elif op == 0x37:
                hi[rd] = ins & 0xFFFFF000
            elif op == 0x6F:
                imm = sext((((ins>>31)&1)<<20)|(((ins>>12)&0xFF)<<12)|(((ins>>20)&1)<<11)|(((ins>>21)&0x3FF)<<1), 21)
                tgt = (va + imm) & 0xFFFFFFFF
                if tgt in gp_targets:
                    print(f"  JAL  {rname} 0x{va:08X} -> {gp_targets[tgt]} (0x{tgt:08X})")
            elif op == 0x67 and rs1 in hi:
                tgt = (hi[rs1] + sext(ins >> 20, 12)) & 0xFFFFFFFF
                if tgt in gp_targets:
                    print(f"  JALR {rname} 0x{va:08X} -> {gp_targets[tgt]} (0x{tgt:08X})")
                hi.pop(rd, None)
            elif op not in (0x63, 0x23):
                hi.pop(rd, None)
            i += 4
        else:
            q, f3 = hw & 3, (hw >> 13) & 7
            if q == 1 and f3 in (1, 5):
                imm = sext((((hw>>12)&1)<<11)|(((hw>>8)&1)<<10)|(((hw>>9)&3)<<8)|(((hw>>6)&1)<<7)|
                           (((hw>>7)&1)<<6)|(((hw>>2)&1)<<5)|(((hw>>11)&1)<<4)|(((hw>>3)&7)<<1), 12)
                tgt = (va + imm) & 0xFFFFFFFF
                if tgt in gp_targets:
                    print(f"  CJAL {rname} 0x{va:08X} -> {gp_targets[tgt]} (0x{tgt:08X})")
            i += 2