import contextlib
import io
import os
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "csrc"))

import core.device_manager as dm
from build import ALLOWED_SECTIONS, parse_elf
from patch_adapter import find_adapter_dat, patch_adapter_file
from patch_xbox_ble import patch_firmware, publish_verified_pair
from tests.test_patch_sim import find_stock_dat


def test_m6_atomic_publish_and_preserve():
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        out_dat = d / "fw.dat"
        out_bin = d / "fw.bin"
        out_dat.write_bytes(b"OLD_DAT")
        out_bin.write_bytes(b"OLD_BIN")

        # 1. Verification failure must preserve previous .dat and .bin untouched
        try:
            publish_verified_pair(
                out_dat,
                b"NEW_DAT",
                out_bin,
                b"NEW_BIN",
                lambda td_p, tb_p: (_ for _ in ()).throw(RuntimeError("verify boom")),
            )
            raise AssertionError("Expected RuntimeError on verify failure")
        except RuntimeError:
            assert out_dat.read_bytes() == b"OLD_DAT"
            assert out_bin.read_bytes() == b"OLD_BIN"

        # 2. Failure on second os.replace must roll back out_dat to previous bytes
        orig_replace = os.replace
        calls = {"n": 0}

        def fail_second_replace(src, dst):
            calls["n"] += 1
            if calls["n"] == 2:
                raise OSError("disk full on .bin replace")
            return orig_replace(src, dst)

        os.replace = fail_second_replace
        try:
            publish_verified_pair(out_dat, b"NEW_DAT", out_bin, b"NEW_BIN", lambda a, b: None)
            raise AssertionError("Expected OSError on second replace")
        except OSError:
            assert out_dat.read_bytes() == b"OLD_DAT"
            assert out_bin.read_bytes() == b"OLD_BIN"
        finally:
            os.replace = orig_replace

        # 2b. Filename "__prev.dat" must not collide with backup staging
        prev_dat = d / "__prev.dat"
        prev_bin = d / "__prev.bin"
        prev_dat.write_bytes(b"OLD_PREV")
        prev_bin.write_bytes(b"OLD_PBIN")
        publish_verified_pair(prev_dat, b"NEW_PREV", prev_bin, b"NEW_PBIN", lambda a, b: None)
        assert prev_dat.read_bytes() == b"NEW_PREV" and prev_bin.read_bytes() == b"NEW_PBIN"

        # 3. Real patchers with -o output_dir do not touch files next to input .dat
        if os.environ.get("EIGHTBITDONT_CI") != "1":
            stock_gp = find_stock_dat()
            in_dir = d / "in"
            out_dir = d / "out"
            in_dir.mkdir()
            copied_gp = in_dir / stock_gp.name
            shutil.copy2(stock_gp, copied_gp)
            sentinel = in_dir / f"{stock_gp.stem}_MultiV2.dat"
            sentinel.write_bytes(b"KEEP_ME")
            res_dat = patch_firmware(copied_gp, ROOT / "r79_masks.json", "v2", output_dir=out_dir)
            assert res_dat.parent == out_dir and res_dat.is_file()
            assert sentinel.read_bytes() == b"KEEP_ME"

            try:
                ad_stock = find_adapter_dat()
            except FileNotFoundError:
                ad_stock = None
            if ad_stock is not None:
                copied_ad = in_dir / ad_stock.name
                shutil.copy2(ad_stock, copied_ad)
                ad_sentinel = in_dir / f"{ad_stock.stem}_Switchable0B22.dat"
                ad_sentinel.write_bytes(b"KEEP_AD")
                res_ad = patch_adapter_file(copied_ad, profile="v2", output_dir=out_dir)
                assert res_ad.parent == out_dir and res_ad.is_file()
                assert ad_sentinel.read_bytes() == b"KEEP_AD"
    print("[PASS] M6 atomic publish, rollback on second-write failure, and -o output-dir isolation")


