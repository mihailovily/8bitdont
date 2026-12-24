import argparse
import contextlib
import ctypes
import hashlib
import json
import os
import struct
import sys
import tempfile
from datetime import datetime
from pathlib import Path

from r79_tool import decrypt_dat, encrypt_dat, fix_checksums, load_seed_table

DEFAULT_DAT = "Ultimate_3C_Plus_r79_V1.02.dat"
BLOBS_PATH = Path(__file__).resolve().parent / "patches" / "ble_blobs.json"
V2_BLOB_PATH = Path(__file__).resolve().parent / "patches" / "ble_v2_blob.json"
DUMPER_BLOB_PATH = Path(__file__).resolve().parent / "patches" / "dumper_blob.json"
PROFILE_KEYS = ("0b13", "0b22", "v2", "dumper")
PROFILE_ALIASES = {
    "0b13": "0b13", "series": "0b13",
    "0b22": "0b22", "elite": "0b22",
    "v2": "v2", "multi": "v2",
    "dumper": "dumper",
}
RMAP_FILE_OFF = 0x3322C
A2 = 12

_PROFILES_CACHE: dict | None = None


def load_v2_blob(path: Path = V2_BLOB_PATH) -> dict:
    if not path.is_file():
        raise FileNotFoundError(f"Missing v2 blob: {path} (run python csrc/build_v2.py)")
    raw = json.loads(path.read_text(encoding="utf-8"))
    if raw.get("target") != "3c_plus_r79_v1.02" or raw.get("format") != 2:
        raise ValueError(
            f"Unexpected v2 blob metadata in {path}: "
            f"target={raw.get('target')!r}, format={raw.get('format')!r}"
        )
    chunks = [
        {
            "name": c["name"],
            "va": int(c["va"], 16),
            "file_off": int(c["file_off"], 16),
            "data": bytes.fromhex(c["data"]),
        }
        for c in raw["chunks"]
    ]
    tail_ends = [c["va"] + len(c["data"]) for c in chunks if c["name"].startswith(".tail_")]
    if not tail_ends:
        raise ValueError(f"Missing .tail_* chunk in v2 blob: {path}")
    tail_end = max(tail_ends)
    return {
        "format": 2,
        "name": "Multi-Profile v2",
        "vid_pid": "DInput / 0B13 / 0B22",
        "suffix": "_MultiV2",
        "desc": "3 BLE Profiles + ConfigV1 (DataFlash) + USB if1 (0xA0..0xAE) • 56 sectors",
        "image_size": raw["image_size"],
        "tail_used": tail_end - 0x0003922C,
        "tail_limit": raw["image_size"] - 0x3322C - 4,
        "symbols": raw.get("symbols", {}),
        "chunks": chunks,
    }


def load_dumper_blob(path: Path = DUMPER_BLOB_PATH) -> dict:
    if not path.is_file():
        raise FileNotFoundError(f"Missing dumper blob: {path} (run python csrc/build_dumper.py)")
    raw = json.loads(path.read_text(encoding="utf-8"))
    if raw.get("target") != "3c_plus_r79_v1.02" or raw.get("format") != 3:
        raise ValueError(
            f"Unexpected dumper blob metadata in {path}: "
            f"target={raw.get('target')!r}, format={raw.get('format')!r}"
        )
    chunks = [
        {
            "name": c["name"],
            "va": int(c["va"], 16),
            "file_off": int(c["file_off"], 16),
            "data": bytes.fromhex(c["data"]),
        }
        for c in raw["chunks"]
    ]
    tail_ends = [c["va"] + len(c["data"]) for c in chunks if c["name"].startswith(".tail_")]
    if not tail_ends:
        raise ValueError(f"Missing .tail_* chunk in dumper blob: {path}")
    tail_end = max(tail_ends)
    return {
        "format": 3,
        "name": "Stock + 0xAE Service Dumper",
        "vid_pid": "2DC8:2066 (Stock BLE)",
        "suffix": "_Dumper0xAE",
        "desc": "Stock-size 209 920 B • Bootloader & DataFlash dump via USB if1 (0xAE)",
        "image_size": raw["image_size"],
        "tail_used": tail_end - 0x0003922C,
        "tail_limit": 464,
        "symbols": raw.get("symbols", {}),
        "chunks": chunks,
    }


