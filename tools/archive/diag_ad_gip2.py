import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "csrc"))
from build import find_gcc

gcc = Path(find_gcc(None))
od = str(gcc.with_name(gcc.name.replace("gcc", "objdump")))
elf = str(ROOT / "firmware" / "3c_plus_ad.elf")


def dump_range(title: str, start: int, stop: int) -> None:
    print(f"\n=== {title} (0x{start:08X}..0x{stop:08X}) ===")
    out = subprocess.check_output(
        [od, "-m", "riscv:rv32", "-d", "--start-address", hex(start), "--stop-address", hex(stop), elf],
        text=True,
    )
    for ln in out.splitlines():
        if ":" in ln and "file format" not in ln and "Disassembly" not in ln:
            print(ln)


dump_range("AD stage2_init (RAM/.bss layout)", 0x20000150, 0x20000220)
dump_range("AD EP0 vendor entry (before 20002860)", 0x20002800, 0x20002868)
dump_range("AD EP0 SET_CFG / SET_IF", 0x20002C40, 0x20002DC0)
dump_range("AD usb_ep_send tail + caller loop", 0x20003930, 0x20003B40)

full = subprocess.check_output([od, "-m", "riscv:rv32", "-d", elf], text=True).splitlines()
for sym, needle in [("Callers of 0x20003CDA (input builder)", "20003cda"), ("Callers of 0x200038C0 (usb_ep_send)", "200038c0")]:
    print(f"\n=== {sym} ===")
    for i, ln in enumerate(full):
        if needle in ln.lower() and not ln.strip().startswith(needle):
            print("\n".join(full[max(0, i - 3) : min(len(full), i + 4)]))
            print("---")