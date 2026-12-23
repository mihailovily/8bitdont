# Changelog

All resolved bugs, firmware fixes, host/patcher hardening, UI updates, and test additions moved out of [docs/AUDIT_NOTES.md](docs/AUDIT_NOTES.md) are recorded here. Pending items, hardware checks, and intentional boundaries remain in [docs/AUDIT_NOTES.md](docs/AUDIT_NOTES.md).

## Textual TUI (`tui.py`) & Shared `core/device_manager.py` Layer (23.12.2026)

- **Added `core/device_manager.py`:** extracted shared `.dat` scanning & pre-boot `validate_dat_sections()`, `HID_LOCK`, device summary probing, `smart_flash()` (deferred `.dat` backup after device discovery, `OSError` retry on hotplug, `_pick_boot_device()` handling foreign non-empty serial bootloaders, `2DC8:207D`/BOOT waiting), `open_client_for_target()`, `timestamped_dump_path()`, and lock-guarded `BuildController` (`taskkill /F /T /PID` with `timeout=2.0` + `proc.kill()` fallback on Windows, `os.killpg` on POSIX, and `patches/*.json` snapshot restore on cancelled `verify`).
- **Added `tui.py` (Textual TUI, `8bitdont` script) — full parity with `flash.html`:** `cfdisk`/`nmtui`-style 6-tab interface (**Flash / Adapter / Gamepad / Service / Build / Help**) with `F1`–`F6`/`1`–`6` tab switching (`Select.expanded`-aware), `F7` refresh, `F9` event log toggle, `IntSlider` controls (`Rumble Gain` / `Deadzone` + presets), mouse/focus tooltips with context hint bars (`Backup .dat` defaults to `False`), physical paddle layout (`L4`/`R4` top, `PL`/`PR` bottom, packed as `[PR, PL, L4, R4]`) + `ComboModal`, Flash pictograms (`🎮 GP`, `📡 AD`, `⛔ ERR`), live `ConfigV1` CRC/flags/reboot badge, `ConfigPreviewModal` (`JSON / Hex` + clipboard copy), editor defaults reset, `MAC (0x1F)` in Service, `ConfirmModal` guards, `Text.from_ansi()` build log rendering, `on_unmount()` cleanup, main-thread-only widget reads, atomic `_begin_task()`/`_end_task()`, `cli.get_info()` guards before `0xA2`/`0xA3`/`0xA4`, and `SHARE_STAR` disabled outside Adapter Mode 1 (`0B22`).
- **Added `tests/test_device_manager.py` (integrated into `verify.py`, now 19 steps):** covers `validate_dat_sections`, `scan_dat_files`, `_matching_runtime_devs` / `_pick_boot_device`, `smart_flash` (deferred backup, cancel, `OSError` retry, `boot_info` `rstrip(b"\x00")` regression), `build_commands_for_preset`, `verify` cancellation blob restore, and optional headless Textual Pilot tests (runs when `textual` is installed via Poetry).
- **Fix applied during review:** added `timeout=2.0` and `proc.kill()` fallback around Windows `taskkill /F /T /PID` in `_kill_process_tree()` (`core/device_manager.py`), preventing hangs when `taskkill` stalls or fails in restricted environments.
- **Fix applied in `tui.py` (`action_switch_tab`):** calls `self.set_focus(None)` when the focused widget lives inside `#main-tabs` before setting `tabs.active`, preventing Textual 8.x `TabbedContent` from bouncing focus back to the previous tab (`3: Gamepad` → `6: Help` etc.).
- **Verification:** `py_compile` and `poetry run python tests/test_device_manager.py` — **ALL PASSED** (including headless Textual Pilot).

## Adapter v2.1 — Mode 2 `045E:0B00` (Xbox Elite Series 2 GIP), `ad-rate` & Tooling (23.12.2026)