def load_profiles(
    path: Path = BLOBS_PATH,
    v2_path: Path = V2_BLOB_PATH,
    dumper_path: Path = DUMPER_BLOB_PATH,
) -> dict:
    if not path.is_file():
        raise FileNotFoundError(f"Missing patch blobs: {path} (run python csrc/build.py)")
    raw = json.loads(path.read_text(encoding="utf-8"))
    if raw.get("target") != "3c_plus_r79_v1.02" or raw.get("format") != 1:
        raise ValueError(
            f"Unexpected v1 blob metadata in {path}: "
            f"target={raw.get('target')!r}, format={raw.get('format')!r}"
        )
    out = {}
    for key, p in raw["profiles"].items():
        out[key] = {
            **p,
            "format": 1,
            "image_size": 209920,
            "tail_limit": 464,
            "pnp_id": bytes.fromhex(p["pnp_id"]),
            "rmap_va": int(p["rmap_va"], 16),
            "rumble_va": int(p["rumble_va"], 16),
            "chunks": [
                {
                    "name": c["name"],
                    "va": int(c["va"], 16),
                    "file_off": int(c["file_off"], 16),
                    "data": bytes.fromhex(c["data"]),
                }
                for c in p["chunks"]
            ],
        }
    if v2_path.is_file():
        out["v2"] = load_v2_blob(v2_path)
    if dumper_path.is_file():
        out["dumper"] = load_dumper_blob(dumper_path)
    return out


def get_profiles(
    path: Path = BLOBS_PATH,
    v2_path: Path = V2_BLOB_PATH,
    dumper_path: Path = DUMPER_BLOB_PATH,
) -> dict:
    global _PROFILES_CACHE
    if path == BLOBS_PATH and v2_path == V2_BLOB_PATH and dumper_path == DUMPER_BLOB_PATH:
        if _PROFILES_CACHE is None:
            _PROFILES_CACHE = load_profiles(path, v2_path, dumper_path)
        return _PROFILES_CACHE
    return load_profiles(path, v2_path, dumper_path)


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
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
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
        sub = "CH585 RV32IMAC • 045E:0B13 / 045E:0B22 / Multi-Profile v2 • 4-Ch Rumble"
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


def encode_c_li_hw(rd: int, imm: int) -> int:
    if rd == 0 or not (-32 <= imm <= 31):
        raise ValueError(f"c.li out of range: rd={rd}, imm={imm}")
    return 0x4001 | (((imm >> 5) & 1) << 12) | (rd << 7) | ((imm & 0x1F) << 2)


def select_dat_file(work_dir: Path, script_dir: Path, profiles: dict) -> Path:
    seen = set()
    candidates = []
    skip_suffixes = tuple(f"{p['suffix']}.dat" for p in profiles.values())
    for search_dir in (script_dir / "firmware", work_dir, script_dir):
        if not search_dir.is_dir():
            continue
        for p in search_dir.glob("*.dat"):
            rp = p.resolve()
            if rp in seen or p.name.endswith(skip_suffixes) or "adapter" in p.name.lower():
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


def select_profile(profiles: dict) -> str:
    keys = [k for k in PROFILE_KEYS if k in profiles]
    default_key = keys[0]
    UI.section("Select Target BLE Profile")
    for i, key in enumerate(keys, 1):
        cfg = profiles[key]
        mark = f" {UI.GREEN}[default]{UI.RESET}" if key == default_key else ""
        print(f"  {UI.CYAN}{i}.{UI.RESET} {UI.BOLD}{cfg['name']}{UI.RESET} ({cfg['vid_pid']}){mark}")
        print(f"     {UI.DIM}{cfg['desc']}{UI.RESET}")

    opts = " / ".join(str(i) for i in range(1, len(keys) + 1))
    raw_in = input(
        f"\n  {UI.BOLD}Enter{UI.RESET} -> {UI.GREEN}1 ({profiles[default_key]['name']}){UI.RESET}, or {opts}: "
    ).strip().lower()
    if not raw_in:
        return default_key
    if raw_in.isdigit() and 1 <= int(raw_in) <= len(keys):
        return keys[int(raw_in) - 1]
    mapped = PROFILE_ALIASES.get(raw_in)
    if mapped and mapped in profiles:
        return mapped
    raise ValueError(f"Unknown profile selection: {raw_in}")


