# 8bitdont — Architecture

This document describes the `v1.0.0` architecture, memory layout, data flow, safety invariants, accepted architectural boundaries, and verification status for the 8bitdont project.

See [PROTOCOL.md](PROTOCOL.md) for wire formats, [TESTING.md](TESTING.md) for verification procedures, [ROADMAP.md](ROADMAP.md) for planned `v1.1+` work, [TOOLS.md](TOOLS.md) for helper scripts under `tools/`, [CHANGELOG.md](../CHANGELOG.md) for release history and resolved fixes, and [CONTRIBUTING.md](../CONTRIBUTING.md) for contributor guidelines.

## 1. Goal and target

The project aims to provide an open ecosystem for the **8BitDo Ultimate 3C+**:

- stock DInput, Xbox Series `045E:0B13`, and Xbox Elite Series 2 `045E:0B22` BLE profiles;
- 16-bit TMR stick axes, 10-bit triggers, independent paddles, and four-channel vibration;
- persistent runtime configuration without rebuilding the firmware;
- a cross-platform Python core, CLI tools, and eventually a PySide6 GUI;
- a separate investigation of the 2.4G adapter.

Target hardware and stock image:

| Item | Current value |
| --- | --- |
| MCU | WCH CH585 |
| CPU | QingKe RISC-V, RV32IMAC plus Zba/Zbb/Zbs and WCH XW extensions |
| Stock firmware | `Ultimate_3C_Plus_r79_V1.02.dat` |
| Version / revision | v1.02 / r79 |
| Runtime USB VID:PID | `2DC8:2066` |
| Gamepad bootloader USB VID:PID | `2DC8:2065` |
| Adapter bootloader USB VID:PID | `2DC8:2068` (`8BitDo 81HLR Boot`) |
| Application flash base | `0x00006000` |
| Stock decrypted payload | `209920` bytes (`0x33400`) |
| Stock `.dat` size | `209948` bytes: 28-byte header plus payload |
| MultiV2 decrypted payload | `229376` bytes (`0x38000`, 56 sectors) |
| MultiV2 `.dat` size | `229404` bytes |

The physical gamepad completed **Gates A–C** including the **56-sector (`0x38000`) MultiV2** build: stock recovery, `dumper`/`bootloader_stock.bin`/`dataflash_stock.bin` dumps, real bootloader acceptance (permits up to `0x00070000`, 106 sectors / 424 KB; `r79` parity verified through at least 63 sectors), Windows `HID\...&IG_00` (`Status: OK / Prob: 0 / 0x00000000`, `XInput slot: 0`, 4-ch `hidapi`), iOS `0B13` without warnings, isolated `Windows 0B22 ↔ iPhone 0B13 ↔ DInput` switching, unaligned `0xAE` DataFlash tail read (`0x7FFD`, `3 B`), `0xA4` reboot over the 2.4G RF tunnel, `OP_FINISH` ACK, and hotkey hold-rate calibration. The 2.4G adapter also completed **Gates A–B**, 48-sector flash acceptance, Mode 0 (`2DC8:2069`, 1000 Hz), and Mode 2 (`045E:0B00` Elite 2 GIP, `P1–P4`, 4-ch `0x09` rumble, `500/250/125 Hz` via `ad-rate`). Linux/macOS compatibility is expected by HID/SDL standards, but remains untested on physical hardware. Planned `v1.1+` work is tracked in [ROADMAP.md](ROADMAP.md).

## 2. Repository map

| Path | Responsibility |
| --- | --- |
| `r79_tool.py` | r79 decryption/encryption, payload-length validation, and additive checksums |
| `patch_xbox_ble.py` | Stock identification, signature checks, patch application, output generation, and round-trip verification |
| `patch_adapter.py` | Stock-size `0xAE` dumper and switchable Adapter v2.1 (`2DC8:2069` XInput / `045E:0B22` HID / `045E:0B00` Elite 2 GIP) patcher for the 2.4G adapter (`Ultimate_3C_Plus_Adapter_r79_V1.02.dat`) |
| `verify.py` | End-to-end build, `--check-blobs` source-to-blob parity check (5 blobs, 20 steps), patching, and test runner (`--strict` fails on mandatory skips) |
| `legacy/flash.html` | Deprecated/legacy single-file browser WebHID helper (replaced by `8bitdont` TUI; frozen) |
| `csrc/` | Freestanding C and RISC-V assembly hooks, linker scripts, and blob builders (`v1`, `v2`, `dumper`, `ad_dumper`, `ad_v2`) |
| `patches/` | Precompiled `v1`, `MultiV2`, `dumper`, `ad_dumper`, and `ad_v2` sections consumed by the patchers (bundled in wheel) |
| `core/flasher.py` | HID bootloader transport (`HidApiTransport.drain()`), immutable `FlashPlan` with SHA-256 pinning, `BootBinding` serial match, decrypted `0x6004/0x6006/0x6008` header check, pre-erase report length checks, unified deadlines, safe range validation, tracing, incremental writes, and post-write CRC verification |
| `core/config_proto.py` | `ConfigV1` / `AdConfigV1` serialization, JSON import/export, and USB / 2.4G-tunnel / local-adapter vendor client (cancellable `0xAE` dumps) |
| `core/device_manager.py` | Shared UI backend: cached `.dat` scanner & section validation, `HID_LOCK`, device probing, `smart_flash()` (`207D`/BOOT wait & deferred backup), timestamped dump paths, and process-tree-safe `BuildController` |
| `core/i18n.py` | Minimal localization loader (`en` default, `ru` supported, `--lang` and `EIGHTBITDONT_LANG`) |
| `core/locales/{en,ru}.json` | TUI message catalogs (bundled in wheel; key/`{placeholder}` parity enforced by `tests/test_release_checks.py`) |
| `tui.py` | Textual TUI (`8bitdont` console script): Flash, Adapter v2, Gamepad MultiV2, `0xAE` Service (target-aware & cancellable), Build/Patch, and Help tabs strictly on top of `core/` |
| `tests/` | 8 automated suites: RV32 simulators (`test_patch_sim.py`, `test_v2_sim.py`, `test_adapter_sim.py`), `test_flasher.py`, `test_config_proto.py`, `test_device_manager.py`, `test_release_checks.py`, and legacy `test_flash_html.mjs` |
| `tools/` | Reverse-engineering, ELF-build, and Windows XInput/WGI stress-test helpers (`tools/xinput_stress.py`; archived one-off scripts in `tools/archive/`); not required for normal patching |
| `CONTRIBUTING.md` | Contributor guide, dev setup, translation workflow, and firmware PR rules |
| `firmware/` | Local stock and generated images; ignored by Git |

