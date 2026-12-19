import argparse
import ctypes
import hashlib
import os
import struct
import sys
from datetime import datetime
from pathlib import Path

from r79_tool import decrypt_dat, encrypt_dat, fix_checksums, load_seed_table

DEFAULT_DAT = "Ultimate_3C_Plus_r79_V1.02.dat"
FLASH_BASE = 0x00006000
RMAP_FILE_OFF = 0x3322C
RMAP_VA = FLASH_BASE + RMAP_FILE_OFF

ZERO, RA, SP, GP, TP, T0, T1, T2, S0, S1, A0, A1, A2, A3, A4, A5, A6, A7 = range(18)

PROFILES = {
    "0b13": {
        "name": "Xbox Series X|S",
        "vid_pid": "045E:0B13",
        "pnp_id": bytes([0x02, 0x5E, 0x04, 0x13, 0x0B, 0x09, 0x05]),
        "payload_len": 16,
        "dedup_len": 17,
        "suffix": "_XboxBLE",
        "desc": "Native XInput (Win) + iOS/macOS • 16-bit Sticks • 4-Ch Rumble",
    },
    "0b22": {
        "name": "Xbox Elite Series 2",
        "vid_pid": "045E:0B22",
        "pnp_id": bytes([0x02, 0x5E, 0x04, 0x22, 0x0B, 0x13, 0x05]),
        "payload_len": 19,
        "dedup_len": 20,
        "suffix": "_XboxElite2",
        "desc": "Native XInput + P1-P4 Paddles (Steam Input) • 16-bit Sticks • 4-Ch Rumble",
    },
}


class UI:
    RESET = "\033[0m"
    BOLD = "\033[1m"
    DIM = "\033[2m"
    CYAN = "\033[36m"
    GREEN = "\033[32m"
    YELLOW = "\033[33m"
    RED = "\033[31m"
    WHITE = "\033[97m"

    @classmethod
    def init(cls):
        if os.name == "nt":
            try:
                k32 = ctypes.windll.kernel32
                handle = k32.GetStdHandle(-11)
                mode = ctypes.c_uint32()
                if k32.GetConsoleMode(handle, ctypes.byref(mode)):
                    k32.SetConsoleMode(handle, mode.value | 0x0004)
            except Exception:
                pass

    @classmethod
    def banner(cls):
        title = "8BitDo Ultimate 3C+ (r79) ── Xbox BLE Firmware Patcher"
        sub = "CH585 RV32IMAC • 045E:0B13 / 045E:0B22 • 16-bit TMR Sticks • 4-Ch Rumble"
        w = max(72, len(title) + 2, len(sub) + 2)
        line = "─" * w
        print(f"\n{cls.CYAN}╭{line}╮{cls.RESET}")
        print(f"{cls.CYAN}│{cls.RESET} {cls.BOLD}{cls.WHITE}{title:<{w-2}}{cls.RESET} {cls.CYAN}│{cls.RESET}")
        print(f"{cls.CYAN}│{cls.RESET} {cls.DIM}{sub:<{w-2}}{cls.RESET} {cls.CYAN}│{cls.RESET}")
        print(f"{cls.CYAN}╰{line}╯{cls.RESET}\n")

    @classmethod
    def section(cls, title):
        print(f"\n{cls.BOLD}{cls.CYAN}▸ {title}{cls.RESET}")

    @classmethod
    def log(cls, level, msg, detail=""):
        ts = datetime.now().strftime("%H:%M:%S")
        tags = {
            "INFO": f"{cls.CYAN}INFO{cls.RESET}",
            "STEP": f"{cls.WHITE}STEP{cls.RESET}",
            "OK":   f"{cls.GREEN} OK {cls.RESET}",
            "WARN": f"{cls.YELLOW}WARN{cls.RESET}",
            "ERR":  f"{cls.RED}FAIL{cls.RESET}",
        }
        tail = f" {cls.DIM}{detail}{cls.RESET}" if detail else ""
        print(f"  {cls.DIM}{ts}{cls.RESET} [{tags.get(level, level)}] {msg}{tail}")

    @classmethod
    def kv_box(cls, title, rows):
        kw = max(len(k) for k, _ in rows)
        vw = max(len(v) for _, v in rows)
        w = max(72, kw + vw + 4, len(title) + 5)
        pad_v = w - kw - 3
        print(f"\n{cls.GREEN}╭─ {cls.BOLD}{title}{cls.RESET}{cls.GREEN} {'─' * (w - len(title) - 3)}╮{cls.RESET}")
        for k, v in rows:
            print(f"{cls.GREEN}│{cls.RESET} {cls.DIM}{k:<{kw}}{cls.RESET} {cls.WHITE}{v:<{pad_v}}{cls.RESET} {cls.GREEN}│{cls.RESET}")
        print(f"{cls.GREEN}╰{'─' * w}╯{cls.RESET}\n")


def u16(v): return struct.pack("<H", v & 0xFFFF)
def u32(v): return struct.pack("<I", v & 0xFFFFFFFF)


def encode_c_li_hw(rd: int, imm: int) -> int:
    if rd == 0 or not (-32 <= imm <= 31):
        raise ValueError(f"c.li out of range: rd={rd}, imm={imm}")
    return 0x4001 | (((imm >> 5) & 1) << 12) | (rd << 7) | ((imm & 0x1F) << 2)


