# Code Audit Notes (Pending Items)

This document tracks **unresolved** code-review findings, deferred work, architectural boundaries, and hardware-validation items. All resolved fixes have been moved to [CHANGELOG.md](../CHANGELOG.md). It is referenced from [README.md](../README.md), [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md), and [TESTING.md](TESTING.md).

> **Tags (do not touch before hardware arrives):**
> - ``[Deferred: hardware]`` — intentionally postponed until real hardware dumps / Gate B–C results exist.
> - ``[Boundary — not a bug]`` — architectural/resource limit or separate future feature, not a defect.
> - ``[Hardware check: Gate B/C]`` — physical-device verification checklist item, not a confirmed bug.

## 1. Firmware (`csrc/`)

- **`[Deferred: hardware]` Non-atomic DataFlash page-0 write on Adapter v2 (`csrc/adapter_v2.c`, `ad_cfg_save`):** still erases/writes adapter page 0 directly; deferred to Stage 5 alongside real adapter DataFlash dump analysis.
- **Blocking flash write in profile hotkey (`csrc/xbox_ble_v2.c`, `v2_hotkey_tick`):** saves `PersistV2` synchronously inside the report path on tick `120`, plays gain-scaled tactile rumble feedback, then waits in state `0xFE` until all hotkey buttons (`0x3C11`) are released before scheduling TMOS event `0x2000` (`tmos_action = 2`, `160` ticks / `100 ms`). Only the blocking erase/write latency remains.
- **Verified on USB / open on 2.4G (`0xA4` reboot):** USB `0xA4` (`event 0x2000`, `tmos_action = 2`, `80` ticks / `50 ms` → `0x000139D8` → `SYS_ResetExecute @ 0x20000876`) is confirmed clean on hardware without entering `BOOT`. Verify `50 ms` timing over the 2.4G RF tunnel during adapter bring-up.
- **`[Boundary — not a bug]` Tight Adapter v2 memory margins (`csrc/link_ad_v2.ld`):** `DEAD_BLE1` is `1816/2590 B`, `DEAD_BLE2` is `530/566 B` (`36 B` free), and `RAM_STATE` is `12/16 B` (`4 B` free).
- **Windows `Problem : 10` (`NtStatus: 0xC0110004`, `HIDP_STATUS_USAGE_NOT_FOUND`) — fix pending hardware verification:** `0x0F:0x97` changed from `75 01 95 04` (`ButtonCaps`) to `75 04 95 01` (`ValueCaps`) plus padding, and `HOOK_GATT`/`HOOK_RPTM` hide `0x2A22`/`0x2A32`/Feature `48` (registered attrs `26 -> 18`, Feature `48` entry `mode = 0`) in both MultiV2 and v1. Confirm on live hardware after re-flashing the 56-sector build.
- **`[Boundary — not a bug]` Adapter v2 Mode 1 raw input forwarding (`csrc/adapter_v2.c`, `ad_build_0b22_report`, `L215-258`):** forwards raw `rf14` axes/triggers and applies only the `SHARE_STAR` flag (`AdConfigV1` is fixed at `8 B`). Adding MultiV2 `deadzone`, `INV_LY`, or `INV_RY` over 2.4G is a separate future feature, not a bug.
- **`[Hardware check: Gate B/C]` Adapter v2 on-device verification (`csrc/adapter_v2.c`):** `stock_rf_enqueue` (`0x20000D44`) max payload is statically confirmed as `64 B` (`71 B` stride − `7 B` header, so the `9 B` `[0x03, ...]` rumble frame fits); still verify real RF delivery/timing, `0xA4` TMOS event `4` delay (`80` ticks), and `045E:0B22` USB enumeration including MS OS string (`0xEE`) STALL behavior on Windows.
- **Accepted / kept as-is:**
  - `0xAE` silent clamping of `n > 55 -> 55` with `status = 0` (MultiV2, `dumper`, `ad_dumper`, and `adapter_v2`) is explicitly documented in [PROTOCOL.md](PROTOCOL.md) (hosts use `MEM_MAX_CHUNK = 52`).
  - Stock `rumble_tick` `delay > 0 && loop > 0` quirk (first pulse 1 tick shorter than subsequent iterations) is preserved for 1:1 stock parity.
  - `DInput` `orig_btns` for digital `LT`/`RT` fallback (`csrc/xbox_ble_v2.c:804-831`) is kept as-is for 1:1 stock parity verified by the differential `test_v2_sim.py` check against stock `0x200037FE` (`HOOK_PAD` already runs prior to `build_input_report_v2` on hardware).
