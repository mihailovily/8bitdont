import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "csrc"))
from build import find_gcc

gcc = Path(find_gcc(None))
od = str(gcc.with_name(gcc.name.replace("gcc", "objdump")))
elf = str(ROOT / "firmware" / "3c_plus_ad.elf")

LINE_RE = re.compile(r"^\s*([0-9a-f]+):\s+([0-9a-f]{4})\s+(addiw\b.*)$")


def decode_cjal(pc: int, insn: int) -> int | None:
    if (insn & 0xE003) != 0x2001:
        return None
    imm = (
        (((insn >> 12) & 1) << 11)
        | (((insn >> 11) & 1) << 4)
        | (((insn >> 9) & 3) << 8)
        | (((insn >> 8) & 1) << 10)
        | (((insn >> 7) & 1) << 6)
        | (((insn >> 6) & 1) << 7)
        | (((insn >> 3) & 7) << 1)
        | (((insn >> 2) & 1) << 5)
    )
    if imm & 0x800:
        imm -= 0x1000
    return (pc + imm) & 0xFFFFFFFF


def dump_range(title: str, start: int, stop: int) -> None:
    print(f"\n=== {title} (0x{start:08X}..0x{stop:08X}) ===")
    out = subprocess.check_output(
        [od, "-d", "--start-address", hex(start), "--stop-address", hex(stop), elf],
        text=True,
    )
    for ln in out.splitlines():
        if ":" not in ln or "file format" in ln or "Disassembly" in ln:
            continue
        m = LINE_RE.match(ln)
        if m:
            pc = int(m.group(1), 16)
            hw = int(m.group(2), 16)
            tgt = decode_cjal(pc, hw)
            if tgt is not None:
                ln = f"{ln}   ; c.jal 0x{tgt:08X}"
        print(ln)


RANGES = [
    ("AD USB IRQ router (IDLE 207D vs ACTIVE)", 0x200030C0, 0x20003150),
    ("AD USB mode switch 0x10758..0x107A4", 0x00010758, 0x000107A4),
    ("AD timer / EP1-3 arm / USB RESET", 0x200026D0, 0x20002805),
    ("AD EP0 full dispatch (vendor/class/std)", 0x20002A60, 0x20002C96),
    ("AD EP0 tail (SET_IF / GET_STATUS)", 0x20002DC0, 0x20002E40),
    ("AD tick ms + RF conn check", 0x200022E0, 0x20002300),
    ("AD RF conn check 0x2000247C", 0x20002470, 0x200024B0),
    ("AD EP2 RX queue & rf_enqueue", 0x20000D40, 0x20000E10),
    ("AD EP2 OUT ISR handler (c.jal @ 20002978)", 0x200027F0, 0x20002800),
]

for title, a, z in RANGES:
    dump_range(title, a, z)

ep2_isr_target = decode_cjal(0x20002978, 0x3371)
if ep2_isr_target is not None:
    dump_range("AD EP2 OUT ISR target", ep2_isr_target, ep2_isr_target + 0x70)