- **Mode 2 upgraded to `045E:0B00` (Xbox Elite Series 2 GIP, hardware-verified; commits `2bb9f55`, `a544061`, `0ff6967`):**
  - Updated `usb_dev_desc_gip` (`bcdDevice = 0x0408`), `gip_announce_payload` (VID:PID `045E:0B00`, FW `4.8`), and `gip_metadata` (`198 B`, `0x20` length `0x22`, keeping PC USB Security Opt-Out GUID).
  - Expanded `0x20` input report from `18 B` to `38 B` (`pkt[3] = 0x22`, independent `P1–P4` paddles in `pkt[18]`, cleared automatically when MultiV2 hardware remap is active via `HOOK_PAD`).
  - Added `active_tail` (`200 ms` continuous streaming window after last RF packet) + `last_in_ms` in `GipState`, replacing the earlier ~333 Hz pacing rollback with `bInterval = 2` (`500 Hz` default).
  - Added shared `gip_stop_rumble_pkt` (`{0x03, 0x0F, 0...}`) sent on `0x05 0x01`/`0x04` (Sleep/Off), `IDLE 207D` (`*RAM_USB_MODE != 3`), and `cfg_epoch` transitions (when `ACTIVE` and RF connected).
  - **Hardware-verified:** `045E:0B00` enumeration, `P1–P4` paddles, 4-ch `0x09` vibration, `active_tail` + `500 Hz`, and `250/125 Hz` via `ad-rate`.
- **Configurable GIP polling rate (`ad-rate`, working tree):**
  - `AdConfigV1.flags` bits `2..3` (`0x0C`) select EP `0x81` `bInterval`: `0` = `500 Hz` (`2 ms`), `1` = `250 Hz` (`4 ms`), `2` = `125 Hz` (`8 ms`); `3` (`0x0C`) and reserved bits (`0xF2`) are rejected in both firmware (`ad_cfg_validate`) and host (`validate_adapter_flags()`).
  - Added `GipState.cfg_desc[32]` so `ad_ep0_get_desc()` patches `bInterval` at offset `31` dynamically; removed temporary `GIP_RX_DETAIL` (`0x2000E080`) logging (`GipState` is now `108 B` / `<= 128 B`).
  - Added `core.config_proto --adapter ad-rate {500,250,125} [--reboot]` and updated `info` / `ad-mode` to display and preserve `gip_rate` bits; updated `AD_MODE_NAMES[AD_MODE_GIP]` (`core/config_proto.py`, `flash.html`, `tests/test_flash_html.mjs`) and `csrc/build_ad_v2.py` description to `045E:0B00`.
  - **Footprint (48 sectors, `0x30000`):** `TAIL 6060/19964 B (30.35%)` (`0x00031200..0x000329AC`), `RAM_STATE 16/16 B @ 0x20008140`.
- **Tooling & UI (`0ff6967`, `2bb9f55`, working tree):**
  - `flash.html`: added Poetry / system-python runner toggle (`localStorage`, `btn-copy-poetry-shell`) and structured CLI cheat sheets (`cheat-adapter`, `cheat-gamepad`, `cheat-diag`).
  - Added Windows XInput + WinRT WGI 4-channel vibration polling-rate stress tool (`xinput_stress.py`, moved to `tools/xinput_stress.py`).
- **Tests:** expanded `tests/test_adapter_sim.py` (`045E:0B00` descriptors, `bcdDevice=0x0408`, `38 B` `0x20` + `P1–P4`, `bInterval` `2/4/8 ms` & `bad_flags` `0x02/0x0C/0x0D/0x10`, `active_tail`, stop-rumble on Sleep/`IDLE`/`cfg_epoch`) and `tests/test_config_proto.py` (`validate_adapter_flags()` and `read_adapter_config()` rejection tests).

## Hardware Confirmations — Adapter Gates A–B / Mode 1 & MultiV2 USB/Rumble

- **Adapter Gate A & Gate B passed on hardware (`gate_a_ad_stock.log`, `gate_b_ad_dumper.log`):**
  - Confirmed `OP_INIT` (`6920000066000000c0cfaeadf85066ce389fc86325b9c7b50853db5cc89c75f10300000000010000206000004f`), active serial `C0CFAEADF850` (`2DC8:2069`), empty idle serial (`2DC8:207D`), and repeatable 44-sector stock recovery.
  - Flashed `ad_dumper` (3 written / 41 skipped) and dumped `backups/bootloader_ad_stock.bin` (`24 576 B`, SHA-256 `e5a07c0b...`, footprint `0x0000..0x2DA8`, Flash ceiling `0x6000..0x70000` @ `0x1EAC..0x1ED4`, `r79` params `20,27,17,18,0x59505805`, `0x200006C6` stub / no hardware BOOT button, `0x2876(256,0,0)` reading `0x100`) and `backups/dataflash_ad_stock.bin` (`4 096 B`, SHA-256 `a56cdb3e...`, `0x400..0xF00` empty, `0x7E00` 4 non-`0xFF` B), confirming `stock_df_read @ 0x000107A4` alignment on CH585 silicon.