No proprietary firmware is intentionally distributed by the repository.

## 3. Build and runtime data flow

### Image pipeline

```text
stock .dat
  -> validate header and payload length
  -> r79 decrypt
  -> verify CS1/CS2 and stock binary signatures
  -> apply v1 or MultiV2 precompiled sections
  -> recalculate CS1/CS2
  -> update payload length and r79 encrypt
  -> decrypt the generated file and compare it byte-for-byte
  -> HID bootloader client
```

The patcher accepts only the identified gamepad image layout. The flasher independently validates the erase ranges; a matching PID alone is not a safety check.

### MultiV2 boot pipeline

```text
main boot hook
  -> stock BD_ADDR loader
  -> load PersistV2 from A/B DataFlash (0x400/0x500), migrate legacy p0[32..67], or defaults
  -> synchronize paddle remap slots
  -> select DInput / 0B13 / 0B22 identity (per-profile bd_addr[3][6], bump on re-pair 0x87654321)
  -> spoof DIS 0x2A26 ("5.23.6.0") and 0x2A24 ("1914"/"1797") for Xbox profiles
  -> patch BLE report lengths and Report Map (233 B 0B22 / 202 B 0B13 in Flash) for Xbox profiles

SNV / GATT init hooks
  -> HOOK_SNV (0x10954): select isolated SNV pair (DInput 0x7E00/7D00, 0B13 0x7C00/7B00, 0B22 0x7A00/7900)
  -> HOOK_GATT (0x12B34): register 26 attrs (DInput) or 18 attrs (0B13/0B22; hides 0x2A22/0x2A32/Feature 48)
  -> HOOK_RPTM (0x12B98): set Feature 48 entry mode=0 for Xbox profiles

HidEmu name hook
  -> preserve stock DInput name, or install Xbox advertising/scan/GAP name
  -> led_mode 2: force off; led_mode 0 in BT mode (*RAM_BOOT_MODE == 1): blink prof+1 & schedule TMOS 0x2000 (tmos_action=1)
```

### Runtime paths

