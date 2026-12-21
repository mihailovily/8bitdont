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
- MultiV2 (`0x34000`, 52 full sectors): DInput / `0B13` / `0B22`, persistent `ConfigV1`, USB `if1` (`0xA0..0xA4`, `0xAE` with explicit status byte and 4-byte-aligned DataFlash scratch buffer), RF ch `2` 4-channel rumble hook (`HOOK_RF_RMB`), paddle-remap bit suppression (`HOOK_PAD` / `v2_paddle_remap`), atomic `0xA2`/`0xA3` RAM rollback on DataFlash failures, and DataFlash failure-matrix tests;
- four-channel BLE rumble (Xbox `0x03` and DInput `0x05`), paddles, Share, deadzones, Y inversion, profile hotkeys, and LED controls;
- 2.4G adapter stock-size `0xAE` dumper (`ad_dumper_blob.json`) and switchable Adapter v2 (`ad_v2_blob.json`: `2DC8:2069` XInput / `045E:0B22` USB HID Elite 2, `AdConfigV1`, `0xA0..0xA4`, `0xAE`, and E2E GP↔AD paddle & 4-ch RF rumble simulator tests);
- `r79` container tools, safety-constrained HID flasher (`core/flasher.py`), `ConfigV1`/`AdConfigV1` host protocol (`core/config_proto.py`) with `--via-24g` wireless tunnel and `--adapter ad-mode` support, interim browser WebHID client (`flash.html`), static RE of the 2.4G adapter (`Ultimate_3C_Plus_Adapter_r79_V1.02.dat`), and unified build/patch/test runner (`verify.py --check-blobs`, 18 steps).

Still hardware-unverified (**Blocked by hardware**):

- real stock recovery, v1 behavior, and bootloader acceptance of the extended 52-sector MultiV2 image;
- real bootloader binary (`0x0000..0x5FFF`) and exact HID trace parity with mock assumptions;
- BLE interoperability, rumble timing, wired/2.4G non-regression, and real DataFlash behavior on hardware.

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

## Stage 2 — Cross-Platform Desktop GUI (PySide6)

*Status: **Proposed** (interim browser WebHID client `flash.html` exists for USB/2.4G config and `0xAE` dumps; the target PySide6 desktop app remains planned and can be validated against `RV32Sim` and `MockBootloaderTransport`).*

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

*Status: **Blocked by hardware**.*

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

*Status: **Proposed** (gated on Stage 3 bootloader proof).*

Because MultiV2 currently uses `3470/3536 B` of the 52-sector `TAIL` (**66 B free**), any new firmware feature in this stage requires expanding the image beyond 52 sectors (e.g., 53–54+ sectors; >200 KB of free flash remains on CH585) once Stage 3 confirms the bootloader's upper bound.

### Planned features

1. **Flash layout expansion:** extend `TAIL` cleanly to 53–54+ sectors in `link_v2.ld` / `build_v2.py` / `core/flasher.py` according to the real bootloader rules discovered in Stage 3, with a dedicated hardware acceptance check.
2. **BLE Feature Report 48 (`0x30`) configuration:** expose `ConfigV1` over the stock GATT Feature Report `48` path so settings can be changed wirelessly without USB, including framing for >32 B payloads, error handling, concurrency with USB writes, and recovery on malformed data.
3. **Macros & extended remapping:**
   - design storage format, event model, timing units, max count/length, and safe global disable before coding;
   - place macro storage in a verified empty DataFlash page identified from the Stage 3 dump (never colliding with `0..255` or `0x200..0x5FF`);
   - define interaction with hardware paddle remaps, independent `P1–P4` reporting, and all transport modes;
   - add host editor (CLI + PySide6 GUI) and tests for stuck outputs, mid-macro reboot, and invalid sequences.
4. **Live DInput battery level:** replace the constant `0xE3` in `build_input_report_v2` with the stock helper (`0x20002FD4`) after confirming its ABI and comparing charging/discharging reports on hardware.
5. **Persistence & ConfigV2 evolution:**
   - evaluate power-loss recovery, page wear, and optional dual-slot journaling if write frequency increases;
   - keep `ConfigV1` readers compatible; introduce versioned `ConfigV2` only when new fields justify it, and never silently reinterpret `reserved`.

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
2. Validate container/checksum handling and establish a separate stock recovery path for the adapter (`2DC8:2069` BOOT mode).
3. Verify wireless `--via-24g` config/dump reliability and timing on physical hardware.
4. ~~Design and simulator-verify switchable Adapter v2 (`XInput` / `045E:0B22`, 4-ch RF rumble, independent `P1–P4`).~~ *(Done in simulator; `DEAD_BLE1 1708/2590 B`, `DEAD_BLE2 524/566 B`.)* Hardware-verify `045E:0B22` enumeration, MS OS string STALL, `stock_rf_enqueue` `9 B` max payload, `0xA4` TMOS delay (`80`), and optional per-axis deadzone/inversion parity with MultiV2.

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

1. **Stage 2:** build the thin PySide6 GUI over `core/` and verify Flasher, Configurator, and Service tabs against `RV32Sim` + `MockBootloaderTransport`.
2. **Stage 3** (when hardware arrives): run Gates A–C, dump the real bootloader and DataFlash, and verify MultiV2 on real hosts.
3. **Stages 4 & 5:** expand flash sectors per real bootloader limits for BLE Feature 48, macros, and live battery; then move to 2.4G adapter patches.
