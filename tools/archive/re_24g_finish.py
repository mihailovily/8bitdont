import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from tools.archive.re_adapter_bridge import dump as dump_ad
from tools.archive.re_gp_24g import dump as dump_gp, gp, sext

# 1. Геймпад: send_vendor_rsp (0x00014490..0x0001450A) — куда уходит ответ при 2.4G?
dump_gp("GP: send_vendor_rsp & TX helper (0x00014480..0x0001450A)", 0x00014480, 0x8A)

# 2. Адаптер: приём RF type 19 (ответы геймпада) -> USB EP3
dump_ad("AD: RF-19 -> USB EP3 (0x20000BDC..0x20000C70)", 0x20000BDC, 0x94)
dump_ad("AD: RF-19 type3 -> USB (0x20000E12..0x20000E70)", 0x20000E12, 0x5E)

# 3. Геймпад: сборка 14-байтного пакета (0x200046A0..0x200047A8)
dump_gp("GP: 14B input packet builder (0x200046A0..0x200047A8)", 0x200046A0, 0x108)

# 4. Геймпад: обёртка вибры (0x00015380..0x00015430) и её вызывающие
dump_gp("GP: rumble wrapper around 0x000153C6 (0x00015380..0x00015430)", 0x00015380, 0xB0)

print("\n=== GP: Callers of 0x00015380..0x000153C6 ===")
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
                if 0x00015380 <= tgt <= 0x000153C6:
                    print(f"  JAL  {rname} 0x{va:08X} -> 0x{tgt:08X}")
            elif op == 0x67 and rs1 in hi:
                tgt = (hi[rs1] + sext(ins >> 20, 12)) & 0xFFFFFFFF
                if 0x00015380 <= tgt <= 0x000153C6:
                    print(f"  JALR {rname} 0x{va:08X} -> 0x{tgt:08X}")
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
                if 0x00015380 <= tgt <= 0x000153C6:
                    print(f"  CJAL {rname} 0x{va:08X} -> 0x{tgt:08X}")
            i += 2