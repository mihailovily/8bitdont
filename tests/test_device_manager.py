import asyncio
import shutil
import struct
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import core.device_manager as dm
from core.config_proto import (
    AD_MODE_GIP,
    AD_MODE_HID0B22,
    AD_MODE_XINPUT,
    ConfigV1,
    FLAG_INV_LY,
    FLAG_SAME_BDADDR,
    PADDLE_BUTTON_BITS,
    PROFILE_0B13,
    PROFILE_0B22,
)
from core.flasher import DatSection, SECTOR_SIZE
from tests.test_flasher import MockBootloaderTransport
from tests.test_patch_sim import find_stock_dat


def test_validate_dat_sections():
    good = [DatSection(102, 0x6000, SECTOR_SIZE, 0x2066, 0, 79, 0, bytes(SECTOR_SIZE))]
    dm.validate_dat_sections(good)

    bad_cases = [
        [DatSection(102, 0x5000, SECTOR_SIZE, 0x2066, 0, 79, 0, bytes(SECTOR_SIZE))],
        [DatSection(102, 0x6004, SECTOR_SIZE, 0x2066, 0, 79, 0, bytes(SECTOR_SIZE))],
        [DatSection(102, 0x6F000, SECTOR_SIZE * 2, 0x2066, 0, 79, 0, bytes(SECTOR_SIZE * 2))],
        [DatSection(102, 0x6000, 0, 0x2066, 0, 79, 0, b"")],
        [
            DatSection(102, 0x6000, SECTOR_SIZE, 0x2066, 0, 79, 0, bytes(SECTOR_SIZE)),
            DatSection(102, 0x6000, SECTOR_SIZE, 0x2066, 0, 79, 0, bytes(SECTOR_SIZE)),
        ],
    ]
    for secs in bad_cases:
        try:
            dm.validate_dat_sections(secs)
            raise AssertionError(f"Expected ValueError for {secs}")
        except ValueError:
            pass
    print("[PASS] validate_dat_sections range/alignment/overlap guards")


def test_scan_dat_files():
    stock_gp = find_stock_dat()
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        (tmp / "firmware").mkdir()
        (tmp / "backups").mkdir()
        shutil.copy2(ROOT / "r79_masks.json", tmp / "r79_masks.json")
        shutil.copy2(stock_gp, tmp / "firmware" / stock_gp.name)
        corrupt = bytearray(stock_gp.read_bytes())
        corrupt[100] ^= 0xFF
        (tmp / "backups" / "broken.dat").write_bytes(bytes(corrupt))

        items = dm.scan_dat_files(tmp)
        assert len(items) == 2
        by_name = {i.path.name: i for i in items}
        ok_img = by_name[stock_gp.name]
        bad_img = by_name["broken.dat"]
        assert ok_img.valid and ok_img.target == "GP" and ok_img.pid == 0x2066 and ok_img.sectors == 52
        assert not bad_img.valid and bad_img.target == "ERR" and bad_img.error
    print("[PASS] scan_dat_files valid + corrupt .dat detection")


def test_matching_and_boot_picker():
    devs = [
        {"role": "runtime", "vendor_id": 0x2DC8, "product_id": 0x2066, "path": b"gp/rt", "serial_number": "GP1"},
        {"role": "runtime", "vendor_id": 0x2DC8, "product_id": 0x2069, "path": b"ad/rt", "serial_number": "AD1"},
        {"role": "runtime", "vendor_id": 0x2DC8, "product_id": 0x207D, "path": b"ad/idle", "serial_number": ""},
        {"role": "runtime", "vendor_id": 0x045E, "product_id": 0x0B22, "path": b"ad/0b22", "serial_number": ""},
        {"role": "boot", "vendor_id": 0x2DC8, "product_id": 0x2068, "path": b"ad/boot-old", "serial_number": ""},
        {"role": "boot", "vendor_id": 0x2DC8, "product_id": 0x2068, "path": b"ad/boot-foreign", "serial_number": "OTHER"},
    ]
    assert [d["path"] for d in dm._matching_runtime_devs(devs, (0x2066,))] == [b"gp/rt"]
    assert [d["path"] for d in dm._matching_runtime_devs(devs, (0x2069,))] == [b"ad/rt", b"ad/idle", b"ad/0b22"]

    # Foreign non-empty serial + pre-existing empty serial -> must return None (not crash wait loop)
    assert dm._pick_boot_device(devs, (0x2068,), "AD1", True, {"ad/boot-old"}, "boot") is None

    devs_new = devs + [{"role": "boot", "vendor_id": 0x2DC8, "product_id": 0x2068, "path": b"ad/boot-new", "serial_number": ""}]
    picked = dm._pick_boot_device(devs_new, (0x2068,), "AD1", True, {"ad/boot-old"}, "boot")
    assert picked is not None and picked["path"] == b"ad/boot-new"
    print("[PASS] _matching_runtime_devs & _pick_boot_device")


