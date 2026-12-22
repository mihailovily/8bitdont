import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "csrc"))
from build import find_gcc

bl = (ROOT / "backups" / "bootloader_ad_stock.bin").read_bytes()
gcc = Path(find_gcc(None))
objdump = str(gcc.with_name(gcc.name.replace("gcc", "objdump")))


def decode_jal(va: int, ins: int) -> int | None:
    if (ins & 0x7F) != 0x6F:
        return None
    imm = (
        (((ins >> 31) & 1) << 20)
        | (((ins >> 12) & 0xFF) << 12)
        | (((ins >> 20) & 1) << 11)
        | (((ins >> 21) & 0x3FF) << 1)
    )
    if imm & (1 << 20):
        imm -= 1 << 21
    return (va + imm) & 0xFFFFFFFF


def disasm(buf: bytes, base: int, ranges: list[tuple[str, int, int]]) -> None:
    with tempfile.TemporaryDirectory() as td:
        ep = Path(td) / "bl.elf"
        sh = b"\x00.t\x00.s\x00"
        of = 0x1000
        os_ = (of + len(buf) + 3) & ~3
        oh = (os_ + len(sh) + 3) & ~3
        b = bytearray(
            struct.pack("<16sHHIIIIIHHHHHH", b"\x7fELF\x01\x01\x01" + b"\x00" * 9, 2, 243, 1, base, 52, oh, 1, 52, 32, 1, 40, 3, 2)
            + struct.pack("<8I", 1, of, base, base, len(buf), len(buf), 5, 4)
        )
        b += b"\x00" * (of - len(b)) + buf + b"\x00" * (os_ - (of + len(buf))) + sh
        b += b"\x00" * (oh - len(b)) + struct.pack("<10I", 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)
        b += struct.pack("<10I", 1, 1, 6, base, of, len(buf), 0, 0, 4, 0)
        b += struct.pack("<10I", 4, 3, 0, 0, os_, len(sh), 0, 0, 1, 0)
        ep.write_bytes(b)
        for title, start, stop in ranges:
            print(f"\n=== {title} (0x{start:08X}..0x{stop:08X}) ===")
            out = subprocess.check_output([objdump, "-d", "--start-address", hex(start), "--stop-address", hex(stop), str(ep)], text=True)
            for ln in out.splitlines():
                if ":" in ln and "file format" not in ln and "Disassembly" not in ln:
                    print(ln)


entry = decode_jal(0, struct.unpack_from("<I", bl, 0)[0])
used_end = len(bl)
while used_end > 0 and bl[used_end - 1] == 0xFF:
    used_end -= 1
print(f"Entry @ 0x0000 -> 0x{entry:04X}, non-FF footprint: 0x0000..0x{used_end:04X} ({used_end} B)")

disasm(bl, 0x00000000, [
    ("AD BL _start", entry, min(used_end, entry + 0xE0)),
    ("AD BL flash bounds / r79 init", 0x2920, 0x29A0),
])

hi = bl[4 : min(used_end, entry)]
disasm(hi, 0x20000000, [
    ("AD BL highcode main/boot check (around 0x06AC)", 0x20000580, 0x20000840),
    ("AD BL highcode verify/bounds (around 0x1EC8..0x2050)", 0x20001E80, 0x20002100),
])