- **48-sector Adapter v2 (`0x30000`) & Mode 1 `045E:0B22` verified on hardware (`gate_c_ad_48sec.log`):** accepted 48 sectors, wrote A/B `AdPersistV2` to `0x400` (`0x32504441`, `seq=1`), `0xA4` rebooted cleanly, Windows enumerated `usbccgp` + `HidUsb` (`Status: OK / Prob: 0`), live 20 B `01 ...` input packets and 4-ch RF rumble (`L`/`LT`) worked via `HOOK_RF_RMB`. Confirmed Windows binds `HidUsb` (not `xinputhid.sys`) to USB `045E:0B22`, motivating Mode 2 GIP.
- **Gamepad MultiV2 5-mode rumble, `HOOK_RF14`, & `is_usb_conn()` verified on hardware:** confirmed `effects: ['dual-rumble', 'trigger-rumble']` in Chrome/Edge (`type` stays `'dual-rumble'` for compatibility), direct `hidapi` `LT`/`RT`/`OFF`, `max(L, R)` mirroring in `RUMBLE_MIRROR_TRIG` (`mode = 1`), and solid white USB LED when the physical switch is in `BT` (`RAM_BOOT_MODE == 1`, active USB detected via `0x20009B28 == 3 || 0x20009B1C == 3` rather than VBUS `0x200097CA`).
- **Windows `dc1-controller.inf` & adapter static RE (`diag_ad_gip*.py`, `diag_ad_all.py`):** confirmed `dc1-controller.inf` matches `02EA`, `0B00`, `0B12`, and `USB\MS_COMP_XGIP10` (`UpperFilters = xboxgip`, parent binding without `usbccgp`), 64 B EP1/EP2 buffers (`0x2000C898` / `0x2000C818`), 100 ms EP1 watchdog (`0x20008514`), MS OS 1.0 (`"MSFT100"` / vendor `0x90` @ `0x2FD60`, `"XUSB10"` @ `0x2FD28`), and unaligned `+1` `rf14` caller (`0x2000235A`).

## Hardware Session (22.12.2026) — Mode 2 GIP Bring-Up, `xboxgip.sys` Rate Limit & EP0 RE

- **Composite `2DC8:206A` GIP retired (BSOD `0x0000007E` / `0xC0000005` in `Wdf01000.sys`):** `setupapi.dev.log` pinpointed the crash to `Start: USB\VID_2DC8&PID_206A&MI_00` (`dc1-controller.inf`, `XboxComposite`). `dc1-controller.sys` must bind as a root single-interface device (`bDeviceClass = 0xFF, 0x47, 0xD0`, `045E:02D1`, `32 B` cfg); `0xFFA0` remains reachable in `IDLE` (`2DC8:207D`).
- **EP1 100 ms watchdog (`0x20008514`) & `IDLE 207D` mode guard (`0x20008294`):** confirmed `0x20008294` (`3` = active, `5` = `IDLE 207D`) and moved `*RAM_EP1_WD = 0` unconditionally to the end of `ad_gip_tick()` (fixing repeated USB disconnect/reconnect loops in `ACTIVE`). Also confirmed `0x05 0x01` Sleep handling and `HOOK_VAL` `20 -> 8 B` fix.
- **Native GIP `045E:02D1` verified on hardware (`HID\VID_045E&PID_02FF&IG_00`, `XInputGetState(0) == 0`, `trigger-rumble` + mode hotkey OK):**
  - `gip_announce_payload` bumped to FW `3.0` to avoid Windows `(VID, PID, FW)` metadata caching.
  - Added canonical fragmented `cmd=0x04` metadata (`198 B`, 5/6-byte headers without `0x80` bit on `pkt[3]`, plus 0-byte terminator `04 B0 seq 00 C6 01`) including the `[MS-GIPUSB]` **PC USB Security Opt-Out GUID** (`7a34ce77-7de2-45c6-8ca4-0042c08bd94a`) so `xboxgip.sys` clears `cmd=0x06` without hardware crypto.
  - Replaced `input_dirty`/`guide_dirty` flags with `volatile` `rf_seq`/`sent_seq`/`guide_sent` snapshot + `gip_peek_seq()`.
