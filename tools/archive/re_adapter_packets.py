import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from tools.archive.re_adapter_bridge import dump

dump("RF RX/TX callbacks (0x200022FC..0x20002494)", 0x200022FC, 0x198)
dump("RF TMOS task (0x20002494..0x20002596)", 0x20002494, 0x102)
dump("USB EP2 XInput OUT / EP3 (0x200026E0..0x20002788)", 0x200026E0, 0xA8)
dump("USB EP1 XInput IN sender (0x200038C0..0x200039C0)", 0x200038C0, 0x100)
dump("Main loop bridge 0x20003B78 (0x20003B78..0x20003DC0)", 0x20003B78, 0x248)