def calc_checksums(bin_data: bytes):
    if len(bin_data) < 0x20:
        raise ValueError(f"Firmware image too short: {len(bin_data)}B")
    img_end = struct.unpack_from("<I", bin_data, 0x14)[0]
    if not (0x18 <= img_end <= len(bin_data) - 8):
        raise ValueError(f"Invalid image checksum offset: 0x{img_end:x}")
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
        ("stop_rumble (0x0F17E)",       struct.unpack_from("<I", buf, 0x0F17E)[0] == 0xBE019523),
        ("set_rumble_4ch (0x0F31C)",    struct.unpack_from("<I", buf, 0x0F31C)[0] == 0xCC221101),
        ("Input builder (0x003802)",    struct.unpack_from("<H", buf, 0x003802)[0] == 0x711D),
    ]
    failed = [name for name, ok in checks if not ok]
    if failed:
        raise ValueError("Stock v1.02 signature mismatch: " + ", ".join(failed))
    return len(checks)


def _write_chunks(buf: bytearray, chunks: list[dict]) -> None:
    limit = len(buf) - 4
    img_end = struct.unpack_from("<I", buf, 0x14)[0] if len(buf) >= 0x20 else 0
    cs1_range = (img_end, img_end + 4) if (0x18 <= img_end <= len(buf) - 8) else None
    written: list[tuple[int, int, str]] = []
    for chunk in chunks:
        off = chunk["file_off"]
        data = chunk["data"]
        end = off + len(data)
        if off < 0 or end > limit:
            raise ValueError(
                f"Chunk {chunk['name']} out of bounds: 0x{off:x}..0x{end:x} (limit 0x{limit:x})"
            )
        if cs1_range and off < cs1_range[1] and end > cs1_range[0]:
            raise ValueError(f"Chunk {chunk['name']} overlaps CS1 @ 0x{cs1_range[0]:x}")
        for w_off, w_end, w_name in written:
            if off < w_end and end > w_off:
                raise ValueError(f"Chunk {chunk['name']} overlaps {w_name}")
        buf[off:end] = data
        written.append((off, end, chunk["name"]))


def _apply_v2_blob(orig_bin: bytes, cfg: dict):
    if len(orig_bin) != 209920:
        raise ValueError(f"Expected stock 3C+ image size 209920 B for MultiV2, got {len(orig_bin)} B")
    buf = bytearray(orig_bin)
    n_sig = verify_stock_layout(buf, 464)

    v2_checks = [
        ("Hook boot (0x0D666)", buf[0x0D666:0x0D66C] == bytes.fromhex("13858186ed2a")),
        ("Hook wipe (0x0D692)", buf[0x0D692:0x0D696] == bytes.fromhex("ef10c05a")),
        ("Hook name (0x0CA72)", buf[0x0CA72:0x0CA76] == bytes.fromhex("ef703016")),
        ("Hook USB  (0x0E590)", buf[0x0E590:0x0E5A2] == bytes.fromhex("13077007e397e7fc0146814513057007f9a8")),
        ("Hook cmd58 (0x0E674)", buf[0x0E674:0x0E678] == bytes.fromhex("ef00904a")),
        ("Hook RF rumble (0x0ED6C)", buf[0x0ED6C:0x0ED76] == bytes.fromhex("ade31831a147631ef704")),
        ("Hook pad remap (0x03700)", buf[0x03700:0x03704] == bytes.fromhex("1c413705")),
        ("Hook LED gpio (0x0A334)",  buf[0x0A334:0x0A338] == bytes.fromhex("93771500")),
        ("Hook TMOS evt (0x0DC14)",  buf[0x0DC14:0x0DC1C] == bytes.fromhex("11656d8de30505ec")),
        ("Hook rmb curve (0x0F14E)", buf[0x0F14E:0x0F152] == bytes.fromhex("13878187")),
        ("Hook BLE disc (0x0C884)",   buf[0x0C884:0x0C88C] == bytes.fromhex("35141374d40f11ec")),
        ("Hook SNV (0x0A954)",        buf[0x0A954:0x0A958] == bytes.fromhex("ef20c00a")),
        ("Hook DIS mfg (0x0C0A2)",    buf[0x0C0A2:0x0C0A6] == bytes.fromhex("95471d45")),
        ("Hook BLE conn (0x0C982)",   buf[0x0C982:0x0C986] == bytes.fromhex("efd05fa5")),
        ("Hook bond post (0x0C9CC)",  buf[0x0C9CC:0x0C9D0] == bytes.fromhex("ef30c246")),
        ("Hook GATT cnt (0x0CB34)",   buf[0x0CB34:0x0CB38] == bytes.fromhex("4146e945")),
        ("Hook RPT mode (0x0CB98)",   buf[0x0CB98:0x0CB9C] == bytes.fromhex("2303f402")),
        ("Hook bond erase (0x0D956)", buf[0x0D956:0x0D95C] == bytes.fromhex("a16703a7019d")),
        ("Hook RF14 (0x047B0)",       buf[0x047B0:0x047B8] == bytes.fromhex("97c000e0e780c043")),
    ]
    failed = [name for name, ok in v2_checks if not ok]
    if failed:
        raise ValueError("Stock v1.02 v2-hook signature mismatch: " + ", ".join(failed))

    target_size = cfg["image_size"]
    buf[len(orig_bin) - 4 : len(orig_bin)] = b"\xFF" * 4
    if len(buf) < target_size:
        buf.extend(b"\xFF" * (target_size - len(buf)))

    _write_chunks(buf, cfg["chunks"])

    patched_bin = fix_checksums(bytes(buf))
    meta = {
        "format": 2,
        "n_sig": n_sig + len(v2_checks),
        "tail_used": cfg["tail_used"],
        "tail_limit": cfg["tail_limit"],
        "image_size": target_size,
        "chunks": len(cfg["chunks"]),
    }
    return patched_bin, meta


