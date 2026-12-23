# 8BitDo Ultimate 3C+ (`v1.02`, WCH CH585) Protocol & System Notes

Reverse-engineered documentation for the bootloader HID flashing protocol, USB vendor HID channel, DataFlash layout, BLE identity, and LED controller.

## 1. Bootloader HID Flashing Protocol (`8BitDo_Update_Gamepad.exe`)

### Device Discovery

- Checked via `HidD_GetAttributes` and `HidP_GetCaps` against a 3-entry table at `0x438670` (10 bytes/entry: `VID`, `PID`, `UsagePage`, flags).
- Known USB VID/PID pairs:

| VID:PID       | Mode                 | Interfaces / HID                                                                 | Report size |
| ------------- | -------------------- | -------------------------------------------------------------------------------- | ----------- |
| `2DC8:2065` | Gamepad BOOT (bootloader) | Vendor HID, `Usage Page 0xFFA0` (fallback `0x0000`)                          | 64 B        |
| `2DC8:2068` | Adapter BOOT (bootloader) | Vendor HID (`8BitDo 81HLR Boot`), `Usage Page 0xFFA0` (fallback `0x0000`)    | 64 B        |
| `2DC8:2066` | Gamepad working mode | `if0` XInput + `if1` Vendor HID (`0xFFA0`), `IN = 0x02` / `OUT = 0x81` | 64 B        |
| `2DC8:2069` | 2.4G adapter (XInput) | `if0` XInput (`EP 0x81`/`0x02`, 32 B) + `if1` Vendor HID (`0xFFA0`, `IN = 0x02` / `OUT = 0x81`) | 64 B (if1) |
| `045E:0B22` | Adapter v2.1 Mode 1 (legacy USB HID) | `if0` HID Elite 2 (233 B Report Map, `EP 0x81`/`0x02`, 32 B) + `if1` Vendor HID (`0xFFA0`, `IN = 0x02` / `OUT = 0x81`) | 64 B (if1) |
| `045E:02D1` | Adapter v2.1 Mode 2 (Native GIP) | Single-interface `bDeviceClass=0xFF/47/D0`, `32 B` cfg (`XGIP10`, `EP 0x02`/`0x81`, 64 B; ~333 Hz pacing); `0xFFA0` in `2DC8:207D` *(composite `2DC8:206A` retired after `Wdf01000.sys` BSOD)* | 64 B (GIP) |
| `2DC8:206B` | *(Planned v2.2)* Mode 1 (clean DInput) | Composite `MI_00` HID Gamepad (6 axes + `Hat` + 20 buttons incl. `P1–P4` + PID `0x0F`, 1000 Hz) + `MI_01` `0xFFA0` | 64 B (if1) |
| `054C:0CE6` / `0DF2` | *(Planned v2.2)* Mode 3 (DualSense / Edge) | Composite `MI_00` DualSense HID (`64 B` IN / `48 B` OUT, 1000 Hz, Feature `0x05`/`0x09`/`0x20`) + `MI_01` `0xFFA0` | 64 B (if1) |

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

### Real Bootloader Internals & Expansion Limits (`2DC8:2065`, hardware dump)

Dumped from physical hardware (`bootloader_stock.bin`, `24 576 B`, SHA-256 `ed41319325bb0010ebe21a75a82e50754148ad938b96098171c00e922501a2ae`):

- **Footprint & startup:** occupies `0x0000..0x3458` (`13 400 / 24 576 B`), entry `0x0000 -> j 0x24FC (_start)`, copies `.highcode` to `0x20000000..0x200001FC`, jumps to `0x20000150` (`sp = 0x20017F80`, `gp = 0x20002CF8`).
- **App verification at boot (`0x20001C0A`, `verify_image`):** checks `VID:PID = 2DC8:2066` at `0x6004`, reads `img_end` (`[0x6014]`, stock `0x33228`), and verifies the 32-bit additive sum `CS1` over `0x6000..0x6000+img_end`. **Tail bytes after `CS1` (`0x3922C..`) and `CS2` do not cap the image length at startup.** (`0x20001E02` is a deferred OTA check reading DataFlash offset `0x300`.)
- **Flash erase/write bounds (`0x25DA` / `0x2646`):** enforces `(addr - 0x6000) < 0x6A000` and `addr + len <= 0x00070000` — the real bootloader permits erasing/writing the **entire CH585 Code Flash `0x00006000..0x00070000` (424 KB / 106 sectors)**. `r79` decryption matches `r79_tool.py` through at least **63 sectors**.
- **Host expansion path:** `core/flasher.py` now sets `APP_FLASH_END = 0x70000` (106 sectors / 424 KB, matching `0x25DA`/`0x2646`), and MultiV2 uses **56 sectors (`0x38000`)** while keeping `img_end`/`CS1` intact.
- **Hardware BOOT trigger:** holding **`LB + RB`** during power-on or reset forces the bootloader into `2DC8:2065`.

### `core/flasher.py` Safety Policy

The Python client deliberately adds checks that are not supplied by the image header:

- erase ranges must stay within the half-open interval `[0x6000, 0x70000)`;
- `DAT_TO_BOOT_PID` binds `.dat` PIDs to their matching BOOT PID (`0x2066 -> 0x2065`, `0x2069 -> 0x2068`), preventing gamepad firmware from being flashed to the adapter or vice versa;
- `--backup-dir` copies the input `.dat` **before** `--auto-boot` reboots the device into BOOT mode;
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
| `0xA4` | Reply `0x00`, then schedule deferred soft reset via TMOS event `0x2000` (`80` ticks / `50 ms`) on `*RAM_TMOS_TASK` (`0x200097C7`) → `0x000139D8` |
| `0xAE` | Read `{u32 addr, u8 len <= 55, u8 kind}`; `kind=0` address space, `kind=1` DataFlash. Response is `{u32 echoed_addr, u8 status, data...}`. Nonzero status reports DataFlash failure or an invalid kind. |

The stock-size `dumper` image (`format=3`, `209 920 B`) implements only `0x77`, `0xA0`, and `0xAE` on top of stock firmware: its `0xA0` reply is `['8', 'B', 0, 0, 0, 0x80]` (`version=0`, `cfg_size=0`, `features=0x80`).

MultiV2 persists `ConfigV1` inside **`PersistV2` (64 B)** at alternating A/B DataFlash pages `0x0400` and `0x0500` (never erasing or modifying stock page 0); if both A/B slots are empty/invalid, boot migrates legacy `ConfigV1` from `p0[32..67]` (if valid). Adapter v2.1 likewise stores `AdConfigV1` inside **`AdPersistV2` (20 B)** at A/B slots `0x0400` and `0x0500` (migrating legacy `p0[32..39]`).

### MultiV2 ConfigV1 binary layout

All multi-byte fields are little-endian. `core/config_proto.py` uses struct format `<H6B4B4B4IHH` (36 bytes).

| Offset | Type | Field | Valid values / default |
| --- | --- | --- | --- |
| `0..1` | `u16` | `magic` | `0x4238` |
| `2` | `u8` | `version` | `1` |
| `3` | `u8` | `size` | `36` |
| `4` | `u8` | `ble_profile` | `0=DInput`, `1=0B13`, `2=0B22`; default `2` |
| `5` | `u8` | `flags` | Bit `0=INV_LY`, `1=INV_RY`, `2=SHARE_STAR`, `3=SAME_BDADDR`; default `0` |
| `6` | `u8` | `rumble_mode` | `0=native 4ch`, `1=mirror max(L,R) to triggers (when LT=RT=0)`, `2=off`, `3=trigger on press (max(L,R), DZ-gated)`, `4=proportional triggers (max(L,R) × depth, kick 45..80%)`; default `0` |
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
| `0xA4` | None | One zero status byte, followed by deferred TMOS soft reset (`event 0x2000`, `80` ticks / `50 ms`) |
| `0xAE` | Six bytes `<IBB`: address, length, kind | Four-byte echoed address, one zero status byte, then `length` data bytes |

