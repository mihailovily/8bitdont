import re
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from r79_tool import decrypt_dat, load_seed_table

EXE_PATH = Path(r"C:\Users\mihai\Downloads\Ultimate3CPlus102\8BitDo_Update_Gamepad.exe")
GP = 0x20009F58
REGS = [
    "zero","ra","sp","gp","tp","t0","t1","t2","s0","s1",
    "a0","a1","a2","a3","a4","a5","a6","a7","s2","s3",
    "s4","s5","s6","s7","s8","s9","s10","s11","t3","t4","t5","t6",
]


def sext(v, b):
    return v - (1 << b) if (v & (1 << (b - 1))) else v


def dis32(va, ins):
    op, rd, f3 = ins & 0x7F, (ins >> 7) & 31, (ins >> 12) & 7
    rs1, rs2, f7 = (ins >> 15) & 31, (ins >> 20) & 31, (ins >> 25) & 127
    if op == 0x37: return f"lui {REGS[rd]}, 0x{ins & 0xFFFFF000:08x}"
    if op == 0x17: return f"auipc {REGS[rd]}, 0x{ins & 0xFFFFF000:08x} # -> 0x{(va + (ins & 0xFFFFF000)) & 0xFFFFFFFF:08x}"
    if op == 0x6F:
        imm = sext((((ins>>31)&1)<<20)|(((ins>>12)&0xFF)<<12)|(((ins>>20)&1)<<11)|(((ins>>21)&0x3FF)<<1), 21)
        return f"jal {REGS[rd]}, 0x{(va + imm) & 0xFFFFFFFF:08x}"
    if op == 0x67: return f"jalr {REGS[rd]}, {sext(ins >> 20, 12)}({REGS[rs1]})"
    if op == 0x63:
        mn = {0:"beq",1:"bne",4:"blt",5:"bge",6:"bltu",7:"bgeu"}.get(f3, f"br{f3}")
        imm = sext((((ins>>31)&1)<<12)|(((ins>>7)&1)<<11)|(((ins>>25)&0x3F)<<5)|(((ins>>8)&0xF)<<1), 13)
        return f"{mn} {REGS[rs1]}, {REGS[rs2]}, 0x{(va + imm) & 0xFFFFFFFF:08x}"
    if op == 0x03:
        mn = {0:"lb",1:"lh",2:"lw",4:"lbu",5:"lhu"}.get(f3, f"ld{f3}")
        imm = sext(ins >> 20, 12)
        note = f" # [0x{(GP + imm) & 0xFFFFFFFF:08x}]" if rs1 == 3 else ""
        return f"{mn} {REGS[rd]}, {imm}({REGS[rs1]}){note}"
    if op == 0x23:
        mn = {0:"sb",1:"sh",2:"sw"}.get(f3, f"st{f3}")
        imm = sext(((ins >> 25) << 5) | rd, 12)
        note = f" # [0x{(GP + imm) & 0xFFFFFFFF:08x}]" if rs1 == 3 else ""
        return f"{mn} {REGS[rs2]}, {imm}({REGS[rs1]}){note}"
    if op == 0x13:
        imm = sext(ins >> 20, 12)
        if f3 == 1 and f7 == 0x14: return f"bseti {REGS[rd]}, {REGS[rs1]}, {rs2}"
        if f3 == 1 and f7 == 0x24: return f"bclri {REGS[rd]}, {REGS[rs1]}, {rs2}"
        if f3 in (1, 5):
            mn = "slli" if f3 == 1 else ("srai" if f7 & 0x20 else "srli")
            return f"{mn} {REGS[rd]}, {REGS[rs1]}, {rs2}"
        mn = {0:"addi",2:"slti",3:"sltiu",4:"xori",6:"ori",7:"andi"}.get(f3, f"opI{f3}")
        note = f" # =0x{(GP + imm) & 0xFFFFFFFF:08x}" if (f3 == 0 and rs1 == 3) else ""
        return f"{mn} {REGS[rd]}, {REGS[rs1]}, {imm}{note}"
    if op == 0x33:
        mn = {(0,0):"add",(0,32):"sub",(4,0):"xor",(6,0):"or",(7,0):"and"}.get((f3, f7), f"r{f3}_{f7}")
        return f"{mn} {REGS[rd]}, {REGS[rs1]}, {REGS[rs2]}"
    return f".word 0x{ins:08x}"


