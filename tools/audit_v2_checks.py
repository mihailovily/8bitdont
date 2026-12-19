import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from r79_tool import decrypt_dat, load_seed_table
from tests.test_patch_sim import GP_INIT, RV32Sim, SENTINEL, SP_INIT

DAT_PATH = ROOT / "firmware" / "Ultimate_3C_Plus_r79_V1.02.dat"

KNOWN = {
    0x00010334: "led_gpio",
    0x000103D6: "led_preset",
    0x00010514: "led_blink",
    0x00012A22: "HidEmu_Init",
    0x00013864: "load_bd_addr",
    0x00013A34: "enter_bootloader",
    0x000141C6: "DataFlash_Read",
    0x000141EE: "DataFlash_Erase",
    0x00014294: "DataFlash_Write",
    0x000144B8: "send_vendor_rsp",
    0x0001517E: "stop_rumble",
    0x0001531C: "set_rumble_4ch",
    0x00015618: "NV_read",
    0x000156D6: "NV_write",
}


def decode_jump(gp: bytes, off: int, va: int) -> int | None:
    hw = struct.unpack_from("<H", gp, off)[0]
    if (hw & 3) == 3 and off + 4 <= len(gp):
        ins = struct.unpack_from("<I", gp, off)[0]
        if (ins & 0x7F) == 0x6F:
            imm = (
                (((ins >> 31) & 1) << 20)
                | (((ins >> 12) & 0xFF) << 12)
                | (((ins >> 20) & 1) << 11)
                | (((ins >> 21) & 0x3FF) << 1)
            )
            if imm & (1 << 20):
                imm -= 1 << 21
            return (va + imm) & 0xFFFFFFFF
    elif (hw & 3) == 1 and ((hw >> 13) & 7) in (1, 5):
        imm = (
            (((hw >> 12) & 1) << 11)
            | (((hw >> 8) & 1) << 10)
            | (((hw >> 9) & 3) << 8)
            | (((hw >> 6) & 1) << 7)
            | (((hw >> 7) & 1) << 6)
            | (((hw >> 2) & 1) << 5)
            | (((hw >> 11) & 1) << 4)
            | (((hw >> 3) & 7) << 1)
        )
        if imm & (1 << 11):
            imm -= 1 << 12
        return (va + imm) & 0xFFFFFFFF
    return None


def decode_auipc_jalr(gp: bytes, off: int, va: int) -> int | None:
    if off + 8 > len(gp):
        return None
    i1, i2 = struct.unpack_from("<2I", gp, off)
    if (i1 & 0x7F) == 0x17 and (i2 & 0x7F) == 0x67:
        rd1 = (i1 >> 7) & 31
        rs1 = (i2 >> 15) & 31
        if rd1 == rs1:
            imm2 = (i2 >> 20) & 0xFFF
            if imm2 & 0x800:
                imm2 -= 0x1000
            return (va + (i1 & 0xFFFFF000) + imm2) & 0xFFFFFFFF
    return None


def audit_51_5c(gp: bytes):
    tbl_va = 0x00037C6C
    tbl = struct.unpack_from("<12i", gp, tbl_va - 0x6000)
    handlers = sorted(((tbl_va + rel) & 0xFFFFFFFF, 0x51 + i) for i, rel in enumerate(tbl))
    lo, hi = handlers[0][0], 0x00014940
    print(f"=== 1. USB if1 0x51..0x5C (0x{lo:08X}..0x{hi:08X}, ~{hi - lo}B) ===")
    for idx, (va, cmd) in enumerate(handlers):
        nxt = handlers[idx + 1][0] if idx + 1 < len(handlers) else hi
        calls = []
        for off in range(va - 0x6000, nxt - 0x6000, 2):
            cva = 0x6000 + off
            tgt = decode_jump(gp, off, cva) or decode_auipc_jalr(gp, off, cva)
            if tgt is not None and not (va <= tgt < nxt):
                calls.append(KNOWN.get(tgt, f"0x{tgt:08X}"))
        print(f"  cmd 0x{cmd:02X} @ 0x{va:08X} ({nxt - va:3d}B) -> {', '.join(dict.fromkeys(calls)) or '-'}")

    ext = []
    for off in range(0x92FC, 0x32C04 - 4, 2):
        va = 0x6000 + off
        if 0x0001450A <= va < hi:
            continue
        tgt = decode_jump(gp, off, va)
        if tgt is not None and lo <= tgt < hi:
            ext.append((hex(va), hex(tgt)))
    print(f"  External xrefs into 0x51..0x5C: {len(ext)} {ext[:10]}")