For `0xAE`, `kind=0` reads the MCU address space (guarded against 32-bit `addr + n` wraparound) and `kind=1` reads DataFlash (bounded to `< 0x8000`). The firmware silently clamps `len > 55` down to `55` while returning `status = 0` (to preserve flash tail headroom in MultiV2, `dumper`, `ad_dumper`, and `adapter_v2`) and reads DataFlash into a 4-byte-aligned scratch offset before shifting down to `rsp + 5`. Hosts (`core/config_proto.py` and `flash.html`) use `MEM_MAX_CHUNK = 52` (a multiple of 4) so successive chunk addresses and lengths stay word-aligned. Hosts validate the echoed address and explicit status, and reject a successful response shorter than `5+length`. Error responses contain the address and nonzero status without data, so fixed 64-byte HID reports cannot disguise an error as zero-filled data. Other `kind` values return an error rather than dereferencing an address. Callers must request only valid mapped addresses; arbitrary address reads are a service/debug facility, not a memory-safety boundary.

`0xA5..0xAD` and `0xAF` currently have no MultiV2 handler. Do not infer success from a missing response. The host also validates nonempty status responses and minimum lengths for BD_ADDR and info replies.


### Software Entry into BOOT Mode vs. Soft Reset

Send a 64 B Output Report on `if1` with Report ID `0x81`, `buf[0] = 0x00`, `buf[1] = 0x50` and the rest zero:

```text
[0x81, 0x00, 0x50, 0x00, 0x00, ... 0x00]   (64 B)
```

- **Software BOOT (`cmd 0x50`):** `0x0001450A` posts TMOS event `0x4000` to task `[0x200097C7]` → `0x00013C1C` calls `0x00013A34` → writes BOOT magic `[0x20017F84] = 0x5A5AA5A5`, disables USB, delays 10 ms, jumps to `0x00000000` (`2DC8:2065`).
- **Software soft reset (`cmd 0xA4` / hotkey release):** posts TMOS event `0x2000` → `0x00013AEC` calls `0x000139D8` → writes `[0x20017F88] = 1` (checked by app at `0x10492`, not bootloader magic), disables IRQ/USB, calls `0x141AC`, delays 10 ms, jumps to **`SYS_ResetExecute` (`0x20000876`)**. *(Note: `0x200003F2` is the epilogue of `FLASH_EEPROM_CMD @ 0x2000030A`, not `SYS_ResetExecute`.)*
- **Profile hotkey reboot (`v2_hotkey_tick`):** saves `PersistV2` on tick `120`, plays a brief tactile rumble pulse (`60, 60, 0, 0, 80, 0, 0` unless `RUMBLE_OFF`), enters state `0xFE` waiting until all hotkey buttons (`0x3C11`: `Menu + LB + RB + A/B/X`) are released, then sets `tmos_action = 2`, schedules TMOS event `0x2000` (`160` ticks / `100 ms`), and latches `0xFD`. Resetting while `LB + RB` are still held triggers the hardware bootloader (`2DC8:2065`).

---

## 3. DataFlash / NV Storage Layout

- Low-level DataFlash drivers: `0x000141C6` (read), `0x000141EE` (erase), `0x00014294` (write).
- Key-Value wrappers: `NV_read(id, buf, len)` at `0x00015618`, `NV_write(id, buf, len)` at `0x000156D6`.
- Stock page 0 (`0x0000..0x00FF`):
  - `0..31`: stock fields `ID 26..33` (`ID 27` @ `0x04` and `ID 28` @ `0x0A` = 6-byte `BD_ADDR` slots, `ID 29` = `0x20009B60`, `ID 31` = `[0x200097D8]` rumble mirror flag).
  - `32..253`: **222 bytes free** (legacy `ConfigV1` location at `32..67`, migrated once by MultiV2 if A/B slots are empty).
  - `254..255`: page CRC-16/MODBUS computed via `0x20000D1A`.
- **MultiV2 `PersistV2` (64 B, atomic A/B slots at `0x0400` and `0x0500`):**

| Offset | Type | Field | Notes |
| --- | --- | --- | --- |
| `0..3` | `u32` | `magic` | `0x32503842` (`B8P2` LE) |
| `4..7` | `u32` | `seq` | Monotonic counter (`1..0xFFFFFFFE`; wraps to `1`) |
| `8..43` | `ConfigV1` | `cfg` | 36-byte config structure with its own `crc16` |
| `44..61` | `u8[3][6]` | `bd_addr` | Saved per-profile `BD_ADDR` for DInput / `0B13` / `0B22` |
| `62..63` | `u16` | `crc16` | Stock CRC-16 (`0x20000D1A`) over bytes `0..61` |

- **Real stock DataFlash map (`dataflash_stock.bin`, `4 096 B`, SHA-256 `69ce9449e0517ec8e9dd148e4f549c3d0211aac926d1c55434609ae940c1a852`):**
  - Occupied pages at stock: `0x000` (17 B, `p0[32:68]` all `0xFF`, `p0 CRC = 0x935E`), `0x100` (12 B), `0x200` (36 B, factory calibration), `0x300` (8 B, OTA check), `0xD00` (256 B zeros).
  - Empty (`0xFF`) pages in first 4 KB: `0x400`/`0x500` (used by MultiV2 `PersistV2`), `0x600..0xC00` (pages 6–12), and `0xE00..0xF00` (pages 14–15).
  - **MultiV2 isolated BLE bonding (SNV) pairs** (high DataFlash, `0x7900..0x7C00` verified empty in stock dump): `DInput` `0x7E00/0x7D00`, `0B13` `0x7C00/0x7B00`, `0B22` `0x7A00/0x7900` (`0x7F00` empty).

---

## 4. BLE Identity, DIS (`0x180A`), Disconnect, Rumble & LED Controller

- **`BD_ADDR` & isolated bonding (`HOOK_SNV @ 0x10954`, `HOOK_BOND @ 0x129CC`, `HOOK_BOND_ERASE @ 0x13956`, `HOOK_WIPE @ 0x13692`):** loads stock 6-byte address via `0x00013864` (OUI `E4:17:D8`). Unless `CFG_FLAG_SAME_BDADDR` is set, MultiV2 restores `PersistV2.bd_addr[prof]` and bumps `[5:0]` by `+1` on re-pair (`*RAM_PAIR_MAGIC == 0x87654321`); if `persist.bd_addr[prof]` is still uninitialized, it derives `(stock[0] & 0x3F) | (prof << 6)` in `RAM_BD_ADDR` only (no RAM pre-write into `persist.bd_addr[prof]` and no double-rotation). `HOOK_BOND` saves updated `bd_addr[prof]` into `PersistV2` only on change (never touching page 0) and skips `v2_erase_inactive_snv()` if `persist_save()` fails — normal reconnects perform zero DataFlash writes/erases. `HOOK_WIPE` wraps `stock_factory_wipe` (`0x14C3E`, triggered by `*(uint32_t *)0x20017F84 == 0x9ABCDEF0`) to also erase `0x7900..0x7C00` (`0B13`/`0B22`).
- **BLE Device Names (`HidEmu_Init`, `0x00012A22`):**
  - `adv_data`: RAM `0x200094A4` (file `0x32DB0`, 31 B).
  - `scan_rsp`: RAM `0x200094C4` (file `0x32DD0`, 21 B).
  - GAP Device Name: flash `0x0003783C` (file `0x3183C`, 19 B, `"8BitDo Ultimate 3C+"`).
- **Device Information Service (`0x180A`, `DevInfo_ReadAttrCB @ 0x00011FA0..0x000120F0`):**

