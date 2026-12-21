import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from r79_tool import decrypt_dat, load_seed_table

seed = load_seed_table()
_, gp = decrypt_dat(ROOT / "firmware" / "Ultimate_3C_Plus_r79_V1.02.dat", seed)
ad = (ROOT / "firmware" / "3c_plus_ad.bin").read_bytes()

REGS = [
    "zero","ra","sp","gp","tp","t0","t1","t2","s0","s1",
    "a0","a1","a2","a3","a4","a5","a6","a7","s2","s3",
    "s4","s5","s6","s7","s8","s9","s10","s11","t3","t4","t5","t6",
]


def sext(v: int, b: int) -> int:
    return v - (1 << b) if (v & (1 << (b - 1))) else v


def dis(buf: bytes, va0: int, gp_val: int) -> None:
    i = 0
    while i + 2 <= len(buf):
        va = va0 + i
        hw = struct.unpack_from("<H", buf, i)[0]
        if (hw & 3) == 3 and i + 4 <= len(buf):
            ins = struct.unpack_from("<I", buf, i)[0]
            op, rd, f3, rs1, rs2, f7 = ins & 0x7F, (ins>>7)&31, (ins>>12)&7, (ins>>15)&31, (ins>>20)&31, (ins>>25)&127
            if op == 0x37: s = f"lui {REGS[rd]}, 0x{ins&0xFFFFF000:08x}"
            elif op == 0x17: s = f"auipc {REGS[rd]}, 0x{ins&0xFFFFF000:08x} # 0x{(va+(ins&0xFFFFF000))&0xFFFFFFFF:08x}"
            elif op == 0x6F:
                imm = sext((((ins>>31)&1)<<20)|(((ins>>12)&0xFF)<<12)|(((ins>>20)&1)<<11)|(((ins>>21)&0x3FF)<<1), 21)
                s = f"jal {REGS[rd]}, 0x{(va+imm)&0xFFFFFFFF:08x}"
            elif op == 0x67: s = f"jalr {REGS[rd]}, {sext(ins>>20,12)}({REGS[rs1]})"
            elif op == 0x63:
                mn = {0:"beq",1:"bne",4:"blt",5:"bge",6:"bltu",7:"bgeu"}.get(f3, f"br{f3}")
                imm = sext((((ins>>31)&1)<<12)|(((ins>>7)&1)<<11)|(((ins>>25)&0x3F)<<5)|(((ins>>8)&0xF)<<1), 13)
                s = f"{mn} {REGS[rs1]}, {REGS[rs2]}, 0x{(va+imm)&0xFFFFFFFF:08x}"
            elif op == 0x03:
                mn = {0:"lb",1:"lh",2:"lw",4:"lbu",5:"lhu"}.get(f3, f"ld{f3}")
                imm = sext(ins>>20, 12)
                s = f"{mn} {REGS[rd]}, {imm}({REGS[rs1]})" + (f" # [0x{(gp_val+imm)&0xFFFFFFFF:08x}]" if rs1 == 3 else "")
            elif op == 0x23:
                mn = {0:"sb",1:"sh",2:"sw"}.get(f3, f"st{f3}")
                imm = sext(((ins>>25)<<5)|rd, 12)
                s = f"{mn} {REGS[rs2]}, {imm}({REGS[rs1]})" + (f" # [0x{(gp_val+imm)&0xFFFFFFFF:08x}]" if rs1 == 3 else "")
            elif op == 0x13:
                imm = sext(ins>>20, 12)
                if f3 == 1 and f7 == 0x14: s = f"bseti {REGS[rd]}, {REGS[rs1]}, {rs2}"
                elif f3 == 1 and f7 == 0x24: s = f"bclri {REGS[rd]}, {REGS[rs1]}, {rs2}"
                elif f3 in (1, 5): s = f"{'slli' if f3==1 else ('srai' if f7&0x20 else 'srli')} {REGS[rd]}, {REGS[rs1]}, {rs2}"
                else:
                    mn = {0:"addi",2:"slti",3:"sltiu",4:"xori",6:"ori",7:"andi"}.get(f3, f"i{f3}")
                    s = f"{mn} {REGS[rd]}, {REGS[rs1]}, {imm}" + (f" # 0x{(gp_val+imm)&0xFFFFFFFF:08x}" if (f3==0 and rs1==3) else "")
            elif op == 0x33:
                mn = {(0,0):"add",(0,32):"sub",(4,0):"xor",(6,0):"or",(7,0):"and"}.get((f3,f7), f"r{f3}_{f7}")
                s = f"{mn} {REGS[rd]}, {REGS[rs1]}, {REGS[rs2]}"
            else: s = f".word 0x{ins:08x}"
            print(f"  {va:08X}: {ins:08x}  {s}")
            i += 4
        else:
            q, f3 = hw & 3, (hw >> 13) & 7
            rd, rs2 = (hw >> 7) & 31, (hw >> 2) & 31
            r1p, r2p = ((hw >> 7) & 7) + 8, ((hw >> 2) & 7) + 8
            if q == 1 and f3 in (1, 5):
                imm = sext((((hw>>12)&1)<<11)|(((hw>>8)&1)<<10)|(((hw>>9)&3)<<8)|(((hw>>6)&1)<<7)|
                           (((hw>>7)&1)<<6)|(((hw>>2)&1)<<5)|(((hw>>11)&1)<<4)|(((hw>>3)&7)<<1), 12)
                s = f"{'c.jal' if f3==1 else 'c.j'} 0x{(va+imm)&0xFFFFFFFF:08x}"
            elif q == 1 and f3 in (6, 7):
                imm = sext((((hw>>12)&1)<<8)|(((hw>>10)&3)<<3)|(((hw>>5)&3)<<6)|(((hw>>3)&3)<<1)|(((hw>>2)&1)<<5), 9)
                s = f"{'c.beqz' if f3==6 else 'c.bnez'} {REGS[r1p]}, 0x{(va+imm)&0xFFFFFFFF:08x}"
            elif q == 1 and f3 == 2: s = f"c.li {REGS[rd]}, {sext((((hw>>12)&1)<<5)|rs2, 6)}"
            elif q == 2 and f3 == 4 and not ((hw>>12)&1) and rs2 == 0: s = "ret" if rd == 1 else f"c.jr {REGS[rd]}"
            elif q == 2 and f3 == 4 and not ((hw>>12)&1): s = f"c.mv {REGS[rd]}, {REGS[rs2]}"
            elif q == 0 and f3 == 1:
                imm = (((hw>>12)&1)<<0)|(((hw>>5)&1)<<1)|(((hw>>6)&1)<<2)|(((hw>>10)&3)<<3)
                s = f"xw.lbu {REGS[r2p]}, {imm}({REGS[r1p]})"
            elif q == 0 and f3 == 5:
                imm = (((hw>>12)&1)<<0)|(((hw>>5)&1)<<1)|(((hw>>6)&1)<<2)|(((hw>>10)&3)<<3)
                s = f"xw.sb {REGS[r2p]}, {imm}({REGS[r1p]})"
            else: s = f".half 0x{hw:04x}"
            print(f"  {va:08X}: {hw:04x}      {s}")
            i += 2


