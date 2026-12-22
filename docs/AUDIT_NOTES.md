# Code Audit Notes (Pending Items)

This document tracks **remaining open items**, Stage 5 hardware checks, and intentional architectural boundaries. All resolved bugs and hardware-verified gamepad fixes have been moved to [CHANGELOG.md](../CHANGELOG.md). It is referenced from [README.md](../README.md), [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md), and [TESTING.md](TESTING.md).

> **Tags:**
> - ``[Stage 5: adapter]`` — open work / hardware validation for the 2.4G adapter (`Ultimate_3C_Plus_Adapter_r79_V1.02.dat`).
> - ``[Boundary — not a bug]`` — intentional architectural limit or accepted trade-off, not a defect.

## 1. Remaining Open Items — Stage 5 (2.4G Adapter)

1. **`[Stage 5: adapter]` Live `Adapter v2.1` Mode 2 composite GIP bring-up (`2DC8:206A`: `MI_00=XGIP10` + `MI_01=0xFFA0`) & hotkey:** verify `XInput ↔ 045E:0B22 ↔ 2DC8:206A` switching (via `0xA2`/`0xA4` and via `Menu + LB + RB + A/B/X` 800 ms hotkey), `usbccgp.sys` split (`MI_00` `dc1-controller` + `xboxgip.sys` with WGI `trigger-rumble` at 1000 Hz + `MI_01` `HidUsb` `0xFFA0` live during play; `0x02`/`0x01`/`0x05`/`0x0A`/`0x07`/`0x20`/`0x09`, checking `GIP->rx_log[8]` @ `0x2000E028` via `0xAE`), and then follow-up upgrade to `045E:0B00` (fragmented `0x04` descriptor + independent `P1–P4`).
   *(Already **verified on adapter hardware**: Gate A stock recovery `gate_a_ad_stock.log`, Gate B `ad_dumper` + `backups/bootloader_ad_stock.bin` (`0x0000..0x2DA8`, Flash ceiling `0x6000..0x70000`, no HW BOOT button) + `backups/dataflash_ad_stock.bin` (`0x400..0xF00` empty, `0x000107A4` alignment OK), 48-sector `0x30000` flash acceptance, A/B `AdPersistV2` @ `0x400` `seq=1`, live `0xA4` reboot, and Mode 1 `045E:0B22` `usbccgp`/`HidUsb` enumeration + 20 B input + 4-ch RF rumble `L`/`LT`.)*

## 2. Minor / Deferred Test Note

- **`tests/test_flash_html.mjs`:** does not yet cover DOM event handlers (`connectHid`, `writeConfigToDevice`, `writeAdapterMode`, `btn-hid-reboot`, `btn-hid-reset`, `btn-hid-enter-boot`). Defer DOM mocks until/unless a WebHID bootloader flasher is added to `flash.html`.

## 3. Architectural Boundaries & Accepted Decisions (`[Boundary — not a bug]`)

- **Adapter v2.1 memory layout (`csrc/link_ad_v2.ld`):** 48-sector build (`0x30000` / `196 608 B`) uses `TAIL` `5270/19964 B` (`26.40%`), `RAM_STATE` `16/16 B` @ `0x20008140`, and `GipState` (`64 B`) at `0x2000E000` (`0x2000D9D8` is the unused `_sbrk` heap base with ptr @ `0x20008238`; stock app code has zero callers into `malloc`/`_sbrk_r` at `0x2EE50..0x2F7E0`, `sp` starts at `0x20020000`).
- **Adapter v2.1 Mode 1/2 raw input forwarding (`csrc/adapter_v2.c`):** forwards raw `rf14` axes/triggers (`deadzone`/`INV_LY`/`INV_RY` are already applied on the gamepad side by MultiV2 `HOOK_RF14`) and applies only `SHARE_STAR` in Mode 1 (`AdConfigV1` is fixed at `8 B`).
- **Synchronous Flash write in `v2_hotkey_tick` (`csrc/xbox_ble_v2.c`):** runs once per session right before reboot (`2–5 ms`); async scheduling would add complexity without benefit.
- **Single-threaded cooperative `g_v2.persist` updates (`csrc/xbox_ble_v2.c`, `persist_save`):** all MultiV2 handlers execute inside the single TMOS loop (not from ISRs); CSR IRQ-masking would also break `RV32Sim`.
- **Stale `baselineCfg` for `flags & 8` (`SAME_BDADDR`) in `flash.html`:** `0xA0` returns only `active_profile` (not boot-time `flags`), which is an accepted 6-byte protocol boundary now that profiles use isolated SNV bond pairs.
- **Accepted stock-parity / protocol compromises:** `0xAE` silent clamping (`n > 55 -> 55`, documented in [PROTOCOL.md](PROTOCOL.md)); stock `rumble_tick` `delay > 0 && loop > 0` quirk; `DInput` `orig_btns` for `0x4000`/`0x8000` (1:1 differential parity with stock `0x200037FE`); `wait_for_bootloader()` waiting until timeout on a foreign non-empty serial (prevents flashing the wrong controller); `RV32Sim` omitting IRQ/CSR/concurrency modeling.
- **Partial prefix checks in `patch_xbox_ble.py` (`0x0C6FC`, `0x003802`) and `patch_adapter.py` (`0x0A97E`):** all 10 `Adapter v2.1` hook slots (`0x02660` 8 B, `0x02868` 20 B, `0x02AE6` 20 B, `0x02C90` 8 B, `0x02E32` 8 B, `0x0348E` 18 B, `0x03898` 8 B patch / 20 B sig, `0x03B88` 10 B, `0x03BAA` 8 B, `0x03CDE` 10 B) and `patch_xbox_ble.py` `HOOK_USB` (`0x0E590`, 18 B) are verified byte-for-byte; `0x0A97E` checks the entry of a dead `348 B` BLE function (dumper profile), and gamepad images are additionally guarded by 27 signatures plus `CS1`/`CS2`.
- **One-off helper scripts (`tools/` & `tools/archive/`):** not imported by the core project; minor quirks (hardcoded path in `archive/analyze_adapter.py`, Flash→RAM range span in `find_paddles.py`, import-time execution in `check_ad_layout.py` and several archive scripts) are left alone.
