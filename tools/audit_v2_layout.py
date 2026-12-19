import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from r79_tool import decrypt_dat, load_seed_table

DAT_PATH = ROOT / "firmware" / "Ultimate_3C_Plus_r79_V1.02.dat"


def va_to_off(va: int) -> int:
    if 0x20000000 <= va < 0x200092F8:
        return 4 + (va - 0x20000000)
    if 0x00006000 <= va < 0x00039400:
        return va - 0x00006000
    raise ValueError(hex(va))


def dump(buf: bytes, va: int, n: int, label: str):
    print(f"\n=== {label} @ 0x{va:08X} ({n}B) ===")
    off = va_to_off(va)
    data = buf[off : off + n]
    for i in range(0, len(data), 16):
        print(f"  {va + i:08X}: {data[i:i+16].hex(' ')}")


def scan_runs(buf: bytes, start: int, end: int, base_va: int, label: str, min_len: int = 32):
    print(f"\n=== Free/pad runs (>= {min_len}B) in {label} ===")
    for fill in (0xFF, 0x00):
        i = start
        while i < end:
            if buf[i] == fill:
                j = i
                while j < end and buf[j] == fill:
                    j += 1
                if j - i >= min_len:
                    print(f"  0x{fill:02X} x {j - i:4d}B  file 0x{i:05X}..0x{j:05X}  VA 0x{base_va + i:08X}")
                i = j
            else:
                i += 1


def main():
    _, gp = decrypt_dat(DAT_PATH, load_seed_table())

    scan_runs(gp, 0x00004, 0x092FC, 0x20000000 - 4, ".highcode (SRAM)")
    scan_runs(gp, 0x092FC, 0x32C04, 0x00006000, ".text/.rodata (XIP)")
    scan_runs(gp, 0x33228, len(gp) - 4, 0x00006000, "tail (XIP)", min_len=16)

    dump(gp, 0x20000D1A, 64,  "crc16_page 0x20000D1A")
    dump(gp, 0x00015618, 192, "NV_read 0x00015618")
    dump(gp, 0x000156D6, 208, "NV_write 0x000156D6")
    dump(gp, 0x00013636, 176, "main() 0x00013636")
    dump(gp, 0x00012A22, 144, "HidEmu_Init 0x00012A22")
    dump(gp, 0x200037FE, 192, "stock input builder 0x200037FE (first 192B)")
    dump(gp, 0x00037838, 48,  "GAP Device Name + nearby rodata 0x00037838")


if __name__ == "__main__":
    main()