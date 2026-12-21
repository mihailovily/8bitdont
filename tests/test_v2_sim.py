import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.flasher import BootloaderClient, DatSection
from patch_xbox_ble import apply_v2_patch
from r79_tool import decrypt_dat, encrypt_dat, load_seed_table
from tests.test_flasher import MockBootloaderTransport
from tests.test_patch_sim import (
    FLASH_BASE,
    GP_INIT,
    RV32Sim,
    SENTINEL,
    SP_INIT,
    assert_xbox_hid_semantics,
    find_stock_dat,
    parse_hid_report_map,
    run_rumble_oscillograms,
)

CFG_FMT = "<H6B4B4B4IHH"
CFG_SIZE = struct.calcsize(CFG_FMT)
assert CFG_SIZE == 36


class V2Env:
    def __init__(self, fw: bytes):
        self.fw = fw
        self.sim = RV32Sim(fw)
        self.dataflash = bytearray(b"\xFF" * 1024)
        self.bd_addr_src = bytes([0x10, 0x22, 0x33, 0xD8, 0x17, 0xE4])
        self.gap_calls: list[tuple[int, bytes]] = []
        self.ggs_calls: list[tuple[int, bytes]] = []
        self.led_blinks: list[tuple[int, int, int, int]] = []
        self.led_gpios: list[tuple[int, int]] = []
        self.tmos_tasks: list[tuple[int, int, int]] = []
        self.usb_rsps: list[tuple[int, bytes]] = []
        self.reset_called = False
        self.df_read_ret = 0
        self.df_erase_ret = 0
        self.df_write_ret = 0
        self.max_stack = 0

    def crc16_native(self, data: bytes) -> int:
        va = 0x20010000
        self.sim.write_bytes(va, data)
        self.sim.x = [0] * 32
        self.sim.x[1] = SENTINEL
        self.sim.x[2] = SP_INIT
        self.sim.x[3] = GP_INIT
        self.sim.x[10] = va
        self.sim.x[11] = len(data)
        self.sim.run_until(0x20000D1A, {SENTINEL}, max_steps=50000)
        return self.sim.x[10] & 0xFFFF

    def pack_cfg(
        self,
        profile=2,
        flags=0,
        rumble_mode=0,
        led_mode=0,
        gain=(100, 100, 100, 100),
        dz=(0, 0, 0, 0),
        paddles=(0, 0, 0, 0),
        magic=0x4238,
        ver=1,
        size=36,
    ) -> bytes:
        body = struct.pack(
            "<H6B4B4B4IH",
            magic, ver, size, profile, flags, rumble_mode, led_mode,
            *gain, *dz, *paddles, 0,
        )
        crc = self.crc16_native(body)
        return body + struct.pack("<H", crc)

    def _run(self, start_va: int, args=(), stop_va: int | None = None, max_steps=50000, allowed_writes=None):
        mocks = {
            0x00013864: self._mock_load_bd_addr,
            0x000141C6: self._mock_df_read,
            0x000141EE: self._mock_df_erase,
            0x00014294: self._mock_df_write,
            0x0001A3D4: self._mock_ggs_set,
            0x000322D4: self._mock_gaprole_set,
            0x00010514: self._mock_led_blink,
            0x00010334: self._mock_led_gpio,
            0x000144B8: self._mock_vendor_rsp,
            0x00015BAC: self._mock_tmos_start,
            0x000139D8: self._mock_sys_reset,
        }
        end_vas = {SENTINEL}
        if stop_va is not None:
            end_vas.add(stop_va)
        stops = end_vas | set(mocks)
        saved_regs = (8, 9, *range(18, 28))
        saved_vals = {r: (0xA5A50000 | r) for r in saved_regs}
        self.sim.x = [0] * 32
        for r, v in saved_vals.items():
            self.sim.x[r] = v
        self.sim.x[1] = SENTINEL
        self.sim.x[2] = SP_INIT
        self.sim.x[3] = GP_INIT
        for i, v in enumerate(args):
            self.sim.x[10 + i] = v & 0xFFFFFFFF

        self.sim.min_sp = SP_INIT
        self.sim.allowed_writes = allowed_writes
        pc = start_va
        try:
            for _ in range(200):
                hit = self.sim.run_until(pc, stops, max_steps=max_steps)
                if hit in end_vas:
                    assert self.sim.x[2] == SP_INIT, f"SP mismatch after 0x{start_va:08X}"
                    assert {r: self.sim.x[r] for r in saved_regs} == saved_vals, f"ABI clobber in 0x{start_va:08X}"
                    return hit
                if hit == 0x000139D8:
                    self.reset_called = True
                    return hit
                mocks[hit]()
                pc = self.sim.x[1]
            raise RuntimeError(f"Too many mock calls from 0x{start_va:08X}")
        finally:
            self.sim.allowed_writes = None
            self.max_stack = max(self.max_stack, SP_INIT - self.sim.min_sp)
    
    def _mock_load_bd_addr(self):
        self.sim.write_bytes(self.sim.x[10], self.bd_addr_src)

    def _mock_df_read(self):
        assert self.sim.x[13] == 0, f"DataFlash flag a3 != 0: {self.sim.x[13]}"
        off, dst, n = self.sim.x[10], self.sim.x[11], self.sim.x[12]
        assert (dst & 3) == 0, f"Unaligned DataFlash read dst: 0x{dst:08X}"
        assert (off & 3) == 0 and (n & 3) == 0, f"Unaligned DataFlash read off=0x{off:X} n={n}"
        if self.df_read_ret or off < 0 or off + n > len(self.dataflash):
            self.sim.x[10] = self.df_read_ret or 1
            return
        self.sim.write_bytes(dst, bytes(self.dataflash[off : off + n]))
        self.sim.x[10] = 0

    def _mock_df_erase(self):
        assert self.sim.x[12] == 0, f"DataFlash_Erase flag a2 != 0: {self.sim.x[12]}"
        off, n = self.sim.x[10], self.sim.x[11]
        if self.df_erase_ret or off < 0 or off + n > len(self.dataflash):
            self.sim.x[10] = self.df_erase_ret or 1
            return
        self.dataflash[off : off + n] = b"\xFF" * n
        self.sim.x[10] = 0

    def _mock_df_write(self):
        assert self.sim.x[13] == 0, f"DataFlash flag a3 != 0: {self.sim.x[13]}"
        off, src, n = self.sim.x[10], self.sim.x[11], self.sim.x[12]
        assert (src & 3) == 0, f"Unaligned DataFlash write src: 0x{src:08X}"
        if self.df_write_ret or off < 0 or off + n > len(self.dataflash):
            self.sim.x[10] = self.df_write_ret or 1
            return
        self.dataflash[off : off + n] = self.sim.read_bytes(src, n)
        self.sim.x[10] = 0

    def _mock_ggs_set(self):
        param, n, ptr = self.sim.x[10], self.sim.x[11], self.sim.x[12]
        self.ggs_calls.append((param, self.sim.read_bytes(ptr, n)))
        self.sim.x[10] = 0

    def _mock_gaprole_set(self):
        param, n, ptr = self.sim.x[10], self.sim.x[11], self.sim.x[12]
        self.gap_calls.append((param, self.sim.read_bytes(ptr, n)))
        self.sim.x[10] = 0

    def _mock_led_blink(self):
        self.led_blinks.append((self.sim.x[10], self.sim.x[11], self.sim.x[12], self.sim.x[13]))

    def _mock_led_gpio(self):
        self.led_gpios.append((self.sim.x[10], self.sim.x[11]))

    def _mock_tmos_start(self):
        self.tmos_tasks.append((self.sim.x[10], self.sim.x[11], self.sim.x[12]))
        self.sim.x[10] = 0

    def _mock_vendor_rsp(self):
        cmd, ptr, n = self.sim.x[10], self.sim.x[11], self.sim.x[12]
        data = self.sim.read_bytes(ptr, n) if (ptr and n) else b""
        self.usb_rsps.append((cmd, data))

    def _mock_sys_reset(self):
        self.reset_called = True

    def boot(self):
        self.sim.reset_ram()
        self.sim.w8(0x200097C7, 0x05)
        self.gap_calls.clear()
        self.ggs_calls.clear()
        self.led_blinks.clear()
        self.led_gpios.clear()
        self.tmos_tasks.clear()
        self.reset_called = False
        boot_writes = [
            (SP_INIT - 0x600, SP_INIT),
            (0x20003A3C, 0x20003A64),
            (0x20003808, 0x200038CE),
            (0x200097C0, 0x200097C6),
            (0x20009774, 0x2000977B),
            (0x20009470, 0x20009479),
            (0x2000985C, 0x20009860),
            (0x200097A0, 0x200097A1),
            (0x20009584, 0x20009588),
            (0x200097B0, 0x200097B2),
            (0x200024AA, 0x200024AC),
            (0x200024CA, 0x200024CC),
            (0x2000251A, 0x2000251C),
            (0x2000DC1C, 0x2000DC2C),
        ]
        name_writes = [(SP_INIT - 0x600, SP_INIT)]
        self._run(0x00013666, stop_va=0x0001366C, allowed_writes=boot_writes)
        self._run(0x00012A72, args=(0, 19, 0x0003783C), stop_va=0x00012A76, allowed_writes=name_writes)

    def call_input(self, btns, sticks_8b=0x80808080, trig_8b=0, lx=0x8000, ly=0x8000, rx=0x8000, ry=0x8000):
        self.sim.w32(0x20009AFC, (ly << 16) | lx)
        self.sim.w32(0x20009AF8, (ry << 16) | rx)
        input_writes = [(SP_INIT - 0x600, SP_INIT), (0x20003A3C, 0x20003A64), (0x2000DC2C, 0x2000DC2C + 31)]
        self._run(0x200037FE, args=(btns, sticks_8b, trig_8b), allowed_writes=input_writes)
        return self.sim.read_bytes(0x2000DC2C, 31)

    def send_usb(self, cmd: int, payload: bytes = b"", max_steps=50000):
        self.usb_rsps.clear()
        buf_va = 0x20010800
        pkt = bytes([0x00, cmd]) + payload
        self.sim.write_bytes(buf_va, pkt.ljust(63, b"\x00"))
        saved_regs = (8, 9, *range(18, 28))
        saved_vals = {r: (0xA5A50000 | r) for r in saved_regs}
        self.sim.w32(SP_INIT + 140, SENTINEL)
        for r, off in ((8, 136), (9, 132), (18, 128), (19, 124)):
            self.sim.w32(SP_INIT + off, saved_vals[r])
        self.sim.x = [0] * 32
        for r, v in saved_vals.items():
            self.sim.x[r] = v
        self.sim.x[1] = SENTINEL
        self.sim.x[2] = SP_INIT
        self.sim.x[3] = GP_INIT
        self.sim.x[8] = buf_va
        mocks = {
            0x00010334: self._mock_led_gpio,
            0x000141C6: self._mock_df_read,
            0x000141EE: self._mock_df_erase,
            0x00014294: self._mock_df_write,
            0x000144B8: self._mock_vendor_rsp,
            0x00015BAC: self._mock_tmos_start,
            0x000139D8: self._mock_sys_reset,
        }
        stops = {SENTINEL} | set(mocks)
        self.sim.min_sp = SP_INIT
        self.sim.allowed_writes = [(SP_INIT - 0x600, SP_INIT + 124), (0x20003A3C, 0x20003A64), (0x2000DC1C, 0x2000DC2C)]
        pc = 0x00014590
        try:
            for _ in range(200):
                hit = self.sim.run_until(pc, stops, max_steps=max_steps)
                if hit == SENTINEL:
                    assert self.sim.x[2] == SP_INIT + 144, "USB epilogue SP mismatch"
                    assert {r: self.sim.x[r] for r in saved_regs} == saved_vals, "USB ABI clobber"
                    break
                if hit == 0x000139D8:
                    self.reset_called = True
                    break
                mocks[hit]()
                pc = self.sim.x[1]
        finally:
            self.sim.allowed_writes = None
            self.max_stack = max(self.max_stack, SP_INIT - self.sim.min_sp)
        return self.usb_rsps


