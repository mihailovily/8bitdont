import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from r79_tool import decrypt_dat, load_seed_table
from tests.test_patch_sim import GP_INIT, RV32Sim, SENTINEL, SP_INIT

DAT_PATH = ROOT / "firmware" / "Ultimate_3C_Plus_r79_V1.02.dat"


def main():
    _, gp = decrypt_dat(DAT_PATH, load_seed_table())

    j0 = struct.unpack_from("<I", gp, 0)[0]
    imm = ((((j0>>31)&1)<<20)|(((j0>>12)&0xFF)<<12)|(((j0>>20)&1)<<11)|(((j0>>21)&0x3FF)<<1))
    if imm & (1 << 20):
        imm -= 1 << 21
    start_va = (0x6000 + imm) & 0xFFFFFFFF
    print(f"=== 1. Startup @ 0x{start_va:08X} (first 160B) ===")
    off = start_va - 0x6000
    for i in range(0, 160, 16):
        print(f"  {start_va + i:08X}: {gp[off+i:off+i+16].hex(' ')}")

    print("\n=== 2. Full Stock DInput (with Zbs fixed) ===")
    sim = RV32Sim(gp)

    def call_stock(btns, sticks_8b=0x80808080, trig_8b=0):
        sim.reset_ram()
        sim.x = [0] * 32
        sim.x[1] = SENTINEL
        sim.x[2] = SP_INIT
        sim.x[3] = GP_INIT
        sim.x[10] = btns
        sim.x[11] = sticks_8b
        sim.x[12] = trig_8b
        sim.run_until(0x200037FE, {SENTINEL}, max_steps=2000)
        return sim.read_bytes(0x2000DC2C, 31)

    base = call_stock(0)
    print(f"  neutral: {base[:16].hex(' ')}")
    for bit in range(32):
        p = call_stock(1 << bit)
        diffs = [(i, base[i], p[i]) for i in range(31) if p[i] != base[i]]
        if diffs:
            print(f"  bit {bit:2d}: " + ", ".join(f"[{i}]:{a:02X}->{b:02X}" for i, a, b in diffs))


if __name__ == "__main__":
    main()