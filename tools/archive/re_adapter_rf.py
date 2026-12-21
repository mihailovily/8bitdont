import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from tools.archive.re_adapter_proto import dump, raw, va_to_off

print("=== Vendor jump table @ 0x0002F8C4 (cmds 0x51..0x5B) ===")
jt_va = 0x0002F8C4
jt_off = va_to_off(jt_va)
for idx in range(11):
    rel = struct.unpack_from("<i", raw, jt_off + idx * 4)[0]
    tgt = (jt_va + rel) & 0xFFFFFFFF
    print(f"  cmd 0x{0x51 + idx:02X} -> 0x{tgt:08X}")

dump("usb_vendor_disp tail + 0x2000361A + EP handlers", 0x200035C0, 0x2D0)
dump("main init: 0x00010088 (RF/app init 1)", 0x00010088, 0xC0)
dump("main init: 0x0001097E (RF/app init 2)", 0x0001097E, 0xC0)
dump("main init: 0x0001069A (USB/app init 3)", 0x0001069A, 0xE0)