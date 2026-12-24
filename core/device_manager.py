import hashlib
import os
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

from core.config_proto import (
    AD_FLAG_GIP_RATE_MASK,
    AD_FLAG_GIP_RATE_SHIFT,
    AD_MODE_NAMES,
    GIP_RATE_HZ,
    ROUTE_24G_TUNNEL,
    ROUTE_LOCAL,
    VendorHidClient,
)
from core.flasher import (
    APP_FLASH_END,
    APP_FLASH_START,
    BOOT_VID,
    DAT_TO_BOOT_PID,
    REBOOT_CONFIRMED,
    REBOOT_DISCONNECTED,
    SECTOR_SIZE,
    BootBinding,
    BootloaderClient,
    DatSection,
    FlashPlan,
    _device_path,
    backup_firmware_file,
    boot_selector_for,
    build_flash_plan,
    device_id,
    enumerate_devices,
    match_bound_bootloader,
    open_transport,
    parse_dat,
    reboot_to_bootloader,
    select_device,
    validate_dat_sections,
    verify_dat_section,
)
from r79_tool import load_seed_table

PACKAGE_DIR = Path(__file__).resolve().parent.parent
ROOT = PACKAGE_DIR


def is_checkout_dir(path: Path) -> bool:
    return (path / "csrc" / "build_v2.py").is_file() and (path / "patch_xbox_ble.py").is_file()


def find_checkout_root(start: Path | None = None) -> Path | None:
    candidates: list[Path] = []
    for base in ([start] if start is not None else []) + [Path.cwd()]:
        cur = base.resolve()
        candidates.append(cur)
        candidates.extend(cur.parents)
    candidates.append(PACKAGE_DIR)
    seen: set[Path] = set()
    for p in candidates:
        if p not in seen:
            seen.add(p)
            if is_checkout_dir(p):
                return p
    return None


def get_work_dir(cwd: Path | None = None) -> Path:
    return (cwd if cwd is not None else Path.cwd()).resolve()
HID_LOCK = threading.Lock()

TARGET_LABELS = {
    0x2066: "GP",
    0x2069: "AD",
}

BLOB_FILES = (
    ROOT / "patches" / "ble_blobs.json",
    ROOT / "patches" / "ble_v2_blob.json",
    ROOT / "patches" / "dumper_blob.json",
    ROOT / "patches" / "ad_dumper_blob.json",
    ROOT / "patches" / "ad_v2_blob.json",
)


@dataclass
class DatImageInfo:
    path: Path
    rel_path: str
    target: str
    pid: int
    version: int
    rev: int
    size: int
    sectors: int
    valid: bool
    cs1: int = 0
    cs2: int = 0
    sha256: str = ""
    error: str = ""


@dataclass
class DeviceSummary:
    role: str
    vid: int
    pid: int
    id_str: str
    path_str: str
    product: str
    detail: str = ""
    raw: dict | None = None
    probe_ok: bool = True
    probe_error: str = ""


_DAT_SCAN_CACHE: dict[tuple[Path, int, int, tuple[int, ...]], DatImageInfo] = {}


