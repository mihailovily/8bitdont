# Changelog

All resolved bugs, firmware fixes, host/patcher hardening, UI updates, and test additions moved out of [docs/AUDIT_NOTES.md](docs/AUDIT_NOTES.md) are recorded here. Pending items, hardware checks, and intentional boundaries remain in [docs/AUDIT_NOTES.md](docs/AUDIT_NOTES.md).

## Unified `HOOK_RF14` & 5-Mode Rumble Engine (MultiV2)

- **Unified `deadzone` + `INV_LY`/`INV_RY` for 2.4G and USB (`HOOK_RF14 @ 0x200047AC`):** intercepts the packed 14-byte `rf14` frame at `sp + 44` right before `stock_tx_queue_full` (`0x00010BE8`) and before 2.4G/USB `memcmp` deduplication. Skips transformation when factory test mode `*s3` (`0x20009A6C`) is nonzero and leaves `0x20009AFC`/`0x20009AF8` and `s1` untouched so BLE never double-transforms.
- **5-mode rumble (`rumble_mode` `0..4`) via unified 4-channel engine (`csrc/config_v1.h`, `csrc/hooks_v2.S`, `csrc/xbox_ble_v2.c`, `core/config_proto.py`, `flash.html`):** replaced `RUMBLE_MERGE_GRIP` with `RUMBLE_MIRROR_TRIG = 1` (mirrors `max(L,R)` to both triggers when `LT=RT=0`, shared with modes `3/4`), added `RUMBLE_TRIG_ON_PRESS = 3` and `RUMBLE_TRIG_PROPORTIONAL = 4`, routed `00 08` XInput frames through `ble_rumble_handler()` / `stock_set_rumble_4ch()` (bypassing stock `NV ID 31` / `0x200097D8`, `dur_ms = 10000`), and redirected `HOOK_RCURVE @ 0x0001514E` to `v2_rumble_curve_hook()` using `V2State.rumble_mirrored` at offset `71` (0 B extra SRAM).
- **Footprint:** `TAIL 6538/19920 B (32.82%)` (`0x0003922C..0x0003ABB6`, `13 382 B` free), `RAM_STATE 80/484 B (16.53%)`, `HOOK_RF14 8/8 B (100%)`, `HOOK_CMD58 4/4 B (100%)`.
- **Follow-up fixes:** `HOOK_CMD58 @ 0x00014674` clears `g_v2.rumble_mirrored` before factory test `cmd 0x58` calls `stock_set_rumble_4ch()`; mode `4` (`RUMBLE_TRIG_PROPORTIONAL`) softens the 60 ms trigger kick (`45 + (strength * 35) / 100`, `45..80%` instead of fixed `80%`); `is_usb_conn()` (`[0x20009B28] == 3 || [0x20009B1C] == 3`) guards `v2_hidemu_name_hook()`, `v2_on_tmos_2000()` (`preset 1`), `v2_hotkey_tick()`, and `0xA2`/`0xA3` `LED_OFF` recovery when wired USB is active with the BT switch.
- **Tests:** expanded `tests/test_v2_sim.py` (5-mode matrix across `0x03`/`0x05`/`00 08`, live `3->0` mute, and `HOOK_RF14`), `tests/test_config_proto.py`, and `tests/test_flash_html.mjs`.

## Stage 5 Adapter Findings & Flasher Guard

- **Adapter BOOT PID confirmed on hardware (`2DC8:2068`, `8BitDo 81HLR Boot`):** distinct from the gamepad bootloader (`2DC8:2065`), preventing cross-flashing. `cmd 0x50` enters BOOT directly from `2DC8:207D`.
- **`core/flasher.py` & `tests/test_flasher.py`:** expanded `BOOT_PIDS` to `(0x2065, 0x2068)`, added `DAT_TO_BOOT_PID = {0x2066: 0x2065, 0x2069: 0x2068}`, and added `boot_pids` filtering to `wait_for_bootloader()`, `cmd == "boot"`, and `cmd == "flash"`.
- **Static confirmations on adapter firmware (`Ultimate_3C_Plus_Adapter_r79_V1.02.dat`):**
  - `event 4` (`0x105E2`) is a full soft reboot (disables USB, clears EP flags, waits 10 ms, jumps to `SYS_ResetExecute` @ `0x20000830`), confirming `cmd 0xA4` fully reboots Adapter v2 and runs `ad_boot_init()`.
  - `rf14` stick axes are unsigned 16-bit Y-down centered at `0x8000` (`0x20003CAA` converts them to signed `int16_t` for XInput and inverts Y when `a1 == 1`), confirming direct `ad_copy` in `ad_build_0b22_report()`.
  - `IDLE` (`2DC8:207D`) uses a separate EP0 handler (`0x20003142`), keeping the dongle accessible when the gamepad is off while `HOOK_EP0` (`0x20002AE2`) runs only in active mode.

