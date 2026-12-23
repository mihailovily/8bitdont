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
    SECTOR_SIZE,
    BootloaderClient,
    DatSection,
    _device_path,
    backup_firmware_file,
    boot_selector_for,
    device_id,
    enumerate_devices,
    open_transport,
    parse_dat,
    reboot_to_bootloader,
    select_device,
    verify_dat_section,
)
from r79_tool import load_seed_table

ROOT = Path(__file__).resolve().parent.parent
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
    error: str = ""
    sections: list[DatSection] | None = None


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


def validate_dat_sections(
    sections: list[DatSection],
    flash_start: int = APP_FLASH_START,
    flash_end: int = APP_FLASH_END,
) -> None:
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


def scan_dat_files(root: Path = ROOT) -> list[DatImageInfo]:
    seed_path = root / "r79_masks.json"
    seed = load_seed_table(seed_path) if seed_path.is_file() else None
    seen: set[Path] = set()
    found: list[Path] = []
    for folder in (root / "firmware", root / "backups", root):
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
            rel = str(p.relative_to(root))
        except ValueError:
            rel = str(p)
        try:
            secs = parse_dat(p)
            validate_dat_sections(secs)
            total = sum(s.payload_len for s in secs)
            sectors = sum((s.payload_len + SECTOR_SIZE - 1) // SECTOR_SIZE for s in secs)
            pid = secs[0].pid
            target = TARGET_LABELS.get(pid, f"0x{pid:04X}")
            chk = verify_dat_section(secs[0], seed)
            for s in secs[1:]:
                verify_dat_section(s, seed)
            items.append(
                DatImageInfo(
                    path=p,
                    rel_path=rel,
                    target=target,
                    pid=pid,
                    version=secs[0].version,
                    rev=secs[0].rev,
                    size=total,
                    sectors=sectors,
                    valid=True,
                    cs1=chk["cs1"],
                    cs2=chk["cs2"],
                    sections=secs,
                )
            )
        except Exception as exc:
            items.append(
                DatImageInfo(
                    path=p,
                    rel_path=rel,
                    target="ERR",
                    pid=0,
                    version=0,
                    rev=0,
                    size=p.stat().st_size if p.is_file() else 0,
                    sectors=0,
                    valid=False,
                    error=str(exc),
                )
            )
    return items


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
                    finally:
                        tr.close()
                except Exception:
                    if vid == BOOT_VID and pid == 0x207D:
                        summary.detail = "IDLE (ready for 0x50 / 0xA0)"
                    elif vid == BOOT_VID and pid == 0x2069:
                        summary.detail = "2.4G Adapter (Stock / XInput)"
                    elif vid == BOOT_VID and pid == 0x2066:
                        summary.detail = "Gamepad USB (Stock / v1)"
                finally:
                    HID_LOCK.release()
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
    existing_paths: set[str],
    boot_label: str,
) -> dict | None:
    boot_devs = [d for d in all_devs if d["role"] == "boot" and d["product_id"] in boot_pids]
    if not boot_devs:
        return None
    q = (selector or "").strip()
    if not q or not allow_empty_serial:
        return select_device(boot_devs, selector, boot_label)
    ql = q.lower()
    matched = [
        d for d in boot_devs
        if ql in device_id(d).lower() or ql in _device_path(d).lower()
    ]
    if matched:
        return select_device(boot_devs, selector, boot_label)
    new_empty = [
        d for d in boot_devs
        if not (d.get("serial_number") or "").strip()
        and _device_path(d) not in existing_paths
    ]
    if len(new_empty) == 1:
        return new_empty[0]
    if len(new_empty) > 1:
        raise RuntimeError(f"Найдено несколько новых {boot_label} с пустым serial; укажи конкретное устройство")
    return None


