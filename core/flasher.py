import argparse
import hashlib
import shutil
import struct
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

BOOT_VID = 0x2DC8
BOOT_PIDS = (0x2065, 0x2068)
DAT_TO_BOOT_PID = {0x2066: 0x2065, 0x2069: 0x2068}
RUNTIME_PIDS = (0x2066, 0x2069, 0x207D)
VENDOR_USAGE_PAGE = 0xFFA0

MAGIC = 0x05
OP_INIT = 0x00C0
OP_CRC = 0x00C3
OP_ERASE = 0x0004
OP_WRITE = 0x0003
OP_WRITE_ALT = 0x0002
OP_FINISH = 0x0007

CMD_ENTER_BOOT = 0x50

STATUS_OK = 0x0000
STATUS_BUSY = 0x0010

SECTOR_SIZE = 0x1000
MAX_CHUNK = 0x2E
MIN_BOOT_OUT_LEN = 18 + MAX_CHUNK
MIN_BOOT_IN_LEN = 20
APP_FLASH_START = 0x6000
APP_FLASH_END = 0x70000

REBOOT_CONFIRMED = "confirmed"
REBOOT_DISCONNECTED = "disconnected_unconfirmed"


def crc16_modbus(data: bytes) -> int:
    crc = 0xFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            if crc & 1:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
    return crc & 0xFFFF


@dataclass(frozen=True)
class DatSection:
    version: int
    base_addr: int
    payload_len: int
    pid: int
    beta: int
    rev: int
    reserved: int
    payload: bytes

    @property
    def addr_flag(self) -> int:
        return 0 if self.base_addr in (0x5000, 0x6000) else 0x80000000


@dataclass(frozen=True)
class FlashPlan:
    source_path: Path | None
    raw_bytes: bytes
    sha256: str
    sections: tuple[DatSection, ...]
    section_checks: tuple[dict, ...]
    target_pid: int | None
    expected_boot_pids: tuple[int, ...]
    total_bytes: int
    sectors: int

    def write_backup(self, backup_dir: Path, filename: str | None = None) -> Path:
        backup_dir.mkdir(parents=True, exist_ok=True)
        base = Path(filename) if filename else (self.source_path or Path("firmware.dat"))
        ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        dst = backup_dir / f"{base.stem}_{ts}{base.suffix or '.dat'}"
        dst.write_bytes(self.raw_bytes)
        return dst


@dataclass(frozen=True)
class BootBinding:
    boot_pids: tuple[int, ...]
    expected_serial: str | None
    pre_existing_boot_paths: frozenset[str] = frozenset()
    allow_empty_serial: bool = True


def parse_dat_bytes(raw: bytes, source_name: str = "<bytes>") -> list[DatSection]:
    sections: list[DatSection] = []
    off = 0
    while off + 28 <= len(raw):
        ver, addr, plen, pid, beta, rev, rsv = struct.unpack_from("<7I", raw, off)
        if plen == 0 or plen == 0xFFFFFFFF:
            if any(b not in (0x00, 0xFF) for b in raw[off:]):
                raise ValueError(f"Unexpected non-padding data after zero/empty header at 0x{off:x}")
            break
        end = off + 28 + plen
        if end > len(raw):
            raise ValueError(f"Truncated .dat section at 0x{off:x}: need {plen}B")
        sections.append(DatSection(ver, addr, plen, pid, beta, rev, rsv, raw[off + 28 : end]))
        off = end
    else:
        if off < len(raw):
            raise ValueError(f"Trailing truncated header at 0x{off:x}: {len(raw) - off}B")
    if not sections:
        raise ValueError(f"No valid firmware sections in {source_name}")
    return sections


def parse_dat(path: Path) -> list[DatSection]:
    return parse_dat_bytes(path.read_bytes(), str(path))