def enc_i(op, rd, f3, rs1, imm):
    if not (-2048 <= imm <= 2047):
        raise ValueError(f"I-imm out of range: {imm}")
    return u32(((imm & 0xFFF) << 20) | (rs1 << 15) | (f3 << 12) | (rd << 7) | op)


def enc_s(op, f3, rs1, rs2, imm):
    if not (-2048 <= imm <= 2047):
        raise ValueError(f"S-imm out of range: {imm}")
    return u32((((imm >> 5) & 0x7F) << 25) | (rs2 << 20) | (rs1 << 15) | (f3 << 12) | ((imm & 0x1F) << 7) | op)


def enc_b(f3, rs1, rs2, off):
    if not (-4096 <= off <= 4094) or (off & 1):
        raise ValueError(f"B-offset out of range: {off}")
    return u32((((off >> 12) & 1) << 31) | (((off >> 5) & 0x3F) << 25) | (rs2 << 20) |
               (rs1 << 15) | (f3 << 12) | (((off >> 1) & 0xF) << 8) | (((off >> 11) & 1) << 7) | 0x63)


def enc_u(op, rd, imm20):
    return u32((imm20 & 0xFFFFF000) | (rd << 7) | op)


def enc_j(rd, off):
    if not (-0x100000 <= off < 0x100000) or (off & 1):
        raise ValueError(f"JAL offset out of range: {off}")
    return u32((((off >> 20) & 1) << 31) | (((off >> 1) & 0x3FF) << 21) | (((off >> 11) & 1) << 20) |
               (((off >> 12) & 0xFF) << 12) | (rd << 7) | 0x6F)


def enc_r(f7, rs2, rs1, f3, rd):
    return u32((f7 << 25) | (rs2 << 20) | (rs1 << 15) | (f3 << 12) | (rd << 7) | 0x33)


def dec_jal_target(va, ins_bytes):
    ins = struct.unpack("<I", ins_bytes)[0]
    assert (ins & 0x7F) == 0x6F
    imm = (((ins >> 31) & 1) << 20) | (((ins >> 12) & 0xFF) << 12) | (((ins >> 20) & 1) << 11) | (((ins >> 21) & 0x3FF) << 1)
    if imm & (1 << 20):
        imm -= 1 << 21
    return (va + imm) & 0xFFFFFFFF


class Asm:
    def __init__(self, base_va: int):
        self.base_va = base_va
        self.buf = bytearray()
        self.labels = {}
        self.fixups = []

    def pc(self) -> int:
        return self.base_va + len(self.buf)

    def label(self, name: str):
        if name in self.labels:
            raise ValueError(f"Duplicate label: {name}")
        self.labels[name] = self.pc()

    def raw(self, data: bytes):
        self.buf.extend(data)

    def _emit_fixup(self, kind: str, size: int, target, *args):
        pos = len(self.buf)
        self.buf.extend(b"\x00" * size)
        self.fixups.append((pos, kind, target, args))

    def addi(self, rd, rs1, imm): self.raw(enc_i(0x13, rd, 0, rs1, imm))
    def andi(self, rd, rs1, imm): self.raw(enc_i(0x13, rd, 7, rs1, imm))
    def ori(self, rd, rs1, imm):  self.raw(enc_i(0x13, rd, 6, rs1, imm))
    def slli(self, rd, rs1, sh):  self.raw(enc_i(0x13, rd, 1, rs1, sh & 31))
    def srli(self, rd, rs1, sh):  self.raw(enc_i(0x13, rd, 5, rs1, sh & 31))
    def lw(self, rd, rs1, imm):   self.raw(enc_i(0x03, rd, 2, rs1, imm))
    def lbu(self, rd, rs1, imm):  self.raw(enc_i(0x03, rd, 4, rs1, imm))
    def lhu(self, rd, rs1, imm):  self.raw(enc_i(0x03, rd, 5, rs1, imm))
    def sb(self, rs2, rs1, imm):  self.raw(enc_s(0x23, 0, rs1, rs2, imm))
    def lui(self, rd, imm):       self.raw(enc_u(0x37, rd, imm))
    def add_r(self, rd, r1, r2):  self.raw(enc_r(0, r2, r1, 0, rd))
    def or_r(self, rd, r1, r2):   self.raw(enc_r(0, r2, r1, 6, rd))
    def and_r(self, rd, r1, r2):  self.raw(enc_r(0, r2, r1, 7, rd))

    def c_li(self, rd, imm):
        self.raw(u16(encode_c_li_hw(rd, imm)))

    def c_slli(self, rd, sh):
        if rd == 0 or not (1 <= sh <= 31):
            raise ValueError(f"c.slli out of range: rd={rd}, sh={sh}")
        self.raw(u16(0x0002 | (((sh >> 5) & 1) << 12) | (rd << 7) | ((sh & 0x1F) << 2)))

    def c_nop(self): self.raw(u16(0x0001))
    def c_ret(self): self.raw(u16(0x8082))

    def beq(self, r1, r2, target):  self._emit_fixup("b", 4, target, 0, r1, r2)
    def bne(self, r1, r2, target):  self._emit_fixup("b", 4, target, 1, r1, r2)
    def bltu(self, r1, r2, target): self._emit_fixup("b", 4, target, 6, r1, r2)
    def bgeu(self, r1, r2, target): self._emit_fixup("b", 4, target, 7, r1, r2)
    def jal(self, rd, target):      self._emit_fixup("j", 4, target, rd)
    def j(self, target):            self.jal(ZERO, target)
    def auipc_addr(self, rd, target): self._emit_fixup("la", 8, target, rd)

    def build(self) -> bytes:
        for pos, kind, target, args in self.fixups:
            va = self.base_va + pos
            tgt_va = self.labels[target] if isinstance(target, str) else target
            off = tgt_va - va
            if kind == "b":
                f3, r1, r2 = args
                self.buf[pos : pos + 4] = enc_b(f3, r1, r2, off)
            elif kind == "j":
                (rd,) = args
                ins = enc_j(rd, off)
                assert dec_jal_target(va, ins) == (tgt_va & 0xFFFFFFFF)
                self.buf[pos : pos + 4] = ins
            elif kind == "la":
                (rd,) = args
                delta = off & 0xFFFFFFFF
                hi = (delta + 0x800) & 0xFFFFF000
                lo = (delta - hi) & 0xFFF
                if lo >= 0x800:
                    lo -= 0x1000
                assert ((va + hi + lo) & 0xFFFFFFFF) == (tgt_va & 0xFFFFFFFF)
                self.buf[pos : pos + 4] = enc_u(0x17, rd, hi)
                self.buf[pos + 4 : pos + 8] = enc_i(0x13, rd, 0, rd, lo)
        return bytes(self.buf)


