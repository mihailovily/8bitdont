import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
raw = (ROOT / "firmware" / "3c_plus_ad.bin").read_bytes()

FLASH_BASE = 0x00006000
GP = 0x20008A38
REGS = [
    "zero","ra","sp","gp","tp","t0","t1","t2","s0","s1",
    "a0","a1","a2","a3","a4","a5","a6","a7","s2","s3",
    "s4","s5","s6","s7","s8","s9","s10","s11","t3","t4","t5","t6",
]


def sext(v: int, b: int) -> int:
    return v - (1 << b) if (v & (1 << (b - 1))) else v


def va_to_off(va: int) -> int:
    if 0x20000000 <= va < 0x20007D74:
        return 4 + (va - 0x20000000)
    if 0x20007D74 <= va < 0x200083C0:
        return 0x2ABAC + (va - 0x20007D74)
    if FLASH_BASE <= va < FLASH_BASE + len(raw):
        return va - FLASH_BASE
    raise ValueError(f"Unmapped VA 0x{va:08X}")


def dis32(va: int, ins: int) -> str:
    op, rd, f3, rs1, rs2, f7 = ins & 0x7F, (ins>>7)&31, (ins>>12)&7, (ins>>15)&31, (ins>>20)&31, (ins>>25)&127
    if op == 0x37: return f"lui {REGS[rd]}, 0x{ins & 0xFFFFF000:08x}"
    if op == 0x17: return f"auipc {REGS[rd]}, 0x{ins & 0xFFFFF000:08x} # -> 0x{(va + (ins & 0xFFFFF000)) & 0xFFFFFFFF:08x}"
    if op == 0x6F:
        imm = sext((((ins>>31)&1)<<20)|(((ins>>12)&0xFF)<<12)|(((ins>>20)&1)<<11)|(((ins>>21)&0x3FF)<<1), 21)
        return f"jal {REGS[rd]}, 0x{(va + imm) & 0xFFFFFFFF:08x}"
    if op == 0x67: return f"jalr {REGS[rd]}, {sext(ins>>20,12)}({REGS[rs1]})"
    if op == 0x63:
        mn = {0:"beq",1:"bne",4:"blt",5:"bge",6:"bltu",7:"bgeu"}.get(f3, f"br{f3}")
        imm = sext((((ins>>31)&1)<<12)|(((ins>>7)&1)<<11)|(((ins>>25)&0x3F)<<5)|(((ins>>8)&0xF)<<1), 13)
        return f"{mn} {REGS[rs1]}, {REGS[rs2]}, 0x{(va + imm) & 0xFFFFFFFF:08x}"
    if op == 0x03:
        mn = {0:"lb",1:"lh",2:"lw",4:"lbu",5:"lhu"}.get(f3, f"ld{f3}")
        imm = sext(ins>>20, 12)
        note = f" # [0x{(GP + imm) & 0xFFFFFFFF:08x}]" if rs1 == 3 else ""
        return f"{mn} {REGS[rd]}, {imm}({REGS[rs1]}){note}"
    if op == 0x23:
        mn = {0:"sb",1:"sh",2:"sw"}.get(f3, f"st{f3}")
        imm = sext(((ins>>25)<<5)|rd, 12)
        note = f" # [0x{(GP + imm) & 0xFFFFFFFF:08x}]" if rs1 == 3 else ""
        return f"{mn} {REGS[rs2]}, {imm}({REGS[rs1]}){note}"
    if op == 0x13:
        imm = sext(ins>>20, 12)
        if f3 in (1, 5): return f"{'slli' if f3==1 else ('srai' if f7&0x20 else 'srli')} {REGS[rd]}, {REGS[rs1]}, {rs2}"
        mn = {0:"addi",2:"slti",3:"sltiu",4:"xori",6:"ori",7:"andi"}.get(f3, f"opI{f3}")
        note = f" # -> 0x{(GP + imm) & 0xFFFFFFFF:08x}" if (f3 == 0 and rs1 == 3) else ""
        return f"{mn} {REGS[rd]}, {REGS[rs1]}, {imm}{note}"
    if op == 0x33:
        mn = {(0,0):"add",(0,32):"sub",(4,0):"xor",(6,0):"or",(7,0):"and"}.get((f3,f7), f"r{f3}_{f7}")
        return f"{mn} {REGS[rd]}, {REGS[rs1]}, {REGS[rs2]}"
    return f".word 0x{ins:08x}"