def gp_slice(va, n):
    off = (4 + va - 0x20000000) if va >= 0x20000000 else (va - 0x6000)
    return gp[off:off+n]


def ad_slice(va, n):
    if 0x20000000 <= va < 0x20007D74: off = 4 + va - 0x20000000
    elif 0x20007D74 <= va < 0x200083C0: off = 0x2ABAC + va - 0x20007D74
    else: off = va - 0x6000
    return ad[off:off+n]


print("=== 1. Exact raw hex at all planned hook sites ===")
for name, buf in [
    ("GP 0x00014D6C (10B)", gp_slice(0x00014D6C, 10)),
    ("AD 0x2000265C (8B) ", ad_slice(0x2000265C, 8)),
    ("AD 0x20002AE2 (20B)", ad_slice(0x20002AE2, 20)),
    ("AD 0x2000348A (18B)", ad_slice(0x2000348A, 18)),
    ("AD 0x2000389C (8B) ", ad_slice(0x2000389C, 8)),
    ("AD 0x20003BC2 (20B)", ad_slice(0x20003BC2, 20)),
    ("AD 0x20003CDA (10B)", ad_slice(0x20003CDA, 10)),
]:
    print(f"  {name}: {buf.hex()}")

print("\n=== 2. GP paddle remap 0x200036FC..0x20003748 ===")
dis(gp_slice(0x200036FC, 0x4C), 0x200036FC, 0x20009F58)

