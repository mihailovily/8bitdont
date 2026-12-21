import argparse
import json
import struct
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from core.flasher import (
    HidTransport,
    crc16_modbus,
    enumerate_devices,
    format_device,
    make_trace_logger,
    open_transport,
    reboot_to_bootloader,
    select_device,
)

CFG_MAGIC = 0x4238
CFG_VERSION = 1
CFG_FMT = "<H6B4B4B4IHH"
CFG_SIZE = struct.calcsize(CFG_FMT)
assert CFG_SIZE == 36

PROFILE_DINPUT = 0
PROFILE_0B13 = 1
PROFILE_0B22 = 2
PROFILE_NAMES = {
    PROFILE_DINPUT: "DInput (Stock)",
    PROFILE_0B13: "Xbox Series (045E:0B13)",
    PROFILE_0B22: "Xbox Elite 2 (045E:0B22)",
}

FLAG_INV_LY = 1 << 0
FLAG_INV_RY = 1 << 1
FLAG_SHARE_STAR = 1 << 2
FLAG_SAME_BDADDR = 1 << 3

RUMBLE_NATIVE_4CH = 0
RUMBLE_MERGE_GRIP = 1
RUMBLE_OFF = 2

LED_PROFILE_BLINK = 0
LED_STOCK = 1
LED_OFF = 2

CMD_GET_BDADDR = 0x1F
RSP_BDADDR = 0x20
CMD_PING = 0x77
CMD_INFO = 0xA0
CMD_READ_CFG = 0xA1
CMD_WRITE_CFG = 0xA2
CMD_RESET_CFG = 0xA3
CMD_REBOOT = 0xA4
CMD_READ_MEM = 0xAE

ROUTE_LOCAL = 0x00
ROUTE_24G_TUNNEL = 0x80

MEM_KIND_ADDRESS = 0
MEM_KIND_DATAFLASH = 1
MEM_MAX_CHUNK = 52

PADDLE_SLOTS = ("PR", "PL", "L4", "R4")
PADDLE_BUTTON_BITS = {
    "None (P1-P4)": 0,
    "A": 1 << 13,
    "B": 1 << 12,
    "X": 1 << 4,
    "Y": 1 << 5,
    "LB": 1 << 10,
    "RB": 1 << 11,
    "LT": 1 << 14,
    "RT": 1 << 15,
    "View": 1 << 3,
    "Menu": 1 << 0,
    "L3": 1 << 1,
    "R3": 1 << 2,
    "Star": 1 << 16,
    "Home": 1 << 17,
    "D-Pad Up": 1 << 9,
    "D-Pad Down": 1 << 8,
    "D-Pad Left": 1 << 7,
    "D-Pad Right": 1 << 6,
}


@dataclass
class DeviceInfo:
    version: int
    active_profile: int
    cfg_size: int
    features: int

    @property
    def is_dumper(self) -> bool:
        return self.version == 0 and bool(self.features & 0x80)

    @property
    def profile_name(self) -> str:
        if self.is_dumper:
            return "Stock + 0xAE Dumper"
        return PROFILE_NAMES.get(self.active_profile, f"Unknown ({self.active_profile})")


