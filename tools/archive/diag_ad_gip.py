import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "csrc"))
from build import find_gcc

gcc = Path(find_gcc(None))
od = str(gcc.with_name(gcc.name.replace("gcc", "objdump")))
elf = str(ROOT / "firmware" / "3c_plus_ad.elf")
ad = (ROOT / "firmware" / "3c_plus_ad.bin").read_bytes()


def dump_range(title: str, start: int, stop: int) -> None:
    print(f"\n=== {title} (0x{start:08X}..0x{stop:08X}) ===")
    out = subprocess.check_output(
        [od, "-m", "riscv:rv32", "-d", "--start-address", hex(start), "--stop-address", hex(stop), elf],
        text=True,
    )
    for ln in out.splitlines():
        if ":" in ln and "file format" not in ln and "Disassembly" not in ln:
            print(ln)


dump_range("AD _start (SP / GP / .bss)", 0x0000DD78, 0x0000DE10)
dump_range("AD stock_usb_init", 0x0001069A, 0x00010788)
dump_range("AD EP0 vendor reqs & SET_CFG", 0x20002860, 0x20002A74)
dump_range("AD EP1 IN TX pipeline", 0x20003818, 0x20003940)
dump_range("AD main bridge & EP2 caller", 0x20003B40, 0x20003C20)

print("\n=== Flash 0x0002FD00..0x0002FE00 (MS OS Compat / Strings) ===")
base = 0x2FD00 - 0x6000
blob = ad[base : base + 0x100]
for i in range(0, len(blob), 16):
    chunk = blob[i : i + 16]
    asc = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
    print(f"  {0x2FD00 + i:08X}: {chunk.hex(' '):47s}  |{asc}|")