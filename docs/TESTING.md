# Testing and Hardware Validation

This project has two different verification tracks:

1. **Host/static verification:** crypto, checksums, binary layout, source-to-blob reproducibility, and Python unit/integration tests.
2. **Device verification:** the real bootloader, CH585 runtime, BLE hosts, USB behavior, radio modes, timing, and recovery.

A green simulator run cannot substitute for the second track.

## 1. Development requirements

- Python 3.13 or newer (`pyproject.toml` requires `>=3.13`).
- `riscv-none-elf-gcc` only when rebuilding the C/ASM blobs.
- `hidapi` and its native backend for real HID flashing/configuration.
- The identified stock `Ultimate_3C_Plus_r79_V1.02.dat` in `firmware/` for the simulator and patch tests.

Run commands from the repository root.

### Primary interface: `8bitdont` TUI

The primary interactive interface for flashing, configuration, and `0xAE` diagnostics is the Textual TUI (`8bitdont`, or `8bitdont --lang ru` / `EIGHTBITDONT_LANG=ru`). See [README.md](../README.md) for quick-start commands.

### Legacy WebHID helper (`legacy/flash.html`)

`legacy/flash.html` is **deprecated/legacy** (replaced by `8bitdont` TUI and frozen). If you still need to inspect it, serve the repo root over HTTP (`python -m http.server 8000`) and open `http://localhost:8000/legacy/flash.html` in Chrome/Edge. Its JS codec logic is covered by `tests/test_flash_html.mjs`; DOM event handler mocks are intentionally not planned.

## 2. Automated test suites

Run the full strict verification pipeline (20 steps: 5 builds, committed blob parity check, 6 firmware patches, 8 test suites including `test_device_manager.py` and `test_release_checks.py`):

```bash
poetry run python verify.py -q --check-blobs --strict
```

Or run individual suites:

```bash
poetry run python tests/test_patch_sim.py -q
poetry run python tests/test_v2_sim.py -q
poetry run python tests/test_flasher.py
poetry run python tests/test_config_proto.py
poetry run python tests/test_device_manager.py --require-textual
poetry run python tests/test_release_checks.py
poetry run python tests/test_adapter_sim.py
node tests/test_flash_html.mjs
```

To display the rumble oscillograms for v1, omit `-q`:

```bash
poetry run python tests/test_patch_sim.py
poetry run python tests/test_patch_sim.py --csv rumble.csv
```

All eight suites pass in the current development environment (`verify.py` runs `tests/test_flash_html.mjs` automatically when `node` is on `PATH`). Their meaning is scoped below.