def smart_flash(
    dat_path: Path,
    auto_boot: bool = True,
    force_erase: bool = False,
    verify: bool = True,
    backup_dir: Path | None = None,
    device_selector: str | None = None,
    wait_timeout_s: float = 60.0,
    cancel_event: threading.Event | None = None,
    on_status: Callable[[str], None] | None = None,
    on_progress: Callable[[int, int, str], None] | None = None,
    trace: Callable[[str, bytes], None] | None = None,
) -> dict:
    def status(msg: str) -> None:
        if on_status:
            on_status(msg)

    sections = parse_dat(dat_path)
    sec_pids = {s.pid for s in sections}
    unknown = sorted(p for p in sec_pids if p not in DAT_TO_BOOT_PID)
    if unknown:
        raise ValueError(f"Неизвестный PID в .dat: {', '.join(f'0x{p:04X}' for p in unknown)}")
    if len(sec_pids) > 1:
        raise ValueError("Файл .dat содержит секции с разными PID")

    validate_dat_sections(sections)
    seed = load_seed_table(ROOT / "r79_masks.json")
    for s in sections:
        verify_dat_section(s, seed)

    target_pid = next(iter(sec_pids))
    expected_boot_pids = (DAT_TO_BOOT_PID[target_pid],)
    boot_label = f"{BOOT_VID:04X}:{expected_boot_pids[0]:04X}"
    bkp_path: Path | None = None

    def ensure_backup() -> None:
        nonlocal bkp_path
        if backup_dir is not None and bkp_path is None:
            bkp_path = backup_firmware_file(dat_path, backup_dir)
            status(f"Бэкап .dat сохранён: {bkp_path.name}")

    with HID_LOCK:
        dev: dict | None = None
        deadline = time.monotonic() + wait_timeout_s
        notified_wait = False

        while dev is None:
            if cancel_event and cancel_event.is_set():
                raise InterruptedError("Прошивка отменена пользователем")

            all_devs = enumerate_devices()
            pre_boot_paths = {_device_path(d) for d in all_devs if d["role"] == "boot"}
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
                        time.sleep(0.25)
                        continue
                    ensure_backup()
                    status(f"Отправляю 0x50 (BOOT) на {rt_dev['vendor_id']:04X}:{rt_dev['product_id']:04X}...")
                    try:
                        reboot_to_bootloader(tr_rt)
                    except OSError:
                        pass
                    finally:
                        tr_rt.close()

                    boot_deadline = time.monotonic() + 8.0
                    while time.monotonic() < boot_deadline:
                        if cancel_event and cancel_event.is_set():
                            raise InterruptedError("Прошивка отменена пользователем")
                        found = _pick_boot_device(
                            enumerate_devices(),
                            expected_boot_pids,
                            boot_sel,
                            allow_empty_serial=True,
                            existing_paths=pre_boot_paths,
                            boot_label=f"bootloader ({boot_label})",
                        )
                        if found is not None:
                            dev = found
                            break
                        time.sleep(0.15)
                    if dev is not None:
                        break

            if time.monotonic() >= deadline:
                raise TimeoutError(f"Устройство / загрузчик {boot_label} не найдено")

            if not notified_wait:
                if target_pid == 0x2069:
                    status(f"Адаптер не виден по 0xFFA0 (Mode 2?). Выключи геймпад — жду 2DC8:207D или BOOT {boot_label}...")
                else:
                    status(f"Подключи геймпад по USB или войди в BOOT (LB+RB) — жду 2DC8:2066 / {boot_label}...")
                notified_wait = True
            time.sleep(0.25)

        status(f"Подключаюсь к загрузчику {boot_label}...")
        tr = open_transport(dev, trace=trace)
        try:
            client = BootloaderClient(tr)
            info = client.query_info()
            info_hex = info.rstrip(b"\x00").hex()
            status(f"BOOT готов ({info_hex[:24]}...), прошиваю...")
            stats = client.flash_sections(
                sections,
                on_progress=on_progress,
                force_erase=force_erase,
                verify=verify,
            )
            stats["boot_info"] = info_hex
            stats["backup_path"] = str(bkp_path) if bkp_path else None
            return stats
        finally:
            tr.close()


