import argparse
import csv
import os
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from patch_xbox_ble import apply_patches, get_profiles
from r79_tool import decrypt_dat, encrypt_dat, load_seed_table

FLASH_BASE = 0x00006000
RAM_BASE = 0x20000000
RAM_SIZE = 0x20000
GP_INIT = 0x20009F58
SP_INIT = 0x2001FF00
SENTINEL = 0xDEAD0000

CH_NAMES = ("L ", "R ", "LT", "RT")
LEVELS = "·▁▂▃▄▅▆▇█"


def sext(v, bits):
    return v - (1 << bits) if (v & (1 << (bits - 1))) else v


class RV32Sim:
    def __init__(self, fw_bin: bytes, strict_align: bool = False):
        self.flash = fw_bin
        self.ram = bytearray(RAM_SIZE)
        self.reset_ram()
        self.x = [0] * 32
        self.pc = 0
        self.allowed_writes: list[tuple[int, int]] | None = None
        self.strict_align = strict_align
        self.min_sp = SP_INIT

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
            if self.allowed_writes is not None:
                end = va + len(data)
                if not any(lo <= va and end <= hi for lo, hi in self.allowed_writes):
                    raise AssertionError(
                        f"Unauthorized RAM write @ 0x{va:08x}..0x{end:08x} (PC=0x{self.pc:08x})"
                    )
            o = va - RAM_BASE
            self.ram[o : o + len(data)] = data
            return
        raise MemoryError(f"Unmapped write @ 0x{va:08x} ({len(data)}B)")

    def r8(self, va):  return self.read_bytes(va, 1)[0]
    def r16(self, va):
        if self.strict_align and (va & 1):
            raise AssertionError(f"Unaligned 16-bit read @ 0x{va:08x} (PC=0x{self.pc:08x})")
        return struct.unpack("<H", self.read_bytes(va, 2))[0]
    def r32(self, va):
        if self.strict_align and (va & 3):
            raise AssertionError(f"Unaligned 32-bit read @ 0x{va:08x} (PC=0x{self.pc:08x})")
        return struct.unpack("<I", self.read_bytes(va, 4))[0]
    def w8(self, va, v):  self.write_bytes(va, bytes([v & 0xFF]))
    def w16(self, va, v):
        if self.strict_align and (va & 1):
            raise AssertionError(f"Unaligned 16-bit write @ 0x{va:08x} (PC=0x{self.pc:08x})")
        self.write_bytes(va, struct.pack("<H", v & 0xFFFF))
    def w32(self, va, v):
        if self.strict_align and (va & 3):
            raise AssertionError(f"Unaligned 32-bit write @ 0x{va:08x} (PC=0x{self.pc:08x})")
        self.write_bytes(va, struct.pack("<I", v & 0xFFFFFFFF))

    def step(self):
        hw = self.r16(self.pc)
        if (hw & 3) == 3:
            ins = struct.unpack("<I", self.read_bytes(self.pc, 4))[0]
            self._exec32(ins)
        else:
            self._exec16(hw)
        self.x[0] = 0
        if self.x[2] and self.x[2] < self.min_sp:
            self.min_sp = self.x[2]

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
            elif f3 == 1:
                sh = rs2 & 31
                if f7 == 0x14: self.x[rd] = (a | (1 << sh)) & 0xFFFFFFFF
                elif f7 == 0x24: self.x[rd] = (a & ~(1 << sh)) & 0xFFFFFFFF
                elif f7 == 0x34: self.x[rd] = (a ^ (1 << sh)) & 0xFFFFFFFF
                else: self.x[rd] = (a << sh) & 0xFFFFFFFF
            elif f3 == 2: self.x[rd] = 1 if sext(a, 32) < imm else 0
            elif f3 == 3: self.x[rd] = 1 if a < (imm & 0xFFFFFFFF) else 0
            elif f3 == 4: self.x[rd] = (a ^ (imm & 0xFFFFFFFF)) & 0xFFFFFFFF
            elif f3 == 5:
                sh = rs2 & 31
                if f7 == 0x24: self.x[rd] = (a >> sh) & 1
                elif f7 & 0x20: self.x[rd] = (sext(a, 32) >> sh) & 0xFFFFFFFF
                else: self.x[rd] = a >> sh
            elif f3 == 6: self.x[rd] = (a | (imm & 0xFFFFFFFF)) & 0xFFFFFFFF
            elif f3 == 7: self.x[rd] = (a & (imm & 0xFFFFFFFF)) & 0xFFFFFFFF
            else: raise NotImplementedError(f"op-imm f3={f3}")
        elif op == 0x33:
            a, b = self.x[rs1], self.x[rs2]
            sa, sb = sext(a, 32), sext(b, 32)
            if f7 == 0x01:
                if f3 == 0: self.x[rd] = (a * b) & 0xFFFFFFFF
                elif f3 == 1: self.x[rd] = ((sa * sb) >> 32) & 0xFFFFFFFF
                elif f3 == 2: self.x[rd] = ((sa * b) >> 32) & 0xFFFFFFFF
                elif f3 == 3: self.x[rd] = ((a * b) >> 32) & 0xFFFFFFFF
                elif f3 == 4:
                    if b == 0: self.x[rd] = 0xFFFFFFFF
                    elif sa == -0x80000000 and sb == -1: self.x[rd] = 0x80000000
                    else: self.x[rd] = ((abs(sa) // abs(sb)) * (-1 if (sa < 0) ^ (sb < 0) else 1)) & 0xFFFFFFFF
                elif f3 == 5: self.x[rd] = (a // b) if b else 0xFFFFFFFF
                elif f3 == 6:
                    if b == 0: self.x[rd] = a
                    elif sa == -0x80000000 and sb == -1: self.x[rd] = 0
                    else: self.x[rd] = ((abs(sa) % abs(sb)) * (-1 if sa < 0 else 1)) & 0xFFFFFFFF
                elif f3 == 7: self.x[rd] = (a % b) if b else a
                else: raise NotImplementedError(f"M op f3={f3}")
            elif f3 == 0 and f7 == 0: self.x[rd] = (a + b) & 0xFFFFFFFF
            elif f3 == 0 and f7 == 0x20: self.x[rd] = (a - b) & 0xFFFFFFFF
            elif f3 == 1 and f7 == 0: self.x[rd] = (a << (b & 31)) & 0xFFFFFFFF
            elif f3 == 2 and f7 == 0: self.x[rd] = 1 if sa < sb else 0
            elif f3 == 3 and f7 == 0: self.x[rd] = 1 if a < b else 0
            elif f3 == 4 and f7 == 0: self.x[rd] = a ^ b
            elif f3 == 4 and f7 == 0x04 and rs2 == 0: self.x[rd] = a & 0xFFFF
            elif f3 == 5 and f7 == 0: self.x[rd] = a >> (b & 31)
            elif f3 == 5 and f7 == 0x20: self.x[rd] = (sa >> (b & 31)) & 0xFFFFFFFF
            elif f3 == 6 and f7 == 0: self.x[rd] = a | b
            elif f3 == 7 and f7 == 0: self.x[rd] = a & b
            elif f7 == 0x10 and f3 in (2, 4, 6):
                self.x[rd] = (((a << (f3 >> 1)) & 0xFFFFFFFF) + b) & 0xFFFFFFFF
            else: raise NotImplementedError(f"op f3={f3} f7={f7}")
        elif ins == 0x78B6700F:
            src, end, dst = self.x[11], self.x[12], self.x[15]
            n = (end - src) & 0xFFFFFFFF
            if n:
                self.write_bytes(dst, self.read_bytes(src, n))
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
            imm = (((hw>>12)&1)<<0)|(((hw>>5)&1)<<1)|(((hw>>6)&1)<<2)|(((hw>>10)&3)<<3)
            self.x[r2p] = self.r8((self.x[r1p] + imm) & 0xFFFFFFFF)
        elif q == 0 and f3 == 2:
            imm = (((hw>>10)&7)<<3)|(((hw>>6)&1)<<2)|(((hw>>5)&1)<<6)
            self.x[r2p] = self.r32((self.x[r1p] + imm) & 0xFFFFFFFF)
        elif q == 0 and f3 == 4:
            sub = (hw >> 5) & 3
            if sub in (0, 2):
                imm = (hw >> 7) & 0x3F
                addr = (self.x[2] + imm) & 0xFFFFFFFF
                if sub == 0: self.x[r2p] = self.r8(addr)
                else: self.w8(addr, self.x[r2p])
            else:
                imm = (((hw >> 8) & 7) << 1) | (((hw >> 7) & 1) << 4) | (((hw >> 11) & 3) << 5)
                addr = (self.x[2] + imm) & 0xFFFFFFFF
                if sub == 1: self.x[r2p] = self.r16(addr)
                else: self.w16(addr, self.x[r2p])
        elif q == 0 and f3 == 5:
            imm = (((hw>>12)&1)<<0)|(((hw>>5)&1)<<1)|(((hw>>6)&1)<<2)|(((hw>>10)&3)<<3)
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
                target = self.x[rd] & 0xFFFFFFFE
                self.x[1] = npc
                npc = target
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


class RumbleOscillogram:
    def __init__(self, sim: RV32Sim, name: str, pre_pause: int = 0):
        self.sim = sim
        self.name = name
        self.pwm = [0, 0, 0, 0]
        self.t_ms = 0
        self.samples = []
        self.events = []
        self.sim.reset_ram()
        self.sim.w8(0x20009B3C, pre_pause)
        self.sim.w8(0x20009B2D, 1)
        self.sim.write_bytes(0x200097D0, b"\x00" * 8)

    def inject(self, rpt_id: int, payload, label: str = ""):
        pdata_va = 0x2000E000
        plen_va = 0x2000E040
        self.sim.write_bytes(pdata_va, bytes(payload))
        self.sim.w16(plen_va, len(payload))
        self.sim.w32(SP_INIT + 44, SENTINEL)
        self.sim.x = [0] * 32
        saved_regs = (8, 9, *range(18, 28))
        saved_values = {reg: (0xA5A50000 | reg) for reg in saved_regs}
        for reg, value in saved_values.items():
            self.sim.x[reg] = value
        for reg, off in ((8, 40), (9, 36), (18, 32), (19, 28), (20, 24)):
            self.sim.w32(SP_INIT + off, saved_values[reg])
        self.sim.x[2] = SP_INIT
        self.sim.x[3] = GP_INIT
        self.sim.x[8] = pdata_va
        self.sim.x[10] = rpt_id
        self.sim.x[14] = plen_va
        hit = self.sim.run_until(0x000126FC, {0x00012728, SENTINEL})
        if hit == SENTINEL:
            assert self.sim.x[10] == 0 and self.sim.x[2] == SP_INIT + 48
            assert {reg: self.sim.x[reg] for reg in saved_regs} == saved_values
        self.events.append((len(self.samples), self.t_ms, label or f"id={rpt_id} len={len(payload)}"))
        return hit

    def tick(self, count: int = 1):
        for _ in range(count):
            writes = []
            self.sim.x = [0] * 32
            self.sim.x[1] = SENTINEL
            self.sim.x[2] = SP_INIT
            self.sim.x[3] = GP_INIT
            pc = 0x000151A4
            for _ in range(32):
                hit = self.sim.run_until(pc, {SENTINEL, 0x200051A8})
                if hit == SENTINEL:
                    break
                ch, duty = self.sim.x[10], self.sim.x[11]
                self.pwm[ch] = duty
                writes.append((ch, duty))
                pc = self.sim.x[1]
            else:
                raise RuntimeError("Too many PWM calls in single tick")
            self.samples.append({
                "t_ms": self.t_ms,
                "pwm": tuple(self.pwm),
                "mode4": self.sim.r8(0x20009B2C),
                "pause": self.sim.r8(0x20009B3C),
                "timer": self.sim.r16(0x20009B42),
                "loop": self.sim.r8(0x20009B40),
                "writes": writes,
            })
            self.t_ms += 10

    @staticmethod
    def _bar(duty: int) -> str:
        if duty <= 0:
            return LEVELS[0]
        idx = 1 + (min(duty, 100) * (len(LEVELS) - 2) + 50) // 100
        return LEVELS[min(idx, len(LEVELS) - 1)]

    def render(self, max_cols: int = 64, extra_note: str = "") -> str:
        n = len(self.samples)
        stride = max(1, (n + max_cols - 1) // max_cols)
        cols = (n + stride - 1) // stride
        total_writes = sum(len(s["writes"]) for s in self.samples)

        markers = [" "] * cols
        for tick_i, _, _ in self.events:
            c = min(cols - 1, tick_i // stride)
            markers[c] = "▼"

        lines = [
            f"  ┌─ {self.name} ({n * 10}ms, 1 col = {stride * 10}ms, PWM writes: {total_writes}/{n * 4})"
        ]
        lines.append(f"  │ evt │{''.join(markers)}│")

        for ch_i, ch_name in enumerate(CH_NAMES):
            row = []
            peak = 0
            for c in range(cols):
                bucket = self.samples[c * stride : (c + 1) * stride]
                vals = [s["pwm"][ch_i] for s in bucket]
                hi = max(vals)
                peak = max(peak, hi)
                row.append(self._bar(hi))
            lines.append(f"  │ {ch_name}  │{''.join(row)}│ peak={peak:3d}")

        ruler = [" "] * cols
        step = max(10, cols // 5)
        for c in range(0, cols, step):
            lbl = f"{c * stride * 10}ms"
            if c + len(lbl) <= cols:
                for k, ch in enumerate(lbl):
                    ruler[c + k] = ch
        lines.append(f"  │ t   │{''.join(ruler)}│")

        ev_str = " | ".join(f"{t}ms:{lbl}" for _, t, lbl in self.events)
        lines.append(f"  │ log │ {ev_str}")
        if extra_note:
            lines.append(f"  │ dbg │ {extra_note}")
        lines.append("  └" + "─" * (cols + 8))
        return "\n".join(lines)


def parse_hid_report_map(rmap: bytes):
    i, depth, rid, rsize, rcount = 0, 0, 0, 0, 0
    stack: list[tuple[int, int, int]] = []
    in_bits, out_bits = {}, {}
    while i < len(rmap):
        b = rmap[i]
        if b == 0xFE:
            assert i + 2 < len(rmap), f"Truncated long item header @ {i}"
            ln = rmap[i + 1]
            assert i + 3 + ln <= len(rmap), f"Truncated long item payload @ {i}"
            i += 3 + ln
            continue
        sz = b & 3
        if sz == 3:
            sz = 4
        assert i + 1 + sz <= len(rmap), f"Truncated HID item @ {i}"
        tag = b & 0xFC
        val = int.from_bytes(rmap[i + 1 : i + 1 + sz], "little")
        if tag == 0x84: rid = val
        elif tag == 0x74: rsize = val
        elif tag == 0x94: rcount = val
        elif tag == 0xA4: stack.append((rid, rsize, rcount))
        elif tag == 0xB4:
            assert stack, f"Unbalanced HID Pop @ {i}"
            rid, rsize, rcount = stack.pop()
        elif tag == 0xA0: depth += 1
        elif tag == 0xC0: depth -= 1
        elif tag == 0x80: in_bits[rid] = in_bits.get(rid, 0) + rsize * rcount
        elif tag == 0x90: out_bits[rid] = out_bits.get(rid, 0) + rsize * rcount
        i += 1 + sz
    assert depth == 0, f"Unbalanced HID collections: depth={depth}"
    return in_bits, out_bits


def parse_hid_report_map_fields(rmap: bytes):
    i, depth = 0, 0
    g = {
        "page": 0, "log_min": 0, "log_max_raw": (0, 0),
        "phys_min": 0, "phys_max_raw": (0, 0),
        "unit_exp": 0, "unit": 0,
        "rsize": 0, "rid": 0, "rcount": 0,
    }
    g_stack: list[dict] = []
    usages: list[int] = []
    umin = umax = None
    reports: dict[tuple[str, int], list[dict]] = {}
    bit_pos: dict[tuple[str, int], int] = {}

    while i < len(rmap):
        b = rmap[i]
        assert b != 0xFE, "Long HID items not supported"
        sz = 4 if (b & 3) == 3 else (b & 3)
        assert i + 1 + sz <= len(rmap), f"Truncated HID item at {i}"
        raw = rmap[i + 1 : i + 1 + sz]
        uval = int.from_bytes(raw, "little")
        sval = int.from_bytes(raw, "little", signed=True) if sz else 0
        itype = (b >> 2) & 3
        tag = (b >> 4) & 0xF
        i += 1 + sz

        if itype == 1:
            if tag == 0x0: g["page"] = uval
            elif tag == 0x1: g["log_min"] = sval
            elif tag == 0x2: g["log_max_raw"] = (uval, sval)
            elif tag == 0x3: g["phys_min"] = sval
            elif tag == 0x4: g["phys_max_raw"] = (uval, sval)
            elif tag == 0x5: g["unit_exp"] = sext(uval & 0xF, 4)
            elif tag == 0x6: g["unit"] = uval
            elif tag == 0x7: g["rsize"] = uval
            elif tag == 0x8: g["rid"] = uval
            elif tag == 0x9: g["rcount"] = uval
            elif tag == 0xA: g_stack.append(dict(g))
            elif tag == 0xB: g = g_stack.pop()
            else: raise AssertionError(f"Unknown Global tag 0x{tag:x}")
        elif itype == 2:
            if tag == 0x0: usages.append(uval)
            elif tag == 0x1: umin = uval
            elif tag == 0x2: umax = uval
        elif itype == 0:
            if tag == 0xA:
                depth += 1
            elif tag == 0xC:
                depth -= 1
                assert depth >= 0
            elif tag in (0x8, 0x9, 0xB):
                kind = {0x8: "input", 0x9: "output", 0xB: "feature"}[tag]
                key = (kind, g["rid"])
                pos = bit_pos.get(key, 0)
                field_usages = list(range(umin, umax + 1)) if (umin is not None and umax is not None) else list(usages)
                reports.setdefault(key, []).append({
                    "bit": pos,
                    "bits": g["rsize"],
                    "count": g["rcount"],
                    "const": bool(uval & 1),
                    "flags": uval,
                    "page": g["page"],
                    "usages": field_usages,
                    "log_min": g["log_min"],
                    "log_max": g["log_max_raw"][1] if g["log_min"] < 0 else g["log_max_raw"][0],
                    "phys_min": g["phys_min"],
                    "phys_max": g["phys_max_raw"][1] if g["phys_min"] < 0 else g["phys_max_raw"][0],
                    "unit": g["unit"],
                    "unit_exp": g["unit_exp"],
                })
                bit_pos[key] = pos + g["rsize"] * g["rcount"]
            usages.clear()
            umin = umax = None
        else:
            raise AssertionError(f"Reserved HID item type {itype}")

    assert depth == 0 and not g_stack, f"Unbalanced HID collections/stack: depth={depth}"
    return reports, bit_pos


def assert_xbox_hid_semantics(rmap: bytes, profile: str):
    reports, bit_pos = parse_hid_report_map_fields(rmap)
    assert set(reports) == {("input", 1), ("output", 3)}, f"Unexpected reports: {set(reports)}"
    exp_in_bits = 152 if profile == "0b22" else 128
    assert bit_pos[("input", 1)] == exp_in_bits and bit_pos[("output", 3)] == 64

    in_f = reports[("input", 1)]
    out_f = reports[("output", 3)]

    def chk(f, **want):
        for k, v in want.items():
            assert f[k] == v, f"{profile}: field@bit{f['bit']} {k}={f[k]!r}, expected {v!r}"

    chk(in_f[0], bit=0, bits=16, count=2, const=False, page=0x01, usages=[0x30, 0x31], log_min=0, log_max=65535)
    chk(in_f[1], bit=32, bits=16, count=2, const=False, page=0x01, usages=[0x32, 0x35], log_min=0, log_max=65535)
    chk(in_f[2], bit=64, bits=10, count=1, const=False, page=0x02, usages=[0xC5], log_min=0, log_max=1023)
    chk(in_f[3], bit=74, bits=6, count=1, const=True)
    chk(in_f[4], bit=80, bits=10, count=1, const=False, page=0x02, usages=[0xC4], log_min=0, log_max=1023)
    chk(in_f[5], bit=90, bits=6, count=1, const=True)
    chk(in_f[6], bit=96, bits=4, count=1, const=False, page=0x01, usages=[0x39], log_min=1, log_max=8, phys_min=0, phys_max=315, flags=0x42)
    chk(in_f[7], bit=100, bits=4, count=1, const=True)
    chk(in_f[8], bit=104, bits=1, count=15, const=False, page=0x09, usages=list(range(1, 16)), log_min=0, log_max=1)
    chk(in_f[9], bit=119, bits=1, count=1, const=True)
    chk(in_f[10], bit=120, bits=1, count=1, const=False, page=0x0C, usages=[0xB2], log_min=0, log_max=1)
    chk(in_f[11], bit=121, bits=7, count=1, const=True)
    if profile == "0b22":
        assert len(in_f) == 17
        chk(in_f[12], bit=128, bits=8, count=1, const=False, page=0x0C, usages=[0x85])
        chk(in_f[13], bit=136, bits=4, count=1, const=False, page=0x0C, usages=[0x99])
        chk(in_f[14], bit=140, bits=4, count=1, const=True)
        chk(in_f[15], bit=144, bits=4, count=1, const=False, page=0x0C, usages=[0x81])
        chk(in_f[16], bit=148, bits=4, count=1, const=True)
    else:
        assert len(in_f) == 12

    assert len(out_f) == 6
    chk(out_f[0], bit=0, bits=4, count=1, const=False, page=0x0F, usages=[0x97], log_min=0, log_max=1)
    chk(out_f[1], bit=4, bits=4, count=1, const=True, log_min=0, log_max=0)
    chk(out_f[2], bit=8, bits=8, count=4, const=False, page=0x0F, usages=[0x70], log_min=0, log_max=100)
    chk(out_f[3], bit=40, bits=8, count=1, const=False, page=0x0F, usages=[0x50], log_min=0, log_max=255, unit=0x1001, unit_exp=-2)
    chk(out_f[4], bit=48, bits=8, count=1, const=False, page=0x0F, usages=[0xA7], log_min=0, log_max=255, unit=0x1001, unit_exp=-2)
    chk(out_f[5], bit=56, bits=8, count=1, const=False, page=0x0F, usages=[0x7C], log_min=0, log_max=255, unit=0, unit_exp=0)


def find_stock_dat(explicit: str | None = None) -> Path:
    val = explicit or os.environ.get("EIGHTBITDONT_STOCK_DAT")
    if val:
        p = Path(val)
        if not p.is_absolute():
            p = Path.cwd() / p
        if p.is_file():
            return p
        raise FileNotFoundError(f"Stock .dat not found: {p}")
    for d in [ROOT / "firmware", ROOT, Path.cwd()]:
        p = d / "Ultimate_3C_Plus_r79_V1.02.dat"
        if p.is_file():
            return p
    raise FileNotFoundError("Stock Ultimate_3C_Plus_r79_V1.02.dat not found")


def run_rumble_oscillograms(sim: RV32Sim, show: bool = False, csv_rows: list | None = None, curved: bool = False):
    traces = []

    t1 = RumbleOscillogram(sim, "1. Trigger-only pulse + delay + loop", pre_pause=1)
    assert t1.inject(3, [0x0C, 60, 80, 99, 99, 2, 1, 1], "LT=60 RT=80 dur=20ms del=10ms loop=1") == SENTINEL
    t1.tick(9)
    trg_on = (0, 0, 80, 80) if curved else (0, 0, 60, 80)
    exp_seq = [
        trg_on, trg_on,
        (0, 0, 0, 0),   (0, 0, 0, 0),
        trg_on, trg_on, trg_on,
        (0, 0, 0, 0),   (0, 0, 0, 0),
    ]
    assert [s["pwm"] for s in t1.samples] == exp_seq
    assert t1.samples[-1]["mode4"] == 0
    traces.append((t1, ""))

    t2 = RumbleOscillogram(sim, "2. Windows xinputhid continuous (>3.2s) + stop")
    assert t2.inject(3, [0x0F, 25, 35, 70, 85, 255, 0, 235], "4-ch dur=2.55s loop=235") == SENTINEL
    assert sim.r16(0x20009B42) == 3167 and sim.r8(0x20009B40) == 18
    t2.tick(320)
    if curved:
        wrap_dips = [
            s["t_ms"] for i, s in enumerate(t2.samples[:320])
            if s["pwm"] != ((100, 100, 80, 80) if i < 6 else (82, 91, 30, 34))
        ]
    else:
        wrap_dips = [s["t_ms"] for s in t2.samples[:320] if s["pwm"] != (70, 85, 25, 35)]
    assert not wrap_dips, f"Unexpected dips during continuous rumble: {wrap_dips}"
    assert t2.samples[319]["loop"] == 18 and t2.samples[319]["mode4"] == 1
    assert t2.inject(3, [0x0F, 25, 35, 70, 85, 0, 0, 0], "STOP dur=0") == SENTINEL
    t2.tick(10)
    assert all(s["pwm"] == (0, 0, 0, 0) for s in t2.samples[320:])
    assert t2.samples[-1]["mode4"] == 0
    traces.append((t2, "2.55s wrap: seamless (0 dips)"))

    t3 = RumbleOscillogram(sim, "3. Mid-flight override + malformed/foreign guard")
    assert t3.inject(3, [0x03, 99, 99, 90, 40, 15, 0, 0], "grips L=90 R=40 150ms") == SENTINEL
    t3.tick(4)
    if curved:
        assert all(s["pwm"] == (100, 100, 0, 0) for s in t3.samples[0:4])
    else:
        assert all(s["pwm"] == (90, 40, 0, 0) for s in t3.samples[0:4])
    assert t3.inject(3, [0x0F, 1, 2, 3, 4], "short len=5 (ignored)") == SENTINEL
    t3.tick(2)
    if curved:
        assert all(s["pwm"] == (100, 100, 0, 0) for s in t3.samples[4:6])
    else:
        assert all(s["pwm"] == (90, 40, 0, 0) for s in t3.samples[4:6])
    assert t3.inject(4, [0x0F, 1, 2, 3, 4, 5, 0, 0], "id=4 (fallback)") == 0x00012728
    t3.tick(2)
    if curved:
        assert all(s["pwm"] == (94, 64, 0, 0) for s in t3.samples[6:8])
    else:
        assert all(s["pwm"] == (90, 40, 0, 0) for s in t3.samples[6:8])
    assert t3.inject(3, [0x0A, 100, 50, 30, 80, 5, 0, 0], "override L=30 LT=100 50ms") == SENTINEL
    t3.tick(9)
    if curved:
        assert all(s["pwm"] == (58, 0, 80, 0) for s in t3.samples[8:13])
    else:
        assert all(s["pwm"] == (30, 0, 100, 0) for s in t3.samples[8:13])
    assert t3.samples[13]["pwm"] == (0, 0, 0, 0)
    traces.append((t3, ""))

    t4 = RumbleOscillogram(sim, "4. Dynamic 4-ch telemetry (road -> curb -> ABS -> tail)")
    assert t4.inject(3, [0x03, 0, 0, 20, 35, 30, 0, 0], "road L=20 R=35") == SENTINEL
    t4.tick(4)
    if curved:
        assert all(s["pwm"] == (100, 100, 0, 0) for s in t4.samples[0:4])
    else:
        assert all(s["pwm"] == (20, 35, 0, 0) for s in t4.samples[0:4])
    assert t4.inject(3, [0x0F, 0, 65, 55, 70, 20, 0, 0], "curb L=55 R=70 RT=65") == SENTINEL
    t4.tick(5)
    if curved:
        assert all(s["pwm"] == (100, 100, 0, 80) for s in t4.samples[4:6])
        assert all(s["pwm"] == (73, 82, 0, 80) for s in t4.samples[6:9])
    else:
        assert all(s["pwm"] == (55, 70, 0, 65) for s in t4.samples[4:9])
    assert t4.inject(3, [0x0E, 95, 20, 80, 0, 20, 0, 0], "ABS L=80 LT=95 RT=20") == SENTINEL
    t4.tick(5)
    if curved:
        assert t4.samples[9]["pwm"] == (88, 0, 80, 80)
        assert all(s["pwm"] == (88, 0, 80, 28) for s in t4.samples[10:14])
    else:
        assert all(s["pwm"] == (80, 0, 95, 20) for s in t4.samples[9:14])
    assert t4.inject(3, [0x04, 0, 40, 0, 0, 3, 0, 0], "tail RT=40 30ms") == SENTINEL
    t4.tick(7)
    if curved:
        assert all(s["pwm"] == (0, 0, 0, 36) for s in t4.samples[14:17])
    else:
        assert all(s["pwm"] == (0, 0, 0, 40) for s in t4.samples[14:17])
    assert t4.samples[17]["pwm"] == (0, 0, 0, 0)
    writes_t4 = sum(len(s["writes"]) for s in t4.samples)
    assert writes_t4 < len(t4.samples) * 4, "PWM dedup cache did not suppress redundant writes"
    traces.append((t4, f"dedup saved {len(t4.samples) * 4 - writes_t4} hardware PWM writes"))

    if show:
        for tr, note in traces:
            print(tr.render(extra_note=note))

    if csv_rows is not None:
        for tr, _ in traces:
            for s in tr.samples:
                l_v, r_v, lt_v, rt_v = s["pwm"]
                csv_rows.append([
                    tr.name, s["t_ms"], l_v, r_v, lt_v, rt_v,
                    s["mode4"], s["pause"], s["timer"], s["loop"], len(s["writes"]),
                ])


def test_profile(orig_bin: bytes, hdr: bytes, seed, profile: str, show_osc: bool = False, csv_rows=None):
    profiles = get_profiles()
    cfg = profiles[profile]
    fw, meta = apply_patches(orig_bin, profile, profiles)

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
    assert_xbox_hid_semantics(fw[rmap_va - FLASH_BASE : rmap_va - FLASH_BASE + rmap_len], profile)

    def run_input(btns, lx=0x8000, ly=0x8000, rx=0x8000, ry=0x8000, lt8=0, rt8=0, remaps=None):
        sim.reset_ram()
        sim.w32(0x20009AFC, (ly << 16) | lx)
        sim.w32(0x20009AF8, (ry << 16) | rx)
        if remaps:
            for va, val in remaps.items():
                sim.w32(va, val)
        saved_regs = (8, 9, *range(18, 28))
        saved_vals = {r: (0xA5A50000 | r) for r in saved_regs}
        sim.x = [0] * 32
        for r, v in saved_vals.items():
            sim.x[r] = v
        sim.x[1] = SENTINEL
        sim.x[2] = SP_INIT
        sim.x[3] = GP_INIT
        sim.x[10] = btns
        sim.x[12] = ((rt8 & 0xFF) << 8) | (lt8 & 0xFF)
        sim.allowed_writes = [(SP_INIT - 0x400, SP_INIT), (0x2000DC2C, 0x2000DC2C + cfg["dedup_len"])]
        try:
            sim.run_until(0x200037FE, {SENTINEL})
        finally:
            sim.allowed_writes = None
        assert sim.x[2] == SP_INIT and {r: sim.x[r] for r in saved_regs} == saved_vals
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
        if profile == "0b22":
            assert (p_free[17], p_free[18], p_free[19]) == (0, 0, pmask)
        p_remapped = run_input(1 << sbit, remaps={rva: 0x2000})
        assert (struct.unpack_from("<H", p_remapped, 14)[0] & 1) == 1
        if profile == "0b22":
            assert p_remapped[19] == 0

    p_trigger = run_input(1 << 25, remaps={0x2000DC1C: 0x4000})
    assert struct.unpack_from("<H", p_trigger, 9)[0] == 1023
    p_dpad = run_input(1 << 25, remaps={0x2000DC1C: 0x0040})
    assert p_dpad[13] == 3

    if profile == "0b22":
        p_all_p = run_input(all_p_bits)
        assert (p_all_p[17], p_all_p[18], p_all_p[19]) == (0, 0, 0x0F)

    t_unit = RumbleOscillogram(sim, "unit", pre_pause=1)
    assert t_unit.inject(3, [0x0F, 11, 22, 33, 44, 5]) == SENTINEL
    assert (sim.r16(0x20009B42), sim.r8(0x20009B41), sim.r8(0x20009B40), sim.r8(0x20009B3C)) == (6, 0, 0, 0)
    assert t_unit.inject(3, [0x0F, 10, 20, 30, 40, 20, 100, 2]) == SENTINEL
    assert (sim.r16(0x20009B42), sim.r8(0x20009B41), sim.r8(0x20009B40)) == (20, 100, 2)

    t_short = RumbleOscillogram(sim, "single-tick")
    assert t_short.inject(3, [0x0C, 50, 70, 0, 0, 1, 0, 0]) == SENTINEL
    t_short.tick(2)
    assert [s["pwm"] for s in t_short.samples] == [(0, 0, 50, 70), (0, 0, 0, 0)]
    assert t_short.samples[-1]["mode4"] == 0

    t_merge = RumbleOscillogram(sim, "short-loop-merge")
    assert t_merge.inject(3, [0x03, 0, 0, 40, 60, 5, 0, 2]) == SENTINEL
    t_merge.tick(16)
    assert all(s["pwm"] == (40, 60, 0, 0) for s in t_merge.samples[:15])
    assert t_merge.samples[15]["pwm"] == (0, 0, 0, 0) and t_merge.samples[15]["mode4"] == 0

    t_split = RumbleOscillogram(sim, "long-split")
    assert t_split.inject(3, [0x03, 0, 0, 50, 50, 255, 0, 12]) == SENTINEL
    assert (sim.r16(0x20009B42), sim.r8(0x20009B40), sim.r8(0x20009B41)) == (1657, 1, 0)

    t_3200 = RumbleOscillogram(sim, "exact-3200")
    assert t_3200.inject(3, [0x03, 0, 0, 50, 50, 200, 0, 15]) == SENTINEL
    assert (sim.r16(0x20009B42), sim.r8(0x20009B40), sim.r8(0x20009B41)) == (3201, 0, 0)

    t_zero = RumbleOscillogram(sim, "zero-stop")
    assert t_zero.inject(3, [0x0F, 40, 50, 60, 70, 20, 0, 5]) == SENTINEL
    t_zero.tick(1)
    assert t_zero.samples[-1]["pwm"] == (60, 70, 40, 50)
    assert t_zero.inject(3, [0x0F, 0, 0, 0, 0, 255, 0, 235]) == SENTINEL
    t_zero.tick(1)
    assert t_zero.samples[-1]["pwm"] == (0, 0, 0, 0) and t_zero.samples[-1]["mode4"] == 0
    assert sim.r16(0x20009B42) == 0 and sim.r8(0x20009B40) == 0
    assert t_zero.inject(3, [0x0F, 40, 50, 60, 70, 20, 0, 5]) == SENTINEL
    t_zero.tick(1)
    assert t_zero.inject(3, [0x00, 90, 90, 90, 90, 50, 0, 10]) == SENTINEL
    t_zero.tick(1)
    assert t_zero.samples[-1]["pwm"] == (0, 0, 0, 0) and t_zero.samples[-1]["mode4"] == 0

    t_clamp = RumbleOscillogram(sim, "clamp-100")
    assert t_clamp.inject(3, [0x0F, 255, 101, 200, 150, 3, 0, 0]) == SENTINEL
    assert (sim.r8(0x20009B47), sim.r8(0x20009B46), sim.r8(0x20009B45), sim.r8(0x20009B44)) == (100, 100, 100, 100)
    t_clamp.tick(4)
    assert all(s["pwm"] == (100, 100, 100, 100) for s in t_clamp.samples[:3])
    assert t_clamp.samples[3]["pwm"] == (0, 0, 0, 0) and t_clamp.samples[3]["mode4"] == 0

    print(
        f"[PASS] Profile {profile.upper()} ({cfg['vid_pid']}): "
        f"In={cfg['payload_len']}B, Out=8B, tail={meta['tail_used']}/464B, input={meta['input_len']}/614B"
    )
    run_rumble_oscillograms(sim, show=show_osc, csv_rows=csv_rows)

def test_xw_byte_ops(orig_bin: bytes):
    sim = RV32Sim(orig_bin)
    code_va = 0x20010000
    data_va = 0x20010100
    for imm in (0, 1, 2, 3, 4, 8, 16, 23, 31):
        val = (0xA0 + imm) & 0xFF
        imm_bits = ((imm & 1) << 12) | (((imm >> 3) & 3) << 10) | (((imm >> 2) & 1) << 6) | (((imm >> 1) & 1) << 5)
        hw_sb = (5 << 13) | imm_bits | (0 << 7) | (1 << 2) | 0
        hw_lbu = (1 << 13) | imm_bits | (0 << 7) | (2 << 2) | 0
        sim.w16(code_va, hw_sb)
        sim.w16(code_va + 2, hw_lbu)
        sim.x = [0] * 32
        sim.x[8] = data_va
        sim.x[9] = val
        sim.run_until(code_va, {code_va + 4}, max_steps=4)
        assert sim.r8(data_va + imm) == val and sim.x[10] == val, f"xw.sb/lbu failed at imm={imm}"

def test_jalr_same_register(orig_bin: bytes):
    sim = RV32Sim(orig_bin)
    code_va = 0x20010000

    sim.w16(code_va, 0x9082)  # c.jalr ra
    sim.x = [0] * 32
    sim.x[1] = code_va + 0x10
    sim.pc = code_va
    sim.step()
    assert sim.pc == code_va + 0x10 and sim.x[1] == code_va + 2

    sim.w32(code_va + 4, 0x000080E7)  # jalr ra, 0(ra)
    sim.x = [0] * 32
    sim.x[1] = code_va + 0x20
    sim.pc = code_va + 4
    sim.step()
    assert sim.pc == code_va + 0x20 and sim.x[1] == code_va + 8

def test_container_and_bounds(hdr: bytes, seed):
    import tempfile
    from patch_xbox_ble import _write_chunks
    from r79_tool import fix_checksums

    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "bad.dat"
        for blob in (b"\x00" * 10, hdr + b"\x00" * 512, struct.pack("<7I", 102, 0x6000, 100, 0x2066, 0, 79, 0) + b"\x00" * 100):
            p.write_bytes(blob)
            try:
                decrypt_dat(p, seed)
                raise AssertionError("Expected decrypt_dat rejection")
            except ValueError:
                pass
        bad_masks = Path(td) / "bad_masks.json"
        import json
        for raw_json in (
            "[]",
            '["0x00000000"]',
            "{}",
            json.dumps([0] * 256),
            json.dumps(["0x100000000"] * 256),
            json.dumps(["-0x1"] * 256),
        ):
            bad_masks.write_text(raw_json, encoding="utf-8")
            try:
                load_seed_table(bad_masks)
                raise AssertionError(f"Expected load_seed_table rejection for {raw_json[:40]}")
            except ValueError:
                pass
    for bad_bin in (b"\x00" * 16, b"\x00" * 512):
        try:
            fix_checksums(bad_bin)
            raise AssertionError("Expected fix_checksums rejection")
        except ValueError:
            pass
    try:
        encrypt_dat(hdr[:20], b"\x00" * 512, seed)
        raise AssertionError("Expected short header rejection")
    except ValueError:
        pass
    try:
        encrypt_dat(hdr, b"\x00" * 100, seed)
        raise AssertionError("Expected non-512 payload rejection")
    except ValueError:
        pass
    buf = bytearray(512)
    struct.pack_into("<I", buf, 0x14, 0x100)
    for bad_chunk in (
        {"name": "cs2", "file_off": 508, "data": b"\x00" * 4},
        {"name": "neg", "file_off": -1, "data": b"\x00"},
        {"name": "cs1", "file_off": 0xFE, "data": b"\x00" * 4},
    ):
        try:
            _write_chunks(buf, [bad_chunk])
            raise AssertionError("Expected out-of-bounds/CS1 chunk rejection")
        except ValueError:
            pass
    try:
        _write_chunks(buf, [
            {"name": "a", "file_off": 0x40, "data": b"\x00" * 8},
            {"name": "b", "file_off": 0x44, "data": b"\x00" * 4},
        ])
        raise AssertionError("Expected overlapping chunk rejection")
    except ValueError:
        pass


def run_all_tests():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="RV32IMC simulator & rumble oscillogram suite")
    parser.add_argument("-q", "--quiet", action="store_true", help="Skip printing oscillogram plots")
    parser.add_argument("--all-osc", action="store_true", help="Print oscillograms for every profile")
    parser.add_argument("--csv", help="Export tick-by-tick rumble samples to CSV")
    args = parser.parse_args()
    stock_dat = find_stock_dat()
    seed = load_seed_table(str(ROOT / "r79_masks.json"))
    hdr, orig_bin = decrypt_dat(str(stock_dat), seed)
    
    test_jalr_same_register(orig_bin)
    test_xw_byte_ops(orig_bin)
    test_container_and_bounds(hdr, seed)

    csv_rows = [] if args.csv else None
    for idx, prof in enumerate(("0b13", "0b22")):
        show_osc = (not args.quiet) and (args.all_osc or idx == 1)
        test_profile(orig_bin, hdr, seed, prof, show_osc=show_osc, csv_rows=csv_rows if idx == 1 else None)

    if args.csv and csv_rows is not None:
        out_csv = Path(args.csv)
        with out_csv.open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["scenario", "t_ms", "L", "R", "LT", "RT", "mode4", "pause", "timer", "loop", "pwm_writes"])
            w.writerows(csv_rows)
        print(f"Exported {len(csv_rows)} samples to {out_csv}")

    print("\nALL PROFILE & OSCILLOGRAM TESTS PASSED")


if __name__ == "__main__":
    run_all_tests()
