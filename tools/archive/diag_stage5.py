import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "csrc"))
from build import find_gcc

gcc = Path(find_gcc(None))
objdump = str(gcc.with_name(gcc.name.replace("gcc", "objdump")))
elf = str(ROOT / "firmware" / "3c_plus_ad.elf")


def dump_range(title: str, start: int, stop: int) -> None:
    print(f"\n=== {title} (0x{start:08X}..0x{stop:08X}) ===")
    out = subprocess.check_output(
        [objdump, "-d", "--start-address", hex(start), "--stop-address", hex(stop), elf],
        text=True,
    )
    for line in out.splitlines():
        if ":" in line and "file format" not in line and "Disassembly" not in line:
            print(line)


dump_range("AD rf14 -> XInput builder", 0x20003CDA, 0x20003EA0)
dump_range("AD USB vendor disp (0x50 / 0x77)", 0x20003414, 0x20003500)
dump_range("AD EP0 setup + GET_DESC + class reqs", 0x20002A60, 0x20002C40)
dump_range("AD TMOS task 0x20000A00", 0x20000A00, 0x20000B40)

print("\n=== Refs to RAM_USB_TASK (-1644(gp) = 0x200083CC) ===")
full = subprocess.check_output([objdump, "-d", elf], text=True)
lines = full.splitlines()
for i, ln in enumerate(lines):
    if "-1644(gp)" in ln:
        ctx = "\n".join(lines[max(0, i - 2) : min(len(lines), i + 5)])
        print(f"---\n{ctx}")