def open_client_for_target(target: str) -> tuple[object, VendorHidClient]:
    if target == "gp_usb":
        devs = [d for d in enumerate_devices() if d["role"] == "runtime" and d["product_id"] == 0x2066]
        chosen = select_device(devs, None, "геймпад USB (2DC8:2066)")
        tr = open_transport(chosen)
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
        return tr, VendorHidClient(tr, route=ROUTE_LOCAL)
    raise ValueError(f"Unknown target: {target}")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def timestamped_dump_path(out_dir: Path, prefix: str) -> Path:
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    return out_dir / f"{prefix}_{ts}.bin"


def _find_stock_dat(filename: str) -> str:
    for cand in (ROOT / "firmware" / filename, ROOT / filename):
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


def build_commands_for_preset(key: str) -> list[tuple[str, list[str]]]:
    py = sys.executable
    if key == "ad_v2":
        ad = _find_stock_dat("Ultimate_3C_Plus_Adapter_r79_V1.02.dat")
        return [
            ("Build Adapter v2 blob", [py, "csrc/build_ad_v2.py"]),
            ("Patch Adapter v2 .dat", [py, "patch_adapter.py", "-i", ad, "-p", "v2"]),
        ]
    if key == "gp_v2":
        gp = _find_stock_dat("Ultimate_3C_Plus_r79_V1.02.dat")
        return [
            ("Build MultiV2 blob", [py, "csrc/build_v2.py"]),
            ("Patch MultiV2 .dat", [py, "patch_xbox_ble.py", "-i", gp, "-p", "v2"]),
        ]
    if key == "ad_dumper":
        ad = _find_stock_dat("Ultimate_3C_Plus_Adapter_r79_V1.02.dat")
        return [
            ("Build Adapter Dumper blob", [py, "csrc/build_ad_dumper.py"]),
            ("Patch Adapter Dumper .dat", [py, "patch_adapter.py", "-i", ad, "-p", "dumper"]),
        ]
    if key == "gp_dumper":
        gp = _find_stock_dat("Ultimate_3C_Plus_r79_V1.02.dat")
        return [
            ("Build Gamepad Dumper blob", [py, "csrc/build_dumper.py"]),
            ("Patch Gamepad Dumper .dat", [py, "patch_xbox_ble.py", "-i", gp, "-p", "dumper"]),
        ]
    if key == "gp_v1":
        gp = _find_stock_dat("Ultimate_3C_Plus_r79_V1.02.dat")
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
) -> bool:
    ctrl = controller or BuildController()
    steps = build_commands_for_preset(key)
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONUNBUFFERED"] = "1"

    blob_snapshot = (
        {p: p.read_bytes() if p.is_file() else None for p in BLOB_FILES}
        if key == "verify"
        else None
    )

    try:
        for idx, (title, cmd) in enumerate(steps, 1):
            if ctrl.cancel_event.is_set():
                on_line("[-] Отменено пользователем.")
                return False
            on_line(f"=== [{idx}/{len(steps)}] {title} ===")
            on_line(f"$ {' '.join(cmd)}")
            popen_kwargs: dict = {
                "cwd": ROOT,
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
            ctrl.set_proc(proc)
            try:
                assert proc.stdout is not None
                for line in proc.stdout:
                    on_line(line.rstrip("\r\n"))
                    if ctrl.cancel_event.is_set():
                        _kill_process_tree(proc)
                        break
                rc = proc.wait()
            finally:
                ctrl.set_proc(None)

            if ctrl.cancel_event.is_set():
                on_line("[-] Прервано пользователем.")
                return False
            if rc != 0:
                on_line(f"[FAIL] Шаг завершился с кодом {rc}")
                return False
        on_line("[OK] Все шаги успешно завершены.")
        return True
    finally:
        if blob_snapshot is not None and ctrl.cancel_event.is_set():
            for path, raw in blob_snapshot.items():
                if raw is None:
                    path.unlink(missing_ok=True)
                else:
                    path.write_bytes(raw)
            on_line("[INFO] Состояние patches/*.json восстановлено после отмены verify.")
