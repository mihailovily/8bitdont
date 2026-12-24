# Changelog

All notable changes to **8bitdont** are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.0.0] — 2026-12-24

Initial public release of **8bitdont**, bringing open-source firmware patching, safe HID bootloader flashing, runtime configuration, and `r79` crypto tooling for the **8BitDo Ultimate 3C+** gamepad and its **2.4G USB adapter** (`v1.02 / r79`, WCH CH585).

### Added — Gamepad Firmware (`csrc/`, `patches/`)

- **MultiV2 firmware (`patch_xbox_ble.py -p v2`, 56 sectors / `0x38000` / `229 376 B`):**
  - Switchable BLE profiles: stock **DInput**, **Xbox Series X|S** (`045E:0B13`, FW Rev `5.23.6.0`, Model `1914`), and **Xbox Elite Series 2** (`045E:0B22`, FW Rev `5.23.6.0`, Model `1797`).
  - **16-bit TMR sticks** read directly from unsigned 16-bit RAM axes over BLE.
  - **10-bit triggers** preserving stock Hall-sensor linearization LUT and physical trigger-lock microswitches.
  - **Share button combo** (`View + Menu` → Consumer Record `0x00B2`) plus optional `Star` button Share mapping (`CFG_FLAG_SHARE_STAR`).
  - **Smart independent paddles (`P1–P4`):** exposes `R4`/`PR`/`L4`/`PL` independently to Steam Input and WGI; SRAM-resident `HOOK_PAD` (`v2_paddle_remap` + `.input_rodata`) suppresses the raw paddle bit whenever an onboard hardware remap slot is active, and `orig_btns` prevents remap chaining.
  - **Unified 5-mode 4-channel rumble engine** (`HOOK_RUMBLE`, `HOOK_RF_RMB`, `HOOK_RCURVE`, `HOOK_CMD58`): routes Xbox BLE `0x03`, DInput `0x05`, and 2.4G/USB XInput `00 08` through the stock 4-channel CH585 engine with modes `0` (`native 4ch`), `1` (`mirror max(L,R)`), `2` (`off`), `3` (`trigger on press`), and `4` (`proportional triggers` with softened `45..80%` kick), per-channel `rumble_gain` (`0..100%`), immediate motor stop on `RUMBLE_OFF`/zero-gain, and zero-delay loop coalescing.
  - **Unified stick deadzones & Y-axis inversion (`HOOK_RF14`):** applies `deadzone[0..3]` and exact-center `INV_LY`/`INV_RY` (`0x8000 -> 0x8000`) identically across BLE, 2.4G, and USB while bypassing factory test mode (`*s3 != 0`).
  - **Host-compatible BLE identity & descriptors:** `HOOK_MFG` (`"Microsoft"`, `s1 = maxLen` clamp), `HOOK_GATT` (`26` DInput / `18` Xbox attributes), `HOOK_RPTM` (Feature 48 `mode=0`), `0x0F:0x97` `75 04 95 01` Report Map fix (`0B22` `233 B` / `0B13` `202 B` in Flash `.tail_rodata`).
  - **Atomic A/B `PersistV2` (`0x0400`/`0x0500`)** with one-way legacy migration from page 0 bytes `32..67` (never erasing or modifying stock page 0 or factory calibration).
  - **Three isolated BLE bonding (SNV) pairs:** `DInput` (`0x7E00/0x7D00`), `0B13` (`0x7C00/0x7B00`), and `0B22` (`0x7A00/0x7900`) via `HOOK_SNV`, `HOOK_BOND`, `HOOK_BOND_ERASE`, and `HOOK_WIPE` (full 3-profile factory wipe).
  - **Disconnect & LED handling:** `HOOK_DISC` (`0x15` instant power-off, `0x13` resume ×4 then off, other reasons incl. `0x08` resume and reset `disc_streak`) + `HOOK_BLE_CONN`, `is_usb_conn()` detection when plugged into USB with the BT switch, BT-only white LED profile blink (`led_mode = 0`), force-off (`led_mode = 2`), and `restore_led_from_off()` covering USB, 2.4G (`*RAM_BOOT_MODE != 1`), and BT modes.
  - **Bluetooth profile hotkeys:** `Menu + LB + RB + A/B/X` (`1.5 s` hold) with gain-scaled tactile rumble, release-before-reboot guard (`0xFE`), and deferred TMOS soft reset (`0x2000`).
  - **Runtime USB / 2.4G vendor commands (`0xA0..0xA4`, `0xAE`):** live `ConfigV1` read/write/reset, soft reboot, and bounded memory/DataFlash reads (with `persist_io_err` disk resync on `0xA1`).
  - **Memory footprint:** `TAIL 6770/19920 B (33.99%, 13 150 B free)`, `RAM_STATE 84/484 B (17.36%)` (`V2State 76 B` incl. `persist_io_err @ 72` + `.input_rodata 8 B`), `RAM_HELPER 88/120 B`, `INPUT_SLOT 8/10 B`.
