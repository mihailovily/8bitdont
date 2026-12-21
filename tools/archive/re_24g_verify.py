import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from tools.archive.re_gp_24g import dump

dump("GP: unified TX router 0x20000B00 (USB & 2.4G)", 0x20000B00, 0xD0)
dump("GP: RX handler before 0x00014DE6 (ch 2 rumble)", 0x00014CE0, 0x108)
dump("GP: paddle remap helper 0x20005324", 0x20005324, 0x80)