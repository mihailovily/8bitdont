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


def od(elf: str, start: int, stop: int, title: str) -> None:
    print(f"\n=== {title} (0x{start:08X}..0x{stop:08X}) ===")
    out = subprocess.check_output(
        [objdump, "-d", "--start-address", hex(start), "--stop-address", hex(stop), elf],
        text=True,
    )
    for line in out.splitlines():
        if ":" in line and "file format" not in line and "Disassembly" not in line:
            print(line)


od(ad_elf, 0x000105E2, 0x0001069A, "AD 0x105E2 (evt 4) & 0x1062C (evt 0x4000 BOOT)")
od(ad_elf, 0x00010BD0, 0x00010C24, "AD 0x10BD0..0x10C24 (caller of usb_switch_mode)")
od(ad_elf, 0x20000E80, 0x20000EE0, "AD 4th caller of 0x2000388C @ 0x20000EA8")
od(ad_elf, 0x20002DF0, 0x20002E78, "AD USB Bus Reset / ISR tail")

print("\n=== GP: All callers of 0x200036FC (paddle remap) ===")
for rn, va, t in find_calls(gp, 0x92F8, 0x32C04, {0x200036FC}):
    print(f"  {rn} 0x{va:08X} -> 0x{t:08X}")