def scan_dat_files(root: Path | None = None) -> list[DatImageInfo]:
    work_dir = root if root is not None else get_work_dir()
    seed = load_seed_table()
    seed_key = tuple(seed)
    seen: set[Path] = set()
    found: list[Path] = []
    for folder in (work_dir / "firmware", work_dir / "backups", work_dir):
        if not folder.is_dir():
            continue
        for p in sorted(folder.glob("*.dat"), key=lambda x: x.name.lower()):
            rp = p.resolve()
            if rp not in seen:
                seen.add(rp)
                found.append(p)

    items: list[DatImageInfo] = []
    for p in found:
        try:
            rel = str(p.relative_to(work_dir))
        except ValueError:
            rel = str(p)
        try:
            st = p.stat()
            cache_key = (p.resolve(), st.st_size, st.st_mtime_ns, seed_key)
            cached = _DAT_SCAN_CACHE.get(cache_key)
            if cached is not None:
                items.append(
                    DatImageInfo(
                        path=p,
                        rel_path=rel,
                        target=cached.target,
                        pid=cached.pid,
                        version=cached.version,
                        rev=cached.rev,
                        size=cached.size,
                        sectors=cached.sectors,
                        valid=cached.valid,
                        cs1=cached.cs1,
                        cs2=cached.cs2,
                        sha256=cached.sha256,
                        error=cached.error,
                    )
                )
                continue
            plan = build_flash_plan(p, seed=seed)
            sec0 = plan.sections[0]
            chk0 = plan.section_checks[0]
            pid = sec0.pid
            info = DatImageInfo(
                path=p,
                rel_path=rel,
                target=TARGET_LABELS.get(pid, f"0x{pid:04X}"),
                pid=pid,
                version=sec0.version,
                rev=sec0.rev,
                size=plan.total_bytes,
                sectors=plan.sectors,
                valid=True,
                cs1=chk0["cs1"],
                cs2=chk0["cs2"],
                sha256=plan.sha256,
            )
            if len(_DAT_SCAN_CACHE) >= 256:
                _DAT_SCAN_CACHE.clear()
            _DAT_SCAN_CACHE[cache_key] = info
            items.append(info)
        except Exception as exc:
            try:
                sz = p.stat().st_size if p.is_file() else 0
            except OSError:
                sz = 0
            items.append(
                DatImageInfo(
                    path=p,
                    rel_path=rel,
                    target="ERR",
                    pid=0,
                    version=0,
                    rev=0,
                    size=sz,
                    sectors=0,
                    valid=False,
                    error=str(exc),
                )
            )
    return items


def patch_stock_dat(dat_path: Path, profile: str, output_dir: Path | None = None) -> Path:
    import contextlib
    import io
    from patch_adapter import patch_adapter_file
    from patch_xbox_ble import patch_firmware

    dest = output_dir if output_dir is not None else dat_path.parent
    gp_aliases = {"gp_v2": "v2", "gp_dumper": "dumper"}
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        if profile in ("ad_v2", "ad_dumper"):
            ad_prof = "v2" if profile == "ad_v2" else "dumper"
            return patch_adapter_file(dat_path, profile=ad_prof, output_dir=dest)
        gp_prof = gp_aliases.get(profile, profile)
        return patch_firmware(dat_path, PACKAGE_DIR / "r79_masks.json", gp_prof, output_dir=dest)


def _short_probe_reason(exc: Exception) -> str:
    if isinstance(exc, TimeoutError):
        return "таймаут"
    if isinstance(exc, ValueError):
        return "ошибка данных/CRC"
    if isinstance(exc, OSError):
        return "ошибка HID"
    return type(exc).__name__


def list_device_summaries(probe: bool = False) -> list[DeviceSummary]:
    devs = enumerate_devices()
    out: list[DeviceSummary] = []
    for d in devs:
        vid, pid, role = d["vendor_id"], d["product_id"], d["role"]
        summary = DeviceSummary(
            role=role,
            vid=vid,
            pid=pid,
            id_str=device_id(d),
            path_str=_device_path(d),
            product=d.get("product_string") or "",
            raw=d,
        )
        if probe and role == "runtime":
            if HID_LOCK.acquire(blocking=False):
                try:
                    tr = open_transport(d, retries=1, retry_delay=0.05)
                    try:
                        cli = VendorHidClient(tr, route=ROUTE_LOCAL)
                        info = cli.get_info()
                        if info.is_adapter_v2:
                            saved, flags = cli.read_adapter_config()
                            hz = GIP_RATE_HZ[(flags & AD_FLAG_GIP_RATE_MASK) >> AD_FLAG_GIP_RATE_SHIFT]
                            summary.detail = (
                                f"Adapter v2: {info.profile_name} | saved={AD_MODE_NAMES.get(saved, saved)} | {hz}Hz"
                            )
                        elif info.is_dumper:
                            summary.detail = "0xAE Service Dumper"
                        else:
                            summary.detail = f"MultiV2 v{info.version}: {info.profile_name}"
                        summary.probe_ok = True
                    finally:
                        tr.close()
                except Exception as exc:
                    summary.probe_ok = False
                    summary.probe_error = str(exc)
                    summary.detail = f"версия не подтверждена ({_short_probe_reason(exc)})"
                finally:
                    HID_LOCK.release()
            else:
                summary.probe_ok = False
                summary.probe_error = "HID busy"
                summary.detail = "версия не подтверждена (занято)"
        elif role == "boot":
            summary.detail = "Gamepad BOOT" if pid == 0x2065 else "Adapter BOOT"
        out.append(summary)
    return out