def build_hid_report_map(profile: str) -> bytes:
    if profile == "0b22":
        return bytes([
            0x05, 0x01, 0x09, 0x05, 0xA1, 0x01, 0x85, 0x01, 0x09, 0x01, 0xA1, 0x00,
            0x09, 0x30, 0x09, 0x31, 0x15, 0x00, 0x27, 0xFF, 0xFF, 0x00, 0x00, 0x95,
            0x02, 0x75, 0x10, 0x81, 0x02, 0xC0, 0x09, 0x01, 0xA1, 0x00, 0x09, 0x32,
            0x09, 0x35, 0x81, 0x02, 0xC0, 0x05, 0x02, 0x09, 0xC5, 0x26, 0xFF, 0x03,
            0x95, 0x01, 0x75, 0x0A, 0x81, 0x02, 0x25, 0x00, 0x75, 0x06, 0x81, 0x03,
            0x09, 0xC4, 0x26, 0xFF, 0x03, 0x75, 0x0A, 0x81, 0x02, 0x25, 0x00, 0x75,
            0x06, 0x81, 0x03, 0x05, 0x01, 0x09, 0x39, 0x15, 0x01, 0x25, 0x08, 0x35,
            0x00, 0x46, 0x3B, 0x01, 0x66, 0x14, 0x00, 0x75, 0x04, 0x81, 0x42, 0x15,
            0x00, 0x25, 0x00, 0x45, 0x00, 0x65, 0x00, 0x81, 0x03, 0x05, 0x09, 0x19,
            0x01, 0x29, 0x0F, 0x25, 0x01, 0x75, 0x01, 0x95, 0x0F, 0x81, 0x02, 0x95,
            0x01, 0x81, 0x03, 0x05, 0x0C, 0x0A, 0xB2, 0x00, 0x81, 0x02, 0x75, 0x07,
            0x81, 0x03, 0x09, 0x01, 0xA1, 0x01, 0x0A, 0x85, 0x00, 0x26, 0xFF, 0x00,
            0x75, 0x08, 0x81, 0x02, 0x0A, 0x99, 0x00, 0x75, 0x04, 0x81, 0x02, 0x81,
            0x03, 0x0A, 0x81, 0x00, 0x81, 0x02, 0x81, 0x03, 0xC0, 0x05, 0x0F, 0x09,
            0x21, 0x85, 0x03, 0xA1, 0x02, 0x09, 0x97, 0x25, 0x01, 0x91, 0x02, 0x91,
            0x03, 0x09, 0x70, 0x25, 0x64, 0x75, 0x08, 0x95, 0x04, 0x91, 0x02, 0x09,
            0x50, 0x66, 0x01, 0x10, 0x55, 0x0E, 0x26, 0xFF, 0x00, 0x95, 0x01, 0x91,
            0x02, 0x09, 0xA7, 0x91, 0x02, 0x65, 0x00, 0x55, 0x00, 0x09, 0x7C, 0x91,
            0x02, 0xC0, 0xC0,
        ])

    b = bytearray()
    def put(*xs): b.extend(xs)
    put(0x05, 0x01, 0x09, 0x05, 0xA1, 0x01)
    put(0x85, 0x01)
    put(0x09, 0x01, 0xA1, 0x00, 0x09, 0x30, 0x09, 0x31,
        0x15, 0x00, 0x27, 0xFF, 0xFF, 0x00, 0x00, 0x95, 0x02, 0x75, 0x10, 0x81, 0x02, 0xC0)
    put(0x09, 0x01, 0xA1, 0x00, 0x09, 0x32, 0x09, 0x35,
        0x15, 0x00, 0x27, 0xFF, 0xFF, 0x00, 0x00, 0x95, 0x02, 0x75, 0x10, 0x81, 0x02, 0xC0)
    put(0x05, 0x02, 0x09, 0xC5, 0x15, 0x00, 0x26, 0xFF, 0x03,
        0x95, 0x01, 0x75, 0x0A, 0x81, 0x02, 0x75, 0x06, 0x81, 0x03)
    put(0x05, 0x02, 0x09, 0xC4, 0x15, 0x00, 0x26, 0xFF, 0x03,
        0x95, 0x01, 0x75, 0x0A, 0x81, 0x02, 0x75, 0x06, 0x81, 0x03)
    put(0x05, 0x01, 0x09, 0x39, 0x15, 0x01, 0x25, 0x08, 0x35, 0x00, 0x46, 0x3B, 0x01,
        0x65, 0x14, 0x75, 0x04, 0x95, 0x01, 0x81, 0x42, 0x75, 0x04, 0x81, 0x03)
    put(0x65, 0x00, 0x35, 0x00, 0x45, 0x00)
    put(0x05, 0x09, 0x19, 0x01, 0x29, 0x0F, 0x15, 0x00, 0x25, 0x01,
        0x75, 0x01, 0x95, 0x0F, 0x81, 0x02, 0x75, 0x01, 0x95, 0x01, 0x81, 0x03)
    put(0x05, 0x0C, 0x0A, 0xB2, 0x00, 0x15, 0x00, 0x25, 0x01,
        0x75, 0x01, 0x95, 0x01, 0x81, 0x02, 0x75, 0x07, 0x81, 0x03)
    put(0x05, 0x0F, 0x09, 0x21, 0x85, 0x03, 0xA1, 0x02,
        0x09, 0x97, 0x15, 0x00, 0x25, 0x01, 0x75, 0x01, 0x95, 0x04, 0x91, 0x02,
        0x75, 0x04, 0x95, 0x01, 0x91, 0x03,
        0x09, 0x70, 0x15, 0x00, 0x25, 0x64, 0x75, 0x08, 0x95, 0x04, 0x91, 0x02,
        0x09, 0x50, 0x66, 0x01, 0x10, 0x55, 0x0E, 0x15, 0x00, 0x26, 0xFF, 0x00, 0x75, 0x08, 0x95, 0x01, 0x91, 0x02,
        0x09, 0xA7, 0x91, 0x02,
        0x65, 0x00, 0x55, 0x00, 0x09, 0x7C, 0x91, 0x02,
        0xC0)
    put(0xC0)
    return bytes(b)


