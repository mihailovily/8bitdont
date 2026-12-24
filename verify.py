import argparse
import ctypes
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEFAULT_DAT = "Ultimate_3C_Plus_r79_V1.02.dat"
DEFAULT_AD_DAT = "Ultimate_3C_Plus_Adapter_r79_V1.02.dat"
BLOB_FILES = (
    ROOT / "patches" / "ble_blobs.json",
    ROOT / "patches" / "ble_v2_blob.json",
    ROOT / "patches" / "dumper_blob.json",
    ROOT / "patches" / "ad_dumper_blob.json",
    ROOT / "patches" / "ad_v2_blob.json",
)

GREEN = "\033[32m"
YELLOW = "\033[33m"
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
            return p.resolve()
        raise FileNotFoundError(f"Stock .dat not found: {p}")

    for cand in (ROOT / "firmware" / DEFAULT_DAT, ROOT / DEFAULT_DAT):
        if cand.is_file():
            return cand.resolve()
    raise FileNotFoundError(f"Stock {DEFAULT_DAT} not found in firmware/ or repo root")


def find_adapter_dat(explicit: str | None) -> Path | None:
    if explicit:
        p = Path(explicit)
        if not p.is_absolute():
            p = Path.cwd() / p
        if p.is_file():
            return p.resolve()
        raise FileNotFoundError(f"Adapter .dat not found: {p}")

    for cand in (ROOT / "firmware" / DEFAULT_AD_DAT, ROOT / DEFAULT_AD_DAT):
        if cand.is_file():
            return cand.resolve()
    return None


def run_step(idx: int, total: int, title: str, cmd: list[str], env: dict[str, str]) -> tuple[str, float]:
    print(f"\n{CYAN}{BOLD}[{idx}/{total}] {title}{RESET}")
    print(f"{DIM}$ {' '.join(cmd)}{RESET}")
    t0 = time.perf_counter()
    res = subprocess.run(cmd, cwd=ROOT, env=env)
    dt = time.perf_counter() - t0
    ok = res.returncode == 0
    status = "PASS" if ok else "FAIL"
    tag = f"{GREEN}PASS{RESET}" if ok else f"{RED}FAIL (exit {res.returncode}){RESET}"
    print(f"{DIM}──>{RESET} {tag} {DIM}({dt:.2f}s){RESET}")
    return status, dt