def _matching_runtime_devs(all_devs: list[dict], target_pids: tuple[int, ...]) -> list[dict]:
    return [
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


def _pick_boot_device(
    all_devs: list[dict],
    boot_pids: tuple[int, ...],
    selector: str | None,
    allow_empty_serial: bool,
    existing_paths: set[str] | frozenset[str],
    boot_label: str,
) -> dict | None:
    if not allow_empty_serial:
        boot_devs = [d for d in all_devs if d["role"] == "boot" and d["product_id"] in boot_pids]
        return select_device(boot_devs, selector, boot_label) if boot_devs else None
    binding = BootBinding(
        boot_pids=boot_pids,
        expected_serial=(selector or "").strip() or None,
        pre_existing_boot_paths=frozenset(existing_paths),
        allow_empty_serial=True,
    )
    return match_bound_bootloader(all_devs, binding, boot_label)


def smart_flash(
    dat_source: Path | FlashPlan,
    auto_boot: bool = True,
    force_erase: bool = False,
    verify: bool = True,
    backup_dir: Path | None = None,
    device_selector: str | None = None,
    expected_sha256: str | None = None,
    wait_timeout_s: float = 60.0,
    boot_wait_s: float = 8.0,
    cancel_event: threading.Event | None = None,
    on_status: Callable[[str], None] | None = None,
    on_progress: Callable[[int, int, str], None] | None = None,
    on_phase: Callable[[str], None] | None = None,
    trace: Callable[[str, bytes], None] | None = None,
) -> dict:
    def status(msg: str) -> None:
        if on_status:
            try:
                on_status(msg)
            except Exception:
                pass

    def phase(name: str) -> None:
        if on_phase:
            try:
                on_phase(name)
            except Exception:
                pass

    def safe_progress(done: int, total: int, stage: str) -> None:
        if on_progress:
            try:
                on_progress(done, total, stage)
            except Exception:
                pass

    if isinstance(dat_source, FlashPlan):
        plan = dat_source
        if expected_sha256 is not None and plan.sha256 != expected_sha256:
            raise ValueError(
                f"FlashPlan SHA-256 mismatch (expected {expected_sha256[:16]}, got {plan.sha256[:16]})"
            )
    else:
        seed = load_seed_table()
        plan = build_flash_plan(dat_source, seed=seed, expected_sha256=expected_sha256)

    if plan.target_pid is None:
        raise ValueError("Unsupported or ambiguous target PID in FlashPlan")

    target_pid = plan.target_pid
    expected_boot_pids = plan.expected_boot_pids
    boot_label = f"{BOOT_VID:04X}:{expected_boot_pids[0]:04X}"
    bkp_path: Path | None = None

    def ensure_backup() -> None:
        nonlocal bkp_path
        if backup_dir is not None and bkp_path is None:
            bkp_path = plan.write_backup(backup_dir)
            status(f"Бэкап .dat сохранён: {bkp_path.name}")

    phase("waiting")
    try:
        with HID_LOCK:
            dev: dict | None = None
            deadline = time.monotonic() + wait_timeout_s
            notified_wait = False

            while dev is None:
                if cancel_event and cancel_event.is_set():
                    raise InterruptedError("Прошивка отменена пользователем")
                now = time.monotonic()
                if now >= deadline:
                    raise TimeoutError(f"Устройство / загрузчик {boot_label} не найдено")

                all_devs = enumerate_devices()
                pre_boot_paths = frozenset(_device_path(d) for d in all_devs if d["role"] == "boot")
                boot_devs = [
                    d for d in all_devs
                    if d["role"] == "boot" and d["product_id"] in expected_boot_pids
                ]
                if boot_devs:
                    dev = select_device(boot_devs, device_selector, f"bootloader ({boot_label})")
                    ensure_backup()
                    break

                if auto_boot:
                    rt = _matching_runtime_devs(all_devs, (target_pid,))
                    if rt:
                        rt_dev = select_device(rt, device_selector, f"runtime 0x{target_pid:04X}")
                        boot_sel = boot_selector_for(rt_dev)
                        try:
                            tr_rt = open_transport(rt_dev, retries=2, retry_delay=0.1, trace=trace)
                        except OSError:
                            rem = deadline - time.monotonic()
                            if rem <= 0:
                                raise TimeoutError(
                                    f"Не удалось открыть устройство runtime 0x{target_pid:04X} до таймаута"
                                )
                            time.sleep(min(0.25, rem))
                            continue

                        ensure_backup()
                        status(f"Отправляю 0x50 (BOOT) на {rt_dev['vendor_id']:04X}:{rt_dev['product_id']:04X}...")
                        try:
                            reboot_to_bootloader(tr_rt)
                        except OSError:
                            pass
                        finally:
                            tr_rt.close()

                        binding = BootBinding(
                            boot_pids=expected_boot_pids,
                            expected_serial=boot_sel,
                            pre_existing_boot_paths=pre_boot_paths,
                            allow_empty_serial=True,
                        )
                        boot_deadline = min(time.monotonic() + boot_wait_s, deadline)
                        while True:
                            if cancel_event and cancel_event.is_set():
                                raise InterruptedError("Прошивка отменена пользователем")
                            found = match_bound_bootloader(
                                enumerate_devices(),
                                binding,
                                f"bootloader ({boot_label})",
                            )
                            if found is not None:
                                dev = found
                                break
                            rem_boot = boot_deadline - time.monotonic()
                            if rem_boot <= 0:
                                ser_note = f" (serial={boot_sel!r})" if boot_sel else ""
                                raise TimeoutError(
                                    f"Выбранное устройство{ser_note} не появилось в BOOT ({boot_label}); "
                                    f"чужие загрузчики проигнорированы"
                                )
                            time.sleep(min(0.15, rem_boot))
                        break

                rem = deadline - time.monotonic()
                if rem <= 0:
                    raise TimeoutError(f"Устройство / загрузчик {boot_label} не найдено")

                if not notified_wait:
                    if target_pid == 0x2069:
                        status(
                            f"Адаптер не виден по 0xFFA0 (Mode 2?). Выключи геймпад — жду 2DC8:207D или BOOT {boot_label}..."
                        )
                    else:
                        status(
                            f"Подключи геймпад по USB или войди в BOOT (LB+RB) — жду 2DC8:2066 / {boot_label}..."
                        )
                    notified_wait = True
                time.sleep(min(0.25, rem))

            if cancel_event and cancel_event.is_set():
                raise InterruptedError("Прошивка отменена пользователем")

            status(f"Подключаюсь к загрузчику {boot_label}...")
            tr = open_transport(dev, trace=trace)
            try:
                client = BootloaderClient(tr)
                info = client.query_info()
                if cancel_event and cancel_event.is_set():
                    raise InterruptedError("Прошивка отменена пользователем")
                info_hex = info.rstrip(b"\x00").hex()
                phase("flashing")
                if cancel_event and cancel_event.is_set():
                    raise InterruptedError("Прошивка отменена пользователем")
                status(f"BOOT готов ({info_hex[:24]}...), прошиваю...")
                stats = client.flash_sections(
                    plan.sections,
                    on_progress=safe_progress,
                    force_erase=force_erase,
                    verify=verify,
                )
                stats["boot_info"] = info_hex
                stats["sha256"] = plan.sha256
                stats["backup_path"] = str(bkp_path) if bkp_path else None
                return stats
            finally:
                tr.close()
    finally:
        phase("done")


def open_client_for_target(target: str) -> tuple[object, VendorHidClient]:
    if target == "gp_usb":
        devs = [d for d in enumerate_devices() if d["role"] == "runtime" and d["product_id"] == 0x2066]
        chosen = select_device(devs, None, "геймпад USB (2DC8:2066)")
        tr = open_transport(chosen)
        try:
            setattr(tr, "device_id", device_id(chosen))
        except Exception:
            pass
        return tr, VendorHidClient(tr, route=ROUTE_LOCAL)
    if target == "gp_24g":
        devs = [
            d for d in enumerate_devices()
            if d["role"] == "runtime" and (
                (d["vendor_id"] == BOOT_VID and d["product_id"] == 0x2069)
                or (d["vendor_id"] == 0x045E and d["product_id"] == 0x0B22)
            )
        ]
        chosen = select_device(devs, None, "адаптер 2.4G (2DC8:2069 или 045E:0B22)")
        tr = open_transport(chosen)
        try:
            setattr(tr, "device_id", device_id(chosen))
        except Exception:
            pass
        return tr, VendorHidClient(tr, route=ROUTE_24G_TUNNEL)
    if target == "adapter":
        devs = [
            d for d in enumerate_devices()
            if d["role"] == "runtime" and (
                (d["vendor_id"] == BOOT_VID and d["product_id"] in (0x2069, 0x207D))
                or (d["vendor_id"] == 0x045E and d["product_id"] == 0x0B22)
            )
        ]
        chosen = select_device(devs, None, "адаптер 2.4G локально (2DC8:2069/207D или 045E:0B22)")
        tr = open_transport(chosen)
        try:
            setattr(tr, "device_id", device_id(chosen))
        except Exception:
            pass
        return tr, VendorHidClient(tr, route=ROUTE_LOCAL)
    raise ValueError(f"Unknown target: {target}")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def timestamped_dump_path(out_dir: Path, prefix: str) -> Path:
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    return out_dir / f"{prefix}_{ts}.bin"


def _find_stock_dat(filename: str, checkout: Path) -> str:
    work = get_work_dir()
    for cand in (
        checkout / "firmware" / filename,
        checkout / filename,
        work / "firmware" / filename,
        work / filename,
    ):
        if cand.is_file():
            return str(cand)
    raise FileNotFoundError(f"Не найден стоковый файл {filename} в firmware/ или корне репы")


@dataclass(frozen=True)
class BuildPreset:
    key: str
    name: str
    desc: str


BUILD_PRESETS: tuple[BuildPreset, ...] = (
    BuildPreset("ad_v2", "Build + Patch: Adapter v2", "csrc/build_ad_v2.py -> patch_adapter.py -p v2"),
    BuildPreset("gp_v2", "Build + Patch: Gamepad MultiV2", "csrc/build_v2.py -> patch_xbox_ble.py -p v2"),
    BuildPreset("ad_dumper", "Build + Patch: Adapter 0xAE Dumper", "csrc/build_ad_dumper.py -> patch_adapter.py -p dumper"),
    BuildPreset("gp_dumper", "Build + Patch: Gamepad 0xAE Dumper", "csrc/build_dumper.py -> patch_xbox_ble.py -p dumper"),
    BuildPreset("gp_v1", "Build + Patch: Gamepad v1 (0B13 + 0B22)", "csrc/build.py -> patch_xbox_ble.py -p 0b13 & 0b22"),
    BuildPreset("test_ad", "Test: Adapter Simulator", "tests/test_adapter_sim.py"),
    BuildPreset("verify", "Full Verify (--check-blobs)", "verify.py -q --check-blobs (все сборки и тесты)"),
)


def build_commands_for_preset(key: str, checkout_root: Path | None = None) -> list[tuple[str, list[str]]]:
    checkout = checkout_root if checkout_root is not None else find_checkout_root()
    if checkout is None:
        raise RuntimeError(
            "Сборка и тесты доступны только из исходного репозитория 8bitdont (не найдены csrc/ и patch_xbox_ble.py)"
        )
    py = sys.executable
    if key == "ad_v2":
        ad = _find_stock_dat("Ultimate_3C_Plus_Adapter_r79_V1.02.dat", checkout)
        return [
            ("Build Adapter v2 blob", [py, "csrc/build_ad_v2.py"]),
            ("Patch Adapter v2 .dat", [py, "patch_adapter.py", "-i", ad, "-p", "v2"]),
        ]
    if key == "gp_v2":
        gp = _find_stock_dat("Ultimate_3C_Plus_r79_V1.02.dat", checkout)
        return [
            ("Build MultiV2 blob", [py, "csrc/build_v2.py"]),
            ("Patch MultiV2 .dat", [py, "patch_xbox_ble.py", "-i", gp, "-p", "v2"]),
        ]
    if key == "ad_dumper":
        ad = _find_stock_dat("Ultimate_3C_Plus_Adapter_r79_V1.02.dat", checkout)
        return [
            ("Build Adapter Dumper blob", [py, "csrc/build_ad_dumper.py"]),
            ("Patch Adapter Dumper .dat", [py, "patch_adapter.py", "-i", ad, "-p", "dumper"]),
        ]
    if key == "gp_dumper":
        gp = _find_stock_dat("Ultimate_3C_Plus_r79_V1.02.dat", checkout)
        return [
            ("Build Gamepad Dumper blob", [py, "csrc/build_dumper.py"]),
            ("Patch Gamepad Dumper .dat", [py, "patch_xbox_ble.py", "-i", gp, "-p", "dumper"]),
        ]
    if key == "gp_v1":
        gp = _find_stock_dat("Ultimate_3C_Plus_r79_V1.02.dat", checkout)
        return [
            ("Build v1 blobs", [py, "csrc/build.py"]),
            ("Patch 0B13 .dat", [py, "patch_xbox_ble.py", "-i", gp, "-p", "0b13"]),
            ("Patch 0B22 .dat", [py, "patch_xbox_ble.py", "-i", gp, "-p", "0b22"]),
        ]
    if key == "test_ad":
        return [("Adapter Simulator", [py, "tests/test_adapter_sim.py"])]
    if key == "verify":
        return [("Full Verify", [py, "verify.py", "-q", "--check-blobs"])]
    raise ValueError(f"Unknown build preset: {key}")


def _kill_process_tree(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=2.0,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            pass
        if proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass
    else:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except OSError:
            pass
        try:
            proc.wait(timeout=1.0)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                pass


class BuildController:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.cancel_event = threading.Event()
        self._proc: subprocess.Popen | None = None

    def reset(self) -> None:
        with self._lock:
            self.cancel_event.clear()
            self._proc = None

    def register_proc(self, proc: subprocess.Popen) -> bool:
        with self._lock:
            if self.cancel_event.is_set():
                return False
            self._proc = proc
            return True

    def set_proc(self, proc: subprocess.Popen | None) -> None:
        with self._lock:
            self._proc = proc

    def cancel(self) -> None:
        with self._lock:
            self.cancel_event.set()
            proc = self._proc
        if proc is not None:
            threading.Thread(target=_kill_process_tree, args=(proc,), daemon=True).start()

    def cancel_sync(self) -> None:
        with self._lock:
            self.cancel_event.set()
            proc = self._proc
        if proc is not None:
            _kill_process_tree(proc)


def run_build_preset(
    key: str,
    on_line: Callable[[str], None],
    controller: BuildController | None = None,
    checkout_root: Path | None = None,
) -> bool:
    ctrl = controller or BuildController()
    checkout = checkout_root if checkout_root is not None else find_checkout_root()
    if checkout is None:
        raise RuntimeError(
            "Сборка и тесты доступны только из исходного репозитория 8bitdont (не найдены csrc/ и patch_xbox_ble.py)"
        )
    steps = build_commands_for_preset(key, checkout_root=checkout)
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONUNBUFFERED"] = "1"

    default_blobs = tuple(PACKAGE_DIR / "patches" / name for name in (
        "ble_blobs.json", "ble_v2_blob.json", "dumper_blob.json", "ad_dumper_blob.json", "ad_v2_blob.json"
    ))
    active_blobs = (
        tuple(checkout / "patches" / p.name for p in default_blobs)
        if BLOB_FILES == default_blobs
        else BLOB_FILES
    )
    blob_snapshot = (
        {p: p.read_bytes() if p.is_file() else None for p in active_blobs}
        if key == "verify"
        else None
    )
    restore_blobs = False

    def _emit_safe(msg: str) -> None:
        try:
            on_line(msg)
        except Exception:
            pass

    try:
        for idx, (title, cmd) in enumerate(steps, 1):
            if ctrl.cancel_event.is_set():
                restore_blobs = True
                _emit_safe("[-] Отменено пользователем.")
                return False
            on_line(f"=== [{idx}/{len(steps)}] {title} ===")
            if ctrl.cancel_event.is_set():
                restore_blobs = True
                _emit_safe("[-] Отменено пользователем.")
                return False
            on_line(f"$ {' '.join(cmd)}")
            if ctrl.cancel_event.is_set():
                restore_blobs = True
                _emit_safe("[-] Отменено пользователем.")
                return False

            popen_kwargs: dict = {
                "cwd": checkout,
                "env": env,
                "stdout": subprocess.PIPE,
                "stderr": subprocess.STDOUT,
                "text": True,
                "encoding": "utf-8",
                "errors": "replace",
                "bufsize": 1,
            }
            if os.name == "nt":
                popen_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
            else:
                popen_kwargs["start_new_session"] = True

            proc = subprocess.Popen(cmd, **popen_kwargs)
            if not ctrl.register_proc(proc):
                restore_blobs = True
                _kill_process_tree(proc)
                try:
                    proc.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    _kill_process_tree(proc)
                    proc.wait()
                _emit_safe("[-] Отменено пользователем.")
                return False

            rc = -1
            try:
                assert proc.stdout is not None
                for line in proc.stdout:
                    if ctrl.cancel_event.is_set():
                        break
                    on_line(line.rstrip("\r\n"))
                    if ctrl.cancel_event.is_set():
                        break
            except BaseException:
                restore_blobs = True
                ctrl.cancel_event.set()
                _kill_process_tree(proc)
                raise
            finally:
                if ctrl.cancel_event.is_set() and proc.poll() is None:
                    _kill_process_tree(proc)
                try:
                    rc = proc.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    _kill_process_tree(proc)
                    rc = proc.wait()
                ctrl.set_proc(None)

            if ctrl.cancel_event.is_set():
                restore_blobs = True
                _emit_safe("[-] Прервано пользователем.")
                return False
            if rc != 0:
                on_line(f"[FAIL] Шаг завершился с кодом {rc}")
                return False
        on_line("[OK] Все шаги успешно завершены.")
        return True
    finally:
        if blob_snapshot is not None and (restore_blobs or ctrl.cancel_event.is_set()):
            for path, raw in blob_snapshot.items():
                if raw is None:
                    path.unlink(missing_ok=True)
                else:
                    path.write_bytes(raw)
            _emit_safe("[INFO] Состояние patches/*.json восстановлено после отмены verify.")