| UUID | Characteristic | Code | RAM VA | Stock | Length rule | MultiV2 Xbox value |
| --- | --- | --- | --- | --- | --- | --- |
| `0x2A23` | System ID | `0x11FC0` | `0x200099F8` (`gp-1376`) | `ff..ff` | fixed 8 B | stock |
| `0x2A24` | Model Number | `0x11FF4` | `0x2000985C` (`gp-1788`) | `"85HF"` | fixed 4 B | `"1914"` (`0B13`) / `"1797"` (`0B22`) |
| `0x2A25` | Serial Number | `0x1200E` | `0x2000BE24` | runtime | `strlen()` | stock |
| `0x2A26` | Firmware Revision | `0x1203C` | `0x20009470` | `"1.0.1"` | `strlen()` (`0x35FA4`, 12 B max) | `"5.23.6.0\0"` |
| `0x2A27` | Hardware Revision | `0x1206A` | `0x20009858` (`gp-1792`) | `"1.0"` | fixed 3 B | stock |
| `0x2A28` | Software Revision | `0x12084` | `0x00037828` | `"Software Revision"` | fixed 17 B | stock |
| `0x2A29` | Manufacturer Name | `0x120A2` | `0x20009850` (`gp-1800`) | `"8BitDo"` | **hardcoded 6 B** (`0x120A2`/`0x120AA`) | `"Microsoft"` (9 B via `HOOK_MFG`, clamped by `s1 = maxLen`) |
| `0x2A2A` | IEEE Regulatory | `0x120BC` | `0x00037818` | `fe 00 "experimental"` | fixed 14 B | stock |
| `0x2A50` | PnP ID | `0x120DA` | `0x20009774` (`gp-2020`) | `01c82d67201001` | fixed 7 B | `025e04130b2305` (`0B13`, `0x0523`) / `025e04220b1305` (`0B22`, `0x0513`) |

  *(DInput profile retains stock `"1.0.1"`, `"85HF"`, and `01c82d67201001`.)*
- **GATT HID Service (`0x200094E8`, `gatt_hid_read_cb @ 0x0001233E`):** serves `RAM_RMAP_PTR`/`RAM_RMAP_LEN` in chunks without truncating to 127 B. Stock GATT has 26 attributes (`[18..25]` are `0x2A22`/`0x2A32` Boot KB and Feature Report `48`). For Xbox profiles (`0B13`/`0B22`), both MultiV2 (`HOOK_GATT @ 0x00012B34`, `HOOK_RPTM @ 0x00012B98`) and v1 (`0x0CB36: c945`, `0x0CB98: 23030402`) register only **18 attributes** and clear Feature 48 entry `mode = 0` (`38(s0)`). In Output Report `0x03`, `0x0F:0x97` (`DC Enable Actuators`) is fixed from `75 01 95 04` (`ButtonCaps`) to `75 04 95 01` (`ValueCaps`) plus `15 00 25 00 75 04 95 01 91 03` (`0B22` `233 B`, `0B13` v1 `236 B`, `0B13` v2 `202 B`).
- **BLE disconnect & connect hooks (`HOOK_DISC @ 0x00012884`, `HOOK_BLE_CONN @ 0x00012982`):** stock immediately powers off (`shdn_rsn = 6`, `event 32`, `delay = 0`) on both `HCI 0x13` and `HCI 0x15`. MultiV2 clears `ble_connected = 0` on every disconnect, keeps instant power-off for `HCI 0x15` (`0x1288C`), counts consecutive `HCI 0x13` disconnects (resumes ×4, powers off on the 5th), and for all other reasons (including `0x08` timeout) resets `disc_streak = 0` and resumes advertising (`0x128A6`). `HOOK_BLE_CONN` resets `disc_streak = 0`, sets `ble_connected = 1`, and cancels pending `tmos_action = 1` before jumping to `stock_led_preset(1, 1)`.
- **4-channel rumble engine & curve (`HOOK_RUMBLE @ 0x000126FC`, `HOOK_CMD58 @ 0x00014674`, `HOOK_RF_RMB @ 0x00014D6C`, `HOOK_RCURVE @ 0x0001514E -> v2_rumble_curve_hook -> 0x00014FEC`):** all rumble paths (Xbox BLE/2.4G `0x03`, DInput `0x05`, XInput 2.4G/USB `00 08`) route through `ble_rumble_handler()` and `stock_set_rumble_4ch()` (`0x0001531C`, setting `mode4 = 1`), which lazily initializes PWM (`0x20009B2D`) and bypasses stock `NV ID 31` (`0x200097D8` — in stock `mode4 == 0` @ `0x151A4`, it mirrors only the heavy `L` grip motor to both triggers when physically pressed; factory default is `0` in `dataflash_stock.bin`, toggled via `0x200040BA`). `HOOK_CMD58` clears `g_v2.rumble_mirrored` before factory test `cmd 0x58` calls `stock_set_rumble_4ch()`. `report_id == 5` / `00 08` uses `dur_ms = 10000` (`1000` ticks, matching stock; XInput `0..255 -> 0..100` integer scaler is at `0x20005206`). When `(lt | rt) == 0` and `(l | r) != 0`, modes `1`, `3`, and `4` mirror `lt = rt = max(l, r)` (leaving asymmetric combined packets with native trigger data untouched) while setting `g_v2.rumble_mirrored = 1` (`V2State` offset `71`, 0 B extra SRAM); `rumble_gain[0..3]` is applied after mirroring. `v2_rumble_curve_hook()` runs on every 10 ms tick per channel, reading live triggers (`0x20009AF4`/`0x20009AF5`) and stoppers (`0x20009B04` bits `0x4000`/`0x8000`) for modes `3/4` (applying `deadzone[2..3]`), softening the 60 ms kick in mode `4` (`45 + (strength * 35) / 100`, `45..80%` instead of fixed `80%`), immediately zeroing mirrored triggers on live switch to mode `0/2`, and forwarding to stock's curved `0x00014FEC` (60 ms kick: 100% grips / 80% triggers, floor 40..100% grips / 20..60% triggers).
- **Unified `deadzone` & `INV_LY`/`INV_RY` for 2.4G and USB (`HOOK_RF14 @ 0x200047AC -> v2_rf14_trampoline -> v2_rf14_transform -> 0x00010BE8`):** transforms the packed 14-byte `rf14` frame at `sp + 44` right before `stock_tx_queue_full` (`0x00010BE8`) and before 2.4G/USB `memcmp` dedup (suppressing deadzone jitter packets). Skipped when factory test/calibration mode `*s3` (`0x20009A6C`) is nonzero. Raw `0x20009AFC`/`0x20009AF8` and `s1` stay untouched so BLE applies transforms once with no double conversion.
- **USB-active detection (`is_usb_conn()` @ `0x2000518A`):** when the physical switch is in `BT` position while plugged into USB, `RAM_BOOT_MODE` (`0x200097BF`) stays `1` at boot. Stock's active USB EP flag is `*(uint32_t *)0x20009B28 == 3 || *(uint32_t *)0x20009B1C == 3` (distinct from VBUS/charge byte `0x200097CA`, battery % `0x200097CB`, and `0x200097C9` checked via `0x13CCA..0x13CF0`). MultiV2 guards `v2_hidemu_name_hook()`, `v2_on_tmos_2000()` (restores `preset 1`), `v2_hotkey_tick()`, and `0xA2`/`0xA3` `LED_OFF` recovery with `is_usb_conn()`.
- **LED Controller (GPIO-driven, 3 channels):**
  - Masks: `1` = `PB14` (white), `2` = `PA8` (red/charge), `4` = `PA12` (state table at `0x20009D94`, 12 B stride).
  - `0x00010334(mask, on)`: direct GPIO set/clear (hooked by `HOOK_LED`; `led_mode == 2` forces off).
  - `0x000103D6(mask, mode)`: stock preset patterns (`mode 4` slow white, `mode 16` pairing white, `mode 1` connected / USB solid white).
  - `0x00010514(mask, blink_count, duty_pct, period_ticks)`: custom blink patterns (1 tick = 0.625 ms). In BT mode (`*RAM_BOOT_MODE == 1 && !is_usb_conn()`) with `led_mode == 0`, `v2_hidemu_name_hook` blinks `active_profile + 1` times (`period = 320` ticks) and schedules TMOS `0x2000` (`tmos_action = 1`, `cnt * 320 + 400` ticks) to restore preset `16` (pairing) or `4` (normal) if not yet connected (or `1` if USB connected meanwhile). Leaving `LED_OFF` (`2`) via `0xA2` or `0xA3` restores `preset 1` on USB or `ble_connected ? 1 : (is_pairing ? 16 : 4)` in BT mode immediately.