## Stage 4 Hardware Confirmations & Final Cleanups (post-`786f5c9`)

- **Windows `Problem : 10` (`0xC0110004`) resolved on hardware:** after flashing the 56-sector build (`0x0F:0x97` `75 04 95 01` + `HOOK_GATT` 18 attrs + `HOOK_RPTM` `mode=0`), `HID\...&IG_00` starts cleanly with `Status: OK / Prob: 0 / 0x00000000`, `XInput slot: 0`, and 4-channel `hidapi` verified.
- **iOS `0B13` & isolated multi-host switching confirmed on hardware:** iPhone pairs with `0B13` without firmware-update warnings (`"Microsoft"` / `"5.23.6.0"` / `"1914"` / `0x0523`), and isolated SNV switching (`Windows 0B22 ↔ iPhone 0B13 ↔ DInput`) keeps bonds intact.
- **2.4G wireless tunnel `0xA4` reboot & unaligned `0xAE` tail read confirmed on hardware:** `read_memory(0x7FFD, 3, kind=1)` returned `ffffff` cleanly (confirming `0xAE` DataFlash alignment at the `0x8000` boundary on CH585 silicon; `0x8000` is 4-byte aligned so `(addr + n + 3) & ~3 <= 0x8000` always holds), and `cli.reboot()` (`0xA4`, `80` ticks / `50 ms`) completed cleanly over the 2.4G RF tunnel (`2.4G reboot OK`).
- **CH585 bootloader `OP_FINISH` ACK, `r79` parity (through at least 63 sectors), & hotkey hold-rate (`120` ticks) confirmed on hardware.**
- **`patch_xbox_ble.py`:** expanded `Hook USB (0x0E590)` signature verification from 4 B to all 18 B (`13077007e397e7fc0146814513057007f9a8`) in both `_apply_v2_blob()` and `dumper`.
- **`flash.html`:** removed `state.led_mode !== baselineCfg.led_mode` from `needsReboot` in `syncUI()` (leaving only `ble_profile` and `flags & 8`), since toggling `LED_OFF` (`2`) now applies immediately via `0xA2`/`0xA3`.
- **Closed false positives / non-bugs removed from `AUDIT_NOTES.md`:**
  - `patch_adapter.py` hook signatures: all 6 `Adapter v2` slots (`0x02660` 8/8 B, `0x02AE6` 20/20 B, `0x0348E` 18/18 B, `0x038A0` 8/8 B, `0x03BC6` 20/20 B, `0x03CDE` 10/10 B) are already verified byte-for-byte.
  - `flash.html` `150 ms` wait after `0x50`: confirmed against stock disassembly (`0x1451E..0x1453C`) that `cmd 0x50` posts TMOS `0x4000` and never sends a HID reply.
  - `core/flasher.py` `parse_hid_report_caps` nested collections: per USB HID 1.11, `Usage Page` (`0x04`) is a Global item saved/restored by `Push`/`Pop` (`0xA4`/`0xB4`), not scoped to `Collection`/`End Collection`.
  - `core/flasher.py` Linux `hidraw` `045E:0B22`: wired genuine Xbox Elite Series 2 uses `045E:0B00` (GIP); `045E:0B22` is Bluetooth-only (`bus_type == 2`), already filtered by `enumerate_devices()`.

---

## Stage 4 Audit Fixes (56-sector MultiV2, post-`786f5c9`)

