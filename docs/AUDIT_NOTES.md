# Code Audit Notes (Pending Items)

This document tracks **remaining open items**, Stage 5 hardware checks, and intentional architectural boundaries. All resolved bugs and hardware-verified gamepad fixes have been moved to [CHANGELOG.md](../CHANGELOG.md). It is referenced from [README.md](../README.md), [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md), and [TESTING.md](TESTING.md).

> **Tags:**
> - ``[Stage 5: adapter]`` — open work / hardware validation for the 2.4G adapter (`Ultimate_3C_Plus_Adapter_r79_V1.02.dat`).
> - ``[Boundary — not a bug]`` — intentional architectural limit or accepted trade-off, not a defect.

## 1. Remaining Open Items — Stage 5 (2.4G Adapter)

1. **`[Stage 5: adapter]` Adapter stock recovery (Gate A):** BOOT PID is confirmed as **`2DC8:2068` (`8BitDo 81HLR Boot`)**, `cmd 0x50` enters BOOT directly from `2DC8:207D`, and `core/flasher.py` now enforces `DAT_TO_BOOT_PID` (`0x2066 -> 0x2065`, `0x2069 -> 0x2068`). Remaining: prove repeatable stock recovery of `Ultimate_3C_Plus_Adapter_r79_V1.02.dat`.
2. **`[Stage 5: adapter]` Adapter dumps & real Flash/DataFlash limits (Gate B):** flash `ad_dumper` (`176 640 B`), dump `bootloader_ad_stock.bin` and `dataflash_ad_stock.bin`, verify aligned `stock_df_read` (`0x000107A4`) on real silicon, and check the real bootloader Flash ceiling (expected `0x70000`, which would relieve `DEAD_BLE1/2` tightness).
3. **`[Stage 5: adapter]` Atomic A/B storage for `AdConfigV1` (`csrc/adapter_v2.c`, `ad_cfg_save`):** currently erases/writes adapter page 0 directly; migrate to alternating A/B pages after analyzing the real adapter DataFlash dump.
4. **`[Stage 5: adapter]` Live `Adapter v2` bring-up (`045E:0B22`):** verify `XInput ↔ 045E:0B22` switching, live `0xA4` reboot timing (`event 4` @ `0x105E2` is statically confirmed as a full soft reboot to `SYS_ResetExecute` @ `0x20000830`), Windows MS OS string (`0xEE`) STALL behavior, independent `P1–P4`, and 4-channel rumble delivery over 2.4G (optional future addition: on-gamepad mode-switch hotkey).

## 2. Minor / Deferred Test Note

- **`tests/test_flash_html.mjs`:** does not yet cover DOM event handlers (`connectHid`, `writeConfigToDevice`, `writeAdapterMode`, `btn-hid-reboot`, `btn-hid-reset`, `btn-hid-enter-boot`). Defer DOM mocks until/unless a WebHID bootloader flasher is added to `flash.html`.

## 3. Architectural Boundaries & Accepted Decisions (`[Boundary — not a bug]`)

- **Tight Adapter v2 memory margins (`csrc/link_ad_v2.ld`):** `DEAD_BLE1` `1816/2590 B`, `DEAD_BLE2` `530/566 B` (`36 B` free), `RAM_STATE` `12/16 B` (`4 B` free).
- **Adapter v2 Mode 1 raw input forwarding (`csrc/adapter_v2.c`, `ad_build_0b22_report`):** forwards raw `rf14` axes/triggers and applies only `SHARE_STAR` (`AdConfigV1` is fixed at `8 B`). Adding `deadzone`/`INV_LY`/`INV_RY` over 2.4G is a separate future feature.
- **Synchronous Flash write in `v2_hotkey_tick` (`csrc/xbox_ble_v2.c`):** runs once per session right before reboot (`2–5 ms`); async scheduling would add complexity without benefit.
- **Single-threaded cooperative `g_v2.persist` updates (`csrc/xbox_ble_v2.c`, `persist_save`):** all MultiV2 handlers execute inside the single TMOS loop (not from ISRs); CSR IRQ-masking would also break `RV32Sim`.
- **Stale `baselineCfg` for `flags & 8` (`SAME_BDADDR`) in `flash.html`:** `0xA0` returns only `active_profile` (not boot-time `flags`), which is an accepted 6-byte protocol boundary now that profiles use isolated SNV bond pairs.
- **Accepted stock-parity / protocol compromises:** `0xAE` silent clamping (`n > 55 -> 55`, documented in [PROTOCOL.md](PROTOCOL.md)); stock `rumble_tick` `delay > 0 && loop > 0` quirk; `DInput` `orig_btns` for `0x4000`/`0x8000` (1:1 differential parity with stock `0x200037FE`); `wait_for_bootloader()` waiting until timeout on a foreign non-empty serial (prevents flashing the wrong controller); `RV32Sim` omitting IRQ/CSR/concurrency modeling.
- **Partial prefix checks in `patch_xbox_ble.py` (`0x0C6FC`, `0x003802`) and `patch_adapter.py` (`0x0A97E`):** all 6 `Adapter v2` hook slots (`0x02660` 8 B, `0x02AE6` 20 B, `0x0348E` 18 B, `0x038A0` 8 B, `0x03BC6` 20 B, `0x03CDE` 10 B) and `patch_xbox_ble.py` `HOOK_USB` (`0x0E590`, 18 B) are verified byte-for-byte; `0x0A97E` checks the entry of a dead `348 B` BLE function, and gamepad images are additionally guarded by 27 signatures plus `CS1`/`CS2`.
- **One-off helper scripts (`tools/` & `tools/archive/`):** not imported by the core project; minor quirks (hardcoded path in `archive/analyze_adapter.py`, Flash→RAM range span in `find_paddles.py`, import-time execution in `check_ad_layout.py` and several archive scripts) are left alone.