@dataclass
class ConfigV1:
    ble_profile: int = PROFILE_0B22
    flags: int = 0
    rumble_mode: int = RUMBLE_NATIVE_4CH
    led_mode: int = LED_PROFILE_BLINK
    rumble_gain: tuple[int, int, int, int] = (100, 100, 100, 100)
    deadzone: tuple[int, int, int, int] = (0, 0, 0, 0)
    paddles: tuple[int, int, int, int] = (0, 0, 0, 0)

    def validate(self) -> None:
        if self.ble_profile not in (PROFILE_DINPUT, PROFILE_0B13, PROFILE_0B22):
            raise ValueError(f"Invalid ble_profile: {self.ble_profile}")
        if not (0 <= self.flags <= 0xFF):
            raise ValueError(f"Invalid flags: {self.flags}")
        if self.rumble_mode not in (RUMBLE_NATIVE_4CH, RUMBLE_MERGE_GRIP, RUMBLE_OFF):
            raise ValueError(f"Invalid rumble_mode: {self.rumble_mode}")
        if self.led_mode not in (LED_PROFILE_BLINK, LED_STOCK, LED_OFF):
            raise ValueError(f"Invalid led_mode: {self.led_mode}")
        if len(self.rumble_gain) != 4 or any(not (0 <= g <= 100) for g in self.rumble_gain):
            raise ValueError(f"rumble_gain must be 4 values in 0..100: {self.rumble_gain}")
        if len(self.deadzone) != 4 or any(not (0 <= d <= 50) for d in self.deadzone):
            raise ValueError(f"deadzone must be 4 values in 0..50: {self.deadzone}")
        if len(self.paddles) != 4 or any(not (0 <= p <= 0xFFFFFFFF) for p in self.paddles):
            raise ValueError(f"paddles must be 4 u32 masks: {self.paddles}")

    def to_bytes(self) -> bytes:
        self.validate()
        body = struct.pack(
            "<H6B4B4B4IH",
            CFG_MAGIC,
            CFG_VERSION,
            CFG_SIZE,
            self.ble_profile,
            self.flags,
            self.rumble_mode,
            self.led_mode,
            *self.rumble_gain,
            *self.deadzone,
            *self.paddles,
            0,
        )
        return body + struct.pack("<H", crc16_modbus(body))

    @classmethod
    def from_bytes(cls, data: bytes) -> "ConfigV1":
        if len(data) < CFG_SIZE:
            raise ValueError(f"ConfigV1 buffer too short: {len(data)} < {CFG_SIZE}")
        raw = data[:CFG_SIZE]
        fields = struct.unpack(CFG_FMT, raw)
        magic, ver, size, prof, flags, rmode, lmode = fields[:7]
        gain = tuple(fields[7:11])
        dz = tuple(fields[11:15])
        paddles = tuple(fields[15:19])
        reserved = fields[19]
        crc = fields[20]
        if magic != CFG_MAGIC or ver != CFG_VERSION or size != CFG_SIZE or reserved != 0:
            raise ValueError(
                f"Invalid ConfigV1 header: magic=0x{magic:04X}, ver={ver}, size={size}, reserved={reserved}"
            )
        want_crc = crc16_modbus(raw[:-2])
        if crc != want_crc:
            raise ValueError(f"ConfigV1 CRC mismatch: got 0x{crc:04X}, expected 0x{want_crc:04X}")
        cfg = cls(
            ble_profile=prof,
            flags=flags,
            rumble_mode=rmode,
            led_mode=lmode,
            rumble_gain=gain,
            deadzone=dz,
            paddles=paddles,
        )
        cfg.validate()
        return cfg

    def to_dict(self) -> dict:
        return {
            "ble_profile": self.ble_profile,
            "flags": self.flags,
            "rumble_mode": self.rumble_mode,
            "led_mode": self.led_mode,
            "rumble_gain": list(self.rumble_gain),
            "deadzone": list(self.deadzone),
            "paddles": list(self.paddles),
        }

    @classmethod
    def from_dict(cls, d: dict) -> "ConfigV1":
        if not isinstance(d, dict):
            raise ValueError("ConfigV1 JSON must be an object")

        def req_int(val, name: str) -> int:
            if not isinstance(val, int) or isinstance(val, bool):
                raise ValueError(f"{name} must be an integer, got {type(val).__name__}")
            return val

        def req_int4(val, name: str) -> tuple[int, int, int, int]:
            if not isinstance(val, (list, tuple)) or len(val) != 4:
                raise ValueError(f"{name} must be a 4-element array")
            return tuple(req_int(x, f"{name}[{i}]") for i, x in enumerate(val))

        cfg = cls(
            ble_profile=req_int(d.get("ble_profile", PROFILE_0B22), "ble_profile"),
            flags=req_int(d.get("flags", 0), "flags"),
            rumble_mode=req_int(d.get("rumble_mode", RUMBLE_NATIVE_4CH), "rumble_mode"),
            led_mode=req_int(d.get("led_mode", LED_PROFILE_BLINK), "led_mode"),
            rumble_gain=req_int4(d.get("rumble_gain", (100, 100, 100, 100)), "rumble_gain"),
            deadzone=req_int4(d.get("deadzone", (0, 0, 0, 0)), "deadzone"),
            paddles=req_int4(d.get("paddles", (0, 0, 0, 0)), "paddles"),
        )
        cfg.validate()
        return cfg

    def save_json(self, path: Path) -> None:
        self.validate()
        path.write_text(json.dumps(self.to_dict(), indent=2) + "\n", encoding="utf-8")

    @classmethod
    def load_json(cls, path: Path) -> "ConfigV1":
        return cls.from_dict(json.loads(path.read_text(encoding="utf-8")))


