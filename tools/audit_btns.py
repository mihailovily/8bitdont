import struct, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from r79_tool import decrypt_dat, load_seed_table

_, gp = decrypt_dat(ROOT / "firmware" / "Ultimate_3C_Plus_r79_V1.02.dat", load_seed_table())

def find_calls_in_highcode(targets):
    for o in range(4, 0x92FC - 4, 2):
        va = 0x20000000 + o - 4
        hw = struct.unpack_from("<H", gp, o)[0]
        tgt = None
        if (hw & 3) == 3:
            ins = struct.unpack_from("<I", gp, o)[0]
            if (ins & 0x7F) == 0x6F:
                imm = ((((ins>>31)&1)<<20)|(((ins>>12)&0xFF)<<12)|(((ins>>20)&1)<<11)|(((ins>>21)&0x3FF)<<1))
                if imm & (1 << 20): imm -= 1 << 21
                tgt = (va + imm) & 0xFFFFFFFF
        elif (hw & 3) == 1 and ((hw >> 13) & 7) in (1, 5):
            imm = ((((hw>>12)&1)<<11)|(((hw>>8)&1)<<10)|(((hw>>9)&3)<<8)|(((hw>>6)&1)<<7)|
                   (((hw>>7)&1)<<6)|(((hw>>2)&1)<<5)|(((hw>>11)&1)<<4)|(((hw>>3)&7)<<1))
            if imm & (1 << 11): imm -= 1 << 12
            tgt = (va + imm) & 0xFFFFFFFF
        if tgt in targets:
            print(f"  0x{va:08X} -> 0x{tgt:08X}: {gp[o-16:o+16].hex(' ')}")

print("=== Callers of 0x200037FE (BLE input) & 0x200036FE (remap apply) ===")
find_calls_in_highcode({0x200037FE, 0x200036FE, 0x200036F8, 0x200036F0})

print("\n=== Context around 0x0001458E..0x000145A2 (USB if1 default/drop branch) ===")
o = 0x00014570 - 0x6000
for i in range(0, 0x38, 16):
    print(f"  {0x00014570 + i:08X}: {gp[o+i:o+i+16].hex(' ')}")