- **Stock-size fixed v1 profiles (`0b13`, `0b22`):** `209 920 B` single-profile Xbox BLE builds with 18-attr GATT and `0x0F:0x97` fixes.
- **Stock-size `0xAE` service dumper (`dumper`):** `209 920 B` minimal image (BLE untouched) for bootloader and DataFlash extraction.

### Added — 2.4G Adapter Firmware (`csrc/`, `patches/`)

- **Adapter v2.1 (`patch_adapter.py -p v2`, 48 sectors / `0x30000` / `196 608 B`):**
  - **Mode 0 — Stock XInput (`2DC8:2069`, 1000 Hz):** full stock compatibility and 2-channel rumble.
  - **Mode 1 — Legacy USB HID (`045E:0B22`):** 233 B Report Map with `0x0F:0x97` fix, `if1` `0xFFA0`, independent `P1–P4`, and 4-channel rumble clamped `<= 9 B` over RF ch `2`.
  - **Mode 2 — Native single-interface Xbox Elite Series 2 GIP (`045E:0B00`, `bcdDevice=0x0408`, FW `4.8`):** `FF/47/D0` + `XGIP10`, fragmented `198 B` `0x04` metadata with PC USB Security Opt-Out GUID, `38 B` extended `0x20` input report with independent `P1–P4` paddles, 4-channel `0x09` vibration (restricted to `GIP_ST_ACTIVE`), `active_tail` (`200 ms`), selectable `bInterval` (`500 / 250 / 125 Hz` via `AdConfigV1.flags` bits `2..3` and `ad-rate`), stop-rumble on Sleep/Off/`IDLE`/`cfg_epoch` transitions, `gip_sync_epoch()` inside `ad_ep2_out()`, and `IDLE 207D` bootloop guard (`*RAM_USB_MODE != 3`).
  - **Atomic A/B `AdPersistV2` (`0x0400`/`0x0500`)** with legacy migration from page 0 bytes `32..39`, `persist_io_err` disk resync on `0xA1`, and `HOOK_VAL` (`8 B`) preserving EP3 IN replies.
  - **Wireless mode-switch hotkey:** `Menu + LB + RB + A/B/X` (`0.8 s` hold, exact mask `0x4623FFFF`) with tactile pulse, release wait, and reboot latch (`hotkey_state = 4`).
  - **Local vendor commands (`0xA0..0xA4`, `0xAE`)** and `GIP->rx_log[8]` diagnostics (`0x2000E028`).
  - **Memory footprint:** `TAIL 6428/19964 B (32.20%, 13 536 B free)`, `RAM_STATE 16/16 B @ 0x20008140` (`AdState` incl. `persist_io_err`), `GipState 124 B (<= 128 B) @ 0x2000E000..0x2000E07C`.
- **Stock-size adapter `0xAE` dumper (`dumper`):** `176 640 B` minimal image (radio/USB untouched).

### Added — Host Libraries, Patchers & CLI

- **`core/flasher.py`:** cross-platform HID bootloader client with immutable `FlashPlan` and SHA-256 pinning, decrypted application header `VID:PID` checks (`0x6004/0x6006/0x6008`), strict `BootBinding` serial matching, `DAT_TO_BOOT_PID` cross-flash protection (`0x2066 -> 0x2065`, `0x2069 -> 0x2068`), pre-erase HID report length checks (`MIN_BOOT_OUT_LEN` / `MIN_BOOT_IN_LEN`), unified monotonic deadlines, `REBOOT_CONFIRMED` / `REBOOT_DISCONNECTED` status reporting, isolated progress callbacks, non-blocking `HidApiTransport.drain()`, safe erase bounds `[0x6000, 0x70000)`, incremental CRC-verified writes, and tracing.
- **`core/config_proto.py`:** `ConfigV1` / `AdConfigV1` codec, strict validation, JSON import/export, USB / `--via-24g` wireless tunnel / `--adapter` local client, `ad-mode` & `ad-rate` (`500/250/125 Hz`), and cancellable `0xAE` memory/DataFlash dumps (`cancel_event`).
- **`core/device_manager.py`:** shared frontend backend with cached `scan_dat_files()`, pre-boot `validate_dat_sections()`, `HID_LOCK`, `smart_flash()` (deferred `.dat` backup, `2DC8:207D`/BOOT waiting, `OSError` retry), timestamped dump paths, and process-tree-safe `BuildController` with blob snapshot restoration on cancel.
- **`core/i18n.py` & `core/locales/{en,ru}.json`:** English default UI with Russian localization (`--lang`, `EIGHTBITDONT_LANG`).
- **`patch_xbox_ble.py`, `patch_adapter.py`, `r79_tool.py`, `r79_masks.json`:** signature-verified firmware patchers with atomic `publish_verified_pair()` rollback, `-o/--output-dir` isolation, metadata checks, encrypted round-trip verification, and standalone `r79` decrypt/encrypt/checksum utility.
- **Standalone wheel packaging (`pyproject.toml`, `GPL-3.0-or-later`):** bundles `patch_xbox_ble.py`, `patch_adapter.py`, `patches/*.json`, `r79_masks.json`, and `core/locales/*.json`; exposes `8bitdont`, `8bitdont-flash`, `8bitdont-cfg`, `8bitdont-patch-gp`, and `8bitdont-patch-ad`.

