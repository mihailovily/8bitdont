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
| `test_patch_sim.py`    | v1 Report Maps (`parse_hid_report_map` incl. `0xFE`/`Push`/`Pop`/bounds), input fields, paddle/share behavior, rumble timelines, selected RV32/WCH instructions, C.JALR same-register behavior | Real BLE enumeration, host drivers, interrupts, or hardware timing |
| `test_v2_sim.py`       | MultiV2 boot paths (`boot_mode=1/2`), profile identity, per-profile `bd_addr[3][6]` (incl. first-pair persistence & no double-rotation on `0x87654321`), atomic A/B `PersistV2` (`0x400`/`0x500`, migration, corrupt fallback, page 0 untouched), DIS `0x2A26`/`0x2A24`/`0x2A50`, `HOOK_MFG` (`"Microsoft"` + `s1 = maxLen` clamp), Flash `0B13` `202 B` / `0B22` `233 B` Report Maps (`0x0F:0x97` fix), `HOOK_GATT` (`26`/`18` attrs) & `HOOK_RPTM` (`1`/`0`), isolated SNV pairs (`0x7E00/7D00`, `0x7C00/7B00`, `0x7A00/7900`) + `HOOK_BOND` (`persist_save` failure guard) + `HOOK_BOND_ERASE` + `HOOK_WIPE` (`0x13692 -> 0x14C3E` + `0x7900..0x7C00`), `HOOK_DISC` (`0x08`×10 resume & streak reset, `0x13`×4 resume / 5th off, `0x15` off, `ble_connected=0`) + `HOOK_BLE_CONN`, BT-only white LED blink → TMOS `0x2000`, `0xA2` immediate `stop_rumble()` & `0xA2`/`0xA3` `LED_OFF` recovery, `v2_paddle_remap` (SRAM-resident) & no-chaining (`orig_btns`), exact Y-inversion center (`0x8000->0x8000`), `HOOK_RF_RMB` (4-ch + XInput gain/`RUMBLE_OFF`), `HOOK_RCURVE`, `HOOK_LED`, gain-scaled hotkey rumble/release, `0xAE` wraparound/`0x8000` bounds, 56-sector flasher, ABI & DInput parity | Real flash endurance, concurrent IRQs, Windows `xinputhid` enumeration, or iOS cache behavior |
| `test_flasher.py`      | Full/incremental mock flashing, post-write CRC failure, unsafe range/overlap rejection, wrong-address ACK rejection, bounded permanent-BUSY behavior, `parse_hid_report_caps` (`rid == 0`, `0xFE` bounds), `parse_dat` trailing header check, Linux `usage_page=0` interface filtering (incl. `045E:0B22`), device selection, open retries, tracing, `--no-verify` | The actual CH585 bootloader implementation or USB disconnect behavior |
| `test_config_proto.py` | Python ConfigV1 ↔ emulated firmware integration (`0x8000` DataFlash, `p0[0:256]` untouched, `("erase", "write")` failure matrix), strict `validate()`/`from_dict()` key & `flags` guards, JSON round-trip, reboot, DataFlash/flash reads, stock-size `0xAE` dumper, simulated 2.4G tunnel (`route=0x80 -> 0x00`, incl. `cli_24g.reboot()`), short-response and invalid-kind rejection | Physical HID framing, RF tunnel latency/disconnects, or a real dump's correctness |
| `test_adapter_sim.py`  | Adapter stock-size `0xAE` dumper (`176 640 B`), Adapter v2 switchable `XInput`/`045E:0B22` (EP0 descriptors/STALL, EP1 validator, EP2 OUT rumble, `AdConfigV1` persistence, separate valid-CRC/bad-flags & bad-CRC `0xA2` rejections, `0xA3` reset, `0xA4` TMOS task), cross-firmware E2E GP↔AD paddle suppression & 4-ch RF rumble, ABI preservation, and `kind=2` rejection | Real adapter bootloader recovery, RF delivery/timing, `045E:0B22` USB enumeration, or CH585 DataFlash driver alignment rules on silicon |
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
MultiV2 (56 sectors, 0x38000 / 229376 B):
  tail:       5772/19920 B (0x0003922C..0x0003A8B8)
  ram_state:  80/484 B @ 0x20003880
  input_slot: 8/10 B @ 0x200037FE
  ram_helper: 88/120 B @ 0x20003808
  hooks:      HOOK_LED 4/4, HOOK_SNV 4/4, HOOK_MFG 4/4, HOOK_RUMBLE 32/44,
              HOOK_DISC 4/8, HOOK_BLE_CONN 4/4, HOOK_BOND 4/4, HOOK_NAME 4/4,
              HOOK_GATT 4/4, HOOK_RPTM 4/4, HOOK_BOOT 6/6, HOOK_WIPE 4/4,
              HOOK_BOND_ERASE 6/6, HOOK_TMOS 4/8, HOOK_USB 10/18,
              HOOK_RF_RMB 4/10, HOOK_RCURVE 4/4, HOOK_PAD 4/4

v1 / dumper / ad_dumper:
  v1 0b13:    rmap=236 B, tail=444/464 B, input=398/614 B
  v1 0b22:    rmap=233 B, tail=444/464 B, input=426/614 B
  dumper:     tail=302/464 B @ 0x0003922C
  ad_dumper:  dead_ble=302/348 B @ 0x0001097E

Adapter v2:
  dead_ble1: 1816/2590 B (0x0000FB84..0x0001029C)
  dead_ble2: 530/566 B @ 0x000108A4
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