- BLE input reports pass through the replacement input builder.
- Xbox Output Report `0x03` and stock DInput vibration Report `0x05` pass through `ble_rumble_handler()` and return through the **stock epilogue**; 2.4G RF channel `2` packets pass through `HOOK_RF_RMB` (`0x00014D6C`), routing both `[0x03, ...]` (`report_id = 3`) and `00 08` (`len >= 5`, `report_id = 5`, `dur_ms = 10000`) through `ble_rumble_handler()` and `stock_set_rumble_4ch()` (unified 4-ch engine, bypassing stock `NV ID 31` / `0x200097D8`), then exiting via `0x00014DCE`. `HOOK_RCURVE` (`0x0001514E`) routes through `v2_rumble_curve_hook()` (handling `rumble_mode` `0..4`, `max(L, R)` mirroring for modes `1/3/4` when `(lt | rt) == 0`, live trigger gating/proportional scaling via `0x20009AF4`/`0x20009AF5`/`0x20009B04` and `g_v2.rumble_mirrored` at offset `71`, softened proportional kick `45..80%`, plus immediate mute on live switch to mode `0/2`) to stock's curved `0x00014FEC` (60 ms kick + floor).
- 2.4G and USB input frames (`rf14` packed at `sp + 44`) pass through `HOOK_RF14` (`0x200047AC` → `v2_rf14_transform` → `stock_tx_queue_full @ 0x00010BE8`) before `memcmp` deduplication, applying `deadzone[0..3]` and `INV_LY`/`INV_RY` identically to BLE while skipping factory test mode (`*s3 != 0`, `0x20009A6C`) and leaving raw `0x20009AFC`/`0x20009AF8` and `s1` untouched so BLE never double-transforms.
- BLE disconnects pass through `HOOK_DISC` (`0x00012884`): clears `ble_connected = 0`; `HCI 0x15` (`POWER_OFF`) triggers instant power-off (`shdn_rsn = 6` @ `0x0001288C`), `HCI 0x13` increments `disc_streak` and resumes advertising (`0x000128A6`) ×4 before powering off on the 5th consecutive `0x13`, and all other reasons (including `0x08` Connection Timeout) reset `disc_streak = 0` and resume advertising. `HOOK_BLE_CONN` (`0x00012982`) clears `disc_streak = 0`, sets `ble_connected = 1`, and cancels pending `tmos_action = 1`.
- Pairing completion passes through `HOOK_BOND` (`0x000129CC` → `v2_bond_post_pair`) and `HOOK_BOND_ERASE` (`0x00013956` → `v2_erase_inactive_snv`): saves updated `bd_addr[prof]` into `PersistV2` only when it changed (never touching page 0 when `CFG_FLAG_SAME_BDADDR == 0`), skips `v2_erase_inactive_snv()` if `persist_save()` fails, and erases only the inactive SNV page of the active profile. Normal reconnects perform zero DataFlash writes/erases. Stock factory wipe (`0x13692` when `*(uint32_t *)0x20017F84 == 0x9ABCDEF0`) is intercepted by `HOOK_WIPE` (`v2_factory_wipe_hook`), calling `stock_factory_wipe()` (`0x00014C3E`) and also erasing `0x7900..0x7C00` (`0B13`/`0B22`).
- Hardware paddle remaps pass through `HOOK_PAD` (`0x200036FC` → `v2_paddle_remap` in `RAM_HELPER`), reading `pad_src[4]`/`pad_slot[4]` from SRAM `.input_rodata` and clearing the raw paddle bit whenever its remap slot is non-zero so 2.4G `rf14` packets do not emit duplicate `remapped button + P1–P4` inputs. `build_input_report_v2` iterates `orig_btns` to prevent paddle remap chaining.
- USB vendor commands `0xA0..0xA4` and `0xAE` provide configuration and memory-read services (`0xA2` stops active rumble immediately on `RUMBLE_OFF`/zero-gain; `0xA2`/`0xA3` restore `stock_led_preset(1, 1)` when `is_usb_conn()` is true or `stock_led_preset()` in BT mode when leaving `LED_OFF`). The stock 2.4G adapter (`2DC8:2069`) transparently tunnels `route = 0x80` packets over RF channel 3 to the same dispatcher (`0x00014DE6` masks `route &= 0x1F` → `0x0001450A`), enabling wireless config and `0xAE` dumps without patching the adapter.
- With Adapter v2.1 (`patch_adapter.py -p v2`, 48 sectors / `0x30000`, local `route = 0x00`), `AdPersistV2` (atomic A/B `0x400`/`0x500`, legacy migration from `32..39`) switches the dongle at boot between stock XInput (`2DC8:2069`, 1000 Hz), legacy USB HID Xbox Elite 2 (`045E:0B22`, 20 B HID reports, `7..9 B` `[0x03, ...]` OUT reports clamped `<= 9 B`), and **Native USB Xbox Elite Series 2 GIP (`045E:0B00`, single-interface `FF/47/D0` + `XGIP10`, `bcdDevice=0x0408`)** (`0x02` Announce FW `4.8`, fragmented `198 B` `0x04` metadata with `0x20` len `0x22` and PC USB Security Opt-Out GUID + 0-byte terminator, `0x01` ACK, `0x05`/`0x07`/`0x20` `38 B` extended input with independent `P1–P4` paddles in `pkt[18]`, `0x09` 4-ch rumble over RF ch `2`, stop-rumble on Sleep/Off/`IDLE`/`cfg_epoch`, `IDLE 207D` guard via `RAM_USB_MODE` @ `0x20008294`, `rf_seq`/`sent_seq` snapshot, `active_tail` `200 ms`, and configurable `bInterval` `2/4/8 ms` = `500/250/125 Hz` via `AdConfigV1.flags` bits `2..3` / `ad-rate` and `GipState.cfg_desc[32]`; `2DC8:206A` composite retired after `Wdf01000.sys` BSOD). Mode-switch hotkey `Menu + LB + RB + A/B/X` (exact mask `0x4623FFFF`, 800 ms hold → `0/1/2`, latched `hotkey_state = 4` on reboot) and `045E:0B00` + `P1–P4` + `0x09` + `ad-rate` are hardware-verified. Planned Adapter v2.2 reworks Mode 1 → clean DInput (`2DC8:206B` + `P1–P4` + full PID `0x0F`) and adds Mode 3 DualSense (`054C:0CE6` / optional `054C:0DF2` Edge) using `HOOK_CLASS`/`HOOK_EP0_OUT`/`HOOK_EP0_IN`.
- Profile hotkeys (`v2_hotkey_tick`, `Menu + LB + RB + A/B/X` for 120 ticks, active only when `*RAM_BOOT_MODE == 1` and `!is_usb_conn()`) save `PersistV2` to A/B DataFlash (`0x400`/`0x500`), play gain-scaled tactile rumble feedback (`(60 * gain) / 100`, skipped when `RUMBLE_OFF` or both grip gains are `0`), wait in state `0xFE` until all hotkey buttons (`0x3C11`) are released (so the bootloader does not trap held `LB + RB`), and then set `tmos_action = 2` and schedule TMOS event `0x2000` (`160` ticks / `100 ms`) on `*RAM_TMOS_TASK` (`0x200097C7`).

Changing the persisted `ble_profile` does not change the already initialized `active_profile`; a reboot is required to rebuild the BLE identity, name, Report Map, and address. Deadzones, inversion, rumble settings, and paddle slots can affect the running session without reflashing.

## 4. Firmware variants