- **Polling rate root cause isolated (`XInputGetState(0)` measurements):**
  - Stock XInput (`2DC8:2069`, `xusb22.sys`): **1000 Hz**, 3/3 runs `final=(0, 0)`, no gaps.
  - GIP `bInterval = 1` (1000 Hz): consistent bursts of **8 packets @ 1 ms + 8–9 ms gap** per `~15.6 ms` Windows tick, dropping release frames (`LT_ram=0 RT_ram=0` and `rf_seq=208 sent_seq=208` in adapter RAM while Windows held `LT=8/11/31`).
  - GIP `bInterval = 2` (500 Hz): occasional tick jitter dropped 2–4 slots (`2.4% loss`, stuck `RT=4%`).
  - GIP `bInterval = 1` + `>= 3 ms` pacing (~333 Hz, current rollback in `csrc/adapter_v2.c`): steady `3.0 ms` steps, 3/3 runs `final=(0, 0)`. Browser tester `~30% loss` is synthetic (power-of-two `2.0 ms` grid).
- **Read-only EP0 HID Class RE (`firmware/3c_plus_ad.elf`):** identified exact 8-byte active-ISR hook sites for **Adapter v2.2** (clean DInput `2DC8:206B` + PID `0x0F` as Mode 1, DualSense `054C:0CE6`/`0DF2` as Mode 3): `HOOK_CLASS @ 0x20002A74`, `HOOK_EP0_OUT @ 0x2000293A` (`0x2F7EC[0]`), and `HOOK_EP0_IN @ 0x200028BA` (`0x2F804` confirmed to be EP1..EP4 IN, not EP0). Recorded in `docs/PROTOCOL.md`.

## Adapter v2.1 — 3-Mode Composite USB Xbox GIP (`2DC8:206A`: `MI_00=XGIP10` + `MI_01=0xFFA0`) & Mode Hotkey

- **Firmware (`csrc/link_ad_v2.ld`, `csrc/hooks_ad_v2.S`, `csrc/adapter_v2.c`, `csrc/build_ad_v2.py`):**
  - Expanded to 10 hooks: `HOOK_BOOT (0x2000265C)`, `HOOK_MSOS (0x20002864)`, `HOOK_EP0 (0x20002AE2)`, `HOOK_SETCFG (0x20002C8C)`, `HOOK_RESET (0x20002E2E)`, `HOOK_USB (0x2000348A)`, `HOOK_VAL (0x20003894, before len==20 check)`, `HOOK_LOOP (0x20003B84)`, `HOOK_EP2 (0x20003BA6, before stock 01 03 check)`, and `HOOK_IN (0x20003CDA)`.
  - Switched **Mode 2 (`usb_mode = 2`)** to **Composite USB Xbox GIP (`2DC8:206A`, `bDeviceClass = 0x00`, `64 B` cfg)**: `MI_00` (`FF/47/D0`, MS OS `XGIP10` → `dc1-controller` + `xboxgip.sys`, EP `0x02`/`0x81` 64 B) + `MI_01` (Vendor HID `0xFFA0`, HID desc at `usb_cfg_gip + 41`, stock 33 B Report Map at `0x0002FC5C`, `*RAM_EP3_READY = 3`, EP `0x83`/`0x03` 64 B) so `--adapter`, `--via-24g`, and `flash.html` stay accessible while playing. `gip_announce_payload` retains `045E:02D1` inside the GIP `0x02` wire frame. Windows 11 (`10.0.26100`) `usbccgp` + `MS_COMP_*` split verified empirically against stock `2DC8:2069` (`USB\COMPOSITE` parent, `MI_00` `USB\MS_COMP_XUSB10`, `MI_01` `HidUsb`).
  - GIP state machine: `0x02` Announce (32 B, clears 100 ms EP1 watchdog `0x20008514` while not `ACTIVE`), `0x01` ACK (13 B), `0x05 0x00`/`0x01`/`0x04` Power On / Sleep / Off (`GIP_ST_SLEEP`, clears dirty flags, sends 9 B stop-rumble on RF ch `2`), `0x07` Guide (6 B), `0x20` Input (18 B, 10-bit triggers, Y-up sticks centered at `0x8000` on boot), `0x09` 4-channel rumble (`buf[4] == 0x00` check) forwarded as `[0x03, ...]` over RF ch `2`, `IDLE 207D` bootloop guard (`RAM_USB_MODE` @ `0x20008294 != 3` resets GIP state/queues/dirty flags without touching EP1 or `rx_log`), and `GIP->rx_log[8]` at `0x2000E028` (64 B `GipState` at `0x2000E000`; `0x2000D9D8` is the unused `_sbrk` heap base).
  - Preserved Mode 1 `<= 9 B` length clamp when forwarding `[0x03, ...]` OUT reports over RF ch `2`.
  - Hardened hooks/edge cases: explicit `li s5, 0` in `ad_ep0_trampoline` on `a5 >= 0`; alignment-safe `4× lbu` + single aligned `sw` in `ad_input_dispatch` (stock caller `0x2000235A` passes `a4 + 1`); `ad_on_set_config()` checks `*RAM_EP0_LEN != 0` so `SET_CONFIGURATION(0)` stays `GIP_ST_OFF`.
  - Added on-gamepad mode-switch hotkey (`Menu + LB + RB + A/B/X`, exact mask `0x4623FFFFu`, held 800 ms → `0/1/2` saved to A/B `0x400`/`0x500`, 80 ms grip pulse on RF ch `2`, wait for release → latch `hotkey_state = 4` and trigger `TMOS event 4`). Skips DataFlash write when `tgt == g_ad.cfg.usb_mode`; latches `hotkey_state = 3` on save failure (no rumble, no reboot, no retry loop until buttons are released).
  - **Footprint (48 sectors, `0x30000`):** `TAIL 5270/19964 B (26.40%)` (`0x00031200..0x00032696`), `RAM_STATE 16/16 B @ 0x20008140`.
  - **Bugfix (`HOOK_VAL` `20 -> 8 B`):** shrinking `HOOK_VAL` at `0x20003894` from `20 B` to `8 B` in `csrc/link_ad_v2.ld` and `csrc/build_ad_v2.py` stops `c.nop` padding from overwriting `0x200038A4` (`seqz a0, a0`), which the stock EP3 (`if1` Vendor HID) branch jumps to from `0x200038BE` (previously causing all EP3 IN replies for `--adapter` and `--via-24g` to be silently dropped). Added EP3 `0x2000388C` regression check in `tests/test_adapter_sim.py`.
