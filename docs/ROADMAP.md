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

Still open on hardware (**In progress**):

- **Stage 5 (2.4G adapter):** repeatable stock recovery (BOOT PID `2DC8:2068` and `cmd 0x50` from `2DC8:207D` confirmed), `ad_dumper` dumps & real Flash ceiling, atomic A/B `ad_cfg_save`, and live `Adapter v2` (`045E:0B22`) bring-up.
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

*Status: **In progress** (56-sector expansion, `HOOK_MFG`, `HOOK_GATT`/`HOOK_RPTM`, `0x0F:0x97` fix, A/B `PersistV2`, isolated SNV bond pairs, white LED blink, and hotkey rumble are **Done** on host/simulator and ready for Gate C re-flash. BLE Feature 48, macros, live DInput battery, and grip-to-trigger rumble mirroring remain **Proposed**).*

`APP_FLASH_END` is now `0x70000` (106 sectors / 424 KB) and MultiV2 uses `5772/19920 B` (**28.98%**) in its 56-sector `TAIL` (`14 148 B` free).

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
7. **Persistence & ConfigV2 evolution:** ~~atomic A/B `PersistV2` (`0x400`/`0x500`) + isolated SNV pairs~~ *Done on MultiV2* (Adapter v2 `ad_cfg_save` still uses page 0). Keep `ConfigV1` readers compatible; introduce versioned `ConfigV2` only when new fields justify it, and never silently reinterpret `reserved`.
8. **Grip-to-trigger rumble mirroring (`rumble_mode = 1`, replaces `RUMBLE_MERGE_GRIP`):**
   - **Goal & target semantics** (keeps `ConfigV1` binary layout at `36 B`, offset `6`, valid range `0..2`, no DataFlash migration needed):
     - trigger-only (`L=0, LT>0` / `R=0, RT>0`) → only the corresponding trigger vibrates;
     - grip-only (`L>0, LT=0` / `R>0, RT=0`) → both grip and matching trigger vibrate pairwise (`LT = L`, `RT = R`);
     - combined (`L>0, LT>0` / `R>0, RT>0`) → grips stay at `L`/`R`, triggers take `LT = max(LT, L)` and `RT = max(RT, R)`;
     - apply `rumble_gain[0..3]` **after** mirroring so `rumble_gain[2..3]` control/soften/mute mirrored triggers as well as native trigger rumble.
   - **Scope & cross-path parity audit** (fix inconsistencies across all rumble paths, not only Xbox `0x03`):
     - **Xbox Report ID `0x03`** (`ble_rumble_handler`, BLE `0B13`/`0B22` and 2.4G `Adapter v2` `[0x03, ...]`): replace `lt > l -> l = lt; lt = 0` with `if (l > lt) lt = l; if (r > rt) rt = r;` before gain scaling.
     - **DInput Report ID `0x05`** (`ble_rumble_handler`, BLE `DInput`): currently ignores `rumble_mode == 1` and keeps `lt = rt = 0`; when `rumble_mode == RUMBLE_MIRROR_TRIG`, mirror `lt = l; rt = r;` before `rumble_gain[0..3]` scaling.
     - **XInput 2.4G (`00 08 ...`, `v2_rf_rumble_hook`)**: currently checks only `RUMBLE_OFF` and scales `buf[3..4]` by `rumble_gain[0..1]` before jumping to stock `0x00014D76` (bypassing `rumble_mode == 1` and `rumble_gain[2..3]`); update so mode `0` (`NATIVE_4CH`), mode `1` (`MIRROR_TRIG`), mode `2` (`OFF`), and all relevant `rumble_gain[0..3]` behave consistently — either via `stock_set_rumble_4ch` (verifying `buf[3..4]` scale `0..255` vs `0..100`, zero-stop handling, and duration) or by controlling the stock mirror mechanism once Phase A confirms how it works.
     - Check remaining paths for parity (`v2_hotkey_tick` tactile pulse `(60, 60, 0, 0, 80, 0, 0)` — keep grip-only unless decided otherwise; `0xA2` immediate `stock_stop_rumble()` on `RUMBLE_OFF` or all-zero gain).
   - **Phase A — Reverse-engineer stock rumble mirror (`NV ID 31` / `[0x200097D8]`):**
     - disassemble `firmware/3c_plus_gp.elf` with `riscv-none-elf-objdump` to inspect `stock_xinput_rumble` (`0x0001516C`), `set_rumble_4ch` (`0x0001531C`), `rumble_tick` (`0x000151A4`), curve `0x00014FEC`, and all references to `0x200097D8` / `NV ID 31` (boot init, `0x0001450A`, `cmd 0x58` / `0x59` / `0x36`);
     - inspect `NV ID 31` value in `dataflash_stock.bin` to confirm the factory default on real hardware;
     - answer: (a) does stock mirror `L/R -> LT/RT` pairwise, (b) does it run only for XInput `00 08` or inside `set_rumble_4ch`, (c) does it apply any scaling/curve, and (d) can it cause unintended or double mirroring when `v2_rf_rumble_hook()` falls through to `0x00014D76` in `rumble_mode == 0`;
     - record findings in [PROTOCOL.md](PROTOCOL.md) (sections 3 & 4).
   - **Phase B — Planned implementation files (after Phase A):**
     - `csrc/config_v1.h`: rename `RUMBLE_MERGE_GRIP = 1` → `RUMBLE_MIRROR_TRIG = 1`;
     - `csrc/xbox_ble_v2.c`: implement mirroring & cross-path parity in `ble_rumble_handler()` (IDs `0x03` and `0x05`) and `v2_rf_rumble_hook()` (`00 08 ...`), applying `rumble_gain[0..3]` after mirroring;
     - `core/config_proto.py`: rename `RUMBLE_MERGE_GRIP` → `RUMBLE_MIRROR_TRIG` (at implementation time);
     - `flash.html`: update mode `1` button label/hint (e.g. `1 — Дублировать на курки` / `L→L+LT, R→R+RT; курки отдельно`) and keep `ConfigV1` serialization intact;
     - `docs/PROTOCOL.md`: update `ConfigV1` `rumble_mode = 1` row and section 4 runtime notes;
     - `tests/test_v2_sim.py`: replace test #7 (`MERGE_GRIP`) with matrix covering Xbox `0x03` (trigger-only, grip-only, `L>LT`, `LT>L`, L/R independence, post-mirror `rumble_gain[2..3]` scaling/mute), DInput `0x05` (mode `0` vs `1` + gain), XInput 2.4G `00 08` (mode `0`, `1`, `2`, gain `[0..3]`, and `[0x200097D8]` interaction), plus mode `0`/`2` non-regression;
     - `tests/test_config_proto.py` & `tests/test_flash_html.mjs`: update constant reference and verify mode `1` parity;
     - rebuild `patches/ble_v2_blob.json` with `csrc/build_v2.py` and run `python verify.py --check-blobs -q`.
   - **Phase C — Hardware verification checklist:**
     - test BLE `0B22`/`0B13`, BLE `DInput`, `Adapter v2` `0B22`, and XInput 2.4G across `rumble_mode = 0 / 1 / 2`;
     - verify isolated left-grip, right-grip, left-trigger, and right-trigger pulses (confirming trigger-only never wakes grips and grip-only wakes matching trigger);
     - tune/check feel with `HOOK_RCURVE` (`0x00014FEC`) and `rumble_gain[2..3]` presets (`100/100/40/40`, `100/100/0/0`).
   - **Expected memory budget:** Flash delta near zero in `ble_rumble_handler` (small addition if `v2_rf_rumble_hook` routes `00 08` via `stock_set_rumble_4ch`), `0 B` new RAM, `0 B` new DataFlash, no new hooks expected (reuses `HOOK_RUMBLE` and `HOOK_RF_RMB`).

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