def test_smart_flash_flows():
    stock_gp = find_stock_dat()

    class TailBytesBootTransport(MockBootloaderTransport):
        def write(self, data: bytes) -> None:
            op = struct.unpack_from("<H", data, 2)[0]
            if op == 0x00C0:
                self._reply(0x00C0, 0, payload=b"INFO\\x00\x30\x5c\x78".ljust(46, b"\x00"))
            else:
                super().write(data)

    orig_enum = dm.enumerate_devices
    orig_open = dm.open_transport
    orig_sleep = dm.time.sleep
    orig_reboot = dm.reboot_to_bootloader
    dm.time.sleep = lambda _: None

    try:
        with tempfile.TemporaryDirectory() as td:
            bkp_dir = Path(td) / "backups"

            # 1. Cancel before device appears -> InterruptedError, 0 backups created
            dm.enumerate_devices = lambda: []
            cancel = threading.Event()
            cancel.set()
            try:
                dm.smart_flash(stock_gp, backup_dir=bkp_dir, cancel_event=cancel, wait_timeout_s=1.0)
                raise AssertionError("Expected InterruptedError on cancel")
            except InterruptedError:
                assert not bkp_dir.exists()

            # 2. Auto-boot flow with initial empty poll + transient OSError on open_transport + boot_info rstrip check
            rt_dev = {"role": "runtime", "vendor_id": 0x2DC8, "product_id": 0x2066, "path": b"gp/rt", "serial_number": "SER1"}
            bt_dev = {"role": "boot", "vendor_id": 0x2DC8, "product_id": 0x2065, "path": b"gp/bt", "serial_number": ""}
            polls = [[], [rt_dev], [rt_dev], [bt_dev]]
            dm.enumerate_devices = lambda: polls.pop(0) if len(polls) > 1 else polls[0]

            rt_opens = 0
            boot_sent = []
            bl_tr = TailBytesBootTransport(busy_polls=0)

            class FakeRtTr:
                out_rid = 0x81
                out_len = 64
                def close(self):
                    pass

            def fake_open(dev, **kwargs):
                nonlocal rt_opens
                if dev["role"] == "runtime":
                    rt_opens += 1
                    if rt_opens == 1:
                        raise OSError("Enumerating...")
                    return FakeRtTr()
                return bl_tr

            dm.open_transport = fake_open
            dm.reboot_to_bootloader = lambda tr: boot_sent.append(tr)

            statuses = []
            stats = dm.smart_flash(stock_gp, auto_boot=True, backup_dir=bkp_dir, on_status=statuses.append)
            assert rt_opens == 2 and len(boot_sent) == 1
            assert bl_tr.finished and stats["written_sectors"] == 52
            assert stats["boot_info"] == b"INFO\\x00\x30\x5c\x78".hex()
            assert len(list(bkp_dir.glob("*.dat"))) == 1
            assert any(b"INFO\\x00\x30\x5c\x78".hex()[:24] in s for s in statuses)
    finally:
        dm.enumerate_devices = orig_enum
        dm.open_transport = orig_open
        dm.time.sleep = orig_sleep
        dm.reboot_to_bootloader = orig_reboot
    print("[PASS] smart_flash (deferred backup, cancel, OSError retry, boot_info rstrip)")


