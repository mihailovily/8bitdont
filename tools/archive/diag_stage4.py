#!/usr/bin/env python3
"""
Дизассемблирует интересующие куски bootloader'а и прошивки (gp-блок) под
8BitDo Ultimate 3C+ (v1.02, WCH CH585), чтобы посмотреть, что происходит
вокруг r79-related gp-ссылок.

Запуск (как и было): poetry run python disasm_r79.py
"""

import struct
import subprocess
import sys
import tempfile
from pathlib import Path

# Корень репозитория — на два уровня выше папки tools/archive/, где лежит этот скрипт.
# Так пути (csrc, backups/..., firmware/...) работают независимо от того,
# откуда скрипт запущен.
REPO_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO_ROOT))           # здесь лежит r79_tool.py
sys.path.insert(0, str(REPO_ROOT / "csrc"))  # здесь лежит build.py

from build import find_gcc
from r79_tool import decrypt_dat, load_seed_table


# --- искомые адреса/диапазоны в r79-опкодах (AUIPC-подобные записи) ---
GP_HITS_MASK = (0x7F, 0x03)          # (opcode & 0x7F) == 0x03
GP_HITS_FIELD = (15, 31, 3)          # ((word >> 15) & 31) == 3
GP_HITS_TARGETS = (
    0x874, 0x878, 0x87C, 0x880, 0x884,
    0x888, 0x88C, 0x890, 0x894, 0x898,
)


def build_fake_elf(buf: bytes, base: int) -> bytes:
    """Заворачивает сырой бинарный блок buf в минимальный ELF,
    загруженный по адресу base, чтобы objdump мог его дизассемблировать."""
    sh = b"\x00.t\x00.s\x00"
    off_data = 0x1000
    off_shstrtab = (off_data + len(buf) + 3) & ~3
    off_header_end = (off_shstrtab + len(sh) + 3) & ~3

    # ELF header + единственный program header
    elf = bytearray(
        struct.pack(
            "<16sHHIIIIIHHHHHH",
            b"\x7fELF\x01\x01\x01" + b"\x00" * 9,
            2, 243, 1, base, 52, off_header_end, 1, 52, 32, 1, 40, 3, 2,
        )
        + struct.pack("<8I", 1, off_data, base, base, len(buf), len(buf), 5, 4)
    )

    elf += b"\x00" * (off_data - len(elf))
    elf += buf
    elf += b"\x00" * (off_shstrtab - off_data - len(buf))
    elf += sh
    elf += b"\x00" * (off_header_end - off_shstrtab - len(sh))

    # null section header
    elf += struct.pack("<10I", 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)
    # .text section header
    elf += struct.pack(
        "<10I", 1, 1, 6, base, off_data, len(buf), 0, 0, 4, 0
    )
    # .shstrtab section header
    elf += struct.pack(
        "<10I", 4, 3, 0, 0, off_shstrtab, len(sh), 0, 0, 1, 0
    )
    return bytes(elf)


def disasm_ranges(objdump: str, buf: bytes, base: int, ranges: list[tuple[str, int, int]]) -> None:
    """Собирает buf в фейковый ELF с базой base и дизассемблирует
    каждый (name, start, end) диапазон через objdump."""
    with tempfile.TemporaryDirectory() as td:
        elf_path = Path(td) / "x.elf"
        elf_path.write_bytes(build_fake_elf(buf, base))

        for name, start, end in ranges:
            out = subprocess.check_output(
                [objdump, "-d", "--start-address", hex(start), "--stop-address", hex(end), str(elf_path)],
                text=True,
            )
            print(f"\n=== {name} ===\n{out}")


def find_gp_hits(blhi: bytes) -> list[int]:
    """Ищет в бутлоадере инструкции-кандидаты на обращение к r79 gp-таблице."""
    opc_mask, opc_val = GP_HITS_MASK
    shift, fmask, fval = GP_HITS_FIELD

    hits = []
    for i in range(0, len(blhi) - 4, 2):
        word = struct.unpack_from("<I", blhi, i)[0]
        if (word & opc_mask) != opc_val:
            continue
        if ((word >> shift) & fmask) != fval:
            continue
        if (word >> 20) in GP_HITS_TARGETS:
            hits.append(0x20000000 + i)
    return hits


def main() -> None:
    gcc_path = Path(find_gcc(None))
    objdump = str(gcc_path.with_name(gcc_path.name.replace("gcc", "objdump")))

    bootloader = (REPO_ROOT / "backups/bootloader_stock.bin").read_bytes()
    _, gp = decrypt_dat(str(REPO_ROOT / "firmware/Ultimate_3C_Plus_r79_V1.02.dat"), load_seed_table())

    hi = gp[4:4 + 0x92F8]
    bl_hi = bootloader[4:0x2500]

    hits = find_gp_hits(bl_hi)
    print("BL r79 gp refs:", [hex(x) for x in hits])

    # 1. Функция в бутлоадере вокруг найденных gp-ссылок
    bl_ranges = []
    if hits:
        start = (hits[0] - 0x40) & ~1
        end = (hits[-1] + 0x120) & ~1
        bl_ranges = [("BL r79 func", start, end)]
    disasm_ranges(objdump, bl_hi, 0x20000000, bl_ranges)

    # 2. Интересующие участки в основном gp-блоке прошивки
    disasm_ranges(
        objdump, gp, 0x6000,
        [
            ("GP is_snv_nonempty", 0x10858, 0x10896),
            ("GP DIS 0x2A29", 0x12098, 0x120C4),
            ("GP 0x141AC", 0x141A0, 0x141D0),
        ],
    )

    # 3. boot_mode в hi-блоке
    disasm_ranges(
        objdump, hi, 0x20000000,
        [("GP boot_mode 0x20002E6A", 0x20002E6A, 0x20002F40)],
    )


if __name__ == "__main__":
    main()