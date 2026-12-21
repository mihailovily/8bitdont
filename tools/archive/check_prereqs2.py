import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from tools.archive.check_prereqs import ad, ad_slice, dis, gp, gp_slice, sext


def find_calls(raw_bin: bytes, high_len: int, text_end: int, target_vas: set[int]) -> list[tuple[str, int, int]]:
    out = []
    text_va0 = 0x6000 + 4 + high_len
    regs = [("H", 0x20000000, raw_bin[4 : 4 + high_len]), ("T", text_va0, raw_bin[4 + high_len : text_end])]
    for rn, base, buf in regs:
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
                    t = (va + imm) & 0xFFFFFFFF
                    if t in target_vas:
                        out.append((rn, va, t))
                elif op == 0x67 and rs1 in hi:
                    t = (hi[rs1] + sext(ins >> 20, 12)) & 0xFFFFFFFF
                    if t in target_vas:
                        out.append((rn, va, t))
                    hi.pop(rd, None)
                elif op not in (0x63, 0x23):
                    hi.pop(rd, None)
                i += 4
            else:
                if (hw & 3) == 1 and ((hw >> 13) & 7) in (1, 5):
                    imm = sext((((hw>>12)&1)<<11)|(((hw>>8)&1)<<10)|(((hw>>9)&3)<<8)|(((hw>>6)&1)<<7)|
                               (((hw>>7)&1)<<6)|(((hw>>2)&1)<<5)|(((hw>>11)&1)<<4)|(((hw>>3)&7)<<1), 12)
                    t = (va + imm) & 0xFFFFFFFF
                    if t in target_vas:
                        out.append((rn, va, t))
                i += 2
    return out


print("=== 1. GP: Callers of 0x00014D3A ===")
for rn, va, t in find_calls(gp, 0x92F8, 0x32C04, {0x00014D3A}):
    print(f"  {rn} 0x{va:08X} -> 0x{t:08X}")
    dis(gp_slice(va - 12, 24), va - 12, 0x20009F58)

print("\n=== 2. GP: 14B packet & btns around 0x20004730..0x200047B0 ===")
dis(gp_slice(0x20004730, 0x80), 0x20004730, 0x20009F58)

print("\n=== 3a. AD: Callers of 0x00010758 (usb_switch_mode) & 0x00010C0C (set_ep_ready) ===")
for rn, va, t in find_calls(ad, 0x7D74, 0x2ABAC, {0x00010758, 0x00010C0C}):
    print(f"  {rn} 0x{va:08X} -> 0x{t:08X}")

print("\n=== 3b. AD: Task registration & handler for [0x200083CC] (around 0x0000F22C & 0x0000F77A) ===")
dis(ad_slice(0x0000F210, 0x50), 0x0000F210, 0x20008A38)
print("---")
dis(ad_slice(0x0000F760, 0x90), 0x0000F760, 0x20008A38)

print("\n=== 3c. AD: Event handler around 0x0000EE00..0x0000F010 (USB/BOOT events) ===")
dis(ad_slice(0x0000EE00, 0xC0), 0x0000EE00, 0x20008A38)

print("\n=== 4. AD: memcpy 0x20000964 & SYS_ResetExecute search (0x40001044) ===")
dis(ad_slice(0x20000964, 0x30), 0x20000964, 0x20008A38)
print("--- AD funcs touching 0x40001040 (R8_SAFE_ACCESS_SIG) ---")
for rn, base, buf in [("H", 0x20000000, ad[4:0x7D78]), ("T", 0xDD78, ad[0x7D78:0x2ABAC])]:
    i = 0
    while i + 12 <= len(buf):
        hw = struct.unpack_from("<H", buf, i)[0]
        if (hw & 3) == 3:
            ins = struct.unpack_from("<I", buf, i)[0]
            if (ins & 0xFFFFF07F) == 0x40001037:  # lui rd, 0x40001
                nxt = struct.unpack_from("<I", buf, i + 4)[0]
                if (nxt & 0xFFF0007F) == 0x05700013:  # addi rd, zero, 87 (0x57)
                    print(f"  {rn} 0x{base+i:08X}")
            i += 4
        else:
            i += 2