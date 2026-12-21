import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "csrc"))
from build import find_gcc

bl_path = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "backups" / "bootloader_stock.bin"
bl = bl_path.read_bytes()

gcc = Path(find_gcc(None))
objdump = str(gcc.with_name(gcc.name.replace("gcc", "objdump")))


def disasm_raw(buf: bytes, base: int, start: int, stop: int, title: str) -> None:
    with tempfile.TemporaryDirectory() as td:
        ep = Path(td) / "bl.elf"
        sh = b"\x00.flash\x00.shstrtab\x00"
        of = 0x1000
        os_ = (of + len(buf) + 3) & ~3
        oh = (os_ + len(sh) + 3) & ~3
        b = bytearray(
            struct.pack("<16sHHIIIIIHHHHHH", b"\x7fELF\x01\x01\x01" + b"\x00" * 9, 2, 243, 1, base, 52, oh, 1, 52, 32, 1, 40, 3, 2)
            + struct.pack("<8I", 1, of, base, base, len(buf), len(buf), 5, 4)
        )
        b += b"\x00" * (of - len(b)) + buf
        b += b"\x00" * (os_ - len(b)) + sh
        b += b"\x00" * (oh - len(b)) + struct.pack("<10I", 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)
        b += struct.pack("<10I", 1, 1, 6, base, of, len(buf), 0, 0, 4, 0)
        b += struct.pack("<10I", 8, 3, 0, 0, os_, len(sh), 0, 0, 1, 0)
        ep.write_bytes(b)
        print(f"\n=== {title} (0x{start:04X}..0x{stop:04X}) ===")
        out = subprocess.check_output([objdump, "-d", "--start-address", hex(start), "--stop-address", hex(stop), str(ep)], text=True)
        for line in out.splitlines():
            if ":" in line and "file format" not in line and "Disassembly" not in line:
                print(line)


disasm_raw(bl, 0x00000000, 0x24FC, 0x25E0, "Bootloader _start")

print("\n=== Interesting LUI constants in bootloader ===")
interesting_hi = {
    0x00006000, 0x00033000, 0x00034000, 0x00039000, 0x0003A000,
    0x00040000, 0x00050000, 0x00060000, 0x00068000, 0x00070000,
    0x20018000, 0x5A5AB000, 0x04204000, 0x59506000,
}
i = 0
while i + 2 <= 0x3460:
    hw = struct.unpack_from("<H", bl, i)[0]
    if (hw & 3) == 3 and i + 4 <= 0x3460:
        ins = struct.unpack_from("<I", bl, i)[0]
        if (ins & 0x7F) == 0x37:
            uimm = ins & 0xFFFFF000
            if uimm in interesting_hi:
                rd = (ins >> 7) & 31
                print(f"  off 0x{i:04X}: lui x{rd}, 0x{uimm:08X}")
        i += 4
    else:
        i += 2

print("\n=== Interesting 32-bit literals in bootloader ===")
for val, name in [
    (0x00006000, "APP_BASE"), (0x5A5AA5A5, "BOOT_MAGIC"),
    (0x00033400, "STOCK_LEN"), (0x00034000, "V2_LEN"),
    (0x00039400, "STOCK_END"), (0x0003A000, "V2_END"),
    (0x00060000, "384K"), (0x00070000, "448K"),
]:
    pat = struct.pack("<I", val)
    pos = 0
    while (idx := bl.find(pat, pos)) >= 0:
        print(f"  off 0x{idx:04X}: {name} (0x{val:08X})")
        pos = idx + 1