def _get_test_stock_dat(tmpdir: Path) -> Path:
    if os.environ.get("EIGHTBITDONT_CI") == "1":
        from tests.helpers import make_synthetic_dat

        return make_synthetic_dat(tmpdir / "Ultimate_3C_Plus_r79_V1.02.dat", pid=0x2066, sectors=4)
    return find_stock_dat()


def test_m7_installed_empty_cwd():
    pyproject_txt = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "r79_masks.json" in pyproject_txt
    assert "patches/*.json" in pyproject_txt
    assert "patch_xbox_ble.py" in pyproject_txt
    assert "patch_adapter.py" in pyproject_txt
    assert 'license = "GPL-3.0' in pyproject_txt

    orig_pkg = dm.PACKAGE_DIR
    orig_cwd = Path.cwd()
    with tempfile.TemporaryDirectory() as td:
        stock_gp = _get_test_stock_dat(Path(td))
        empty_dir = Path(td) / "user_empty"
        fake_pkg = Path(td) / "site_packages"
        empty_dir.mkdir()
        fake_pkg.mkdir()
        try:
            dm.PACKAGE_DIR = fake_pkg
            os.chdir(empty_dir)

            assert dm.find_checkout_root() is None
            assert dm.get_work_dir() == empty_dir.resolve()
            assert dm.scan_dat_files() == []

            # Copying a valid .dat into empty user folder (WITHOUT r79_masks.json there!) must scan cleanly
            shutil.copy2(stock_gp, empty_dir / "user_gp.dat")
            imgs = dm.scan_dat_files()
            assert len(imgs) == 1 and imgs[0].valid and imgs[0].target == "GP"

            # Build commands must fail with a clear checkout message instead of FileNotFoundError on site-packages
            try:
                dm.build_commands_for_preset("gp_v2")
                raise AssertionError("Expected RuntimeError when outside checkout")
            except RuntimeError as exc:
                assert "source repository" in str(exc)
        finally:
            os.chdir(orig_cwd)
            dm.PACKAGE_DIR = orig_pkg
    print("[PASS] M7 installed package paths (empty cwd, bundled r79_masks, clean checkout guard)")


def test_m11_external_dat_and_strict():
    with tempfile.TemporaryDirectory() as td:
        stock_gp = _get_test_stock_dat(Path(td))
        ext_dat = Path(td) / "custom_named_stock.dat"
        shutil.copy2(stock_gp, ext_dat)
        env = os.environ.copy()
        env["EIGHTBITDONT_STOCK_DAT"] = str(ext_dat)
        res = subprocess.run(
            [sys.executable, "-c", "from tests.test_patch_sim import find_stock_dat; print(find_stock_dat())"],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        assert Path(res.stdout.strip()).resolve() == ext_dat.resolve()

    # Check strict mode rejects missing textual when textual import fails
    code = (
        "import builtins, sys; orig = builtins.__import__; "
        "builtins.__import__ = lambda n, *a, **k: (_ for _ in ()).throw(ImportError('no textual')) if n == 'textual' else orig(n, *a, **k); "
        "sys.argv = ['test_device_manager.py', '--require-textual']; "
        "import tests.test_device_manager as tdm; tdm.run_all()"
    )
    res_strict = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)
    assert res_strict.returncode != 0 and "textual is not installed" in (res_strict.stderr + res_strict.stdout)
    print("[PASS] M11 external stock .dat propagation & --require-textual strict mode")


