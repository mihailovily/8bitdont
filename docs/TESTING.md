# Testing and Hardware Validation

This project has two different verification tracks:

1. **Host/static verification:** crypto, checksums, binary layout, source-to-blob reproducibility, and Python unit/integration tests.
2. **Device verification:** the real bootloader, CH585 runtime, BLE hosts, USB behavior, radio modes, timing, and recovery.

A green simulator run cannot substitute for the second track.

## 1. Development requirements

- Python 3.10 or newer.
- `riscv-none-elf-gcc` only when rebuilding the C/ASM blobs.
- `hidapi` and its native backend for real HID flashing/configuration.
- The identified stock `Ultimate_3C_Plus_r79_V1.02.dat` in `firmware/` for the simulator and patch tests.

Run commands from the repository root.

### Browser WebHID helper

The repository root contains the single `flash.html` WebHID flasher and ConfigV1 editor. WebHID requires an HTTP origin in Chrome/Edge rather than opening the file through `file://`:

```bash
python -m http.server 8000
```

Then open [http://localhost:8000/flash.html](http://localhost:8000/flash.html). Stop the local server with `Ctrl+C` when finished. It supports direct USB `if1` (`2DC8:2066`), wireless 2.4G tunnel (`2DC8:2069`, with `0x50` BOOT disabled), and local adapter mode (including Adapter v2 `XInput`/`045E:0B22` switching). Browser support and physical-device behavior still belong to the hardware validation track.

## 2. Automated test suites

```bash
python tests/test_patch_sim.py -q
python tests/test_v2_sim.py -q
python tests/test_flasher.py
python tests/test_config_proto.py
python tests/test_adapter_sim.py
node tests/test_flash_html.mjs
```

To display the rumble oscillograms for v1, omit `-q`:

```bash
python tests/test_patch_sim.py
python tests/test_patch_sim.py --csv rumble.csv
```

All six suites pass in the current development environment (`verify.py` runs `tests/test_flash_html.mjs` automatically when `node` is on `PATH`). Their meaning is scoped below.

| Suite                    | What it establishes                                                                                                                                                                                                                                                                                                                                                                                                           | What it does not establish                                                                                                                              |
| ------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `test_patch_sim.py`    | v1 Report Maps, input fields, paddle/share behavior, rumble timelines, selected RV32/WCH instructions, C.JALR same-register behavior                                                                                                                                                                                                                                                                                          | Real BLE enumeration, host drivers, interrupts, or hardware timing                                                                                      |
| `test_v2_sim.py`       | MultiV2 boot paths, profile identity, RAM-assembled `0B13` Report Map, ConfigV1 persistence, `flags` `0..0x0F` & non-mutating `0xA1`, `v2_paddle_remap` bit-clear (`0x200036FC`), `HOOK_RF_RMB` (`0x00014D6C`) 4-ch RF rumble, aligned DataFlash mock checks, USB commands, selected DataFlash errors, ABI preservation, stock DInput differential parity                                                     | Real flash endurance, concurrent IRQs, bootloader acceptance, or physical recovery                                                                      |
| `test_flasher.py`      | Full/incremental mock flashing, post-write CRC failure, unsafe range/overlap rejection, wrong-address ACK rejection, bounded permanent-BUSY behavior, `parse_hid_report_caps` (`rid == 0`), `parse_dat` trailing header check, Linux `usage_page=0` interface filtering (incl. `045E:0B22`), device selection, open retries, tracing, `--no-verify`                                                               | The actual CH585 bootloader implementation or USB disconnect behavior                                                                                   |
| `test_config_proto.py` | Python ConfigV1 ↔ emulated firmware integration, strict `validate()`/`from_dict()` key & `flags` guards, JSON round-trip, reboot, DataFlash/flash reads, stock-size `0xAE` dumper, simulated 2.4G tunnel (`route=0x80 -> 0x00`), short-response and invalid-kind rejection                                                                                                                                         | Physical HID framing, RF tunnel latency/disconnects, or a real dump's correctness                                                                       |
| `test_adapter_sim.py`  | Adapter stock-size `0xAE` dumper (`176 640 B`), Adapter v2 switchable `XInput`/`045E:0B22` (EP0 descriptors/STALL, EP1 validator, EP2 OUT rumble, `AdConfigV1` persistence & `0xA3` reset, `0xA4` TMOS task), cross-firmware E2E GP↔AD paddle suppression & 4-ch RF rumble, ABI preservation, and `kind=2` rejection                                                                                         | Real adapter bootloader recovery, `stock_rf_enqueue` max payload, `045E:0B22` USB enumeration, or CH585 DataFlash driver alignment rules on silicon |
| `test_flash_html.mjs`  | `flash.html` JS logic loaded directly via Node `vm`: CRC-16/MODBUS, `ConfigV1` binary/Python parity & strict validation (unknown keys, `flags`, `null`), `AdConfigV1` (`buildAdConfig`/`parseAdConfig`/`isAdapterV2Info`), `isDumperInfo`, `Star` bit & hex-grid reuse, `detectHidReports`, `hidExchange`, `hidReadMemory` (chunking/errors/abort), and 2.4G `route=0x80` / BOOT-disable guards | Real browser WebHID permissions, USB disconnects, or visual layout rendering                                                                            |

### Important oracle rules

- DInput expectations come from executing the **original stock builder**, not solely from constants copied from the replacement.
- ABI tests use nonzero callee-saved sentinels and the stock epilogue.
- DataFlash mocks reject out-of-bounds accesses and can inject read/erase/write errors.
- Flasher tests must prove that failures do not reach `OP_FINISH`.

When adding functionality, add the failure case in the same change. A successful-path mock is not sufficient evidence.

## 3. Rebuild and source-to-blob reproducibility

Rebuild all blob variants:

```bash
python csrc/build.py --gcc C:\tools\riscv-gcc\bin\riscv-none-elf-gcc.exe
python csrc/build_v2.py --gcc C:\tools\riscv-gcc\bin\riscv-none-elf-gcc.exe
python csrc/build_dumper.py --gcc C:\tools\riscv-gcc\bin\riscv-none-elf-gcc.exe
python csrc/build_ad_dumper.py --gcc C:\tools\riscv-gcc\bin\riscv-none-elf-gcc.exe
python csrc/build_ad_v2.py --gcc C:\tools\riscv-gcc\bin\riscv-none-elf-gcc.exe
```

The current MultiV2 and Adapter v2 builds are expected to report:

```text
MultiV2:
  tail:       3470/3536 B (0x0003922C..0x00039FBA)
  ram_state:  40/40 B @ 0x20003A3C
  input_slot: 8/10 B @ 0x200037FE
  ram_helper: 224/364 B @ 0x200038D0

Adapter v2:
  dead_ble1: 1708/2590 B (0x0000FB84..0x00010230)
  dead_ble2: 524/566 B @ 0x000108A4
  ram_state: 12/16 B @ 0x20008140
```

Compiler version and flags can change the bytes. For a reproducibility check, start from a clean tree, rebuild with the recorded toolchain, and inspect any diff:

```bash
python verify.py --check-blobs -q
```

A nonzero result means that source/toolchain and the supplied blob must be reconciled; it must not be ignored merely because the old simulator tests still pass. The stronger acceptance criterion is:

```text
current C/ASM -> freshly linked ELF -> parsed sections == supplied JSON blob sections
```

Then run the simulator against that resulting blob.

## 4. Generate and validate images

```bash
python patch_xbox_ble.py -i firmware/Ultimate_3C_Plus_r79_V1.02.dat -p 0b13
python patch_xbox_ble.py -i firmware/Ultimate_3C_Plus_r79_V1.02.dat -p 0b22
python patch_xbox_ble.py -i firmware/Ultimate_3C_Plus_r79_V1.02.dat -p v2
python patch_xbox_ble.py -i firmware/Ultimate_3C_Plus_r79_V1.02.dat -p dumper
python patch_adapter.py -i firmware/Ultimate_3C_Plus_Adapter_r79_V1.02.dat -p dumper
python patch_adapter.py -i firmware/Ultimate_3C_Plus_Adapter_r79_V1.02.dat -p v2
```

The patcher must successfully complete:

- stock identity and binary-signature checks;
- pre-patch and post-patch CS1/CS2 validation;
- r79 encryption and disk round-trip;
- output at the expected stock or extended size.

Record the full SHA-256 of any image used on hardware. Do not flash an image merely because it has the expected filename.

## 5. Hardware test prerequisites

Before the first device write:

- Keep a known-good stock `.dat` and the official updater available.
- Establish and rehearse the stock recovery path before trying MultiV2.
- Use a direct, reliable USB connection.
- Ensure only the intended controller is selected; do not rely on enumeration order with multiple devices.
- Record controller revision, stock image hash, patched image hash, host OS, and tool versions.
- Understand that `--backup-dir` copies the **input file**, not the firmware already inside the controller.
- Keep DataFlash and bootloader dumps separate from configuration JSON and label their source device.

Do not test an extended image first. The risk order is stock rollback → stock-size v1 → extended MultiV2.

## 6. Controlled hardware procedure

### Gate A — stock recovery

1. Flash or restore the identified stock image using the established stock method.
2. Confirm normal runtime enumeration and operation.
3. Enter BOOT again and repeat the restore if necessary to prove that recovery is repeatable.

**Stop condition:** do not continue if stock recovery is unreliable.

### Gate B — stock-size v1

1. Flash one fixed-profile v1 image.
2. Confirm re-enumeration and BLE pairing after removing stale host pairings.
3. Test its axes, buttons, Share behavior, paddles where applicable, and vibration.
4. Restore stock and confirm recovery again.

**Stop condition:** investigate any stock-size failure before trying a larger payload.

### Gate C — extended MultiV2

1. Flash MultiV2 and observe whether the real bootloader accepts all 52 sectors and completes reboot.
2. If flashing fails, preserve the exact opcode/address/status logs; do not repeatedly erase blindly.
3. Confirm USB runtime and `python -m core.config_proto info`.
4. Test each persisted profile after a full reboot and host re-pairing.
5. Restore stock at the end of the experiment.

**Primary unresolved question:** real acceptance of the `0x34000` payload. The mock bootloader cannot answer it.

## 7. MultiV2 functional matrix

Record each result separately by profile and host OS.

| Area          | Required checks                                                                                                                               |
| ------------- | --------------------------------------------------------------------------------------------------------------------------------------------- |
| DInput        | All 16 D-pad nibbles where physically representable, simultaneous directions, all face/menu/stick buttons, triggers, stock vibration behavior |
| `0B13`      | 16-byte input, 16-bit axes, 10-bit triggers, Share, Xbox rumble, no Elite paddle fields                                                       |
| `0B22`      | 19-byte input, independent P1–P4, profile byte, four rumble channels, hardware-remap suppression                                             |
| Configuration | JSON export/import, invalid config rejection, persistence across reboot, defaults reset, page CRC and stock bytes preserved                   |
| Hotkeys       | Correct target profile, required hold duration, no reset on DataFlash failure, no accidental repeated reset                                   |
| Identity      | Name, PnP ID, Report Map, BD_ADDR policy, no stale host pairing effects                                                                       |
| Rumble        | Motor enable mask, zero strength, duration/delay/loop boundaries, merge mode, off mode, gain 0/50/100%, stop behavior                         |
| Service       | DataFlash dump, bootloader dump, short/error responses, disconnect handling                                                                   |
| Regression    | Wired USB and 2.4G operation, stock factory paths needed by the user, charging/power behavior                                                 |

Host targets are Windows, Linux, iOS, and macOS **as available**. An untested OS must remain marked `NOT TESTED`, not assumed compatible.

## 8. Hardware result log template

```text
Date:
Tester:
Controller hardware/revision:
Stock image SHA-256:
Patched image SHA-256:
Toolchain / Python / hidapi versions:
Host OS and version:
Connection (USB / BLE / 2.4G):
Firmware profile:
Test case ID:
Expected result:
Observed result:
Status (PASS / FAIL / BLOCKED / NOT TESTED):
Logs and oscillograms:
DataFlash dump SHA-256:
Bootloader dump SHA-256:
Rollback attempted and result:
Notes / next action:
```

Attach logs rather than paraphrasing them when diagnosing bootloader or HID failures.

## 9. Known verification gaps

- The RV32 simulator does not model the complete CSR/IRQ/concurrency environment.
- Real DataFlash power loss, failed-write recovery, and wear remain unverified.
- HID disconnect/reconnect and multiple-device selection need physical tests.
- Alternative entries into replaced stock highcode require ongoing static analysis.
- The 2.4G wireless config tunnel (`--via-24g` / `route=0x80`) and Adapter v2 (`XInput` / `045E:0B22`, `stock_rf_enqueue` `9 B` `[0x03, ...]` payload, `0xA4` TMOS delay `80`, MS OS string `0xEE` STALL, and cross-firmware GP↔AD 4-ch RF rumble & paddle suppression) are only simulated; real RF timing, USB enumeration, disconnect behavior, and adapter BOOT recovery require hardware testing.
- Pending host-tool and C review items are tracked in [AUDIT_NOTES.md](AUDIT_NOTES.md).

These gaps feed directly into [ROADMAP.md](ROADMAP.md).