def test_build_presets_and_verify_restore():
    for preset in dm.BUILD_PRESETS:
        steps = dm.build_commands_for_preset(preset.key)
        assert steps and all(isinstance(cmd, list) and cmd for _, cmd in steps)

    try:
        dm.build_commands_for_preset("nope")
        raise AssertionError("Expected ValueError for unknown preset")
    except ValueError:
        pass

    with tempfile.TemporaryDirectory() as td:
        fake_blob = Path(td) / "blob.json"
        fake_blob.write_text('{"orig": true}', encoding="utf-8")
        orig_blobs = dm.BLOB_FILES
        orig_cmds = dm.build_commands_for_preset
        ctrl = dm.BuildController()
        lines = []
        try:
            dm.BLOB_FILES = (fake_blob,)
            script = (
                f"from pathlib import Path; import time; "
                f"Path({str(fake_blob)!r}).write_text('{{\"mutated\": true}}'); "
                f"print('MUTATED', flush=True); time.sleep(5)"
            )
            dm.build_commands_for_preset = lambda k: [("Mutate", [sys.executable, "-c", script])]

            def on_line(ln: str):
                lines.append(ln)
                if "MUTATED" in ln:
                    ctrl.cancel()

            ok = dm.run_build_preset("verify", on_line=on_line, controller=ctrl)
            assert ok is False
            assert fake_blob.read_text(encoding="utf-8") == '{"orig": true}'
        finally:
            dm.BLOB_FILES = orig_blobs
            dm.build_commands_for_preset = orig_cmds
    print("[PASS] build presets & verify cancellation blob restoration")