### Added — User Interfaces

- **Textual TUI (`tui.py` / `8bitdont`):** 6-tab terminal interface (`Flash`, `Adapter`, `Gamepad`, `Service`, `Build`, `Help`) with `F1–F6`/`1–6` tab switching, `F7` refresh, `F9` event log, sliders, physical `L4/R4`/`PL/PR` layout + combo modals, live CRC/flags/reboot indicators, JSON/Hex config preview, target-aware Service dump buttons, cancellable `0xAE` dumps, per-target gamepad sync tracking, adapter stale-form guards, and deferred quit during critical flash writes.
- **Legacy WebHID helper (`legacy/flash.html`):** frozen/deprecated single-file browser helper (replaced by `8bitdont` TUI) with `ad-rate` `flags` preservation fix in `writeAdapterMode()`.

### Added — Tooling & Documentation

- **`tools/`:** `inspect_adapter.py`, `inspect_boot.py`, `make_elf.py`, `make_elf_ad.py`, `diag_ad_all.py`, English `xinput_stress.py` (`--slot`, `--wgi-index`, `XInputGetState`/`XInputSetState` error counts, disconnect abort, multi-device ambiguity warnings), and `tools/archive/` (23 completed one-off RE/diagnostic scripts).
- **Documentation:** [README.md](README.md), [CONTRIBUTING.md](CONTRIBUTING.md), [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/PROTOCOL.md](docs/PROTOCOL.md), [docs/TESTING.md](docs/TESTING.md), [docs/ROADMAP.md](docs/ROADMAP.md), and [docs/TOOLS.md](docs/TOOLS.md).

### Security & Reliability Highlights

- Prevented SNV bond loss when `persist_save()` fails in `v2_bond_post_pair()`, fixed first-pair `BD_ADDR` persistence and double-rotation on `0x87654321`, and ensured `HOOK_WIPE` erases all 3 profile SNV pairs.
- Prevented redundant DataFlash erase/write on profile/mode hotkeys when target already matches persisted config.
- Guarded `0xAE` reads against 32-bit `addr + n` wraparound and `0x8000` DataFlash bounds, aligned DataFlash scratch reads, and drained stale HID IN reports before `0xA0..0xAE`/`0xA4` exchanges.
- Prevented `parse_elf()` from mutating global `ALLOWED_SECTIONS` via explicit `allowed_sections` parameter.
- Guarded against Windows `Wdf01000.sys` BSOD by retiring the composite `2DC8:206A` GIP prototype in favor of root single-interface `045E:0B00`.

### Verification & Hardware Status

- **Automated verification:** `poetry run python verify.py -q --check-blobs --strict` passes **all 20 steps** across 8 suites (`test_patch_sim.py`, `test_v2_sim.py`, `test_flasher.py`, `test_config_proto.py`, `test_device_manager.py`, `test_release_checks.py`, `test_adapter_sim.py`, and legacy `test_flash_html.mjs`), including byte-for-byte source-to-blob parity for all 5 precompiled blobs, headless Textual Pilot checks, and `en`/`ru` locale key/`{placeholder}` parity.
- **Hardware-verified on Windows 11 & iOS (`0B13`):** gamepad stock recovery, `0xAE` bootloader/DataFlash dumps, 56-sector MultiV2 flash acceptance (`APP_FLASH_END = 0x70000`), `IG_00` (`Status: OK / Prob: 0`), `XInput slot: 0`, 4-ch `hidapi` & Web Gamepad API `trigger-rumble`, iOS `0B13` pairing without warnings, isolated multi-host switching, USB/2.4G `0xA4` reboot, unaligned `0xAE` tail read (`0x7FFD`), adapter stock recovery & dumps, 48-sector Adapter v2.1 flash acceptance, Mode 0 `1000 Hz`, Mode 2 `045E:0B00` GIP (`P1–P4`, 4-ch `0x09` rumble, `500/250/125 Hz`), and wireless mode hotkey.

### Known Limitations

- **Linux & macOS:** expected to work via standard HID/SDL drivers, but remain untested on physical hardware.
- **2.4G adapter bootloader:** no hardware BOOT button exists; in Mode 2 (`045E:0B00`), power off the gamepad to expose `0xFFA0` on IDLE `2DC8:207D`, then enter BOOT (`2DC8:2068`) via software `cmd 0x50` / `--auto-boot`.
- **`legacy/flash.html`:** frozen/deprecated; DOM event handler mocks are not planned.
- **Planned for `v1.1+`:** Adapter v2.2 (EP0 HID class hooks, DualSense Mode 3 `054C:0CE6`/`0DF2`, clean DInput Mode 1 `2DC8:206B` + optional PID `0x0F`), GIP FW `5.13+` evaluation, stock onboard remap/Turbo RE, wireless BLE config, macros, and live DInput battery — see [docs/ROADMAP.md](docs/ROADMAP.md).
