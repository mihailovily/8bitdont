import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from r79_tool import decrypt_dat, load_seed_table

GP = 0x20009F58
regs = [
    "zero","ra","sp","gp","tp","t0","t1","t2","s0","s1",
    "a0","a1","a2","a3","a4","a5","a6","a7","s2","s3",
    "s4","s5","s6","s7","s8","s9","s10","s11","t3","t4","t5","t6",
]

def sext(v, b):
    return v - (1 << b) if (v & (1 << (b - 1))) else v

def dis32(va, ins):
    op, rd, f3, rs1, rs2, f7 = ins & 0x7F, (ins>>7)&31, (ins>>12)&7, (ins>>15)&31, (ins>>20)&31, (ins>>25)&127
    if op == 0x37: return f"lui {regs[rd]}, 0x{ins & 0xFFFFF000:08x}"
    if op == 0x17: return f"auipc {regs[rd]}, 0x{ins & 0xFFFFF000:08x} # -> 0x{(va + (ins & 0xFFFFF000)) & 0xFFFFFFFF:08x}"
    if op == 0x6F:
        imm = sext((((ins>>31)&1)<<20)|(((ins>>12)&0xFF)<<12)|(((ins>>20)&1)<<11)|(((ins>>21)&0x3FF)<<1), 21)
        return f"jal {regs[rd]}, 0x{(va + imm) & 0xFFFFFFFF:08x}"
    if op == 0x67: return f"jalr {regs[rd]}, {sext(ins>>20,12)}({regs[rs1]})"
    if op == 0x63:
        mn = {0:"beq",1:"bne",4:"blt",5:"bge",6:"bltu",7:"bgeu"}.get(f3, f"br{f3}")
        imm = sext((((ins>>31)&1)<<12)|(((ins>>7)&1)<<11)|(((ins>>25)&0x3F)<<5)|(((ins>>8)&0xF)<<1), 13)
        return f"{mn} {regs[rs1]}, {regs[rs2]}, 0x{(va + imm) & 0xFFFFFFFF:08x}"
    if op == 0x03:
        mn = {0:"lb",1:"lh",2:"lw",4:"lbu",5:"lhu"}.get(f3, f"ld{f3}")
        imm = sext(ins>>20, 12)
        note = f" # [0x{(GP + imm) & 0xFFFFFFFF:08x}]" if rs1 == 3 else ""
        return f"{mn} {regs[rd]}, {imm}({regs[rs1]}){note}"
    if op == 0x23:
        mn = {0:"sb",1:"sh",2:"sw"}.get(f3, f"st{f3}")
        imm = sext(((ins>>25)<<5)|rd, 12)
        note = f" # [0x{(GP + imm) & 0xFFFFFFFF:08x}]" if rs1 == 3 else ""
        return f"{mn} {regs[rs2]}, {imm}({regs[rs1]}){note}"
    if op == 0x13:
        if f3 == 1 and f7 == 0x14: return f"bseti {regs[rd]}, {regs[rs1]}, {rs2}"
        if f3 == 1 and f7 == 0x24: return f"bclri {regs[rd]}, {regs[rs1]}, {rs2}"
        imm = sext(ins>>20, 12)
        if f3 in (1, 5): return f"{'slli' if f3==1 else ('srai' if f7&0x20 else 'srli')} {regs[rd]}, {regs[rs1]}, {rs2}"
        mn = {0:"addi",2:"slti",3:"sltiu",4:"xori",6:"ori",7:"andi"}.get(f3, f"opI{f3}")
        return f"{mn} {regs[rd]}, {regs[rs1]}, {imm}"
    if op == 0x33:
        mn = {(0,0):"add",(0,32):"sub",(4,0):"xor",(6,0):"or",(7,0):"and"}.get((f3,f7), f"r{f3}_{f7}")
        return f"{mn} {regs[rd]}, {regs[rs1]}, {regs[rs2]}"
    return f".word 0x{ins:08x}"

def read_buf(raw, va, n):
    off = (4 + va - 0x20000000) if va >= 0x20000000 else (va - 0x6000)
    return raw[off:off+n]