def build_ble_rumble_entry(handler_va: int) -> bytes:
    a = Asm(0x000126FC)
    a.c_li(A5, 3)
    a.bne(A0, A5, 0x00012728)
    a.lbu(A6, A4, 0)
    a.c_li(A5, 6)
    a.bltu(A6, A5, 0x0001276E)
    a.lbu(A3, S0, 0)
    a.j(handler_va)
    while len(a.buf) < 44:
        a.c_nop()
    code = a.build()
    assert len(code) == 44
    return code


def build_ble_rumble_4ch_handler(base_va: int) -> bytes:
    a = Asm(base_va)

    a.lbu(A4, S0, 1)
    a.andi(A5, A3, 8)
    a.bne(A5, ZERO, "lt_ok")
    a.c_li(A4, 0)
    a.label("lt_ok")
    a.sb(A4, GP, -1043)

    a.lbu(A4, S0, 2)
    a.andi(A5, A3, 4)
    a.bne(A5, ZERO, "rt_ok")
    a.c_li(A4, 0)
    a.label("rt_ok")
    a.sb(A4, GP, -1044)

    a.lbu(A0, S0, 3)
    a.andi(A5, A3, 2)
    a.bne(A5, ZERO, "l_ok")
    a.c_li(A0, 0)
    a.label("l_ok")

    a.lbu(A1, S0, 4)
    a.andi(A5, A3, 1)
    a.bne(A5, ZERO, "r_ok")
    a.c_li(A1, 0)
    a.label("r_ok")

    a.lbu(A2, S0, 5)
    a.slli(A4, A2, 3)
    a.slli(A5, A2, 1)
    a.add_r(A2, A4, A5)

    a.c_li(A4, 0)
    a.c_li(A5, 0)
    a.beq(A2, ZERO, "store_state")

    a.c_li(T0, 7)
    a.bltu(A6, T0, "store_state")
    a.lbu(T1, S0, 6)
    a.slli(T2, T1, 3)
    a.slli(T0, T1, 1)
    a.add_r(A4, T2, T0)
    a.addi(T0, ZERO, 255)
    a.bgeu(T0, A4, "delay_ok")
    a.addi(A4, ZERO, 255)
    a.label("delay_ok")

    a.c_li(T0, 8)
    a.bltu(A6, T0, "store_state")
    a.lbu(A5, S0, 7)

    a.label("store_state")
    a.sb(ZERO, GP, -1052)
    a.sb(A4, GP, -1047)
    a.sb(A5, GP, -1048)

    a.jal(RA, 0x0001516C)
    a.j(0x0001276E)
    return a.build()


