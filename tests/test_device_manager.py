import asyncio
import os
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


def _get_test_stock_dat(tmpdir: Path) -> Path:
    if os.environ.get("EIGHTBITDONT_CI") == "1":
        from tests.helpers import make_synthetic_dat

        return make_synthetic_dat(tmpdir / "Ultimate_3C_Plus_r79_V1.02.dat", pid=0x2066, sectors=4)
    return find_stock_dat()


def test_scan_dat_files():
    with tempfile.TemporaryDirectory() as td, tempfile.TemporaryDirectory() as td_src:
        tmp = Path(td)
        stock_gp = _get_test_stock_dat(Path(td_src))
        exp_sectors = (len(stock_gp.read_bytes()) - 28 + SECTOR_SIZE - 1) // SECTOR_SIZE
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
        assert ok_img.valid and ok_img.target == "GP" and ok_img.pid == 0x2066 and ok_img.sectors == exp_sectors
        assert not bad_img.valid and bad_img.target == "ERR" and bad_img.error

        # Cache hit on valid image, errors must NOT be cached
        dm._DAT_SCAN_CACHE.clear()
        build_calls = {"n": 0}
        orig_build_plan = dm.build_flash_plan

        def counting_build_plan(src, **kw):
            build_calls["n"] += 1
            return orig_build_plan(src, **kw)

        dm.build_flash_plan = counting_build_plan
        try:
            dm.scan_dat_files(tmp)
            assert build_calls["n"] == 2
            dm.scan_dat_files(tmp)
            assert build_calls["n"] == 3  # valid cached, broken re-evaluated
        finally:
            dm.build_flash_plan = orig_build_plan

        # patch_stock_dat("gp_v2", ...) must succeed with empty stdout (real stock only)
        if os.environ.get("EIGHTBITDONT_CI") != "1":
            import contextlib, io
            out_dir = tmp / "patched"
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                patched = dm.patch_stock_dat(tmp / "firmware" / stock_gp.name, "gp_v2", output_dir=out_dir)
            assert patched.is_file() and patched.parent == out_dir and buf.getvalue() == ""
    print("[PASS] scan_dat_files valid + corrupt .dat detection, cache & patch_stock_dat")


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
            stock_gp = _get_test_stock_dat(Path(td))
            exp_sectors = (len(stock_gp.read_bytes()) - 28 + SECTOR_SIZE - 1) // SECTOR_SIZE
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
            assert bl_tr.finished and stats["written_sectors"] == exp_sectors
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
    with tempfile.TemporaryDirectory() as td_co:
        checkout_root = None
        if os.environ.get("EIGHTBITDONT_CI") == "1":
            checkout_root = Path(td_co)
            fw_dir = checkout_root / "firmware"
            fw_dir.mkdir()
            (fw_dir / "Ultimate_3C_Plus_r79_V1.02.dat").write_bytes(b"")
            (fw_dir / "Ultimate_3C_Plus_Adapter_r79_V1.02.dat").write_bytes(b"")
        for preset in dm.BUILD_PRESETS:
            steps = dm.build_commands_for_preset(preset.key, checkout_root=checkout_root)
            assert steps and all(isinstance(cmd, list) and cmd for _, cmd in steps)

        try:
            dm.build_commands_for_preset("nope", checkout_root=checkout_root)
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
            dm.build_commands_for_preset = lambda k, **_: [("Mutate", [sys.executable, "-c", script])]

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
            await app.workers.wait_for_complete()

            # Backup .dat defaults to False; Flash pictogram present
            assert app.query_one("#chk-backup", Checkbox).value is False
            dt = app.query_one("#dat-table", DataTable)
            assert dt.row_count == 1
            assert "📡 AD" in str(dt.get_cell_at((0, 0)))

            # Service target button states & cancel button
            from textual.widgets import Button
            svc_sel = app.query_one("#svc-target-sel", Select)
            btn_mac = app.query_one("#btn-svc-mac", Button)
            btn_boot = app.query_one("#btn-svc-enter-boot", Button)
            btn_cancel = app.query_one("#btn-svc-cancel", Button)
            assert svc_sel.value == "adapter" and btn_mac.disabled is True and btn_boot.disabled is False
            assert btn_cancel.disabled is True
            svc_sel.value = "gp_usb"
            await pilot.pause()
            assert btn_mac.disabled is False and btn_boot.disabled is False
            svc_sel.value = "gp_24g"
            await pilot.pause()
            assert btn_mac.disabled is False and btn_boot.disabled is True
            svc_sel.value = "adapter"
            await pilot.pause()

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
            assert "Backup .dat" in str(hb.render())
            await pilot.hover("#main-tabs")
            await pilot.pause()
            assert not hb.has_class("visible")
            app.query_one("#chk-autoboot").focus()
            await pilot.pause()
            assert hb.has_class("visible")
            assert "Auto-enter BOOT" in str(hb.render())
            app.set_focus(None)
            await pilot.pause()
            assert not hb.has_class("visible")

            # Verify ComboModal round-trip
            app.query_one("#gp-flag-mac", Checkbox).value = True
            assert app._read_cfg_from_ui().flags == (FLAG_INV_LY | FLAG_SAME_BDADDR)
            assert ConfigV1.from_bytes(app._read_cfg_from_ui().to_bytes()) == app._read_cfg_from_ui()

            # Hover fix: moving mouse over empty area must NOT erase keyboard-focus hint
            app.query_one("#chk-autoboot").focus()
            await pilot.pause()
            assert hb.has_class("visible") and "Auto-enter BOOT" in str(hb.render())
            await pilot.hover("#main-tabs")
            await pilot.pause()
            assert hb.has_class("visible") and "Auto-enter BOOT" in str(hb.render())
            app.set_focus(None)
            await pilot.pause()

            # L2: refreshing .dat table preserves selected path; scan error updates #flash-info
            fake_img2 = dm.DatImageInfo(
                path=ROOT / "firmware" / "second.dat",
                rel_path="firmware/second.dat",
                target="GP",
                pid=0x2066,
                version=102,
                rev=79,
                size=229376,
                sectors=56,
                valid=True,
                cs1=0x11111111,
                cs2=0x22222222,
                sha256="b" * 64,
            )
            app._apply_dat_images([fake_img, fake_img2])
            app._select_dat_index(1)
            app._apply_dat_images([fake_img, fake_img2])
            assert app._selected_dat is not None and app._selected_dat.path == fake_img2.path

            tui.scan_dat_files = lambda root=ROOT: (_ for _ in ()).throw(ValueError("broken masks"))
            app._refresh_dat_table()
            await app.workers.wait_for_complete()
            await pilot.pause()
            assert "broken masks" in str(app.query_one("#flash-info", Static).render())
            tui.scan_dat_files = lambda root=ROOT: [fake_img]

            # M8 & M9: Adapter Mode 2 flags=0x05 preserves SHARE_STAR even on rapid Mode 1->2->1 toggle;
            # reset 0xA3 updates form, and stale form requires confirmation before save
            orig_open_cli = tui.open_client_for_target
            ad_mock_state = {"mode": AD_MODE_GIP, "flags": 0x05, "active": AD_MODE_GIP, "fail_read_after_reset": False}
            class MockAdCli:
                def get_info(self):
                    from core.config_proto import DeviceInfo
                    return DeviceInfo(1, ad_mock_state["active"], 8, 0x02)
                def read_adapter_config(self):
                    if ad_mock_state["fail_read_after_reset"]:
                        raise TimeoutError("0xA1 timeout")
                    return ad_mock_state["mode"], ad_mock_state["flags"]
                def set_adapter_mode(self, m, f):
                    ad_mock_state["mode"], ad_mock_state["flags"] = m, f
                def reset_config(self):
                    ad_mock_state["mode"], ad_mock_state["flags"] = AD_MODE_XINPUT, 0
                def reboot(self):
                    from core.flasher import REBOOT_CONFIRMED
                    ad_mock_state["active"] = ad_mock_state["mode"]
                    return REBOOT_CONFIRMED
            class DummyTr:
                device_id = "AD-1"
                def close(self): pass
            try:
                tui.open_client_for_target = lambda tgt: (DummyTr(), MockAdCli())
                app._on_ad_read()
                await app.workers.wait_for_complete()
                await pilot.pause()
                assert app._ad_share_star is True and ad_star.disabled is True
                # Save without editing in Mode 2 -> flags MUST remain 0x05
                app._start_adapter_write(reboot=False)
                await app.workers.wait_for_complete()
                await pilot.pause()
                assert ad_mock_state["flags"] == 0x05
                # Rapid Mode 1 -> Mode 2 -> Mode 1 without intermediate pause must keep _ad_share_star == True
                ad_mode.value = AD_MODE_HID0B22
                ad_mode.value = AD_MODE_GIP
                ad_mode.value = AD_MODE_HID0B22
                await pilot.pause()
                assert app._ad_share_star is True and ad_star.disabled is False and ad_star.value is True
                # Reset 0xA3 -> form updates to Stock XInput, share_star False
                assert app._begin_task()
                app._adapter_cmd_worker("reset")
                await app.workers.wait_for_complete()
                await pilot.pause()
                assert ad_mode.value == AD_MODE_XINPUT and app._ad_share_star is False and not app._ad_form_stale
                # Reset 0xA3 with read failure -> marks form stale & requires ConfirmModal on Save
                ad_mock_state["fail_read_after_reset"] = True
                assert app._begin_task()
                app._adapter_cmd_worker("reset")
                await app.workers.wait_for_complete()
                await pilot.pause()
                assert app._ad_form_stale is True
                app._start_adapter_write(reboot=False)
                await pilot.pause()
                assert len(app.screen_stack) == 2
                await pilot.press("y")
                await app.workers.wait_for_complete()
                await pilot.pause()
                assert len(app.screen_stack) == 1 and app._ad_form_stale is False

                # M10: per-target sync, drafts, SAME_BDADDR without reboot -> separate reboot clears badge
                gp_devs = {
                    "gp_usb": {"active": PROFILE_0B22, "cfg": ConfigV1(ble_profile=PROFILE_0B22, flags=0)},
                    "gp_24g": {"active": PROFILE_0B13, "cfg": ConfigV1(ble_profile=PROFILE_0B13, flags=0)},
                }
                def make_gp_cli(tgt):
                    st = gp_devs[tgt]
                    class MockGpCli:
                        def get_info(self):
                            from core.config_proto import DeviceInfo
                            return DeviceInfo(1, st["active"], 36, 0x01)
                        def read_config(self):
                            return st["cfg"]
                        def write_config(self, c):
                            st["cfg"] = c
                        def reboot(self):
                            from core.flasher import REBOOT_CONFIRMED
                            st["active"] = st["cfg"].ble_profile
                            return REBOOT_CONFIRMED
                    tr = DummyTr()
                    tr.device_id = f"DEV-{tgt}"
                    return tr, MockGpCli()

                tui.open_client_for_target = make_gp_cli
                app.REBOOT_POLL_DELAY = 0.0
                app.query_one("#gp-target-sel", Select).value = "gp_usb"
                await pilot.pause()
                app._on_gp_read()
                await app.workers.wait_for_complete()
                await pilot.pause()
                # Edit deadzone on gp_usb, switch to gp_24g -> ConfirmModal required on cross-target write
                app.query_one("#gp-d0", tui.IntSlider).value = 15
                app.query_one("#gp-target-sel", Select).value = "gp_24g"
                await pilot.pause()
                app._start_gp_write(reboot=False)
                await pilot.pause()
                assert len(app.screen_stack) == 2
                await pilot.press("n")
                await pilot.pause()
                # Read gp_24g (gets profile 0B13, dz=0), then switch back to gp_usb -> restores gp_usb draft (dz=15)!
                app._on_gp_read()
                await app.workers.wait_for_complete()
                await pilot.pause()
                assert app._read_cfg_from_ui().ble_profile == PROFILE_0B13
                app.query_one("#gp-target-sel", Select).value = "gp_usb"
                await pilot.pause()
                assert app._read_cfg_from_ui().deadzone[0] == 15 and app._gp_source_target == "gp_usb"
                # Toggle SAME_BDADDR on gp_usb, save WITHOUT reboot -> badge stays reboot; separate reboot clears it
                app.query_one("#gp-flag-mac", Checkbox).value = True
                await pilot.pause()
                app._start_gp_write(reboot=False)
                await app.workers.wait_for_complete()
                await pilot.pause()
                assert app.query_one("#gp-live-meta", Static).has_class("reboot") is True
                app._on_gp_reboot()
                await app.workers.wait_for_complete()
                await pilot.pause()
                assert app.query_one("#gp-live-meta", Static).has_class("reboot") is False
            finally:
                tui.open_client_for_target = orig_open_cli

            # L1 in TUI: unconfirmed probe retries after delay without reconnect
            app.PROBE_RETRY_DELAY = 0.0
            unconf = dm.DeviceSummary("runtime", 0x2DC8, 0x2066, "S1", "gp/1", "3C+", "unconfirmed (timeout)", probe_ok=False)
            conf = dm.DeviceSummary("runtime", 0x2DC8, 0x2066, "S1", "gp/1", "3C+", "MultiV2 v1: Xbox Elite 2", probe_ok=True)
            poll_seq = [unconf, conf]
            def fake_list_l1(probe=False):
                if not probe:
                    return [dm.DeviceSummary("runtime", 0x2DC8, 0x2066, "S1", "gp/1", "3C+")]
                return [poll_seq.pop(0) if len(poll_seq) > 1 else poll_seq[0]]
            tui.list_device_summaries = fake_list_l1
            app._poll_devices(force_probe=True)
            await app.workers.wait_for_complete()
            await pilot.pause()
            assert "unconfirmed" in app.sub_title and app._last_probe_ok is False
            app._poll_devices(force_probe=False)
            await app.workers.wait_for_complete()
            await pilot.pause()
            assert "MultiV2" in app.sub_title and app._last_probe_ok is True

        # H4 Pilot test (still inside outer try/finally so list_device_summaries & scan_dat_files are restored!)
        orig_smart = tui.smart_flash
        try:
            entered_flash = threading.Event()
            release_flash = threading.Event()
            flash_finished = threading.Event()
            from core.flasher import FlashPlan, REBOOT_CONFIRMED
            dummy_plan = FlashPlan(ROOT / "firmware" / "dummy.dat", b"0" * 32, "a" * 64, (), (), 0x2066, (0x2065,), 4096, 1)

            def fake_smart_flash(plan, **kw):
                kw["on_phase"]("waiting")
                kw["on_phase"]("flashing")
                entered_flash.set()
                kw["on_progress"](2048, 4096, "write 0x06000")
                release_flash.wait(timeout=3.0)
                flash_finished.set()
                kw["on_phase"]("done")
                return {"total_bytes": 4096, "written_sectors": 1, "skipped_sectors": 0, "finish_status": REBOOT_CONFIRMED}

            tui.smart_flash = fake_smart_flash
            tui.list_device_summaries = lambda probe=False: []
            tui.scan_dat_files = lambda root=ROOT: [fake_img]
            app_h4 = tui.EightBitDontApp()
            async with app_h4.run_test(size=(110, 42)) as pilot_h4:
                await pilot_h4.pause()
                await app_h4.workers.wait_for_complete()
                assert app_h4._begin_task()
                app_h4._run_flash(dummy_plan, True, False, True, None)
                for _ in range(40):
                    if entered_flash.is_set():
                        break
                    await pilot_h4.pause(0.02)
                assert entered_flash.is_set()
                await pilot_h4.press("q")
                await pilot_h4.pause()
                assert app_h4.is_running and app_h4._quit_pending.is_set()
                release_flash.set()
                for _ in range(50):
                    if not app_h4.is_running:
                        break
                    await pilot_h4.pause(0.02)
                assert flash_finished.is_set()
                assert not app_h4.is_running
        finally:
            tui.smart_flash = orig_smart
    finally:
        tui.list_device_summaries = orig_list
        tui.scan_dat_files = orig_scan
    print("[PASS] Textual TUI headless Pilot (pictograms, sliders, L4/R4 & PL/PR layout, flags, modals)")