| Variant | Profiles | Payload | Configuration | Intended role |
| --- | --- | --- | --- | --- |
| v1 `0b13` | Fixed Xbox Series | Stock size `0x33400` | Compile-time profile | Smaller first hardware experiment |
| v1 `0b22` | Fixed Xbox Elite 2 | Stock size `0x33400` | Compile-time profile | Smaller fixed-profile alternative |
| `dumper` | Stock BLE + `0xAE` service | Stock size `0x33400` | `0x77`, `0xA0` (`ver=0, feat=0x80`), `0xAE` | Day-1 bootloader & DataFlash dump without touching BLE |
| MultiV2 | DInput / `0B13` / `0B22` | Extended `0x38000` (56 sectors) | Atomic A/B `PersistV2` + isolated SNV + USB/2.4G | Main multi-profile image |
| Adapter `dumper` | Stock XInput + `0xAE` service | Stock adapter size `0x2B200` (`176 640 B`) | `0x77`, `0xA0` (`ver=0, feat=0x80`), `0xAE` | Adapter bootloader & DataFlash dump without touching radio/USB |
| Adapter v2.1 | Switchable `2DC8:2069` XInput / legacy `045E:0B22` HID / `045E:0B00` single-IF Elite 2 GIP | Extended `0x30000` (48 sectors) | Atomic A/B `AdPersistV2` (`0x400`/`0x500`, `0xA0..0xA4`, `0xAE`, `ad-rate`) + hotkey | HW-verified `1000 Hz` XInput & `500/250/125 Hz` `0B00` GIP + `P1–P4` + 4-ch rumble |

The previous 52-sector MultiV2 image (`0x34000`) was **accepted by the physical bootloader**. Furthermore, the dumped real bootloader (`0x25DA`/`0x2646`, `0x20001C0A`) permits erasing/writing the entire CH585 Code Flash `0x00006000..0x00070000` (106 sectors / 424 KB) and checks only `VID:PID` and `CS1` (`img_end`) at startup — enabling the current 56-sector build (`0x38000`, `APP_FLASH_END = 0x70000`).

## 5. Stock image and checksum model

Important stock mappings:

| File range | Runtime region |
| --- | --- |
| `0x00004..0x092FC` | SRAM `.highcode`, `0x20000000..0x200092F8` |
| `0x092FC..0x32C04` | Flash XIP text/rodata, mapped with `VA = 0x6000 + file offset` |
| `0x32C04..0x33228` | SRAM `.data`, `0x200092F8..0x2000991C` |

The image stores `img_end` at file offset `0x14`:

- CS1 is the additive 32-bit byte sum of `bin[:img_end]`, stored at `img_end`.
- CS2 is the additive 32-bit byte sum of `bin[:-4]`, stored in the final four bytes.
- r79 encryption operates on complete 512-byte blocks; incomplete input is rejected rather than silently truncated.

The authoritative address calculations live in the patcher and builders. Do not introduce a second, manually maintained address conversion without a regression test.

## 6. Current MultiV2 memory layout

The linker script is the source of truth: [`csrc/link_v2.ld`](../csrc/link_v2.ld).

| Region | Address / size | Current use |
| --- | --- | --- |
| `HOOK_LED` | `0x00010334`, 4 B | 4/4 B (`v2_led_gpio_hook`, forces off when `led_mode == 2`) |
| `HOOK_SNV` | `0x00010954`, 4 B | 4/4 B (`v2_snv_select_hook`, 3 isolated SNV pairs) |
| `HOOK_MFG` | `0x000120A2`, 4 B | 4/4 B (`v2_dis_mfg_hook`, `"Microsoft"` 9 B clamped by `s1 = maxLen`) |
| `HOOK_RUMBLE` | `0x000126FC`, 44 B | 32/44 B |
| `HOOK_DISC` | `0x00012884`, 8 B | 4/8 B (`v2_disc_hook`: `ble_connected=0`, `0x08` resume, `0x13` ×4→off, `0x15` off) |
| `HOOK_BLE_CONN` | `0x00012982`, 4 B | 4/4 B (`v2_ble_conn_hook`: `disc_streak=0`, `ble_connected=1`, cancel `tmos_action=1`) |
| `HOOK_BOND` | `0x000129CC`, 4 B | 4/4 B (`v2_bond_post_pair`: `PersistV2` BD_ADDR update, no page-0 erase) |
| `HOOK_NAME` | `0x00012A72`, 4 B | 4/4 B (`v2_hidemu_name_hook`, BT-only white LED blink) |
| `HOOK_GATT` | `0x00012B34`, 4 B | 4/4 B (`v2_gatt_count_hook`: `26` DInput / `18` Xbox) |
| `HOOK_RPTM` | `0x00012B98`, 4 B | 4/4 B (`v2_rpt_mode_hook`: Feature 48 entry `mode=0` for Xbox) |
| `HOOK_BOOT` | `0x00013666`, 6 B | 6/6 B (`v2_boot_init`) |
| `HOOK_WIPE` | `0x00013692`, 4 B | 4/4 B (`v2_factory_wipe_hook` → `0x00014C3E` + erases `0x7900..0x7C00`) |
| `HOOK_BOND_ERASE` | `0x00013956`, 6 B | 6/6 B (`v2_erase_inactive_snv`, active profile pair only) |
| `HOOK_TMOS` | `0x00013C14`, 8 B | 4/8 B (`v2_tmos_hook`, `evt 0x2000` → `v2_on_tmos_2000`: preset `4/16` or `0x000139D8`) |
| `HOOK_USB` | `0x00014590`, 18 B | 10/18 B |
| `HOOK_CMD58` | `0x00014674`, 4 B | 4/4 B (`v2_cmd58_rumble_hook`: clears `rumble_mirrored` before `0x0001531C`) |
| `HOOK_RF_RMB` | `0x00014D6C`, 10 B | 4/10 B (RF ch `2` `[0x03, ...]` & `00 08` → unified `ble_rumble_handler`) |
| `HOOK_RCURVE` | `0x0001514E`, 4 B | 4/4 B (`j v2_rumble_curve_hook` → `0x00014FEC` stock kick + curve) |
| `TAIL` | `0x0003922C`, 19920 B | **6770/19920 B (33.99%)** (`0x0003922C..0x0003AC9E`, `13 150 B` free) |
| `HOOK_PAD` | `0x200036FC`, 4 B | 4/4 B (jumps to `v2_paddle_remap`) |
| `INPUT_SLOT` | `0x200037FE..0x20003808`, 10 B | 8/10 B far trampoline |
| `RAM_HELPER` | `0x20003808..0x20003880`, 120 B | **88/120 B (73.33%)** (`v2_paddle_remap`, SRAM self-contained) |
| `RAM_STATE` | `0x20003880..0x20003A64`, 484 B | **84/484 B (17.36%)**, `V2State` (76 B, incl. `rumble_mirrored` @ 71, `persist_io_err` @ 72) + `.input_rodata` (`pad_src`/`pad_slot`, 8 B) |
| `HOOK_RF14` | `0x200047AC`, 8 B | 8/8 B (`v2_rf14_trampoline` → `v2_rf14_transform` → `0x00010BE8`) |