def apply_v2_patch(orig_bin: bytes, blob_path: Path = V2_BLOB_PATH):
    return _apply_v2_blob(orig_bin, load_v2_blob(blob_path))


def apply_patches(orig_bin: bytes, profile: str, profiles: dict | None = None):
    if len(orig_bin) != 209920:
        raise ValueError(f"Unexpected stock image size: {len(orig_bin)} != 209920")
    profs = profiles or get_profiles()
    if profile not in profs:
        raise KeyError(f"Profile {profile!r} not available (build patches first)")
    cfg = profs[profile]
    if cfg["format"] == 2:
        return _apply_v2_blob(orig_bin, cfg)
    if cfg["format"] == 3:
        buf = bytearray(orig_bin)
        n_sig = verify_stock_layout(buf, cfg["tail_used"])
        if buf[0x0E590:0x0E5A2] != bytes.fromhex("13077007e397e7fc0146814513057007f9a8"):
            raise ValueError("Stock v1.02 dumper-hook signature mismatch: Hook USB (0x0E590)")
        _write_chunks(buf, cfg["chunks"])
        patched_bin = fix_checksums(bytes(buf))
        return patched_bin, {
            "format": 3,
            "n_sig": n_sig + 1,
            "tail_used": cfg["tail_used"],
            "tail_limit": cfg["tail_limit"],
            "image_size": len(patched_bin),
            "chunks": len(cfg["chunks"]),
        }

    buf = bytearray(orig_bin)
    n_sig = verify_stock_layout(buf, cfg["tail_used"])
    v1_checks = [
        ("GATT cnt (0x0CB34)", buf[0x0CB34:0x0CB38] == bytes.fromhex("4146e945")),
        ("RPT mode (0x0CB98)", buf[0x0CB98:0x0CB9C] == bytes.fromhex("2303f402")),
    ]
    failed = [name for name, ok in v1_checks if not ok]
    if failed:
        raise ValueError("Stock v1.02 v1-GATT signature mismatch: " + ", ".join(failed))
    n_sig += len(v1_checks)

    buf[0x0CB36:0x0CB38] = bytes.fromhex("c945")
    buf[0x0CB98:0x0CB9C] = bytes.fromhex("23030402")

    buf[0x33080:0x33087] = cfg["pnp_id"]
    buf[0x330AC] = 0x03
    struct.pack_into("<I", buf, 0x32E90, cfg["rmap_va"])
    struct.pack_into("<H", buf, 0x330BC, cfg["rmap_len"])

    dedup_hw = encode_c_li_hw(A2, cfg["dedup_len"])
    notify_hw = encode_c_li_hw(A2, cfg["payload_len"])
    for foff, new_hw in [(0x0024AE, dedup_hw), (0x0024CE, dedup_hw), (0x00251E, notify_hw)]:
        struct.pack_into("<H", buf, foff, new_hw)

    _write_chunks(buf, cfg["chunks"])

    patched_bin = fix_checksums(bytes(buf))
    meta = {
        "format": 1,
        "n_sig": n_sig,
        "rmap_va": cfg["rmap_va"],
        "rmap_len": cfg["rmap_len"],
        "input_len": cfg["input_len"],
        "rumble_va": cfg["rumble_va"],
        "rumble_len": cfg["rumble_len"],
        "tail_used": cfg["tail_used"],
        "tail_limit": cfg["tail_limit"],
        "image_size": len(patched_bin),
    }
    return patched_bin, meta


