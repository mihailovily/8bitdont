import argparse
import ctypes
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEFAULT_DAT = "Ultimate_3C_Plus_r79_V1.02.dat"
BLOB_FILES = (
    ROOT / "patches" / "ble_blobs.json",
    ROOT / "patches" / "ble_v2_blob.json",
    ROOT / "patches" / "dumper_blob.json",
    ROOT / "patches" / "ad_dumper_blob.json",
    ROOT / "patches" / "ad_v2_blob.json",
)

GREEN = "\033[32m"
RED = "\033[31m"
CYAN = "\033[36m"
DIM = "\033[2m"
BOLD = "\033[1m"
RESET = "\033[0m"


def _strip_toolchain(raw_bytes: bytes) -> dict:
    obj = json.loads(raw_bytes.decode("utf-8"))
    obj.pop("toolchain", None)
    return obj


def init_console() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if os.name == "nt":
        try:
            k32 = ctypes.windll.kernel32
            h = k32.GetStdHandle(-11)
            mode = ctypes.c_uint32()
            if k32.GetConsoleMode(h, ctypes.byref(mode)):
                k32.SetConsoleMode(h, mode.value | 0x0004)
        except Exception:
            pass


def find_stock_dat(explicit: str | None) -> Path:
    if explicit:
        p = Path(explicit)
        if not p.is_absolute():
            p = Path.cwd() / p
        if p.is_file():
            return p
        raise FileNotFoundError(f"Stock .dat not found: {p}")

    for cand in (ROOT / "firmware" / DEFAULT_DAT, ROOT / DEFAULT_DAT):
        if cand.is_file():
            return cand
    raise FileNotFoundError(f"Stock {DEFAULT_DAT} not found in firmware/ or repo root")


def run_step(idx: int, total: int, title: str, cmd: list[str], env: dict[str, str]) -> tuple[bool, float]:
    print(f"\n{CYAN}{BOLD}[{idx}/{total}] {title}{RESET}")
    print(f"{DIM}$ {' '.join(cmd)}{RESET}")
    t0 = time.perf_counter()
    res = subprocess.run(cmd, cwd=ROOT, env=env)
    dt = time.perf_counter() - t0
    ok = res.returncode == 0
    tag = f"{GREEN}PASS{RESET}" if ok else f"{RED}FAIL (exit {res.returncode}){RESET}"
    print(f"{DIM}──>{RESET} {tag} {DIM}({dt:.2f}s){RESET}")
    return ok, dt


