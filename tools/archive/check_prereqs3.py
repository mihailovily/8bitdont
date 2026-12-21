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
from tools.archive.check_prereqs2 import find_calls

gcc = Path(find_gcc(None))
objdump = str(gcc.with_name(gcc.name.replace("gcc", "objdump")))
ad_elf = str(ROOT / "firmware" / "3c_plus_ad.elf")

seed = load_seed_table()
_, gp = decrypt_dat(ROOT / "firmware" / "Ultimate_3C_Plus_r79_V1.02.dat", seed)
ad = (ROOT / "firmware" / "3c_plus_ad.bin").read_bytes()


def od(elf: str, start: int, stop: int, title: str) -> None:
    print(f"\n=== {title} (0x{start:08X}..0x{stop:08X}) ===")
    out = subprocess.check_output(
        [objdump, "-d", "--start-address", hex(start), "--stop-address", hex(stop), elf],
        text=True,
    )
    for line in out.splitlines():
        if line.startswith((" ", "\t")) or "Disassembly" not in line and ":" in line:
            print(line)


# 1. AD TMOS task handler 0x20000A02 (events 0x0200, 0x4000, etc.)
od(ad_elf, 0x20000A02, 0x20000B40, "AD TMOS task [0x200083CC] @ 0x20000A02")

# 2. AD SYS_ResetExecute candidates (looking for R8_RST_WDOG_CTRL @ 0x40001044 = offset 68, bit 0)
print("\n=== AD SYS_ResetExecute candidates (writes to 68(a5) with bit 0) ===")
for va in (0x20000338, 0x20000850, 0x200008D6, 0x0000DFDC, 0x0000E0BE, 0x0000E5EA, 0x0000E840, 0x0000E8BC, 0x0000E930, 0x0000EC3A, 0x0000F288):
    out = subprocess.check_output(
        [objdump, "-d", "--start-address", hex(va), "--stop-address", hex(va + 0x28), ad_elf],
        text=True,
    )
    if "68(" in out or "0x44" in out:
        print(f"--- 0x{va:08X} ---")
        for line in out.splitlines():
            if ":" in line and "file format" not in line:
                print(line)

# 3. AD EP2 OUT handler target at 0x20002978 (c.jal) and all callers of 0x20002704
print("\n=== AD Callers of 0x20002704 (EP2 OUT) & 0x2000388C (EP1/EP3 validator) ===")
for rn, va, t in find_calls(ad, 0x7D74, 0x2ABAC, {0x20002704, 0x2000388C}):
    print(f"  {rn} 0x{va:08X} -> 0x{t:08X}")
od(ad_elf, 0x20002958, 0x200029A0, "AD EP2/EP3 OUT ISR")

# 4. GP Callers of 0x00014DDA (RF ch 2/3 RX) + exact objdump of GP 0x20004738..0x200047B0
print("\n=== GP Callers of 0x00014DDA & 0x00014DE6 ===")
gp_callers = find_calls(gp, 0x92F8, 0x32C04, {0x00014DDA, 0x00014DE6})
for rn, va, t in gp_callers:
    print(f"  {rn} 0x{va:08X} -> 0x{t:08X}")

# Build minimal temp ELF for GP to run objdump cleanly on 0x20004738..0x200047B0 and caller of 0x00014DDA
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
    od(str(gp_elf), 0x20004738, 0x200047B0, "GP 14B input & paddle remap (0x20004738..0x200047B0)")
    for _, va, _ in gp_callers[:3]:
        od(str(gp_elf), va - 0x20, va + 0x10, f"GP caller of 0x14DDA @ 0x{va:08X}")