def main() -> int:
    init_console()
    parser = argparse.ArgumentParser(description="Build, patch, and verify 8bitdont firmware")
    parser.add_argument("-i", "--input", help="Path to stock Ultimate_3C_Plus_r79_V1.02.dat")
    parser.add_argument("--adapter-input", help="Path to stock Ultimate_3C_Plus_Adapter_r79_V1.02.dat")
    parser.add_argument("--gcc", help="Explicit path to riscv-none-elf-gcc")
    parser.add_argument("--skip-build", action="store_true", help="Skip GCC compilation, use existing patches/*.json")
    parser.add_argument("--check-blobs", action="store_true", help="Rebuild and compare committed patch blobs, then restore them")
    parser.add_argument("--v2-only", action="store_true", help="Only build/patch MultiV2 (still runs all tests)")
    parser.add_argument("--ci", action="store_true", help="CI mode without proprietary stock .dat files")
    parser.add_argument("--strict", action="store_true", help="Fail if any mandatory check (Textual Pilot, adapter .dat) is skipped")
    parser.add_argument("-q", "--quiet", action="store_true", help="Pass -q to simulator tests (hide oscillograms)")
    parser.add_argument("-k", "--keep-going", action="store_true", help="Continue running remaining steps after a failure")
    args = parser.parse_args()
    if args.check_blobs and args.skip_build:
        parser.error("--check-blobs cannot be used together with --skip-build")

    py = sys.executable
    stock_dat = None if args.ci else str(find_stock_dat(args.input))
    ad_dat = None if args.ci else find_adapter_dat(args.adapter_input)
    gcc_args = ["--gcc", args.gcc] if args.gcc else []
    q_args = ["-q"] if args.quiet else []
    has_textual = importlib.util.find_spec("textual") is not None
    node_bin = shutil.which("node")

    results: list[tuple[str, str, float]] = []
    mandatory_skips: list[str] = []
    t_all = time.perf_counter()

    with tempfile.TemporaryDirectory(prefix="8bitdont_verify_") as tmp_out_str:
        out_args = ["-o", tmp_out_str]
        build_steps: list[tuple[str, list[str]]] = []

        if not args.skip_build:
            if not args.v2_only:
                build_steps.append(("Build v1 blobs (0b13, 0b22)", [py, "csrc/build.py", *gcc_args]))
            build_steps.append(("Build MultiV2 blob", [py, "csrc/build_v2.py", *gcc_args]))
            if not args.v2_only:
                build_steps.append(("Build stock 0xAE dumper", [py, "csrc/build_dumper.py", *gcc_args]))
                build_steps.append(("Build adapter 0xAE dumper", [py, "csrc/build_ad_dumper.py", *gcc_args]))
                build_steps.append(("Build adapter v2 (XInput/0B22/GIP)", [py, "csrc/build_ad_v2.py", *gcc_args]))

        steps: list[tuple[str, list[str] | None]] = list(build_steps)
        if args.check_blobs:
            steps.append(("Check committed patch blobs", None))

        skipped_items: list[tuple[str, str, bool]] = []
        if not args.ci:
            assert stock_dat is not None
            profiles = ("v2",) if args.v2_only else ("0b13", "0b22", "v2", "dumper")
            for prof in profiles:
                steps.append((f"Patch firmware ({prof})", [py, "patch_xbox_ble.py", "-i", stock_dat, "-p", prof, *out_args]))

            if not args.v2_only:
                if ad_dat is not None:
                    steps.append(("Patch adapter (dumper)", [py, "patch_adapter.py", "-i", str(ad_dat), "-p", "dumper", *out_args]))
                    steps.append(("Patch adapter (v2)", [py, "patch_adapter.py", "-i", str(ad_dat), "-p", "v2", *out_args]))
                else:
                    skipped_items.append(("Patch & test adapter", "adapter .dat not found", True))
        else:
            skipped_items.append(("Patch & simulator tests", "--ci (no proprietary stock .dat)", False))

        dm_cmd = [py, "tests/test_device_manager.py"]
        if args.strict:
            dm_cmd.append("--require-textual")

        if not args.ci:
            steps.extend([
                ("Test v1 simulator & oscillograms", [py, "tests/test_patch_sim.py", *q_args]),
                ("Test MultiV2 simulator & oscillograms", [py, "tests/test_v2_sim.py", *q_args]),
            ])
        steps.extend([
            ("Test HID bootloader flasher", [py, "tests/test_flasher.py"]),
            ("Test ConfigV1 <-> MultiV2 integration" if not args.ci else "Test ConfigV1 unit tests", [py, "tests/test_config_proto.py"]),
            ("Test device_manager & TUI", dm_cmd),
        ])
        if (ROOT / "tests" / "test_release_checks.py").is_file():
            steps.append(("Test release checks (M6/M7/M11/L4/L5)", [py, "tests/test_release_checks.py"]))
        if not args.ci and not args.v2_only and ad_dat is not None:
            steps.append(("Test adapter 0xAE dumper & v2 simulator", [py, "tests/test_adapter_sim.py"]))
        if not has_textual and not args.strict:
            skipped_items.append(("Textual TUI Pilot sub-suite", "textual not installed", True))

        if node_bin:
            steps.append(("Test legacy flash.html JS/WebHID logic", [node_bin, "tests/test_flash_html.mjs"]))
        else:
            skipped_items.append(("Test legacy flash.html JS/WebHID logic", "node not found (legacy)", False))

        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        if args.ci:
            env["EIGHTBITDONT_CI"] = "1"
        elif stock_dat is not None:
            env["EIGHTBITDONT_STOCK_DAT"] = stock_dat
        if ad_dat is not None:
            env["EIGHTBITDONT_AD_DAT"] = str(ad_dat)
        if args.strict:
            env["EIGHTBITDONT_STRICT"] = "1"

        check_blob_files = (ROOT / "patches" / "ble_v2_blob.json",) if args.v2_only else BLOB_FILES
        blob_before = {path: path.read_bytes() if path.is_file() else None for path in check_blob_files} if args.check_blobs else {}
        blobs_restored = False

        def restore_blobs() -> None:
            for path, raw in blob_before.items():
                if raw is None:
                    path.unlink(missing_ok=True)
                else:
                    path.write_bytes(raw)

        aborted_early = False
        try:
            for idx, (title, cmd) in enumerate(steps, 1):
                if cmd is None:
                    print(f"\n{CYAN}{BOLD}[{idx}/{len(steps)}] {title}{RESET}")
                    t0 = time.perf_counter()
                    if not all(r[1] == "PASS" for r in results[:len(build_steps)]):
                        restore_blobs()
                        blobs_restored = True
                        dt = time.perf_counter() - t0
                        print(f"{DIM}──>{RESET} {YELLOW}SKIP{RESET} {DIM}(build failed; originals restored, {dt:.2f}s){RESET}")
                        results.append((title, "SKIP", dt))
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
                    dt = time.perf_counter() - t0
                    status = "PASS" if not mismatches else "FAIL"
                    results.append((title, status, dt))
                    if mismatches:
                        for path in mismatches:
                            print(f"{RED}Blob mismatch: {path.relative_to(ROOT)}{RESET}", file=sys.stderr)
                        print(f"{RED}Committed patch blobs differ from fresh builds; originals restored.{RESET}", file=sys.stderr)
                        print(f"{DIM}──>{RESET} {RED}FAIL{RESET} {DIM}({dt:.2f}s){RESET}")
                        if not args.keep_going:
                            aborted_early = True
                            break
                    else:
                        print(f"{DIM}──>{RESET} {GREEN}PASS{RESET} Committed patch blobs match fresh builds (toolchain ignored); originals restored. {DIM}({dt:.2f}s){RESET}")
                    continue

                status, dt = run_step(idx, len(steps), title, cmd, env)
                results.append((title, status, dt))

                if status == "FAIL" and not args.keep_going:
                    aborted_early = True
                    break
        finally:
            if args.check_blobs and not blobs_restored:
                restore_blobs()

    if not aborted_early:
        for title, reason, mandatory in skipped_items:
            results.append((f"{title} ({reason})", "SKIP", 0.0))
            if mandatory:
                mandatory_skips.append(title)

    total_dt = time.perf_counter() - t_all
    passed = sum(1 for _, st, _ in results if st == "PASS")
    skipped = sum(1 for _, st, _ in results if st == "SKIP")
    failed = sum(1 for _, st, _ in results if st == "FAIL")

    print(f"\n{BOLD}=== Summary ({total_dt:.2f}s) ==={RESET}")
    for title, st, dt in results:
        color = GREEN if st == "PASS" else (YELLOW if st == "SKIP" else RED)
        print(f"  [{color}{st:4s}{RESET}] {title:<54s} {DIM}{dt:5.2f}s{RESET}")

    if failed:
        print(f"\n{RED}{BOLD}{failed} step(s) failed ({passed} passed, {skipped} skipped).{RESET}")
        return 1
    if args.strict and mandatory_skips:
        print(f"\n{RED}{BOLD}Strict mode failed: mandatory check(s) skipped: {', '.join(mandatory_skips)}{RESET}")
        return 1
    if skipped:
        print(f"\n{YELLOW}{BOLD}{passed} PASSED, {skipped} SKIPPED.{RESET}")
        return 0
    print(f"\n{GREEN}{BOLD}ALL {passed} STEPS PASSED.{RESET}")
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
