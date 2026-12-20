import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from r79_tool import decrypt_dat, load_seed_table
from tests.test_patch_sim import GP_INIT, RV32Sim, SENTINEL, SP_INIT

DAT_PATH = ROOT / "firmware" / "Ultimate_3C_Plus_r79_V1.02.dat"


def va_to_off(va: int) -> int:
    if 0x20000000 <= va < 0x200092F8:
        return 4 + (va - 0x20000000)
    return va - 0x6000


def dump_hex(gp: bytes, va: int, n: int, label: str):
    print(f"\n=== {label} @ 0x{va:08X} ({n}B) ===")
    off = va_to_off(va)
    data = gp[off : off + n]
    for i in range(0, len(data), 16):
        print(f"  {va + i:08X}: {data[i:i+16].hex(' ')}")


def check_crc16_algo(gp: bytes):
    sim = RV32Sim(gp)
    va = 0x20010000
    for label, sample in [
        ("123456789", b"123456789"),
        ("zeros_4", b"\x00\x00\x00\x00"),
        ("01_02_03_04", b"\x01\x02\x03\x04"),
    ]:
        sim.reset_ram()
        sim.write_bytes(va, sample)
        sim.x = [0] * 32
        sim.x[1], sim.x[2], sim.x[3] = SENTINEL, SP_INIT, GP_INIT
        sim.x[10], sim.x[11] = va, len(sample)
        sim.run_until(0x20000D1A, {SENTINEL}, max_steps=20000)
        print(f"  crc16_page({label!r}) = 0x{sim.x[10] & 0xFFFF:04X}")


def main():
    _, gp = decrypt_dat(DAT_PATH, load_seed_table())
    print("=== 1. crc16_page (0x20000D1A) test vectors ===")
    check_crc16_algo(gp)
    dump_hex(gp, 0x20000D1A, 0x50, "2. crc16_page code")
    dump_hex(gp, 0x000126F0, 0x48, "3. stock rumble callback 0x000126FC..0x00012738")
    dump_hex(gp, 0x00013660, 0x38, "4. main() around load_bd_addr 0x00013666")
    dump_hex(gp, 0x000156D6, 0xA0, "5. NV_write 0x000156D6")
    dump_hex(gp, 0x000141EE, 0x40, "6. DataFlash_Erase 0x000141EE")
    dump_hex(gp, 0x20004820, 0x60, "7. caller of build_input_report 0x2000486A")


if __name__ == "__main__":
    main()