def dis16(va: int, hw: int) -> str:
    q, f3 = hw & 3, (hw >> 13) & 7
    rd, rs2 = (hw >> 7) & 31, (hw >> 2) & 31
    r1p, r2p = ((hw >> 7) & 7) + 8, ((hw >> 2) & 7) + 8
    if q == 1 and f3 in (1, 5):
        imm = sext((((hw>>12)&1)<<11)|(((hw>>8)&1)<<10)|(((hw>>9)&3)<<8)|(((hw>>6)&1)<<7)|
                   (((hw>>7)&1)<<6)|(((hw>>2)&1)<<5)|(((hw>>11)&1)<<4)|(((hw>>3)&7)<<1), 12)
        return f"{'c.jal' if f3==1 else 'c.j'} 0x{(va + imm) & 0xFFFFFFFF:08x}"
    if q == 1 and f3 in (6, 7):
        imm = sext((((hw>>12)&1)<<8)|(((hw>>10)&3)<<3)|(((hw>>5)&3)<<6)|(((hw>>3)&3)<<1)|(((hw>>2)&1)<<5), 9)
        return f"{'c.beqz' if f3==6 else 'c.bnez'} {REGS[r1p]}, 0x{(va + imm) & 0xFFFFFFFF:08x}"
    if q == 1 and f3 == 2:
        return f"c.li {REGS[rd]}, {sext((((hw>>12)&1)<<5)|rs2, 6)}"
    if q == 1 and f3 == 0:
        return "c.nop" if rd == 0 else f"c.addi {REGS[rd]}, {sext((((hw>>12)&1)<<5)|rs2, 6)}"
    if q == 1 and f3 == 3 and rd == 2:
        imm = sext((((hw>>12)&1)<<9)|(((hw>>6)&1)<<4)|(((hw>>5)&1)<<6)|(((hw>>3)&3)<<7)|(((hw>>2)&1)<<5), 10)
        return f"c.addi16sp {imm}"
    if q == 2 and f3 == 4:
        b12 = (hw >> 12) & 1
        if not b12 and rs2 == 0: return "ret" if rd == 1 else f"c.jr {REGS[rd]}"
        if not b12: return f"c.mv {REGS[rd]}, {REGS[rs2]}"
        if rs2 == 0: return f"c.jalr {REGS[rd]}"
        return f"c.add {REGS[rd]}, {REGS[rs2]}"
    if q == 0 and f3 == 1:
        imm = (((hw>>12)&1)<<0)|(((hw>>5)&1)<<1)|(((hw>>6)&1)<<2)|(((hw>>10)&3)<<3)
        return f"xw.lbu {REGS[r2p]}, {imm}({REGS[r1p]})"
    if q == 0 and f3 == 5:
        imm = (((hw>>12)&1)<<0)|(((hw>>5)&1)<<1)|(((hw>>6)&1)<<2)|(((hw>>10)&3)<<3)
        return f"xw.sb {REGS[r2p]}, {imm}({REGS[r1p]})"
    if q == 0 and f3 == 2:
        imm = (((hw>>10)&7)<<3)|(((hw>>6)&1)<<2)|(((hw>>5)&1)<<6)
        return f"c.lw {REGS[r2p]}, {imm}({REGS[r1p]})"
    if q == 0 and f3 == 6:
        imm = (((hw>>10)&7)<<3)|(((hw>>6)&1)<<2)|(((hw>>5)&1)<<6)
        return f"c.sw {REGS[r2p]}, {imm}({REGS[r1p]})"
    return f".half 0x{hw:04x}"


def dump(title: str, start_va: int, length: int) -> None:
    print(f"\n=== {title} @ 0x{start_va:08X} ({length}B) ===")
    off0 = va_to_off(start_va)
    buf = raw[off0 : off0 + length]
    i = 0
    while i + 2 <= len(buf):
        va = start_va + i
        hw = struct.unpack_from("<H", buf, i)[0]
        if (hw & 3) == 3 and i + 4 <= len(buf):
            print(f"  {va:08X}: {dis32(va, struct.unpack_from('<I', buf, i)[0])}")
            i += 4
        else:
            print(f"  {va:08X}: {dis16(va, hw)}")
            i += 2


mode_byte = raw[va_to_off(0x2000827C)]
print(f"=== Initial .data[0x2000827C] = {mode_byte} (0x{mode_byte:02X}) ===")
print("  0x20008270..0x20008290:", raw[va_to_off(0x20008270):va_to_off(0x20008290)].hex(" "))

dump("Main loop 0x20002596", 0x20002596, 0x44)
dump("Branch a5==2: 0x0000F0BE", 0x0000F0BE, 0x70)
dump("Branch a5==2: 0x0000F7EE", 0x0000F7EE, 0x90)

print("\n=== GP-relative XREFs to mode (0x2000827C) & USB EP ptrs (0x200084D8..84E8) ===")
watch = {
    0x2000827C: "mode_2000827C",
    0x200084E8: "EP0_buf_ptr",
    0x200084E4: "EP1_XInput_IN_ptr",
    0x200084E0: "EP2_XInput_OUT_ptr",
    0x200084DC: "EP3_Vendor_ptr",
    0x200084D8: "EP4_ptr",
}
for rname, base, buf in [("HIGH", 0x20000000, raw[4 : 0x7D78]), ("TEXT", 0x0000DD78, raw[0x7D78 : 0x2ABAC])]:
    i = 0
    while i + 2 <= len(buf):
        hw = struct.unpack_from("<H", buf, i)[0]
        va = base + i
        if (hw & 3) == 3 and i + 4 <= len(buf):
            ins = struct.unpack_from("<I", buf, i)[0]
            op, rd, f3, rs1 = ins & 0x7F, (ins>>7)&31, (ins>>12)&7, (ins>>15)&31
            if rs1 == 3 and op in (0x03, 0x13, 0x23):
                imm = sext(((ins>>25)<<5)|rd, 12) if op == 0x23 else sext(ins>>20, 12)
                tgt = (GP + imm) & 0xFFFFFFFF
                if tgt in watch:
                    print(f"  {rname} 0x{va:08X} -> {watch[tgt]} ({dis32(va, ins)})")
            i += 4
        else:
            i += 2