def build_trigger_pwm_hook(base_va: int) -> bytes:
    a = Asm(base_va)
    a.lw(A5, GP, -1344)
    a.c_li(A4, 4)
    a.bne(A5, A4, "stock")

    a.lbu(A5, GP, -1052)
    a.bne(A5, ZERO, "mute")

    a.lhu(A5, GP, -1046)
    a.bne(A5, ZERO, "active")
    a.lbu(A5, GP, -1048)
    a.bne(A5, ZERO, "active")

    a.sb(ZERO, GP, -1043)
    a.sb(ZERO, GP, -1044)
    a.label("mute")
    a.c_li(S1, 0)
    a.c_li(S0, 0)
    a.j(0x00015208)

    a.label("active")
    a.lbu(S1, GP, -1043)
    a.lbu(S0, GP, -1044)
    a.j(0x00015208)

    a.label("stock")
    a.lw(A5, GP, -1108)
    a.j(0x000151D6)
    return a.build()


def build_input_patch(profile: str) -> bytes:
    a = Asm(0x200037FE)
    a.auipc_addr(T0, 0x2000DC2C)

    a.c_li(A5, 1)
    a.sb(A5, T0, 0)

    a.lw(A4, GP, -1116)
    a.lw(A5, GP, -1120)
    for idx, (reg, shft) in enumerate([
        (A4, 0), (A4, 8), (A4, 16), (A4, 24),
        (A5, 0), (A5, 8), (A5, 16), (A5, 24),
    ]):
        if shft == 0:
            a.sb(reg, T0, 1 + idx)
        else:
            a.srli(A6, reg, shft)
            a.sb(A6, T0, 1 + idx)

    a.andi(A4, A2, 0xFF)
    a.srli(A5, A2, 8)
    a.andi(A5, A5, 0xFF)

    a.lui(A6, 0x4000)
    a.and_r(A6, A0, A6)
    a.beq(A6, ZERO, "lt_done")
    a.bne(A4, ZERO, "lt_done")
    a.addi(A4, ZERO, 255)
    a.label("lt_done")

    a.lui(A6, 0x8000)
    a.and_r(A6, A0, A6)
    a.beq(A6, ZERO, "rt_done")
    a.bne(A5, ZERO, "rt_done")
    a.addi(A5, ZERO, 255)
    a.label("rt_done")

    a.slli(A6, A4, 2)
    a.srli(A7, A4, 6)
    a.or_r(A4, A6, A7)
    a.sb(A4, T0, 9)
    a.srli(A6, A4, 8)
    a.sb(A6, T0, 10)

    a.slli(A6, A5, 2)
    a.srli(A7, A5, 6)
    a.or_r(A5, A6, A7)
    a.sb(A5, T0, 11)
    a.srli(A6, A5, 8)
    a.sb(A6, T0, 12)

    a.srli(A4, A0, 6)
    a.andi(A4, A4, 0xF)
    a.auipc_addr(A5, "hat_lut")
    a.add_r(A5, A5, A4)
    a.lbu(A5, A5, 0)
    a.sb(A5, T0, 13)

    a.c_li(A3, 0)
    btn_map = [
        (13, 0), (12, 1), (4, 3), (5, 4), (10, 6), (11, 7),
        (3, 10), (0, 11), (17, 12), (1, 13), (2, 14),
    ]
    for idx, (src_bit, dst_bit) in enumerate(btn_map):
        lbl = f"btn_{idx}_skip"
        if src_bit < 11:
            a.andi(A6, A0, 1 << src_bit)
        else:
            a.srli(A6, A0, src_bit)
            a.andi(A6, A6, 1)
        a.beq(A6, ZERO, lbl)
        if dst_bit < 11:
            a.ori(A3, A3, 1 << dst_bit)
        else:
            a.c_li(A7, 1)
            a.c_slli(A7, dst_bit)
            a.or_r(A3, A3, A7)
        a.label(lbl)

    a.sb(A3, T0, 14)
    a.srli(A6, A3, 8)
    a.sb(A6, T0, 15)
    a.sb(ZERO, T0, 16)

    if profile == "0b22":
        a.c_li(A4, 0)
        paddle_map = [
            (30, -4,  0x01),
            (25, -16, 0x02),
            (21, -8,  0x04),
            (26, -12, 0x08),
        ]
        for idx, (src_bit, remap_off, pmask) in enumerate(paddle_map):
            lbl = f"pad_{idx}_skip"
            a.srli(A6, A0, src_bit)
            a.andi(A6, A6, 1)
            a.beq(A6, ZERO, lbl)
            a.lw(A6, T0, remap_off)
            a.bne(A6, ZERO, lbl)
            a.ori(A4, A4, pmask)
            a.label(lbl)

        a.sb(ZERO, T0, 17)
        a.sb(ZERO, T0, 18)
        a.sb(A4, T0, 19)

    a.c_ret()

    a.label("hat_lut")
    a.raw(bytes([0, 3, 7, 0, 5, 4, 6, 0, 1, 2, 8, 0, 0, 0, 0, 0]))
    code = a.build()
    assert len(code) <= 614, f"Input builder overflow: {len(code)}B > 614B"
    return code