def validate_dat_sections(
    sections: list[DatSection] | tuple[DatSection, ...],
    flash_start: int = APP_FLASH_START,
    flash_end: int = APP_FLASH_END,
) -> None:
    if not sections:
        raise ValueError("Firmware plan contains no sections")
    erase_ranges: list[tuple[int, int]] = []
    for sec in sections:
        if sec.payload_len <= 0 or sec.payload_len != len(sec.payload):
            raise ValueError(f"Invalid payload length at 0x{sec.base_addr:08x}: {sec.payload_len}")
        if sec.base_addr < flash_start or sec.base_addr % SECTOR_SIZE:
            raise ValueError(f"Unsafe/unaligned flash address: 0x{sec.base_addr:08x}")
        end = sec.base_addr + sec.payload_len
        erase_end = sec.base_addr + ((sec.payload_len + SECTOR_SIZE - 1) // SECTOR_SIZE) * SECTOR_SIZE
        if end > flash_end or erase_end > flash_end:
            raise ValueError(
                f"Flash section exceeds allowed range 0x{flash_start:08x}..0x{flash_end:08x}"
            )
        erase_ranges.append((sec.base_addr, erase_end))
    erase_ranges.sort()
    for (_, prev_end), (next_start, _) in zip(erase_ranges, erase_ranges[1:]):
        if next_start < prev_end:
            raise ValueError("Firmware sections have overlapping erase sectors")


def verify_dat_section(
    sec: DatSection,
    seed: list[int] | None = None,
    check_app_header: bool = True,
) -> dict:
    if sec.rev != 79:
        raise ValueError(f"Unsupported firmware cipher rev: r{sec.rev} (expected r79)")
    from r79_tool import decrypt_payload, load_seed_table

    seed_tbl = seed if seed is not None else load_seed_table()
    dec = decrypt_payload(sec.payload, seed_tbl)
    if len(dec) < 0x20:
        raise ValueError(f"Decrypted image too short: {len(dec)}B")
    img_end = struct.unpack_from("<I", dec, 0x14)[0]
    if not (0x18 <= img_end <= len(dec) - 8):
        raise ValueError(f"Invalid image checksum offset: 0x{img_end:x}")
    cs1_stored = struct.unpack_from("<I", dec, img_end)[0]
    cs1_calc = sum(dec[:img_end]) & 0xFFFFFFFF
    cs2_stored = struct.unpack_from("<I", dec, len(dec) - 4)[0]
    cs2_calc = sum(dec[:-4]) & 0xFFFFFFFF
    if cs1_stored != cs1_calc or cs2_stored != cs2_calc:
        raise ValueError(
            f"Corrupt firmware checksums: CS1 0x{cs1_stored:08X}!=0x{cs1_calc:08X}, "
            f"CS2 0x{cs2_stored:08X}!=0x{cs2_calc:08X}"
        )

    app_vid: int | None = None
    app_pid: int | None = None
    if check_app_header and sec.base_addr == APP_FLASH_START:
        app_pid, app_vid = struct.unpack_from("<HH", dec, 4)
        app_pid2 = struct.unpack_from("<I", dec, 8)[0]
        if app_vid != BOOT_VID:
            raise ValueError(
                f"Decrypted app VID mismatch at 0x6006: 0x{app_vid:04X} != 0x{BOOT_VID:04X}"
            )
        if app_pid != sec.pid or app_pid2 != sec.pid:
            raise ValueError(
                f"Decrypted app PID mismatch at 0x6004/0x6008: "
                f"0x{app_pid:04X}/0x{app_pid2:04X} != container PID 0x{sec.pid:04X}"
            )

    return {
        "img_end": img_end,
        "cs1": cs1_stored,
        "cs2": cs2_stored,
        "size": len(dec),
        "app_vid": app_vid,
        "app_pid": app_pid,
    }


def build_flash_plan(
    source: Path | bytes,
    *,
    seed: list[int] | None = None,
    allow_any_pid: bool = False,
    source_path: Path | None = None,
    expected_sha256: str | None = None,
    flash_start: int = APP_FLASH_START,
    flash_end: int = APP_FLASH_END,
) -> FlashPlan:
    if isinstance(source, Path):
        path = source
        raw = source.read_bytes()
        name = str(source)
    else:
        path = source_path
        raw = bytes(source)
        name = str(source_path) if source_path else "<bytes>"

    digest = hashlib.sha256(raw).hexdigest()
    if expected_sha256 is not None and digest != expected_sha256:
        raise ValueError(
            f"Firmware image changed on disk since confirmation "
            f"(expected sha256 {expected_sha256[:16]}, got {digest[:16]})"
        )

    sections = parse_dat_bytes(raw, name)
    validate_dat_sections(sections, flash_start=flash_start, flash_end=flash_end)

    sec_pids = {s.pid for s in sections}
    if not allow_any_pid:
        unknown = sorted(p for p in sec_pids if p not in DAT_TO_BOOT_PID)
        if unknown:
            pids = ", ".join(f"0x{p:04X}" for p in unknown)
            raise ValueError(f"Unsupported .dat PID ({pids})")
        if len(sec_pids) > 1:
            raise ValueError("Mixed-PID .dat file is not allowed")
        non_app = [s.base_addr for s in sections if s.base_addr != APP_FLASH_START]
        if non_app:
            addrs = ", ".join(f"0x{a:08X}" for a in non_app)
            raise ValueError(f"Unsupported non-application section base ({addrs}); expected 0x{APP_FLASH_START:04X}")

    checks = []
    for s in sections:
        check_hdr = (not allow_any_pid) or (s.pid in DAT_TO_BOOT_PID)
        checks.append(verify_dat_section(s, seed=seed, check_app_header=check_hdr))

    target_pid = next(iter(sec_pids)) if len(sec_pids) == 1 and next(iter(sec_pids)) in DAT_TO_BOOT_PID else None
    expected_boot_pids = tuple(sorted({DAT_TO_BOOT_PID[p] for p in sec_pids if p in DAT_TO_BOOT_PID})) or BOOT_PIDS
    total_bytes = sum(s.payload_len for s in sections)
    total_sectors = sum((s.payload_len + SECTOR_SIZE - 1) // SECTOR_SIZE for s in sections)

    return FlashPlan(
        source_path=path,
        raw_bytes=raw,
        sha256=digest,
        sections=tuple(sections),
        section_checks=tuple(checks),
        target_pid=target_pid,
        expected_boot_pids=expected_boot_pids,
        total_bytes=total_bytes,
        sectors=total_sectors,
    )


def parse_hid_report_caps(desc: bytes) -> tuple[int, int, int, int]:
    i, upage, rid, rsize, rcount = 0, 0, 0, 0, 0
    stack: list[tuple[int, int, int, int]] = []
    in_bits: dict[tuple[int, int], int] = {}
    out_bits: dict[tuple[int, int], int] = {}
    while i < len(desc):
        b = desc[i]
        if b == 0xFE:
            if i + 2 >= len(desc) or i + 3 + desc[i + 1] > len(desc):
                break
            i += 3 + desc[i + 1]
            continue
        sz = 4 if (b & 3) == 3 else (b & 3)
        if i + 1 + sz > len(desc):
            break
        tag = b & 0xFC
        val = int.from_bytes(desc[i + 1 : i + 1 + sz], "little")
        if tag == 0x04:
            upage = val
        elif tag == 0x84:
            rid = val
        elif tag == 0x74:
            rsize = val
        elif tag == 0x94:
            rcount = val
        elif tag == 0xA4:
            stack.append((upage, rid, rsize, rcount))
        elif tag == 0xB4 and stack:
            upage, rid, rsize, rcount = stack.pop()
        elif tag == 0x80:
            key = (upage, rid)
            in_bits[key] = in_bits.get(key, 0) + rsize * rcount
        elif tag == 0x90:
            key = (upage, rid)
            out_bits[key] = out_bits.get(key, 0) + rsize * rcount
        i += 1 + sz

    def pick(tbl: dict[tuple[int, int], int], default_rid: int) -> tuple[int, int]:
        for (up, r), bits in tbl.items():
            if up == VENDOR_USAGE_PAGE:
                return r, bits
        if tbl:
            (_, r), bits = next(iter(tbl.items()))
            return r, bits
        return default_rid, 504

    in_rid, in_b = pick(in_bits, 0x02)
    out_rid, out_b = pick(out_bits, 0x81)
    in_len = (in_b + 7) // 8 + (1 if in_rid else 0)
    out_len = (out_b + 7) // 8 + 1
    return in_rid, out_rid, in_len, out_len


def build_packet(
    out_rid: int,
    opcode: int,
    addr: int = 0,
    param_len: int = 0,
    payload: bytes = b"",
    flags: int = 0,
    addr_flag: int = 0,
    report_len: int = 64,
    chunk_len: int | None = None,
) -> bytes:
    if len(payload) > MAX_CHUNK:
        raise ValueError(f"Payload too large: {len(payload)} > {MAX_CHUNK}")
    if chunk_len is None:
        chunk_len = (param_len & 0xFFFF) if opcode == OP_ERASE else len(payload)
    crc = crc16_modbus(payload) if payload else 0
    hdr = struct.pack(
        "<BBHHHHII",
        out_rid,
        MAGIC,
        opcode & 0xFFFF,
        flags & 0xFFFF,
        chunk_len,
        crc,
        param_len & 0xFFFFFFFF,
        (addr | addr_flag) & 0xFFFFFFFF,
    )
    pkt = hdr + payload
    if len(pkt) < report_len:
        pkt += b"\x00" * (report_len - len(pkt))
    if len(pkt) > report_len:
        raise ValueError(f"Packet exceeds HID report length: {len(pkt)} > {report_len}")
    return pkt


def parse_response(raw: bytes, in_rid: int):
    if len(raw) < 20 or raw[0] != in_rid or raw[1] != MAGIC:
        return None
    status, opcode = struct.unpack_from("<HH", raw, 2)
    resp_addr = struct.unpack_from("<I", raw, 14)[0]
    resp_crc = struct.unpack_from("<H", raw, 18)[0]
    return status, opcode, resp_addr, resp_crc, raw[18:]


class HidTransport:
    def __init__(self, in_rid: int = 0x02, out_rid: int = 0x81, in_len: int = 64, out_len: int = 64):
        self.in_rid = in_rid
        self.out_rid = out_rid
        self.in_len = in_len
        self.out_len = out_len

    def write(self, data: bytes) -> None:
        raise NotImplementedError

    def read(self, timeout_ms: int = 100) -> bytes:
        raise NotImplementedError

    def drain(self) -> None:
        pass

    def close(self) -> None:
        pass


class HidApiTransport(HidTransport):
    def __init__(self, dev_info: dict, in_rid: int | None = None, out_rid: int | None = None):
        import hid

        self._dev = hid.device()
        self._dev.open_path(dev_info["path"])
        det_in, det_out, in_len, out_len = 0x02, 0x81, 64, 64
        if hasattr(self._dev, "get_report_descriptor"):
            try:
                desc = bytes(self._dev.get_report_descriptor())
            except (OSError, NotImplementedError, AttributeError):
                desc = b""
            if desc:
                try:
                    det_in, det_out, in_len, out_len = parse_hid_report_caps(desc)
                    if in_len < 20 or out_len < 20:
                        raise ValueError(f"Unsupported HID vendor report sizes: in={in_len}B, out={out_len}B")
                except Exception:
                    self._dev.close()
                    raise
        super().__init__(
            in_rid=det_in if in_rid is None else in_rid,
            out_rid=det_out if out_rid is None else out_rid,
            in_len=in_len,
            out_len=out_len,
        )

    def write(self, data: bytes) -> None:
        n = self._dev.write(data)
        if n != len(data):
            raise OSError(f"Short HID write: {n} of {len(data)} bytes")

    def read(self, timeout_ms: int = 100) -> bytes:
        return bytes(self._dev.read(self.in_len, timeout_ms))

    def drain(self) -> None:
        self._dev.set_nonblocking(1)
        try:
            for _ in range(16):
                if not self._dev.read(self.in_len):
                    break
        finally:
            try:
                self._dev.set_nonblocking(0)
            except OSError:
                pass

    def close(self) -> None:
        self._dev.close()


class TracingTransport(HidTransport):
    def __init__(self, inner: HidTransport, on_packet: Callable[[str, bytes], None]):
        super().__init__(inner.in_rid, inner.out_rid, inner.in_len, inner.out_len)
        self._inner = inner
        self._on_packet = on_packet

    def write(self, data: bytes) -> None:
        self._on_packet("TX", data)
        self._inner.write(data)

    def read(self, timeout_ms: int = 100) -> bytes:
        raw = self._inner.read(timeout_ms)
        if raw:
            self._on_packet("RX", raw)
        return raw

    def drain(self) -> None:
        self._inner.drain()

    def close(self) -> None:
        self._inner.close()


def _device_path(dev: dict) -> str:
    path = dev.get("path", b"")
    return path.decode("utf-8", errors="replace") if isinstance(path, (bytes, bytearray)) else str(path)


def device_id(dev: dict) -> str:
    serial = (dev.get("serial_number") or "").strip()
    return serial or _device_path(dev)


def boot_selector_for(dev: dict) -> str | None:
    return (dev.get("serial_number") or "").strip() or None


def format_device(dev: dict) -> str:
    return (
        f"[{dev.get('role', '?'):7s}] {dev['vendor_id']:04X}:{dev['product_id']:04X} "
        f"UP=0x{dev.get('usage_page', 0):04X} id={device_id(dev)!r} {dev.get('product_string', '')}"
    )


def select_device(devs: list[dict], selector: str | None = None, role_label: str = "device") -> dict:
    if not devs:
        raise RuntimeError(f"No matching {role_label} found.")
    q = (selector or "").strip()
    if q:
        ql = q.lower()
        exact = [d for d in devs if device_id(d) == q or _device_path(d) == q]
        if len(exact) == 1:
            return exact[0]
        matches = exact or [
            d for d in devs
            if ql in device_id(d).lower() or ql in _device_path(d).lower()
        ]
        if not matches:
            avail = "\n  ".join(format_device(d) for d in devs)
            raise RuntimeError(f"No {role_label} matched --device {selector!r}. Available:\n  {avail}")
        if len(matches) > 1:
            avail = "\n  ".join(format_device(d) for d in matches)
            raise RuntimeError(f"Ambiguous --device {selector!r} for {role_label}:\n  {avail}")
        return matches[0]
    if len(devs) > 1:
        avail = "\n  ".join(format_device(d) for d in devs)
        raise RuntimeError(f"Multiple {role_label}s found; specify --device <id>:\n  {avail}")
    return devs[0]


def match_bound_bootloader(
    all_devs: list[dict],
    binding: BootBinding,
    boot_label: str = "bootloader",
) -> dict | None:
    boot_devs = [
        d for d in all_devs
        if d["role"] == "boot" and d["product_id"] in binding.boot_pids
    ]
    if not boot_devs:
        return None

    if binding.expected_serial:
        exact = [
            d for d in boot_devs
            if (d.get("serial_number") or "").strip() == binding.expected_serial
        ]
        if len(exact) == 1:
            return exact[0]
        if len(exact) > 1:
            avail = "\n  ".join(format_device(d) for d in exact)
            raise RuntimeError(
                f"Multiple {boot_label} devices share serial {binding.expected_serial!r}:\n  {avail}"
            )
        if not binding.allow_empty_serial:
            return None
        new_empty = [
            d for d in boot_devs
            if not (d.get("serial_number") or "").strip()
            and _device_path(d) not in binding.pre_existing_boot_paths
        ]
        if len(new_empty) == 1:
            return new_empty[0]
        if len(new_empty) > 1:
            avail = "\n  ".join(format_device(d) for d in new_empty)
            raise RuntimeError(
                f"Multiple new {boot_label} devices with empty serial found; "
                f"specify --device <id>:\n  {avail}"
            )
        return None

    new_boots = [
        d for d in boot_devs
        if _device_path(d) not in binding.pre_existing_boot_paths
    ]
    if len(new_boots) == 1:
        return new_boots[0]
    if len(new_boots) > 1:
        avail = "\n  ".join(format_device(d) for d in new_boots)
        raise RuntimeError(f"Multiple new {boot_label} devices found; specify --device <id>:\n  {avail}")
    return None


def open_transport(
    dev_info: dict,
    in_rid: int | None = None,
    out_rid: int | None = None,
    retries: int = 5,
    retry_delay: float = 0.25,
    trace: Callable[[str, bytes], None] | None = None,
    transport_cls: type[HidTransport] = HidApiTransport,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> HidTransport:
    last_err: Exception | None = None
    for attempt in range(max(1, retries)):
        try:
            tr = transport_cls(dev_info, in_rid=in_rid, out_rid=out_rid)
            return TracingTransport(tr, trace) if trace else tr
        except OSError as exc:
            last_err = exc
            if attempt + 1 < retries:
                sleep_fn(retry_delay)
    raise last_err if last_err else OSError("Failed to open HID device")


def make_trace_logger(target: str | None) -> tuple[Callable[[str, bytes], None] | None, Callable[[], None]]:
    if not target:
        return None, lambda: None
    fp = sys.stderr if target == "-" else open(target, "a", encoding="utf-8")
    t0 = time.monotonic()

    def log(direction: str, data: bytes) -> None:
        dt_ms = (time.monotonic() - t0) * 1000.0
        fp.write(f"[{dt_ms:8.1f}ms] {direction} ({len(data):2d}B): {data.hex(' ')}\n")
        fp.flush()

    def close() -> None:
        if fp is not sys.stderr:
            fp.close()

    return log, close


def enumerate_devices() -> list[dict]:
    import hid

    found = []
    for vid in (BOOT_VID, 0x045E):
        for d in hid.enumerate(vid):
            pid = d["product_id"]
            up = d.get("usage_page", 0)
            ifnum = d.get("interface_number", None)
            if vid == BOOT_VID and pid in BOOT_PIDS:
                role = "boot"
            elif vid == BOOT_VID and pid in RUNTIME_PIDS and (
                up == VENDOR_USAGE_PAGE
                or (up == 0 and (ifnum == 1 or (pid == 0x207D and ifnum == 0)))
            ):
                role = "runtime"
            elif vid == 0x045E and pid == 0x0B22 and d.get("bus_type", 1) != 2 and (
                up == VENDOR_USAGE_PAGE or (up == 0 and ifnum == 1)
            ):
                role = "runtime"
            else:
                continue
            found.append({**d, "role": role})
    found.sort(key=lambda d: (d["role"] != "boot", d.get("usage_page", 0) != VENDOR_USAGE_PAGE))
    return found


def backup_firmware_file(src: Path, backup_dir: Path) -> Path:
    backup_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    dst = backup_dir / f"{src.stem}_{ts}{src.suffix}"
    shutil.copy2(src, dst)
    return dst


def build_enter_boot_packet(out_rid: int = 0x81, report_len: int = 64) -> bytes:
    pkt = bytes([out_rid & 0xFF, 0x00, CMD_ENTER_BOOT])
    return pkt.ljust(report_len, b"\x00")


def reboot_to_bootloader(transport: HidTransport) -> None:
    transport.write(build_enter_boot_packet(transport.out_rid, transport.out_len))


def wait_for_bootloader(
    timeout_s: float = 5.0,
    poll_s: float = 0.25,
    selector: str | None = None,
    allow_empty_serial: bool = False,
    existing_paths: set[str] | frozenset[str] | None = None,
    boot_pids: tuple[int, ...] = BOOT_PIDS,
) -> dict | None:
    deadline = time.monotonic() + timeout_s
    q = (selector or "").strip()
    last_devs: list[dict] = []
    boot_label = f"bootloader ({BOOT_VID:04X}:{'/'.join(f'{p:04X}' for p in boot_pids)})"
    binding = (
        BootBinding(
            boot_pids=boot_pids,
            expected_serial=q or None,
            pre_existing_boot_paths=frozenset(existing_paths or ()),
            allow_empty_serial=True,
        )
        if allow_empty_serial
        else None
    )

    while True:
        all_devs = enumerate_devices()
        devs = [d for d in all_devs if d["role"] == "boot" and d["product_id"] in boot_pids]
        if devs:
            last_devs = devs
            if binding is not None:
                found = match_bound_bootloader(all_devs, binding, boot_label)
                if found is not None:
                    return found
            else:
                return select_device(devs, selector, boot_label)
        now = time.monotonic()
        if now >= deadline:
            break
        time.sleep(min(poll_s, max(0.0, deadline - now)))

    if q and allow_empty_serial and last_devs:
        avail = "\n  ".join(format_device(d) for d in last_devs)
        raise RuntimeError(
            f"No {boot_label} matched bound serial {q!r}; refusing to open unmatched device(s):\n  {avail}"
        )
    return None


class BootloaderClient:
    def __init__(
        self,
        transport: HidTransport,
        sleep_fn: Callable[[float], None] = time.sleep,
        flash_start: int = APP_FLASH_START,
        flash_end: int = APP_FLASH_END,
    ):
        self.tr = transport
        self._sleep = sleep_fn
        self.flash_start = flash_start
        self.flash_end = flash_end

    def _validate_transport(self) -> None:
        if self.tr.out_len < MIN_BOOT_OUT_LEN:
            raise ValueError(
                f"HID output report too short for bootloader protocol: {self.tr.out_len} < {MIN_BOOT_OUT_LEN}"
            )
        if self.tr.in_len < MIN_BOOT_IN_LEN:
            raise ValueError(
                f"HID input report too short for bootloader protocol: {self.tr.in_len} < {MIN_BOOT_IN_LEN}"
            )

    def _validate_sections(self, sections: list[DatSection] | tuple[DatSection, ...]) -> None:
        validate_dat_sections(sections, self.flash_start, self.flash_end)

    def _send(
        self,
        opcode: int,
        addr: int = 0,
        param_len: int = 0,
        payload: bytes = b"",
        addr_flag: int = 0,
        chunk_len: int | None = None,
    ):
        pkt = build_packet(
            self.tr.out_rid,
            opcode,
            addr=addr,
            param_len=param_len,
            payload=payload,
            addr_flag=addr_flag,
            report_len=self.tr.out_len,
            chunk_len=chunk_len,
        )
        self.tr.write(pkt)

    def query_info(self, size: int = 46) -> bytes:
        self._validate_transport()
        for _ in range(5):
            self._send(OP_INIT, addr=0, param_len=0x30, chunk_len=MAX_CHUNK)
            resp = parse_response(self.tr.read(200), self.tr.in_rid)
            if resp and resp[0] == STATUS_OK and resp[1] == OP_INIT:
                return resp[4][:size]
            self._sleep(0.05)
        raise TimeoutError("Bootloader did not respond to OP_INIT (0xC0)")

    def query_sector_crc(self, addr: int, size: int, addr_flag: int = 0) -> int | None:
        self._validate_transport()
        payload = struct.pack("<3I", addr & 0xFFFFFFFF, size & 0xFFFFFFFF, 0)
        expect_addr = addr & 0x3FFFFFFF
        for _ in range(10):
            self._send(OP_CRC, addr=addr, param_len=size, payload=payload, addr_flag=addr_flag)
            empty = 0
            for _ in range(10):
                resp = parse_response(self.tr.read(50), self.tr.in_rid)
                if resp and resp[1] == OP_CRC:
                    empty = 0
                    if resp[0] == STATUS_OK and resp[2] == expect_addr:
                        return resp[3]
                    if resp[0] == STATUS_BUSY and resp[2] in (0, expect_addr):
                        self._sleep(0.01)
                        continue
                    break
                elif not resp:
                    empty += 1
                    self._sleep(0.01)
                    if empty >= 5:
                        break
        return None

    def erase_sector(self, addr: int, size: int = SECTOR_SIZE, addr_flag: int = 0) -> None:
        self._validate_transport()
        expect_addr = addr & 0x3FFFFFFF
        for _ in range(3):
            self._send(OP_ERASE, addr=addr, param_len=size, addr_flag=addr_flag)
            empty = 0
            for _ in range(200):
                resp = parse_response(self.tr.read(50), self.tr.in_rid)
                if resp and resp[1] == OP_ERASE:
                    empty = 0
                    if resp[0] == STATUS_OK and resp[2] in (0, expect_addr):
                        return
                    if resp[0] == STATUS_BUSY and resp[2] in (0, expect_addr):
                        self._sleep(0.01)
                        continue
                    break
                elif not resp:
                    empty += 1
                    self._sleep(0.01)
                    if empty >= 20:
                        break
        raise TimeoutError(f"Erase failed at 0x{addr:08x}")

    def write_chunk(self, addr: int, data: bytes, total_len: int, addr_flag: int = 0, retries: int = 3) -> None:
        self._validate_transport()
        expect_addr = addr & 0x3FFFFFFF
        for _ in range(retries):
            self._send(OP_WRITE, addr=addr, param_len=total_len, payload=data, addr_flag=addr_flag)
            empty = 0
            for _ in range(50):
                resp = parse_response(self.tr.read(50), self.tr.in_rid)
                if resp and resp[1] == OP_WRITE:
                    empty = 0
                    if resp[0] == STATUS_OK and resp[2] in (0, expect_addr):
                        return
                    if resp[0] == STATUS_BUSY and resp[2] in (0, expect_addr):
                        self._sleep(0.005)
                        continue
                    break
                elif not resp:
                    empty += 1
                    self._sleep(0.005)
                    if empty >= 10:
                        break
        raise TimeoutError(f"Write failed at 0x{addr:08x} ({len(data)}B)")

    def finish(self) -> str:
        self._validate_transport()
        self._send(OP_FINISH, addr=0, param_len=0, addr_flag=0)
        for _ in range(10):
            try:
                raw = self.tr.read(100)
            except OSError:
                return REBOOT_DISCONNECTED
            resp = parse_response(raw, self.tr.in_rid)
            if resp and resp[1] == OP_FINISH:
                if resp[0] == STATUS_OK:
                    return REBOOT_CONFIRMED
                if resp[0] == STATUS_BUSY:
                    self._sleep(0.01)
                    continue
                raise OSError(f"Finish/reboot rejected by bootloader (status=0x{resp[0]:04X})")
        raise TimeoutError("Finish/reboot command was not acknowledged")

    def flash_sections(
        self,
        sections: list[DatSection] | tuple[DatSection, ...],
        on_progress: Callable[[int, int, str], None] | None = None,
        force_erase: bool = False,
        verify: bool = True,
    ) -> dict:
        self._validate_sections(sections)
        self._validate_transport()

        def _notify(done: int, total: int, stage: str) -> None:
            if on_progress is not None:
                try:
                    on_progress(done, total, stage)
                except Exception:
                    pass

        total_bytes = sum(s.payload_len for s in sections)
        done_bytes = 0
        skipped_sectors = 0
        written_sectors = 0

        for sec in sections:
            offset = 0
            while offset < sec.payload_len:
                sector_len = min(SECTOR_SIZE, sec.payload_len - offset)
                sector_addr = sec.base_addr + offset
                sector_data = sec.payload[offset : offset + sector_len]
                want_crc = crc16_modbus(sector_data)

                dev_crc = None if force_erase else self.query_sector_crc(sector_addr, sector_len, sec.addr_flag)
                if dev_crc is not None and dev_crc == want_crc:
                    skipped_sectors += 1
                    done_bytes += sector_len
                    offset += sector_len
                    _notify(done_bytes, total_bytes, f"skip 0x{sector_addr:05x}")
                    continue

                _notify(done_bytes, total_bytes, f"erase 0x{sector_addr:05x}")
                self.erase_sector(sector_addr, SECTOR_SIZE, sec.addr_flag)

                sub_off = 0
                while sub_off < sector_len:
                    chunk = sector_data[sub_off : sub_off + MAX_CHUNK]
                    self.write_chunk(sector_addr + sub_off, chunk, sec.payload_len, sec.addr_flag)
                    sub_off += len(chunk)
                    done_bytes += len(chunk)
                    _notify(done_bytes, total_bytes, f"write 0x{sector_addr + sub_off:05x}")

                if verify:
                    _notify(done_bytes, total_bytes, f"verify 0x{sector_addr:05x}")
                    got_crc = self.query_sector_crc(sector_addr, sector_len, sec.addr_flag)
                    if got_crc != want_crc:
                        got_s = "None" if got_crc is None else f"0x{got_crc:04X}"
                        raise OSError(
                            f"Post-write CRC mismatch at 0x{sector_addr:05x}: "
                            f"expected 0x{want_crc:04X}, got {got_s}"
                        )

                written_sectors += 1
                offset += sector_len

        finish_status = self.finish()
        _notify(total_bytes, total_bytes, "done")
        return {
            "total_bytes": total_bytes,
            "skipped_sectors": skipped_sectors,
            "written_sectors": written_sectors,
            "finish_status": finish_status,
        }


def main():
    parser = argparse.ArgumentParser(description="8BitDo Ultimate 3C+ cross-platform HID flasher")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="List connected 8BitDo boot/runtime HID devices")
    p_boot = sub.add_parser("boot", help="Reboot running device (2DC8:2066/2069/207D or 045E:0B22) into BOOT mode via USB if1")
    p_boot.add_argument("--device", help="Select device by serial number or HID path")

    p_flash = sub.add_parser("flash", help="Flash a .dat image in BOOT mode (2DC8:2065/2068)")
    p_flash.add_argument("dat", type=Path, help="Path to .dat firmware file")
    p_flash.add_argument("--force", action="store_true", help="Erase and rewrite all sectors")
    p_flash.add_argument("--backup-dir", type=Path, help="Copy .dat to backup directory before flashing")
    p_flash.add_argument("--in-rid", type=lambda x: int(x, 0), help="Override HID Input Report ID")
    p_flash.add_argument("--out-rid", type=lambda x: int(x, 0), help="Override HID Output Report ID")
    p_flash.add_argument("--auto-boot", action="store_true", help="Auto-reboot runtime device into matching BOOT mode")
    p_flash.add_argument("--allow-any-pid", action="store_true", help="Allow unknown, non-0x6000, or mixed-PID .dat sections")
    p_flash.add_argument("--device", help="Select gamepad by serial number or HID path")
    p_flash.add_argument("--no-verify", action="store_true", help="Skip post-write sector CRC verification")
    p_flash.add_argument("--trace", nargs="?", const="-", help="Log raw HID packets to stderr or file")
    args = parser.parse_args()

    if args.cmd == "list":
        devs = enumerate_devices()
        if not devs:
            print("No 8BitDo devices found.")
            return
        for d in devs:
            print(format_device(d))
        return
    if args.cmd == "boot":
        all_devs = enumerate_devices()
        pre_boot_paths = {_device_path(d) for d in all_devs if d["role"] == "boot"}
        rt = [d for d in all_devs if d["role"] == "runtime"]
        dev = select_device(rt, args.device, "running 8BitDo device (USB if1)")
        boot_sel = boot_selector_for(dev)
        tr = open_transport(dev)
        try:
            try:
                reboot_to_bootloader(tr)
            except OSError:
                pass
        finally:
            tr.close()
        boot_pids = (0x2065,) if dev["product_id"] == 0x2066 else (0x2068,)
        boot_label = f"{BOOT_VID:04X}:{boot_pids[0]:04X}"
        print(f"Sent enter-bootloader command (0x50), waiting for {boot_label}...")
        if wait_for_bootloader(
            selector=boot_sel,
            allow_empty_serial=True,
            existing_paths=pre_boot_paths,
            boot_pids=boot_pids,
        ):
            print(f"Device is now in BOOT mode ({boot_label}).")
        else:
            print(f"Timed out waiting for {boot_label}.", file=sys.stderr)
            sys.exit(1)
        return

    plan = build_flash_plan(args.dat, allow_any_pid=args.allow_any_pid)
    for i, (s, chk) in enumerate(zip(plan.sections, plan.section_checks)):
        print(
            f"Section {i}: v{s.version/100:.2f} r{s.rev} PID=0x{s.pid:04X} "
            f"base=0x{s.base_addr:04X} len={s.payload_len} B "
            f"(CS1={chk['cs1']:08X} CS2={chk['cs2']:08X} OK)"
        )
    trace_fn, trace_close = make_trace_logger(args.trace)
    try:
        if args.backup_dir:
            bkp = plan.write_backup(args.backup_dir)
            print(f"Backed up to {bkp}")
        expected_boot_pids = plan.expected_boot_pids
        boot_label = f"{BOOT_VID:04X}:{'/'.join(f'{p:04X}' for p in expected_boot_pids)}"
        all_devs = enumerate_devices()
        pre_boot_paths = {_device_path(d) for d in all_devs if d["role"] == "boot"}
        devs = [d for d in all_devs if d["role"] == "boot" and d["product_id"] in expected_boot_pids]
        dev = None
        if devs:
            dev = select_device(devs, args.device, f"bootloader ({boot_label})")
        elif args.auto_boot:
            sec_pids = {s.pid for s in plan.sections}
            target_pids = tuple(p for p in DAT_TO_BOOT_PID if p in sec_pids)
            if not target_pids:
                print(
                    "Skipping --auto-boot: image PID is not a supported auto-boot runtime device (0x2066/0x2069).",
                    file=sys.stderr,
                )
            rt = [
                d for d in all_devs
                if d["role"] == "runtime" and (
                    (d["vendor_id"] == BOOT_VID and d["product_id"] in target_pids)
                    or (
                        0x2069 in target_pids
                        and (
                            (d["vendor_id"] == BOOT_VID and d["product_id"] == 0x207D)
                            or (d["vendor_id"] == 0x045E and d["product_id"] == 0x0B22)
                        )
                    )
                )
            ]
            if rt:
                rt_label = ", ".join(
                    "2DC8:2069/207D or 045E:0B22" if p == 0x2069 else f"2DC8:{p:04X}"
                    for p in target_pids
                )
                rt_dev = select_device(rt, args.device, f"running device ({rt_label})")
                boot_sel = boot_selector_for(rt_dev)
                tr_rt = open_transport(rt_dev, trace=trace_fn)
                try:
                    try:
                        reboot_to_bootloader(tr_rt)
                    except OSError:
                        pass
                finally:
                    tr_rt.close()
                dev = wait_for_bootloader(
                    selector=boot_sel,
                    allow_empty_serial=True,
                    existing_paths=pre_boot_paths,
                    boot_pids=expected_boot_pids,
                )
        if dev is None:
            print(f"Bootloader device ({boot_label}) not found.", file=sys.stderr)
            sys.exit(1)
        tr = open_transport(dev, in_rid=args.in_rid, out_rid=args.out_rid, trace=trace_fn)
        try:
            client = BootloaderClient(tr)
            info = client.query_info()
            info_hex = info.rstrip(b"\x00").hex()
            print(f"Bootloader info: {info_hex}")

            def prog(done: int, total: int, stage: str):
                pct = (done * 100) // total if total else 100
                print(f"\r  [{pct:3d}%] {done}/{total} B  ({stage:<18s})", end="", flush=True)

            stats = client.flash_sections(
                plan.sections,
                on_progress=prog,
                force_erase=args.force,
                verify=not args.no_verify,
            )
            print(
                f"\nFlashed {stats['total_bytes']} B "
                f"(written={stats['written_sectors']} sectors, skipped={stats['skipped_sectors']})"
            )
            if stats["finish_status"] != REBOOT_CONFIRMED:
                print(
                    "Warning: USB disconnected before OP_FINISH ACK (reboot unconfirmed; verify device restart).",
                    file=sys.stderr,
                )
        finally:
            tr.close()
    finally:
        trace_close()


if __name__ == "__main__":
    _repo_root = str(Path(__file__).resolve().parent.parent)
    if _repo_root not in sys.path:
        sys.path.insert(0, _repo_root)
    try:
        main()
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)
