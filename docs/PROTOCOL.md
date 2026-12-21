# 8BitDo Ultimate 3C+ (`v1.02`, WCH CH585) Protocol & System Notes

Reverse-engineered documentation for the bootloader HID flashing protocol, USB vendor HID channel, DataFlash layout, BLE identity, and LED controller.

## 1. Bootloader HID Flashing Protocol (`8BitDo_Update_Gamepad.exe`)

### Device Discovery

- Checked via `HidD_GetAttributes` and `HidP_GetCaps` against a 3-entry table at `0x438670` (10 bytes/entry: `VID`, `PID`, `UsagePage`, flags).
- Known USB VID/PID pairs:

| VID:PID       | Mode                 | Interfaces / HID                                                                 | Report size |
| ------------- | -------------------- | -------------------------------------------------------------------------------- | ----------- |
| `2DC8:2065` | BOOT (bootloader)    | Vendor HID, `Usage Page 0xFFA0` (fallback `0x0000`)                          | 64 B        |
| `2DC8:2066` | Gamepad working mode | `if0` XInput + `if1` Vendor HID (`0xFFA0`), `IN = 0x02` / `OUT = 0x81` | 64 B        |
| `2DC8:2069` | 2.4G adapter (XInput) | `if0` XInput (`EP 0x81`/`0x02`, 32 B) + `if1` Vendor HID (`0xFFA0`, `IN = 0x02` / `OUT = 0x81`) | 64 B (if1) |
| `045E:0B22` | Adapter v2 Mode 1 (USB HID) | `if0` HID Elite 2 (229 B Report Map, `EP 0x81`/`0x02`, 32 B) + `if1` Vendor HID (`0xFFA0`, `IN = 0x02` / `OUT = 0x81`) | 64 B (if1) |

- Input/Output Report IDs and report lengths (64 B) are read dynamically from HID preparsed caps (`HidP_GetValueCaps`).

### Packet Format (Host -> Bootloader, 64 B)

`sub_401380` prepends the HID Output Report ID at byte `0`, followed by the 63-byte payload built in `sub_4022C0`:

| Byte offset (in HID report) | Payload offset (`v8`) | Type       | Field         | Notes                                                                                                                                        |
| --------------------------- | ----------------------- | ---------- | ------------- | -------------------------------------------------------------------------------------------------------------------------------------------- |
| `0`                       | -                       | `u8`     | `report_id` | Output Report ID from HID caps                                                                                                               |
| `1`                       | `0`                   | `u8`     | `magic`     | Always `0x05`                                                                                                                              |
| `2..3`                    | `1..2`                | `u16 LE` | `opcode`    | Command ID (`0xC0`, `0xC3`, `0x04`, `0x03`, `0x02`, `0x07`)                                                                      |
| `4..5`                    | `3..4`                | `u16 LE` | `flags`     | `0x0000` in standard commands                                                                                                              |
| `6..7`                    | `5..6`                | `u16 LE` | `chunk_len` | `erase_size` when `opcode == 0x04`, otherwise payload length (`<= 46`; `sub_4022C0` clamps larger values, e.g. `0x30`, down to 46) |
| `8..9`                    | `7..8`                | `u16 LE` | `crc16`     | CRC-16 of `data[0..chunk_len]`, or `0` if no payload                                                                                     |
| `10..13`                  | `9..12`               | `u32 LE` | `param_len` | Total image size (`0x03`), `0x1000` (`0x04`), sector size (`0xC3`), or `48` (`0xC0`)                                             |
| `14..17`                  | `13..16`              | `u32 LE` | `address`   | Target flash address (`addr \| flag`; `flag = 0` when base is `0x5000` or `0x6000`, else `0x80000000`)                              |
| `18..63`                  | `17..62`              | `u8[46]` | `data`      | Up to 46 bytes (`0x2E`) of payload                                                                                                         |

### Response Format (Bootloader -> Host, 64 B)

| Byte offset | Type       | Field         | Notes                                                          |
| ----------- | ---------- | ------------- | -------------------------------------------------------------- |
| `0`       | `u8`     | `report_id` | Input Report ID from HID caps                                  |
| `1`       | `u8`     | `magic`     | Must be `0x05`                                               |
| `2..3`    | `u16 LE` | `status`    | `0x0000` = OK, `0x0010` = busy (keep polling during erase) |
| `4..5`    | `u16 LE` | `opcode`    | Echoed command ID                                              |
| `14..17`  | `u32 LE` | `address`   | Echoed `address & 0x3FFFFFFF` (verified on `0xC3`)         |
| `18..19`  | `u16 LE` | `crc16`     | Sector CRC-16 returned by `0xC3`                             |