---

## 5. 2.4G Adapter (`Ultimate_3C_Plus_Adapter_r79_V1.02.dat`, WCH CH585)

- **Image & MCU:** WCH CH585 (`r79 v1.02`, `PID = 0x2069`, `base = 0x00006000`, payload `176 640 B` / `0x2B200`, `img_end = 0x2B1F8`, `0 B` free tail).
- **Memory map:** `.highcode` `0x00004..0x07D78 -> 0x20000000..0x20007D74`, `.data` `0x2ABAC..0x2B1F8 -> 0x20007D74..0x200083C0`, `.bss` `..0x2000D9D8`, `GP = 0x20008A38`, `_start = 0x0000DD78`, `main = 0x200025DA`.
- **Active radio mode:** `[0x2000827C] == 2` (proprietary 2.4G PHY; the `== 1` BLE `GAPRole`/`GGS` branch is dead SDK template code).
- **USB modes:**
  - `2DC8:2068` (`8BitDo 81HLR Boot`, hardware-verified): adapter BOOT mode (`Usage Page 0xFFA0`, empty serial). Distinct from the gamepad bootloader (`2DC8:2065`), acting as a hardware safeguard against cross-flashing. `OP_INIT` response: `6920000066000000c0cfaeadf85066ce389fc86325b9c7b50853db5cc89c75f10300000000010000206000004f`.
  - `2DC8:2069` (active, serial `C0CFAEADF850`, `0x0002FC0C`, 80 B): `if0` XInput (`EP 0x81` IN 32 B / 1 ms = 1000 Hz, `EP 0x02` OUT 32 B / 2 ms) + `if1` Vendor HID (`Usage Page 0xFFA0`, `IN = 0x02`, `OUT = 0x81`, 64 B). Hardware EP1/EP2 buffers (`0x2000C898` / `0x2000C818`) are full **64 B** each; `usb_ep_send @ 0x200038C0` sends up to 64 B on EP1 IN (`0x2000275C` arms EP1 IN); `0x20008514` is a **100 ms EP1 watchdog**. Stock MS OS 1.0 strings/descriptors live at `0x0002FD60` (`"MSFT100"`, vendor code `0x90`), `0x0002FD50` (16 B), and `0x0002FD28` (40 B Extended Compat ID `"XUSB10"`).
  - `2DC8:207D` (idle, empty serial `''`, `0x0002FC8C`, 41 B): single Vendor HID (`0xFFA0`, `EP 0x83`/`0x03`, 64 B). Runs on a **separate EP0 handler (`0x20003142`)**, keeping the dongle always accessible in `207D` when the gamepad is powered off while `HOOK_EP0` (`0x20002AE2`) is enabled only in active mode; `cmd 0x50` (BOOT entry into `2DC8:2068`) is hardware-verified directly from `207D`.
- **Adapter bootloader internals (`backups/bootloader_ad_stock.bin`, `24 576 B`, SHA-256 `e5a07c0befbd1ca2afe9178143c9a49b4c5fdf77a4f3149d312e43c44b08f1b5`):**
  - **Footprint & startup:** occupies `0x0000..0x2DA8` (`11 688 / 24 576 B`), entry `0x0000 -> 0x1DF8 (_start)`, copies `.highcode` to `0x20000000..0x200001FC`, jumps to `0x20000150` (`sp = 0x20017F80`, `gp = 0x200025F8`).
  - **Flash erase/write bounds (`0x1EAC..0x1ED4`):** identical to gamepad — `(addr - 0x6000) < 0x6A000` and `addr + len <= 0x00070000` (**424 KB / 106 sectors**).
  - **`r79` parameters (`0x292A..0x2974`):** `20, 27, 17, 18, 0x59505805` — identical to gamepad.
  - **Boot checks (`0x200006CA..0x20000728`):** `0x200006DA` checks software BOOT magic `0x5A5AA5A5` (`0x20017F84`, set by `cmd 0x50` → `TMOS event 0x4000` → `0x1062C`); `0x2000070A` calls `verify_image` (`0x200006BC -> 0x20AA(0x6000, 0)`, verifying `2DC8:2069` at `0x6004` + `CS1`); `0x2000071C -> 0x200006C6` is a stub (`li a0, 0; ret`) — **no hardware BOOT button exists in the adapter bootloader**. `0x200006FE` calls `0x2876(256, 0, 0)` (reads DataFlash `0x100`; non-zero stays in BOOT with `reason = 8`).
  - **Adapter DataFlash dump (`backups/dataflash_ad_stock.bin`, `4 096 B`, SHA-256 `a56cdb3e81ab230b1b31fca30353a6b6413b6992f7759858b296faf5e006f013`):** `0x000` (6 non-`0xFF` B), `0x100` (12 B factory UID/flag), `0x200` (empty), `0x300` (8 B OTA check), `0x400..0xF00` (all empty `0xFF`), high DataFlash `0x7000..0x7F00` all empty except `0x7E00` (4 non-`0xFF` B).
- **Adapter key runtime addresses (r79 v1.02):** `0x200022F6` (`uptime_ms`), `0x2000247C` (`rf_connected`), `0x20008294` (`*RAM_USB_MODE`, `3` = active, `5` = `IDLE 207D`), `0x200084CC` (`*RAM_EP0_LEN`, stores `bConfigurationValue` before `HOOK_SETCFG`), `0x20003894` (`HOOK_VAL` before stock `len == 20`), `0x20003BA6` (`HOOK_EP2` before stock `01 03` LED check), `0x00010C0C` (sets `RAM_EP1/2/3_READY = 3`), `0x20003B78` (main bridge calling `0x200039CA -> 0x200039FA -> 0x20003A32 -> 0x20003B40`). Note: caller `0x2000235A` passes an unaligned `+1`-offset `rf14` pointer into `0x20002300 -> 0x20003CDA`, so `ad_input_dispatch` uses byte-wise `4× lbu`.
- **RF ↔ USB bridge:**
  - **Game input (RF type `0x21`, 14 B):** `u32 btns` (same bit layout as gamepad, including raw paddles `21/25/26/30`), unsigned 16-bit `LX/LY`, `RX/RY` (Y-down, center `0x8000`; `0x20003CAA` converts them to signed `int16_t` for XInput and inverts Y when `a1 == 1`), `u8 LT/RT` → converted to 20 B XInput in `0x20003CDA`.
  - **Rumble (RF ch `2`):** stock 8 B XInput OUT (`00 08 ...`) forwarded to gamepad (`0x00014DDA -> 0x0001516C`, 2-channel grips). MultiV2 installs `HOOK_RF_RMB` at `0x00014D6C` (`v2_rf_rumble_hook`): routes both `[0x03, ...]` (`report_id = 3`) and `00 08` with `len >= 5` (`report_id = 5`, `dur_ms = 10000`) through `ble_rumble_handler()` and the unified 4-channel engine (`stock_set_rumble_4ch`, honoring all 5 `rumble_mode` values and `rumble_gain[0..3]`), then exits via `0x00014DCE`.
  - **Smart paddles (`HOOK_PAD`):** MultiV2 hooks `0x200036FC` → `v2_paddle_remap` (`RAM_HELPER`, reading `pad_src`/`pad_slot` from SRAM `.input_rodata`), clearing a raw paddle bit (`30/25/21/26` for `R4/PR/L4/PL`) when its hardware remap slot (`0x2000DC1C..0x2000DC28`) is non-zero so `rf14` carries either the remapped button or the raw `P1–P4` bit, never both.
  - **USB `if1` local vs 2.4G tunnel (`0x20003BF0`):**
    - `route = 0x00` (`[0x81, 0x00, cmd, ...]`): handled locally by adapter (`0x20003414`: `0x21`, `0x50` BOOT via `0x5A5AA5A5 @ 0x20017F84`, `0x51..0x5B`, `0x77`).
    - `route = 0x80` (`[0x81, 0x80, cmd, ...]`): transparently tunneled over 2.4G (ch `3`) to the gamepad (`0x00014DE6` masks `route &= 0x1F` → `0x0001450A`), allowing wireless MultiV2 `ConfigV1` (`0xA0..0xA4`) and `0xAE` dumps through the stock adapter without patching it.