print("\n=== 3. GP rumble init 0x00014FB4..0x00015014 & set_rumble_4ch 0x0001531C..0x00015380 ===")
dis(gp_slice(0x00014FB4, 0x60), 0x00014FB4, 0x20009F58)
print("---")
dis(gp_slice(0x0001531C, 0x64), 0x0001531C, 0x20009F58)

print("\n=== 4. AD dead BLE RAM candidates in .data (0x20008130..0x200081A0) ===")
d_off = 0x2ABAC + (0x20008130 - 0x20007D74)
for off in range(0, 0x70, 16):
    chunk = ad[d_off + off : d_off + off + 16]
    asc = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
    print(f"  {0x20008130+off:08X}: {chunk.hex(' ')}  |{asc}|")

print("\n=== 4b. AD XREFs to 0x20008130..0x200081A0 ===")
AD_GP = 0x20008A38
for rname, base, buf in [("H", 0x20000000, ad[4:0x7D78]), ("T", 0xDD78, ad[0x7D78:0x2ABAC])]:
    i, hi = 0, {}
    while i + 2 <= len(buf):
        hw = struct.unpack_from("<H", buf, i)[0]
        va = base + i
        if (hw & 3) == 3 and i + 4 <= len(buf):
            ins = struct.unpack_from("<I", buf, i)[0]
            op, rd, f3, rs1 = ins & 0x7F, (ins>>7)&31, (ins>>12)&7, (ins>>15)&31
            if op == 0x17: hi[rd] = (va + (ins & 0xFFFFF000)) & 0xFFFFFFFF
            elif op == 0x37: hi[rd] = ins & 0xFFFFF000
            elif op in (0x03, 0x13, 0x23):
                imm = sext(((ins>>25)<<5)|rd, 12) if op == 0x23 else sext(ins>>20, 12)
                if rs1 == 3:
                    t = (AD_GP + imm) & 0xFFFFFFFF
                    if 0x20008130 <= t < 0x200081A0:
                        print(f"  GP   {rname} 0x{va:08X} -> 0x{t:08X}")
                elif rs1 in hi:
                    t = (hi[rs1] + imm) & 0xFFFFFFFF
                    if 0x20008130 <= t < 0x200081A0:
                        print(f"  PAIR {rname} 0x{va:08X} -> 0x{t:08X}")
                if op != 0x23: hi.pop(rd, None)
            elif op not in (0x63, 0x23):
                hi.pop(rd, None)
            i += 4
        else:
            i += 2

print("\n=== 5. AD 0x0001078C target & USB task [0x200083CC] event 0x200 ===")
hw_78c = struct.unpack_from("<H", ad_slice(0x0001078C, 2), 0)[0]
imm = sext((((hw_78c>>12)&1)<<11)|(((hw_78c>>8)&1)<<10)|(((hw_78c>>9)&3)<<8)|(((hw_78c>>6)&1)<<7)|
           (((hw_78c>>7)&1)<<6)|(((hw_78c>>2)&1)<<5)|(((hw_78c>>11)&1)<<4)|(((hw_78c>>3)&7)<<1), 12)
print(f"  0x0001078C (0x{hw_78c:04X}) -> c.jal 0x{(0x0001078C + imm)&0xFFFFFFFF:08X}")
# Find where [0x200083CC] is written (task registration)
for rname, base, buf in [("H", 0x20000000, ad[4:0x7D78]), ("T", 0xDD78, ad[0x7D78:0x2ABAC])]:
    i = 0
    while i + 4 <= len(buf):
        hw = struct.unpack_from("<H", buf, i)[0]
        if (hw & 3) == 3:
            ins = struct.unpack_from("<I", buf, i)[0]
            op, rd, rs1 = ins & 0x7F, (ins>>7)&31, (ins>>15)&31
            if rs1 == 3 and op in (0x03, 0x13, 0x23):
                imm2 = sext(((ins>>25)<<5)|rd, 12) if op == 0x23 else sext(ins>>20, 12)
                if ((AD_GP + imm2) & 0xFFFFFFFF) == 0x200083CC:
                    print(f"  [0x200083CC] ref: {rname} 0x{base+i:08X} op=0x{op:02X}")
            i += 4
        else:
            i += 2