import struct
from pathlib import Path

from r79_tool import encrypt_dat, fix_checksums, load_seed_table


def make_synthetic_dat(dst: Path, pid: int = 0x2066, sectors: int = 4) -> Path:
    size = sectors * 4096
    dec = bytearray(size)
    struct.pack_into("<HHI", dec, 4, pid, 0x2DC8, pid)
    struct.pack_into("<I", dec, 0x14, size - 8)
    fixed = fix_checksums(bytes(dec))
    hdr = struct.pack("<7I", 102, 0x6000, size, pid, 0, 79, 0)
    dst.write_bytes(encrypt_dat(hdr, fixed, load_seed_table()))
    return dst
