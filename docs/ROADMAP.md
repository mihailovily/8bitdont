# Project Roadmap

This roadmap records the intended evolution of the firmware and its ecosystem. Items here are **proposed work**, not claims about current functionality. There are no fixed dates; progression is controlled by verification gates.

For the present implementation, see [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md). For acceptance procedures, see [TESTING.md](TESTING.md).

## Status vocabulary

- **Done:** code exists and has the indicated host/simulator coverage; hardware status is stated separately.
- **In progress:** active design or implementation work.
- **Blocked by hardware:** cannot be accepted until a physical device test answers the relevant question.
- **Proposed:** an intended direction that still requires design, implementation, and tests.
- **Deferred:** deliberately not part of the immediate safety-critical path.

## Current position

Already implemented and simulator-checked:

- fixed v1 `0B13` and `0B22` patches;
- MultiV2 DInput/`0B13`/`0B22`, persistent ConfigV1, USB configuration, and service reads;
- four-channel rumble handling, paddles, Share, deadzones, inversion, and LED controls;
- r79 container tools, a safety-constrained HID flasher, and Python protocol integration.

Still hardware-unverified:

- real recovery, fixed v1 behavior, and especially the extended 52-sector MultiV2 image;
- BLE interoperability and rumble timing on supported hosts;
- wired/2.4G non-regression and real DataFlash behavior.

The immediate strategy is **validate before expanding**. GUI work, new firmware features, and adapter patches must not hide unresolved boot or memory-safety risks.

## Stage 1 — Device safety and bootloader truth

### Goals

- Establish a repeatable stock recovery path.
- Validate one stock-size v1 profile before an extended image.
- Determine whether the physical bootloader accepts the MultiV2 `0x34000` payload.
- Compare real bootloader behavior with the mock protocol implementation.

### Work items

1. Run Gates A–C from [TESTING.md](TESTING.md).
2. Capture exact HID opcode/address/status traces on any failure.
3. Dump the bootloader through the service path when available and use it to correct protocol assumptions.
4. Dump and preserve DataFlash before and after configuration operations; verify stock fields and calibration.
5. Record all image hashes and rollback outcomes.

### Exit criteria

- Stock restore is repeatable.
- v1 operates on hardware or its failure is understood and fixed.
- MultiV2 acceptance is explicitly answered, including final-sector behavior.
- No unresolved memory-overwrite or ABI blocker remains.

## Stage 2 — Verification and robustness

### Firmware tests

- Add full HID descriptor semantics: usage page, usage order, report offsets, padding, and Output fields; keep independent golden descriptors where appropriate.
- Expand fixed RV32/WCH instruction vectors using vendor/LLVM-derived encodings rather than encoder/decoder self-oracles.
- Model additional callback continuations and ABI paths; investigate an interrupt-injection strategy for USB configuration, BLE rumble, and profile hotkeys.
- Add DataFlash read/erase/write failure matrices, out-of-bounds cases, and repeated/partial operations.

### Persistence design

- Specify behavior after a failed `0xA2`/`0xA3`: persistent bytes, RAM configuration, paddle slots, host-visible status, and next reboot must agree.
- Investigate rollback of RAM state on failed writes and prevention of misleading success.
- Evaluate power-loss recovery, page integrity, commit ordering, and DataFlash wear.
- If a journal or dual-slot configuration is introduced, prove that it does not overwrite stock fields or calibration.

### Host tools and CI

- Rebuild C/ASM in CI and compare fresh ELF sections byte-for-byte with supplied JSON blobs before simulation.
- Provide one discoverable test entry point while retaining the existing script-mode diagnostics and oscillograms.
- Test short HID reads/writes, wrong/stale responses, permanent BUSY, disconnects, and finish/reboot behavior.
- Add explicit device selection by stable path/serial identifier; never silently choose `devs[0]` when several compatible devices are present.

### Exit criteria

- The checked binary is demonstrably built from the checked source.
- Critical failure paths have independent assertions and cannot report false success.
- Device selection and config-failure semantics are deterministic.

## Stage 3 — Cross-platform core and desktop GUI

### Core consolidation

- Keep firmware patching, HID transport, ConfigV1 serialization, and service operations in reusable modules.
- CLI and GUI must call the same public operations rather than duplicating protocol rules.
- Define structured progress, error, and device-info results suitable for background workers.
- Preserve backward compatibility for ConfigV1 JSON and document any migration.

### PySide6 application

Planned work areas:

