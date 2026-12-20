import argparse
import ctypes
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEFAULT_DAT = "Ultimate_3C_Plus_r79_V1.02.dat"

GREEN = "\033[32m"
RED = "\033[31m"
CYAN = "\033[36m"
DIM = "\033[2m"
BOLD = "\033[1m"
RESET = "\033[0m"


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
    parser.add_argument("--v2-only", action="store_true", help="Only build/patch MultiV2 (still runs all tests)")
    parser.add_argument("-q", "--quiet", action="store_true", help="Pass -q to simulator tests (hide oscillograms)")
    parser.add_argument("-k", "--keep-going", action="store_true", help="Continue running remaining steps after a failure")
    args = parser.parse_args()

    py = sys.executable
    stock_dat = str(find_stock_dat(args.input))
    gcc_args = ["--gcc", args.gcc] if args.gcc else []
    q_args = ["-q"] if args.quiet else []

    steps: list[tuple[str, list[str]]] = []

    if not args.skip_build:
        if not args.v2_only:
            steps.append(("Build v1 blobs (0b13, 0b22)", [py, "csrc/build.py", *gcc_args]))
        steps.append(("Build MultiV2 blob", [py, "csrc/build_v2.py", *gcc_args]))

    profiles = ("v2",) if args.v2_only else ("0b13", "0b22", "v2")
    for prof in profiles:
        steps.append((f"Patch firmware ({prof})", [py, "patch_xbox_ble.py", "-i", stock_dat, "-p", prof]))

    steps.extend([
        ("Test v1 simulator & oscillograms", [py, "tests/test_patch_sim.py", *q_args]),
        ("Test MultiV2 simulator & oscillograms", [py, "tests/test_v2_sim.py", *q_args]),
        ("Test HID bootloader flasher", [py, "tests/test_flasher.py"]),
        ("Test ConfigV1 <-> MultiV2 integration", [py, "tests/test_config_proto.py"]),
    ])

    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"

    results: list[tuple[str, bool, float]] = []
    t_all = time.perf_counter()

    for idx, (title, cmd) in enumerate(steps, 1):
        ok, dt = run_step(idx, len(steps), title, cmd, env)
        results.append((title, ok, dt))
        if not ok and not args.keep_going:
            break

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