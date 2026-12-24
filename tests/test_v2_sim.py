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

G_V2 = 0x20003880
G_V2_END = G_V2 + 76
OFF_PERSIST_SEQ = 4
OFF_CFG = 8
OFF_CFG_PROFILE = OFF_CFG + 4
OFF_CFG_FLAGS = OFF_CFG + 5
OFF_CFG_RMODE = OFF_CFG + 6
OFF_CFG_LMODE = OFF_CFG + 7
OFF_CFG_CRC = OFF_CFG + 34
OFF_BD_ADDR = 44
OFF_ACTIVE_PROFILE = 64
OFF_ACTIVE_SLOT = 65
OFF_HOTKEY_TICKS = 66
OFF_HOTKEY_TARGET = 67
OFF_DISC_STREAK = 68
OFF_BLE_CONNECTED = 69
OFF_TMOS_ACTION = 70
OFF_RUMBLE_MIRRORED = 71

PERSIST_MAGIC = 0x32503842
PERSIST_SLOT_A = 0x0400
PERSIST_SLOT_B = 0x0500


class V2Env:
    def __init__(self, fw: bytes):
        self.fw = fw
        self.sim = RV32Sim(fw)
        self.dataflash = bytearray(b"\xFF" * 0x8000)
        self.bd_addr_src = bytes([0x10, 0x22, 0x33, 0xD8, 0x17, 0xE4])
        self.gap_calls: list[tuple[int, bytes]] = []
        self.ggs_calls: list[tuple[int, bytes]] = []
        self.led_blinks: list[tuple[int, int, int, int]] = []
        self.led_presets: list[tuple[int, int]] = []
        self.led_gpios: list[tuple[int, int]] = []
        self.tmos_tasks: list[tuple[int, int, int]] = []
        self.usb_rsps: list[tuple[int, bytes]] = []
        self.nv27_saves: list[bytes] = []
        self.rumble_calls: list[tuple[int, ...]] = []
        self.stop_rumble_calls = 0
        self.factory_wipe_calls = 0
        self.df_erases: list[tuple[int, int]] = []
        self.df_writes: list[tuple[int, int]] = []
        self.is_pairing = 0
        self.reset_called = False
        self.df_read_ret = 0
        self.df_read_fail_offs: set[int] = set()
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

    def pack_persist(self, seq: int, cfg_bytes: bytes, bd_addrs=(b"\x00" * 6,) * 3) -> bytes:
        assert len(cfg_bytes) == 36
        bd_blob = b"".join(bd_addrs)
        assert len(bd_blob) == 18
        body = struct.pack("<II", PERSIST_MAGIC, seq) + cfg_bytes + bd_blob
        assert len(body) == 62
        return body + struct.pack("<H", self.crc16_native(body))

    def _run(self, start_va: int, args=(), stop_va: int | None = None, max_steps=50000, allowed_writes=None, extra_mocks=None):
        mocks = {
            0x00013864: self._mock_load_bd_addr,
            0x0001385A: self._mock_save_nv27,
            0x00012A00: self._mock_is_pairing,
            0x000141C6: self._mock_df_read,
            0x000141EE: self._mock_df_erase,
            0x00014294: self._mock_df_write,
            0x0001A3D4: self._mock_ggs_set,
            0x000322D4: self._mock_gaprole_set,
            0x00010514: self._mock_led_blink,
            0x000103D6: self._mock_led_preset,
            0x00010334: self._mock_led_gpio,
            0x000144B8: self._mock_vendor_rsp,
            0x00014C3E: self._mock_factory_wipe,
            0x0001517E: self._mock_stop_rumble,
            0x00015BAC: self._mock_tmos_start,
            0x000139D8: self._mock_sys_reset,
        }
        if extra_mocks:
            mocks.update(extra_mocks)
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

    def _mock_save_nv27(self):
        self.nv27_saves.append(self.sim.read_bytes(self.sim.x[10], 6))

    def _mock_is_pairing(self):
        self.sim.x[10] = self.is_pairing

    def _mock_df_read(self):
        assert self.sim.x[13] == 0, f"DataFlash flag a3 != 0: {self.sim.x[13]}"
        off, dst, n = self.sim.x[10], self.sim.x[11], self.sim.x[12]
        assert (dst & 3) == 0, f"Unaligned DataFlash read dst: 0x{dst:08X}"
        assert (off & 3) == 0 and (n & 3) == 0, f"Unaligned DataFlash read off=0x{off:X} n={n}"
        if self.df_read_ret or off in self.df_read_fail_offs or off < 0 or off + n > len(self.dataflash):
            self.sim.x[10] = self.df_read_ret or 1
            return
        self.sim.write_bytes(dst, bytes(self.dataflash[off : off + n]))
        self.sim.x[10] = 0

    def _mock_df_erase(self):
        assert self.sim.x[12] == 0, f"DataFlash_Erase flag a2 != 0: {self.sim.x[12]}"
        off, n = self.sim.x[10], self.sim.x[11]
        self.df_erases.append((off, n))
        if self.df_erase_ret or off < 0 or off + n > len(self.dataflash):
            self.sim.x[10] = self.df_erase_ret or 1
            return
        self.dataflash[off : off + n] = b"\xFF" * n
        self.sim.x[10] = 0

    def _mock_df_write(self):
        assert self.sim.x[13] == 0, f"DataFlash flag a3 != 0: {self.sim.x[13]}"
        off, src, n = self.sim.x[10], self.sim.x[11], self.sim.x[12]
        assert (src & 3) == 0, f"Unaligned DataFlash write src: 0x{src:08X}"
        self.df_writes.append((off, n))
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

    def _mock_led_preset(self):
        self.led_presets.append((self.sim.x[10], self.sim.x[11]))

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

    def _mock_rumble_4ch(self):
        self.rumble_calls.append(tuple(self.sim.x[10 + i] for i in range(7)))

    def _mock_stop_rumble(self):
        self.stop_rumble_calls += 1

    def _mock_factory_wipe(self):
        self.factory_wipe_calls += 1

    def boot(self, boot_mode: int = 1):
        self.sim.reset_ram()
        self.sim.w8(0x200097BF, boot_mode)
        self.sim.w8(0x200097C7, 0x05)
        self.gap_calls.clear()
        self.ggs_calls.clear()
        self.led_blinks.clear()
        self.led_presets.clear()
        self.led_gpios.clear()
        self.tmos_tasks.clear()
        self.reset_called = False
        boot_writes = [
            (SP_INIT - 0x600, SP_INIT),
            (G_V2, G_V2_END),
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
        name_writes = [(SP_INIT - 0x600, SP_INIT), (G_V2, G_V2_END)]
        self._run(0x00013666, stop_va=0x0001366C, allowed_writes=boot_writes)
        self._run(0x00012A72, args=(0, 19, 0x0003783C), stop_va=0x00012A76, allowed_writes=name_writes)

    def call_input(self, btns, sticks_8b=0x80808080, trig_8b=0, lx=0x8000, ly=0x8000, rx=0x8000, ry=0x8000, mock_rumble=False):
        self.sim.w32(0x20009AFC, (ly << 16) | lx)
        self.sim.w32(0x20009AF8, (ry << 16) | rx)
        input_writes = [
            (SP_INIT - 0x600, SP_INIT),
            (G_V2, G_V2_END),
            (0x20009B3C, 0x20009B3D),
            (0x2000DC2C, 0x2000DC2C + 31),
        ]
        if self.sim.r8(G_V2 + 72):
            input_writes.append((0x2000DC1C, 0x2000DC2C))
        extra = {0x0001531C: self._mock_rumble_4ch} if mock_rumble else None
        self._run(0x200037FE, args=(btns, sticks_8b, trig_8b), allowed_writes=input_writes, extra_mocks=extra)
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
            0x000103D6: self._mock_led_preset,
            0x00012A00: self._mock_is_pairing,
            0x000141C6: self._mock_df_read,
            0x000141EE: self._mock_df_erase,
            0x00014294: self._mock_df_write,
            0x000144B8: self._mock_vendor_rsp,
            0x0001517E: self._mock_stop_rumble,
            0x00015BAC: self._mock_tmos_start,
            0x000139D8: self._mock_sys_reset,
        }
        stops = {SENTINEL} | set(mocks)
        self.sim.min_sp = SP_INIT
        self.sim.allowed_writes = [(SP_INIT - 0x600, SP_INIT + 124), (G_V2, G_V2_END), (0x2000DC1C, 0x2000DC2C)]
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

    def fire_tmos(self, events: int):
        self.reset_called = False
        self.led_presets.clear()
        self.sim.x = [0] * 32
        self.sim.x[1], self.sim.x[2], self.sim.x[3] = SENTINEL, SP_INIT, GP_INIT
        self.sim.x[8], self.sim.x[11] = events, events
        mocks = {
            0x000103D6: self._mock_led_preset,
            0x00012A00: self._mock_is_pairing,
            0x000139D8: self._mock_sys_reset,
        }
        stops = {0x00013AE2, 0x00013C1C} | set(mocks)
        pc = 0x00013C14
        for _ in range(20):
            hit = self.sim.run_until(pc, stops, max_steps=10000)
            if hit in (0x00013AE2, 0x00013C1C):
                return hit, self.sim.x[10]
            if hit == 0x000139D8:
                self.reset_called = True
                return hit, self.sim.x[10]
            mocks[hit]()
            pc = self.sim.x[1]
        raise RuntimeError("Too many TMOS mock calls")