async def _run_tui_pilot():
    import tui
    from textual.widgets import Checkbox, DataTable, Input, Select, Static, TabbedContent

    orig_list = tui.list_device_summaries
    orig_scan = tui.scan_dat_files
    fake_img = dm.DatImageInfo(
        path=ROOT / "firmware" / "dummy.dat",
        rel_path="firmware/dummy.dat",
        target="AD",
        pid=0x2069,
        version=102,
        rev=79,
        size=196608,
        sectors=48,
        valid=True,
        cs1=0x11223344,
        cs2=0x55667788,
    )
    tui.list_device_summaries = lambda probe=False: []
    tui.scan_dat_files = lambda root=ROOT: [fake_img]

    try:
        app = tui.EightBitDontApp()
        async with app.run_test(size=(110, 42)) as pilot:
            await pilot.pause()

            # Backup .dat defaults to False; Flash pictogram present
            assert app.query_one("#chk-backup", Checkbox).value is False
            dt = app.query_one("#dat-table", DataTable)
            assert dt.row_count == 1
            assert "📡 AD" in str(dt.get_cell_at((0, 0)))

            # Adapter SHARE_STAR only enabled in Mode 1 (0B22)
            ad_mode = app.query_one("#ad-mode-sel", Select)
            ad_star = app.query_one("#ad-share-star", Checkbox)
            assert ad_star.disabled is True
            ad_mode.value = AD_MODE_HID0B22
            await pilot.pause()
            assert ad_star.disabled is False
            ad_star.value = True
            ad_mode.value = AD_MODE_XINPUT
            await pilot.pause()
            assert ad_star.disabled is True and ad_star.value is False
            ad_mode.value = AD_MODE_GIP

            # Paddle physical layout: top row = L4 (#gp-p2) left, R4 (#gp-p3) right;
            # bottom row = PL (#gp-p1) left, PR (#gp-p0) right; ConfigV1 order = (PR, PL, L4, R4)
            top_ids = [w.id for w in app.query_one("#paddles-top-row").query(Select)]
            bot_ids = [w.id for w in app.query_one("#paddles-bot-row").query(Select)]
            assert top_ids == ["gp-p2", "gp-p3"] and bot_ids == ["gp-p1", "gp-p0"]

            app.query_one("#gp-p0", Select).value = PADDLE_BUTTON_BITS["Y"]
            app.query_one("#gp-p1", Select).value = PADDLE_BUTTON_BITS["X"]
            app.query_one("#gp-p2", Select).value = PADDLE_BUTTON_BITS["A"]
            app.query_one("#gp-p3", Select).value = PADDLE_BUTTON_BITS["B"]

            # IntSlider keyboard stepping & ConfigV1 sync + reboot status badge
            dz_ls = app.query_one("#gp-d0", tui.IntSlider)
            dz_ls.focus()
            await pilot.press("right", "right", "+")
            assert dz_ls.value == 11
            await pilot.press("2", "5", "enter")
            assert dz_ls.value == 25 and app.query_one("#main-tabs", TabbedContent).active == "tab-gamepad"
            await pilot.press("backspace", "enter")
            assert dz_ls.value == 2
            app.query_one("#gp-flag-ly", Checkbox).value = True
            app.query_one("#gp-profile-sel", Select).value = PROFILE_0B13
            await pilot.pause()

            cfg = app._read_cfg_from_ui()
            assert cfg.ble_profile == PROFILE_0B13
            assert cfg.flags == FLAG_INV_LY
            assert cfg.deadzone[0] == 2
            assert cfg.paddles == (
                PADDLE_BUTTON_BITS["Y"],
                PADDLE_BUTTON_BITS["X"],
                PADDLE_BUTTON_BITS["A"],
                PADDLE_BUTTON_BITS["B"],
            )
            assert app.query_one("#gp-live-meta", Static).has_class("reboot") is True

            # Gain preset button
            app._apply_gain_preset((100, 100, 40, 40))
            assert app._read_cfg_from_ui().rumble_gain == (100, 100, 40, 40)

            # on_key must NOT switch tab while typing inside Input
            tabs = app.query_one("#main-tabs", TabbedContent)
            tabs.active = "tab-gamepad"
            await pilot.pause()
            app.query_one("#gp-json-path", Input).focus()
            await pilot.press("1")
            assert tabs.active == "tab-gamepad"

            # Switching tabs via digit when focus is not on Input
            app.query_one("#btn-gp-read").focus()
            await pilot.press("6")
            await pilot.pause()
            assert tabs.active == "tab-help"

            # Verify header device status (English) and top hint bar on hover/focus
            assert app.title == "8bitdont"
            assert app.sub_title.startswith("Device: none")
            app.action_switch_tab("tab-flash")
            await pilot.pause()
            hb = app.query_one("#hint-bar", Static)
            assert not hb.has_class("visible")
            await pilot.hover("#chk-backup")
            await pilot.pause()
            assert hb.has_class("visible")
            assert "Копия .dat" in str(hb.render())
            await pilot.hover("#main-tabs")
            await pilot.pause()
            assert not hb.has_class("visible")
            app.query_one("#chk-autoboot").focus()
            await pilot.pause()
            assert hb.has_class("visible")
            assert "Авто-вход в BOOT" in str(hb.render())
            app.set_focus(None)
            await pilot.pause()
            assert not hb.has_class("visible")

            # Verify ComboModal round-trip
            app.query_one("#gp-flag-mac", Checkbox).value = True
            assert app._read_cfg_from_ui().flags == (FLAG_INV_LY | FLAG_SAME_BDADDR)
            assert ConfigV1.from_bytes(app._read_cfg_from_ui().to_bytes()) == app._read_cfg_from_ui()
    finally:
        tui.list_device_summaries = orig_list
        tui.scan_dat_files = orig_scan
    print("[PASS] Textual TUI headless Pilot (pictograms, sliders, L4/R4 & PL/PR layout, flags, modals)")


def run_all():
    test_validate_dat_sections()
    test_scan_dat_files()
    test_matching_and_boot_picker()
    test_smart_flash_flows()
    test_build_presets_and_verify_restore()
    try:
        import textual  # noqa: F401
    except ImportError:
        print("[SKIP] Textual TUI Pilot test (textual not installed in this Python; run via poetry run)")
    else:
        asyncio.run(_run_tui_pilot())
    print("\nALL DEVICE_MANAGER & TUI TESTS PASSED")


if __name__ == "__main__":
    run_all()