- **Patcher, Host & UI (`patch_adapter.py`, `core/flasher.py`, `core/config_proto.py`, `flash.html`):**
  - Updated all 10 stock hook signatures in `apply_adapter_v2()` (verified byte-for-byte against `Ultimate_3C_Plus_Adapter_r79_V1.02.dat`).
  - Added `0x206A` to `RUNTIME_PIDS` and `flash --auto-boot` (`0x2069` target) in `core/flasher.py`, to `open_24g_adapter()` (`allow_idle` true/false) and `AD_MODE_NAMES[AD_MODE_GIP]` (`"Composite USB Xbox GIP (2DC8:206A)"`) in `core/config_proto.py`, and to `AD_MODE_NAMES[2]`, `<option value="2">`, both `filters` arrays, and `isAdVidPid` in `flash.html` (plus updated CLI/help strings).
  - Added `AD_MODE_XINPUT`, `AD_MODE_HID0B22`, `AD_MODE_GIP`, and `AD_MODE_NAMES` in `core/config_proto.py`, updated `DeviceInfo.profile_name`, `read_adapter_config`, `set_adapter_mode`, `info`, and `ad-mode` (`choices=("xinput", "0b22", "gip", "0", "1", "2")`, `--share-star` rejected outside `0b22`).
  - Added Mode 2 `<option>`, `AD_MODE_NAMES[2]`, `0..2` validation, adapter-aware `2DC8:2068` BOOT PID prompt (`btn-hid-enter-boot`), and updated A/B `0x400`/`0x500` + hotkey hint in `flash.html`.
- **Tests (`tests/test_adapter_sim.py`, `tests/test_flasher.py`, `tests/test_flash_html.mjs`):**
  - Updated entry points to `0x20003894`/`0x20003BA6`, added `RAM_USB_MODE=3` in `call_set_config()`, updated Mode 2 descriptors to `2DC8:206A` (`64 B` cfg, `0x21`/`0x22` on `widx=1`, `*RAM_EP3_READY == 3`, STALL checks on `widx=0` / `widxh != 0`), plus edge-case simulation tests (unaligned `rf14` under `strict_align`, `SET_CONFIGURATION(0)`, `HOOK_MSOS` Mode 0/2, `0x02`/`0x01`/`0x05 0x00`/`0x05 0x01`/`0x05 0x04` sleep + stop-rumble/`0x0A`/`0x07`/`0x20`/`0x09` valid & `buf[4] != 0` + E2E MultiV2, `IDLE 207D` `RAM_USB_MODE=5` reset preserving `rx_log`, hotkey same-mode skip, extra-button `Y` rejection, `df_erase` failure latch, `hotkey_state = 4` reboot latch, `HOOK_RESET`).
  - Added `2DC8:206A` interface-filtering checks in `tests/test_flasher.py` and updated `AD_MODE_NAMES[2]` expectation in `tests/test_flash_html.mjs`.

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