Both `hid_report_map_0b22` (`233 B`) and `hid_report_map_0b13` (`202 B`) now live directly in Flash `.tail_rodata` (no RAM Report Map buffer needed).

`TAIL` now has **13 150 B free** inside 56 sectors (`0x38000`), and the real bootloader allows Code Flash up to `0x00070000` (106 sectors / 424 KB).

### Current Adapter v2.1 memory layout

The linker script is the source of truth: [`csrc/link_ad_v2.ld`](../csrc/link_ad_v2.ld).

| Region | Address / size | Current use |
| --- | --- | --- |
| `HOOK_BOOT` | `0x2000265C`, 8 B | 8/8 B (`ad_boot_init` → `stock_usb_init`) |
| `HOOK_MSOS` | `0x20002864`, 20 B | 8/20 B (`ad_msos_trampoline` → `ad_ep0_msos`: `XUSB10` / `XGIP10` / STALL) |
| `HOOK_EP0` | `0x20002AE2`, 20 B | 8/20 B (`ad_ep0_trampoline` → `ad_ep0_get_desc`) |
| `HOOK_SETCFG` | `0x20002C8C`, 8 B | 8/8 B (`ad_on_set_config`, checks `*RAM_EP0_LEN != 0`) |
| `HOOK_RESET` | `0x20002E2E`, 8 B | 8/8 B (`ad_on_usb_reset`) |
| `HOOK_USB` | `0x2000348A`, 18 B | 16/18 B (`ad_usb_cmd`) |
| `HOOK_VAL` | `0x20003894`, 8 B | 8/8 B (`ad_ep1_validate`, preserves `0x200038A4` `seqz a0, a0` for EP3) |
| `HOOK_LOOP` | `0x20003B84`, 10 B | 8/10 B (`ad_loop_trampoline` → `ad_gip_tick` / `ad_hotkey_tick`) |
| `HOOK_EP2` | `0x20003BA6`, 8 B | 8/8 B (`ad_ep2_out`, before stock `01 03` LED check) |
| `HOOK_IN` | `0x20003CDA`, 10 B | 8/10 B (`ad_input_dispatch`, alignment-safe `4× lbu` → `0B22`/`GIP`) |
| `TAIL` | `0x00031200`, 19964 B | **6428/19964 B (32.20%)** (`0x00031200..0x00032B1C`, `13 536 B` free, 48 sectors / `0x30000`) |
| `RAM_STATE` | `0x20008140..0x20008150`, 16 B | **16/16 B**, `AdState` (incl. `persist_io_err`, dead BLE `adv_data`) |
| `GipState` | `0x2000E000..0x2000E07C`, 124 B (`<= 128 B`) | Unused `_sbrk` heap region (`_sbrk` base `0x2000D9D8`, `sp = 0x20020000`, `rx_log[8]` @ `0x2000E028`, `last_in_ms`, `active_tail`, `cfg_desc[32]`; `GIP_RX_DETAIL` removed) |

### Fixed v1 patch slots

The stock-size v1 variants use the following r79 v1.02 locations:

| File offset | Runtime address | Purpose |
| --- | --- | --- |
| `0x33080` | `0x20009774` | Seven-byte BLE PnP ID |
| `0x330AC` | `0x200097A0` | GATT Output Report Reference ID, `0x05 -> 0x03` |
| `0x0CB36` | `0x00012B36` | GATT attribute count `26 -> 18` (`c.li a1, 18`) |
| `0x0CB98` | `0x00012B98` | Feature 48 entry `mode = 0` (`sb zero, 38(s0)`) |
| `0x0C6FC` | `0x000126FC` | Rumble callback hook, 44-byte slot |
| `0x0E590` | `0x00014590` | USB `if1` vendor hook, 18-byte slot (MultiV2 & `dumper`) |
| `0x3322C` | `0x0003922C` | Report Map/rumble (v1: `444/464 B`) or service dumper (`dumper`: `302/464 B`; adapter `dumper`: `302/348 B`) |
| `0x003802` | `0x200037FE` | Replacement input builder in the original 614-byte slot |
| `0x0024AE`, `0x0024CE`, `0x00251E` | `0x200024AA`, `0x200024CA`, `0x2000251A` | BLE dedup/notify lengths |

### Key r79 v1.02 runtime addresses

These addresses are revision-specific signatures, not a portable CH585 API:

