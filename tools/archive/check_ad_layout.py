import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "csrc"))

from build import find_gcc
from r79_tool import decrypt_dat, load_seed_table

gcc = Path(find_gcc(None))
objdump = str(gcc.with_name(gcc.name.replace("gcc", "objdump")))
ad_elf = str(ROOT / "firmware" / "3c_plus_ad.elf")
ad = (ROOT / "firmware" / "3c_plus_ad.bin").read_bytes()
_, gp = decrypt_dat(ROOT / "firmware" / "Ultimate_3C_Plus_r79_V1.02.dat", load_seed_table())


def sext(v: int, b: int) -> int:
    return v - (1 << b) if (v & (1 << (b - 1))) else v


def od(elf: str, start: int, stop: int, title: str) -> None:
    print(f"\n=== {title} (0x{start:08X}..0x{stop:08X}) ===")
    out = subprocess.check_output(
        [objdump, "-d", "--start-address", hex(start), "--stop-address", hex(stop), elf],
        text=True,
    )
    for line in out.splitlines():
        if ":" in line and "file format" not in line and "Disassembly" not in line:
            print(line)


def scan_refs_aligned(raw_bin: bytes, high_len: int, text_end: int, data_off: int, data_va: int, data_len: int, dead_ranges: list[tuple[int, int]]):
    text_va0 = 0x6000 + 4 + high_len
    segs = [("H", 0x20000000, raw_bin[4 : 4 + high_len]), ("T", text_va0, raw_bin[4 + high_len : text_end])]
    in_dead = lambda a: any(lo <= a < hi for lo, hi in dead_ranges)
    code_hits = []
    for rn, base, buf in segs:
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
                    if in_dead(t) and not in_dead(va):
                        code_hits.append((rn, va, t, "JAL"))
                elif op in (0x03, 0x13, 0x23, 0x67) and rs1 in hi:
                    imm = sext(((ins>>25)<<5)|rd, 12) if op == 0x23 else sext(ins >> 20, 12)
                    t = (hi[rs1] + imm) & 0xFFFFFFFF
                    if in_dead(t) and not in_dead(va):
                        code_hits.append((rn, va, t, f"PAIR({op:02X})"))
                    if op != 0x23:
                        hi.pop(rd, None)
                elif op not in (0x63, 0x23):
                    hi.pop(rd, None)
                i += 4
            else:
                if (hw & 3) == 1 and ((hw >> 13) & 7) in (1, 5):
                    imm = sext((((hw>>12)&1)<<11)|(((hw>>8)&1)<<10)|(((hw>>9)&3)<<8)|(((hw>>6)&1)<<7)|
                               (((hw>>7)&1)<<6)|(((hw>>2)&1)<<5)|(((hw>>11)&1)<<4)|(((hw>>3)&7)<<1), 12)
                    t = (va + imm) & 0xFFFFFFFF
                    if in_dead(t) and not in_dead(va):
                        code_hits.append((rn, va, t, "CJ"))
                i += 2
    data_hits = []
    for off in range(0, data_len - 3, 4):
        v = struct.unpack_from("<I", raw_bin, data_off + off)[0]
        if in_dead(v):
            data_hits.append((data_va + off, v))
    return code_hits, data_hits


od(ad_elf, 0x20003CC8, 0x20003D00, "AD 0x20003CC8..0x20003D00 (around 3CD8/3CDA)")

for name, lo, hi in [
    ("AD BLE_A (0x0FB84..0x105A2, 2590B)", 0x0FB84, 0x105A2),
    ("AD GAPRole/Bond (0x2B300..0x2C800, 5376B)", 0x2B300, 0x2C800),
]:
    dead_set = [(lo, hi), (0x10088, 0x105A2), (0x108A4, 0x10ADA)]
    ch, dh = scan_refs_aligned(ad, 0x7D74, 0x2ABAC, 0x2ABAC, 0x20007D74, 0x64C, dead_set)
    ch_in = [x for x in ch if lo <= x[2] < hi]
    dh_in = [x for x in dh if lo <= x[1] < hi]
    print(f"\n=== {name} ===")
    print(f"  External code refs ({len(ch_in)}):")
    for rn, va, t, kind in ch_in[:25]:
        print(f"    {rn} 0x{va:08X} -> 0x{t:08X} [{kind}]")
    print(f"  .data ptrs ({len(dh_in)}):", [f"0x{a:08X}->0x{v:08X}" for a, v in dh_in[:15]])

with tempfile.TemporaryDirectory() as td:
    gp_elf = Path(td) / "gp.elf"
    high = gp[4 : 4 + 0x92F8]
    off_f, off_h = 0x1000, (0x1000 + len(gp) + 3) & ~3
    shstr = b"\x00.flash\x00.highcode\x00.shstrtab\x00"
    off_s = (off_h + len(high) + 3) & ~3
    off_sh = (off_s + len(shstr) + 3) & ~3
    ehdr = struct.pack("<16sHHIIIIIHHHHHH", b"\x7fELF\x01\x01\x01" + b"\x00"*9, 2, 243, 1, 0xF2FC, 52, off_sh, 1, 52, 32, 2, 40, 4, 3)
    ph = struct.pack("<IIIIIIII", 1, off_f, 0x6000, 0x6000, len(gp), len(gp), 5, 4) + struct.pack("<IIIIIIII", 1, off_h, 0x20000000, 0x20000000, len(high), len(high), 7, 4)
    sh = b"".join([
        struct.pack("<10I", 0,0,0,0,0,0,0,0,0,0),
        struct.pack("<10I", 1, 1, 6, 0x6000, off_f, len(gp), 0, 0, 4, 0),
        struct.pack("<10I", 8, 1, 7, 0x20000000, off_h, len(high), 0, 0, 4, 0),
        struct.pack("<10I", 18, 3, 0, 0, off_s, len(shstr), 0, 0, 1, 0),
    ])
    buf = bytearray(ehdr + ph)
    for o, b in ((off_f, gp), (off_h, high), (off_s, shstr), (off_sh, sh)):
        buf.extend(b"\x00" * (o - len(buf)) + b)
    gp_elf.write_bytes(buf)
    od(str(gp_elf), 0x200046C0, 0x20004740, "GP 0x200046C0..0x20004740 (setup of s0 & sp+28)")