Verified build footprint (`python verify.py -q --check-blobs`, `ALL 18 STEPS PASSED`):

- MultiV2 (`0x38000` / `229 376 B`, 56 sectors): `TAIL 5772/19920 B (28.98%)`, `RAM_STATE 80/484 B (16.53%)`, `RAM_HELPER 88/120 B (73.33%)`, `INPUT_SLOT 8/10 B (80.00%)`, `HOOK_WIPE 4/4 B`.
- Adapter v2 (`0x2B200` / `176 640 B`): `DEAD_BLE1 1816/2590 B`, `DEAD_BLE2 530/566 B`, `RAM_STATE 12/16 B`.

### Firmware (`csrc/`)

- **High — `v2_bond_post_pair()` SNV data-loss guard (`csrc/xbox_ble_v2.c`):** in non-`SAME_BDADDR` mode, now checks the return value of `persist_save(&tmp)` and skips `v2_erase_inactive_snv()` on failure so the previous working SNV bond page is not destroyed if saving the new `bd_addr[prof]` fails.
- **Medium — `HOOK_WIPE @ 0x00013692` (`csrc/link_v2.ld`, `csrc/hooks_v2.S`, `csrc/xbox_ble_v2.c`, `csrc/build_v2.py`):** added `v2_factory_wipe_hook()` wrapping `stock_factory_wipe()` (`0x00014C3E`, triggered by `*(uint32_t *)0x20017F84 == 0x9ABCDEF0`) so `0B13` (`0x7C00/0x7B00`) and `0B22` (`0x7A00/0x7900`) SNV bond pairs are erased alongside stock `0x0D00` and DInput `0x7E00/0x7D00`.
- **Medium — `v2_boot_init()` first-pair `BD_ADDR` & double-rotation fix (`csrc/xbox_ble_v2.c`):** removed the RAM pre-write into uninitialized `g_v2.persist.bd_addr[prof]` (which previously caused `diff == 0` in `v2_bond_post_pair()`, preventing the first bond's MAC from persisting) and moved the `+1` rotation for `RAM_PAIR_MAGIC == 0x87654321` inside `if (bd_addr_is_valid(...))` to prevent double-rotation on uninitialized slots.
- **Medium — `v2_rf_rumble_hook()` XInput 2.4G mute & gain (`csrc/xbox_ble_v2.c`):** frames matching `buf[0] == 0x00 && buf[1] == 0x08 && len >= 5` now honor `RUMBLE_OFF` (`stock_stop_rumble()` and exit via `0x00014DCE`) and scale `buf[3]`/`buf[4]` by `rumble_gain[0..1]` before jumping to `stock_rf_rumble_xinput` (`0x00014D76`).
- **Low — Immediate rumble stop and `LED_OFF` recovery on `0xA2`/`0xA3` (`csrc/xbox_ble_v2.c`):** `0xA2` calls `stock_stop_rumble()` immediately when setting `RUMBLE_OFF` or all-zero `rumble_gain`; both `0xA2` and `0xA3` restore `stock_led_preset(1, ble_connected ? 1 : (stock_is_pairing() ? 16 : 4))` in BT mode when leaving `LED_OFF`.
- **Low — `v2_hotkey_tick()` gain-scaled tactile pulse (`csrc/xbox_ble_v2.c`):** scales the profile-switch rumble pulse `(60, 60, 0, 0, 80, 0, 0)` by `rumble_gain[0..1]` and skips calling `stock_set_rumble_4ch()` when both grip gains are `0`.
- **Low — `v2_disc_hook()` streak reset (`csrc/hooks_v2.S`):** resets `disc_streak` to `0` on all disconnect reasons other than `HCI 0x13` and `HCI 0x15` (so unrelated timeouts such as `HCI 0x08` break a prior `0x13` streak).
- **SRAM self-containment for `v2_paddle_remap()` (`csrc/xbox_ble_v2.c`):** moved `pad_src[4]` and `pad_slot[4]` from Flash `.tail_rodata` to SRAM `.input_rodata` so `.ram_helper` has no cross-region Flash read dependency.

### Host Tools, Patchers & Build Scripts

- **`core/flasher.py`:** added end-bounds check for `0xFE` long items in `parse_hid_report_caps()`; removed unconditional `0.2 s` sleep in `query_info()` (reads with `200 ms` timeout and sleeps `0.05 s` only before retries); wrapped `main()` in a top-level `try/except` with exit code `1`.
- **`patch_xbox_ble.py`:** added `HOOK_WIPE` signature check (`0x0D692: ef10c05a`), `target`/`format` metadata validation in `load_profiles()`, `load_v2_blob()`, and `load_dumper_blob()`, filtering of adapter `.dat` files in `select_dat_file()`, and updated the MultiV2 summary log to list `PersistV2 A/B`, isolated SNV, and all hooks.
- **`patch_adapter.py`:** added `target`/`format` metadata validation in `load_ad_dumper_blob()` (`format=3` for `dumper`, `format=2` for `v2`).
- **`csrc/build.py`:** added `e_machine == 243` (`EM_RISCV`) check in `parse_elf()`.

### Browser WebHID Client (`flash.html`)

- Added reboot-pending indicator for Adapter v2 (`• нужен ребут (0xA4)` + `btn-amber` on `btn-hid-reboot`) when saved `usb_mode` differs from `active_profile`.
- Guarded `runHidAction` error toasts with `hidState.dev && hidState.dev.opened` so mid-dump disconnects do not overwrite the disconnect toast.
- Updated `detectHidReports()` to throw explicit errors when `col.inputReports` or `col.outputReports` is empty instead of silently falling back to `63 B`.
- Updated `led_mode` label/copy (`Частично на лету`), `tab-memory` DataFlash description (`PersistV2` A/B + isolated SNV pairs), `Gate C` card (`56 секторов` / `229 376 Б`), and `CLI_GROUPS` (`ad_v2`, `patch_adapter.py`, `core.config_proto --adapter ...`).

### Tests (`tests/`)

- **`tests/test_v2_sim.py`:** added mocks for `0x00014C3E` (`stock_factory_wipe`), `0x0001517E` (`stop_rumble`), `0x000103D6` (`led_preset`), and `0x00012A00` (`is_pairing`), plus regression checks for `v2_bond_post_pair` failure handling, `HOOK_WIPE`, `v2_boot_init` first-pair `BD_ADDR` & no double-rotation, `v2_rf_rumble_hook` XInput 2.4G gain/`RUMBLE_OFF`, `0xA2`/`0xA3` instant stop & LED recovery, `v2_hotkey_tick` gain scaling, and `v2_disc_hook` `0x08` streak reset.
- **`tests/test_adapter_sim.py`:** split `0xA2` rejection into separate valid-CRC/bad-flags (`flags=2`) and bad-CRC/valid-flags (`flags=1`) tests using `crc16_modbus`.
- **`tests/test_config_proto.py`:** added `cli_24g.reboot()` check (`0xA4` over the `route=0x80` 2.4G tunnel).
- **`tests/test_patch_sim.py`:** added `0xFE` long-item, `Push`/`Pop` (`0xA4`/`0xB4`), and bounds checking to `parse_hid_report_map()`.

### Static Confirmations (No Code Change Needed)

- `stock_rf_enqueue` (`0x20000D44` on Adapter v2) confirmed to have a `71 B` slot stride with a `7 B` header (`64 B` max payload), so the `9 B` `[0x03, ...]` rumble frame fits cleanly.
- `0x10896` (hardcoded `0x7E00/0x7D00` check) confirmed dead/bypassed by `HOOK_SNV @ 0x10954 -> 0x109AA` (called only from `0x10966`).
- `v2_tmos_hook` passing `mv a0, s0` to `v2_on_tmos_2000` confirmed safe (`0x13A9A: c.mv s0, a1`).
- `bd_addr_is_valid()` OUI `E4:17:D8` confirmed to match `stock_load_bd_addr` (`0x13864..0x13904`).
- `HOOK_SNV` skipping `0x10958` (`addi s0, gp, -1945`) confirmed safe (`s0` unused between `0x109AA` and `0x10A1C`).
- `df_read_aligned` / `ad_df_read_aligned` / `dumper_0xae.c` buffer and `0x8000` boundary math confirmed safe; `xbox_adv_data`, `xbox_scan_rsp`, `usb_cfg_0b22`, and all 5 HID report maps pass length, balance, bit-sum, and `0x0F:0x97` checks.

---

## Stage 4 Initial 56-Sector Update (commits `7d6206d` / `39df12c` / `ad6c937` / `3f7753c`)

- **Atomic A/B `PersistV2` (`0x400`/`0x500`):** replaced MultiV2 page-0 read-modify-write; stock DataFlash page 0 is no longer erased or modified by MultiV2 (legacy `p0[32..67]` migrates automatically when both slots are empty).
- **56-sector expansion (`0x38000` / `229 376 B`):** raised `APP_FLASH_END` to `0x70000` in `core/flasher.py` after dumping the real bootloader; moved `0B13`/`0B22` Report Maps directly into Flash `.tail_rodata`.
- **Isolated per-profile SNV bond pairs:** added `HOOK_SNV @ 0x00010954`, `HOOK_BOND @ 0x000129CC`, and `HOOK_BOND_ERASE @ 0x00013956` isolating `DInput` (`0x7E00/7D00`), `0B13` (`0x7C00/7B00`), and `0B22` (`0x7A00/7900`).
- **Windows `Problem : 10` (`0xC0110004`) fixes (awaiting live HW check):** changed `0x0F:0x97` from `75 01 95 04` (`ButtonCaps`) to `75 04 95 01` (`ValueCaps`) plus padding in `v1`/`MultiV2`/`Adapter v2`, and added `HOOK_GATT @ 0x00012B34` / `HOOK_RPTM @ 0x00012B98` (18 attrs, Feature 48 `mode=0`; also patched directly in v1).
- **DIS `0x2A29` Manufacturer Name:** added `HOOK_MFG @ 0x000120A2` serving `"Microsoft"` (9 B, clamped by `s1 = maxLen`).
- **BT-only white LED profile blink & `HOOK_BLE_CONN`:** added `HOOK_BLE_CONN @ 0x00012982` tracking `ble_connected` and cancelling `tmos_action = 1`, blinking `active_profile + 1` times in BT mode (`*RAM_BOOT_MODE == 1`) when `led_mode == 0`.
- **Hotkey tactile rumble & release-before-reboot:** added short tactile pulse (`60, 60, 0, 0, 80, 0, 0` unless `RUMBLE_OFF`) and `0xFE` wait-for-release before scheduling TMOS `0x2000` (`tmos_action = 2`).
- **Bug & safety fixes:** fixed in-place paddle remap chaining using `orig_btns` (`xbox_ble.c`, `xbox_ble_v2.c`), `0xAE` bounds and 32-bit wraparound checks (`xbox_ble_v2.c`, `adapter_v2.c`, `dumper_0xae.c`), 1-LSB Y-axis inversion center offset (`0x8000 -> 0x8000`), missing `len < 6` guard in v1 `ble_rumble_handler`, and moved `--backup-dir` before `--auto-boot` in `core/flasher.py`.
- **Pre-Stage-4 host/tool/patcher fixes (`dbf9a41` and earlier):** fixed `parse_hid_report_caps()` (`Push`/`Pop`, `0xFFA0` priority, `rid == 0` `+1`, descriptor error handling), `enumerate_devices()` (`ifnum` and BLE `bus_type == 2` filters), `wait_for_bootloader()` empty-serial handling, `core/config_proto.py` (`--adapter reset`, `0xA4` ACK, monotonic `_exchange()`, `read_memory()` retries, `is_dumper`/`is_adapter_v2` guards, `ad-mode` `SHARE_STAR` preservation), `patch_xbox_ble.py`/`patch_adapter.py`/`r79_tool.py` header, checksum, overlap, and round-trip cleanup checks, `flash.html` (`hidReboot()` ACK, `hidReadMemory()` retries, `isLocalAdapter` wording, `0x02`/`0x81` report-ID preference), and helper scripts in `tools/`.