def test_stage1_c1_h2_m1_l3():
    from core.flasher import REBOOT_CONFIRMED, build_flash_plan
    from r79_tool import decrypt_payload, encrypt_dat, fix_checksums, load_seed_table

    seed = load_seed_table()

    # Virtual clock helper
    class VClock:
        def __init__(self):
            self.t = 0.0
        def monotonic(self) -> float:
            return self.t
        def sleep(self, dt: float) -> None:
            self.t += max(dt, 0.01)

    orig_enum = dm.enumerate_devices
    orig_open = dm.open_transport
    orig_sleep = dm.time.sleep
    orig_mono = dm.time.monotonic
    orig_reboot = dm.reboot_to_bootloader

    try:
      with tempfile.TemporaryDirectory() as td_stock:
        stock_gp = _get_test_stock_dat(Path(td_stock))
        # C1: runtime SER1 -> 0x50 -> only OTHER / SER10 visible past 8s -> MUST NOT open/erase foreign BOOT
        for foreign_serial, foreign_path in (("OTHER", b"gp/bt-other"), ("SER10", b"gp/bt-SER1-trick")):
            clk = VClock()
            dm.time.monotonic = clk.monotonic
            dm.time.sleep = clk.sleep
            rt_ser1 = {"role": "runtime", "vendor_id": 0x2DC8, "product_id": 0x2066, "path": b"gp/rt-1", "serial_number": "SER1"}
            bt_foreign = {"role": "boot", "vendor_id": 0x2DC8, "product_id": 0x2065, "path": foreign_path, "serial_number": foreign_serial}
            stage = {"sent_50": False, "foreign_opens": 0}
            bl_foreign = MockBootloaderTransport(busy_polls=0)

            dm.enumerate_devices = lambda: [bt_foreign] if stage["sent_50"] else [rt_ser1]

            class FakeRt:
                out_rid = 0x81
                out_len = 64
                def close(self): pass

            def open_c1(dev, **kw):
                if dev["role"] == "runtime":
                    return FakeRt()
                stage["foreign_opens"] += 1
                return bl_foreign

            dm.open_transport = open_c1
            dm.reboot_to_bootloader = lambda tr: stage.__setitem__("sent_50", True)

            try:
                dm.smart_flash(stock_gp, auto_boot=True, wait_timeout_s=20.0, boot_wait_s=8.0)
                raise AssertionError(f"Expected TimeoutError when only {foreign_serial} is present")
            except TimeoutError:
                assert stage["foreign_opens"] == 0, f"Foreign {foreign_serial} was opened!"
                assert bl_foreign.erased_addrs == [] and not bl_foreign.finished

        # C1: order swap + late SER1 appearance within 8s -> ignores OTHER and flashes SER1 only
        clk = VClock()
        dm.time.monotonic = clk.monotonic
        dm.time.sleep = clk.sleep
        rt_ser1 = {"role": "runtime", "vendor_id": 0x2DC8, "product_id": 0x2066, "path": b"gp/rt-1", "serial_number": "SER1"}
        bt_other = {"role": "boot", "vendor_id": 0x2DC8, "product_id": 0x2065, "path": b"gp/bt-other", "serial_number": "OTHER"}
        bt_ser1 = {"role": "boot", "vendor_id": 0x2DC8, "product_id": 0x2065, "path": b"gp/bt-1", "serial_number": "SER1"}
        state = {"sent_50": False, "opened": []}
        bl_ser1 = MockBootloaderTransport(busy_polls=0)
        dm.enumerate_devices = lambda: (
            ([bt_other, bt_ser1] if clk.t >= 3.0 else [bt_other])
            if state["sent_50"] else [rt_ser1]
        )

        class FakeRt2:
            out_rid = 0x81
            out_len = 64
            def close(self): pass

        def open_late(dev, **kw):
            if dev["role"] == "runtime":
                return FakeRt2()
            state["opened"].append(dev["serial_number"])
            return bl_ser1

        dm.open_transport = open_late
        dm.reboot_to_bootloader = lambda tr: state.__setitem__("sent_50", True)
        st_late = dm.smart_flash(stock_gp, auto_boot=True, wait_timeout_s=20.0, boot_wait_s=8.0)
        assert state["opened"] == ["SER1"] and st_late["finish_status"] == REBOOT_CONFIRMED

        # C1: two new empty-serial bootloaders -> RuntimeError, 0 opens
        clk = VClock()
        dm.time.monotonic = clk.monotonic
        dm.time.sleep = clk.sleep
        bt_e1 = {"role": "boot", "vendor_id": 0x2DC8, "product_id": 0x2065, "path": b"gp/e1", "serial_number": ""}
        bt_e2 = {"role": "boot", "vendor_id": 0x2DC8, "product_id": 0x2065, "path": b"gp/e2", "serial_number": ""}
        state = {"sent_50": False, "boot_opens": 0}
        dm.enumerate_devices = lambda: [bt_e1, bt_e2] if state["sent_50"] else [rt_ser1]
        dm.open_transport = lambda dev, **kw: FakeRt2() if dev["role"] == "runtime" else (state.__setitem__("boot_opens", state["boot_opens"] + 1) or bl_ser1)
        dm.reboot_to_bootloader = lambda tr: state.__setitem__("sent_50", True)
        try:
            dm.smart_flash(stock_gp, auto_boot=True, wait_timeout_s=10.0, boot_wait_s=8.0)
            raise AssertionError("Expected RuntimeError on two new empty-serial bootloaders")
        except RuntimeError:
            assert state["boot_opens"] == 0

        # M1: persistent OSError on open_transport must hit wait_timeout_s
        clk = VClock()
        dm.time.monotonic = clk.monotonic
        dm.time.sleep = clk.sleep
        dm.enumerate_devices = lambda: [rt_ser1]
        dm.open_transport = lambda dev, **kw: (_ for _ in ()).throw(OSError("busy"))
        try:
            dm.smart_flash(stock_gp, auto_boot=True, wait_timeout_s=1.0)
            raise AssertionError("Expected TimeoutError on persistent open_transport OSError")
        except TimeoutError:
            assert clk.t <= 1.5

        # H2: file replaced before confirmation (expected_sha256) and during wait (FlashPlan pinned)
        with tempfile.TemporaryDirectory() as td:
            p_dat = Path(td) / "target.dat"
            bkp_dir = Path(td) / "backups"
            orig_bytes = stock_gp.read_bytes()
            p_dat.write_bytes(orig_bytes)
            plan = build_flash_plan(p_dat, seed=seed)

            # Mutate valid image on disk (swap to another valid copy by appending 0x00 padding)
            alt_bytes = orig_bytes + b"\x00" * 32
            p_dat.write_bytes(alt_bytes)
            try:
                build_flash_plan(p_dat, seed=seed, expected_sha256=plan.sha256)
                raise AssertionError("Expected SHA-256 mismatch when file changed before confirmation")
            except ValueError:
                pass

            # Flashing pinned plan even after disk file is replaced must write & back up original bytes
            clk = VClock()
            dm.time.monotonic = clk.monotonic
            dm.time.sleep = clk.sleep
            bt_only = {"role": "boot", "vendor_id": 0x2DC8, "product_id": 0x2065, "path": b"gp/bt-h2", "serial_number": "SER1"}
            bl_h2 = MockBootloaderTransport(busy_polls=0)
            dm.enumerate_devices = lambda: [bt_only]
            dm.open_transport = lambda dev, **kw: bl_h2
            st_h2 = dm.smart_flash(plan, backup_dir=bkp_dir)
            assert Path(st_h2["backup_path"]).read_bytes() == orig_bytes
            assert bl_h2.flash[0x6000 : 0x6000 + len(orig_bytes) - 28] == orig_bytes[28:]

        # L3 + H3: scan_dat_files rejects mismatched app PID in 0x6004
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            (tmp / "firmware").mkdir()
            shutil.copy2(ROOT / "r79_masks.json", tmp / "r79_masks.json")
            raw = stock_gp.read_bytes()
            dec = bytearray(decrypt_payload(raw[28:], seed))
            struct.pack_into("<H", dec, 4, 0x2069)
            bad_dat = encrypt_dat(raw[:28], fix_checksums(bytes(dec)), seed)
            (tmp / "firmware" / "bad_pid.dat").write_bytes(bad_dat)
            scanned = dm.scan_dat_files(tmp)
            assert len(scanned) == 1 and not scanned[0].valid
    finally:
        dm.enumerate_devices = orig_enum
        dm.open_transport = orig_open
        dm.time.sleep = orig_sleep
        dm.time.monotonic = orig_mono
        dm.reboot_to_bootloader = orig_reboot
    print("[PASS] Stage 1 guards (C1 foreign/SER10/late/empty, H2 pinned FlashPlan, M1 deadline, L3/H3)")


