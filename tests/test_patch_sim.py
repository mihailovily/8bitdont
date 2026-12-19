import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from patch_xbox_ble import PROFILES, apply_patches
from r79_tool import decrypt_dat, encrypt_dat, load_seed_table

FLASH_BASE = 0x00006000
RAM_BASE = 0x20000000
RAM_SIZE = 0x20000
GP_INIT = 0x20009F58
SP_INIT = 0x2001FF00
SENTINEL = 0xDEAD0000


def sext(v, bits):
    return v - (1 << bits) if (v & (1 << (bits - 1))) else v


class RV32Sim:
    def __init__(self, fw_bin: bytes):
        self.flash = fw_bin
        self.ram = bytearray(RAM_SIZE)
        self.reset_ram()
        self.x = [0] * 32
        self.pc = 0

    def reset_ram(self):
        self.ram[:] = b"\x00" * RAM_SIZE
        self.ram[0 : 0x92F8] = self.flash[0x0004 : 0x92FC]
        self.ram[0x92F8 : 0x991C] = self.flash[0x32C04 : 0x33228]

    def read_bytes(self, va: int, n: int) -> bytes:
        if RAM_BASE <= va and va + n <= RAM_BASE + RAM_SIZE:
            o = va - RAM_BASE
            return bytes(self.ram[o : o + n])
        if FLASH_BASE <= va and va + n <= FLASH_BASE + len(self.flash):
            o = va - FLASH_BASE
            return self.flash[o : o + n]
        raise MemoryError(f"Unmapped read @ 0x{va:08x} ({n}B)")

    def write_bytes(self, va: int, data: bytes):
        if RAM_BASE <= va and va + len(data) <= RAM_BASE + RAM_SIZE:
            o = va - RAM_BASE
            self.ram[o : o + len(data)] = data
            return
        raise MemoryError(f"Unmapped write @ 0x{va:08x} ({len(data)}B)")

    def r8(self, va):  return self.read_bytes(va, 1)[0]
    def r16(self, va): return struct.unpack("<H", self.read_bytes(va, 2))[0]
    def r32(self, va): return struct.unpack("<I", self.read_bytes(va, 4))[0]
    def w8(self, va, v):  self.write_bytes(va, bytes([v & 0xFF]))
    def w16(self, va, v): self.write_bytes(va, struct.pack("<H", v & 0xFFFF))
    def w32(self, va, v): self.write_bytes(va, struct.pack("<I", v & 0xFFFFFFFF))

    def step(self):
        hw = self.r16(self.pc)
        if (hw & 3) == 3:
            self._exec32(self.r32(self.pc))
        else:
            self._exec16(hw)
        self.x[0] = 0

    def _exec32(self, ins):
        op = ins & 0x7F
        rd = (ins >> 7) & 31
        f3 = (ins >> 12) & 7
        rs1 = (ins >> 15) & 31
        rs2 = (ins >> 20) & 31
        f7 = (ins >> 25) & 127
        npc = (self.pc + 4) & 0xFFFFFFFF

        if op == 0x37:
            self.x[rd] = ins & 0xFFFFF000
        elif op == 0x17:
            self.x[rd] = (self.pc + (ins & 0xFFFFF000)) & 0xFFFFFFFF
        elif op == 0x6F:
            imm = sext((((ins>>31)&1)<<20)|(((ins>>12)&0xFF)<<12)|(((ins>>20)&1)<<11)|(((ins>>21)&0x3FF)<<1), 21)
            self.x[rd] = npc
            npc = (self.pc + imm) & 0xFFFFFFFF
        elif op == 0x67:
            imm = sext((ins >> 20) & 0xFFF, 12)
            tgt = (self.x[rs1] + imm) & 0xFFFFFFFE
            self.x[rd] = npc
            npc = tgt
        elif op == 0x63:
            imm = sext((((ins>>31)&1)<<12)|(((ins>>7)&1)<<11)|(((ins>>25)&0x3F)<<5)|(((ins>>8)&0xF)<<1), 13)
            a, b = self.x[rs1], self.x[rs2]
            sa, sb = sext(a, 32), sext(b, 32)
            cond = {0: a == b, 1: a != b, 4: sa < sb, 5: sa >= sb, 6: a < b, 7: a >= b}[f3]
            if cond:
                npc = (self.pc + imm) & 0xFFFFFFFF
        elif op == 0x03:
            addr = (self.x[rs1] + sext((ins >> 20) & 0xFFF, 12)) & 0xFFFFFFFF
            if f3 == 0: self.x[rd] = sext(self.r8(addr), 8) & 0xFFFFFFFF
            elif f3 == 1: self.x[rd] = sext(self.r16(addr), 16) & 0xFFFFFFFF
            elif f3 == 2: self.x[rd] = self.r32(addr)
            elif f3 == 4: self.x[rd] = self.r8(addr)
            elif f3 == 5: self.x[rd] = self.r16(addr)
            else: raise NotImplementedError(f"load f3={f3}")
        elif op == 0x23:
            imm = sext((((ins >> 25) & 0x7F) << 5) | rd, 12)
            addr = (self.x[rs1] + imm) & 0xFFFFFFFF
            if f3 == 0: self.w8(addr, self.x[rs2])
            elif f3 == 1: self.w16(addr, self.x[rs2])
            elif f3 == 2: self.w32(addr, self.x[rs2])
            else: raise NotImplementedError(f"store f3={f3}")
        elif op == 0x13:
            imm = sext((ins >> 20) & 0xFFF, 12)
            a = self.x[rs1]
            if f3 == 0: self.x[rd] = (a + imm) & 0xFFFFFFFF
            elif f3 == 1: self.x[rd] = (a << (rs2 & 31)) & 0xFFFFFFFF
            elif f3 == 2: self.x[rd] = 1 if sext(a, 32) < imm else 0
            elif f3 == 3: self.x[rd] = 1 if a < (imm & 0xFFFFFFFF) else 0
            elif f3 == 4: self.x[rd] = (a ^ (imm & 0xFFFFFFFF)) & 0xFFFFFFFF
            elif f3 == 5:
                sh = rs2 & 31
                self.x[rd] = ((sext(a, 32) >> sh) & 0xFFFFFFFF) if (f7 & 0x20) else (a >> sh)
            elif f3 == 6: self.x[rd] = (a | (imm & 0xFFFFFFFF)) & 0xFFFFFFFF
            elif f3 == 7: self.x[rd] = (a & (imm & 0xFFFFFFFF)) & 0xFFFFFFFF
            else: raise NotImplementedError(f"op-imm f3={f3}")
        elif op == 0x33:
            a, b = self.x[rs1], self.x[rs2]
            if f3 == 0 and f7 == 0: self.x[rd] = (a + b) & 0xFFFFFFFF
            elif f3 == 0 and f7 == 0x20: self.x[rd] = (a - b) & 0xFFFFFFFF
            elif f3 == 1 and f7 == 0: self.x[rd] = (a << (b & 31)) & 0xFFFFFFFF
            elif f3 == 2 and f7 == 0: self.x[rd] = 1 if sext(a, 32) < sext(b, 32) else 0
            elif f3 == 3 and f7 == 0: self.x[rd] = 1 if a < b else 0
            elif f3 == 4 and f7 == 0: self.x[rd] = a ^ b
            elif f3 == 4 and f7 == 0x04 and rs2 == 0: self.x[rd] = a & 0xFFFF
            elif f3 == 5 and f7 == 0: self.x[rd] = a >> (b & 31)
            elif f3 == 5 and f7 == 0x20: self.x[rd] = (sext(a, 32) >> (b & 31)) & 0xFFFFFFFF
            elif f3 == 5 and f7 == 0x01: self.x[rd] = (a // b) if b else 0xFFFFFFFF
            elif f3 == 6 and f7 == 0: self.x[rd] = a | b
            elif f3 == 7 and f7 == 0: self.x[rd] = a & b
            else: raise NotImplementedError(f"op f3={f3} f7={f7}")
        else:
            raise NotImplementedError(f"32-bit ins 0x{ins:08x} @ 0x{self.pc:08x}")
        self.pc = npc

    def _exec16(self, hw):
        q, f3 = hw & 3, (hw >> 13) & 7
        rd, rs2 = (hw >> 7) & 31, (hw >> 2) & 31
        r1p = ((hw >> 7) & 7) + 8
        r2p = ((hw >> 2) & 7) + 8
        npc = (self.pc + 2) & 0xFFFFFFFF

        if q == 0 and f3 == 0:
            imm = (((hw>>11)&3)<<4)|(((hw>>7)&15)<<6)|(((hw>>6)&1)<<2)|(((hw>>5)&1)<<3)
            self.x[r2p] = (self.x[2] + imm) & 0xFFFFFFFF
        elif q == 0 and f3 == 1:
            imm = (((hw>>5)&1)<<3)|(((hw>>6)&1)<<2)|(((hw>>10)&3)<<0)|(((hw>>12)&1)<<4)
            self.x[r2p] = self.r8((self.x[r1p] + imm) & 0xFFFFFFFF)
        elif q == 0 and f3 == 2:
            imm = (((hw>>10)&7)<<3)|(((hw>>6)&1)<<2)|(((hw>>5)&1)<<6)
            self.x[r2p] = self.r32((self.x[r1p] + imm) & 0xFFFFFFFF)
        elif q == 0 and f3 == 5:
            imm = (((hw>>5)&1)<<3)|(((hw>>6)&1)<<2)|(((hw>>10)&3)<<0)|(((hw>>12)&1)<<4)
            self.w8((self.x[r1p] + imm) & 0xFFFFFFFF, self.x[r2p])
        elif q == 0 and f3 == 6:
            imm = (((hw>>10)&7)<<3)|(((hw>>6)&1)<<2)|(((hw>>5)&1)<<6)
            self.w32((self.x[r1p] + imm) & 0xFFFFFFFF, self.x[r2p])
        elif q == 1 and f3 == 0:
            imm = sext((((hw >> 12) & 1) << 5) | rs2, 6)
            if rd != 0:
                self.x[rd] = (self.x[rd] + imm) & 0xFFFFFFFF
        elif q == 1 and f3 in (1, 5):
            imm = sext((((hw>>12)&1)<<11)|(((hw>>8)&1)<<10)|(((hw>>9)&3)<<8)|(((hw>>6)&1)<<7)|
                       (((hw>>7)&1)<<6)|(((hw>>2)&1)<<5)|(((hw>>11)&1)<<4)|(((hw>>3)&7)<<1), 12)
            if f3 == 1:
                self.x[1] = npc
            npc = (self.pc + imm) & 0xFFFFFFFF
        elif q == 1 and f3 == 2:
            self.x[rd] = sext((((hw >> 12) & 1) << 5) | rs2, 6) & 0xFFFFFFFF
        elif q == 1 and f3 == 3:
            if rd == 2:
                imm = sext((((hw>>12)&1)<<9)|(((hw>>6)&1)<<4)|(((hw>>5)&1)<<6)|(((hw>>3)&3)<<7)|(((hw>>2)&1)<<5), 10)
                self.x[2] = (self.x[2] + imm) & 0xFFFFFFFF
            elif rd != 0:
                self.x[rd] = sext((((hw>>12)&1)<<17)|(rs2<<12), 18) & 0xFFFFFFFF
        elif q == 1 and f3 == 4:
            sub = (hw >> 10) & 3
            sh = (((hw >> 12) & 1) << 5) | rs2
            if sub == 0:
                self.x[r1p] = self.x[r1p] >> sh
            elif sub == 1:
                self.x[r1p] = (sext(self.x[r1p], 32) >> sh) & 0xFFFFFFFF
            elif sub == 2:
                self.x[r1p] = self.x[r1p] & (sext(sh, 6) & 0xFFFFFFFF)
            else:
                op2 = (((hw >> 12) & 1) << 2) | ((hw >> 5) & 3)
                a, b = self.x[r1p], self.x[r2p]
                if op2 == 0: self.x[r1p] = (a - b) & 0xFFFFFFFF
                elif op2 == 1: self.x[r1p] = a ^ b
                elif op2 == 2: self.x[r1p] = a | b
                elif op2 == 3: self.x[r1p] = a & b
                else: raise NotImplementedError(f"16-bit alu op2={op2} @ 0x{self.pc:08x}")
        elif q == 1 and f3 in (6, 7):
            imm = sext((((hw>>12)&1)<<8)|(((hw>>10)&3)<<3)|(((hw>>5)&3)<<6)|(((hw>>3)&3)<<1)|(((hw>>2)&1)<<5), 9)
            if (self.x[r1p] == 0) if f3 == 6 else (self.x[r1p] != 0):
                npc = (self.pc + imm) & 0xFFFFFFFF
        elif q == 2 and f3 == 0:
            sh = (((hw >> 12) & 1) << 5) | rs2
            self.x[rd] = (self.x[rd] << sh) & 0xFFFFFFFF
        elif q == 2 and f3 == 1:
            imm = (((hw>>5)&1)<<1)|(((hw>>6)&1)<<2)|(((hw>>10)&7)<<3)
            self.x[r2p] = self.r16((self.x[r1p] + imm) & 0xFFFFFFFF)
        elif q == 2 and f3 == 2:
            imm = (((hw>>12)&1)<<5)|(((hw>>4)&7)<<2)|(((hw>>2)&3)<<6)
            self.x[rd] = self.r32((self.x[2] + imm) & 0xFFFFFFFF)
        elif q == 2 and f3 == 4:
            b12 = (hw >> 12) & 1
            if not b12 and rs2 == 0:
                npc = self.x[rd] & 0xFFFFFFFE
            elif not b12:
                self.x[rd] = self.x[rs2]
            elif rs2 == 0:
                self.x[1] = npc
                npc = self.x[rd] & 0xFFFFFFFE
            else:
                self.x[rd] = (self.x[rd] + self.x[rs2]) & 0xFFFFFFFF
        elif q == 2 and f3 == 5:
            imm = (((hw>>5)&1)<<1)|(((hw>>6)&1)<<2)|(((hw>>10)&7)<<3)
            self.w16((self.x[r1p] + imm) & 0xFFFFFFFF, self.x[r2p])
        elif q == 2 and f3 == 6:
            imm = (((hw>>9)&15)<<2)|(((hw>>7)&3)<<6)
            self.w32((self.x[2] + imm) & 0xFFFFFFFF, self.x[rs2])
        else:
            raise NotImplementedError(f"16-bit ins 0x{hw:04x} @ 0x{self.pc:08x}")
        self.pc = npc

    def run_until(self, start_va: int, stop_vas: set, max_steps=500):
        self.pc = start_va
        for _ in range(max_steps):
            if self.pc in stop_vas:
                return self.pc
            self.step()
        raise RuntimeError(f"Timeout at PC=0x{self.pc:08x}")


def parse_hid_report_map(rmap: bytes):
    i, depth, rid, rsize, rcount = 0, 0, 0, 0, 0
    in_bits, out_bits = {}, {}
    while i < len(rmap):
        b = rmap[i]
        sz = b & 3
        if sz == 3:
            sz = 4
        tag = b & 0xFC
        val = int.from_bytes(rmap[i + 1 : i + 1 + sz], "little")
        if tag == 0x84: rid = val
        elif tag == 0x74: rsize = val
        elif tag == 0x94: rcount = val
        elif tag == 0xA0: depth += 1
        elif tag == 0xC0: depth -= 1
        elif tag == 0x80: in_bits[rid] = in_bits.get(rid, 0) + rsize * rcount
        elif tag == 0x90: out_bits[rid] = out_bits.get(rid, 0) + rsize * rcount
        i += 1 + sz
    assert depth == 0, f"Unbalanced HID collections: depth={depth}"
    return in_bits, out_bits


def find_stock_dat() -> Path:
    for d in [ROOT / "firmware", ROOT, Path.cwd()]:
        p = d / "Ultimate_3C_Plus_r79_V1.02.dat"
        if p.is_file():
            return p
    raise FileNotFoundError("Stock Ultimate_3C_Plus_r79_V1.02.dat not found")


def test_profile(orig_bin: bytes, hdr: bytes, seed, profile: str):
    cfg = PROFILES[profile]
    fw, meta = apply_patches(orig_bin, profile)

    reenc = encrypt_dat(hdr, fw, seed)
    assert len(reenc) == 28 + len(fw)

    sim = RV32Sim(fw)

    img_end = struct.unpack_from("<I", fw, 0x14)[0]
    assert struct.unpack_from("<I", fw, img_end)[0] == (sum(fw[:img_end]) & 0xFFFFFFFF)
    assert struct.unpack_from("<I", fw, len(fw) - 4)[0] == (sum(fw[:-4]) & 0xFFFFFFFF)
    assert fw[0x33080:0x33087] == cfg["pnp_id"]
    assert fw[0x330AC:0x330AE] == bytes([0x03, 0x02])

    rmap_va = struct.unpack_from("<I", fw, 0x32E90)[0]
    rmap_len = struct.unpack_from("<H", fw, 0x330BC)[0]
    in_bits, out_bits = parse_hid_report_map(fw[rmap_va - FLASH_BASE : rmap_va - FLASH_BASE + rmap_len])
    assert in_bits == {1: cfg["payload_len"] * 8}, f"{profile}: bad Input bits {in_bits}"
    assert out_bits == {3: 64}, f"{profile}: bad Output bits {out_bits}"

    def run_input(btns, lx=0x8000, ly=0x8000, rx=0x8000, ry=0x8000, lt8=0, rt8=0, remaps=None):
        sim.reset_ram()
        sim.w32(0x20009AFC, (ly << 16) | lx)
        sim.w32(0x20009AF8, (ry << 16) | rx)
        if remaps:
            for va, val in remaps.items():
                sim.w32(va, val)
        sim.x = [0] * 32
        sim.x[1] = SENTINEL
        sim.x[2] = SP_INIT
        sim.x[3] = GP_INIT
        sim.x[8] = 0x11111111
        sim.x[9] = 0x22222222
        sim.x[10] = btns
        sim.x[12] = ((rt8 & 0xFF) << 8) | (lt8 & 0xFF)
        sim.run_until(0x200037FE, {SENTINEL})
        assert sim.x[2] == SP_INIT and sim.x[8] == 0x11111111 and sim.x[9] == 0x22222222
        return sim.read_bytes(0x2000DC2C, cfg["dedup_len"])

    pkt = run_input(0, 0x1234, 0x5678, 0x9ABC, 0xDEF0, lt8=0x80, rt8=0xFF)
    assert struct.unpack("<BHHHHHHBHB", pkt[:17]) == (1, 0x1234, 0x5678, 0x9ABC, 0xDEF0, 514, 1023, 0, 0, 0)
    assert struct.unpack("<BHHHHHHBHB", run_input(0xC000, lt8=0, rt8=0)[:17])[5:7] == (1023, 1023)

    expected_hat = [0, 3, 7, 0, 5, 4, 6, 0, 1, 2, 8, 0, 0, 0, 0, 0]
    for nibble, exp in enumerate(expected_hat):
        assert run_input(nibble << 6)[13] == exp

    btn_pairs = [
        (13, 0), (12, 1), (4, 3), (5, 4), (10, 6), (11, 7),
        (3, 10), (0, 11), (17, 12), (1, 13), (2, 14),
    ]
    all_src, all_dst = 0, 0
    for sb_i, db_i in btn_pairs:
        all_src |= 1 << sb_i
        all_dst |= 1 << db_i
        p = run_input(1 << sb_i)
        assert struct.unpack_from("<H", p, 14)[0] == (1 << db_i) and p[16] == 0

    p_share = run_input((1 << 3) | (1 << 0))
    assert struct.unpack_from("<H", p_share, 14)[0] == 0 and p_share[16] == 1
    p_share_a = run_input((1 << 3) | (1 << 0) | (1 << 13))
    assert struct.unpack_from("<H", p_share_a, 14)[0] == 1 and p_share_a[16] == 1
    p_all = run_input(all_src)
    assert struct.unpack_from("<H", p_all, 14)[0] == (all_dst ^ 0x0C00) and p_all[16] == 1

    if profile == "0b22":
        paddle_cases = [
            (30, 0x2000DC28, 0x01),
            (25, 0x2000DC1C, 0x02),
            (21, 0x2000DC24, 0x04),
            (26, 0x2000DC20, 0x08),
        ]
        all_p_bits = 0
        for sbit, rva, pmask in paddle_cases:
            all_p_bits |= 1 << sbit
            p_free = run_input(1 << sbit)
            assert (p_free[17], p_free[18], p_free[19]) == (0, 0, pmask)
            p_remapped = run_input((1 << sbit) | 0x2000, remaps={rva: 0x2000})
            assert p_remapped[19] == 0 and (struct.unpack_from("<H", p_remapped, 14)[0] & 1) == 1
        p_all_p = run_input(all_p_bits)
        assert (p_all_p[17], p_all_p[18], p_all_p[19]) == (0, 0, 0x0F)

    def run_rumble(rpt_id, payload, pre_pause=1, reset=True):
        if reset:
            sim.reset_ram()
            sim.w8(0x20009B3C, pre_pause)
            sim.w8(0x20009B2D, 1)
            sim.write_bytes(0x200097D0, b"\x00\x00\x00\x00")
        pdata_va = 0x2000E000
        plen_va = 0x2000E040
        sim.write_bytes(pdata_va, bytes(payload))
        sim.w16(plen_va, len(payload))
        sim.w32(SP_INIT + 44, SENTINEL)
        sim.x = [0] * 32
        sim.x[2] = SP_INIT
        sim.x[3] = GP_INIT
        sim.x[8] = pdata_va
        sim.x[10] = rpt_id
        sim.x[14] = plen_va
        hit = sim.run_until(0x000126FC, {0x00012728, SENTINEL})
        if hit == SENTINEL:
            assert sim.x[10] == 0 and sim.x[2] == SP_INIT + 48
        return hit

    pwm_ch = [0, 0, 0, 0]

    def run_tick():
        sim.x = [0] * 32
        sim.x[1] = SENTINEL
        sim.x[2] = SP_INIT
        sim.x[3] = GP_INIT
        pc = 0x000151A4
        for _ in range(32):
            hit = sim.run_until(pc, {SENTINEL, 0x200051A8})
            if hit == SENTINEL:
                return tuple(pwm_ch)
            pwm_ch[sim.x[10]] = sim.x[11]
            pc = sim.x[1]
        raise RuntimeError("Too many PWM calls in single tick")

    assert run_rumble(5, [0x0F, 10, 20, 30, 40, 50, 0, 0]) == 0x00012728
    assert run_rumble(3, [0x0F, 10, 20, 30, 40]) == SENTINEL
    assert sim.r8(0x20009B47) == 0 and sim.r8(0x20009B3C) == 1

    assert run_rumble(3, [0x0F, 30, 40, 70, 80, 255, 0, 235]) == SENTINEL
    assert (sim.r8(0x20009B45), sim.r8(0x20009B44), sim.r8(0x20009B47), sim.r8(0x20009B46)) == (30, 40, 70, 80)
    assert (sim.r16(0x20009B42), sim.r16(0x20009B3E), sim.r8(0x20009B41), sim.r8(0x20009B40)) == (255, 255, 0, 235)
    assert (sim.r8(0x20009B3C), sim.r8(0x20009B2C)) == (0, 1)

    assert run_rumble(3, [0x0F, 11, 22, 33, 44, 5]) == SENTINEL
    assert (sim.r16(0x20009B42), sim.r8(0x20009B41), sim.r8(0x20009B40)) == (5, 0, 0)

    assert run_rumble(3, [0x0F, 10, 20, 30, 40, 20, 100, 2]) == SENTINEL
    assert (sim.r16(0x20009B42), sim.r8(0x20009B41), sim.r8(0x20009B40)) == (20, 100, 2)

    pwm_ch[:] = [0, 0, 0, 0]
    assert run_rumble(3, [0x0C, 60, 80, 99, 99, 2, 1, 1]) == SENTINEL
    assert (sim.r8(0x20009B45), sim.r8(0x20009B44), sim.r8(0x20009B47), sim.r8(0x20009B46)) == (60, 80, 0, 0)
    assert (sim.r16(0x20009B42), sim.r8(0x20009B41), sim.r8(0x20009B40)) == (2, 1, 1)
    assert run_tick() == (0, 0, 60, 80)
    assert run_tick() == (0, 0, 60, 80)
    assert run_tick() == (0, 0, 0, 0)
    assert run_tick() == (0, 0, 0, 0)
    assert run_tick() == (0, 0, 60, 80)
    assert run_tick() == (0, 0, 60, 80)
    assert run_tick() == (0, 0, 60, 80)
    assert run_tick() == (0, 0, 0, 0)
    assert sim.r8(0x20009B2C) == 0

    pwm_ch[:] = [0, 0, 0, 0]
    assert run_rumble(3, [0x0F, 30, 40, 70, 80, 10, 0, 5]) == SENTINEL
    assert run_tick() == (70, 80, 30, 40)
    assert run_rumble(3, [0x0F, 30, 40, 70, 80, 0, 10, 235], reset=False) == SENTINEL
    assert (sim.r8(0x20009B47), sim.r8(0x20009B46), sim.r8(0x20009B45), sim.r8(0x20009B44)) == (0, 0, 0, 0)
    assert (sim.r16(0x20009B42), sim.r8(0x20009B41), sim.r8(0x20009B40), sim.r8(0x20009B3C)) == (0, 0, 0, 0)
    assert run_tick() == (0, 0, 0, 0)
    assert sim.r8(0x20009B2C) == 0

    print(
        f"[PASS] Profile {profile.upper()} ({cfg['vid_pid']}): "
        f"In={cfg['payload_len']}B, Out=8B, tail={meta['tail_used']}/464B, input={meta['input_len']}/614B"
    )


def run_all_tests():
    stock_dat = find_stock_dat()
    seed = load_seed_table(str(ROOT / "r79_masks.json"))
    hdr, orig_bin = decrypt_dat(str(stock_dat), seed)
    for prof in ("0b13", "0b22"):
        test_profile(orig_bin, hdr, seed, prof)
    print("\nALL PROFILE TESTS PASSED")


if __name__ == "__main__":
    run_all_tests()