def run_all():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    show_osc = "-q" not in sys.argv
    stock_dat = find_stock_dat()
    seed = load_seed_table(str(ROOT / "r79_masks.json"))
    hdr, orig_bin = decrypt_dat(str(stock_dat), seed)
    fw, meta = apply_v2_patch(orig_bin)
    assert len(fw) == 0x38000
    assert fw[0x374A:0x3802] == orig_bin[0x374A:0x3802], "v2 overwrote live stock highcode"

    env = V2Env(fw)
    env.dataflash[0:32] = bytes(range(32))
    stock_p0 = bytes(env.dataflash[0:256])

    # 1. Default boot (empty DataFlash -> defaults to 0B22, BT white LED 3 blinks + TMOS 0x2000)
    env.boot(boot_mode=1)
    assert env.sim.read_bytes(0x200097C0, 6) == bytes([0x90, 0x22, 0x33, 0xD8, 0x17, 0xE4])
    assert env.sim.read_bytes(0x20009774, 7) == bytes.fromhex("025e04220b1305")
    assert env.sim.read_bytes(0x20009470, 9) == b"5.23.6.0\x00"
    assert env.sim.read_bytes(0x2000985C, 4) == b"1797"
    assert env.sim.r8(0x200097A0) == 0x03
    rmap_va, rmap_len = env.sim.r32(0x20009584), env.sim.r16(0x200097B0)
    assert rmap_len == 233
    assert parse_hid_report_map(env.sim.read_bytes(rmap_va, rmap_len)) == ({1: 19 * 8}, {3: 64})
    assert_xbox_hid_semantics(env.sim.read_bytes(rmap_va, rmap_len), "0b22")
    assert (env.sim.r16(0x200024AA), env.sim.r16(0x200024CA), env.sim.r16(0x2000251A)) == (0x4651, 0x4651, 0x464D)
    assert env.ggs_calls == [(0, b"Xbox Wireless Controller")]
    assert len(env.gap_calls) == 2 and env.gap_calls[1][1][2:] == b"Xbox Wireless Controller"
    assert env.led_blinks == [(1, 3, 50, 320)] and not env.led_gpios
    assert env.sim.r8(G_V2 + OFF_TMOS_ACTION) == 1
    assert env.tmos_tasks == [(5, 0x2000, 3 * 320 + 400)]

    # TMOS 0x2000 restores stock white preset (4 normal, 16 pairing) when !ble_connected
    env.is_pairing = 0
    hit, rem = env.fire_tmos(0x2000)
    assert hit == 0x00013AE2 and rem == 0 and env.led_presets == [(1, 4)]
    assert env.sim.r8(G_V2 + OFF_TMOS_ACTION) == 0

    env.sim.w8(G_V2 + OFF_TMOS_ACTION, 1)
    env.is_pairing = 1
    hit, rem = env.fire_tmos(0x2000)
    assert hit == 0x00013AE2 and rem == 0 and env.led_presets == [(1, 16)]
    env.is_pairing = 0

    # BT switch + wired USB active (RAM_BOOT_MODE=1, [0x20009B28]=3): TMOS 0x2000 restores solid white preset 1
    env.sim.w8(0x200097BF, 1)
    env.sim.w32(0x20009B28, 3)
    env.sim.w8(G_V2 + OFF_TMOS_ACTION, 1)
    env.led_presets.clear()
    hit, rem = env.fire_tmos(0x2000)
    assert hit == 0x00013AE2 and rem == 0 and env.led_presets == [(1, 1)]
    # HidEmu name hook must not start BT blink when USB is active
    env.led_blinks.clear()
    env.tmos_tasks.clear()
    env._run(0x00012A72, args=(0, 19, 0x0003783C), stop_va=0x00012A76, allowed_writes=[(SP_INIT - 0x600, SP_INIT), (G_V2, G_V2_END)])
    assert not env.led_blinks and not env.tmos_tasks and env.sim.r8(G_V2 + OFF_TMOS_ACTION) == 0
    env.sim.w32(0x20009B28, 0)

    # When connected before timeout, HOOK_BLE_CONN clears tmos_action & disc_streak, sets ble_connected
    env.led_presets.clear()
    env.sim.w8(G_V2 + OFF_TMOS_ACTION, 1)
    env.sim.w8(G_V2 + OFF_DISC_STREAK, 3)
    env.sim.w8(G_V2 + OFF_BLE_CONNECTED, 0)
    env._run(0x00012982, args=(1, 1), stop_va=0x00012986)
    assert env.sim.r8(G_V2 + OFF_DISC_STREAK) == 0
    assert env.sim.r8(G_V2 + OFF_BLE_CONNECTED) == 1
    assert env.sim.r8(G_V2 + OFF_TMOS_ACTION) == 0
    assert env.led_presets == [(1, 1)]
    env.sim.w8(G_V2 + OFF_TMOS_ACTION, 1)
    hit, rem = env.fire_tmos(0x2000)
    assert hit == 0x00013AE2 and rem == 0 and not env.led_presets

    # USB/2.4G boot (boot_mode == 2): HidEmu_Init must NOT start white LED blink or tmos_action
    env.boot(boot_mode=2)
    assert not env.led_blinks and not env.tmos_tasks and env.sim.r8(G_V2 + OFF_TMOS_ACTION) == 0
    env.boot(boot_mode=1)

    p_0b22 = env.call_input(1 << 30, lx=0x1234, ly=0x5678, rx=0x9ABC, ry=0xDEF0, trig_8b=0xFF80)
    assert struct.unpack("<BHHHHHHBHB", p_0b22[:17]) == (1, 0x1234, 0x5678, 0x9ABC, 0xDEF0, 514, 1023, 0, 0, 0)
    assert p_0b22[17:20] == b"\x00\x00\x01"
    env.sim.w32(0x2000DC1C, 0x2000)
    p_0b22_remap = env.call_input(1 << 25)
    assert struct.unpack_from("<H", p_0b22_remap, 14)[0] & 1 and p_0b22_remap[19] == 0
    # Paddle chaining prevention: PR -> L4 (1<<21), L4 -> A (1<<13); PR alone must NOT chain into A or P3!
    env.sim.w32(0x2000DC1C, 1 << 21)
    env.sim.w32(0x2000DC24, 1 << 13)
    p_chain = env.call_input(1 << 25)
    assert (struct.unpack_from("<H", p_chain, 14)[0] & 1) == 0 and p_chain[19] == 0
    env.sim.w32(0x2000DC1C, 0)
    env.sim.w32(0x2000DC24, 0)
    print("[PASS] Boot defaults -> 0B22 (233B RMAP, white LED blink/TMOS/USB-guard, paddles, no chaining)")

    # 2. USB if1: A/B PersistV2 (0x400 <-> 0x500), ZERO writes to page 0!
    assert env.send_usb(0x77) == [(0x77, b"")]
    assert env.send_usb(0xA0) == [(0xA0, bytes([ord("8"), ord("B"), 1, 2, 36, 1]))]
    rsps = env.send_usb(0xA1)
    assert len(rsps) == 1 and rsps[0][0] == 0xA1 and len(rsps[0][1]) == 36

    env.df_erases.clear()
    env.df_writes.clear()
    cfg_0b13 = env.pack_cfg(
        profile=1,
        flags=0x01 | 0x04 | 0x08,  # INV_LY | SHARE_STAR | SAME_BDADDR
        rumble_mode=1,             # MIRROR_TRIG
        led_mode=2,                # OFF
        gain=(50, 100, 100, 100),
        dz=(10, 0, 20, 0),
        paddles=(0x2000, 0, 0, 0),
    )
    assert env.send_usb(0xA2, cfg_0b13) == [(0xA2, b"\x00")]
    assert bytes(env.dataflash[0:256]) == stock_p0, "Page 0 must NEVER be modified!"
    assert env.df_erases == [(PERSIST_SLOT_A, 256)] and env.df_writes == [(PERSIST_SLOT_A, 64)]
    assert struct.unpack_from("<II", env.dataflash, PERSIST_SLOT_A) == (PERSIST_MAGIC, 1)
    assert env.sim.r32(0x2000DC1C) == 0x2000

    # Second write alternates to slot B (0x500) with seq=2
    assert env.send_usb(0xA2, cfg_0b13) == [(0xA2, b"\x00")]
    assert bytes(env.dataflash[0:256]) == stock_p0
    assert env.df_erases[-1] == (PERSIST_SLOT_B, 256) and env.df_writes[-1] == (PERSIST_SLOT_B, 64)
    assert struct.unpack_from("<II", env.dataflash, PERSIST_SLOT_B) == (PERSIST_MAGIC, 2)

    # Bad CRC / bad reserved rejected
    bad_cfg = bytearray(cfg_0b13)
    bad_cfg[-1] ^= 0xFF
    assert env.send_usb(0xA2, bytes(bad_cfg)) == [(0xA2, b"\x01")]
    bad_reserved = bytearray(cfg_0b13)
    struct.pack_into("<H", bad_reserved, 32, 1)
    struct.pack_into("<H", bad_reserved, 34, env.crc16_native(bytes(bad_reserved[:34])))
    assert env.send_usb(0xA2, bytes(bad_reserved)) == [(0xA2, b"\x01")]
    print("[PASS] USB if1 0x77/0xA0/0xA1/0xA2 + A/B PersistV2 (0x400<->0x500, p0 untouched)")

    # 3. Legacy migration test (p0[32..67] -> loaded when A/B empty)
    env_mig = V2Env(fw)
    env_mig.dataflash[0:32] = bytes(range(32))
    legacy_cfg = env_mig.pack_cfg(profile=1, flags=0x04, led_mode=1)
    env_mig.dataflash[32:68] = legacy_cfg
    env_mig.boot()
    assert env_mig.sim.r8(G_V2 + OFF_ACTIVE_PROFILE) == 1
    assert env_mig.sim.r8(G_V2 + OFF_CFG_FLAGS) == 0x04
    assert env_mig.sim.r32(G_V2 + OFF_PERSIST_SEQ) == 0
    assert env_mig.sim.r8(G_V2 + OFF_ACTIVE_SLOT) == 1
    # Corrupt slot B after seq=2 -> falls back to slot A (seq=1)
    env.dataflash[PERSIST_SLOT_B + 10] ^= 0xFF
    env.boot()
    assert env.sim.r32(G_V2 + OFF_PERSIST_SEQ) == 1 and env.sim.r8(G_V2 + OFF_ACTIVE_SLOT) == 0
    # Restore clean slot B for next checks
    env.dataflash[PERSIST_SLOT_B + 10] ^= 0xFF
    print("[PASS] PersistV2 legacy migration + corrupt-slot A/B fallback")

    # H5 (gamepad): transient read failure on A, B, both, and legacy 32; hotkey syncs RUMBLE_OFF from disk
    for fail_mode in ("both", "A", "B"):
        env_h5 = V2Env(fw)
        env_h5.boot()
        bd0 = bytes([0x11, 0x22, 0x33, 0xD8, 0x17, 0xE4])
        bd1 = bytes([0x51, 0x22, 0x33, 0xD8, 0x17, 0xE4])
        bd2 = bytes([0x91, 0x22, 0x33, 0xD8, 0x17, 0xE4])
        cfg_a = env_h5.pack_cfg(profile=0, led_mode=1)
        cfg_b = env_h5.pack_cfg(profile=1, rumble_mode=2, led_mode=1)  # RUMBLE_OFF on disk
        env_h5.dataflash[PERSIST_SLOT_A : PERSIST_SLOT_A + 64] = env_h5.pack_persist(1, cfg_a, (bd0, bd1, bd2))
        env_h5.dataflash[PERSIST_SLOT_B : PERSIST_SLOT_B + 64] = env_h5.pack_persist(2, cfg_b, (bd0, bd1, bd2))
        if fail_mode == "both":
            env_h5.df_read_ret = 1
        elif fail_mode == "A":
            env_h5.df_read_fail_offs = {PERSIST_SLOT_A}
        else:
            env_h5.df_read_fail_offs = {PERSIST_SLOT_B}
        env_h5.boot()
        env_h5.df_erases.clear()
        cfg_new = env_h5.pack_cfg(profile=0, flags=0x04, led_mode=1)
        assert env_h5.send_usb(0xA2, cfg_new) == [(0xA2, b"\x02")]
        assert env_h5.df_erases == []
        env_h5.df_read_ret = 0
        env_h5.df_read_fail_offs.clear()
        if fail_mode == "both":
            # 0xA1 must recover real config from disk when persist_io_err == 1
            r_a1 = env_h5.send_usb(0xA1)
            assert len(r_a1) == 1 and r_a1[0][0] == 0xA1 and r_a1[0][1] == cfg_b
            # Hotkey after sync sees ble_profile=1 already on disk (0 erases, 0 rumble!)
            env_h5.rumble_calls.clear()
            for _ in range(120):
                env_h5.call_input(0x0C01 | 0x1000, mock_rumble=True)  # B -> profile 1 (already on disk)
            assert env_h5.df_erases == [] and env_h5.rumble_calls == []
            assert env_h5.sim.r8(G_V2 + OFF_CFG_RMODE) == 2 and env_h5.sim.r8(G_V2 + OFF_HOTKEY_TICKS) == 0xFE
        assert env_h5.send_usb(0xA2, cfg_new) == [(0xA2, b"\x00")]
        env_h5.boot()
        assert env_h5.sim.r8(G_V2 + OFF_ACTIVE_PROFILE) == 0
        assert env_h5.sim.r8(G_V2 + OFF_CFG_FLAGS) == 0x04
        assert env_h5.sim.read_bytes(G_V2 + OFF_BD_ADDR, 18) == bd0 + bd1 + bd2

    env_leg_gp = V2Env(fw)
    env_leg_gp.dataflash[32:68] = env_leg_gp.pack_cfg(profile=1, flags=0x04, led_mode=1)
    env_leg_gp.df_read_fail_offs = {32}
    env_leg_gp.boot()
    assert env_leg_gp.send_usb(0xA2, env_leg_gp.pack_cfg(profile=0, led_mode=1)) == [(0xA2, b"\x02")]
    env_leg_gp.df_read_fail_offs.clear()
    assert env_leg_gp.send_usb(0xA2, env_leg_gp.pack_cfg(profile=0, led_mode=1)) == [(0xA2, b"\x00")]
    print("[PASS] Stage 2 gamepad H5 (A/B/both/legacy I/O recovery + bd_addr & RUMBLE_OFF hotkey sync)")

    # 4. Reboot into 0B13: Flash 202B RMAP, SAME_BDADDR, LED OFF, DZ + INV_LY (0x8000->0x8000!) + SHARE_STAR
    env.df_read_ret = 1
    env.boot()
    assert env.sim.r8(G_V2 + OFF_CFG_PROFILE) == 2
    assert env.sim.r8(G_V2 + OFF_ACTIVE_PROFILE) == 2
    env.df_read_ret = 0
    env.boot()
    assert env.sim.r32(0x2000DC1C) == 0x2000
    assert env.sim.read_bytes(0x200097C0, 6) == env.bd_addr_src
    assert env.sim.read_bytes(0x20009774, 7) == bytes.fromhex("025e04130b2305")
    assert env.sim.read_bytes(0x20009470, 9) == b"5.23.6.0\x00"
    assert env.sim.read_bytes(0x2000985C, 4) == b"1914"
    rmap_va, rmap_len = env.sim.r32(0x20009584), env.sim.r16(0x200097B0)
    assert FLASH_BASE <= rmap_va < FLASH_BASE + len(fw) and rmap_len == 202
    assert parse_hid_report_map(env.sim.read_bytes(rmap_va, rmap_len)) == ({1: 16 * 8}, {3: 64})
    assert_xbox_hid_semantics(env.sim.read_bytes(rmap_va, rmap_len), "0b13")
    assert (env.sim.r16(0x200024AA), env.sim.r16(0x200024CA), env.sim.r16(0x2000251A)) == (0x4645, 0x4645, 0x4641)
    assert env.led_gpios == [(7, 0)] and not env.led_blinks

    p_dz = env.call_input(1 << 16, lx=0x8800, ly=0x0000, trig_8b=0x0020)
    lx16, ly16, _, _, lt10, _ = struct.unpack_from("<HHHHHH", p_dz, 1)
    assert lx16 == 0x8000 and ly16 == 0xFFFF and lt10 == 0 and p_dz[16] == 1
    p_center = env.call_input(0, lx=0x8000, ly=0x8000, rx=0x8000, ry=0x8000)
    assert struct.unpack_from("<H", p_center, 3)[0] == 0x8000, "Inverted Y center must be exact 0x8000"
    p_negative = env.call_input(0, lx=0, ly=0x8000, rx=0x8000, ry=0x8000)
    assert struct.unpack_from("<H", p_negative, 1)[0] == 0x0000
    p_0b13_remap = env.call_input(1 << 25)
    assert struct.unpack_from("<H", p_0b13_remap, 14)[0] & 1
    print("[PASS] Profile 0B13 (Flash 202B RMAP, SAME_BDADDR, LED OFF, DZ/INV_LY exact center/SHARE_STAR)")

    # 5. HOOK_GATT (0x12B00) + HOOK_RPTM (0x12B98) + HOOK_MFG (0x120A2)
    def run_gatt_init(prof: int):
        env.sim.w8(G_V2 + OFF_ACTIVE_PROFILE, prof)
        env.sim.w8(0x2000BE74 + 38, 0xAA)
        got_attrs = []
        def mock_reg():
            got_attrs.append((env.sim.x[11], env.sim.x[12]))
            env.sim.x[10] = 0
        def mock_init_cfg():
            env.sim.x[10] = 0
        def mock_reg_rpts():
            env.sim.x[10] = 0
        env._run(
            0x00012B00,
            extra_mocks={
                0x0001D6C8: mock_init_cfg,
                0x0001D628: mock_reg,
                0x00011E8E: mock_init_cfg,
                0x00012334: mock_reg_rpts,
            },
        )
        return got_attrs, env.sim.r8(0x2000BE74 + 38)

    assert run_gatt_init(0) == ([(26, 16)], 1)
    assert run_gatt_init(1) == ([(18, 16)], 0)
    assert run_gatt_init(2) == ([(18, 16)], 0)

    def run_mfg(prof: int, offset: int, max_len: int):
        env.sim.w8(G_V2 + OFF_ACTIVE_PROFILE, prof)
        pval_va, plen_va = 0x20010500, 0x20010540
        env.sim.w16(plen_va, 0xFFFF)
        env.sim.x = [0] * 32
        env.sim.x[2], env.sim.x[3] = SP_INIT, GP_INIT
        env.sim.x[8], env.sim.x[9], env.sim.x[18], env.sim.x[19] = offset, max_len, pval_va, plen_va
        hit = env.sim.run_until(0x000120A2, {0x00011FD8, 0x00011FE6, 0x000120A6}, max_steps=1000)
        return hit, env.sim.x[10], env.sim.x[11], env.sim.x[12], env.sim.r16(plen_va)

    # DInput -> stock 0x120A6 (a5=5, a0=7)
    hit, a0, _, _, _ = run_mfg(0, 0, 20)
    assert hit == 0x000120A6 and a0 == 7 and env.sim.x[15] == 5
    # 0B22/0B13 -> Microsoft, clamped by s1 (maxLen), NOT s2 (pValue)!
    hit, _, a1, a2, plen_v = run_mfg(2, 0, 4)
    assert hit == 0x00011FD8 and a2 == 4 and plen_v == 4 and env.sim.read_bytes(a1, 9) == b"Microsoft"
    hit, _, a1, a2, plen_v = run_mfg(1, 2, 16)
    assert hit == 0x00011FD8 and a2 == 7 and plen_v == 7 and env.sim.read_bytes(a1, 9) == b"Microsoft"
    hit, a0, _, _, _ = run_mfg(2, 9, 16)
    assert hit == 0x00011FE6 and a0 == 7
    print("[PASS] HOOK_GATT (26/18 attrs), HOOK_RPTM (mode 1/0), HOOK_MFG (Microsoft + s1 maxLen clamp)")

    # 6. HOOK_SNV + HOOK_BOND + HOOK_BOND_ERASE (3 independent SNV page pairs, p0 untouched!)
    env.df_erases.clear()
    env.df_writes.clear()
    env.nv27_saves.clear()
    env.is_pairing = 0
    for prof, page_a, page_b in ((0, 0x7E00, 0x7D00), (1, 0x7C00, 0x7B00), (2, 0x7A00, 0x7900)):
        env.sim.w8(G_V2 + OFF_ACTIVE_PROFILE, prof)
        env.sim.w8(0x200097BF, 1)
        env.dataflash[page_a : page_a + 16] = b"\x11" * 16
        env.dataflash[page_b : page_b + 16] = b"\xFF" * 16
        env._run(0x00010954, stop_va=0x000109AA, allowed_writes=[(SP_INIT - 0x400, SP_INIT + 16), (G_V2, G_V2_END)])
        assert env.sim.r32(SP_INIT + 12) == page_a, f"prof={prof}: expected 0x{page_a:X}"

    # Pairing on 0B22 when 0x7A00 non-empty -> erases & returns 0x7900 (leaves 0B13/DInput untouched!)
    env.sim.w8(G_V2 + OFF_ACTIVE_PROFILE, 2)
    env.is_pairing = 1
    env.dataflash[0x7900 : 0x7910] = b"\x22" * 16
    env.df_erases.clear()
    env._run(0x00010954, stop_va=0x000109AA, allowed_writes=[(SP_INIT - 0x400, SP_INIT + 16), (G_V2, G_V2_END)])
    assert env.sim.r32(SP_INIT + 12) == 0x7900
    assert env.df_erases == [(0x7900, 256)]
    assert env.dataflash[0x7C00 : 0x7C10] == b"\x11" * 16
    assert env.dataflash[0x7E00 : 0x7E10] == b"\x11" * 16
    env.is_pairing = 0

    # HOOK_BOND (0x129CC): normal reconnect (same bd_addr) -> 0 writes, 0 erases, p0 untouched!
    env.sim.w8(G_V2 + OFF_CFG_FLAGS, 0)  # per-profile bd_addr
    env.sim.w8(G_V2 + OFF_ACTIVE_PROFILE, 2)
    env.sim.w32(0x20009928, 0x7A00)
    cur_bd = bytes([0x90, 0x22, 0x33, 0xD8, 0x17, 0xE4])
    env.sim.write_bytes(G_V2 + OFF_BD_ADDR + 2 * 6, cur_bd)
    env.sim.write_bytes(0x20010500, cur_bd)
    env.sim.write_bytes(0x20010510, bytes(6))
    env.df_erases.clear()
    env.df_writes.clear()
    env._run(0x000129CC, args=(0x20010500, 0x20010510, 6), stop_va=0x000129D0)
    assert env.sim.x[10] == 0 and not env.df_erases and not env.df_writes and not env.nv27_saves

    # New bd_addr after re-pair -> saves PersistV2 (NOT page 0!) and erases inactive SNV 0x7900
    new_bd = bytes([0x91, 0x22, 0x33, 0xD8, 0x17, 0xE4])
    env.sim.write_bytes(0x20010500, new_bd)
    env.dataflash[0x7900 : 0x7910] = b"\x33" * 16
    env._run(0x000129CC, args=(0x20010500, 0x20010510, 6), stop_va=0x000129D0)
    assert env.sim.x[10] == 0 and not env.nv27_saves
    assert env.sim.read_bytes(G_V2 + OFF_BD_ADDR + 2 * 6, 6) == new_bd
    assert (0x7900, 256) in env.df_erases
    assert bytes(env.dataflash[0:256]) == stock_p0

    # HOOK_BOND_ERASE (0x13956): erases inactive page of active profile only
    env.dataflash[0x7900 : 0x7910] = b"\x44" * 16
    env.df_erases.clear()
    env._run(0x00013956)
    assert env.df_erases == [(0x7900, 256)]

    # #1: v2_bond_post_pair must NOT erase inactive SNV if persist_save fails
    env.dataflash[0x7900 : 0x7910] = b"\x55" * 16
    env.df_erases.clear()
    env.df_write_ret = 1
    fail_bd = bytes([0x92, 0x22, 0x33, 0xD8, 0x17, 0xE4])
    env.sim.write_bytes(0x20010500, fail_bd)
    env._run(0x000129CC, args=(0x20010500, 0x20010510, 6), stop_va=0x000129D0)
    assert env.sim.read_bytes(G_V2 + OFF_BD_ADDR + 2 * 6, 6) == new_bd
    assert (0x7900, 256) not in env.df_erases, f"Must not erase inactive SNV on persist_save failure: {env.df_erases}"
    env.df_write_ret = 0

    # #2: HOOK_WIPE (0x13692) calls stock_factory_wipe (0x14C3E) and erases 0x7900..0x7C00
    env.factory_wipe_calls = 0
    env.df_erases.clear()
    for addr in (0x7900, 0x7A00, 0x7B00, 0x7C00):
        env.dataflash[addr : addr + 16] = b"\x66" * 16
    env._run(0x00013692, stop_va=0x00013696)
    assert env.factory_wipe_calls == 1
    assert env.df_erases == [(0x7900, 256), (0x7A00, 256), (0x7B00, 256), (0x7C00, 256)]

    # #3: v2_boot_init with empty persist.bd_addr[prof] and RAM_PAIR_MAGIC=0x87654321
    # must NOT double-rotate and must keep persist.bd_addr[prof] zeroed so first pair saves!
    env_p = V2Env(fw)
    env_p.bd_addr_src = bytes([0x15, 0x22, 0x33, 0xD8, 0x17, 0xE4])
    def _mock_load_bd_pair():
        env_p.sim.write_bytes(env_p.sim.x[10], env_p.bd_addr_src)
        env_p.sim.w32(0x20009A2C, 0x87654321)
    env_p.sim.reset_ram()
    env_p.sim.w8(0x200097BF, 1)
    env_p._run(0x00013666, stop_va=0x0001366C, extra_mocks={0x00013864: _mock_load_bd_pair})
    assert env_p.sim.read_bytes(0x200097C0, 6) == bytes([0x95, 0x22, 0x33, 0xD8, 0x17, 0xE4])
    assert env_p.sim.read_bytes(G_V2 + OFF_BD_ADDR + 2 * 6, 6) == b"\x00" * 6
    env_p.sim.write_bytes(0x20010500, bytes([0x95, 0x22, 0x33, 0xD8, 0x17, 0xE4]))
    env_p.sim.write_bytes(0x20010510, bytes(6))
    env_p.df_writes.clear()
    env_p._run(0x000129CC, args=(0x20010500, 0x20010510, 6), stop_va=0x000129D0)
    assert env_p.sim.read_bytes(G_V2 + OFF_BD_ADDR + 2 * 6, 6) == bytes([0x95, 0x22, 0x33, 0xD8, 0x17, 0xE4])
    assert env_p.df_writes, "First bond must persist bd_addr[prof] to PersistV2"
    print("[PASS] Isolated SNV pairs + HOOK_BOND + HOOK_BOND_ERASE + HOOK_WIPE + first-pair BD_ADDR")

    # 7. Rumble 5-mode matrix (0=NATIVE_4CH, 1=MIRROR_TRIG, 2=OFF, 3=TRIG_ON_PRESS, 4=TRIG_PROPORTIONAL)
    def run_ble_rumble_cb(payload: bytes, report_id: int = 3):
        pdata, plen = 0x2000E000, 0x2000E040
        env.sim.write_bytes(pdata, payload)
        env.sim.w16(plen, len(payload))
        env.sim.w32(SP_INIT + 44, SENTINEL)
        env.sim.x = [0] * 32
        saved_regs = (8, 9, *range(18, 28))
        saved_values = {reg: (0xA5A50000 | reg) for reg in saved_regs}
        for reg, value in saved_values.items():
            env.sim.x[reg] = value
        for reg, off in ((8, 40), (9, 36), (18, 32), (19, 28), (20, 24)):
            env.sim.w32(SP_INIT + off, saved_values[reg])
        env.sim.x[2], env.sim.x[3] = SP_INIT, GP_INIT
        env.sim.x[8], env.sim.x[10], env.sim.x[14] = pdata, report_id, plen
        assert env.sim.run_until(0x000126FC, {SENTINEL}) == SENTINEL
        assert env.sim.x[2] == SP_INIT + 48 and env.sim.x[10] == 0
        assert {reg: env.sim.x[reg] for reg in saved_regs} == saved_values

    def run_rf_rumble_cb(payload: bytes):
        rf_buf = 0x20010900
        env.sim.write_bytes(rf_buf, payload)
        env.sim.x = [0] * 32
        env.sim.x[1], env.sim.x[2], env.sim.x[3] = SENTINEL, SP_INIT, GP_INIT
        env.sim.x[8], env.sim.x[10], env.sim.x[11] = rf_buf, rf_buf, len(payload)
        env.sim.w32(SP_INIT + 12, SENTINEL)
        assert env.sim.run_until(0x00014D6C, {SENTINEL}) == SENTINEL
        assert env.sim.x[2] == SP_INIT + 16

    def step_rumble_tick(intercept_curve: bool = False):
        pwm = [0, 0, 0, 0]
        curve_args = [None, None, None, None]
        env.sim.x = [0] * 32
        env.sim.x[1], env.sim.x[2], env.sim.x[3] = SENTINEL, SP_INIT, GP_INIT
        stops = {SENTINEL, 0x200051A8}
        if intercept_curve:
            stops.add(0x00014FEC)
        pc = 0x000151A4
        for _ in range(24):
            hit = env.sim.run_until(pc, stops)
            if hit == SENTINEL:
                break
            if hit == 0x00014FEC:
                curve_args[env.sim.x[11]] = env.sim.x[10]
                pc = env.sim.x[1]
            else:
                pwm[env.sim.x[10]] = env.sim.x[11]
                pc = env.sim.x[1]
        return tuple(pwm), tuple(curve_args)

    def reset_rumble_hw():
        env.sim.w8(0x20009B2D, 1)
        env.sim.w8(0x20009B2C, 0)
        env.sim.w8(0x20009B3C, 0)
        env.sim.write_bytes(0x20009B30, b"\x00" * 16)
        env.sim.write_bytes(0x200097D0, b"\x00" * 8)
        env.sim.w8(0x20009AF4, 0)
        env.sim.w8(0x20009AF5, 0)
        env.sim.w32(0x20009B04, 0)
        env.sim.w8(0x200097D8, 0)  # stock NV ID 31 must never affect unified 4-ch engine

    # mode 1 (MIRROR_TRIG): grip-only mirrors to triggers; gain=(50,100,100,50)
    reset_rumble_hw()
    cfg_m1 = env.pack_cfg(profile=1, flags=0x05, rumble_mode=1, led_mode=2, gain=(50, 100, 100, 50), dz=(10, 0, 20, 0))
    assert env.send_usb(0xA2, cfg_m1) == [(0xA2, b"\x00")]
    run_ble_rumble_cb(bytes([0x03, 0, 0, 80, 40, 10, 0, 0]), report_id=3)
    assert env.sim.r8(0x20009B2C) == 1 and env.sim.r8(G_V2 + OFF_RUMBLE_MIRRORED) == 1
    assert (env.sim.r8(0x20009B47), env.sim.r8(0x20009B46), env.sim.r8(0x20009B45), env.sim.r8(0x20009B44)) == (40, 40, 80, 40)
    ticks = [step_rumble_tick()[0] for _ in range(7)]
    assert ticks[0] == (100, 100, 80, 80), f"Unexpected mirror kick PWM: {ticks[0]}"
    assert ticks[6] == (64, 64, 52, 36), f"Unexpected mirror curved PWM: {ticks[6]}"

    # mode 1 asymmetric combined (L=80, R=40, LT=0, RT=30) -> must NOT mirror LT or overwrite RT
    run_ble_rumble_cb(bytes([0x07, 0, 30, 80, 40, 10, 0, 0]), report_id=3)
    assert env.sim.r8(G_V2 + OFF_RUMBLE_MIRRORED) == 0
    assert (env.sim.r8(0x20009B47), env.sim.r8(0x20009B46), env.sim.r8(0x20009B45), env.sim.r8(0x20009B44)) == (40, 40, 0, 15)

    # mode 1 trigger-only (LT=50) -> must NOT wake grips
    run_ble_rumble_cb(bytes([0x08, 50, 0, 0, 0, 10, 0, 0]), report_id=3)
    assert env.sim.r8(G_V2 + OFF_RUMBLE_MIRRORED) == 0
    assert (env.sim.r8(0x20009B47), env.sim.r8(0x20009B46), env.sim.r8(0x20009B45), env.sim.r8(0x20009B44)) == (0, 0, 50, 0)

    # mode 1 DInput 0x05 and XInput 2.4G/USB 00 08 mirror to triggers and scale by gain[0..3]
    run_ble_rumble_cb(bytes([204, 102]), report_id=5)  # ~80, 40
    assert env.sim.r8(G_V2 + OFF_RUMBLE_MIRRORED) == 1
    assert env.sim.r16(0x20009B42) == 1000
    assert (env.sim.r8(0x20009B47), env.sim.r8(0x20009B46), env.sim.r8(0x20009B45), env.sim.r8(0x20009B44)) == (40, 40, 80, 40)
    run_rf_rumble_cb(bytes([0x00, 0x08, 0x00, 204, 102]))
    assert env.sim.r8(G_V2 + OFF_RUMBLE_MIRRORED) == 1
    assert env.sim.r16(0x20009B42) == 1000
    assert (env.sim.r8(0x20009B47), env.sim.r8(0x20009B46), env.sim.r8(0x20009B45), env.sim.r8(0x20009B44)) == (40, 40, 80, 40)

    # mode 2 (OFF) via 0xA2 -> stops active rumble immediately and mutes 00 08, 0x03, 0x05
    env.stop_rumble_calls = 0
    cfg_off = env.pack_cfg(profile=1, flags=0x05, rumble_mode=2, led_mode=2, gain=(50, 100, 100, 50))
    assert env.send_usb(0xA2, cfg_off) == [(0xA2, b"\x00")]
    assert env.stop_rumble_calls == 1 and env.sim.r8(G_V2 + OFF_RUMBLE_MIRRORED) == 0
    for fn in (
        lambda: run_rf_rumble_cb(bytes([0x00, 0x08, 0x00, 255, 255])),
        lambda: run_ble_rumble_cb(bytes([0x0F, 80, 80, 80, 80, 10, 0, 0]), report_id=3),
        lambda: run_ble_rumble_cb(bytes([255, 255]), report_id=5),
    ):
        reset_rumble_hw()
        fn()
        assert (env.sim.r8(0x20009B47), env.sim.r8(0x20009B46), env.sim.r8(0x20009B45), env.sim.r8(0x20009B44)) == (0, 0, 0, 0)

    # mode 3 (TRIG_ON_PRESS): max(L,R) on pressed trigger with gain & deadzone; native 4-ch bypasses gating
    reset_rumble_hw()
    cfg_m3 = env.pack_cfg(profile=1, flags=0x05, rumble_mode=3, led_mode=2, gain=(100, 100, 100, 50), dz=(0, 0, 0, 20))
    assert env.send_usb(0xA2, cfg_m3) == [(0xA2, b"\x00")]
    run_ble_rumble_cb(bytes([0x03, 0, 0, 80, 30, 10, 0, 0]), report_id=3)
    assert env.sim.r8(G_V2 + OFF_RUMBLE_MIRRORED) == 1
    assert (env.sim.r8(0x20009B47), env.sim.r8(0x20009B46), env.sim.r8(0x20009B45), env.sim.r8(0x20009B44)) == (80, 30, 80, 40)
    assert step_rumble_tick(intercept_curve=True)[1] == (80, 30, 0, 0)
    env.sim.w8(0x20009AF5, 50)  # <= 20% DZ (51)
    assert step_rumble_tick(intercept_curve=True)[1] == (80, 30, 0, 0)
    env.sim.w8(0x20009AF5, 120)
    assert step_rumble_tick(intercept_curve=True)[1] == (80, 30, 0, 40)
    env.sim.w8(0x20009AF5, 0)
    env.sim.w32(0x20009B04, 0x8000)  # RT stopper
    assert step_rumble_tick(intercept_curve=True)[1] == (80, 30, 0, 40)

    # Live switch mode 3 -> mode 0 immediately zeroes mirrored triggers on next tick
    cfg_m0 = env.pack_cfg(profile=1, flags=0x05, rumble_mode=0, led_mode=2, gain=(100, 100, 100, 100), dz=(0, 0, 0, 20))
    assert env.send_usb(0xA2, cfg_m0) == [(0xA2, b"\x00")]
    assert step_rumble_tick(intercept_curve=True)[1] == (80, 30, 0, 0)

    # Native 4-ch LT=50 in mode 3 vibrates even when triggers are released
    assert env.send_usb(0xA2, cfg_m3) == [(0xA2, b"\x00")]
    env.sim.w8(0x20009AF4, 0)
    env.sim.w8(0x20009AF5, 0)
    env.sim.w32(0x20009B04, 0)
    run_ble_rumble_cb(bytes([0x08, 50, 0, 0, 0, 10, 0, 0]), report_id=3)
    assert env.sim.r8(G_V2 + OFF_RUMBLE_MIRRORED) == 0
    assert step_rumble_tick(intercept_curve=True)[1] == (0, 0, 50, 0)

    # mode 4 (TRIG_PROPORTIONAL): soft scaled kick (45..80% over 6 ticks) + steady strength
    reset_rumble_hw()
    cfg_m4 = env.pack_cfg(profile=1, flags=0x05, rumble_mode=4, led_mode=2, gain=(100, 100, 100, 100), dz=(0, 0, 0, 0))
    assert env.send_usb(0xA2, cfg_m4) == [(0xA2, b"\x00")]
    run_ble_rumble_cb(bytes([0x02, 0, 0, 100, 0, 10, 0, 0]), report_id=3)
    # Soft kick phase at RT=128 (strength=50 -> kick 62%, NOT 80%) and transition to steady on tick 6
    env.sim.w8(0x20009AF5, 128)
    m4_ticks = [step_rumble_tick()[0] for _ in range(7)]
    assert m4_ticks[0][3] == 62, f"Expected soft kick 62% at RT=128, got {m4_ticks[0]}"
    assert m4_ticks[6][3] == 40, f"Expected steady 40% after kick at RT=128, got {m4_ticks[6]}"
    # Verify steady curve args once kick is complete (0x20009B38[3] == 1)
    assert step_rumble_tick(intercept_curve=True)[1] == (100, 0, 0, 50)
    env.sim.w8(0x20009AF5, 255)
    assert step_rumble_tick(intercept_curve=True)[1] == (100, 0, 0, 100)
    env.sim.w8(0x20009AF5, 0)
    env.sim.w32(0x20009B04, 0x8000)
    assert step_rumble_tick(intercept_curve=True)[1] == (100, 0, 0, 100)
    # Fresh kick at RT=255 gives full 80% stock kick
    reset_rumble_hw()
    run_ble_rumble_cb(bytes([0x02, 0, 0, 100, 0, 10, 0, 0]), report_id=3)
    env.sim.w8(0x20009AF5, 255)
    assert step_rumble_tick()[0][3] == 80
    cfg_m4_dz = env.pack_cfg(profile=1, flags=0x05, rumble_mode=4, led_mode=2, gain=(100, 100, 100, 100), dz=(0, 0, 0, 20))
    assert env.send_usb(0xA2, cfg_m4_dz) == [(0xA2, b"\x00")]
    env.sim.w32(0x20009B04, 0)
    env.sim.w8(0x20009AF5, 51)
    assert step_rumble_tick(intercept_curve=True)[1] == (100, 0, 0, 0)

    # cmd 0x58 hook (0x00014674): clears rumble_mirrored before stock_set_rumble_4ch
    env.sim.w8(G_V2 + OFF_RUMBLE_MIRRORED, 1)
    env.rumble_calls.clear()
    env._run(0x00014674, args=(10, 20, 30, 40, 10000, 0, 0), stop_va=0x00014678, extra_mocks={0x0001531C: env._mock_rumble_4ch})
    assert env.sim.r8(G_V2 + OFF_RUMBLE_MIRRORED) == 0
    assert env.rumble_calls == [(10, 20, 30, 40, 10000, 0, 0)]

    # 0xA2 zero-gain stop + 0xA3 LED recovery in BT mode and with USB active (RAM_BOOT_MODE=1, [0x20009B28]=3)
    env.stop_rumble_calls = 0
    cfg_zgain = env.pack_cfg(profile=1, flags=0x05, rumble_mode=0, led_mode=2, gain=(0, 0, 0, 0))
    assert env.send_usb(0xA2, cfg_zgain) == [(0xA2, b"\x00")]
    assert env.stop_rumble_calls == 1
    env.led_presets.clear()
    env.sim.w8(0x200097BF, 1)
    env.sim.w8(G_V2 + OFF_BLE_CONNECTED, 1)
    assert env.send_usb(0xA3) == [(0xA3, b"\x00")]
    assert env.led_presets == [(1, 1)]
    assert env.send_usb(0xA2, cfg_0b13) == [(0xA2, b"\x00")]
    env.sim.w8(G_V2 + OFF_BLE_CONNECTED, 0)
    env.led_presets.clear()
    env.sim.w32(0x20009B28, 3)
    assert env.send_usb(0xA3) == [(0xA3, b"\x00")]
    assert env.led_presets == [(1, 1)]
    env.sim.w32(0x20009B28, 0)
    assert env.send_usb(0xA2, cfg_0b13) == [(0xA2, b"\x00")]
    # 0xA2 LED_OFF -> LED_STOCK in 2.4G mode (RAM_BOOT_MODE=2, !is_usb_conn()) must restore LED
    env.sim.w8(0x200097BF, 2)
    env.sim.w32(0x20009B28, 0)
    env.sim.w32(0x20009B1C, 0)
    env.led_presets.clear()
    cfg_stock_led = env.pack_cfg(profile=1, flags=0x05, rumble_mode=0, led_mode=1)
    assert env.send_usb(0xA2, cfg_stock_led) == [(0xA2, b"\x00")]
    assert env.led_presets == [(1, 1)]
    env.sim.w8(0x200097BF, 1)
    assert env.send_usb(0xA2, cfg_0b13) == [(0xA2, b"\x00")]
    print("[PASS] Rumble 5-mode matrix (0/1/2/3/4) + DInput 0x05/XInput 00 08 + live 3->0 + 0xA2/0xA3")

    # 7b. HOOK_RF14 (0x200047AC): deadzone + INV_LY/INV_RY on rf14 (2.4G & USB), skipped when *s3 != 0
    def run_rf14_hook(rf14_in: bytes, test_mode: int):
        assert len(rf14_in) == 14
        s3_va = 0x20009A6C
        env.sim.w8(s3_va, test_mode)
        env.sim.w32(0x20009938, 0)
        env.sim.w32(0x2000993C, 0)
        env.sim.write_bytes(SP_INIT + 44, rf14_in)
        env.sim.x = [0] * 32
        env.sim.x[1], env.sim.x[2], env.sim.x[3], env.sim.x[19] = SENTINEL, SP_INIT, GP_INIT, s3_va
        assert env.sim.run_until(0x200047AC, {0x200047B4}, max_steps=10000) == 0x200047B4
        assert env.sim.x[2] == SP_INIT
        assert env.sim.x[19] == s3_va
        return env.sim.x[10], env.sim.read_bytes(SP_INIT + 44, 14)

    # cfg_0b13 is active: flags=INV_LY|SHARE_STAR|SAME_BDADDR, dz=(10, 0, 20, 0)
    rf_src = struct.pack("<IHHHHBB", 0x00002001, 0x8800, 0x0000, 0x8000, 0x8000, 0x20, 0x77)
    a0_ret, rf_out = run_rf14_hook(rf_src, test_mode=0)
    assert a0_ret == 0
    assert struct.unpack("<IHHHHBB", rf_out) == (0x00002001, 0x8000, 0xFFFF, 0x8000, 0x8000, 0x00, 0x77)
    rf_center = struct.pack("<IHHHHBB", 0x00000000, 0x8000, 0x8000, 0x8000, 0x8000, 0x00, 0x00)
    a0_ret, rf_out = run_rf14_hook(rf_center, test_mode=0)
    assert a0_ret == 0 and rf_out == rf_center
    a0_ret, rf_out = run_rf14_hook(rf_src, test_mode=1)
    assert a0_ret == 0 and rf_out == rf_src
    print("[PASS] HOOK_RF14 (0x200047AC): DZ + INV_LY exact center on rf14, real 0x10BE8, *s3 test-mode bypass")

    # 8. Profile 0 (DInput) 1:1 parity + stock GAP name + BLE rumble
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
    print("[PASS] Profile 0 DInput (stock PnP/RMAP/name + 1:1 report parity)")

    # 9. Hotkey profile switch: saves PersistV2, triggers rumble (60,60,0,0,80,0,0), waits release, schedules TMOS 0x2000 (tmos_action=2)
    env.tmos_tasks.clear()
    env.rumble_calls.clear()
    env.df_erase_ret = 1
    for _ in range(119):
        env.call_input(0x0C01 | 0x1000, mock_rumble=True)
        assert not env.reset_called and not env.tmos_tasks and not env.rumble_calls
    env.call_input(0x0C01 | 0x1000, mock_rumble=True)
    assert not env.reset_called and not env.tmos_tasks and not env.rumble_calls
    assert env.sim.r8(G_V2 + OFF_HOTKEY_TICKS) == 0xFF
    env.call_input(0x0C01 | 0x1000, mock_rumble=True)
    assert env.sim.r8(G_V2 + OFF_HOTKEY_TICKS) == 0xFF
    env.call_input(0x0C01 | 0x1000 | (1 << 5), mock_rumble=True)
    assert env.sim.r8(G_V2 + OFF_HOTKEY_TICKS) == 0
    env.df_erase_ret = 0
    for _ in range(119):
        env.call_input(0x0C01 | 0x1000, mock_rumble=True)
        assert not env.reset_called and not env.tmos_tasks and not env.rumble_calls
    env.call_input(0x0C01 | 0x1000, mock_rumble=True)
    assert env.sim.r8(G_V2 + OFF_CFG_PROFILE) == 1
    assert env.rumble_calls == [(60, 60, 0, 0, 80, 0, 0)]
    assert env.sim.r8(G_V2 + OFF_HOTKEY_TICKS) == 0xFE and not env.tmos_tasks and not env.reset_called
    env.call_input(0x0C00, mock_rumble=True)
    assert env.sim.r8(G_V2 + OFF_HOTKEY_TICKS) == 0xFE and not env.tmos_tasks
    env.call_input(0, mock_rumble=True)
    assert env.sim.r8(G_V2 + OFF_HOTKEY_TICKS) == 0xFD
    assert env.sim.r8(G_V2 + OFF_TMOS_ACTION) == 2
    assert env.tmos_tasks == [(5, 0x2000, 160)]
    env.call_input(0, mock_rumble=True)
    assert env.tmos_tasks == [(5, 0x2000, 160)]
    env.sim.w8(G_V2 + OFF_HOTKEY_TICKS, 0)
    # #6: hotkey tactile rumble respects rumble_gain[0..1]
    env.rumble_calls.clear()
    env.sim.write_bytes(G_V2 + OFF_CFG + 8, bytes([0, 0, 100, 100]))
    env.sim.w8(G_V2 + OFF_ACTIVE_PROFILE, 2)
    env.sim.w8(G_V2 + OFF_CFG_PROFILE, 2)
    for _ in range(120):
        env.call_input(0x0C01 | 0x1000, mock_rumble=True)
    assert not env.rumble_calls and env.sim.r8(G_V2 + OFF_HOTKEY_TICKS) == 0xFE
    env.sim.w8(G_V2 + OFF_HOTKEY_TICKS, 0)
    env.sim.write_bytes(G_V2 + OFF_CFG + 8, bytes([50, 100, 100, 100]))
    env.sim.w8(G_V2 + OFF_ACTIVE_PROFILE, 2)
    env.sim.w8(G_V2 + OFF_CFG_PROFILE, 2)
    for _ in range(120):
        env.call_input(0x0C01 | 0x1000, mock_rumble=True)
    assert env.rumble_calls == [(30, 60, 0, 0, 80, 0, 0)]
    env.sim.w8(G_V2 + OFF_HOTKEY_TICKS, 0)
    env.sim.w8(G_V2 + OFF_ACTIVE_PROFILE, 0)
    env.sim.write_bytes(G_V2 + OFF_CFG + 8, bytes([100, 100, 100, 100]))
    env.sim.w8(0x200097BF, 2)
    env.rumble_calls.clear()
    env.tmos_tasks.clear()
    for _ in range(125):
        env.call_input(0x0C01 | 0x1000, mock_rumble=True)
    assert env.sim.r8(G_V2 + OFF_HOTKEY_TICKS) == 0 and not env.rumble_calls and not env.tmos_tasks
    env.sim.w8(0x200097BF, 1)
    # BT switch + active USB ([0x20009B1C]=3) must also block profile hotkey
    env.sim.w32(0x20009B1C, 3)
    env.rumble_calls.clear()
    env.tmos_tasks.clear()
    for _ in range(125):
        env.call_input(0x0C01 | 0x1000, mock_rumble=True)
    assert env.sim.r8(G_V2 + OFF_HOTKEY_TICKS) == 0 and not env.rumble_calls and not env.tmos_tasks
    env.sim.w32(0x20009B1C, 0)
    print("[PASS] Hotkey LB+RB+Menu+B -> saves PersistV2, gain-scaled rumble, waits release, tmos_action=2")

    # 10. USB 0xAE bounds + 0xA3 factory reset + 0xA4 reboot (tmos_action=2)
    r_flash = env.send_usb(0xAE, struct.pack("<IBB", 0x0003783C, 19, 0))
    assert r_flash[0][0] == 0xAE and r_flash[0][1][4] == 0
    assert r_flash[0][1][5:] == b"8BitDo Ultimate 3C+"
    r_df = env.send_usb(0xAE, struct.pack("<IBB", 0, 16, 1))
    assert r_df[0][0] == 0xAE and r_df[0][1][4] == 0 and r_df[0][1][5:] == bytes(range(16))
    r_wrap = env.send_usb(0xAE, struct.pack("<IBB", 0xFFFFFFFD, 55, 0))
    assert r_wrap == [(0xAE, struct.pack("<IB", 0xFFFFFFFD, 1))]
    r_df_oob = env.send_usb(0xAE, struct.pack("<IBB", 0x7FF8, 16, 1))
    assert r_df_oob == [(0xAE, struct.pack("<IB", 0x7FF8, 1))]
    r_bad_kind = env.send_usb(0xAE, struct.pack("<IBB", 0, 16, 2))
    assert r_bad_kind == [(0xAE, bytes(4) + b"\x01")]
    assert env.send_usb(0xA3) == [(0xA3, b"\x00")]
    assert env.sim.r8(G_V2 + OFF_CFG_PROFILE) == 2
    assert bytes(env.dataflash[0:256]) == stock_p0
    env.tmos_tasks.clear()
    env.reset_called = False
    r_reb = env.send_usb(0xA4)
    assert r_reb == [(0xA4, b"\x00")] and env.tmos_tasks == [(5, 0x2000, 80)]
    assert env.sim.r8(G_V2 + OFF_TMOS_ACTION) == 2
    hit, _ = env.fire_tmos(0x2000)
    assert hit == 0x000139D8 and env.reset_called
    hit, _ = env.fire_tmos(0x4000)
    assert hit == 0x00013C1C
    hit, rem = env.fire_tmos(0)
    assert hit == 0x00013AE2 and rem == 0
    print("[PASS] USB if1 0xAE bounds/wraparound, 0xA3 reset, 0xA4 reboot (tmos_action=2)")

    # 11. HOOK_DISC (0x12884): 0x08 never powers off; 0x13 x4 resumes, 5th powers off; 0x15 immediately powers off
    def call_disc(reason: int):
        env.sim.x = [0] * 32
        env.sim.x[2], env.sim.x[3], env.sim.x[8] = SP_INIT, GP_INIT, reason
        hit = env.sim.run_until(0x00012884, {0x0001288C, 0x000128A6})
        assert env.sim.x[2] == SP_INIT
        return hit

    env.sim.w8(G_V2 + OFF_DISC_STREAK, 0)
    env.sim.w8(G_V2 + OFF_BLE_CONNECTED, 1)
    for _ in range(10):
        assert call_disc(0x08) == 0x000128A6
        assert env.sim.r8(G_V2 + OFF_DISC_STREAK) == 0
        assert env.sim.r8(G_V2 + OFF_BLE_CONNECTED) == 0
    for i in range(4):
        assert call_disc(0x13) == 0x000128A6
        assert env.sim.r8(G_V2 + OFF_DISC_STREAK) == i + 1
    # #7: non-0x13/0x15 reason resets disc_streak
    assert call_disc(0x08) == 0x000128A6
    assert env.sim.r8(G_V2 + OFF_DISC_STREAK) == 0
    for i in range(4):
        assert call_disc(0x13) == 0x000128A6
        assert env.sim.r8(G_V2 + OFF_DISC_STREAK) == i + 1
    assert call_disc(0x13) == 0x0001288C
    assert env.sim.r8(G_V2 + OFF_DISC_STREAK) == 0
    env.sim.w8(G_V2 + OFF_DISC_STREAK, 2)
    env.sim.w8(G_V2 + OFF_BLE_CONNECTED, 1)
    assert call_disc(0x15) == 0x0001288C
    assert env.sim.r8(G_V2 + OFF_DISC_STREAK) == 0
    assert env.sim.r8(G_V2 + OFF_BLE_CONNECTED) == 0
    print("[PASS] HOOK_DISC (0x08 timeout x10 resumes, 0x13 x4 resume / 5th off, 0x15 off, ble_connected=0)")

    # 12. Permanent LED_OFF hook @ 0x00010334
    for lmode, want_a1 in ((2, 0), (1, 1)):
        env.sim.w8(G_V2 + OFF_CFG_LMODE, lmode)
        env.sim.x = [0] * 32
        env.sim.x[2], env.sim.x[3], env.sim.x[10], env.sim.x[11] = SP_INIT, GP_INIT, 7, 1
        assert env.sim.run_until(0x00010334, {0x00010338}) == 0x00010338
        assert env.sim.x[11] == want_a1 and env.sim.x[15] == 1

    # 13. Native 4-ch rumble oscillogram regression on v2 defaults (0B22)
    env.boot()
    run_rumble_oscillograms(RV32Sim(fw), show=show_osc, curved=True)
    print("[PASS] All 4 rumble oscillograms passed on v2")

    # 14. Flasher simulation with 56-sector (229376 B) v2 .dat
    hdr_v2 = bytearray(hdr)
    struct.pack_into("<I", hdr_v2, 8, len(fw))
    enc_v2 = encrypt_dat(bytes(hdr_v2), fw, seed)
    sec_v2 = [DatSection(102, 0x6000, len(fw), 0x2066, 0, 79, 0, enc_v2[28:])]
    tr = MockBootloaderTransport()
    st = BootloaderClient(tr, sleep_fn=lambda _: None).flash_sections(sec_v2)
    assert tr.finished and st["written_sectors"] == 56 and st["total_bytes"] == 0x38000
    print("[PASS] BootloaderClient flashed 56-sector v2 .dat (229376 B)")

    print("\nALL V2 MULTI-PROFILE & USB PROTOCOL TESTS PASSED")


if __name__ == "__main__":
    run_all()