- **`[Boundary — not a bug]` Single-threaded cooperative `g_v2.persist` updates (`csrc/xbox_ble_v2.c`, `persist_save`):** all MultiV2 handlers (`usb_custom_cmd`, `v2_hotkey_tick`, `v2_bond_post_pair`, `build_input_report_v2`) run cooperatively inside the single TMOS loop (not from ISRs), so `byte_copy` into live `g_v2.persist` does not race; CSR IRQ-masking would also break `RV32Sim`.

## 2. Host Tools (`core/`)

- **`parse_hid_report_caps` nested collection scope (`core/flasher.py`):** `pick()` selects `0xFFA0` globally across collections without nested collection filtering.
- **`--auto-boot`, `enumerate_devices`, and CLI edge cases (`core/flasher.py`):**
  - The adapter BOOT PID (`0x2065`) and recovery procedure remain unverified on hardware.
  - On Linux `hidraw`, a wired USB genuine Microsoft Xbox Elite Series 2 controller (`045E:0B22`, `bus_type != 2`) with `up == 0 and ifnum == 1` can still falsely match `enumerate_devices()`.
  - When `allow_empty_serial=True` in `wait_for_bootloader()`, a *different non-empty* serial polls until `deadline` and then raises `RuntimeError` by design to avoid selecting an unrelated device.
  - `finish()` raises `TimeoutError` if the device reboots silently without replying or raising `OSError`.

## 3. Patchers & Helper Scripts

- **Partial hook-slot signatures (`patch_xbox_ble.py`):** verifies only the first 2–4 bytes of some overwritten slots (`0x0C6FC`: 2/44 B, `0x003802`: 2/614 B, `0x0E590`: 4/18 B).
- **Partial hook-slot signatures (`patch_adapter.py`):** several hook-slot signatures check only prefixes (`0x0A97E`: 4 B, `0x02660`/`0x038A0`: 8 B, `0x03CDE`: 10 B, `0x02AE6`/`0x03BC6`: 20 B).
- **Helper script minor issues (`tools/`):** `tools/archive/analyze_adapter.py` (`L10`) hardcodes `firmware/3c_plus_ad.bin`; `tools/find_paddles.py` (`L131`) spans across the Flash-to-RAM gap when `extra` mixes Flash and `0x2000xxxx` addresses; `tools/archive/re_adapter_details.py`, `tools/archive/re_adapter_packets.py`, `tools/archive/re_gp_24g.py`, `tools/archive/check_prereqs.py`, and `tools/check_ad_layout.py` execute file reads and print output at import time.

## 4. Browser WebHID Client (`flash.html`)

- **Unverified `0x50` delay:** `btn-hid-enter-boot` waits `150 ms` after `0x50` without reading an ACK.
- **Stale `baselineCfg` on reconnect:** in `connectHid()`, `baselineCfg.ble_profile` is updated from `0xA0`, but `flags & 8` and `led_mode` come from persisted DataFlash (not active boot values), so the `needsReboot` badge can falsely show `"Применится на лету"` if they were changed earlier without rebooting.

## 5. Hardware, Simulator & Test Boundaries

- **`[Hardware check: Gate B]` CH585 DataFlash alignment on real silicon:** `0xAE` in `xbox_ble_v2.c`, `dumper_0xae.c`, and `adapter_v2.c` rounds `(off, n)` to 4-byte boundaries into 4-byte-aligned buffers, and both `RV32Sim` and `AdapterEnv` mocks assert `(off & 3) == 0`, `(dst & 3) == 0`, and `(n & 3) == 0`. Confirm on real hardware that `stock_df_read` (`0x000141C6` gamepad / `0x000107A4` adapter) reads cleanly with the aligned wrappers (including tail reads near `0x8000`).
- **`[Hardware check: Gate C]` Hotkey hold-rate calibration (`csrc/xbox_ble_v2.c`):** confirm the actual `build_input_report_v2` call rate on hardware (with and without an active BLE connection) so `120` ticks matches the intended ~1–1.5 s hold duration.
- **`[Deferred: hardware]` `[Boundary — not a bug]` IRQ / CSR / concurrency in `RV32Sim`:** not modeled by the Python simulator, and cannot be faithfully emulated without NVIC, BLE radio, and ROM models.
- **Remaining minor test-suite gap (`tests/`):** `tests/test_flash_html.mjs` does not cover the DOM event handlers (`connectHid`, `writeConfigToDevice`, `writeAdapterMode`, `btn-hid-reboot`, `btn-hid-reset`, `btn-hid-enter-boot`).