### Gate A — stock recovery *(Passed on gamepad hardware)*

1. Flash or restore the identified stock image using the established stock method.
2. Confirm normal runtime enumeration and operation.
3. Enter BOOT again and repeat the restore if necessary to prove that recovery is repeatable.

**Stop condition:** do not continue if stock recovery is unreliable.

### Gate B — stock-size dumper & bootloader truth *(Passed on gamepad hardware)*

1. Flash the stock-size `0xAE` dumper (`dumper`, `209 920 B`) and dump `bootloader_stock.bin` (`24 576 B`) and `dataflash_stock.bin` (`4 096 B`).
2. Confirm DataFlash layout, page-0 CRC (`0x935E`), and real bootloader limits (`0x6000..0x70000`, 106 sectors / 424 KB, `CS1` check at `0x20001C0A`).
3. Confirm repeatable stock restore.

### Gate C — extended MultiV2 *(52-sector verified; 56-sector ready for live re-flash)*

1. **Done (52-sector):** accepted by real bootloader; `0xA0..0xA4` and `0xAE` work over USB; `0..31` and `0x200..0x5FF` DataFlash preserved; `BD_ADDR` reconnect, `HOOK_DISC`, and `HOOK_RCURVE` (`0x14FEC`) verified.
2. **Ready to verify on 56-sector (`0x38000` / `229 376 B`):**
   - **Windows `Problem : 10` (`0xC0110004`) fix:** re-pair and confirm `HID\...&IG_00` starts cleanly with `0x0F:0x97` `75 04 95 01` + `HOOK_GATT` (18 attrs) + `HOOK_RPTM` (`mode=0`).
   - **Isolated SNV bonding & A/B `PersistV2`:** pair `0B22` and `0B13` with separate hosts, switch back and forth, and verify neither host drops its bond and DataFlash page 0 stays untouched.
   - **BT-only white LED blink, `0xA2`/`0xA3` recovery & `HOOK_DISC`:** verify 1/2/3 white blinks → preset `4/16` in BT mode (suppressed in USB mode), immediate `LED_OFF` disable/restore via `0xA2`/`0xA3`, immediate `RUMBLE_OFF` stop via `0xA2`, and `HOOK_DISC` (`0x08` timeout resumes & resets `disc_streak`, `0x13` powers off only on the 5th consecutive disconnect).
   - **Hotkey tactile rumble & release-before-reboot:** hold `Menu + LB + RB + A/B/X` (~1–1.5 s), feel gain-scaled short pulse (silent when `rumble_gain[0..1] == 0`), release all buttons, and confirm clean reboot into the new profile (not `BOOT`).
   - **iOS `0B13` DIS spoofing:** tap *Forget This Device* on iOS, re-pair `0B13`, and confirm `"Microsoft"` (`0x2A29`) + `"5.23.6.0"` (`0x2A26`) + `"1914"` (`0x2A24`) + `0x0523` (`0x2A50`) clear any warning.

### Quick hardware diagnostics

- Always remove stale Bluetooth pairings (*Forget This Device* / Windows BT settings) when changing profiles or DIS/PnP values.
- If BLE shuts down immediately after 1 blink, plug in USB and read live state via `0xAE`: `boot_mode` (`0x200097BF`), `conn_state` (`0x20009A28`), `shdn_rsn` (`0x20009A63`, `6` = `0x1288C`), `RAM_BD_ADDR` (`0x200097C0`), and `DF0` key 27 (`0x04..0x09`).
- On Windows, inspect `IG_00` error status via PowerShell:
  ```powershell
  Get-PnpDevice -PresentOnly | Where-Object { $_.InstanceId -match '045E|1812' } | ForEach-Object { $p = Get-PnpDeviceProperty -InstanceId $_.InstanceId -KeyName 'DEVPKEY_Device_ProblemCode','DEVPKEY_Device_ProblemStatus','DEVPKEY_Device_Service','DEVPKEY_Device_UpperFilters','DEVPKEY_Device_LowerFilters' -ErrorAction SilentlyContinue; $m=@{}; $p | ForEach-Object { $m[$_.KeyName]=$_.Data }; [pscustomobject]@{ Name=$_.FriendlyName; Status=$_.Status; Prob=$m['DEVPKEY_Device_ProblemCode']; NtStatus=('0x{0:X8}' -f ([uint32]($m['DEVPKEY_Device_ProblemStatus'] -as [int64]))); Svc=$m['DEVPKEY_Device_Service']; Up=($m['DEVPKEY_Device_UpperFilters'] -join ','); Lo=($m['DEVPKEY_Device_LowerFilters'] -join ','); Id=$_.InstanceId } } | Format-List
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
- The 2.4G wireless config tunnel (`--via-24g` / `route=0x80`) and Adapter v2 (`XInput` / `045E:0B22`, real RF delivery/timing for `9 B` `[0x03, ...]` frames — `stock_rf_enqueue` slot payload is statically confirmed as `64 B`, `0xA4` TMOS delay `80`, MS OS string `0xEE` STALL, and cross-firmware GP↔AD 4-ch RF rumble & paddle suppression) are only simulated; real RF timing, USB enumeration, disconnect behavior, and adapter BOOT recovery require hardware testing.
- Pending host-tool and C review items are tracked in [AUDIT_NOTES.md](AUDIT_NOTES.md).

These gaps feed directly into [ROADMAP.md](ROADMAP.md).