| Address | Meaning |
| --- | --- |
| `0x2000030A` | `FLASH_EEPROM_CMD` (DataFlash driver; epilogue at `0x200003F2` — **not** `SYS_ResetExecute`) |
| `0x20000876` | `SYS_ResetExecute` (real ROM/highcode reset) |
| `0x2000098C` | Stock hardware `memcpy` wrapper |
| `0x20000D1A` | Stock page/config CRC-16 helper |
| `0x00010BE8` | `stock_tx_queue_full` (no-arg TX queue check called right after `rf14` packing) |
| `0x000139D8` | Stock soft-reset wrapper (writes `[0x20017F88] = 1`, disables IRQ/USB, delays 10 ms, jumps to `0x20000876`) |
| `0x00013A34` | Stock BOOT-entry routine (writes `[0x20017F84] = 0x5A5AA5A5`, jumps to `0x00000000`) |
| `0x00014C3E` | Stock factory wipe (erases `0x0D00`, `0x7E00`, `0x7D00` when `[0x20017F84] == 0x9ABCDEF0`; wrapped by `HOOK_WIPE`) |
| `0x00014FEC` | Stock 4-channel rumble curve (60 ms kick + floor) |
| `0x200036F0..0x20003744` | Stock hardware paddle-remap reader |
| `0x200037FE` | Original BLE input-builder entry, replaced by MultiV2 trampoline |
| `0x200047AC` | `HOOK_RF14`: right after `rf14` packing at `sp + 44`, before `0x00010BE8` and 2.4G/USB `memcmp` dedup |
| `0x20009470` | DIS `0x2A26` Firmware Revision String (`strlen()`, 12 B max) |
| `0x20009584` | GATT Report Map pointer |
| `0x20009774` | Seven-byte BLE PnP ID (`0x2A50`) |
| `0x200097A0` | GATT Output Report Reference ID |
| `0x200097B0` | GATT Report Map length (`u16`) |
| `0x200097BF` | `RAM_BOOT_MODE` (`1` = BT, `2` = USB/2.4G) |
| `0x200097C0` | Six-byte BD_ADDR |
| `0x20009850` | DIS `0x2A29` Manufacturer Name (hooked by `HOOK_MFG` @ `0x000120A2` to serve `"Microsoft"` 9 B with `s1 = maxLen` clamp) |
| `0x2000985C` | DIS `0x2A24` Model Number (fixed 4 B) |
| `0x20009928` | `RAM_ACTIVE_SNV` (`u32`, active BLE bonding SNV page) |
| `0x20009A2C` | `RAM_PAIR_MAGIC` (`0x87654321` re-pair, `0x12345678` pairing) |
| `0x20009A6C` | Factory test/calibration mode flag (`*s3` at `0x200047AC`; bypasses `HOOK_RF14`) |
| `0x20009AF4` / `0x20009AF5` | Raw analog LT / RT values (`u8`, `0..255`) read by `v2_rumble_curve_hook` |
| `0x20009AF8` / `0x20009AFC` | Raw 16-bit right/left stick pairs |
| `0x20009B04` | Button/trigger-stopper bitmask (`0x4000` LT, `0x8000` RT) read by `v2_rumble_curve_hook` |
| `0x20009B1C` / `0x20009B28` | Active USB connection state (`== 3` checked by `0x2000518A` / `is_usb_conn()`) |
| `0x2000DC1C..0x2000DC28` | Four `u32` hardware paddle-remap slots |
| `0x2000DC2C` | BLE input-report output buffer |

MultiV2 does not place state at `0x20003748`: that area contains live stock instructions.

## 7. Configuration and persistence

MultiV2 stores runtime state in **`PersistV2` (64 B)** using two alternating 256-byte DataFlash pages (**A/B atomic slots**):

- Slot A: `0x0400`
- Slot B: `0x0500`
- Layout: `magic (4 B, 0x32503842)` + `seq (4 B)` + `ConfigV1 (36 B)` + `bd_addr[3][6] (18 B)` + `crc16 (2 B)`.

Saving alternates to the inactive slot (`erase` → `write`, incrementing `seq`, no `df_read`). On boot, `persist_load()` validates both slots and picks the newer valid `seq`; if both are empty/invalid, it migrates legacy `ConfigV1` from `p0[32..67]` (if valid) or uses defaults. **Stock DataFlash page 0 (`0x0000..0x00FF`) is never erased or modified by MultiV2.** BLE bonding uses three isolated SNV page pairs:

- `DInput`: `0x7E00` / `0x7D00`
- `0B13`: `0x7C00` / `0x7B00`
- `0B22`: `0x7A00` / `0x7900`

Adapter v2.1 (`AdPersistV2`, `20 B`, magic `0x32504441`) also uses alternating A/B DataFlash slots at `0x0400` and `0x0500` (with one-way legacy migration from `AdConfigV1` at page 0 bytes `32..39`; `AdConfigV1.flags` bits `2..3` encode GIP `bInterval`: `500/250/125 Hz`). `GipState` (`124 B`, asserted `<= 128 B`) lives at `0x2000E000..0x2000E07C` (`0x2000D9D8` is the unused `_sbrk` heap base @ `0x20008238`; stock app code makes zero calls into `malloc`/`_sbrk_r` at `0x2EE50..0x2F7E0`; includes `last_in_ms`, `active_tail`, and `cfg_desc[32]`).