| Suite                    | What it establishes                                                                                                                                                                                                                                                                                                                                                                                                           | What it does not establish                                                                                                                              |
| ------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `test_patch_sim.py`    | v1 Report Maps (`parse_hid_report_map` incl. `0xFE`/`Push`/`Pop`/bounds), input fields, paddle/share behavior, rumble timelines, selected RV32/WCH instructions, C.JALR same-register behavior | Real BLE enumeration, host drivers, interrupts, or hardware timing |
| `test_v2_sim.py`       | MultiV2 boot paths (`boot_mode=1/2`), profile identity, per-profile `bd_addr[3][6]` (incl. first-pair persistence & no double-rotation on `0x87654321`), atomic A/B `PersistV2` (`0x400`/`0x500`, migration, corrupt fallback, page 0 untouched), `persist_io_err` + `0xA1` resync, DIS `0x2A26`/`0x2A24`/`0x2A50`, `HOOK_MFG` (`"Microsoft"` + `s1 = maxLen` clamp), Flash `0B13` `202 B` / `0B22` `233 B` Report Maps (`0x0F:0x97` fix), `HOOK_GATT` (`26`/`18` attrs) & `HOOK_RPTM` (`1`/`0`), isolated SNV pairs (`0x7E00/7D00`, `0x7C00/7B00`, `0x7A00/7900`) + `HOOK_BOND` (`persist_save` failure guard) + `HOOK_BOND_ERASE` + `HOOK_WIPE` (`0x13692 -> 0x14C3E` + `0x7900..0x7C00`), `HOOK_DISC` (`0x08`×10 resume & streak reset, `0x13`×4 resume / 5th off, `0x15` off, `ble_connected=0`) + `HOOK_BLE_CONN`, BT-only white LED blink → TMOS `0x2000`, `0xA2` immediate `stop_rumble()` & `0xA2`/`0xA3` `restore_led_from_off()`, `v2_paddle_remap` (SRAM-resident) & no-chaining (`orig_btns`), exact Y-inversion center (`0x8000->0x8000`), `HOOK_RF14` (2.4G/USB `rf14` DZ/INV_LY + `*s3` test-mode bypass + real `0x10BE8`), 5-mode rumble matrix (`0/1/2/3/4` across `0x03`, `0x05`, `00 08`, live `3->0`), `HOOK_RCURVE`, `HOOK_LED`, gain-scaled hotkey rumble/release, `0xAE` wraparound/`0x8000` bounds, 56-sector flasher, ABI & DInput parity | Real flash endurance, concurrent IRQs, Windows `xinputhid` enumeration, or iOS cache behavior |
| `test_flasher.py`      | Immutable `FlashPlan` & SHA-256 pinning, decrypted header `VID:PID` checks (`0x6004/0x6006/0x6008`), strict `BootBinding` serial matching, pre-erase report length checks, unified deadlines, `REBOOT_CONFIRMED` / `REBOOT_DISCONNECTED`, isolated progress callbacks, full/incremental mock flashing, post-write CRC failure, unsafe range/overlap rejection, wrong-address ACK rejection, bounded permanent-BUSY behavior, `BOOT_PIDS` (`0x2065, 0x2068`) & `DAT_TO_BOOT_PID` cross-flash guard, `wait_for_bootloader(boot_pids=...)`, `parse_hid_report_caps` (`rid == 0`, `0xFE` bounds), `parse_dat` trailing header check, Linux `usage_page=0` interface filtering (incl. `045E:0B22` & `2DC8:207D`), device selection, open retries, tracing, `--no-verify` | The actual CH585 bootloader implementation or USB disconnect behavior |
| `test_config_proto.py` | Python ConfigV1 ↔ emulated firmware integration (`0x8000` DataFlash, `p0[0:256]` untouched, `("erase", "write")` failure matrix), `validate_adapter_flags()` & `read_adapter_config()` rejection of invalid `flags`, strict `validate()`/`from_dict()` key & `flags` guards, JSON round-trip, reboot, DataFlash/flash reads (incl. `cancel_event`), `HidApiTransport.drain()`, stock-size `0xAE` dumper, simulated 2.4G tunnel (`route=0x80 -> 0x00`, incl. `cli_24g.reboot()`), short-response and invalid-kind rejection | Physical HID framing, RF tunnel latency/disconnects, or a real dump's correctness |
| `test_device_manager.py` | Cached `scan_dat_files()`, `validate_dat_sections()`, `_matching_runtime_devs` / `_pick_boot_device`, `smart_flash()` (deferred backup, cancel, `OSError` retry, `boot_info` `rstrip(b"\x00")`), `build_commands_for_preset`, `verify` cancellation blob restore, and headless Textual Pilot tests (incl. deferred quit, target-aware Service, cancellable `0xAE`, per-target GP sync, and adapter stale-form guards) | Real USB hotplug timing or physical controller/adapter behavior |
| `test_release_checks.py` | Atomic `publish_verified_pair()` rollback & `-o/--output-dir` isolation, installed package behavior in empty cwd (`r79_masks.json`, `patches/*.json`, `core/locales/*.json`), external `EIGHTBITDONT_STOCK_DAT` & `--require-textual` strict mode, `tools/xinput_stress.py` error/ambiguity guards, `parse_elf(allowed_sections=...)`, and `core/i18n.py` key/`{placeholder}` parity + fallback + RU Pilot hint | Live GitHub release packaging or physical OS install matrix |
| `test_adapter_sim.py`  | Adapter stock-size `0xAE` dumper (`176 640 B`), Adapter v2.1 48-sector switchable `XInput`/`045E:0B22`/`045E:0B00` single-IF Elite 2 GIP (EP0 descriptors/STALL incl. `bcdDevice=0x0408`, `32 B` cfg, `bInterval` `2/4/8 ms` & `bad_flags` `0x02/0x0C/0x0D/0x10`, `HOOK_MSOS` Mode 0/2 `XGIP10`, `SET_CONFIGURATION(0/1)`, `HOOK_VAL` @ `0x20003894`, `HOOK_LOOP` watchdog clear, `0x02`/`0x01`/`0x04` 198 B/`0x05 0x00`/`0x05 0x01`/`0x05 0x04` sleep + stop-rumble/`0x07`/`0x20` `38 B` incl. `P1–P4`/`0x09` `buf[4] == 0x00` restricted to `GIP_ST_ACTIVE`, `cfg_epoch` sync in `ad_ep2_out()`, `active_tail` 200 ms, `IDLE 207D` `RAM_USB_MODE=5` reset + stop-rumble preserving `rx_log`, unaligned `rf14` under `strict_align`, hotkey same-mode skip, extra-button rejection, erase-error latch & `hotkey_state=4` reboot latch, `persist_io_err` + `0xA1` resync, `HOOK_RESET`, A/B `0x400`/`0x500` + legacy migration, 48-sector flash), cross-firmware E2E GP↔AD paddle suppression & 4-ch RF rumble, ABI preservation, and `kind=2` rejection | Real adapter bootloader recovery, RF delivery/timing, or CH585 DataFlash driver alignment rules on silicon |
| `test_flash_html.mjs`  | Legacy `legacy/flash.html` JS logic loaded directly via Node `vm`: CRC-16/MODBUS, `ConfigV1` binary/Python parity & strict validation, `AdConfigV1` (modes `0..2`, `flags` preservation for `ad-rate`), `isDumperInfo`, `Star` bit & hex-grid reuse, `detectHidReports`, `hidExchange`, `hidReadMemory`, and 2.4G `route=0x80` / BOOT-disable guards | Real browser WebHID permissions, DOM event handlers (intentionally deferred), or visual rendering |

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
MultiV2 (56 sectors, 0x38000 / 229376 B):
  tail:       6770/19920 B (0x0003922C..0x0003AC9E)
  ram_state:  84/484 B @ 0x20003880
  input_slot: 8/10 B @ 0x200037FE
  ram_helper: 88/120 B @ 0x20003808
  hooks:      HOOK_LED 4/4, HOOK_SNV 4/4, HOOK_MFG 4/4, HOOK_RUMBLE 32/44,
              HOOK_DISC 4/8, HOOK_BLE_CONN 4/4, HOOK_BOND 4/4, HOOK_NAME 4/4,
              HOOK_GATT 4/4, HOOK_RPTM 4/4, HOOK_BOOT 6/6, HOOK_WIPE 4/4,
              HOOK_BOND_ERASE 6/6, HOOK_TMOS 4/8, HOOK_USB 10/18,
              HOOK_CMD58 4/4, HOOK_RF_RMB 4/10, HOOK_RCURVE 4/4,
              HOOK_PAD 4/4, HOOK_RF14 8/8