def publish_verified_pair(
    out_dat: Path,
    dat_bytes: bytes,
    out_bin: Path,
    bin_bytes: bytes,
    verify_fn,
) -> None:
    out_dat.parent.mkdir(parents=True, exist_ok=True)
    if out_bin.parent != out_dat.parent:
        out_bin.parent.mkdir(parents=True, exist_ok=True)
    with contextlib.ExitStack() as stack:
        tmp_dat_dir = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=out_dat.parent, prefix=".8bitdont_tmp_")))
        tmp_bin_dir = (
            tmp_dat_dir
            if out_bin.parent == out_dat.parent
            else Path(stack.enter_context(tempfile.TemporaryDirectory(dir=out_bin.parent, prefix=".8bitdont_tmp_")))
        )
        tmp_dat = tmp_dat_dir / out_dat.name
        tmp_bin = tmp_bin_dir / out_bin.name
        tmp_dat.write_bytes(dat_bytes)
        tmp_bin.write_bytes(bin_bytes)
        verify_fn(tmp_dat, tmp_bin)

        had_dat = out_dat.is_file()
        bak_dat: Path | None = None
        if had_dat:
            bak_dir = tmp_dat_dir / ".bak"
            bak_dir.mkdir()
            bak_dat = bak_dir / out_dat.name
            bak_dat.write_bytes(out_dat.read_bytes())

        os.replace(tmp_dat, out_dat)
        try:
            os.replace(tmp_bin, out_bin)
        except BaseException:
            try:
                if had_dat and bak_dat is not None:
                    os.replace(bak_dat, out_dat)
                else:
                    out_dat.unlink(missing_ok=True)
            except OSError:
                pass
            raise


