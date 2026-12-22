# Project Roadmap

This roadmap records the intended evolution of the firmware and its ecosystem in linear execution order. Items here are **proposed work**, not claims about current functionality. There are no fixed dates; progression is controlled by verification gates.

For the present implementation, see [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md). For acceptance procedures, see [TESTING.md](TESTING.md).

## Status vocabulary

- **Done:** code exists and has the indicated host/simulator coverage; hardware status is stated separately.
- **In progress:** active design or implementation work.
- **Blocked by hardware:** cannot be accepted until a physical device test answers the relevant question.
- **Proposed:** an intended direction that still requires design, implementation, and tests.
- **Deferred:** deliberately not part of the immediate safety-critical path.

## Current position

Already implemented and simulator-checked (**Done** on host/simulator):

- fixed stock-size v1 `0B13`, `0B22`, and `dumper` (`0xAE`, `209 920 B`, BLE untouched) patches;
- MultiV2 (`0x38000`, 56 full sectors, `APP_FLASH_END = 0x70000`): DInput / `0B13` / `0B22`, atomic A/B `PersistV2` (`0x400`/`0x500`, page 0 untouched) with per-profile `bd_addr[3][6]` & legacy migration, 3 isolated SNV bond pairs (`0x7E00/7D00`, `0x7C00/7B00`, `0x7A00/7900`) + `HOOK_WIPE` (`0x13692 -> 0x14C3E`), `v2_bond_post_pair` failure guard & first-pair `BD_ADDR` persistence fix, `HOOK_MFG` (`"Microsoft"` with `s1 = maxLen` clamp), `HOOK_GATT`/`HOOK_RPTM` (18 attrs, Feature 48 `mode=0`), `0x0F:0x97` `75 04 95 01` fix, BT-only white LED profile blink → TMOS `0x2000` preset `4/16` (plus immediate `0xA2`/`0xA3` recovery from `LED_OFF` and `stop_rumble()` on `RUMBLE_OFF`/zero-gain), `HOOK_DISC` (`0x13` ×4→off, `0x15` off, other reasons incl. `0x08` resume & reset `disc_streak`) + `HOOK_BLE_CONN`, gain-scaled hotkey tactile rumble, USB `if1` (`0xA0..0xA4`, `0xAE` with wraparound/`0x8000` bounds), RF ch `2` 4-channel and XInput gain/`RUMBLE_OFF` rumble hook (`HOOK_RF_RMB`), SRAM-resident paddle-remap helper (`HOOK_PAD` / `v2_paddle_remap` + `.input_rodata`, chaining prevented via `orig_btns`), exact-center Y inversion (`0x8000 -> 0x8000`), and DataFlash failure-matrix tests;
- four-channel BLE rumble (Xbox `0x03` and DInput `0x05`), paddles, Share, deadzones, Y inversion, profile hotkeys, and LED controls;
- 2.4G adapter stock-size `0xAE` dumper (`ad_dumper_blob.json`) and switchable Adapter v2 (`ad_v2_blob.json`: `2DC8:2069` XInput / `045E:0B22` USB HID Elite 2, `AdConfigV1`, `0xA0..0xA4`, `0xAE`, and E2E GP↔AD paddle & 4-ch RF rumble simulator tests);
- `r79` container tools, safety-constrained HID flasher (`core/flasher.py`), `ConfigV1`/`AdConfigV1` host protocol (`core/config_proto.py`) with `--via-24g` wireless tunnel and `--adapter ad-mode` support, interim browser WebHID client (`flash.html`), static RE of the 2.4G adapter (`Ultimate_3C_Plus_Adapter_r79_V1.02.dat`), and unified build/patch/test runner (`verify.py --check-blobs`, 18 steps).

Hardware-verified on gamepad (**Done** on physical hardware):