def main() -> int:
    init_console()
    parser = argparse.ArgumentParser(description="Build, patch, and verify 8bitdont firmware")
    parser.add_argument("-i", "--input", help="Path to stock Ultimate_3C_Plus_r79_V1.02.dat")
    parser.add_argument("--gcc", help="Explicit path to riscv-none-elf-gcc")
    parser.add_argument("--skip-build", action="store_true", help="Skip GCC compilation, use existing patches/*.json")
    parser.add_argument("--check-blobs", action="store_true", help="Rebuild and compare committed patch blobs, then restore them")
    parser.add_argument("--v2-only", action="store_true", help="Only build/patch MultiV2 (still runs all tests)")
    parser.add_argument("-q", "--quiet", action="store_true", help="Pass -q to simulator tests (hide oscillograms)")
    parser.add_argument("-k", "--keep-going", action="store_true", help="Continue running remaining steps after a failure")
    args = parser.parse_args()
    if args.check_blobs and args.skip_build:
        parser.error("--check-blobs cannot be used together with --skip-build")

    py = sys.executable
    stock_dat = str(find_stock_dat(args.input))
    gcc_args = ["--gcc", args.gcc] if args.gcc else []
    q_args = ["-q"] if args.quiet else []

    build_steps: list[tuple[str, list[str]]] = []

    if not args.skip_build:
        if not args.v2_only:
            build_steps.append(("Build v1 blobs (0b13, 0b22)", [py, "csrc/build.py", *gcc_args]))
        build_steps.append(("Build MultiV2 blob", [py, "csrc/build_v2.py", *gcc_args]))
        if not args.v2_only:
            build_steps.append(("Build stock 0xAE dumper", [py, "csrc/build_dumper.py", *gcc_args]))
            build_steps.append(("Build adapter 0xAE dumper", [py, "csrc/build_ad_dumper.py", *gcc_args]))
            build_steps.append(("Build adapter v2 (XInput/0B22)", [py, "csrc/build_ad_v2.py", *gcc_args]))

    steps = list(build_steps)
    profiles = ("v2",) if args.v2_only else ("0b13", "0b22", "v2", "dumper")
    for prof in profiles:
        steps.append((f"Patch firmware ({prof})", [py, "patch_xbox_ble.py", "-i", stock_dat, "-p", prof]))

    ad_dat = next(
        (
            p
            for p in (
                ROOT / "firmware" / "Ultimate_3C_Plus_Adapter_r79_V1.02.dat",
                ROOT / "Ultimate_3C_Plus_Adapter_r79_V1.02.dat",
            )
            if p.is_file()
        ),
        None,
    )
    if not args.v2_only and ad_dat is not None:
        steps.append(("Patch adapter (dumper)", [py, "patch_adapter.py", "-i", str(ad_dat), "-p", "dumper"]))
        steps.append(("Patch adapter (v2)", [py, "patch_adapter.py", "-i", str(ad_dat), "-p", "v2"]))

    steps.extend([
        ("Test v1 simulator & oscillograms", [py, "tests/test_patch_sim.py", *q_args]),
        ("Test MultiV2 simulator & oscillograms", [py, "tests/test_v2_sim.py", *q_args]),
        ("Test HID bootloader flasher", [py, "tests/test_flasher.py"]),
        ("Test ConfigV1 <-> MultiV2 integration", [py, "tests/test_config_proto.py"]),
        ("Test device_manager & TUI", [py, "tests/test_device_manager.py"]),
    ])
    if not args.v2_only and ad_dat is not None:
        steps.append(("Test adapter 0xAE dumper simulator", [py, "tests/test_adapter_sim.py"]))
    node_bin = shutil.which("node")
    if node_bin:
        steps.append(("Test flash.html JS/WebHID logic", [node_bin, "tests/test_flash_html.mjs"]))
    else:
        print(f"{DIM}note: node not found; skipping tests/test_flash_html.mjs{RESET}")

    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"

    results: list[tuple[str, bool, float]] = []
    t_all = time.perf_counter()
    check_blob_files = (ROOT / "patches" / "ble_v2_blob.json",) if args.v2_only else BLOB_FILES
    blob_before = {path: path.read_bytes() if path.is_file() else None for path in check_blob_files} if args.check_blobs else {}
    blobs_restored = False

    def restore_blobs() -> None:
        for path, raw in blob_before.items():
            if raw is None:
                path.unlink(missing_ok=True)
            else:
                path.write_bytes(raw)

    try:
        for idx, (title, cmd) in enumerate(steps, 1):
            ok, dt = run_step(idx, len(steps), title, cmd, env)
            results.append((title, ok, dt))

            if not ok and not args.keep_going:
                break

            if args.check_blobs and idx == len(build_steps):
                if not all(r[1] for r in results[:len(build_steps)]):
                    restore_blobs()
                    blobs_restored = True
                    continue
                mismatches = []
                for path, old_raw in blob_before.items():
                    new_raw = path.read_bytes() if path.is_file() else None
                    if old_raw is None or new_raw is None:
                        mismatches.append(path)
                        continue
                    try:
                        if _strip_toolchain(old_raw) != _strip_toolchain(new_raw):
                            mismatches.append(path)
                    except (UnicodeDecodeError, json.JSONDecodeError):
                        mismatches.append(path)
                restore_blobs()
                blobs_restored = True
                results.append(("Check committed patch blobs", not mismatches, 0.0))
                if mismatches:
                    for path in mismatches:
                        print(f"{RED}Blob mismatch: {path.relative_to(ROOT)}{RESET}", file=sys.stderr)
                    print(f"{RED}Committed patch blobs differ from fresh builds; originals restored.{RESET}", file=sys.stderr)
                    return 1
                print(f"{GREEN}PASS{RESET} Committed patch blobs match fresh builds (toolchain ignored); originals restored.")
    finally:
        if args.check_blobs and not blobs_restored:
            restore_blobs()

    total_dt = time.perf_counter() - t_all
    failed = sum(1 for _, ok, _ in results if not ok)

    print(f"\n{BOLD}=== Summary ({total_dt:.2f}s) ==={RESET}")
    for title, ok, dt in results:
        status = f"{GREEN}PASS{RESET}" if ok else f"{RED}FAIL{RESET}"
        print(f"  [{status}] {title:<42s} {DIM}{dt:5.2f}s{RESET}")

    if failed:
        print(f"\n{RED}{BOLD}{failed} step(s) failed.{RESET}")
        return 1
    print(f"\n{GREEN}{BOLD}ALL {len(results)} STEPS PASSED.{RESET}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nInterrupted.")
        sys.exit(130)
    except Exception as exc:
        print(f"{RED}Error: {exc}{RESET}", file=sys.stderr)
        sys.exit(1)