v1 / dumper / ad_dumper:
  v1 0b13:    rmap=236 B, tail=444/464 B, input=398/614 B
  v1 0b22:    rmap=233 B, tail=444/464 B, input=426/614 B
  dumper:     tail=302/464 B @ 0x0003922C
  ad_dumper:  dead_ble=302/348 B @ 0x0001097E

Adapter v2.1 (48 sectors, 0x30000 / 196608 B):
  tail:       6428/19964 B (0x00031200..0x00032B1C)
  ram_state:  16/16 B @ 0x20008140
  hooks:      HOOK_BOOT 8/8, HOOK_MSOS 8/20, HOOK_EP0 8/20, HOOK_SETCFG 8/8,
              HOOK_RESET 8/8, HOOK_USB 16/18, HOOK_VAL 8/8, HOOK_LOOP 8/10,
              HOOK_EP2 8/8, HOOK_IN 8/10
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

### Standalone wheel installation check

Before tagging a release, verify that the built wheel installs cleanly and works from an empty directory outside the repository checkout:

```bash
poetry build
python -m venv /tmp/test-8bitdont
/tmp/test-8bitdont/bin/pip install dist/8bitdont-1.0.0-py3-none-any.whl
/tmp/test-8bitdont/bin/8bitdont --help
```

(On Windows, use `Scripts\pip.exe` and `Scripts\8bitdont.exe`.)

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

### Gate A — stock recovery *(Passed on gamepad hardware)*

1. Flash or restore the identified stock image using the established stock method.
2. Confirm normal runtime enumeration and operation.
3. Enter BOOT again and repeat the restore if necessary to prove that recovery is repeatable.

**Stop condition:** do not continue if stock recovery is unreliable.

### Gate B — stock-size dumper & bootloader truth *(Passed on gamepad hardware)*

1. Flash the stock-size `0xAE` dumper (`dumper`, `209 920 B`) and dump `bootloader_stock.bin` (`24 576 B`) and `dataflash_stock.bin` (`4 096 B`).
2. Confirm DataFlash layout, page-0 CRC (`0x935E`), and real bootloader limits (`0x6000..0x70000`, 106 sectors / 424 KB, `CS1` check at `0x20001C0A`).
3. Confirm repeatable stock restore.

### Gate C — extended MultiV2 *(Passed on gamepad hardware)*

1. **Done (52- & 56-sector):** accepted by real bootloader (`r79` parity verified through at least 63 sectors); `0xA0..0xA4` and `0xAE` work over USB and 2.4G (`read_memory(0x7FFD, 3, kind=1)` → `ffffff`, `2.4G reboot OK`); `0..31` and `0x200..0x5FF` DataFlash preserved; `BD_ADDR` reconnect, `HOOK_DISC`, `HOOK_RCURVE` (`0x14FEC`), `OP_FINISH` ACK, and hotkey hold rate (`120` ticks) verified; Windows `HID\...&IG_00` starts cleanly (`Status: OK / Prob: 0 / 0x00000000`, `XInput slot: 0`, 4-ch `hidapi`); iOS `0B13` pairs without warnings and isolated multi-host switching (`Windows 0B22 ↔ iPhone 0B13 ↔ DInput`) keeps bonds intact.
2. **Untested platforms:** Linux and macOS are hypothetical/expected compatibility (not yet hardware-tested).