def test_l4_xinput_stress_guards():
    if os.name != "nt":
        print("[SKIP] L4 xinput_stress test (Windows only)")
        return
    import ctypes
    import tools.xinput_stress as xs

    try:
        xs.WgiGamepad(timeout_s=0.0, index=-1)
        raise AssertionError("Expected ValueError for negative WGI index")
    except ValueError:
        pass

    # Multi-device detection -> active_slots has 2 slots, explicit slot picks requested one
    def two_slots(slot, pstate):
        return 0 if slot in (0, 2) else 1167

    slot0, active = xs.select_xinput_slot(None, get_state_fn=two_slots)
    assert slot0 == 0 and active == [0, 2]
    slot2, _ = xs.select_xinput_slot(2, get_state_fn=two_slots)
    assert slot2 == 2

    # Mid-run disconnect aborts measurement and marks aborted=True
    t_state = {"ns": 0, "calls": 0}
    def fake_clock():
        t_state["ns"] += 5_000_000
        return t_state["ns"]

    def disconnect_mid(slot, pstate):
        t_state["calls"] += 1
        if t_state["calls"] > 4:
            return 1167
        st = ctypes.cast(pstate, ctypes.POINTER(xs.XINPUT_STATE)).contents
        st.dwPacketNumber = t_state["calls"]
        return 0

    def fail_set(slot, pvib):
        return 5  # access denied / error

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        res = xs.measure(
            0,
            "L4-TEST",
            seconds=1.0,
            mode="xi2",
            vib_hz=100,
            ambiguous_note="2 devices",
            get_state_fn=disconnect_mid,
            set_state_fn=fail_set,
            clock_ns_fn=fake_clock,
        )
    out = buf.getvalue()
    assert res["aborted"] is True and res["xi_vib_fails"] >= 1 and res["ambiguous"] is True
    assert "[INVALID / ABORTED]" in out and "[WARN / AMBIGUOUS]" in out and "XInputSetState errors:" in out
    print("[PASS] L4 xinput_stress multi-device ambiguity, XInputSetState error count & disconnect abort")


def test_l5_parse_elf_no_global_mutation():
    # Minimal valid 32-bit LE EM_RISCV ELF with one PROGBITS SHF_ALLOC section ".custom_sec"
    shstr = b"\x00.custom_sec\x00.shstrtab\x00"
    sec_data = b"\x13\x00\x00\x00"
    off_sec = 0x100
    off_shstr = 0x110
    off_shdr = 0x140
    ehdr = struct.pack(
        "<16sHHIIIIIHHHHHH",
        b"\x7fELF\x01\x01\x01" + b"\x00" * 9,
        2, 243, 1, 0, 0, off_shdr, 0, 52, 0, 0, 40, 3, 2,
    )
    buf = bytearray(ehdr)
    buf += b"\x00" * (off_sec - len(buf)) + sec_data
    buf += b"\x00" * (off_shstr - len(buf)) + shstr
    buf += b"\x00" * (off_shdr - len(buf))
    buf += struct.pack("<10I", 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)
    buf += struct.pack("<10I", 1, 1, 0x2, 0x20000000, off_sec, len(sec_data), 0, 0, 4, 0)
    buf += struct.pack("<10I", 13, 3, 0, 0, off_shstr, len(shstr), 0, 0, 1, 0)

    before = set(ALLOWED_SECTIONS)
    secs, _ = parse_elf(bytes(buf), allowed_sections={".custom_sec"})
    assert ".custom_sec" in secs and secs[".custom_sec"] == (0x20000000, sec_data)
    assert ALLOWED_SECTIONS == before
    try:
        parse_elf(bytes(buf))
        raise AssertionError("Expected rejection under default ALLOWED_SECTIONS")
    except RuntimeError:
        pass
    print("[PASS] L5 parse_elf explicit allowed_sections without global mutation")