class VendorHidClient:
    def __init__(self, transport: HidTransport, route: int = ROUTE_LOCAL):
        self.tr = transport
        self.route = route & 0xFF

    def _build_req(self, cmd: int, payload: bytes = b"") -> bytes:
        if len(payload) > self.tr.out_len - 3:
            raise ValueError(f"Vendor payload too large: {len(payload)}")
        pkt = bytes([self.tr.out_rid & 0xFF, self.route, cmd & 0xFF]) + payload
        return pkt.ljust(self.tr.out_len, b"\x00")

    def _exchange(self, cmd: int, payload: bytes = b"", expect_cmd: int | None = None, timeout_ms: int = 200) -> bytes:
        want = cmd if expect_cmd is None else expect_cmd
        wait_ms = max(timeout_ms, 800) if self.route == ROUTE_24G_TUNNEL else timeout_ms
        self.tr.write(self._build_req(cmd, payload))
        for _ in range(10):
            raw = self.tr.read(wait_ms)
            if not raw:
                break
            if len(raw) >= 3 and raw[0] == self.tr.in_rid and (raw[1] & 0x7F) == 0x00 and raw[2] == want:
                return raw[3:]
        raise TimeoutError(f"No response for USB if1 cmd 0x{cmd:02X}")

    def ping(self) -> bool:
        try:
            self._exchange(CMD_PING)
            return True
        except TimeoutError:
            return False

    def read_bd_addr(self) -> bytes:
        rsp = self._exchange(CMD_GET_BDADDR, expect_cmd=RSP_BDADDR)
        if len(rsp) < 6:
            raise OSError("Short BD_ADDR response")
        return rsp[:6]

    def get_info(self) -> DeviceInfo:
        rsp = self._exchange(CMD_INFO)
        if len(rsp) < 6:
            raise OSError("Short MultiV2 info response")
        if rsp[:2] != b"8B":
            raise ValueError(f"Not a MultiV2 firmware (magic={rsp[:2]!r})")
        return DeviceInfo(version=rsp[2], active_profile=rsp[3], cfg_size=rsp[4], features=rsp[5])

    def read_config(self) -> ConfigV1:
        rsp = self._exchange(CMD_READ_CFG)
        return ConfigV1.from_bytes(rsp[:CFG_SIZE])

    def write_config(self, cfg: ConfigV1) -> None:
        rsp = self._exchange(CMD_WRITE_CFG, cfg.to_bytes(), timeout_ms=800)
        if not rsp:
            raise OSError("Empty ConfigV1 write response")
        status = rsp[0]
        if status == 1:
            raise ValueError("Device rejected ConfigV1 (validation/CRC failed)")
        if status != 0:
            raise OSError(f"Device DataFlash write failed (status={status})")

    def reset_config(self) -> None:
        rsp = self._exchange(CMD_RESET_CFG, timeout_ms=800)
        if not rsp:
            raise OSError("Empty config reset response")
        status = rsp[0]
        if status != 0:
            raise OSError(f"Device config reset failed (status={status})")

    def reboot(self) -> None:
        self.tr.write(self._build_req(CMD_REBOOT))
        try:
            self.tr.read(150)
        except OSError:
            pass

    def enter_bootloader(self) -> None:
        if self.route != ROUTE_LOCAL:
            raise RuntimeError("Refusing to send cmd 0x50 (BOOT) over 2.4G tunnel; connect gamepad via USB")
        reboot_to_bootloader(self.tr)

    def read_memory(
        self,
        addr: int,
        length: int,
        kind: int = MEM_KIND_ADDRESS,
        on_progress: Callable[[int, int], None] | None = None,
    ) -> bytes:
        if kind not in (MEM_KIND_ADDRESS, MEM_KIND_DATAFLASH):
            raise ValueError(f"Invalid memory kind: {kind}")
        if not (0 <= addr <= 0xFFFFFFFF):
            raise ValueError(f"Invalid memory address: {addr}")
        if length < 0 or addr + length > 0x100000000:
            raise ValueError(f"Invalid memory read length: {length}")
        out = bytearray()
        done = 0
        while done < length:
            n = min(MEM_MAX_CHUNK, length - done)
            cur = (addr + done) & 0xFFFFFFFF
            rsp = self._exchange(CMD_READ_MEM, struct.pack("<IBB", cur, n, kind), timeout_ms=600)
            if len(rsp) < 5:
                raise OSError(f"Short 0xAE header at 0x{cur:08X}: {len(rsp)}B")
            echo_addr = struct.unpack_from("<I", rsp, 0)[0]
            status = rsp[4]
            if echo_addr != cur:
                raise OSError(f"0xAE address mismatch: asked 0x{cur:08X}, got 0x{echo_addr:08X}")
            if status != 0:
                raise OSError(f"0xAE read failed at 0x{cur:08X} (kind={kind}, status={status})")
            if len(rsp) < 5 + n:
                raise OSError(f"Short 0xAE response at 0x{cur:08x}: {len(rsp)} < {5 + n}")
            out.extend(rsp[5 : 5 + n])
            done += n
            if on_progress:
                on_progress(done, length)
        return bytes(out)

    def dump_dataflash(self, size: int = 0x1000, on_progress: Callable[[int, int], None] | None = None) -> bytes:
        return self.read_memory(0, size, kind=MEM_KIND_DATAFLASH, on_progress=on_progress)

    def dump_bootloader(self, on_progress: Callable[[int, int], None] | None = None) -> bytes:
        return self.read_memory(0x00000000, 0x6000, kind=MEM_KIND_ADDRESS, on_progress=on_progress)