def dis16(va, hw):
    q, f3, rd, rs2 = hw & 3, (hw >> 13) & 7, (hw >> 7) & 31, (hw >> 2) & 31
    r1p, r2p = ((hw >> 7) & 7) + 8, ((hw >> 2) & 7) + 8
    if q == 0:
        if f3 in (1, 5):
            imm = (((hw>>12)&1)<<0)|(((hw>>5)&1)<<1)|(((hw>>6)&1)<<2)|(((hw>>10)&3)<<3)
            return f"{'xw.lbu' if f3 == 1 else 'xw.sb'} {REGS[r2p]}, {imm}({REGS[r1p]})"
        if f3 in (2, 6):
            imm = (((hw>>10)&7)<<3)|(((hw>>6)&1)<<2)|(((hw>>5)&1)<<6)
            return f"{'c.lw' if f3 == 2 else 'c.sw'} {REGS[r2p]}, {imm}({REGS[r1p]})"
    if q == 1:
        if f3 == 0: return "c.nop" if rd == 0 else f"c.addi {REGS[rd]}, {sext((((hw>>12)&1)<<5)|rs2, 6)}"
        if f3 in (1, 5):
            imm = sext((((hw>>12)&1)<<11)|(((hw>>8)&1)<<10)|(((hw>>9)&3)<<8)|(((hw>>6)&1)<<7)|
                       (((hw>>7)&1)<<6)|(((hw>>2)&1)<<5)|(((hw>>11)&1)<<4)|(((hw>>3)&7)<<1), 12)
            return f"{'c.jal' if f3 == 1 else 'c.j'} 0x{(va + imm) & 0xFFFFFFFF:08x}"
        if f3 == 2: return f"c.li {REGS[rd]}, {sext((((hw>>12)&1)<<5)|rs2, 6)}"
        if f3 == 3 and rd == 2:
            imm = sext((((hw>>12)&1)<<9)|(((hw>>6)&1)<<4)|(((hw>>5)&1)<<6)|(((hw>>3)&3)<<7)|(((hw>>2)&1)<<5), 10)
            return f"c.addi16sp sp, {imm}"
        if f3 == 3 and rd != 0:
            imm = sext((((hw>>12)&1)<<17)|(rs2<<12), 18) & 0xFFFFFFFF
            return f"c.lui {REGS[rd]}, 0x{imm:08x}"
        if f3 in (6, 7):
            imm = sext((((hw>>12)&1)<<8)|(((hw>>10)&3)<<3)|(((hw>>5)&3)<<6)|(((hw>>3)&3)<<1)|(((hw>>2)&1)<<5), 9)
            return f"{'c.beqz' if f3 == 6 else 'c.bnez'} {REGS[r1p]}, 0x{(va + imm) & 0xFFFFFFFF:08x}"
    if q == 2:
        if f3 == 2: return f"c.lwsp {REGS[rd]}, {(((hw>>12)&1)<<5)|(((hw>>4)&7)<<2)|(((hw>>2)&3)<<6)}(sp)"
        if f3 == 4:
            b12 = (hw >> 12) & 1
            if not b12 and rs2 == 0: return "ret" if rd == 1 else f"c.jr {REGS[rd]}"
            if not b12: return f"c.mv {REGS[rd]}, {REGS[rs2]}"
            return f"c.jalr {REGS[rd]}" if rs2 == 0 else f"c.add {REGS[rd]}, {REGS[rs2]}"
        if f3 == 6: return f"c.swsp {REGS[rs2]}, {(((hw>>9)&15)<<2)|(((hw>>7)&3)<<6)}(sp)"
    return f".half 0x{hw:04x}"


def read_va(raw, va, n):
    off = (4 + va - 0x20000000) if va >= 0x20000000 else (va - 0x6000)
    return raw[off : off + n]


def dump_code(raw, title, start_va, end_va):
    print(f"\n=== {title} (0x{start_va:08x}..0x{end_va:08x}) ===")
    buf = read_va(raw, start_va, end_va - start_va)
    off = 0
    while off + 2 <= len(buf):
        va = start_va + off
        hw = struct.unpack_from("<H", buf, off)[0]
        if (hw & 3) == 3 and off + 4 <= len(buf):
            print(f"  {va:08x}: {dis32(va, struct.unpack_from('<I', buf, off)[0])}")
            off += 4
        else:
            print(f"  {va:08x}: {dis16(va, hw)}")
            off += 2


def inspect_exe(path: Path):
    print(f"\n=== PE Audit: {path.name} ===")
    if not path.is_file():
        print("  Not found")
        return
    data = path.read_bytes()
    pe_off = struct.unpack_from("<I", data, 0x3C)[0]
    mach, nsec = struct.unpack_from("<HH", data, pe_off + 4)
    magic = struct.unpack_from("<H", data, pe_off + 24)[0]
    print(f"  Size={len(data)}B, Machine=0x{mach:04x}, PE={'PE32+' if magic == 0x20B else 'PE32'}, Sections={nsec}")

    for pat in (b"2DC8", b"2dc8", b"2066", b"2069", b"hid_", b"HidD_", b"WriteFile", b"ReadFile"):
        cnt = data.count(pat) + data.count(pat.decode().encode("utf-16le"))
        if cnt:
            print(f"  pattern {pat.decode()!r}: {cnt} hits")

    ascii_hits = sorted(set(
        m.group(0).decode("ascii")
        for m in re.finditer(rb"[\x20-\x7e]{5,80}", data)
        if any(k in m.group(0).lower() for k in (b"vid_", b"2dc8", b"boot", b"flash", b"erase", b"checksum", b"cmd", b"0xc0", b"0xc3", b"hid_write"))
    ))
    utf16_hits = sorted(set(
        m.group(0).decode("utf-16le")
        for m in re.finditer(rb"(?:[\x20-\x7e]\x00){5,80}", data)
        if any(k in m.group(0).decode("utf-16le").lower() for k in ("vid_", "2dc8", "boot", "flash", "erase", "checksum", "2066", "2069", "5750", "5751"))
    ))
    print(f"  Interesting ASCII ({len(ascii_hits)}):")
    for s in ascii_hits[:25]:
        print(f"    {s!r}")
    print(f"  Interesting UTF-16 ({len(utf16_hits)}):")
    for s in utf16_hits[:25]:
        print(f"    {s!r}")


def main():
    seed = load_seed_table(str(ROOT / "r79_masks.json"))
    dat = ROOT / "firmware" / "Ultimate_3C_Plus_r79_V1.02.dat"
    _, raw = decrypt_dat(str(dat), seed)

    dump_code(raw, "Vendor HID dispatcher head (0x000144C0..0x000146A0)", 0x000144C0, 0x000146A0)
    dump_code(raw, "USB EP3 / if1 handler (0x200035B0..0x200036A0)", 0x200035B0, 0x200036A0)
    inspect_exe(EXE_PATH)


if __name__ == "__main__":
    main()