### Quick hardware diagnostics

- Always remove stale Bluetooth pairings (*Forget This Device* / Windows BT settings) when changing profiles or DIS/PnP values.
- If BLE shuts down immediately after 1 blink, plug in USB and read live state via `0xAE`: `boot_mode` (`0x200097BF`), `conn_state` (`0x20009A28`), `shdn_rsn` (`0x20009A63`, `6` = `0x1288C`), `RAM_BD_ADDR` (`0x200097C0`), and `DF0` key 27 (`0x04..0x09`).
- On Windows, inspect `IG_00` error status via PowerShell:
  ```powershell
  Get-PnpDevice -PresentOnly | Where-Object { $_.InstanceId -match '045E|1812' } | ForEach-Object { $p = Get-PnpDeviceProperty -InstanceId $_.InstanceId -KeyName 'DEVPKEY_Device_ProblemCode','DEVPKEY_Device_ProblemStatus','DEVPKEY_Device_Service','DEVPKEY_Device_UpperFilters','DEVPKEY_Device_LowerFilters' -ErrorAction SilentlyContinue; $m=@{}; $p | ForEach-Object { $m[$_.KeyName]=$_.Data }; [pscustomobject]@{ Name=$_.FriendlyName; Status=$_.Status; Prob=$m['DEVPKEY_Device_ProblemCode']; NtStatus=('0x{0:X8}' -f ([uint32]($m['DEVPKEY_Device_ProblemStatus'] -as [int64]))); Svc=$m['DEVPKEY_Device_Service']; Up=($m['DEVPKEY_Device_UpperFilters'] -join ','); Lo=($m['DEVPKEY_Device_LowerFilters'] -join ','); Id=$_.InstanceId } } | Format-List
  ```
- In Chrome/Edge DevTools Console, verify WGI `trigger-rumble` support (note: `type` always remains `'dual-rumble'` for compatibility; check `effects` for `['dual-rumble', 'trigger-rumble']`):
  ```javascript
  navigator.getGamepads().filter(Boolean).map(g => ({id: g.id, type: g.vibrationActuator?.type, effects: g.vibrationActuator?.effects}))
  ```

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
| Rumble        | Motor enable mask, zero strength, duration/delay/loop boundaries, 5 modes (`0/1/2/3/4` incl. mirror, on-press, proportional, off), live `3->0` mute, gain 0/50/100%, stop behavior |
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
- Linux and macOS compatibility is hypothetical (not yet tested on hardware; Windows and iOS `0B13` are verified).
- Alternative entries into replaced stock highcode require ongoing static analysis.
- **Stage 5 (2.4G adapter):** Gates A–B (`gate_a_ad_stock.log`, `gate_b_ad_dumper.log`, `bootloader_ad_stock.bin`, `dataflash_ad_stock.bin`, `stock_df_read @ 0x000107A4` alignment, Flash ceiling `0x6000..0x70000`, no HW BOOT button), 48-sector (`0x30000`) flash acceptance, atomic A/B `AdPersistV2` (`0x400`, `seq=1`), live `0xA4` reboot, `Menu + LB + RB + A/B/X` (800 ms) mode-switch hotkey, Mode 0 `2DC8:2069` (`1000 Hz`), legacy Mode 1 `045E:0B22` (`HidUsb`, 20 B input, 4-ch RF rumble `L`/`LT`), and **Mode 2 `045E:0B00` single-IF Elite 2 GIP** (`bcdDevice=0x0408`, `38 B` `0x20` + `P1–P4`, 4-ch `0x09` vibration, stop-rumble on Sleep/`IDLE`/`cfg_epoch`, `active_tail` `200 ms`, `ad-rate` `500/250/125 Hz`) are all **verified on hardware** (composite `2DC8:206A` retired after `Wdf01000.sys` BSOD). Remaining adapter work is **Adapter v2.2** (EP0 HID hooks, DualSense Mode 3 `054C:0CE6`/`0DF2`, clean DInput `2DC8:206B` + optional PID `0x0F`). *(On the gamepad side, `0xAE` tail read `0x7FFD`, `0xA4` reboot over the 2.4G tunnel, BLE `0B22` `effects: ['dual-rumble', 'trigger-rumble']`, direct `hidapi` `LT`/`RT`/`OFF`, and `is_usb_conn()` USB LED fix are confirmed on hardware.)*
- Planned `v1.1+` items are tracked in [ROADMAP.md](ROADMAP.md).

These gaps feed directly into [ROADMAP.md](ROADMAP.md).
