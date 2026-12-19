# 8bitdont

Custom Xbox BLE firmware patcher and `r79` crypto tool for the **8BitDo Ultimate 3C+** (`v1.02`, WCH CH585).

Replaces the stock Android/DInput Bluetooth mode (`2DC8:2067`, 8-bit sticks, proprietary rumble) with native Xbox Wireless Controller BLE profiles: full 16-bit TMR stick resolution, 10-bit triggers with trigger-lock support, and 4-channel independent vibration (grips + Impulse Triggers).

> **Status:** All patches, `r79` encryption/decryption, checksums, and HID descriptors are verified via round-trip checks and an RV32IC simulator test suite (`tests/test_patch_sim.py`). Hardware testing on a physical unit is pending.

## Profiles

| Profile                       | Flag     | VID:PID               | Input Report | Windows       | Steam Input (`P1-P4`) | iOS / macOS   | Output Suffix       |
| ----------------------------- | -------- | --------------------- | ------------ | ------------- | ----------------------- | ------------- | ------------------- |
| **Xbox Series X\|S**    | `0b13` | `045E:0B13` (v5.09) | 16 B         | Native XInput | Standard Xbox           | Native        | `_XboxBLE.dat`    |
| **Xbox Elite Series 2** | `0b22` | `045E:0B22` (v5.13) | 19 B         | Native XInput | Independent `P1-P4`   | Standard Xbox | `_XboxElite2.dat` |

### Features

- **16-bit TMR sticks over BLE:** Reads the full unsigned 16-bit stick axes directly from controller RAM (`0x20009AFC` / `0x20009AF8`) instead of the stock 8-bit downscaled values.
- **10-bit triggers + stoppers:** Scales 8-bit triggers to 10-bit (`0..1023`) while preserving the hardware trigger-lock microswitches.
- **4-channel independent rumble:** Handles Xbox BLE Output Report ID `0x03` (8 bytes) with a 4-bit motor enable mask, direct `0..100` motor strength for left/right grips and left/right Impulse Triggers, plus `duration`, `delay`, and `loop_count` support for continuous rumble effects.
- **Smart paddles (`0b22`):** Exposes `R4` (`P1`), `PR` (`P2`), `L4` (`P3`), and `PL` (`P4`) with `profile = 0` so Steam Input reads them as separate buttons. If a paddle has an onboard hardware remap assigned (`0x2000DC1C..0x2000DC28`), the remap fires normally and its `P1-P4` bit is suppressed to avoid double inputs.
- **USB & 2.4G untouched:** Wired USB and 2.4G dongle modes keep stock firmware behavior.
- **Safe rollback:** The bootloader region (`0x0000..0x5FFF`) is never modified. Stock firmware can be restored in BOOT mode with `8BitDo_Update_Gamepad.exe`.

## Requirements

- Python 3.8+ (standard library only, no external dependencies)
- Stock firmware file `Ultimate_3C_Plus_r79_V1.02.dat` (not included in this repo)

Place the stock `.dat` file in `firmware/` or the repository root.

## Usage

### Interactive TUI

```bash
python patch_xbox_ble.py
```

Press Enter to select the default stock `.dat` file, then choose profile `1` (`045E:0B13`) or `2` (`045E:0B22`).

### CLI Mode

```bash
# Xbox Series X|S (045E:0B13)
python patch_xbox_ble.py -i firmware/Ultimate_3C_Plus_r79_V1.02.dat -p 0b13

# Xbox Elite Series 2 (045E:0B22)
python patch_xbox_ble.py -i firmware/Ultimate_3C_Plus_r79_V1.02.dat -p 0b22
```

### Run Automated Simulator Tests

Executes the patched RV32IC machine code in a local CPU/memory simulator against both profiles (all 11 buttons, 16 D-Pad states, 16-bit sticks, trigger stoppers, `P1-P4` smart remap, 4-channel rumble with loop/delay/stop, and USB/2.4G fallback):

```bash
python tests/test_patch_sim.py
```

### Standalone r79 Crypto Tool

```bash
# Decrypt stock gamepad/adapter images and verify checksums + round-trip
python r79_tool.py

# Recalculate checksums and re-encrypt a modified .bin back to .dat
python r79_tool.py pack Ultimate_3C_Plus_r79_V1.02.dat modified.bin
```