def dump(raw, title, start_va, end_va):
    print(f"\n=== {title} (0x{start_va:08x}..0x{end_va:08x}) ===")
    buf = read_buf(raw, start_va, end_va - start_va)
    off = 0
    while off + 2 <= len(buf):
        va = start_va + off
        hw = struct.unpack_from("<H", buf, off)[0]
        if (hw & 3) == 3 and off + 4 <= len(buf):
            print(f"  {va:08x}: {dis32(va, struct.unpack_from('<I', buf, off)[0])}")
            off += 4
        else:
            print(f"  {va:08x}: .half 0x{hw:04x}")
            off += 2

seed = load_seed_table(str(ROOT / "r79_masks.json"))
_, raw = decrypt_dat(str(ROOT / "firmware" / "Ultimate_3C_Plus_r79_V1.02.dat"), seed)
regions = [("HIGH", 0x20000000, raw[4:4+0x92F8]), ("TEXT", 0x0000F2FC, raw[0x92FC:0x32C04])]

dc_refs, bset_hits, call_3746 = [], [], []
for _, base, buf in regions:
    off, hi = 0, {}
    while off + 2 <= len(buf):
        hw = struct.unpack_from("<H", buf, off)[0]
        va = base + off
        if (hw & 3) == 3 and off + 4 <= len(buf):
            ins = struct.unpack_from("<I", buf, off)[0]
            op, rd, f3, rs1, rs2, f7 = ins & 0x7F, (ins>>7)&31, (ins>>12)&7, (ins>>15)&31, (ins>>20)&31, (ins>>25)&127
            if op == 0x17:
                hi[rd] = (va + (ins & 0xFFFFF000)) & 0xFFFFFFFF
            elif op == 0x37:
                hi[rd] = ins & 0xFFFFF000
            elif op == 0x13 and f3 == 1 and f7 == 0x14 and rs2 in (21, 25, 26, 30):
                bset_hits.append((va, rs2))
            elif op in (0x03, 0x13, 0x23) and rs1 in hi:
                imm = sext(((ins>>25)<<5)|rd, 12) if op == 0x23 else sext(ins>>20, 12)
                addr = (hi[rs1] + imm) & 0xFFFFFFFF
                if 0x2000DC1C <= addr <= 0x2000DC2B:
                    dc_refs.append((va, addr, dis32(va, ins)))
                if op != 0x23:
                    hi.pop(rd, None)
            elif op == 0x6F:
                imm = sext((((ins>>31)&1)<<20)|(((ins>>12)&0xFF)<<12)|(((ins>>20)&1)<<11)|(((ins>>21)&0x3FF)<<1), 21)
                if ((va + imm) & 0xFFFFFFFF) == 0x20003746:
                    call_3746.append(va)
            elif op == 0x67 and rs1 in hi:
                if ((hi[rs1] + sext(ins>>20, 12)) & 0xFFFFFFFF) == 0x20003746:
                    call_3746.append(va)
                hi.pop(rd, None)
            elif op not in (0x63, 0x23):
                hi.pop(rd, None)
            off += 4
        else:
            q, f3 = hw & 3, (hw>>13)&7
            if q == 1 and f3 in (1, 5):
                imm = sext((((hw>>12)&1)<<11)|(((hw>>8)&1)<<10)|(((hw>>9)&3)<<8)|(((hw>>6)&1)<<7)|
                           (((hw>>7)&1)<<6)|(((hw>>2)&1)<<5)|(((hw>>11)&1)<<4)|(((hw>>3)&7)<<1), 12)
                if ((va + imm) & 0xFFFFFFFF) == 0x20003746:
                    call_3746.append(va)
            off += 2

print("=== Callers of 0x20003746 ===")
print(" ", [hex(x) for x in call_3746])

print("\n=== bseti for bits 21, 25, 26, 30 ===")
for va, bit in bset_hits:
    print(f"  0x{va:08x}: bit {bit}")

print("\n=== Refs to 0x2000DC1C..0x2000DC28 ===")
for va, addr, txt in dc_refs:
    print(f"  0x{va:08x} -> 0x{addr:08x}  ({txt})")

extra = [va for va, _, _ in dc_refs if not (0x200036FC <= va <= 0x200038C0)]
if extra:
    lo = max(0x0000F2FC if extra[0] < 0x20000000 else 0x20000000, min(extra) - 0x40)
    dump(raw, "Remap writer", lo, max(extra) + 0x40)