def select_dat_file(work_dir: Path, script_dir: Path) -> Path:
    seen = set()
    candidates = []
    skip_suffixes = tuple(f"{p['suffix']}.dat" for p in PROFILES.values())
    for search_dir in (script_dir / "firmware", work_dir, script_dir):
        if not search_dir.is_dir():
            continue
        for p in search_dir.glob("*.dat"):
            rp = p.resolve()
            if rp in seen or p.name.endswith(skip_suffixes):
                continue
            seen.add(rp)
            candidates.append(p)

    candidates.sort(key=lambda p: (p.name != DEFAULT_DAT, p.name.lower()))
    default_path = candidates[0] if candidates else (work_dir / DEFAULT_DAT)

    UI.section("Select Stock Firmware (.dat)")
    if candidates:
        for i, p in enumerate(candidates, 1):
            mark = f" {UI.GREEN}[default]{UI.RESET}" if p == default_path else ""
            size_kb = p.stat().st_size / 1024
            try:
                disp = str(p.relative_to(work_dir))
            except ValueError:
                disp = str(p)
            print(f"  {UI.CYAN}{i}.{UI.RESET} {disp} {UI.DIM}({size_kb:.1f} KB){UI.RESET}{mark}")
    else:
        UI.log("WARN", f"No .dat files found in {work_dir} or firmware/")

    prompt = (
        f"\n  {UI.BOLD}Enter{UI.RESET} -> {UI.GREEN}{default_path.name}{UI.RESET}, "
        f"list index, or file path: "
    )
    raw_in = input(prompt).strip().strip('"').strip("'")

    if not raw_in:
        chosen = default_path
    elif raw_in.isdigit() and 1 <= int(raw_in) <= len(candidates):
        chosen = candidates[int(raw_in) - 1]
    else:
        chosen = Path(raw_in)
        if not chosen.is_absolute():
            chosen = work_dir / chosen

    if not chosen.is_file():
        raise FileNotFoundError(f"Firmware file not found: {chosen}")
    return chosen


def select_profile() -> str:
    keys = ["0b13", "0b22"]
    UI.section("Select Target BLE Profile")
    for i, key in enumerate(keys, 1):
        cfg = PROFILES[key]
        mark = f" {UI.GREEN}[default]{UI.RESET}" if i == 1 else ""
        print(f"  {UI.CYAN}{i}.{UI.RESET} {UI.BOLD}{cfg['name']}{UI.RESET} ({cfg['vid_pid']}){mark}")
        print(f"     {UI.DIM}{cfg['desc']}{UI.RESET}")

    raw_in = input(f"\n  {UI.BOLD}Enter{UI.RESET} -> {UI.GREEN}1 (045E:0B13){UI.RESET}, or 1 / 2: ").strip().lower()
    if not raw_in or raw_in in ("1", "0b13", "series"):
        return "0b13"
    if raw_in in ("2", "0b22", "elite"):
        return "0b22"
    raise ValueError(f"Unknown profile selection: {raw_in}")


def calc_checksums(bin_data: bytes):
    img_end = struct.unpack_from("<I", bin_data, 0x14)[0]
    cs1_stored = struct.unpack_from("<I", bin_data, img_end)[0]
    cs1_calc = sum(bin_data[:img_end]) & 0xFFFFFFFF
    cs2_stored = struct.unpack_from("<I", bin_data, len(bin_data) - 4)[0]
    cs2_calc = sum(bin_data[:-4]) & 0xFFFFFFFF
    return img_end, cs1_stored, cs1_calc, cs2_stored, cs2_calc


def verify_stock_layout(buf: bytearray, tail_needed: int):
    checks = [
        ("BLE PnP ID (0x33080)",        buf[0x33080:0x33087] == bytes([0x01, 0xC8, 0x2D, 0x67, 0x20, 0x10, 0x01])),
        ("Output Report Ref (0x330AC)", buf[0x330AC] == 0x05),
        ("Report Map ptr (0x32E90)",    struct.unpack_from("<I", buf, 0x32E90)[0] == 0x00037850),
        ("Report Map len (0x330BC)",    struct.unpack_from("<H", buf, 0x330BC)[0] == 127),
        ("Tail free 0xFF (0x3322C)",    all(x == 0xFF for x in buf[RMAP_FILE_OFF:RMAP_FILE_OFF + tail_needed])),
        ("BLE len hooks (0x24AE..251E)",
            struct.unpack_from("<H", buf, 0x0024AE)[0] == 0x466D and
            struct.unpack_from("<H", buf, 0x0024CE)[0] == 0x466D and
            struct.unpack_from("<H", buf, 0x00251E)[0] == 0x467D),
        ("Rumble cb entry (0x0C6FC)",   struct.unpack_from("<H", buf, 0x0C6FC)[0] == 0x4795),
        ("PWM tick hook (0x0F1D2)",     struct.unpack_from("<I", buf, 0x0F1D2)[0] == 0xBAC1A783),
        ("Input builder (0x003802)",    struct.unpack_from("<H", buf, 0x003802)[0] == 0x711D),
    ]
    failed = [name for name, ok in checks if not ok]
    if failed:
        raise ValueError("Stock v1.02 signature mismatch: " + ", ".join(failed))
    return len(checks)