def run_all():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    show_osc = "-q" not in sys.argv
    stock_dat = find_stock_dat()
    seed = load_seed_table(str(ROOT / "r79_masks.json"))
    hdr, orig_bin = decrypt_dat(str(stock_dat), seed)
    fw, meta = apply_v2_patch(orig_bin)
    assert len(fw) == 0x34000
    assert fw[0x374A:0x3802] == orig_bin[0x374A:0x3802], "v2 overwrote live stock highcode"

    env = V2Env(fw)
    env.dataflash[0:32] = bytes(range(32))

    # 1. Default boot (empty DataFlash -> defaults to 0B22)
    env.boot()
    assert env.sim.read_bytes(0x200097C0, 6) == bytes([0x90, 0x22, 0x33, 0xD8, 0x17, 0xE4])
    orig_bd_addr_src = env.bd_addr_src
    env.bd_addr_src = bytes([0x90, 0x22, 0x33, 0xD8, 0x17, 0xE4])
    env.boot()
    assert env.sim.read_bytes(0x200097C0, 6) == bytes([0x90, 0x22, 0x33, 0xD8, 0x17, 0xE4])
    env.bd_addr_src = orig_bd_addr_src
    assert env.sim.read_bytes(0x20009774, 7) == bytes.fromhex("025e04220b1305")
    assert env.sim.read_bytes(0x20009470, 9) == b"5.23.6.0\x00"
    assert env.sim.read_bytes(0x2000985C, 4) == b"1797"
    assert env.sim.r8(0x200097A0) == 0x03
    rmap_va, rmap_len = env.sim.r32(0x20009584), env.sim.r16(0x200097B0)
    assert rmap_len == 229
    assert parse_hid_report_map(env.sim.read_bytes(rmap_va, rmap_len)) == ({1: 19 * 8}, {3: 64})
    assert_xbox_hid_semantics(env.sim.read_bytes(rmap_va, rmap_len), "0b22")
    assert (env.sim.r16(0x200024AA), env.sim.r16(0x200024CA), env.sim.r16(0x2000251A)) == (0x4651, 0x4651, 0x464D)
    assert env.ggs_calls == [(0, b"Xbox Wireless Controller")]
    assert len(env.gap_calls) == 2 and env.gap_calls[1][1][2:] == b"Xbox Wireless Controller"
    assert not env.led_blinks and not env.led_gpios

    p_0b22 = env.call_input(1 << 30, lx=0x1234, ly=0x5678, rx=0x9ABC, ry=0xDEF0, trig_8b=0xFF80)
    assert struct.unpack("<BHHHHHHBHB", p_0b22[:17]) == (1, 0x1234, 0x5678, 0x9ABC, 0xDEF0, 514, 1023, 0, 0, 0)
    assert p_0b22[17:20] == b"\x00\x00\x01"
    env.sim.w32(0x2000DC1C, 0x2000)
    p_0b22_remap = env.call_input(1 << 25)
    assert struct.unpack_from("<H", p_0b22_remap, 14)[0] & 1 and p_0b22_remap[19] == 0
    env.sim.w32(0x2000DC1C, 0)
    print("[PASS] Boot defaults -> 0B22 (BD_ADDR[7:6]=2, 229B RMAP, Xbox name, stock LED, paddles)")

    # 2. USB if1: ping 0x77, info 0xA0, read 0xA1, write 0xA2 (0B13 + DZ + INV_LY + SHARE_STAR + merge rumble)
    assert env.send_usb(0x77) == [(0x77, b"")]
    assert env.send_usb(0xA0) == [(0xA0, bytes([ord("8"), ord("B"), 1, 2, 36, 1]))]
    rsps = env.send_usb(0xA1)
    assert len(rsps) == 1 and rsps[0][0] == 0xA1 and len(rsps[0][1]) == 36

    cfg_0b13 = env.pack_cfg(
        profile=1,
        flags=0x01 | 0x04 | 0x08,  # INV_LY | SHARE_STAR | SAME_BDADDR
        rumble_mode=1,             # MERGE_GRIP
        led_mode=2,                # OFF
        gain=(50, 100, 100, 100),
        dz=(10, 0, 20, 0),
        paddles=(0x2000, 0, 0, 0),
    )
    assert env.send_usb(0xA2, cfg_0b13) == [(0xA2, b"\x00")]
    assert env.dataflash[0:32] == bytes(range(32))
    page_crc = struct.unpack_from("<H", env.dataflash, 254)[0]
    assert page_crc == env.crc16_native(bytes(env.dataflash[:254]))
    assert env.sim.r32(0x2000DC1C) == 0x2000

    # Bad CRC must be rejected
    bad_cfg = bytearray(cfg_0b13)
    bad_cfg[-1] ^= 0xFF
    assert env.send_usb(0xA2, bytes(bad_cfg)) == [(0xA2, b"\x01")]

    bad_reserved = bytearray(cfg_0b13)
    struct.pack_into("<H", bad_reserved, 32, 1)
    struct.pack_into("<H", bad_reserved, 34, env.crc16_native(bytes(bad_reserved[:34])))
    assert env.send_usb(0xA2, bytes(bad_reserved)) == [(0xA2, b"\x01")]
    print("[PASS] USB if1 0x77/0xA0/0xA1/0xA2 + DataFlash page CRC preservation")

    # 3. Reboot into 0B13: RAM-assembled 198B RMAP, SAME_BDADDR, LED OFF, DZ + INV_LY + SHARE_STAR
    env.df_read_ret = 1
    env.boot()
    assert env.sim.r8(0x20003A3C + 4) == 2
    assert env.sim.r8(0x20003A3C + 36) == 2
    env.df_read_ret = 0
    env.boot()
    assert env.sim.r32(0x2000DC1C) == 0x2000
    assert env.sim.read_bytes(0x200097C0, 6) == env.bd_addr_src
    assert env.sim.read_bytes(0x20009774, 7) == bytes.fromhex("025e04130b2305")
    assert env.sim.read_bytes(0x20009470, 9) == b"5.23.6.0\x00"
    assert env.sim.read_bytes(0x2000985C, 4) == b"1914"
    rmap_va, rmap_len = env.sim.r32(0x20009584), env.sim.r16(0x200097B0)
    assert rmap_va == 0x20003808 and rmap_len == 198
    assert parse_hid_report_map(env.sim.read_bytes(rmap_va, rmap_len)) == ({1: 16 * 8}, {3: 64})
    assert_xbox_hid_semantics(env.sim.read_bytes(rmap_va, rmap_len), "0b13")
    assert (env.sim.r16(0x200024AA), env.sim.r16(0x200024CA), env.sim.r16(0x2000251A)) == (0x4645, 0x4645, 0x4641)
    assert env.led_gpios == [(7, 0)] and not env.led_blinks

    p_dz = env.call_input(1 << 16, lx=0x8800, ly=0x0000, trig_8b=0x0020)
    lx16, ly16, _, _, lt10, _ = struct.unpack_from("<HHHHHH", p_dz, 1)
    assert lx16 == 0x8000 and ly16 == 0xFFFF and lt10 == 0 and p_dz[16] == 1
    p_negative = env.call_input(0, lx=0, ly=0x8000, rx=0x8000, ry=0x8000)
    assert struct.unpack_from("<H", p_negative, 1)[0] == 0x0000
    p_0b13_remap = env.call_input(1 << 25)
    assert struct.unpack_from("<H", p_0b13_remap, 14)[0] & 1
    print("[PASS] Profile 0B13 (RAM 198B RMAP, SAME_BDADDR, LED OFF, DZ/INV_LY/SHARE_STAR)")

    # 4. Rumble merge + gain test (LT=80 -> merged into L=80 -> 50% gain = 40; LT=0)
    env.sim.w8(0x20009B2D, 1)
    env.sim.write_bytes(0x200097D0, b"\x00" * 8)
    pdata, plen = 0x2000E000, 0x2000E040
    env.sim.write_bytes(pdata, bytes([0x0C, 80, 60, 0, 0, 10, 0, 0]))
    env.sim.w16(plen, 8)
    env.sim.w32(SP_INIT + 44, SENTINEL)
    env.sim.x = [0] * 32
    saved_regs = (8, 9, *range(18, 28))
    saved_values = {reg: (0xA5A50000 | reg) for reg in saved_regs}
    for reg, value in saved_values.items():
        env.sim.x[reg] = value
    for reg, off in ((8, 40), (9, 36), (18, 32), (19, 28), (20, 24)):
        env.sim.w32(SP_INIT + off, saved_values[reg])
    env.sim.x[2], env.sim.x[3] = SP_INIT, GP_INIT
    env.sim.x[8], env.sim.x[10], env.sim.x[14] = pdata, 3, plen
    assert env.sim.run_until(0x000126FC, {SENTINEL}) == SENTINEL
    assert env.sim.x[2] == SP_INIT + 48 and env.sim.x[10] == 0
    assert {reg: env.sim.x[reg] for reg in saved_regs} == saved_values

    pwm = [0, 0, 0, 0]
    ticks = []
    for _ in range(7):
        env.sim.x = [0] * 32
        env.sim.x[1], env.sim.x[2], env.sim.x[3] = SENTINEL, SP_INIT, GP_INIT
        pc = 0x000151A4
        for _ in range(16):
            hit = env.sim.run_until(pc, {SENTINEL, 0x200051A8})
            if hit == SENTINEL:
                break
            pwm[env.sim.x[10]] = env.sim.x[11]
            pc = env.sim.x[1]
        ticks.append(tuple(pwm))
    assert ticks[0] == (100, 100, 0, 0), f"Unexpected kick PWM: {ticks[0]}"
    assert ticks[6] == (64, 76, 0, 0), f"Unexpected curved PWM: {ticks[6]}"
    print("[PASS] Rumble MERGE_GRIP + 50% L-gain (kick 100/100, curved L=64, R=76, LT=0, RT=0)")

    # 5. Profile 0 (DInput) 1:1 parity + stock GAP name + BLE rumble
    cfg_di = env.pack_cfg(profile=0, led_mode=1, paddles=(0x2000, 0, 0, 0))
    assert env.send_usb(0xA2, cfg_di) == [(0xA2, b"\x00")]
    env.sim.write_bytes(0x20009470, b"1.0.1\x00")
    env.sim.write_bytes(0x2000985C, b"85HF")
    env.boot()
    assert env.sim.read_bytes(0x20009774, 7) == bytes([0x01, 0xC8, 0x2D, 0x67, 0x20, 0x10, 0x01])
    assert env.sim.read_bytes(0x20009470, 6) == b"1.0.1\x00"
    assert env.sim.read_bytes(0x2000985C, 4) == b"85HF"
    assert env.sim.r32(0x20009584) == 0x00037850 and env.sim.r16(0x200097B0) == 127
    assert env.ggs_calls == [(0, b"8BitDo Ultimate 3C+")] and not env.gap_calls
    assert not env.led_blinks and not env.led_gpios
    assert (env.sim.r16(0x200024AA), env.sim.r16(0x200024CA), env.sim.r16(0x2000251A)) == (0x466D, 0x466D, 0x467D)
    p_di = env.call_input((1 << 13) | (1 << 9) | (1 << 25) | (1 << 30), sticks_8b=0x44332211, trig_8b=0x6655)
    assert p_di[:11] == bytes([0x01, 0x00, 0x11, 0x22, 0x33, 0x44, 0x66, 0x55, 0x01, 0x03, 0x02])
    assert p_di[14] == 0xE3
    p_di_remap = env.call_input(1 << 25)
    assert struct.unpack_from("<I", p_di_remap, 8)[0] == 1
    stock_sim = RV32Sim(orig_bin)

    def call_stock_dinput(btns, sticks_8b=0x80808080, trig_8b=0, remaps=None):
        stock_sim.reset_ram()
        if remaps:
            for rva, mask in remaps.items():
                stock_sim.w32(rva, mask)
        stock_sim.x = [0] * 32
        stock_sim.x[1], stock_sim.x[2], stock_sim.x[3] = SENTINEL, SP_INIT, GP_INIT
        stock_sim.x[10], stock_sim.x[11], stock_sim.x[12] = btns, sticks_8b, trig_8b
        stock_sim.run_until(0x200037FE, {SENTINEL}, max_steps=3000)
        return stock_sim.read_bytes(0x2000DC2C, 31)

    remap_map = {0x2000DC28: 0x2000, 0x2000DC1C: 0x0040, 0x2000DC24: 0x4000, 0x2000DC20: 0x8000}
    for rva, mask in remap_map.items():
        env.sim.w32(rva, mask)
    test_btns = [n << 6 for n in range(16)] + [1 << n for n in range(32)] + [0x4000, 0x8000, 0xC000]
    for trig in (0x0000, 0x0404, 0x0505, 0x6655, 0xFFFF):
        for btns in test_btns:
            expected = call_stock_dinput(btns, sticks_8b=0x44332211, trig_8b=trig, remaps=remap_map)
            actual = env.call_input(btns, sticks_8b=0x44332211, trig_8b=trig)
            assert actual == expected, f"DInput stock mismatch btns=0x{btns:08X} trig=0x{trig:04X}: actual={actual.hex()} expected={expected.hex()}"
    for rva in remap_map:
        env.sim.w32(rva, 0)
    env.sim.w8(0x20009B2D, 1)
    env.sim.write_bytes(0x200097D0, b"\x00" * 8)
    env.sim.write_bytes(pdata, bytes([255, 128, 0, 0]))
    env.sim.w16(plen, 4)
    env.sim.w32(SP_INIT + 44, SENTINEL)
    env.sim.x = [0] * 32
    env.sim.x[2], env.sim.x[3] = SP_INIT, GP_INIT
    env.sim.x[8], env.sim.x[10], env.sim.x[14] = pdata, 5, plen
    assert env.sim.run_until(0x000126FC, {SENTINEL}) == SENTINEL

    pwm = [0, 0, 0, 0]
    ticks = []
    for _ in range(7):
        env.sim.x = [0] * 32
        env.sim.x[1], env.sim.x[2], env.sim.x[3] = SENTINEL, SP_INIT, GP_INIT
        pc = 0x000151A4
        for _ in range(16):
            hit = env.sim.run_until(pc, {SENTINEL, 0x200051A8})
            if hit == SENTINEL:
                break
            pwm[env.sim.x[10]] = env.sim.x[11]
            pc = env.sim.x[1]
        ticks.append(tuple(pwm))
    assert ticks[0] == (100, 100, 0, 0), f"Unexpected DInput kick PWM: {ticks[0]}"
    assert ticks[6] == (100, 70, 0, 0), f"Unexpected DInput curved PWM: {ticks[6]}"
    print("[PASS] Profile 0 DInput (stock PnP/RMAP/name + 1:1 report parity)")

    # 6. Hotkey profile switch (LB+RB+Menu+B -> saves 0B13, waits for release, then schedules TMOS evt 0x2000)
    env.tmos_tasks.clear()
    env.df_read_ret = 1
    for _ in range(119):
        env.call_input(0x0C01 | 0x1000)
        assert not env.reset_called and not env.tmos_tasks
    env.call_input(0x0C01 | 0x1000)
    assert not env.reset_called and not env.tmos_tasks and env.dataflash[32 + 4] == 0
    assert env.sim.r8(0x20003A3C + 37) == 0xFF  # latched until release
    env.call_input(0x0C01 | 0x1000)
    assert env.sim.r8(0x20003A3C + 37) == 0xFF  # no retry while held
    env.call_input(0x0C01 | 0x1000 | (1 << 5))  # extra Y button resets latch
    assert env.sim.r8(0x20003A3C + 37) == 0
    env.df_read_ret = 0
    for _ in range(119):
        env.call_input(0x0C01 | 0x1000)
        assert not env.reset_called and not env.tmos_tasks
    env.call_input(0x0C01 | 0x1000)
    assert env.dataflash[32 + 4] == 1
    assert env.sim.r8(0x20003A3C + 37) == 0xFE and not env.tmos_tasks and not env.reset_called
    env.call_input(0x0C00)  # still holding LB+RB -> must NOT reboot yet
    assert env.sim.r8(0x20003A3C + 37) == 0xFE and not env.tmos_tasks
    env.call_input(0)       # all hotkey buttons released -> schedule TMOS soft reset
    assert env.sim.r8(0x20003A3C + 37) == 0xFD and env.tmos_tasks == [(5, 0x2000, 160)]
    env.call_input(0)       # must not re-schedule
    assert env.tmos_tasks == [(5, 0x2000, 160)]
    env.sim.w8(0x20003A3C + 37, 0)
    print("[PASS] Hotkey LB+RB+Menu+B -> saves 0B13, waits for release, schedules TMOS evt 0x2000")

    # 7. USB 0xAE memory dump (Flash & DataFlash) + 0xA3 factory reset + 0xA4 reboot
    r_flash = env.send_usb(0xAE, struct.pack("<IBB", 0x0003783C, 19, 0))
    assert r_flash[0][0] == 0xAE and r_flash[0][1][4] == 0
    assert r_flash[0][1][5:] == b"8BitDo Ultimate 3C+"
    r_df = env.send_usb(0xAE, struct.pack("<IBB", 0, 16, 1))
    assert r_df[0][0] == 0xAE and r_df[0][1][4] == 0
    assert r_df[0][1][5:] == bytes(range(16))
    env.df_read_ret = 1
    r_df_err = env.send_usb(0xAE, struct.pack("<IBB", 0, 16, 1))
    assert r_df_err == [(0xAE, bytes(4) + b"\x01")]
    env.df_read_ret = 0
    r_bad_kind = env.send_usb(0xAE, struct.pack("<IBB", 0, 16, 2))
    assert r_bad_kind == [(0xAE, bytes(4) + b"\x01")]
    assert env.send_usb(0xA3) == [(0xA3, b"\x00")]
    assert env.dataflash[32 + 4] == 2
    env.tmos_tasks.clear()
    env.reset_called = False
    r_reb = env.send_usb(0xA4)
    assert r_reb == [(0xA4, b"\x00")] and env.tmos_tasks == [(5, 0x2000, 80)]
    # Fire TMOS event 0x2000 -> stock soft_reset (0x000139D8); 0x4000 -> stock BOOT; 0x0000 -> epilogue a0=0
    env.sim.x = [0] * 32
    env.sim.x[2], env.sim.x[3], env.sim.x[8], env.sim.x[11] = SP_INIT, GP_INIT, 0x2000, 0x2000
    assert env.sim.run_until(0x00013C14, {0x000139D8, 0x00013AE2}) == 0x000139D8
    env.sim.x = [0] * 32
    env.sim.x[2], env.sim.x[3], env.sim.x[8], env.sim.x[11] = SP_INIT, GP_INIT, 0x4000, 0x4000
    assert env.sim.run_until(0x00013C14, {0x00013C1C, 0x00013AE2}) == 0x00013C1C
    env.sim.x = [0] * 32
    env.sim.x[2], env.sim.x[3], env.sim.x[8], env.sim.x[11] = SP_INIT, GP_INIT, 0, 0
    assert env.sim.run_until(0x00013C14, {0x00013AE2}) == 0x00013AE2 and env.sim.x[10] == 0
    print("[PASS] USB if1 0xAE (Flash + DataFlash dump), 0xA3 reset, 0xA4 reboot")

    # 7b. Edge cases: RUMBLE_OFF, gain=0, DInput rumble guards, INV_RY + 50% DZ, hotkeys, 0xAE bounds
    def inject_rumble_v2(rpt_id: int, payload: bytes):
        env.sim.w8(0x20009B2D, 1)
        env.sim.write_bytes(0x200097D0, b"\x00" * 8)
        env.sim.write_bytes(pdata, payload)
        env.sim.w16(plen, len(payload))
        env.sim.w32(SP_INIT + 44, SENTINEL)
        saved_regs = (8, 9, *range(18, 28))
        saved_vals = {r: (0xA5A50000 | r) for r in saved_regs}
        env.sim.x = [0] * 32
        for r, v in saved_vals.items():
            env.sim.x[r] = v
        for r, off in ((8, 40), (9, 36), (18, 32), (19, 28), (20, 24)):
            env.sim.w32(SP_INIT + off, saved_vals[r])
        env.sim.x[2], env.sim.x[3] = SP_INIT, GP_INIT
        env.sim.x[8], env.sim.x[10], env.sim.x[14] = pdata, rpt_id, plen
        assert env.sim.run_until(0x000126FC, {SENTINEL}) == SENTINEL
        assert env.sim.x[2] == SP_INIT + 48 and env.sim.x[10] == 0
        assert {r: env.sim.x[r] for r in saved_regs} == saved_vals
        out_pwm = [0, 0, 0, 0]
        env.sim.x = [0] * 32
        env.sim.x[1], env.sim.x[2], env.sim.x[3] = SENTINEL, SP_INIT, GP_INIT
        pc = 0x000151A4
        for _ in range(16):
            hit = env.sim.run_until(pc, {SENTINEL, 0x200051A8})
            if hit == SENTINEL:
                break
            out_pwm[env.sim.x[10]] = env.sim.x[11]
            pc = env.sim.x[1]
        return tuple(out_pwm)

    cfg_off = env.pack_cfg(profile=1, flags=0x02, rumble_mode=2, led_mode=1, dz=(50, 50, 50, 50))
    assert env.send_usb(0xA2, cfg_off) == [(0xA2, b"\x00")]
    env.boot()
    assert inject_rumble_v2(3, bytes([0x0F, 80, 80, 80, 80, 10, 0, 0])) == (0, 0, 0, 0)
    assert inject_rumble_v2(5, bytes([255, 255])) == (0, 0, 0, 0)

    p_dz50 = env.call_input(0, lx=0xA000, ly=0x0000, rx=0x0000, ry=0x0000, trig_8b=0xFF7F)
    lx16, ly16, rx16, ry16, lt10, rt10 = struct.unpack_from("<HHHHHH", p_dz50, 1)
    assert (lx16, ly16, rx16, ry16, lt10, rt10) == (0x8000, 0x0000, 0x0000, 0xFFFF, 0, 1023)

    cfg_zero_gain = env.pack_cfg(profile=0, flags=0x03, rumble_mode=0, led_mode=1, gain=(0, 0, 0, 0), dz=(50, 50, 50, 50))
    assert env.send_usb(0xA2, cfg_zero_gain) == [(0xA2, b"\x00")]
    env.boot()
    assert inject_rumble_v2(3, bytes([0x0F, 90, 90, 90, 90, 10, 0, 0])) == (0, 0, 0, 0)
    assert inject_rumble_v2(5, bytes([255])) == (0, 0, 0, 0)
    assert inject_rumble_v2(5, bytes([0, 0])) == (0, 0, 0, 0)
    p_di_dz = env.call_input(0, sticks_8b=0xFF008000, trig_8b=0xFF7F)
    assert p_di_dz[2:8] == bytes([0x00, 0x80, 0x00, 0x00, 0xFF, 0x00])

    for _ in range(50):
        env.call_input(0x0C01 | 0x1000)
    assert env.sim.r8(0x20003A3C + 37) == 50
    env.call_input(0x0C01 | 0x3000)
    assert env.sim.r8(0x20003A3C + 37) == 0
    for _ in range(10):
        env.call_input(0x0C01 | 0x1000)
    env.call_input(0x0C01 | 0x0010)
    assert env.sim.r8(0x20003A3C + 37) == 1 and env.sim.r8(0x20003A3C + 38) == 2
    env.call_input(0x0C01 | 0x2000)
    assert env.sim.r8(0x20003A3C + 37) == 0

    r_ae0 = env.send_usb(0xAE, struct.pack("<IBB", 0x0003783C, 0, 0))
    assert r_ae0 == [(0xAE, struct.pack("<IB", 0x0003783C, 0))]
    r_ae200 = env.send_usb(0xAE, struct.pack("<IBB", 0x0003783C, 200, 0))
    assert len(r_ae200) == 1 and r_ae200[0][1][4] == 0 and len(r_ae200[0][1]) == 60
    env.sim.strict_align = True
    try:
        assert env.send_usb(0xAE, struct.pack("<IBB", 1, 7, 1)) == [(0xAE, struct.pack("<IB", 1, 0) + bytes(env.dataflash[1:8]))]
        assert env.send_usb(0xA2, cfg_0b13) == [(0xA2, b"\x00")]
        env.call_input(1 << 13, lx=0x4000, ly=0xC000, rx=0x8000, ry=0x8000, trig_8b=0x8040)
    finally:
        env.sim.strict_align = False
    assert env.max_stack < 512, f"Stack too deep: {env.max_stack}B"
    print(f"[PASS] Edge cases (RUMBLE_OFF/gain=0, INV_RY/50% DZ, hotkeys, 0xAE bounds, max_stack={env.max_stack}B)")

    # 7c. MultiV2 2.4G RF ch 2 rumble hook (0x00014D6C), paddle remap bit-clear (0x200036FC) & flags check
    bad_flags = bytearray(cfg_0b13)
    bad_flags[5] = 0x10
    struct.pack_into("<H", bad_flags, 34, env.crc16_native(bytes(bad_flags[:34])))
    assert env.send_usb(0xA2, bytes(bad_flags)) == [(0xA2, b"\x01")]

    # 0xA1 must not mutate g_v2.cfg.crc16 in RAM
    env.sim.w16(0x20003A3C + 34, 0x1234)
    a1_rsp = env.send_usb(0xA1)
    assert len(a1_rsp) == 1 and len(a1_rsp[0][1]) == 36
    assert env.sim.r16(0x20003A3C + 34) == 0x1234

    # v2_paddle_remap @ 0x200036FC: clears raw paddle bit when remapped, keeps when unmapped
    pbtns_va = 0x20010500
    env.sim.w32(0x2000DC1C, 0x2000)  # PR -> A
    env.sim.w32(0x2000DC20, 0)       # PL unmapped
    env.sim.w32(0x2000DC24, 0)       # L4 unmapped
    env.sim.w32(0x2000DC28, 0)       # R4 unmapped
    env.sim.w32(pbtns_va, (1 << 25) | (1 << 30))  # PR + R4 pressed
    env._run(0x200036FC, args=(pbtns_va,))
    assert env.sim.x[10] == 0x2000
    assert env.sim.r32(pbtns_va) == (1 << 30), "Remapped PR bit must be cleared, unmapped R4 kept"

    # HOOK_RF_RMB @ 0x00014D6C: 0x03 -> 4-ch rumble, 00 08 -> stock xinput, len==0 / short -> epilogue
    def call_rf_rumble_hook(pkt: bytes):
        buf_va = 0x20010540
        if pkt:
            env.sim.write_bytes(buf_va, pkt)
        saved_regs = (8, 9, *range(18, 28))
        saved_vals = {r: (0xA5A50000 | r) for r in saved_regs}
        saved_vals[8] = buf_va
        saved_vals[9] = 1
        env.sim.x = [0] * 32
        for r, v in saved_vals.items():
            env.sim.x[r] = v
        env.sim.x[1] = SENTINEL
        env.sim.x[2] = SP_INIT
        env.sim.x[3] = GP_INIT
        env.sim.x[10] = buf_va
        env.sim.x[11] = len(pkt)
        hit = env.sim.run_until(0x00014D6C, {0x00014D76, 0x00014DCE}, max_steps=10000)
        assert env.sim.x[2] == SP_INIT
        assert {r: env.sim.x[r] for r in saved_regs} == saved_vals
        return hit

    cfg_rf = env.pack_cfg(profile=2, rumble_mode=0, gain=(50, 100, 100, 50))
    assert env.send_usb(0xA2, cfg_rf) == [(0xA2, b"\x00")]
    env.boot()
    env.sim.w8(0x20009B2D, 1)
    env.sim.write_bytes(0x200097D0, b"\x00" * 8)
    assert call_rf_rumble_hook(b"") == 0x00014DCE
    assert call_rf_rumble_hook(bytes([0x00, 0x08, 0, 100])) == 0x00014DCE  # len < 5
    assert call_rf_rumble_hook(bytes([0x00, 0x08, 0, 100, 80, 0, 0, 0])) == 0x00014D76
    assert env.sim.x[10] == 0x20010540
    assert call_rf_rumble_hook(bytes([0x03, 0x0F, 40, 80, 60, 70, 10, 0, 0])) == 0x00014DCE
    pwm = [0, 0, 0, 0]
    ticks = []
    for _ in range(7):
        env.sim.x = [0] * 32
        env.sim.x[1], env.sim.x[2], env.sim.x[3] = SENTINEL, SP_INIT, GP_INIT
        pc = 0x000151A4
        for _ in range(16):
            hit = env.sim.run_until(pc, {SENTINEL, 0x200051A8})
            if hit == SENTINEL:
                break
            pwm[env.sim.x[10]] = env.sim.x[11]
            pc = env.sim.x[1]
        ticks.append(tuple(pwm))
    assert ticks[0] == (100, 100, 80, 80), f"Unexpected 2.4G RF kick PWM: {ticks[0]}"
    assert ticks[6] == (58, 82, 36, 36), f"Unexpected 2.4G RF curved PWM: {ticks[6]}"

    # Permanent LED_OFF hook @ 0x00010334
    for lmode, want_a1 in ((2, 0), (1, 1)):
        env.sim.w8(0x20003A3C + 7, lmode)
        env.sim.x = [0] * 32
        env.sim.x[2], env.sim.x[3], env.sim.x[10], env.sim.x[11] = SP_INIT, GP_INIT, 7, 1
        assert env.sim.run_until(0x00010334, {0x00010338}) == 0x00010338
        assert env.sim.x[11] == want_a1 and env.sim.x[15] == 1

    # BLE disconnect hook @ 0x00012884: HCI 0x13/0x08 -> resume advertising (0x128A6), 0x15 -> shutdown (0x1288C)
    for reason, want_pc in ((0x13, 0x000128A6), (0x15, 0x0001288C), (0x08, 0x000128A6)):
        env.sim.x = [0] * 32
        env.sim.x[2], env.sim.x[3], env.sim.x[8] = SP_INIT, GP_INIT, reason
        assert env.sim.run_until(0x00012884, {0x0001288C, 0x000128A6}) == want_pc

    # DInput 8-bit stick symmetry (INV_LY: 0x80->0x80, 0x7F->0x81, 0x81->0x7F)
    cfg_sym = env.pack_cfg(profile=0, flags=0x01, led_mode=1)
    assert env.send_usb(0xA2, cfg_sym) == [(0xA2, b"\x00")]
    env.boot()
    assert env.call_input(0, sticks_8b=0x80808080)[3] == 0x80
    assert env.call_input(0, sticks_8b=0x80807F80)[3] == 0x81
    assert env.call_input(0, sticks_8b=0x80808180)[3] == 0x7F

    # Boot sync_paddles_to_ram clears stale non-zero RAM slots even without HidEmu_Init
    env.sim.w32(0x2000DC1C, 0x2000)
    env._run(0x00013666, stop_va=0x0001366C)
    assert env.sim.r32(0x2000DC1C) == 0

    print("[PASS] MultiV2 RF ch 2 4-ch rumble hook, v2_paddle_remap bit-clear & flags/0xA1 guards")

    # 8. Native 4-ch rumble oscillogram regression on v2 defaults (0B22)
    run_rumble_oscillograms(RV32Sim(fw), show=show_osc, curved=True)
    print("[PASS] All 4 rumble oscillograms passed on v2")

    # 9. Flasher simulation with 52-sector (212992 B) v2 .dat
    hdr_v2 = bytearray(hdr)
    struct.pack_into("<I", hdr_v2, 8, len(fw))
    enc_v2 = encrypt_dat(bytes(hdr_v2), fw, seed)
    sec_v2 = [DatSection(102, 0x6000, len(fw), 0x2066, 0, 79, 0, enc_v2[28:])]
    tr = MockBootloaderTransport()
    st = BootloaderClient(tr, sleep_fn=lambda _: None).flash_sections(sec_v2)
    assert tr.finished and st["written_sectors"] == 52 and st["total_bytes"] == 0x34000
    print("[PASS] BootloaderClient flashed 52-sector v2 .dat (212992 B)")

    print("\nALL V2 MULTI-PROFILE & USB PROTOCOL TESTS PASSED")


if __name__ == "__main__":
    run_all()