def open_runtime_gamepad(
    device: str | None = None,
    trace: Callable[[str, bytes], None] | None = None,
) -> HidTransport:
    devs = [d for d in enumerate_devices() if d["role"] == "runtime" and d["product_id"] == 0x2066]
    chosen = select_device(devs, device, "running gamepad (2DC8:2066, USB if1)")
    return open_transport(chosen, trace=trace)


def open_24g_adapter(
    device: str | None = None,
    trace: Callable[[str, bytes], None] | None = None,
    allow_idle: bool = False,
) -> HidTransport:
    pids = (0x2069, 0x207D) if allow_idle else (0x2069,)
    devs = [d for d in enumerate_devices() if d["role"] == "runtime" and d["product_id"] in pids]
    label = "2.4G adapter (2DC8:2069/207D, USB if1)" if allow_idle else "2.4G adapter (2DC8:2069, USB if1)"
    chosen = select_device(devs, device, label)
    return open_transport(chosen, trace=trace)


def main():
    parser = argparse.ArgumentParser(description="8BitDo Ultimate 3C+ MultiV2 USB if1 config tool")
    parser.add_argument("--device", help="Select gamepad by serial number or HID path")
    parser.add_argument("--trace", nargs="?", const="-", help="Log raw HID packets to stderr or file")
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--via-24g", action="store_true", help="Tunnel commands to gamepad wirelessly via 2.4G adapter (2DC8:2069)")
    target.add_argument("--adapter", action="store_true", help="Talk directly to 2.4G adapter locally (2DC8:2069/207D, route=0x00)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("info", help="Query MultiV2 firmware info and current ConfigV1")
    p_export = sub.add_parser("export", help="Read ConfigV1 from gamepad and save to JSON")
    p_export.add_argument("out", type=Path)
    p_apply = sub.add_parser("apply", help="Write ConfigV1 from JSON to gamepad")
    p_apply.add_argument("src", type=Path)
    p_apply.add_argument("--reboot", action="store_true", help="Reboot gamepad after applying")
    sub.add_parser("reset", help="Reset ConfigV1 to defaults")
    sub.add_parser("reboot", help="Soft-reboot gamepad via 0xA4")
    p_df = sub.add_parser("dump-df", help="Dump DataFlash via 0xAE")
    p_df.add_argument("out", type=Path)
    p_df.add_argument("--size", type=lambda x: int(x, 0), default=0x1000)
    p_bl = sub.add_parser("dump-boot", help="Dump 24 KB bootloader (0x0000..0x5FFF) via 0xAE")
    p_bl.add_argument("out", type=Path)
    args = parser.parse_args()
    if args.adapter and args.cmd in ("export", "apply", "reset"):
        raise ValueError(f"Command {args.cmd!r} is for gamepad ConfigV1; use --via-24g or direct USB")

    trace_fn, trace_close = make_trace_logger(args.trace)
    tr = None
    try:
        if args.via_24g:
            tr = open_24g_adapter(args.device, trace=trace_fn, allow_idle=False)
            route = ROUTE_24G_TUNNEL
        elif args.adapter:
            tr = open_24g_adapter(args.device, trace=trace_fn, allow_idle=True)
            route = ROUTE_LOCAL
        else:
            tr = open_runtime_gamepad(args.device, trace=trace_fn)
            route = ROUTE_LOCAL
        cli = VendorHidClient(tr, route=route)
        if args.cmd == "info":
            info = cli.get_info()
            if info.is_dumper:
                print(f"Service Dumper (0xAE): ver={info.version}, feat=0x{info.features:02X} (Stock BLE, ConfigV1 unavailable)")
            else:
                cfg = cli.read_config()
                print(f"MultiV2 v{info.version}: active={info.profile_name}, cfg={info.cfg_size}B, feat=0x{info.features:02X}")
                print(json.dumps(cfg.to_dict(), indent=2))
        elif args.cmd == "export":
            cfg = cli.read_config()
            cfg.save_json(args.out)
            print(f"Saved ConfigV1 to {args.out}")
        elif args.cmd == "apply":
            cfg = ConfigV1.load_json(args.src)
            cli.write_config(cfg)
            print("ConfigV1 written to DataFlash.")
            if args.reboot:
                cli.reboot()
                print("Reboot command sent.")
        elif args.cmd == "reset":
            cli.reset_config()
            print("ConfigV1 reset to defaults.")
        elif args.cmd == "reboot":
            cli.reboot()
            print("Reboot command sent.")
        elif args.cmd == "dump-df":
            if args.size <= 0:
                raise ValueError(f"--size must be positive, got {args.size}")
            data = cli.dump_dataflash(args.size)
            args.out.write_bytes(data)
            print(f"Dumped {len(data)} B of DataFlash to {args.out}")
        elif args.cmd == "dump-boot":
            data = cli.dump_bootloader()
            args.out.write_bytes(data)
            print(f"Dumped {len(data)} B of Bootloader to {args.out}")
    finally:
        if tr is not None:
            tr.close()
        trace_close()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)