### CRC-16 (`sub_402020`)

- Algorithm: `CRC-16/MODBUS` - bitwise LSB-first (reflected), `poly = 0xA001` (reflected `0x8005`), `init = 0xFFFF`, `xorout = 0x0000`.
- 2-entry table `word_447120` (`0x447120`): `[0x0000, 0xA001]` (index = low bit of the running CRC, XORed in after each right shift).

### Opcodes & Flashing Flow (`sub_404600`)

| Opcode   | Name                                                    | Request payload                                                                                                              | Behavior                                                                                                                   |
| -------- | ------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------- |
| `0xC0` | Init / handshake (`OP_INIT = 0x00C0`, `sub_402600`) | Empty payload: `chunk_len = 46` (clamped in `sub_4022C0` from `0x30`), `param_len = 48`, `addr = 0`, `crc16 = 0` | Session start / header check (`sub_403E90`); response carries up to 46 B of device info starting at response byte `18` |
| `0xC3` | Sector CRC                                              | `u32[3] = {addr, size, 0}` (12 B)                                                                                          | Returns 16-bit CRC of existing 4 KB flash sector; if equal to `.dat` chunk CRC, sector is skipped                        |
| `0x04` | Erase sector                                            | None (`chunk_len = 4096`)                                                                                                  | Erases 4 KB sector at `addr`; the stock updater resets its timeout on `status == 0x10`                               |
| `0x03` | Write chunk                                             | Up to 46 B raw encrypted `.dat` payload                                                                                    | Writes chunk at `addr` with `param_len = payload_len`                                                                  |
| `0x02` | Alt write                                               | Same as `0x03` (`sub_402560`, `a5 == 0`)                                                                               | Unused by standard flash loop                                                                                              |
| `0x07` | Finish / reboot                                         | None                                                                                                                         | Commits update and reboots device                                                                                          |

The updater transmits the raw encrypted payload straight from the `.dat` file in 4096-byte sectors starting at `base_addr` (`0x6000` for CH585); decryption happens inside the bootloader.

### `core/flasher.py` Safety Policy

The Python client deliberately adds checks that are not supplied by the image header:

- erase ranges must stay within the half-open interval `[0x6000, 0x3A000)`;
- section bases must be 4096-byte aligned and payload lengths must match the actual data;
- sections whose erase sectors overlap are rejected before any HID write;
- WRITE/ERASE success responses may echo either zero or the expected masked address; other nonzero addresses are rejected;
- ERASE has a bounded poll/retry budget even if the device returns `STATUS_BUSY` forever;
- every rewritten sector is CRC-verified before `OP_FINISH` unless verification was explicitly disabled;
- a short HID write is an error, not a successful command.

The stock updater's handling of `BUSY` and the Python client's finite timeout are intentionally different policies.

---

## 2. USB Composite Interfaces (`3c_plus_gp.bin`, `v1.02`)

- Device Descriptor: file `0x32F94` (RAM `0x20009688`), `VID=0x2DC8`, `PID=0x2066`, `bcdDevice=0x0100`.
- Config Descriptor: file `0x31BA0` (VA `0x00037BA0`, 80 B, 2 interfaces):
  - `if0`: XInput (`FF/5D/01`), EP `0x81` IN / `0x02` OUT (32 B, 1 ms / 2 ms).
  - `if1`: Vendor HID (`03/00/00`), EP `0x83` IN / `0x03` OUT (64 B, 1 ms).
- `if1` HID Report Descriptor: file `0x31BF0` (VA `0x00037BF0`, 33 B, `Usage Page 0xFFA0`):
  - Input Report ID `0x02`: 63 B payload (64 B total).
  - Output Report ID `0x81`: 63 B payload (64 B total).

### Stock Vendor HID Dispatcher (`0x0001450A`)