## Flashing & Rollback

1. **Verify stock rollback first:** Boot the controller into BOOT mode and confirm that `8BitDo_Update_Gamepad.exe` flashes the stock `Ultimate_3C_Plus_r79_V1.02.dat` cleanly.
2. **Flash the patched image:** Flash `Ultimate_3C_Plus_r79_V1.02_XboxBLE.dat` or `Ultimate_3C_Plus_r79_V1.02_XboxElite2.dat`.
3. **Re-pair Bluetooth:** Remove any existing Bluetooth pairing for the controller on your PC/phone/Mac and pair it again, so the OS reads the new PnP ID and HID Report Map.
4. **Steam Input paddles (`0b22` on Windows):** Enable *Xbox Extended Feature Support Driver* in Steam (Settings -> Controller).

## Technical Notes

- **MCU:** WCH CH585 (RV32IMAC + Zbs/Zbb + WCH XW compressed byte/halfword extensions), application flash base `0x00006000`.
- **r79 cipher:** 512-byte blocks (128 x 32-bit LE words), intra-block chaining (`CHAIN_ROT = 18`), `MASK_ROT = 17`, `STEP = 0x59505805`, `block_base = b * 0x04204200 + (b >> 6)`, and a 256-entry mirrored 16-bit seed table (`r79_masks.json`, XOR `0xF9`, including the block-383 `b & 0x80` quirk).
- **Checksums:** Dual 32-bit additive byte sums: CS1 at `0x33228` (`sum(bin[:img_end])`) and CS2 at `len - 4` (`sum(bin[:-4])`).

### Patch layout (v1.02)

| File offset                              | RAM / flash address | Size            | Purpose                                                                                                              |
| ---------------------------------------- | ------------------- | --------------- | -------------------------------------------------------------------------------------------------------------------- |
| `0x33080`                              | `0x20009774`      | 7 B             | BLE PnP ID (`045E:0B13` or `045E:0B22`)                                                                          |
| `0x330AC`                              | `0x200097A0`      | 1 B             | GATT Output Report Ref ID (`0x05` -> `0x03`)                                                                     |
| `0x3322C`                              | `0x0003922C`      | 464 B free tail | HID Report Map + 4-ch rumble handler + independent trigger PWM hook (454/464 B for `0b13`, 442/464 B for `0b22`) |
| `0x003802`                             | `0x200037FE`      | 614 B slot      | Leaf RV32IC Input Report builder (406 B for `0b13`, 516 B for `0b22`)                                            |
| `0x0024AE`, `0x0024CE`, `0x00251E` | n/a                 | n/a             | BLE dedup & notification lengths (17/16 B or 20/19 B)                                                                |

## Repository Structure

```text
.
├── patch_xbox_ble.py       # Interactive / CLI firmware patcher (0B13 & 0B22)
├── r79_tool.py             # r79 decrypt/encrypt & checksum utility
├── r79_masks.json          # Recovered 256-entry r79 mask table
├── tests/
│   └── test_patch_sim.py   # RV32IC simulator & full patch verification suite
├── tools/
│   ├── make_elf.py         # Builds ELF with CH585 Flash/SRAM segments for IDA/Ghidra
│   └── find_paddles.py     # Scans firmware for paddle bits and remap slots
└── firmware/               # Local .dat / .bin / .elf files (gitignored)
```

## Credits & References

- [aeromodes/8cryptdo](https://github.com/aeromodes/8cryptdo): 8BitDo firmware container and cipher architecture reference
- [ClosetPie107/8bitdo-u2w-custom-firmware](https://github.com/ClosetPie107/8bitdo-u2w-custom-firmware): Xbox Series (`0B13`) and Elite Series 2 (`0B22`) BLE HID descriptor and report layout reference
- [libsdl-org/SDL](https://github.com/libsdl-org/SDL): `SDL_hidapi_xboxone.c` paddle and profile byte parsing reference

## Disclaimer

This project is provided for educational and personal use only. Flashing modified firmware carries inherent risk: always keep the stock firmware on hand and use at your own risk. No proprietary 8BitDo firmware files are included in this repository.