def apply_patches(orig_bin: bytes, profile: str):
    cfg = PROFILES[profile]
    rmap = build_hid_report_map(profile)
    rumble_handler_off = (RMAP_FILE_OFF + len(rmap) + 3) & ~3
    rumble_handler_va = FLASH_BASE + rumble_handler_off
    rumble_handler = build_ble_rumble_4ch_handler(rumble_handler_va)

    pwm_hook_off = (rumble_handler_off + len(rumble_handler) + 3) & ~3
    pwm_hook_va = FLASH_BASE + pwm_hook_off
    pwm_hook = build_trigger_pwm_hook(pwm_hook_va)

    tail_end = pwm_hook_off + len(pwm_hook)
    tail_used = tail_end - RMAP_FILE_OFF
    assert tail_end <= len(orig_bin) - 4, f"Tail overflow: 0x{tail_end:05x}"

    rumble_entry = build_ble_rumble_entry(rumble_handler_va)
    pwm_trampoline = enc_j(ZERO, pwm_hook_va - 0x000151D2)
    assert dec_jal_target(0x000151D2, pwm_trampoline) == pwm_hook_va
    input_code = build_input_patch(profile)

    buf = bytearray(orig_bin)
    n_sig = verify_stock_layout(buf, tail_used)

    buf[0x33080:0x33087] = cfg["pnp_id"]
    buf[0x330AC] = 0x03
    buf[RMAP_FILE_OFF:RMAP_FILE_OFF + len(rmap)] = rmap
    struct.pack_into("<I", buf, 0x32E90, RMAP_VA)
    struct.pack_into("<H", buf, 0x330BC, len(rmap))

    dedup_hw = encode_c_li_hw(A2, cfg["dedup_len"])
    notify_hw = encode_c_li_hw(A2, cfg["payload_len"])
    for foff, new_hw in [(0x0024AE, dedup_hw), (0x0024CE, dedup_hw), (0x00251E, notify_hw)]:
        struct.pack_into("<H", buf, foff, new_hw)

    buf[0x003802:0x003802 + len(input_code)] = input_code
    buf[0x0C6FC:0x0C6FC + len(rumble_entry)] = rumble_entry
    buf[rumble_handler_off:rumble_handler_off + len(rumble_handler)] = rumble_handler
    buf[0x0F1D2:0x0F1D6] = pwm_trampoline
    buf[pwm_hook_off:pwm_hook_off + len(pwm_hook)] = pwm_hook

    patched_bin = fix_checksums(bytes(buf))
    meta = {
        "n_sig": n_sig,
        "rmap_len": len(rmap),
        "input_len": len(input_code),
        "rumble_va": rumble_handler_va,
        "rumble_len": len(rumble_handler),
        "pwm_va": pwm_hook_va,
        "pwm_len": len(pwm_hook),
        "tail_used": tail_used,
    }
    return patched_bin, meta