Incoming packets on `if1` (`OUT Report ID 0x81`) are checked for `buf[0]` route: `0x00` for direct USB requests, or `0x80` when tunneled via the stock 2.4G adapter (the gamepad's RF ch `3` handler at `0x00014DE6` masks `route &= 0x1F` before calling `0x0001450A`). `buf[1]` is the command ID. Responses are sent via `send_vendor_rsp(cmd, data, len)` at `0x000144B8` (`[0]=0x02, [1]=0x00, [2]=cmd, [3..63]=payload`).

| Cmd (`buf[1]`) | Address | Action |
| --- | --- | --- |
| `0x1F` | — | Replies with `0x20` + 6-byte `BD_ADDR` from `0x200097C0` |
| `0x21` | — | If `buf[2] == 0`, replies with `0x22` + 10 bytes of firmware metadata/version |
| `0x36` | `0x000147D8..0x0001498B` | Factory calibration & self-test (`buf[2] = 1..8`, jump table at `0x00037C90`; accesses DataFlash block `0x200..0x5FF` + CRC `0x20000D1A` + LED presets) |
| `0x50` | — | Posts TMOS event `0x4000` to task `[0x200097C7]` — software entry into BOOT mode |
| `0x51` | `0x000145A2` | Read factory info / calibration (`0x13808`, `0x156A6`), replies 10 B |
| `0x52` | `0x00014562` | No-op (`ret`) |
| `0x53` | `0x00014696` | Write `NV ID 26` + reply 10 B |
| `0x54` | `0x000146D4` | Read `NV ID 26` (4 B) |
| `0x55` | `0x000146EC` | Write `NV ID 29` (`0x20009B60`) |
| `0x56` | `0x00014706` | Read `NV ID 29` (5 B) |
| `0x57` | `0x000145D0` | Runtime / test mode switch (`buf[2] < 7`) |
| `0x58` | `0x00014634` | 4-ch rumble test (`set_rumble_4ch`, 600 s) |
| `0x59` | `0x0001471E` | Read / write / reset `NV ID 32` + LED preset |
| `0x77` | — | Ping: echoes `0x77` with a zero-byte payload |
| `0xA0..0xAF` | — | Unused in stock; MultiV2 implements only the subset documented below |

### MultiV2 Custom Vendor Commands

| Cmd (`buf[1]`) | Action |
| --- | --- |
| `0xA0` | Info: `8B`, protocol version, active profile, config size, feature flags |
| `0xA1` | Read the 36-byte `ConfigV1` |
| `0xA2` | Validate and persist `ConfigV1`; status `0=OK`, `1=bad config`, `2=DataFlash error` |
| `0xA3` | Reset `ConfigV1` to defaults and persist it |
| `0xA4` | Reply, then reset the MCU |
| `0xAE` | Read `{u32 addr, u8 len <= 55, u8 kind}`; `kind=0` address space, `kind=1` DataFlash. Response is `{u32 echoed_addr, u8 status, data...}`. Nonzero status reports DataFlash failure or an invalid kind. |

The stock-size `dumper` image (`format=3`, `209 920 B`) implements only `0x77`, `0xA0`, and `0xAE` on top of stock firmware: its `0xA0` reply is `['8', 'B', 0, 0, 0, 0x80]` (`version=0`, `cfg_size=0`, `features=0x80`).

`ConfigV1` occupies DataFlash bytes `32..67`. Its CRC-16 is the stock `0x20000D1A` algorithm over bytes `0..33`; saving the config also recalculates the page CRC at `254..255` and preserves stock bytes `0..31`.

### MultiV2 ConfigV1 binary layout

All multi-byte fields are little-endian. `core/config_proto.py` uses struct format `<H6B4B4B4IHH` (36 bytes).

| Offset | Type | Field | Valid values / default |
| --- | --- | --- | --- |
| `0..1` | `u16` | `magic` | `0x4238` |
| `2` | `u8` | `version` | `1` |
| `3` | `u8` | `size` | `36` |
| `4` | `u8` | `ble_profile` | `0=DInput`, `1=0B13`, `2=0B22`; default `2` |
| `5` | `u8` | `flags` | Bit `0=INV_LY`, `1=INV_RY`, `2=SHARE_STAR`, `3=SAME_BDADDR`; default `0` |
| `6` | `u8` | `rumble_mode` | `0=native 4ch`, `1=merge triggers to grips`, `2=off`; default `0` |
| `7` | `u8` | `led_mode` | `0=profile blink+stock`, `1=stock`, `2=off`; default `0` |
| `8..11` | `u8[4]` | `rumble_gain` | L, R, LT, RT; each `0..100` percent; default `100` |
| `12..15` | `u8[4]` | `deadzone` | LS, RS, LT, RT; each `0..50` percent; default `0` |
| `16..31` | `u32[4]` | `paddles` | Hardware masks in PR, PL, L4, R4 order; zero exposes independent P1–P4; default all zero |
| `32..33` | `u16` | `reserved` | Zero in ConfigV1; do not reinterpret without a versioned migration |
| `34..35` | `u16` | `crc16` | Stock CRC over bytes `0..33` |

JSON keys match the field names. `rumble_gain`, `deadzone`, and `paddles` are four-element arrays; `flags` is the numeric bitmask, not an object of booleans.

### MultiV2 request and response rules

| Command | Request after `buf[1]` | Successful response payload after response command |
| --- | --- | --- |
| `0xA0` | None | Six bytes: ASCII `8B`, version, active profile, config size, feature flags |
| `0xA1` | None | Exactly 36 ConfigV1 bytes |
| `0xA2` | Exactly 36 ConfigV1 bytes | One status byte: `0=OK`, `1=validation/CRC`, `2=DataFlash` |
| `0xA3` | None | One status byte: `0=OK`, `2=DataFlash` |
| `0xA4` | None | One zero status byte, followed by MCU reset |
| `0xAE` | Six bytes `<IBB`: address, length, kind | Four-byte echoed address, one zero status byte, then `length` data bytes |

For `0xAE`, `kind=0` reads the MCU address space and `kind=1` reads DataFlash. The firmware silently clamps `len > 55` down to `55` while returning `status = 0` (to preserve flash tail headroom in MultiV2, `dumper`, `ad_dumper`, and `adapter_v2`) and reads DataFlash into a 4-byte-aligned scratch offset (`rsp + 8`) before shifting down to `rsp + 5`. Hosts (`core/config_proto.py` and `flash.html`) use `MEM_MAX_CHUNK = 52` (a multiple of 4) so successive chunk addresses and lengths stay word-aligned. Hosts validate the echoed address and explicit status, and reject a successful response shorter than `5+length`. Error responses contain the address and nonzero status without data, so fixed 64-byte HID reports cannot disguise an error as zero-filled data. Other `kind` values return an error rather than dereferencing an address. Callers must request only valid mapped addresses; arbitrary address reads are a service/debug facility, not a memory-safety boundary.

`0xA5..0xAD` and `0xAF` currently have no MultiV2 handler. Do not infer success from a missing response. The host also validates nonempty status responses and minimum lengths for BD_ADDR and info replies.


### Software Entry into BOOT Mode (USB `if1`, cmd `0x50`)

Send a 64 B Output Report on `if1` with Report ID `0x81`, `buf[0] = 0x00`, `buf[1] = 0x50` and the rest zero:

```text
[0x81, 0x00, 0x50, 0x00, 0x00, ... 0x00]   (64 B)
```

Execution chain:

1. Vendor HID dispatcher `0x0001450A` matches cmd `0x50` and posts TMOS event `0x4000` to the task stored at `[0x200097C7]`.
2. The task's event handler `0x00013C1C` handles `0x4000` by calling `0x00013A34`.
3. `0x00013A34` writes the BOOT magic `[0x20017F84] = 0x5A5AA5A5`, resets the USB peripheral and jumps to the reset vector (`jr 0`), so the bootloader starts and the device re-enumerates as `2DC8:2065`.

---

## 3. DataFlash / NV Storage Layout

- Low-level DataFlash drivers: `0x000141C6` (read), `0x000141EE` (erase), `0x00014294` (write).
- Key-Value wrappers: `NV_read(id, buf, len)` at `0x00015618`, `NV_write(id, buf, len)` at `0x000156D6`.
- Uses a single 256-byte DataFlash page at offset `0x0000`:
  - `0..31`: stock fields `ID 26..33` (`ID 27/28` = 6-byte `BD_ADDR` slots, `ID 29` = `0x20009B60`, `ID 31` = `[0x200097D8]` rumble mirror flag).
  - `32..253`: **222 bytes free** (preserved automatically on every stock `NV_write` read-modify-write cycle).
  - `254..255`: page CRC-16 computed via `0x20000D1A`.

---

## 4. BLE Identity & LED Controller

- **`BD_ADDR` loader (`0x00013864`):** loads 6-byte address into RAM `0x200097C0` (from NV `ID 27/28` or InfoFlash `0x0007F018` with OUI `E4:17:D8`). Byte `0` (`0x200097C0[0]`) is the LSB incremented by stock mode switching (`0x00013916`).
- **BLE Device Names (`HidEmu_Init`, `0x00012A22`):**
  - `adv_data`: RAM `0x200094A4` (file `0x32DB0`, 31 B).
  - `scan_rsp`: RAM `0x200094C4` (file `0x32DD0`, 21 B).
  - GAP Device Name: flash `0x0003783C` (file `0x3183C`, 19 B, `"8BitDo Ultimate 3C+"`).
- **LED Controller (GPIO-driven, 3 channels):**
  - Masks: `1` = `PB14`, `2` = `PA8`, `4` = `PA12` (state table at `0x20009D94`, 12 B stride).
  - `0x00010334(mask, on)`: direct GPIO set/clear.
  - `0x000103D6(mask, mode)`: stock preset patterns.
  - `0x00010514(mask, blink_count, duty_pct, period_ticks)`: custom blink patterns (usable for 1..4 profile-selection blinks at boot).

---

## 5. 2.4G Adapter (`Ultimate_3C_Plus_Adapter_r79_V1.02.dat`, WCH CH585)

- **Image & MCU:** WCH CH585 (`r79 v1.02`, `PID = 0x2069`, `base = 0x00006000`, payload `176 640 B` / `0x2B200`, `img_end = 0x2B1F8`, `0 B` free tail).
- **Memory map:** `.highcode` `0x00004..0x07D78 -> 0x20000000..0x20007D74`, `.data` `0x2ABAC..0x2B1F8 -> 0x20007D74..0x200083C0`, `.bss` `..0x2000D9D8`, `GP = 0x20008A38`, `_start = 0x0000DD78`, `main = 0x200025DA`.
- **Active radio mode:** `[0x2000827C] == 2` (proprietary 2.4G PHY; the `== 1` BLE `GAPRole`/`GGS` branch is dead SDK template code).
- **USB modes:**
  - `2DC8:2069` (active, `0x0002FC0C`, 80 B): `if0` XInput (`EP 0x81` IN 32 B / 1 ms = 1000 Hz, `EP 0x02` OUT 32 B / 2 ms) + `if1` Vendor HID (`Usage Page 0xFFA0`, `IN = 0x02`, `OUT = 0x81`, 64 B).
  - `2DC8:207D` (idle, `0x0002FC8C`, 41 B): single Vendor HID (`0xFFA0`, `EP 0x83`/`0x03`, 64 B).
- **RF ↔ USB bridge:**
  - **Game input (RF type `0x21`, 14 B):** `u32 btns` (same bit layout as gamepad, including raw paddles `21/25/26/30`), `u16 LX/LY`, `u16 RX/RY`, `u8 LT/RT` → converted to 20 B XInput in `0x20003CDA`.
  - **Rumble (RF ch `2`):** stock 8 B XInput OUT (`00 08 ...`) forwarded to gamepad (`0x00014DDA -> 0x0001516C`, 2-channel grips). MultiV2 installs `HOOK_RF_RMB` at `0x00014D6C` (`v2_rf_rumble_hook`): packets starting with `0x03` invoke `ble_rumble_handler(buf + 1, len - 1, 3)` for 4-channel rumble, `00 08` with `len >= 5` falls through to stock XInput (`0x00014D76`), and empty/other frames exit via `0x00014DCE`.
  - **Smart paddles (`HOOK_PAD`):** MultiV2 hooks `0x200036FC` → `v2_paddle_remap` (`RAM_HELPER`), clearing a raw paddle bit (`30/25/21/26` for `R4/PR/L4/PL`) when its hardware remap slot (`0x2000DC1C..0x2000DC28`) is non-zero so `rf14` carries either the remapped button or the raw `P1–P4` bit, never both.
  - **USB `if1` local vs 2.4G tunnel (`0x20003BF0`):**
    - `route = 0x00` (`[0x81, 0x00, cmd, ...]`): handled locally by adapter (`0x20003414`: `0x21`, `0x50` BOOT via `0x5A5AA5A5 @ 0x20017F84`, `0x51..0x5B`, `0x77`).
    - `route = 0x80` (`[0x81, 0x80, cmd, ...]`): transparently tunneled over 2.4G (ch `3`) to the gamepad (`0x00014DE6` masks `route &= 0x1F` → `0x0001450A`), allowing wireless MultiV2 `ConfigV1` (`0xA0..0xA4`) and `0xAE` dumps through the stock adapter without patching it.

### Adapter v2 (`AdConfigV1` and Switchable `045E:0B22` Mode)

`patch_adapter.py -p v2` (`format: 2`, `176 640 B`, suffix `_Switchable0B22`) stores `AdConfigV1` at DataFlash bytes `32..39` (page CRC at `254..255`, stock CRC-16 helper `0x20000F7C`), struct `<H4BH` (8 bytes):

| Offset | Type | Field | Valid values / default |
| --- | --- | --- | --- |
| `0..1` | `u16` | `magic` | `0x4441` (`AD` LE) |
| `2` | `u8` | `version` | `1` |
| `3` | `u8` | `size` | `8` |
| `4` | `u8` | `usb_mode` | `0` = Stock XInput (`2DC8:2069`), `1` = USB HID Xbox Elite 2 (`045E:0B22`); default `0` |
| `5` | `u8` | `flags` | Bit `0` = `SHARE_STAR` (Star button → Share in Mode 1); default `0` |
| `6..7` | `u16` | `crc16` | Adapter CRC-16 (`0x20000F7C`) over bytes `0..5` |

Local vendor commands (`route = 0x00`, `ad_usb_cmd` in `DEAD_BLE2`):

- `0x77`: ping (empty payload).
- `0xA0`: `['8', 'B', 1, active_mode, 8, 0x02]` (`is_adapter_v2`: `bool(features & 0x02) and cfg_size == 8`).
- `0xA1`: returns 8-byte `AdConfigV1` (recomputes CRC in stack reply buffer).
- `0xA2`: validates & persists `AdConfigV1` (`0=OK`, `1=bad config`, `2=DataFlash error`).
- `0xA3`: resets `AdConfigV1` to defaults (`usb_mode=0, flags=0`) and persists (`0=OK`, `2=DataFlash error`).
- `0xA4`: replies `0x00`, then schedules `stock_tmos_start_task(*RAM_USB_TASK, 4, 80)` (matching stock adapter event `4`).
- `0xAE`: same `{u32 addr, u8 len <= 55, u8 kind}` reader as MultiV2 (clamps `n > 55 -> 55`).

In **Mode 1 (`045E:0B22`, `bcdDevice=0x0513`)**:

- **USB config descriptor (`73 B`):** `if0` HID gamepad (`229 B` Report Map, EP `0x81` IN 32 B / 1 ms, EP `0x02` OUT 32 B / 2 ms) + `if1` vendor HID (`0xFFA0`, stock `33 B` Report Map at `0x0002FC5C`, EP `0x83` IN / `0x03` OUT 64 B / 1 ms).
- **Strings / EP0:** index `1` `"Microsoft"` (`20 B`), index `2` `"Xbox Wireless Controller"` (`50 B`); MS OS string (`0xEE`) and `wIndex` high byte `!= 0` are STALLed; LangID (`0`) falls through to stock EP0.
- **Data path:** `ad_validate_ep1` accepts `pkt[0] == 1` in Mode 1 (`pkt[0] == 0 && pkt[1] == 20` in Mode 0); `ad_build_0b22_report` converts `rf14` to a `20 B` Report ID `0x01` Elite 2 input packet (trigger locks + 10-bit triggers + `hat_lut` + `SHARE_STAR` or `View+Menu` Share + `P1–P4` byte); `ad_ep2_rumble_hook` forwards `a3 == 3 && len >= 7` (`[0x03, ...]`) to RF channel `2` (`stock_rf_enqueue @ 0x20000D44`), pairing with MultiV2 `HOOK_RF_RMB`.

```mermaid
flowchart LR
  Host["Host (core.config_proto --via-24g / flash.html)"] -->|"OUT 0x81 [0x80, cmd, ...]"| Adapter["2.4G Adapter 2DC8:2069 (0x20003BF0)"]
  Adapter -->|"route < 0 (sext.b): RF ch 3"| Gamepad["Gamepad MultiV2 / Dumper (0x00014DE6)"]
  Gamepad -->|"route &= 0x1F -> 0x0001450A"| Handler["usb_custom_cmd / usb_dumper_cmd"]
  Handler -->|"send_vendor_rsp (0x000144B8 -> 0x20000B00 ch 3)"| Adapter
  Adapter -->|"IN 0x02 [0x00, cmd, ...]"| Host
```

**Still unverified on hardware:** adapter BOOT PID/recovery procedure, RF round-trip latency/timeout budget for `0xAE` dumps over 2.4G, `stock_rf_enqueue` max payload (`9 B` `[0x03, ...]`), Adapter v2 `0xA4` TMOS delay (`80` ticks), and real-host `045E:0B22` enumeration / MS OS string STALL behavior.