def audit_stock_dinput(gp: bytes):
    print("\n=== 2. Stock DInput 0x200037FE via RV32Sim ===")
    sim = RV32Sim(gp)

    def call_stock(btns, sticks_8b=0x80808080, trig_8b=0, lx=0x8000, ly=0x8000, rx=0x8000, ry=0x8000):
        sim.reset_ram()
        sim.w32(0x20009AFC, (ly << 16) | lx)
        sim.w32(0x20009AF8, (ry << 16) | rx)
        sim.x = [0] * 32
        sim.x[1] = SENTINEL
        sim.x[2] = SP_INIT
        sim.x[3] = GP_INIT
        sim.x[10] = btns
        sim.x[11] = sticks_8b
        sim.x[12] = trig_8b
        sim.run_until(0x200037FE, {SENTINEL}, max_steps=2000)
        return sim.read_bytes(0x2000DC2C, 31)

    try:
        base = call_stock(0)
        print(f"  neutral (31B): {base.hex(' ')}")
        s_test = call_stock(0, sticks_8b=0x44332211, trig_8b=0x6655, lx=0x1234, ly=0x5678, rx=0x9ABC, ry=0xDEF0)
        print(f"  axes    (31B): {s_test.hex(' ')}")
        for bit in range(32):
            p = call_stock(1 << bit)
            diffs = [(i, base[i], p[i]) for i in range(31) if p[i] != base[i]]
            if diffs:
                dstr = ", ".join(f"[{i}]:{a:02X}->{b:02X}" for i, a, b in diffs)
                print(f"  bit {bit:2d}: {dstr}")
    except Exception as e:
        print(f"  RV32Sim stopped: {e} (PC=0x{sim.pc:08X})")


def audit_scan_rsp_and_main(gp: bytes):
    print("\n=== 3. .data around adv_data (0x200094A4) & scan_rsp (0x200094C4) ===")
    base_va = 0x200094A4
    off = 0x32C04 + (base_va - 0x200092F8)
    chunk = gp[off : off + 0x70]
    for i in range(0, len(chunk), 16):
        row = chunk[i : i + 16]
        asc = "".join(chr(b) if 32 <= b < 127 else "." for b in row)
        print(f"  {base_va + i:08X}: {row.hex(' '):<47s} |{asc}|")

    print("\n=== 4. Calls in main() 0x00013636..0x00013710 ===")
    off = 0x00013636 - 0x6000
    end = 0x00013710 - 0x6000
    while off < end:
        va = 0x6000 + off
        t2 = decode_auipc_jalr(gp, off, va)
        if t2 is not None:
            print(f"  0x{va:08X} -> {KNOWN.get(t2, f'0x{t2:08X}')} (auipc+jalr)")
            off += 8
            continue
        t1 = decode_jump(gp, off, va)
        if t1 is not None:
            print(f"  0x{va:08X} -> {KNOWN.get(t1, f'0x{t1:08X}')}")
        hw = struct.unpack_from("<H", gp, off)[0]
        off += 4 if (hw & 3) == 3 else 2

    print("\n=== 5. Refs to 0x2000DC1C (lui 0x2000E + -0x3E4) ===")
    for region, start, stop, bva in [
        ("highcode", 0x0004, 0x92FC, 0x20000000 - 4),
        ("xip_text", 0x92FC, 0x32C04, 0x00006000),
    ]:
        for o in range(start, stop - 8, 2):
            ins = struct.unpack_from("<I", gp, o)[0]
            if (ins & 0xFFFFF07F) == 0x2000E037:
                for d in range(4, 24, 2):
                    if o + d + 4 > stop:
                        break
                    ins2 = struct.unpack_from("<I", gp, o + d)[0]
                    op2 = ins2 & 0x7F
                    imm = None
                    if op2 in (0x03, 0x13):
                        imm = (ins2 >> 20) & 0xFFF
                    elif op2 == 0x23:
                        imm = (((ins2 >> 25) & 0x7F) << 5) | ((ins2 >> 7) & 31)
                    if imm is not None:
                        if imm >= 0x800:
                            imm -= 0x1000
                        if -0x3E4 <= imm <= -0x3D5:
                            print(f"  [{region}] VA 0x{bva + o:08X} (+{d}B op=0x{op2:02X} imm={imm} -> 0x{0x2000E000 + imm:08X})")
                            break


if __name__ == "__main__":
    _, gp = decrypt_dat(DAT_PATH, load_seed_table())
    audit_51_5c(gp)
    audit_stock_dinput(gp)
    audit_scan_rsp_and_main(gp)