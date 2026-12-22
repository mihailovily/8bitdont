import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "csrc"))
from build import find_gcc

gcc = Path(find_gcc(None))
od = str(gcc.with_name(gcc.name.replace("gcc", "objdump")))
elf = str(ROOT / "firmware" / "3c_plus_gp.elf")


def dump_range(title: str, start: int, stop: int) -> None:
    print(f"\n=== {title} (0x{start:08X}..0x{stop:08X}) ===")
    out = subprocess.check_output(
        [od, "-m", "riscv:rv32", "-d", "--start-address", hex(start), "--stop-address", hex(stop), elf],
        text=True,
    )
    for ln in out.splitlines():
        if ":" in ln and "file format" not in ln and "Disassembly" not in ln:
            print(ln)


dump_range("Central input loop (sticks/triggers -> BLE/2.4G/USB)", 0x20004720, 0x200048C0)
dump_range("RF ch2 rumble RX + stock_rf_rumble_xinput", 0x00014D50, 0x00014DF0)
dump_range("stock_xinput_rumble + rumble_tick + set_rumble_4ch", 0x0001516C, 0x000153B0)

full = subprocess.check_output([od, "-m", "riscv:rv32", "-d", elf], text=True).splitlines()

print("\n=== Refs to 0x200097D8 (-1920(gp), NV ID 31 rumble mirror) ===")
for i, ln in enumerate(full):
    if "200097d8" in ln.lower() or "-1920(gp)" in ln:
        print(f"--- L{i} ---")
        print("\n".join(full[max(0, i - 2) : min(len(full), i + 5)]))

print("\n=== Callers of 0x1516C (stock_xinput_rumble) ===")
for i, ln in enumerate(full):
    if "1516c" in ln.lower() and ("jal" in ln or "jr" in ln or "j\t" in ln or "1516c <" in ln):
        print(f"--- L{i} ---")
        print("\n".join(full[max(0, i - 3) : min(len(full), i + 3)]))

df_path = ROOT / "backups" / "dataflash_stock.bin"
if df_path.is_file():
    p0 = df_path.read_bytes()[:32]
    print("\n=== dataflash_stock.bin page 0 [0..31] ===")
    print(" ", p0.hex(" "))