1. **Flasher:** detect runtime/BOOT devices, select the exact target, build v1/v2 from stock, copy input images, auto-boot, display sector progress, and support rollback instructions.
2. **Configurator:** profile selection, paddle remaps, inversion/Share/BD_ADDR flags, rumble mode and four gains, four deadzones, LED mode, JSON import/export, and explicit reboot when identity changes require it.
3. **Service:** DataFlash and bootloader dumps with progress, output-path selection, hashes, and cancellation/disconnect handling.

### GUI safety requirements

- HID and flashing work must run in nonblocking workers, not the GUI thread.
- Destructive actions require clear target/image identification and confirmation.
- A timeout, disconnect, or worker exception must produce an actionable error and must not be rendered as success.
- The GUI must distinguish an input-file copy from an actual device readback.

### Exit criteria

- The GUI uses `core/` without a second protocol implementation.
- The same operations pass CLI and GUI integration tests.
- Users can recover from common disconnect and invalid-image errors without command-line repair.

## Stage 4 — Firmware feature development

These items are intentionally after hardware and memory-safety gates.

### BLE Feature 48 configuration

- Investigate the stock GATT Feature Report `48` path as an alternative or supplement to USB configuration.
- Define request authentication/framing, maximum lengths, error handling, concurrency with USB writes, and behavior on unsupported stock/v1 firmware.
- Preserve a recovery mechanism if BLE configuration writes malformed or unavailable data.

**Gate:** MultiV2 USB configuration and persistence are proven on hardware.

### Macros and extended remapping

Design before implementation:

- macro storage format, event model, maximum count/length, timing unit, and termination behavior;
- interaction with hardware paddle remap, independent P1–P4 reporting, and all transport modes;
- persistent versioning, validation, and safe global disable;
- host editor and import/export format;
- tests for stuck outputs, reboot while active, invalid sequences, and memory exhaustion.

**Gate:** a documented design and memory budget exist; no macro engine is squeezed into the remaining 34 flash-tail bytes without reclamation.

### Live DInput battery level

- Replace the current constant `0xE3` with the stock helper at `0x20002FD4` after confirming its ABI, initialization prerequisites, and return format.
- Compare against stock reports across charging and discharge states on hardware.

### Configuration evolution

- Keep ConfigV1 readers compatible.
- Introduce a versioned ConfigV2 or another explicit migration only when new fields justify it; never silently reinterpret reserved bytes or change field offsets.
- Define how older firmware responds to newer JSON and how newer host tools handle older devices.

### Memory strategy

For every firmware feature, record:

```text
Flash bytes added/reclaimed:
RAM bytes added/reclaimed:
DataFlash bytes and write frequency:
New hooks and ABI risk:
Bootloader size/range impact:
Regression tests:
```

Reclaiming stock factory functionality is not the default space-saving strategy. Any larger image requires a new real-bootloader acceptance test.

## Stage 5 — 2.4G adapter research and patches

Target image: `Ultimate_3C_Plus_Adapter_r79_V1.02.dat`.

### Research order

1. Validate container/checksum handling and establish a separate stock recovery path.
2. Recover the adapter memory map, MCU/bootloader details, HID interfaces, and firmware signatures.
3. Reverse the controller↔adapter radio reports, timing, pairing, and vibration path.
4. Only then design patches for four-channel vibration, independent paddles, configuration, and the desired 1000 Hz behavior.

### Constraints

- Do not reuse gamepad addresses or hooks by analogy.
- Treat adapter and gamepad configuration versions explicitly; define synchronization and recovery if only one side is patched.
- Test wired USB, BLE, and stock 2.4G fallback after every adapter experiment.

### Exit criteria

- Stock adapter recovery is repeatable.
- Radio behavior is documented independently of the gamepad BLE implementation.
- New features have latency, reliability, and rollback measurements on hardware.

## Deferred until the foundations are proven

- Broad promises of Windows/Linux/iOS/macOS compatibility without a test matrix.
- A polished GUI as a substitute for unsafe flashing or unclear protocol errors.
- Large new configuration/macro formats without migration and power-loss semantics.
- Adapter patches before the gamepad and adapter recovery paths are independently understood.

## Recommended next actions

1. Complete hardware Gates A–C and publish the resulting logs in the project’s test records.
2. Add CI source-to-blob parity and semantic descriptor checks.
3. Close configuration failure/rollback semantics and explicit device selection.
4. Start the thin PySide6 GUI over the stabilized `core/` API.
5. Re-evaluate BLE Feature 48, macros, battery reporting, and the adapter with actual memory and hardware evidence.