def test_stage3_m12_l1():
    # M12: cancel from first on_line with silent child process must return promptly without hanging
    ctrl = dm.BuildController()
    orig_cmds = dm.build_commands_for_preset
    try:
        dm.build_commands_for_preset = lambda k, **_: [("Silent", [sys.executable, "-c", "import time; time.sleep(30)"])]
        t0 = dm.time.monotonic()
        def cancel_on_first(line: str):
            ctrl.cancel()
        ok = dm.run_build_preset("test_ad", on_line=cancel_on_first, controller=ctrl)
        assert ok is False and (dm.time.monotonic() - t0) < 3.0
    finally:
        dm.build_commands_for_preset = orig_cmds

    # M12: exception in on_line during verify kills child before restoring patches/*.json
    with tempfile.TemporaryDirectory() as td:
        fake_blob = Path(td) / "blob.json"
        fake_blob.write_text('{"orig": true}', encoding="utf-8")
        orig_blobs = dm.BLOB_FILES
        orig_cmds = dm.build_commands_for_preset
        ctrl2 = dm.BuildController()
        try:
            dm.BLOB_FILES = (fake_blob,)
            script = (
                f"from pathlib import Path; import time; "
                f"Path({str(fake_blob)!r}).write_text('{{\"dirty\": true}}'); "
                f"print('LINE1', flush=True); time.sleep(10)"
            )
            dm.build_commands_for_preset = lambda k, **_: [("Step", [sys.executable, "-c", script])]
            def boom(line: str):
                if "LINE1" in line:
                    raise RuntimeError("on_line crash")
            try:
                dm.run_build_preset("verify", on_line=boom, controller=ctrl2)
                raise AssertionError("Expected RuntimeError from on_line")
            except RuntimeError:
                pass
            assert fake_blob.read_text(encoding="utf-8") == '{"orig": true}'
        finally:
            dm.BLOB_FILES = orig_blobs
            dm.build_commands_for_preset = orig_cmds

    # L1: probe timeout -> unconfirmed detail & probe_ok=False; next probe succeeds -> probe_ok=True
    orig_enum = dm.enumerate_devices
    orig_open = dm.open_transport
    try:
        dev = {"role": "runtime", "vendor_id": 0x2DC8, "product_id": 0x2066, "path": b"gp/l1", "serial_number": "S1"}
        dm.enumerate_devices = lambda: [dev]
        calls = {"n": 0}

        class L1Transport:
            in_rid = 0x02
            out_rid = 0x81
            in_len = 64
            out_len = 64
            def drain(self) -> None: pass
            def write(self, data: bytes) -> None: pass
            def read(self, timeout_ms: int = 100) -> bytes:
                if calls["n"] == 1:
                    return b""  # timeout
                return (bytes([0x02, 0x00, 0xA0]) + b"8B\x01\x02\x24\x01").ljust(64, b"\x00")
            def close(self) -> None: pass

        def open_l1(d, **kw):
            calls["n"] += 1
            return L1Transport()

        dm.open_transport = open_l1
        s1 = dm.list_device_summaries(probe=True)
        assert len(s1) == 1 and not s1[0].probe_ok and "unconfirmed" in s1[0].detail
        s2 = dm.list_device_summaries(probe=True)
        assert len(s2) == 1 and s2[0].probe_ok and "MultiV2" in s2[0].detail
    finally:
        dm.enumerate_devices = orig_enum
        dm.open_transport = orig_open
    print("[PASS] Stage 3 backend fixes (M12 early cancel + on_line crash restore, L1 honest probe status)")


def run_all():
    import os

    require_textual = "--require-textual" in sys.argv or os.environ.get("EIGHTBITDONT_STRICT") == "1"
    test_validate_dat_sections()
    test_scan_dat_files()
    test_matching_and_boot_picker()
    test_smart_flash_flows()
    test_stage1_c1_h2_m1_l3()
    test_stage3_m12_l1()
    test_build_presets_and_verify_restore()
    try:
        import textual  # noqa: F401
    except ImportError:
        if require_textual:
            raise RuntimeError("textual is not installed (--require-textual / EIGHTBITDONT_STRICT=1)")
        print("[SKIP] Textual TUI Pilot test (textual not installed in this Python; run via poetry run)")
    else:
        asyncio.run(_run_tui_pilot())
    print("\nALL DEVICE_MANAGER & TUI TESTS PASSED")


if __name__ == "__main__":
    run_all()
