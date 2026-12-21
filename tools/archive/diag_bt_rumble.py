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
_, gp = decrypt_dat(ROOT / "firmware" / "Ultimate_3C_Plus_r79_V1.02.dat", load_seed_table())
high = gp[4 : 4 + 0x92F8]

with tempfile.TemporaryDirectory() as td:
    ep = Path(td) / "gp.elf"
    sh = b"\x00.flash\x00.highcode\x00.shstrtab\x00"
    of = 0x1000
    oh = (of + len(gp) + 3) & ~3
    os_ = (oh + len(high) + 3) & ~3
    osh = (os_ + len(sh) + 3) & ~3
    b = bytearray(
        struct.pack("<16sHHIIIIIHHHHHH", b"\x7fELF\x01\x01\x01" + b"\x00" * 9, 2, 243, 1, 0xF2FC, 52, osh, 1, 52, 32, 2, 40, 4, 3)
        + struct.pack("<8I", 1, of, 0x6000, 0x6000, len(gp), len(gp), 5, 4)
        + struct.pack("<8I", 1, oh, 0x20000000, 0x20000000, len(high), len(high), 7, 4)
    )
    for off, blob in ((of, gp), (oh, high), (os_, sh)):
        b += b"\x00" * (off - len(b)) + blob
    b += b"\x00" * (osh - len(b))
    b += b"".join([
        struct.pack("<10I", 0, 0, 0, 0, 0, 0, 0, 0, 0, 0),
        struct.pack("<10I", 1, 1, 6, 0x6000, of, len(gp), 0, 0, 4, 0),
        struct.pack("<10I", 8, 1, 7, 0x20000000, oh, len(high), 0, 0, 4, 0),
        struct.pack("<10I", 18, 3, 0, 0, os_, len(sh), 0, 0, 1, 0),
    ])
    ep.write_bytes(b)

    targets = [
        ("HidEmu_Init", 0x00012A22, 0x00012B60),
        ("stock_load_bd_addr", 0x00013864, 0x00013950),
        ("stock_xinput_rumble", 0x0001516C, 0x000151A4),
        ("set_rumble_4ch", 0x0001531C, 0x00015380),
        ("cmd_0x58_rumble_test", 0x00014634, 0x00014696),
        ("hw_set_pwm", 0x200051A8, 0x20005260),
    ]
    for title, a, z in targets:
        print(f"\n=== {title} (0x{a:08X}..0x{z:08X}) ===")
        out = subprocess.check_output([objdump, "-d", "--start-address", hex(a), "--stop-address", hex(z), str(ep)], text=True)
        for line in out.splitlines():
            if ":" in line and "file format" not in line and "Disassembly" not in line:
                print(line)