*Status: **In progress** (static RE, stock-size `0xAE` dumper `ad_dumper_blob.json`, and switchable Adapter v2 `ad_v2_blob.json` with `XInput` / `045E:0B22`, `AdConfigV1`, `0xAE`, and E2E GP↔AD 4-ch RF rumble & paddle suppression are implemented and simulator-checked; adapter recovery path, hardware dumps, `045E:0B22` USB enumeration, `stock_rf_enqueue` payload limits, and `0xA4` timing remain gated on Stage 3).*

Target image: `Ultimate_3C_Plus_Adapter_r79_V1.02.dat` (`3c_plus_ad.bin`, see [PROTOCOL.md section 5](PROTOCOL.md#5-24g-adapter-ultimate_3c_plus_adapter_r79_v102dat-wch-ch585)).

### Research order

1. ~~Recover the adapter memory map, USB modes (`2DC8:2069` / `2DC8:207D`), and RF↔USB bridge (`route = 0x80` tunnel).~~ *(Done statically; documented in `PROTOCOL.md`.)*
2. Validate container/checksum handling and establish a separate stock recovery path for the adapter (`2DC8:2068` BOOT mode; `cmd 0x50` from `2DC8:207D` verified).
3. Verify wireless `--via-24g` config/dump reliability and timing on physical hardware.
4. ~~Design and simulator-verify switchable Adapter v2 (`XInput` / `045E:0B22`, 4-ch RF rumble, independent `P1–P4`).~~ *(Done in simulator; `DEAD_BLE1 1816/2590 B`, `DEAD_BLE2 530/566 B`.)* Hardware-verify `045E:0B22` enumeration, MS OS string STALL, real RF delivery/timing (`stock_rf_enqueue` payload limit is statically confirmed as `64 B`), `0xA4` TMOS delay (`80`), and optional per-axis deadzone/inversion parity with MultiV2. Note that native Windows XInput outside Steam/SDL requires Mode 0 (`2DC8:2069`) since `xinputhid.sys` matches BLE `0x1812` rather than USB HID `0B22` — making an on-gamepad `XInput <-> 0B22` switch hotkey in `ad_input_dispatch` a strong future addition.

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

1. **Stage 5 (2.4G adapter):** verify repeatable adapter stock recovery (`2DC8:2068` BOOT PID confirmed), flash `ad_dumper` to dump `bootloader_ad_stock.bin` / `dataflash_ad_stock.bin` (check real Flash ceiling and `0x000107A4` alignment), migrate `ad_cfg_save` to atomic A/B slots, and validate `Adapter v2` (`045E:0B22`) on hardware.
2. **Stage 4 / Stage 2 optional features:** grip-to-trigger rumble mirroring (RE stock `NV ID 31` / `[0x200097D8]`, replace `rumble_mode = 1`, align all rumble paths), BLE Feature 48, macros (using free `0x600..0xC00` / `0xE00..0xF00`), live DInput battery, and WebHID flasher in `flash.html` vs PySide6 desktop GUI.
3. **Optional host checks:** Linux and macOS (currently hypothetical/expected compatibility; Windows and iOS `0B13` are verified).