def patch_firmware(dat_path: Path, seed_path: Path, profile: str = "0b13"):
    cfg = PROFILES[profile]
    UI.section("1. Load & Decrypt Stock Firmware")
    raw_orig = dat_path.read_bytes()
    orig_sha = hashlib.sha256(raw_orig).hexdigest()[:16]
    ver, addr, plen, pid, _, rev, _ = struct.unpack_from("<7I", raw_orig, 0)
    UI.log("INFO", f"Input: {dat_path.name}", f"({len(raw_orig)} bytes, sha256:{orig_sha}...)")
    UI.log("INFO", f"Header: v{ver/100:.2f}, rev r{rev}, PID=0x{pid:04X}, base=0x{addr:04X}, payload={plen}B")

    if pid != 0x2066 or rev != 79 or plen != 209920:
        raise ValueError(
            f"Expected 3C+ gamepad firmware (PID=0x2066, r79, 209920B), "
            f"got PID=0x{pid:04X}, r{rev}, {plen}B"
        )

    seed = load_seed_table(str(seed_path))
    hdr, orig_bin = decrypt_dat(str(dat_path), seed)
    UI.log("OK", "Decrypted r79 payload", f"({len(orig_bin)} bytes)")

    UI.section("2. Pre-Patch Integrity & Signature Verification")
    img_end, cs1_s, cs1_c, cs2_s, cs2_c = calc_checksums(orig_bin)
    if cs1_s != cs1_c or cs2_s != cs2_c:
        raise ValueError(f"Corrupt input checksums: CS1 {cs1_s:08X}!={cs1_c:08X}, CS2 {cs2_s:08X}!={cs2_c:08X}")
    UI.log("OK", f"Pre-patch CS1 (0x00000..0x{img_end:05X}): 0x{cs1_s:08X} == 0x{cs1_c:08X}")
    UI.log("OK", f"Pre-patch CS2 (full image - 4B):  0x{cs2_s:08X} == 0x{cs2_c:08X}")

    patched_bin, meta = apply_patches(orig_bin, profile)
    UI.log("OK", f"Verified all {meta['n_sig']} stock v1.02 binary signatures", f"(tail {meta['tail_used']}/464B)")

    UI.section(f"3. Apply {cfg['name']} ({cfg['vid_pid']}) + 4-Ch Rumble Patches")
    UI.log("STEP", f"BLE PnP ID -> {cfg['vid_pid']} ({cfg['name']})", "@ 0x33080 (7B)")
    UI.log("STEP", "GATT Output Report Ref ID: 0x05 -> 0x03", "@ 0x330AC (1B)")
    UI.log("STEP", f"HID Report Map -> VA 0x{RMAP_VA:08X}", f"({meta['rmap_len']}B + ptr/len)")
    UI.log(
        "STEP",
        f"BLE Input Report length: 31B -> {cfg['payload_len']}B (dedup 27B -> {cfg['dedup_len']}B)",
        "@ 0x24AE/24CE/251E",
    )
    extra_note = " + P1-P4 paddles" if profile == "0b22" else ""
    UI.log("STEP", f"Input Report builder (16-bit TMR sticks, 10-bit triggers{extra_note})", f"@ 0x003802 ({meta['input_len']}B)")
    UI.log("STEP", f"4-Ch BLE Rumble + loop/delay -> VA 0x{meta['rumble_va']:08X}", f"({meta['rumble_len']}B)")
    UI.log("STEP", f"Independent LT/RT PWM hook -> VA 0x{meta['pwm_va']:08X}", f"({meta['pwm_len']}B, USB/2.4G untouched)")

    UI.section("4. Post-Patch Checksum Recalculation & Verification")
    _, pcs1_s, pcs1_c, pcs2_s, pcs2_c = calc_checksums(patched_bin)
    if pcs1_s != pcs1_c or pcs2_s != pcs2_c:
        raise RuntimeError("Post-patch checksum verification failed")

    changed_bytes = sum(a != b for a, b in zip(orig_bin, patched_bin))
    UI.log("OK", f"CS1: 0x{cs1_s:08X} -> 0x{pcs1_s:08X}", "(valid)")
    UI.log("OK", f"CS2: 0x{cs2_s:08X} -> 0x{pcs2_s:08X}", "(valid)")
    UI.log("INFO", f"Modified bytes: {changed_bytes} / {len(patched_bin)}")

    UI.section("5. Re-Encrypt & Disk Round-Trip Verification")
    out_dat = dat_path.with_name(f"{dat_path.stem}{cfg['suffix']}.dat")
    out_bin = dat_path.with_name(f"{dat_path.stem}{cfg['suffix']}.bin")

    encrypted = encrypt_dat(hdr, patched_bin, seed)
    out_dat.write_bytes(encrypted)
    out_bin.write_bytes(patched_bin)
    UI.log("STEP", f"Wrote {out_dat.name}", f"({len(encrypted)} bytes)")

    rt_hdr, rt_bin = decrypt_dat(str(out_dat), seed)
    if rt_hdr != hdr or rt_bin != patched_bin:
        raise RuntimeError("Round-trip mismatch after re-encryption")
    _, rcs1_s, rcs1_c, rcs2_s, rcs2_c = calc_checksums(rt_bin)
    if rcs1_s != rcs1_c or rcs2_s != rcs2_c:
        raise RuntimeError("Checksum mismatch after disk round-trip")

    out_sha = hashlib.sha256(encrypted).hexdigest()[:16]
    UI.log("OK", "Disk round-trip decryption matched bit-for-bit")
    UI.log("OK", "Final CS1/CS2 verified on disk", f"(sha256:{out_sha}...)")

    UI.kv_box("Patch Built & Verified", [
        ("Stock .dat:",      f"{dat_path.name} (sha:{orig_sha})"),
        ("Patched .dat:",    f"{out_dat.name} (sha:{out_sha})"),
        ("CS1 before->now:", f"0x{cs1_s:08X} -> 0x{pcs1_s:08X} [OK]"),
        ("CS2 before->now:", f"0x{cs2_s:08X} -> 0x{pcs2_s:08X} [OK]"),
        ("Flash tail:",      f"{meta['tail_used']}/464 B used ({464 - meta['tail_used']} B free)"),
        ("BLE Profile:",     f"{cfg['name']} ({cfg['vid_pid']}) • {cfg['payload_len']}B Input • 4-Ch Rumble"),
    ])
    return out_dat


def main():
    parser = argparse.ArgumentParser(description="8BitDo Ultimate 3C+ (r79) Xbox BLE Patcher")
    parser.add_argument("-i", "--input", help="Path to stock .dat firmware")
    parser.add_argument("-p", "--profile", choices=list(PROFILES.keys()), help="Target BLE profile (0b13 or 0b22)")
    args = parser.parse_args()

    UI.init()
    UI.banner()
    script_dir = Path(__file__).resolve().parent
    seed_path = script_dir / "r79_masks.json"

    try:
        if not seed_path.is_file():
            raise FileNotFoundError(f"Missing r79 key table: {seed_path}")
        if args.input:
            dat_path = Path(args.input)
            if not dat_path.is_absolute():
                dat_path = Path.cwd() / dat_path
            if not dat_path.is_file():
                raise FileNotFoundError(f"Firmware file not found: {dat_path}")
        else:
            dat_path = select_dat_file(Path.cwd(), script_dir)
        profile = args.profile or select_profile()
        patch_firmware(dat_path, seed_path, profile)
    except KeyboardInterrupt:
        print()
        UI.log("WARN", "Cancelled by user")
        sys.exit(130)
    except Exception as exc:
        UI.log("ERR", str(exc))
        sys.exit(1)


if __name__ == "__main__":
    main()