- **Gates A–C (complete on gamepad):** repeatable stock recovery, `dumper` (`0xAE`), `bootloader_stock.bin` (`24 576 B`) and `dataflash_stock.bin` (`4 096 B`) dumps, real bootloader acceptance of 52- and 56-sector `MultiV2` (`0x38000` / `229 376 B`, `APP_FLASH_END = 0x70000`, `r79` parity through at least 63 sectors), and `OP_FINISH` ACK;
- Windows `HID\...&IG_00` (`Status: OK / Prob: 0 / 0x00000000`, `XInput slot: 0`, 4-ch `hidapi`), iOS `0B13` without warnings, isolated `Windows 0B22 ↔ iPhone 0B13 ↔ DInput` switching, `0xA2` DataFlash preservation, `0xA4` soft reset on both USB and the 2.4G RF tunnel (`2.4G reboot OK`), unaligned `0xAE` tail read at `0x7FFD` (`ffffff`), `BD_ADDR` reconnect, `HOOK_DISC`, `HOOK_RCURVE` (`0x0001514E -> 0x00014FEC`), and hotkey hold rate (`120` ticks).

- **MultiV2 extras (hardware-verified):** 5-mode rumble engine (`0..4`, `max(L, R)` mirroring in modes `1/3/4` when `(lt | rt) == 0`, softened proportional kick `45..80%`), `HOOK_RF14` (2.4G/USB deadzone & Y-invert), Web Gamepad API `effects: ['dual-rumble', 'trigger-rumble']` on BLE `0B22`, direct `hidapi` `LT`/`RT`/`OFF`, and `is_usb_conn()` USB LED fix (BT switch + USB cable).
- **Stage 5 (2.4G adapter — Gates A–B & Mode 1 done on hardware):** repeatable stock recovery (`gate_a_ad_stock.log`), `ad_dumper` + `bootloader_ad_stock.bin` (`0x0000..0x2DA8`, Flash ceiling `0x6000..0x70000`, no hardware BOOT button) + `dataflash_ad_stock.bin` (`0x400..0xF00` empty), 48-sector (`0x30000`) flash acceptance, A/B `AdPersistV2` (`0x400`, `seq=1`), live `0xA4` reboot, and Mode 1 `045E:0B22` USB enumeration (`HidUsb`, 20 B input, 4-ch RF rumble L/LT).

Still open on hardware (**In progress**):