### Adapter v2.1 / v2.2 (`AdPersistV2`, Native GIP `045E:02D1`, and 4-Mode Roadmap)

`patch_adapter.py -p v2` (`format: 2`, 48 sectors / `0x30000` / `196 608 B`, suffix `_Switchable0B22`) stores `AdConfigV1` inside `AdPersistV2` (`20 B`, magic `0x32504441`) at alternating A/B DataFlash slots `0x0400`/`0x0500` (one-way legacy migration from `32..39`, stock CRC-16 helper `0x20000F7C`). `AdConfigV1` struct `<H4BH` (8 bytes):

| Offset | Type | Field | Valid values / default |
| --- | --- | --- | --- |
| `0..1` | `u16` | `magic` | `0x4441` (`AD` LE) |
| `2` | `u8` | `version` | `1` |
| `3` | `u8` | `size` | `8` |
| `4` | `u8` | `usb_mode` | **Implemented:** `0` = Stock XInput (`2DC8:2069`, 1000 Hz), `1` = legacy USB HID `045E:0B22`, `2` = Native USB Xbox GIP (`045E:02D1`, ~333 Hz). **Planned v2.2:** rework `1` → clean DInput (`2DC8:206B`, 1000 Hz + `P1–P4` + PID `0x0F`), add `3` = DualSense (`054C:0CE6` / optional `054C:0DF2` Edge, 1000 Hz); default `0` |
| `5` | `u8` | `flags` | Bit `0` = `SHARE_STAR` (Star button → Share in Mode 1); *planned bit `1` = DualSense Edge `0DF2` in Mode 3 (reserved, rejected)*; bits `2..3` (`0x0C`) = GIP polling rate (`0` = `500 Hz` / `bInterval=2`, `1` = `250 Hz` / `4`, `2` = `125 Hz` / `8`, `3` = rejected); bits `4..7` = reserved (`0`); default `0` |
| `6..7` | `u16` | `crc16` | Adapter CRC-16 (`0x20000F7C`) over bytes `0..5` |

Mode-switch hotkey: hold `Menu + LB + RB + A/B/X` (exact button mask `0x4623FFFF`, matching gamepad) for 800 ms (`A` → `0`, `B` → `1`, `X` → `2`; *planned `Y` → `3` DualSense*), saves to A/B `0x400`/`0x500`, sends an 80 ms grip pulse on RF ch `2`, waits for button release (1200 ms fallback), latches `hotkey_state = 4`, and triggers `TMOS event 4`. Skips erasing/writing if `tgt == g_ad.cfg.usb_mode`; latches `hotkey_state = 3` without rumble/reboot/retry on DataFlash failure until buttons are released. **Hardware-verified.**