def test_i18n_catalogs_and_fallback():
    import asyncio
    import string
    import core.i18n as i18n

    en_cat = i18n.load_catalog("en")
    ru_cat = i18n.load_catalog("ru")
    assert set(en_cat.keys()) == set(ru_cat.keys()), (
        f"Locale key mismatch: only_en={sorted(set(en_cat) - set(ru_cat))}, "
        f"only_ru={sorted(set(ru_cat) - set(en_cat))}"
    )

    fmt = string.Formatter()
    for key in sorted(en_cat):
        en_fields = {f for _, f, _, _ in fmt.parse(en_cat[key]) if f is not None}
        ru_fields = {f for _, f, _, _ in fmt.parse(ru_cat[key]) if f is not None}
        assert en_fields == ru_fields, f"Placeholder mismatch for {key}: en={en_fields}, ru={ru_fields}"

    pyproject_txt = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "core/locales/*.json" in pyproject_txt

    orig_env = os.environ.get("EIGHTBITDONT_LANG")
    try:
        os.environ.pop("EIGHTBITDONT_LANG", None)
        i18n.set_lang(None)
        assert i18n.get_lang() == "en"
        assert i18n.normalize_lang("ru_RU") == "ru"
        assert i18n.normalize_lang("en-US") == "en"
        assert i18n.normalize_lang("fr_FR") == "en"
        assert i18n.t("flash.ui.chk_backup") == "Backup .dat"

        os.environ["EIGHTBITDONT_LANG"] = "ru_RU"
        assert i18n.get_lang() == "ru"
        assert i18n.t("flash.ui.chk_backup") == "Копия .dat"

        assert i18n.set_lang("en") == "en"
        assert i18n.t("flash.ui.chk_backup") == "Backup .dat"
        assert i18n.set_lang("ru") == "ru"
        assert i18n.t("flash.ui.chk_backup") == "Копия .dat"
        assert i18n.t("__missing.key__") == "__missing.key__"
        assert i18n.t("build.ui.log_start", key="ad_v2") == "[BUILD] Запуск задачи: ad_v2"
        assert i18n.set_lang("en") == "en"
        assert i18n.t("build.ui.log_err", key="ad_v2", err="boom") == "[FAIL] Build ad_v2: boom"
        assert i18n.set_lang("ru") == "ru"

        require_textual = "--require-textual" in sys.argv or os.environ.get("EIGHTBITDONT_STRICT") == "1"
        try:
            import textual  # noqa: F401
        except ImportError:
            if require_textual:
                raise RuntimeError("textual is not installed (--require-textual / EIGHTBITDONT_STRICT=1)")
            print("[SKIP] i18n Textual Pilot check (textual not installed)")
        else:
            import tui
            from textual.widgets import Static

            for hid in tui.HINT_IDS:
                assert f"hint.{hid}.title" in en_cat and f"hint.{hid}.body" in en_cat, f"Missing hint key for {hid}"

            async def _check_ru_hint():
                orig_list = tui.list_device_summaries
                orig_scan = tui.scan_dat_files
                tui.list_device_summaries = lambda probe=False: []
                tui.scan_dat_files = lambda root=ROOT: []
                try:
                    app = tui.EightBitDontApp()
                    async with app.run_test(size=(110, 42)) as pilot:
                        await pilot.pause()
                        await app.workers.wait_for_complete()
                        app.query_one("#chk-autoboot").focus()
                        await pilot.pause()
                        hb = app.query_one("#hint-bar", Static)
                        assert hb.has_class("visible") and "Авто-вход в BOOT" in str(hb.render())
                finally:
                    tui.list_device_summaries = orig_list
                    tui.scan_dat_files = orig_scan

            asyncio.run(_check_ru_hint())
    finally:
        i18n.set_lang(None)
        if orig_env is None:
            os.environ.pop("EIGHTBITDONT_LANG", None)
        else:
            os.environ["EIGHTBITDONT_LANG"] = orig_env
    print("[PASS] i18n catalogs, placeholder parity, fallback, pyproject include & RU Pilot hint")


def run_all():
    test_m6_atomic_publish_and_preserve()
    test_m7_installed_empty_cwd()
    test_m11_external_dat_and_strict()
    test_l4_xinput_stress_guards()
    test_l5_parse_elf_no_global_mutation()
    test_i18n_catalogs_and_fallback()
    print("\nALL RELEASE CHECKS PASSED")


if __name__ == "__main__":
    run_all()