See [PROTOCOL.md](PROTOCOL.md#multiv2-configv1-binary-layout) for the exact byte layouts.

## 8. Safety and compatibility invariants

These invariants must survive future changes:

1. **The bootloader region is never patched or erased.** The host flasher permits application erase ranges within `[0x6000, 0x70000)` (matching the dumped bootloader's checks at `0x25DA`/`0x2646`).
2. **Stock service functionality is preserved.** Factory commands and calibration storage are not treated as free space.
3. **ABI rules are mandatory.** Hooks must preserve stack and callee-saved registers and return through the correct stock continuation or epilogue.
4. **Patched RAM must be owned by the patch.** A gap between functions is not automatically unused data space.
5. **DataFlash read-modify-write preserves unrelated bytes and checksums.** Errors must not turn uninitialized stack data into a new page or a USB response.
6. **The generated blob must match the current C/ASM.** A simulator running an old blob says nothing about a newer source tree.
7. **Stock comparisons are independent oracles.** DInput parity is checked against the original stock machine code, not only against constants copied from the replacement implementation.
8. **Simulation is not hardware certification.** Real bootloader, BLE host, USB, radio, timing, and interrupt behavior require separate validation.

## 9. Lessons from the MultiV2 review

These issues illustrate why the invariants matter:

- The v2 rumble hook originally returned after restoring only `ra` and `sp`, leaving callee-saved registers altered. It now jumps to the stock epilogue at `0x0001276E`.
- `g_v2` originally occupied `0x20003748`, which was live stock highcode rather than a dead BCD function. It was moved to `0x20003A3C` (40 B) and now occupies `0x20003880` (`84/484 B` including `.input_rodata`) inside the replaced input builder's dead body.
- The DInput branch reused the Xbox hat mapping and converted several simultaneous/opposite D-pad states to neutral. It now uses the stock-derived mapping and is compared with the stock machine code for all 16 hat nibbles and every individual button bit.
- Review of the 56-sector hooks caught several subtle bugs before flashing: `v2_dis_mfg_hook` initially clamped against `s2` (`pValue`) instead of `s1` (`maxLen`); `v2_disc_hook` incremented `disc_streak` on every reason `!= 0x15` and later left `disc_streak` uncleared on `0x08` timeout; `v2_bond_post_pair` erased the inactive SNV page even when `persist_save()` failed; `v2_boot_init` pre-wrote uninitialized `persist.bd_addr[prof]` in RAM and double-rotated on `0x87654321`; and `0x13692 -> 0x14C3E` wiped only DInput SNV pages. All are fixed and covered in `tests/test_v2_sim.py` (see [CHANGELOG.md](../CHANGELOG.md)).

These are regression-test requirements, not merely historical notes.

## 10. Accepted Architectural Boundaries

The following trade-offs are intentional design boundaries rather than open defects (carried over from the closed pre-1.0 code audit):

- **`GipState` placement at `0x2000E000..0x2000E07C` (`124 B`, asserted `<= 128 B`):** `0x2000D9D8` is the unused `_sbrk` heap base (ptr @ `0x20008238`); stock adapter firmware has zero callers into `malloc`/`_sbrk_r` (`0x2EE50..0x2F7E0`), and `sp` starts at `0x20020000`.
- **Raw `rf14` forwarding in Adapter v2.1 (`csrc/adapter_v2.c`):** deadzone and `INV_LY`/`INV_RY` are already applied on the gamepad side by MultiV2 `HOOK_RF14`; the adapter applies only `SHARE_STAR` in Mode 1 (`AdConfigV1` is fixed at `8 B`).
- **Synchronous Flash write in `v2_hotkey_tick` (`csrc/xbox_ble_v2.c`):** executes at most once per session right before reboot (`2–5 ms`); async scheduling would add complexity without benefit.
- **Single-threaded cooperative TMOS updates (`persist_save`):** all MultiV2 handlers run inside the single TMOS loop (not from ISRs); CSR IRQ-masking would also break `RV32Sim`.
- **`0xAE` silent clamping (`n > 55 -> 55`):** documented in [PROTOCOL.md](PROTOCOL.md) to preserve flash tail headroom across MultiV2, `dumper`, `ad_dumper`, and `adapter_v2`; hosts request `MEM_MAX_CHUNK = 52`.
- **Accepted stock-parity / host compromises:** stock `rumble_tick` `delay > 0 && loop > 0` quirk; `DInput` `orig_btns` for `0x4000`/`0x8000` (1:1 differential parity with stock `0x200037FE`); `wait_for_bootloader()` waiting until timeout on a foreign non-empty serial (prevents flashing the wrong controller); `RV32Sim` omitting IRQ/CSR/concurrency modeling; stale `baselineCfg` for `flags & 8` (`SAME_BDADDR`) in legacy `flash.html` (`0xA0` returns only `active_profile`).
- **Partial prefix checks in `patch_xbox_ble.py` (`0x0C6FC`, `0x003802`) and `patch_adapter.py` (`0x0A97E`):** all 10 `Adapter v2.1` hook slots and `patch_xbox_ble.py` `HOOK_USB` (`0x0E590`, 18 B) are verified byte-for-byte; `0x0A97E` checks the entry of a dead `348 B` BLE function (`dumper` profile), and gamepad images are additionally guarded by 27 signatures plus `CS1`/`CS2`.
- **`tests/test_flash_html.mjs` DOM event handlers:** DOM mocks (`connectHid`, `writeConfigToDevice`, `writeAdapterMode`, etc.) are intentionally deferred/dropped since `legacy/flash.html` is frozen in favor of the `8bitdont` TUI.
- **One-off helper scripts (`tools/` & `tools/archive/`):** not imported by the core project; minor quirks (hardcoded paths, import-time execution) are left as-is.

## 11. Verification status

| Capability | Implemented | Simulator-checked | Hardware-verified |
| --- | --- | --- | --- |
| r79 round-trip and CS1/CS2 | Yes | Yes, stock/adapter/MultiV2 files | Not applicable to MCU execution |
| Fixed v1 profiles | Yes | Yes | No |
| Stock-size `0xAE` dumper (`dumper`) | Yes | Yes (`302/464 B` tail) | **Yes** (earlier `282 B` build dumped `bootloader_stock.bin`, `dataflash_stock.bin`) |
| MultiV2 profiles, `PersistV2`, isolated SNV, GATT/MFG fixes, RF ch `2` rumble & paddle remap | Yes | Yes | **Yes** (`IG_00` OK, `XInput slot: 0`, 4-ch `hidapi`, USB/2.4G `0xA4`, `0xAE` tail `0x7FFD`, hotkey hold) |
| Source-to-blob parity (`verify.py --check-blobs`) | Yes | Yes (5 blobs) | Not applicable |
| Stock DInput parity at default transforms | Yes | Yes, differential vectors | No |
| Four-channel rumble timelines (`0x14FEC` curve) | Yes | Yes, including PWM interception | Yes (verified via Steam and `hidapi`) |
| Flasher failure handling & tracing | Yes | Yes, mock transport | Yes (`--auto-boot`, incremental writes, CRC verify, `OP_FINISH` ACK) |
| Browser WebHID helper (`legacy/flash.html`) | Legacy (frozen) | JS logic/protocol tested (Node) | No |
| Textual TUI (`tui.py` + `core/device_manager.py` + `core/i18n.py`) | Yes | Yes (`tests/test_device_manager.py` + `tests/test_release_checks.py`, incl. headless Pilot & locale parity) | No |
| 2.4G wireless config tunnel (`--via-24g`) | Yes | Yes, simulated route strip | **Yes** (`0xAE` tail `0x7FFD` & `0xA4` reboot verified) |
| Extended bootloader acceptance | Yes (`0x38000`, 56 sectors) | Self-consistent mock (`0x70000`) | **Yes** (`0x38000` / 56 sectors accepted; bootloader allows `0x6000..0x70000`) |
| Windows/iOS/Linux/macOS interoperability | Yes | Descriptor/report checks (`0x0F:0x97`, 18 GATT attrs, `"Microsoft"`) | **Windows & iOS OK** (`IG_00` `Prob: 0 / 0x00000000`, `slot: 0`, iOS `0B13` no warnings, isolated `0B22 ↔ 0B13 ↔ DInput`); Linux/macOS hypothetical (untested) |
| PySide6 GUI | No | No | No |
| BLE Feature 48 configuration | No | No | No |
| Macros | No | No | No |
| 2.4G adapter `0xAE` dumper (`patch_adapter.py`) | Yes | Yes (`302/348 B` `DEAD_BLE`) | **Yes** (`bootloader_ad_stock.bin`, `dataflash_ad_stock.bin` dumped; `0x107A4` alignment OK) |
| 2.4G adapter v2.1 (`XInput` / legacy `045E:0B22` / `045E:0B00` single-IF Elite 2 GIP, `ad-rate`, `0xAE`, hotkey) | Yes | Yes (`TAIL 6428/19964 B`, `RAM_STATE 16/16 B`, `GipState 124 B`) | **Yes** (`045E:0B00` `P1–P4`, 4-ch `0x09` rumble, `active_tail` + `500/250/125 Hz`, hotkey, Mode 0 `1000 Hz`; `2DC8:206A` retired after BSOD) |
| 2.4G adapter v2.2 (`EP0` hooks, clean DInput `2DC8:206B` + PID `0x0F`, DualSense Mode 3) | No (RE done) | No | No |

## 12. Current limitations and open questions

- The simulator is not a complete CH585 IRQ/CSR/concurrency model.
- Linux and macOS interoperability is expected (hypothetical) from standard Xbox HID/SDL compatibility, but has not yet been hardware-tested (Windows and iOS `0B13` are verified).
- **2.4G adapter hardware facts verified:** Gate A stock recovery, Gate B `ad_dumper` + `bootloader_ad_stock.bin` + `dataflash_ad_stock.bin`, 48-sector flash acceptance, A/B `AdPersistV2` (`0x400`), `0xA4` reboot, `Menu + LB + RB + A/B/X` hotkey, Mode 0 `2DC8:2069` true **1000 Hz** (`final=(0, 0)`), legacy Mode 1 `045E:0B22` (raw `hidapi` OK, unrecognized as XInput or proper DInput), and **Mode 2 `045E:0B00` Elite 2 GIP** (`38 B` `0x20` input with `P1–P4`, 4-ch `0x09` vibration, stop-rumble on Sleep/`IDLE`/`cfg_epoch`, `active_tail` + `500/250/125 Hz` via `ad-rate`; earlier `045E:02D1` proof also verified). Composite `2DC8:206A` GIP BSOD'd (`0x7E`/`0xC0000005` in `Wdf01000.sys`) because `dc1-controller.sys` is root-only, and Windows `xboxgip.sys` drops bursts above ~8 packets / `15.6 ms` at unthrottled 1000 Hz.
- **Remaining work (Stage 5 — Priority 2):**
  - **Adapter v2.2:** implement read-only-mapped EP0 hooks (`HOOK_CLASS @ 0x20002A74`, `HOOK_EP0_OUT @ 0x2000293A`, `HOOK_EP0_IN @ 0x200028BA`), add Mode 3 DualSense (`054C:0CE6` / optional `054C:0DF2` Edge, `1000 Hz`, `MI_01 = 0xFFA0`, Feature `0x05`/`0x09`/`0x20`, Output `0x02`), and rework Mode 1 into clean `2DC8:206B` DInput (`1000 Hz`, `P1–P4`, optional PID `0x0F` FFB/rumble). *(Mode 2 `045E:0B00` + `ad-rate` is complete and hardware-verified.)*

See [ROADMAP.md](ROADMAP.md) for next steps.