- **Stage 5 Priority 1 (finish Mode 2 GIP thoroughly first):** implement smart **`444 Hz` (`2, 2, 2, 3 ms` @ `bInterval = 1`) + `settle_pending` (12 ms)** pacing (see [PROTOCOL.md](PROTOCOL.md#planned-mode-2-completion-priority-1--before-adapter-v22-ep0--dinput--dualsense)), then upgrade Mode 2 from `045E:02D1` to **`045E:0B00` (Xbox Elite Series 2 GIP)** for independent **`P1–P4` paddles** and audited **4-channel vibration (`0x09`)** (composite `2DC8:206A` remains retired after `Wdf01000.sys` BSOD).
- **Stage 5 Priority 2 (Adapter v2.2 — EP0 HID hooks, clean DInput Mode 1, DualSense Mode 3):** add `HOOK_CLASS`/`HOOK_EP0_OUT`/`HOOK_EP0_IN` in `3c_plus_ad.elf` (mapped in [PROTOCOL.md](PROTOCOL.md#ep0-hid-class-hook-analysis-3c_plus_adelf-read-only-re)), rework Mode 1 into clean `2DC8:206B` DInput (`1000 Hz`, `P1–P4` as `Button 16..19`, full PID `0x0F` native FFB/rumble), and add Mode 3 DualSense (`054C:0CE6` / optional `054C:0DF2` Edge via `AdConfigV1.flags` bit, `1000 Hz`, live `0xFFA0`, Feature `0x05`/`0x09`/`0x20`, Output `0x02` trigger mapping).
- *(Linux/macOS interoperability is hypothetical/expected, not yet tested on hardware.)*

The stages below are ordered so all host-verifiable work finishes cleanly before hardware bring-up, and all risky firmware expansions wait for real bootloader proof.

---

## Stage 1 — Verification, Core Finalization & Day-1 Safety Prep

*Status: **Done** on host/simulator. All five work items and exit criteria are complete, including the stock-size `0xAE` dumper, `--check-blobs`, and explicit device selection. Physical validation remains in Stage 3.*

### Goals

- Close remaining simulator, descriptor, and host-tool robustness gaps.
- Stabilize `core/` APIs so CLI and GUI share one implementation without rework.
- Prepare a stock-size recovery/dump fallback before touching real hardware.

### Work items

1. **HID descriptor semantics:** add full semantic validation (Usage Page, Usage order, Logical/Physical Min/Max, field flags, padding, bit offsets, and Output fields) with independent golden checks across all four Report Maps (v1 `0B13`/`0B22`, v2 RAM-assembled `0B13`, and v2 `0B22`).
2. **Source-to-blob parity:** add a verification mode (in `verify.py` / CI) that compiles `csrc/` into fresh ELF sections and verifies byte-for-byte parity against `patches/ble_blobs.json` and `patches/ble_v2_blob.json`.
3. **Simulator & flasher hardening:**
   - expand fixed RV32/WCH instruction vectors using vendor/LLVM-derived encodings rather than encoder/decoder self-oracles;
   - model additional callback continuations and investigate IRQ-safety checks for USB config, BLE rumble, and hotkeys;
   - cover short HID reads/writes, stale/wrong ACK frames, disconnects, and `OP_FINISH` early-reboot behavior.
4. **Core API & device selection:**
   - add explicit device selection by stable path/serial identifier in `core/flasher.py` and `core/config_proto.py`; never silently pick `devs[0]` when multiple compatible devices are present;
   - expose structured progress, error, and device-info results suitable for nonblocking background workers.
5. **Stock-size `0xAE` service dumper (`209 920 B`):** build a minimal stock-size image (stock firmware + only the `0xAE` read hook) so the real bootloader (`0x0000..0x5FFF`) and DataFlash can be dumped on Day 1 even if the bootloader rejects the 52-sector MultiV2 image.

### Exit criteria

- Checked JSON blobs are demonstrably identical to freshly compiled source.
- All four HID Report Maps pass semantic golden checks.
- Device selection and error handling in `core/` are deterministic and worker-ready.
- A stock-size `0xAE` dumper image is built and verified in `RV32Sim`.

---

## Stage 2 — Cross-Platform UI (WebHID `flash.html` or PySide6)

*Status: **Proposed** (interim browser WebHID client `flash.html` already covers USB/2.4G config, Adapter v2 mode switching, and `0xAE` dumps. Extending `flash.html` with a ~200-line JS bootloader flasher provides a zero-install cross-platform GUI without pulling in ~150 MB of Qt/PySide6; PySide6 remains an optional alternative).*

### Goals

- Build a thin PySide6 desktop application strictly on top of `core/` (zero duplicated protocol or crypto logic).
- Verify all user workflows end-to-end against emulated/mock transports before running on physical hardware.

### Planned work areas

1. **Flasher tab:** detect runtime/BOOT devices, select the exact target device, build v1 / MultiV2 / stock-dumper `.dat` from stock, copy input files to backup folder, trigger `--auto-boot`, show sector progress, and display clear rollback instructions.
2. **Configurator tab (`ConfigV1`):** BLE profile selection, paddle remaps (`PR`/`PL`/`L4`/`R4`), flags (`INV_LY`, `INV_RY`, `SHARE_STAR`, `SAME_BDADDR`), rumble mode and 4 channel gains, 4 deadzones, LED mode, JSON import/export, and explicit reboot prompt when BLE identity changes.
3. **Service tab:** DataFlash (`0..0x1000`, including calibration `0x200..0x5FF`) and 24 KB bootloader (`0x0000..0x5FFF`) dumps via `0xAE` with progress, output path selection, SHA-256 display, and cancellation/disconnect handling.
4. **Simulator/mock test harness:** run GUI worker integration tests directly against `V2Env` (`RV32Sim`) and `MockBootloaderTransport`.

### GUI safety requirements

- All HID, crypto, and flashing operations run in nonblocking worker threads, never on the GUI thread.
- Destructive actions (flash, reset, reboot) require explicit target/image identification and confirmation.
- Timeouts, disconnects, or worker exceptions must surface actionable errors and never appear as success.
- The UI must clearly distinguish an input `.dat` copy from an actual device flash readback.

### Exit criteria

- CLI and GUI execute the same `core/` operations with no second protocol implementation.
- End-to-end GUI worker tests pass on emulated MultiV2 and mock bootloader transports.
- Common failure cases (disconnect, wrong PID, invalid JSON, bad CRC) recover cleanly without CLI intervention.

---

## Stage 3 — Hardware Bring-Up & Bootloader Truth

*Status: **Done** on gamepad hardware (Gates A–C passed, including 56-sector MultiV2, Windows `IG_00` `Status: OK / Prob: 0`, `XInput slot: 0`, 4-ch `hidapi`, iOS `0B13` without warnings, isolated `Windows 0B22 ↔ iPhone 0B13 ↔ DInput`, `0xA4` over 2.4G, `0xAE` tail `0x7FFD`, `OP_FINISH` ACK, and hotkey hold rate; Linux/macOS remain hypothetical/untested).*

### Goals

- Prove repeatable stock recovery before any custom firmware experiment.
- Dump the real bootloader and DataFlash to replace remaining assumptions with facts.
- Confirm whether the physical bootloader accepts the extended 52-sector MultiV2 image (`0x34000`).

### Work items

1. **Gate A (Stock recovery):** verify repeatable stock restore in BOOT mode with both `8BitDo_Update_Gamepad.exe` and `core/flasher.py` (including software `cmd 0x50` entry); record exact HID traces on any anomaly.
2. **Gate B (v1 + Bootloader/DataFlash dump):**
   - test one stock-size v1 profile (`0B13` or `0B22`) on real hosts;
   - flash the stock-size `0xAE` dumper (or use MultiV2 if Gate C succeeds immediately), dump the 24 KB bootloader (`0x0000..0x5FFF`) and stock DataFlash (`0x0000..0x0FFF`), and inspect real bootloader size limits, `CS2` checks, and `OP_ERASE`/`OP_WRITE` ACK rules.
3. **Gate C (MultiV2 & interoperability):**
   - test 52-sector MultiV2 (`212 992 B`) acceptance on the real bootloader;
   - verify BLE pairing, Y-axis polarity, 4-channel rumble timing, paddles, and hotkeys across Windows, Linux, and iOS/macOS;
   - verify wired USB and 2.4G non-regression;
   - dump DataFlash before and after `0xA2`/`0xA3` writes to confirm stock fields (`0..31`) and factory calibration (`0x200..0x5FF`) remain intact.
4. Record all image hashes, hardware traces, and rollback outcomes in test logs.

### Exit criteria

- Stock restore is proven repeatable.
- Real bootloader behavior, size ceiling, and `CS2` rules are documented from the actual dump.
- MultiV2 acceptance is answered definitively, with no unresolved memory-overwrite, IRQ, or ABI blockers.

---

## Stage 4 — Flash Expansion & Extended Firmware Features

*Status: **In progress** (56-sector expansion, `HOOK_MFG`, `HOOK_GATT`/`HOOK_RPTM`, `0x0F:0x97` fix, A/B `PersistV2`, isolated SNV bond pairs, white LED blink, hotkey rumble, `HOOK_RF14` deadzone/`INV_LY`/`INV_RY` for 2.4G & USB, and the 5-mode unified 4-ch rumble engine are **Done** on host/simulator; BLE Feature 48, macros, and live DInput battery remain **Proposed**).*

`APP_FLASH_END` is now `0x70000` (106 sectors / 424 KB) and MultiV2 uses `6538/19920 B` (**32.82%**) in its 56-sector `TAIL` (`13 382 B` free).

### Planned / completed features

1. ~~**Flash layout expansion:**~~ *Done (`56 sectors`, `0x38000`, `APP_FLASH_END = 0x70000`).*
2. ~~**`HOOK_MFG` (`0x000120A2`), `HOOK_WIPE` (`0x00013692`) & gain-scaled hotkey tactile feedback:**~~ *Done (`"Microsoft"` 9 B clamped by `s1 = maxLen`; full 3-profile SNV wipe; `(60 * gain) / 100` rumble).*
3. ~~**GATT cleanup & `0x0F:0x97` fix for Windows `0xC0110004`:**~~ *Done (18 attrs, Feature 48 `mode=0`, `75 04 95 01` in v1/MultiV2/Adapter v2; pending HW test).*
4. **BLE Feature Report 48 (`0x30`) configuration:** expose `ConfigV1` over the stock GATT Feature Report `48` path so settings can be changed wirelessly without USB, including framing for >32 B payloads, error handling, concurrency with USB writes, and recovery on malformed data.
5. **Macros & extended remapping:**
   - design storage format, event model, timing units, max count/length, and safe global disable before coding;
   - place macro storage in verified empty DataFlash pages **`0x600..0xC00`** (pages 6–12) or **`0xE00..0xF00`** (pages 14–15) — never colliding with `0..255`, `0x200..0x5FF`, `0x300` (OTA), `0x400`/`0x500` (`PersistV2` A/B), `0xD00`, or high SNV bond pairs (`0x7900..0x7E00`);
   - define interaction with hardware paddle remaps, independent `P1–P4` reporting, and all transport modes;
   - add host editor (CLI + UI) and tests for stuck outputs, mid-macro reboot, and invalid sequences.
6. **Live DInput battery level:** replace the constant `0xE3` in `build_input_report_v2` with the stock helper (`0x20002FD4`) after confirming its ABI and comparing charging/discharging reports on hardware.
7. **Persistence & ConfigV2 evolution:** ~~atomic A/B `PersistV2` (`0x400`/`0x500`) + isolated SNV pairs~~ *Done on MultiV2* and ~~atomic A/B `AdPersistV2` (`0x400`/`0x500`)~~ *Done on Adapter v2.1*. Keep `ConfigV1` readers compatible; introduce versioned `ConfigV2` only when new fields justify it, and never silently reinterpret `reserved`.
8. ~~**5-mode rumble engine (`rumble_mode = 0..4`) & `HOOK_RF14` (`0x200047AC`):**~~ *Done on host/simulator (pending hardware feel/regression check).* Reworked beyond the original `0..2` proposal: all rumble paths (`0x03`, `0x05`, XInput 2.4G/USB `00 08`) route through `ble_rumble_handler()` and `stock_set_rumble_4ch()` (bypassing stock `NV ID 31` / `0x200097D8`), with `v2_rumble_curve_hook()` (`HOOK_RCURVE @ 0x0001514E`) driving modes `0` (`NATIVE_4CH`), `1` (`MIRROR_TRIG`, `max(L,R)` when `LT=RT=0`), `2` (`OFF`), `3` (`TRIG_ON_PRESS`, `max(L,R)` DZ-gated), and `4` (`TRIG_PROPORTIONAL`, `max(L,R) × depth`) using `V2State.rumble_mirrored` at offset `71` (0 B extra SRAM). `HOOK_RF14 @ 0x200047AC` applies `deadzone[0..3]` and `INV_LY`/`INV_RY` to 2.4G/USB `rf14` packets before `memcmp` dedup while bypassing factory test mode (`*s3 != 0`). Flash delta: `+448 B` in `TAIL` (`6220/19920 B`), `0 B` new SRAM, `0 B` new DataFlash.

### Memory budget record (required per feature)

```text
Flash bytes added/reclaimed:
RAM bytes added/reclaimed:
DataFlash bytes and write frequency:
New hooks and ABI risk:
Bootloader size/range impact:
Regression tests:
```

Reclaiming stock factory commands (`0x36`, `0x51..0x59`) is not the default space-saving strategy.

---

## Stage 5 — 2.4G Adapter Research & Patches

*Status: **In progress** (Gates A–B, `bootloader_ad_stock.bin`/`dataflash_ad_stock.bin`, 48-sector flash acceptance, A/B `AdPersistV2`, `0xA4` reboot, `Menu + LB + RB + A/B/X` hotkey, Mode 0 `2DC8:2069` 1000 Hz, and **Mode 2 `045E:02D1` GIP** [`IG_00`, `XInputGetState(0) == 0`, `trigger-rumble`, ~333 Hz] are **Done on hardware**; next is **Adapter v2.2**: EP0 HID hooks, clean DInput Mode 1 `2DC8:206B` + PID `0x0F`, and DualSense Mode 3 `054C:0CE6`/`0DF2`).*

Target image: `Ultimate_3C_Plus_Adapter_r79_V1.02.dat` (`3c_plus_ad.bin`, see [PROTOCOL.md section 5](PROTOCOL.md#5-24g-adapter-ultimate_3c_plus_adapter_r79_v102dat-wch-ch585)).

### Research order

1. ~~Recover the adapter memory map, USB modes (`2DC8:2069` / `2DC8:207D`), and RF↔USB bridge (`route = 0x80` tunnel).~~ *(Done statically; documented in `PROTOCOL.md`.)*
2. ~~Validate container/checksum handling, establish stock recovery (`2DC8:2068`, `cmd 0x50` from `2DC8:207D`, `gate_a_ad_stock.log`), and dump `bootloader_ad_stock.bin` / `dataflash_ad_stock.bin` (`ad_dumper`, `gate_b_ad_dumper.log`).~~ *(Done on hardware; Flash ceiling `0x6000..0x70000`, no HW BOOT button.)*
3. ~~Expand Adapter v2 to 48 sectors (`0x30000`), migrate to A/B `AdPersistV2` (`0x400`/`0x500`), verify Mode 1 `045E:0B22`, and bring up Mode 2 GIP on Windows.~~ *(Done on hardware: `2DC8:206A` composite BSOD'd `Wdf01000.sys` and was retired; single-interface `045E:02D1` with 198 B `0x04` metadata + Opt-Out GUID works with `trigger-rumble` and hotkey, capped at ~333 Hz by `xboxgip.sys` ~8 pkts / 15.6 ms burst drop; Mode 0 `2DC8:2069` verified at 1000 Hz.)*
4. ~~Read-only RE of `firmware/3c_plus_ad.elf` EP0 HID Class / OUT / IN hooks.~~ *(Done: `HOOK_CLASS @ 0x20002A74`, `HOOK_EP0_OUT @ 0x2000293A`, `HOOK_EP0_IN @ 0x200028BA`; documented in `PROTOCOL.md`.)*
5. **Priority 1 — Finish Mode 2 GIP cleanly (`045E:02D1` → `045E:0B00`):**
   - Implement & HW-verify **`444 Hz` pacing (`2, 2, 2, 3 ms` @ `bInterval = 1`) + `settle_pending` (12 ms)** (fallback matrix `429 Hz` `2,2,3` / `389 Hz` `7/18 ms` / `333 Hz` `3,3,3` documented in [PROTOCOL.md](PROTOCOL.md#planned-mode-2-completion-priority-1--before-adapter-v22-ep0--dinput--dualsense)).
   - Source a verified `045E:0B00` (Xbox Elite Series 2 GIP) `cmd=0x04` descriptor + extended `0x20` input layout from `xone` / `SDL` / real capture (never guess by memory), keep PC USB Security Opt-Out GUID, bump FW version, wire independent **`P1–P4` paddles**, and audit full **4-channel `0x09` vibration** + `0x05`/`0x0A` handling and stop-rumble on Sleep/disconnect.
6. **Priority 2 — Adapter v2.2:** implement EP0 `GET_REPORT`/`SET_REPORT` hooks, rework **Mode 1 → clean DInput (`2DC8:206B`, 1000 Hz, `P1–P4`, full PID `0x0F` native FFB/rumble)**, and add **Mode 3 → DualSense (`054C:0CE6` / optional `054C:0DF2` Edge, 1000 Hz, live `0xFFA0`, Feature `0x05`/`0x09`/`0x20`, Output `0x02` trigger mapping, hotkey `Y`)**.

### Constraints

- Never reuse gamepad addresses or hooks by analogy.
- Track adapter and gamepad protocol versions explicitly; define fallback when only one side is patched.
- Re-verify wired USB, BLE, and stock 2.4G fallback after every adapter change.

### Exit criteria

- Stock adapter recovery is repeatable.
- Radio protocol is documented independently of gamepad BLE.
- Latency, reliability, and rollback are measured on hardware.

---

## Deferred until foundations are proven

- Broad claims of Windows/Linux/iOS/macOS compatibility without a physical test matrix.
- Large macro or configuration formats without versioned migration and power-loss semantics.
- Adapter patches before gamepad and adapter recovery paths are independently proven.

## Next actions (in order)

1. **Mode 2 GIP pacing (`444 Hz` + `settle_pending`):** implement `2, 2, 2, 3 ms` cadence @ `bInterval = 1` + one-shot 12 ms `settle_pending` resend in `csrc/adapter_v2.c`, add simulator checks in `tests/test_adapter_sim.py`, flash, and run 5–10 Python `XInputGetState(0)` LT/RT tests + `controllertest.io` Triggers (fall back to `2, 2, 3` / `7/18 ms` / `333 Hz` only if jitter clips).
2. **Mode 2 GIP `045E:0B00` (Elite 2: `P1–P4` + full 4-ch rumble):** fetch verified `0B00` `0x04` descriptor and extended `0x20` layout (`xone` / `SDL`), audit `0x09` 4-ch rumble fields & stop-rumble paths, keep Opt-Out GUID + FW bump + easy `02D1` rollback, test `P1–P4` in Steam Input/SDL and `L/R/LT/RT` independently on Windows.
3. **Adapter v2.2 (EP0 hooks):** implement & simulate `HOOK_CLASS (0x20002A74)`, `HOOK_EP0_OUT (0x2000293A)`, and `HOOK_EP0_IN (0x200028BA)` in `csrc/link_ad_v2.ld`, `csrc/hooks_ad_v2.S`, `csrc/adapter_v2.c`, and `patch_adapter.py`.
4. **Adapter v2.2 (Mode 1 clean DInput):** replace `045E:0B22` with `2DC8:206B` (6 axes + `Hat` + 20 buttons incl. `P1–P4` + full PID `0x0F` FFB/rumble + `MI_01=0xFFA0`), test in `joy.cpl`, Steam/SDL, and a DirectInput game.
5. **Adapter v2.2 (Mode 3 DualSense):** add `054C:0CE6` (and optional `054C:0DF2` Edge via `AdConfigV1.flags` bit) with Feature Reports `0x05`/`0x09`/`0x20`, `0x01` Input, `0x02` Output trigger mapping, `MI_01=0xFFA0`, host/UI/tests, and live hardware test at 1000 Hz.
6. **Stage 4 / Stage 2 optional features:** BLE Feature 48, macros (using free `0x600..0xC00` / `0xE00..0xF00`), live DInput battery, and WebHID flasher in `flash.html` vs PySide6 desktop GUI.
7. **Optional host checks:** Linux and macOS (currently hypothetical/expected compatibility; Windows and iOS `0B13` are verified).