#### Mode 2 GIP — Verified Hardware Behavior (`045E:02D1`)
- **Why composite `2DC8:206A` was retired:** under `usbccgp.sys`, Windows selected `dc1-controller.inf` (`Class = XboxComposite`, `UpperFilters = xboxgip`) for child `MI_00` (`USB\MS_COMP_XGIP10`), and `Start: USB\VID_2DC8&PID_206A&MI_00` triggered BSOD **`0x0000007E` (`0xC0000005`, `STATUS_ACCESS_VIOLATION`) in `Wdf01000.sys`**. `dc1-controller.sys` must bind as a **root single-interface device** (`bDeviceClass = 0xFF, 0x47, 0xD0`, `32 B` cfg, `045E:02D1`); `0xFFA0` stays accessible in `IDLE` (`2DC8:207D`) when the gamepad is off.
- **EP1 watchdog (`0x20008514`):** `ad_gip_tick()` clears `*RAM_EP1_WD = 0` unconditionally at the end of every tick (after `stock_usb_ep_send(1, ...)`), preventing 100 ms USB reset loops.
- **GIP handshake (verified with `HID\VID_045E&PID_02FF&IG_00` + `XInputGetState(0) == 0`):**
  - `0x02` Announce (32 B, FW version **`3.0`** to bust Windows' `(VID, PID, FW)` metadata cache).
  - `cmd=0x04` Metadata (`198 B`): fragmented with canonical **5/6-byte headers** (`pkt[3] = chunk`, **no** `0x80` bit on `pkt[3]` when `off < 128`), `pkt[1] = 0xE0/0xA0/0xA0/0xA0`, plus mandatory **0-byte terminator** (`04 B0 seq 00 C6 01`). Includes **PC USB Security Opt-Out GUID** (`7a34ce77-7de2-45c6-8ca4-0042c08bd94a`) as 4th interface so `xboxgip.sys` passes `cmd=0x06` without hardware crypto.
  - `0x05 0x00` Power On → `ACTIVE`; `0x05 0x01`/`0x04` Sleep/Off → `GIP_ST_SLEEP` + 9 B stop-rumble on RF ch `2`; `0x09` 4-ch rumble (`buf[4] == 0x00`) → `[0x03, ...]` on RF ch `2` (**trigger-rumble hardware-verified**); `0x07` Guide (6 B); `0x20` Input (18 B).
  - `IDLE 207D` guard checks `*RAM_USB_MODE != 3` (`0x20008294`: `3` = active, `5` = `IDLE 207D`), preserving `rx_log[8]` (`0x2000E028`).
  - Lock-free `rf_seq`/`sent_seq` + `guide_sent` snapshot eliminates the `input_dirty` race on rapid trigger releases.
- **Why 1000 Hz / 500 Hz drop packets in GIP (measured on Windows 11):**
  - Stock XInput (`2DC8:2069`, `xusb22.sys`): **true 1000 Hz**, 3/3 runs `final=(0, 0)`, no gaps.
  - GIP at **`bInterval = 1` (1000 Hz)**: `XInputGetState(0)` consistently delivered bursts of **8 packets @ 1 ms followed by an 8–9 ms gap** (repeating every `~15.6 ms` Windows tick), dropping release packets (`LT=0` stuck at `8/11/31` while adapter RAM already held `rf_seq=208 sent_seq=208 LT_ram=0 RT_ram=0`!). This is a Windows `xboxgip.sys` / `IG_00` stack rate-limit / burst-drop, not an RF or CH585 USB limit. *(Note: inferred empirically from `XInputGetState(0)`, not disassembled in `xboxgip.sys`.)*
  - GIP at **`bInterval = 2` (500 Hz)**: occasional tick jitter pushed a 9th packet into one `15.6 ms` window, causing 2–4 slot burst drops (`2.4% loss`) and stuck `RT=4%`.
  - GIP at **`bInterval = 1` + `>= 3 ms` pacing (~333 Hz, current code)**: 3/3 Python runs `3.0 ms` steady, `final=(0, 0)` (browser tester showed synthetic `~30% loss` only because it buckets onto power-of-two `2.0 ms` / 500 Hz cells).

#### Planned Mode 2 Completion (Priority 1 — Before Adapter v2.2 EP0 / DInput / DualSense)

Goal: finish **Mode 2 GIP** thoroughly first — maximum stable polling rate without drops + independent `P1–P4` paddles + rock-solid 4-channel vibration — before starting the EP0 HID hook work for Mode 1 (`2DC8:206B`) and Mode 3 (`DualSense`).

1. **Smart `444 Hz` pacing (`2, 2, 2, 3 ms` @ `bInterval = 1`) + `settle_pending` (12 ms):**
   - **Why `499 Hz` fails:** `1000 / 499 = 2.004 ms` skips only ~1 slot per second; in 63 of 64 ticks Windows still sees 8 packets inside `15.625 ms`, so any tick jitter `> 16 ms` still lets a 9th packet collide and drop the burst tail.
   - **Why `bInterval = 2` can't hit `~2.2 ms`:** Full-Speed USB interrupt endpoints only poll at integer multiples of `1.000 ms`, so `bInterval = 2` only allows `2, 4, 6... ms`.
   - **Why `2, 2, 2, 3 ms` @ `bInterval = 1` is optimal:**
     - Keeps `bInterval = 1`, so the **first press/move from idle still leaves in `1 ms`** and the adapter can choose any integer millisecond gap (`2` or `3 ms`).
     - Repeating pattern `gap = { 2, 2, 2, 3 }` produces timestamps `0, 2, 4, 6, 9, 11, 13, 15, 18, 20, 22, 24... ms`:
       - **Average rate:** `4 / 9 × 1000 = 444.4 Hz` (`2.25 ms` average interval).
       - **Max gap:** `3 ms` (uniform — no `4–6 ms` stutters like a `7/18 ms` window).
       - **Sliding-window guarantee:** starting from *any* packet in the pattern, the **9th packet always lands at `+18 ms`** (`18-0`, `20-2`, `22-4`, `24-6`, `27-9` = all `18 ms`) — giving a **`+2.375 ms` jitter margin** above the `15.625 ms` Windows tick.
     - *(Note: browser power-of-two `500 Hz` testers will still report `~11%` synthetic loss; verify real loss = `0%` via Python `XInputGetState(0)`.)*
   - **`settle_pending` (one-shot 12 ms re-send):** on every *new* `0x20` packet (`rf_seq != sent_seq`), set `settle_pending = 1`. If `12 ms` elapse with no new RF packets (`!want_new && settle_pending && (now - last_in_ms) >= 12`), resend the latest snapshot **once** and clear `settle_pending = 0`. Zero extra traffic during active play; guarantees no stuck trigger/button after a random DPC spike. *(Note: `settle_pending` only rescues the final resting state — it does **not** fix regular mid-movement drops, which is why `bInterval = 1` unthrottled 1000 Hz remains unusable under `xboxgip.sys`.)*
   - **Minimal state sketch (`GipState`):** add `uint8_t pace_idx;` (cycles `0..3`, selects `gap = (pace_idx == 3) ? 3u : 2u`) and `uint8_t settle_pending;` (cleared on `0x05 0x01/0x04`, `*RAM_USB_MODE != 3`, and `seen_epoch != cfg_epoch`). No 7-entry timestamp ring needed.
   - **Fallback tuning matrix (if live testing hits jitter `> +2.4 ms` or a 7-packet cap):**

     | Scheme | `bInterval` | Avg rate / step | Max gap | 9th-pkt window | When to use |
     | --- | --- | --- | --- | --- | --- |
     | Pure `500 Hz` + `settle_pending` | `2` | `500 Hz` / `2.0 ms` | `2 ms` | `16 ms` (`+0.4 ms`) | Only if `2.4%` rare mid-motion drops are accepted |
     | **`2, 2, 2, 3` + `settle_pending`** *(primary target)* | `1` | **`444.4 Hz` / `2.25 ms`** | **`3 ms`** | **`18 ms` (`+2.4 ms`)** | Best balance if `xboxgip.sys` allows `8 pkts/tick` |
     | `2, 2, 3` + `settle_pending` | `1` | `428.6 Hz` / `2.33 ms` | `3 ms` | `16 ms` to 8th, `18 ms` to 9th | Slightly softer margin if `444 Hz` ever clips |
     | `7 / 18 ms` sliding window + `settle_pending` | `2` | `388.9 Hz` / `2.57 ms` | `6 ms` | `<= 7 pkts / 18 ms` | Fallback if real cap turns out to be `7 pkts/tick` |
     | `3, 3, 3...` + `settle_pending` *(current base)* | `1` | `333.3 Hz` / `3.0 ms` | `3 ms` | `24 ms` (`+8.4 ms`) | Rock-solid conservative baseline |

   - **Verification gate:** simulator test (`pace_idx` sequence `2,2,2,3` + single `settle_pending` resend at `+12 ms` + silence after) + 5–10 runs of Python `XInputGetState(0)` rapid LT/RT tap test (`final=(0, 0)` every run, max gap `<= 4 ms` during active streaming, no `8–9 ms` blackout bursts) + `controllertest.io` Triggers (`Release 0%`).

2. **Upgrade Mode 2 from `045E:02D1` to `045E:0B00` (Xbox Elite Series 2 GIP — independent `P1–P4` + full 4-ch vibration):**
   - **Why `045E:0B00`:** `dc1-controller.inf` natively matches `045E:0B00` as a root single-interface `FF/47/D0` device (no `usbccgp`), giving native XInput + WGI `trigger-rumble` **plus** independent rear paddles `P1–P4` in Steam Input / SDL / Windows Gaming Input.
   - **Identity & metadata descriptor (`cmd=0x04`):**
     - Update `usb_dev_desc_gip` and `gip_announce_payload` VID:PID from `045E:02D1` to `045E:0B00` (and bump GIP FW version so Windows discards any cached `(VID, PID, FW)` metadata).
     - Replace `gip_metadata` (`198 B` `02D1` blob) with a **verified** `045E:0B00` Elite Series 2 GIP descriptor (sourced from `xone` / `SDL` / real USB capture — **never guessed by memory**, to avoid another `Wdf01000.sys` BSOD), keeping the **PC USB Security Opt-Out GUID** (`7a34ce77-7de2-45c6-8ca4-0042c08bd94a`) so `xboxgip.sys` still passes `cmd=0x06` without hardware crypto.
     - Verify whether `0x04` fragmentation chunking (`5/6 B` headers + `0 B` terminator) handles the larger `0B00` descriptor size cleanly (and that `GIP->desc_off` / `uint16_t` length encoding handles `> 255 B` if needed).
   - **Extended `0x20` Input Report (`P1–P4` paddles):**
     - Source exact `0B00` extended `0x20` input payload layout (byte offset & bitmask for `P1–P4`, profile button/slot byte, and `pkt[3]` length) from `xone` / `SDL_hidapi_xboxone.c` / real capture before editing firmware.
     - Map `rf14` raw paddle bits (`pad_src[4] = {30, 25, 21, 26}`, already cleared by MultiV2 `HOOK_PAD` whenever a hardware remap slot is active) into the `0B00` paddle field; keep Y-up `0x8000`-centered sticks and 10-bit triggers identical.
     - Confirm how `xboxgip.sys` surfaces `P1–P4` to Steam Input / SDL while keeping `XInputGetState(0)` working seamlessly.
   - **Full, clean 4-channel vibration (`0x09`):**
     - Audit the exact `0x09` command bytes forwarded from `xboxgip.sys` to RF ch `2` (`[0x03, mask, lt, rt, l, r, on_dur, off_dur, loop]`): verify `buf[4]` (`0x00` vs any `0B00`-specific subcommand), motor enable mask (`buf[5]`), clamping/length checks, `0x05 0x01/0x04` stop-rumble, and disconnect stop-rumble.
     - Test all 4 channels independently (`L`, `R`, `LT`, `RT`) + combined pulses + rapid stop/start + `RUMBLE_MODE` `0..4` interaction on the gamepad side (`MultiV2 HOOK_RF_RMB`).
     - Log/check any extra `0B00` OUT commands (e.g., `0x0A` LED / profile LED slot / `0x4D` or `0x1E` vendor queries) via the temporary `0x2000E080` tracer if `xboxgip.sys` stalls during `0B00` bring-up.
   - **Safety & rollback:** keep a quick compile-time switch (or saved `02D1` commit/backup `.dat`) so rollback to the already-verified `045E:02D1` image takes one `--auto-boot` flash; save open files before first live plug-in of the new `0B00` kernel-driver descriptor.

#### Planned Adapter v2.2 (Priority 2 — After Mode 2 Is Complete)
| Mode | VID:PID / Driver | Rate | Features & Rationale |
| --- | --- | --- | --- |
| `0` | `2DC8:2069` (`usbccgp`: `xusb22.sys` + `0xFFA0`) | **1000 Hz** | Stock XInput, universal compatibility, 2-ch rumble. |
| `1` | **`2DC8:206B`** (`usbccgp`: `HidUsb` + `0xFFA0`) | **1000 Hz** | **Rework from `045E:0B22` Franken-mode** into canonical USB HID / DirectInput: 6 axes (`X/Y/Z/Rz/Rx/Ry`), `Hat`, 20 contiguous buttons (`P1–P4` = `Button 16..19`), and **full USB HID PID (`0x0F`)** for native DirectInput force feedback/rumble. |
| `2` | `045E:02D1` (`dc1-controller.sys` + `xboxgip.sys`) | **~333 Hz** *(opt. ~400 Hz)* | Native Windows XInput + WGI 4-ch `trigger-rumble` for games requiring Microsoft GIP. Optional future `045E:0B00` upgrade. |
| `3` | **`054C:0CE6`** / opt. **`054C:0DF2` Edge** (`usbccgp`: `HidUsb` + `0xFFA0`) | **1000 Hz** | Proper USB DualSense: no Sony USB crypto needed, live `0xFFA0` config, Feature Reports `0x05` (41 B cal) / `0x09` (20 B MAC) / `0x20` (64 B FW), `0x01` Input (64 B, no CRC32; Edge paddle bits on `0DF2`), `0x02` Output (48 B, no CRC32; `valid_flag0`/`valid_flag1` + adaptive trigger modes → LT/RT motors on RF ch `2`). Hotkey: `Menu + LB + RB + Y`. |

#### EP0 HID Class Hook Analysis (`firmware/3c_plus_ad.elf`, read-only RE)
Both full **HID PID (`0x0F`)** (Mode 1) and **DualSense Feature Reports (`0x05`/`0x09`/`0x20`)** (Mode 3) require intercepting EP0 HID Class requests (`GET_REPORT = 0x01`, `SET_REPORT = 0x09`) plus the EP0 OUT/IN data stages. All 3 hooks live inside the **active USB ISR (`0x20002788..0x20002E66`)**; the separate `IDLE 207D` ISR (`0x20002E78..0x200033BE`) stays untouched.

**Active EP0 register context at SETUP (`0x20002820..0x20002848`):**
- `s0 = 0x40008000` (USB regs base), `s1 = bmRequestType`, `s2 = 0x200084CC` (`&RAM_EP0_LEN`, `u16 wLength`), `s4 = 0x200084E8` (`&RAM_EP0_BUF`, points to `0x2000C918`), `a0 = *RAM_EP0_BUF` (`8 B` SETUP packet), `a4 = wLength`, `a5 = bRequest` (also saved to `0x200084CE` / `gp-1386`).
- On SETUP entry (`0x20002818`), `R8_UEP0_CTRL (0x40008026)` is armed with `0xC2` (`RB_UEP_R_TOG | RB_UEP_T_TOG | UEP_T_RES_NAK | UEP_R_RES_ACK`), ready for `DATA1` OUT or IN.
- `0x20002802`: ISR transfer ACK exit (`R8_USB_INT_FG = 0x02` + restore/ret). `0x20002B6E` (`stock_ep0_done`): clamps `*RAM_EP0_LEN = min(*RAM_EP0_LEN, a5)`, copies `min(..., 64)` bytes from `*RAM_EP0_DESC (0x200084C8)` into `EP0_BUF`, advances `*RAM_EP0_DESC`, and jumps to `0x20002888` (`s5 = 0` OK / `0xFF` STALL).
- **Stock jump tables:** `0x2F7EC` (`UIS_TOKEN_OUT` EP0..EP5: `[0] = 0x2000293A`), `0x2F804` (`UIS_TOKEN_IN` EP1..EP4: `0x200029B6`..`0x20002A2C` — **not** EP0!), `0x2F814` (Class `bRequest = 2..11`: `0x02 GET_IDLE -> 0x20002AB6`, `0x03 GET_PROTOCOL -> 0x20002AC4`, `0x04..0x08 -> STALL`, **`0x09 SET_REPORT -> 0x20002888` [immediately sends 0-len IN and ignores OUT data!]**, `0x0A SET_IDLE -> 0x20002A9A`, `0x0B SET_PROTOCOL -> 0x20002AA8`). **`0x01 GET_REPORT` falls below `bRequest - 2` and STALLs immediately.**

**Exact 3 verified 8-byte hook sites (each fits `lui t0, %hi; jalr x0, %lo(t0)`):**

| Proposed region | VA | File offset | Original bytes | Role & implementation contract |
| --- | --- | --- | --- | --- |
| `HOOK_CLASS` | `0x20002A74` | `0x02A78` | `13f70402e30807e0` (8 B; `0x20002A74..0x20002A84` is 16 B) | Entry for `(bmRequestType & 0x60) == 0x20`. Intercept `GET_REPORT` (`0xA1/0x01`) → set `*RAM_EP0_DESC`, `s5=0`, return len via `stock_ep0_done (0x20002B6E)`. Intercept `SET_REPORT` (`0x21/0x09`, `wLength > 0`) → save `(wValue, wIndex, wLength)` in state, leave `R8_UEP0_CTRL = 0xC2` (DATA1 R_ACK / T_NAK), and jump to **`0x20002802`** (do **not** jump to `0x20002888`). Unhandled requests fall back to `0x20002A7C` (`addi a5, a5, -2; ...`). |
| `HOOK_EP0_OUT` | `0x2000293A` | `0x0293E` | `b78700409c27c9b5` (8 B) | `UIS_TOKEN_OUT` on EP0 (`0x2F7EC[0]`, stock just reads `R8_USB_RX_LEN` and discards). Read `rx_len = *(volatile uint8_t *)0x40008008` and bytes from `*RAM_EP0_BUF (0x2000C918)` for active `SET_REPORT`; on multi-packet (`rem > 0`) toggle `R_TOG` (`0x40`) and keep `R_RES=ACK`, and when complete arm status IN (`R8_UEP0_T_LEN = 0`, `R8_UEP0_CTRL = 0xC0`), clear pending flag, and jump to `0x20002802`. |
| `HOOK_EP0_IN` | `0x200028BA` | `0x028BE` | `83c761a96385d706` (8 B) | `UIS_TOKEN_IN` on EP0 (stock checks `saved_bRequest [0x200084CE]` only for `5` and `6`, dropping `1` to `0x200028CC` NAK/idle). Route `saved_bRequest == 1` (`GET_REPORT`) to `0x200028DC` (existing chunk-copy + `TOG` loop) so `>= 64 B` reports (e.g. DualSense `0x20` when `wLength > 64` requires a ZLP, or multi-packet PID `0x0F` reports) complete properly. Fallback preserves `a3 = 5` / jumps to `0x200028C2` (`li a3, 6`) or `0x20002928` (`5`). |

*(Note: status IN after `SET_REPORT` (`saved_bRequest == 0x09`) already hits `0x200028C8 -> 0x20002802`, cleanly finishing the control transfer.)*

**Still verified / pending note:** `Mode 0` (`2DC8:2069`) is 1000 Hz HW-verified; `Mode 2` (`045E:02D1`) is HW-verified at ~333 Hz with `trigger-rumble` and hotkey; `HOOK_CLASS`/`HOOK_EP0_OUT`/`HOOK_EP0_IN`, clean DInput `Mode 1` (`2DC8:206B` + PID `0x0F`), and `Mode 3` DualSense (`054C:0CE6`/`0DF2`) are **not yet implemented**.

Local vendor commands (`route = 0x00`, `ad_usb_cmd` in `TAIL`):

- `0x77`: ping (empty payload).
- `0xA0`: `['8', 'B', 1, active_mode, 8, 0x02]` (`is_adapter_v2`: `bool(features & 0x02) and cfg_size == 8`).
- `0xA1`: returns 8-byte `AdConfigV1` (recomputes CRC in stack reply buffer).
- `0xA2`: validates & persists `AdConfigV1` (`0=OK`, `1=bad config`, `2=DataFlash error`).
- `0xA3`: resets `AdConfigV1` to defaults (`usb_mode=0, flags=0`) and persists (`0=OK`, `2=DataFlash error`).
- `0xA4`: replies `0x00`, then schedules `stock_tmos_start_task(*RAM_USB_TASK, 4, 80)`. Stock `event 4` (`0x105E2`) is statically confirmed as a **full soft reboot**: disables USB, clears EP flags, waits 10 ms, and jumps to `SYS_ResetExecute` (`0x20000830`), so `cmd 0xA4` fully reboots the adapter and runs `ad_boot_init()`.
- `0xAE`: same `{u32 addr, u8 len <= 55, u8 kind}` reader as MultiV2 (clamps `n > 55 -> 55`).

In **Mode 1 (`045E:0B22`, `bcdDevice=0x0513`)**:

- **USB config descriptor (`73 B`):** `if0` HID gamepad (`233 B` Report Map with `0x0F:0x97` `75 04 95 01` fix, EP `0x81` IN 32 B / 1 ms, EP `0x02` OUT 32 B / 2 ms) + `if1` vendor HID (`0xFFA0`, stock `33 B` Report Map at `0x0002FC5C`, EP `0x83` IN / `0x03` OUT 64 B / 1 ms).
- **Strings / EP0:** index `1` `"Microsoft"` (`20 B`), index `2` `"Xbox Wireless Controller"` (`50 B`); MS OS string (`0xEE`) and `wIndex` high byte `!= 0` are STALLed; LangID (`0`) falls through to stock EP0.
- **Data path:** `ad_validate_ep1` accepts `pkt[0] == 1` in Mode 1 (`pkt[0] == 0 && pkt[1] == 20` in Mode 0); `ad_build_0b22_report` converts `rf14` to a `20 B` Report ID `0x01` Elite 2 input packet (direct `ad_copy` of the unsigned 16-bit Y-down `0x8000`-centered axes is confirmed correct by `0x20003CAA`, plus trigger locks + 10-bit triggers + `hat_lut` + `SHARE_STAR` or `View+Menu` Share + `P1–P4` byte); `ad_ep2_rumble_hook` forwards `a3 == 3` packets of **`7..9 B`** (`len >= 7`, clamped `<= 9 B`, `[0x03, ...]`) to RF channel `2` (`stock_rf_enqueue @ 0x20000D44`), pairing with MultiV2 `HOOK_RF_RMB`.

```mermaid
flowchart LR
  Host["Host (core.config_proto --via-24g / flash.html)"] -->|"OUT 0x81 [0x80, cmd, ...]"| Adapter["2.4G Adapter 2DC8:2069 (0x20003BF0)"]
  Adapter -->|"route < 0 (sext.b): RF ch 3"| Gamepad["Gamepad MultiV2 / Dumper (0x00014DE6)"]
  Gamepad -->|"route &= 0x1F -> 0x0001450A"| Handler["usb_custom_cmd / usb_dumper_cmd"]
  Handler -->|"send_vendor_rsp (0x000144B8 -> 0x20000B00 ch 3)"| Adapter
  Adapter -->|"IN 0x02 [0x00, cmd, ...]"| Host
```

**Windows USB HID note:** `045E:0B22` is a Bluetooth PID; Windows' native `xinputhid.sys` matches BLE GATT service `0x1812` rather than USB HID `0B22`. Native `0B22` is **expected** (not yet hardware-tested) to work on Linux and macOS, as well as Steam Input/SDL at 1000 Hz, while non-Steam Windows games still require Mode 0 (`2DC8:2069`).

**Verified on gamepad hardware over 2.4G tunnel:** unaligned `0xAE` DataFlash tail read (`0x7FFD`, `3 B` → `ffffff`) and `0xA4` soft reset (`80` ticks / `50 ms` → `2.4G reboot OK`).

**Verified on adapter hardware & static RE:**
- Gate A stock recovery (`gate_a_ad_stock.log`, 44 sectors), Gate B `ad_dumper` (`gate_b_ad_dumper.log`, 3 written / 41 skipped), `bootloader_ad_stock.bin` (`24 576 B`, `0x0000..0x2DA8`, Flash ceiling `0x6000..0x70000`, no hardware BOOT button) and `dataflash_ad_stock.bin` (`4 096 B`, `stock_df_read @ 0x000107A4` alignment OK, `0x400..0xF00` empty).
- BOOT PID **`2DC8:2068`** (`8BitDo 81HLR Boot`), `cmd 0x50` from `2DC8:207D` (separate EP0 handler `0x20003142`), `event 4` (`0x105E2`) full soft reboot to `SYS_ResetExecute` (`0x20000830`), and `rf14` unsigned 16-bit Y-down axes (`0x20003CAA`).
- **48-sector (`0x30000`) Adapter v2** accepted by bootloader (`gate_c_ad_48sec.log`), A/B `AdPersistV2` written to `0x400` (`magic=0x32504441`, `seq=1`), live `0xA4` reboot OK, and Mode 1 `045E:0B22` USB enumeration (`usbccgp` + `HidUsb`, `Status: OK / Prob: 0`, live 20 B `01 ...` input packets, live 4-ch RF rumble `L`/`LT` via `HOOK_RF_RMB`). Confirmed that Windows attaches `HidUsb` (not `xinputhid.sys`) to USB `045E:0B22`, so Steam ignores it without Generic Controller enabled.

**Still pending (Adapter v2.2 & optional polish):** EP0 HID Class hooks (`HOOK_CLASS`/`HOOK_EP0_OUT`/`HOOK_EP0_IN`), clean DInput `Mode 1` (`2DC8:206B` + PID `0x0F`), `Mode 3` DualSense (`054C:0CE6` / optional `054C:0DF2` Edge), optional `Mode 2` `settle_pending` (12 ms) / ~400 Hz (`7/18 ms` window) / `045E:0B00`, and full `0xAE` over 2.4G latency/timeout budget.