def patch_firmware(
    dat_path: Path,
    seed_path: Path,
    profile: str = "0b13",
    profiles: dict | None = None,
    output_dir: Path | None = None,
):
    profiles = profiles or get_profiles()
    if profile not in profiles:
        raise ValueError(f"Profile {profile!r} is not built (run csrc/build.py or csrc/build_v2.py)")
    cfg = profiles[profile]

    UI.section("1. Load & Decrypt Stock Firmware")
    raw_orig = dat_path.read_bytes()
    if len(raw_orig) < 28:
        raise ValueError("Truncated .dat header")
    orig_sha = hashlib.sha256(raw_orig).hexdigest()[:16]
    ver, addr, plen, pid, _, rev, _ = struct.unpack_from("<7I", raw_orig, 0)
    UI.log("INFO", f"Input: {dat_path.name}", f"({len(raw_orig)} bytes, sha256:{orig_sha}...)")
    UI.log("INFO", f"Header: v{ver/100:.2f}, rev r{rev}, PID=0x{pid:04X}, base=0x{addr:04X}, payload={plen}B")

    if (ver, addr, pid, rev, plen) != (102, 0x6000, 0x2066, 79, 209920):
        raise ValueError(
            f"Expected 3C+ gamepad firmware v1.02 (addr=0x6000, PID=0x2066, r79, 209920B), "
            f"got v{ver/100:.2f} addr=0x{addr:X} PID=0x{pid:04X} r{rev} {plen}B"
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

    patched_bin, meta = apply_patches(orig_bin, profile, profiles)
    UI.log(
        "OK",
        f"Verified all {meta['n_sig']} stock v1.02 binary signatures",
        f"(tail {meta['tail_used']}/{meta['tail_limit']}B)",
    )

    UI.section(f"3. Apply {cfg['name']} ({cfg['vid_pid']}) Patches")
    if cfg["format"] == 2:
        UI.log("STEP", "Boot/Wipe hooks -> PersistV2 A/B (0x400/0x500) + BD_ADDR/PnP/RMAP", "@ 0x0D666/0x0D692")
        UI.log("STEP", "Isolated SNV pairs + HOOK_MFG/HOOK_GATT/HOOK_RPTM/HOOK_DISC/HOOK_BLE_CONN", "@ 0x0A954..0x0D956")
        UI.log("STEP", "HidEmu_Init hook -> Xbox Wireless Controller name + LED blink", "@ 0x0CA72 (4B)")
        UI.log("STEP", "BLE/RF Rumble hooks -> 5-mode 4-ch/mirror/trig/gain/off + HOOK_RCURVE", "@ 0x0C6FC/0x0ED6C/0x0F14E")
        UI.log("STEP", "RF14 hook -> deadzone + INV_LY/INV_RY for 2.4G & USB (skips test mode)", "@ 0x047B0 (8B)")
        UI.log("STEP", "USB if1 hook -> ConfigV1 (0xA0..0xA4) + memory dump (0xAE)", "@ 0x0E590 (18B)")
        UI.log("STEP", "Input trampoline + 3-profile builder (DInput / 0B13 / 0B22)", "@ 0x003802 -> tail")
        UI.log("STEP", f"Extended flash tail to 56 full sectors ({len(patched_bin)} B)", f"({meta['tail_used']}/{meta['tail_limit']}B used)")
    elif cfg["format"] == 3:
        UI.log("STEP", "USB if1 hook -> stock 0x77 + 0xA0 info + 0xAE memory dump", "@ 0x0E590 (18B)")
        UI.log("STEP", "Bootloader & DataFlash service dumper in free flash tail", f"@ 0x3322C ({meta['tail_used']}/{meta['tail_limit']}B)")
        UI.log("STEP", "Stock BLE, CS1 layout and image size preserved", f"({len(patched_bin)} B)")
    else:
        UI.log("STEP", f"BLE PnP ID -> {cfg['vid_pid']} ({cfg['name']})", "@ 0x33080 (7B)")
        UI.log("STEP", "GATT Output Report Ref ID: 0x05 -> 0x03", "@ 0x330AC (1B)")
        UI.log("STEP", f"HID Report Map -> VA 0x{meta['rmap_va']:08X}", f"({meta['rmap_len']}B + ptr/len)")
        UI.log(
            "STEP",
            f"BLE Input Report length: 31B -> {cfg['payload_len']}B (dedup 27B -> {cfg['dedup_len']}B)",
            "@ 0x24AE/24CE/251E",
        )
        extra_note = " + P1-P4 paddles" if profile == "0b22" else ""
        UI.log("STEP", f"Input Report builder (16-bit TMR sticks, View+Menu Share{extra_note})", f"@ 0x003802 ({meta['input_len']}B)")
        UI.log("STEP", f"Native 4-Ch BLE Rumble -> VA 0x{meta['rumble_va']:08X}", f"({meta['rumble_len']}B, USB/2.4G untouched)")

    UI.section("4. Post-Patch Checksum Recalculation & Verification")
    _, pcs1_s, pcs1_c, pcs2_s, pcs2_c = calc_checksums(patched_bin)
    if pcs1_s != pcs1_c or pcs2_s != pcs2_c:
        raise RuntimeError("Post-patch checksum verification failed")

    changed_bytes = sum(a != b for a, b in zip(orig_bin, patched_bin)) + max(0, len(patched_bin) - len(orig_bin))
    UI.log("OK", f"CS1: 0x{cs1_s:08X} -> 0x{pcs1_s:08X}", "(valid)")
    UI.log("OK", f"CS2: 0x{cs2_s:08X} -> 0x{pcs2_s:08X}", "(valid)")
    UI.log("INFO", f"Modified bytes: {changed_bytes} / {len(patched_bin)}")

    UI.section("5. Re-Encrypt & Disk Round-Trip Verification")
    out_hdr = bytearray(hdr)
    if len(patched_bin) != len(orig_bin):
        struct.pack_into("<I", out_hdr, 8, len(patched_bin))
    out_hdr = bytes(out_hdr)

    dest_dir = output_dir if output_dir is not None else dat_path.parent
    out_dat = dest_dir / f"{dat_path.stem}{cfg['suffix']}.dat"
    out_bin = dest_dir / f"{dat_path.stem}{cfg['suffix']}.bin"

    encrypted = encrypt_dat(out_hdr, patched_bin, seed)

    def _verify_pair(tmp_dat: Path, tmp_bin: Path) -> None:
        rt_hdr, rt_bin = decrypt_dat(str(tmp_dat), seed)
        if rt_hdr != out_hdr or rt_bin != patched_bin:
            raise RuntimeError("Round-trip mismatch after re-encryption")
        _, rcs1_s, rcs1_c, rcs2_s, rcs2_c = calc_checksums(rt_bin)
        if rcs1_s != rcs1_c or rcs2_s != rcs2_c:
            raise RuntimeError("Checksum mismatch after disk round-trip")
        if tmp_bin.read_bytes() != patched_bin:
            raise RuntimeError("Patched .bin verification mismatch")

    publish_verified_pair(out_dat, encrypted, out_bin, patched_bin, _verify_pair)
    UI.log("STEP", f"Wrote {out_dat.name}", f"({len(encrypted)} bytes)")

    out_sha = hashlib.sha256(encrypted).hexdigest()[:16]
    UI.log("OK", "Disk round-trip decryption matched bit-for-bit")
    UI.log("OK", "Final CS1/CS2 verified on disk", f"(sha256:{out_sha}...)")

    profile_summary = (
        f"{cfg['name']} ({cfg['vid_pid']}) • {len(patched_bin)} B (56 sectors)"
        if cfg["format"] == 2
        else (
            f"{cfg['name']} ({cfg['vid_pid']}) • {len(patched_bin)} B • Stock BLE"
            if cfg["format"] == 3
            else f"{cfg['name']} ({cfg['vid_pid']}) • {cfg['payload_len']}B Input • 4-Ch Rumble"
        )
    )
    UI.kv_box("Patch Built & Verified", [
        ("Stock .dat:",      f"{dat_path.name} (sha:{orig_sha})"),
        ("Patched .dat:",    f"{out_dat.name} (sha:{out_sha})"),
        ("CS1 before->now:", f"0x{cs1_s:08X} -> 0x{pcs1_s:08X} [OK]"),
        ("CS2 before->now:", f"0x{cs2_s:08X} -> 0x{pcs2_s:08X} [OK]"),
        ("Flash tail:",      f"{meta['tail_used']}/{meta['tail_limit']} B used ({meta['tail_limit'] - meta['tail_used']} B free)"),
        ("BLE Profile:",     profile_summary),
    ])
    return out_dat


def main():
    parser = argparse.ArgumentParser(description="8BitDo Ultimate 3C+ (r79) Xbox BLE Patcher")
    parser.add_argument("-i", "--input", help="Path to stock .dat firmware")
    parser.add_argument(
        "-p", "--profile",
        choices=tuple(PROFILE_ALIASES),
        type=str.lower,
        help="Target firmware profile (0b13/series, 0b22/elite, v2/multi, or dumper)",
    )
    parser.add_argument("-o", "--output-dir", type=Path, help="Directory to write patched .dat/.bin outputs")
    args = parser.parse_args()

    UI.init()
    UI.banner()
    script_dir = Path(__file__).resolve().parent
    seed_path = script_dir / "r79_masks.json"

    try:
        profiles = get_profiles()
        if not seed_path.is_file():
            raise FileNotFoundError(f"Missing r79 key table: {seed_path}")
        if args.input:
            dat_path = Path(args.input)
            if not dat_path.is_absolute():
                dat_path = Path.cwd() / dat_path
            if not dat_path.is_file():
                raise FileNotFoundError(f"Firmware file not found: {dat_path}")
        else:
            dat_path = select_dat_file(Path.cwd(), script_dir, profiles)
        profile = PROFILE_ALIASES[args.profile] if args.profile else select_profile(profiles)
        patch_firmware(dat_path, seed_path, profile, profiles, output_dir=args.output_dir)
    except KeyboardInterrupt:
        print()
        UI.log("WARN", "Cancelled by user")
        sys.exit(130)
    except Exception as exc:
        UI.log("ERR", str(exc))
        sys.exit(1)


if __name__ == "__main__":
    main()
