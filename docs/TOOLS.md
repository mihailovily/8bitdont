# Документация по скриптам `tools/`

Папка `tools/` содержит вспомогательные Python-скрипты для анализа прошивок, сборки ELF-образов, аудита раскладки памяти и реверс-инжиниринга (RE) геймпада **8BitDo Ultimate 3C+** и его **2.4G-адаптера** (WCH CH585, RV32IMAC).

> **Важно:** ни один скрипт из `tools/` и `tools/archive/` **не импортируется** основным проектом (`r79_tool.py`, `patch_xbox_ble.py`, `patch_adapter.py`, `verify.py`, `core/*`, `csrc/*`, `tests/*`). Для обычной сборки, патчинга и прошивки они не нужны.

---

## Карта расположения и зависимостей

```mermaid
flowchart LR
  subgraph IN["Входные данные (локально)"]
    gp_dat["firmware/Ultimate_3C_Plus_r79_V1.02.dat"]
    gp_bin["firmware/3c_plus_gp.bin"]
    gp_elf["firmware/3c_plus_gp.elf"]
    ad_dat["firmware/Ultimate_3C_Plus_Adapter_r79_V1.02.dat"]
    ad_bin["firmware/3c_plus_ad.bin"]
    ad_elf["firmware/3c_plus_ad.elf"]
    bl_bin["backups/bootloader_stock.bin"]
    bl_ad_bin["backups/bootloader_ad_stock.bin"]
    df_bin["backups/dataflash_stock.bin"]
    objdump["riscv-none-elf-objdump"]
  end

  subgraph ROOT_CORE["Общие модули репозитория"]
    r79["r79_tool.py"]
    bld["csrc/build.py (find_gcc)"]
  end

  subgraph TOOLS["tools/ — основные инструменты (6)"]
    ia["inspect_adapter.py"]
    ib["inspect_boot.py"]
    me["make_elf.py"]
    ma["make_elf_ad.py"]
    daa["diag_ad_all.py"]
    xs["xinput_stress.py"]
  end

  subgraph ARCHIVE["tools/archive/ — разовые RE и диагностические скрипты (23)"]
    dbr["diag_bt_rumble.py"]
    fp["find_paddles.py"]
    av["audit_v2_spots.py"]
    d4["diag_stage4.py"]
    dgp["diag_gp_input_rumble.py"]
    iab["inspect_ad_boot.py"]
    ca["check_ad_layout.py"]
    d5["diag_stage5.py"]
    dg1["diag_ad_gip.py"]
    dg2["diag_ad_gip2.py"]
    cp1["check_prereqs.py"]
    cp2["check_prereqs2.py"]
    cp3["check_prereqs3.py"]
    cp4["check_prereqs4.py"]
    aa["analyze_adapter.py"]
    rap["re_adapter_proto.py"]
    rar["re_adapter_rf.py"]
    rab["re_adapter_bridge.py"]
    rapk["re_adapter_packets.py"]
    rad["re_adapter_details.py"]
    rg["re_gp_24g.py"]
    r2v["re_24g_verify.py"]
    r2f["re_24g_finish.py"]
  end

  %% Внутренние импорты в tools/ и tools/archive/
  aa --> fp
  cp2 --> cp1
  cp3 --> cp2
  cp4 --> cp2
  rar --> rap
  rapk --> rab
  rad --> rab
  r2v --> rg
  r2f --> rab
  r2f --> rg

  %% Ключевые потоки файлов
  ad_dat --> ia
  ia -. "создаёт" .-> ad_bin
  ad_bin --> ma
  ma -. "создаёт" .-> ad_elf
  gp_bin --> me
  ad_elf --> ca
  ad_bin --> ca
  gp_dat --> ca
  bl_bin --> ib
  bl_ad_bin --> iab
  bl_bin --> d4
  gp_dat --> d4
  gp_elf --> dgp
  df_bin --> dgp
  ad_elf --> d5
  ad_elf --> dg1
  ad_bin --> dg1
  ad_elf --> dg2
  ad_elf --> daa
  gp_dat --> fp
  gp_dat --> av
  gp_dat --> dbr
  r79 --> ia
  r79 --> fp
  r79 --> av
  r79 --> ca
  bld --> ca
  bld --> ib
  bld --> iab
  bld --> d5
  bld --> dgp
  bld --> dg1
  bld --> dg2
  bld --> daa
  bld --> dbr
  objdump --> ca
  objdump --> ib
  objdump --> iab
  objdump --> d5
  objdump --> dgp
  objdump --> dg1
  objdump --> dg2
  objdump --> daa
  objdump --> dbr
```

---

## Типовой пайплайн работы

```mermaid
flowchart TD
  A["Ultimate_3C_Plus_Adapter_r79_V1.02.dat"] --> B["tools/inspect_adapter.py"]
  B --> C["firmware/3c_plus_ad.bin"]
  C --> D["tools/make_elf_ad.py"]
  D --> E["firmware/3c_plus_ad.elf"]
  E --> F["tools/diag_ad_all.py"]

  G["Ultimate_3C_Plus_r79_V1.02.dat"] --> H["r79_tool.py unpack"]
  H --> I["firmware/3c_plus_gp.bin"]
  I --> J["tools/make_elf.py"]
  J --> K["firmware/3c_plus_gp.elf (Ghidra / objdump)"]

  N["backups/bootloader_stock.bin"] --> O["tools/inspect_boot.py"]
```

---

## Основные скрипты — `tools/` (6 файлов)

Активные и переиспользуемые инструменты (плюс `inspect_boot.py` и `diag_ad_all.py`, оставленные на верхнем уровне до завершения Adapter v2.2). Запускать из корня репозитория.

| Скрипт | Вход | Выход / эффект | Внешние зависимости | Назначение |
| --- | --- | --- | --- | --- |
| `inspect_adapter.py` | `firmware/Ultimate_3C_Plus_Adapter_r79_V1.02.dat` (или путь из `argv[1]`) | Дамп заголовка, CS1/CS2, USB-дескрипторов и строк; при успехе пишет `firmware/3c_plus_ad.bin` | `r79_tool.py` | Распаковка, проверка целостности и первичный осмотр прошивки 2.4G-адаптера |
| `inspect_boot.py` | `backups/bootloader_stock.bin` (или путь из `argv[1]`) | Вывод в stdout (временный ELF удаляется) | `csrc/build.py`, `riscv-none-elf-objdump` | Дизассемблирование `_start` бутлоадера (`0x24FC..0x25E0`) и поиск констант (`APP_BASE`, `BOOT_MAGIC`, лимиты размеров) |
| `make_elf.py` | `firmware/3c_plus_gp.bin` (или `./3c_plus_gp.bin`) | Создаёт `firmware/3c_plus_gp.elf` (или `./3c_plus_gp.elf`) и печатает GATT-таблицы | stdlib | Сборка ELF геймпада с сегментами `.flash`, `.highcode`, `.data`, `.bss` и символами для Ghidra/`objdump` |
| `make_elf_ad.py` | `firmware/3c_plus_ad.bin` (или `./3c_plus_ad.bin`) | Создаёт `firmware/3c_plus_ad.elf` (или `./3c_plus_ad.elf`) | stdlib | Сборка ELF 2.4G-адаптера с сегментами CH585 и символами USB/entry |
| `diag_ad_all.py` | `firmware/3c_plus_ad.elf` | Вывод в stdout (с декодированием `c.jal`) | `csrc/build.py`, `objdump` | Сводная выгрузка маршрутизатора USB IRQ (`207D` vs active), переключения режимов (`0x10758`), таймера/USB Reset, полного EP0, `uptime_ms` (`0x200022F6`), `rf_connected` (`0x2000247C`) и очереди EP2 RX / `rf_enqueue` |
| `xinput_stress.py` | Живой контроллер (`XInput slot 0` + опц. WinRT WGI) | Статистика интервалов опроса и итоговое состояние в stdout | stdlib (`ctypes`, только Windows) | Стресс-тест частоты опроса `XInputGetState(0)` в 4 фазах по 6 с: без вибры, XInput 2-кан. 50 Гц, WGI 4-кан. 50 Гц, WGI 4-кан. 100 Гц |

### Примеры запуска

```powershell
python tools/inspect_adapter.py
python tools/make_elf_ad.py
python tools/diag_ad_all.py
python tools/inspect_boot.py backups/bootloader_stock.bin
python tools/xinput_stress.py
```

> Для `tools/make_elf.py` предварительно нужен распакованный `firmware/3c_plus_gp.bin`:
> `python r79_tool.py unpack firmware/Ultimate_3C_Plus_r79_V1.02.dat firmware/3c_plus_gp.bin`

---

## Архивные RE-скрипты — `tools/archive/` (23 файла)

Одноразовые исследовательские и завершённые диагностические скрипты с жёстко зашитыми адресами для конкретных этапов реверс-инжиниринга. Оставлены для воспроизводимости анализа; пути (`ROOT` / `REPO_ROOT = Path(__file__).resolve().parent.parent.parent`) и внутренние импорты (`tools.archive.*`) обновлены.

### A. Разовая диагностика и RE геймпада (5)

| Скрипт | Вход / зависимости | Что делает |
| --- | --- | --- |
| `diag_bt_rumble.py` | GP `.dat`, `csrc/build.py`, `objdump` | Собирает временный GP ELF и дизассемблирует 6 фиксированных функций: `HidEmu_Init`, `stock_load_bd_addr`, `stock_xinput_rumble`, `set_rumble_4ch`, `cmd_0x58_rumble_test`, `hw_set_pwm` |
| `find_paddles.py` | `firmware/Ultimate_3C_Plus_r79_V1.02.dat`, `r79_masks.json`, `r79_tool.py` | Поиск вызовов `0x20003746`, `bseti` для битов лепестков (21, 25, 26, 30) и ссылок на слоты ремапа (`0x2000DC1C..DC28`). Экспортирует `dis32` и `sext` |
| `audit_v2_spots.py` | `firmware/Ultimate_3C_Plus_r79_V1.02.dat`, `r79_tool.py` | Дамп USB vendor dispatcher, `HidEmu_Init` и поиск XREF к `adv/scan` и `INPUT_SLOT` для MultiV2 |
| `diag_stage4.py` | `backups/bootloader_stock.bin`, GP `.dat`, `r79_tool.py`, `csrc/build.py`, `objdump` | Дизассемблирование `r79` в бутлоадере, `is_snv_nonempty`, `DIS 0x2A29`, `boot_mode` (экспортирует `build_fake_elf`) |
| `diag_gp_input_rumble.py` | `firmware/3c_plus_gp.elf`, `backups/dataflash_stock.bin`, `csrc/build.py`, `objdump` | Разбор центрального цикла опроса стиков/курков (`0x20004720..0x200048C0`), RF ch `2` вибры, `stock_xinput_rumble` / `rumble_tick` / `set_rumble_4ch`, ссылок на `NV ID 31` (`0x200097D8`) и `p0[0..31]` |

### B. Разовая диагностика и аудит 2.4G-адаптера (5)

| Скрипт | Вход / зависимости | Что делает |
| --- | --- | --- |
| `inspect_ad_boot.py` | `backups/bootloader_ad_stock.bin`, `csrc/build.py`, `objdump` | Дизассемблирование бутлоадера 2.4G-адаптера (`_start @ 0x1DF8`, лимиты Flash `0x70000`, `r79`-параметры `0x2920..0x29A0`, проверки BOOT `0x20000580..0x20000840`) |
| `check_ad_layout.py` | `firmware/3c_plus_ad.elf`, `3c_plus_ad.bin`, GP `.dat`, `r79_tool.py`, `csrc/build.py`, `objdump` | Проверка хуков, RAM-раскладки и внешних ссылок на мёртвые зоны BLE (`AD BLE_A`, `AD GAPRole/Bond`) |
| `diag_stage5.py` | `firmware/3c_plus_ad.elf`, `csrc/build.py`, `objdump` | Дизассемблирование `rf14 -> XInput` builder (`0x20003CDA`), USB vendor disp (`0x20003414`), EP0 (`0x20002A60`), TMOS task (`0x20000A00`) и ссылок на `RAM_USB_TASK` (`0x200083CC`) |
| `diag_ad_gip.py` | `firmware/3c_plus_ad.elf`, `firmware/3c_plus_ad.bin`, `csrc/build.py`, `objdump` | Разбор `_start` (`sp`/`gp`/`.bss`), `stock_usb_init`, EP0 vendor reqs, EP1 IN TX pipeline, моста `0x20003B40` и таблицы MS OS 1.0 (`0x0002FD00..0x0002FE00`) |
| `diag_ad_gip2.py` | `firmware/3c_plus_ad.elf`, `csrc/build.py`, `objdump` | Разбор `stage2_init`, входа EP0 vendor (`0x20002800`), `SET_CFG`/`SET_IF`, хвоста `usb_ep_send` и вызывающих `0x20003CDA`/`0x200038C0` |

### C. Цепочка проверки предпосылок `check_prereqs*` (4)

| Скрипт | Импортирует | Вход / зависимости | Что делает |
| --- | --- | --- | --- |
| `check_prereqs.py` | — | GP `.dat`, `3c_plus_ad.bin`, `r79_tool.py` | Базовый самописный дизассемблер RV32 + хелперы `ad_slice`, `gp_slice`, `dis`, `sext` |
| `check_prereqs2.py` | `tools.archive.check_prereqs` | GP `.dat`, `3c_plus_ad.bin` | Реализует `find_calls`; ищет вызывающих `0x00014D3A`, `usb_switch_mode`, `set_ep_ready`, обработчики событий и кандидатов `SYS_ResetExecute` |
| `check_prereqs3.py` | `tools.archive.check_prereqs2` | `3c_plus_ad.elf`, GP `.dat`, `objdump` | Дизассемблирует задачу TMOS `0x20000A02`, EP2/EP3 OUT ISR и вызывающих `0x00014DDA`/`0x00014DE6` |
| `check_prereqs4.py` | `tools.archive.check_prereqs2` | `3c_plus_ad.elf`, GP `.dat`, `objdump` | Дочитывает `0x105E2`, `0x1062C`, `0x10BD0`, `0x20000E80`, хвост USB reset ISR и вызывающих `0x200036FC` |

### D. Разбор 2.4G-адаптера, протокола и моста (6)

| Скрипт | Импортирует | Вход | Что делает |
| --- | --- | --- | --- |
| `analyze_adapter.py` | `tools.archive.find_paddles` (`dis32`, `sext`) | `firmware/3c_plus_ad.bin` | Первичный разбор `stage2_init`, поиск HID-дескрипторов (`0xFFA0`/`0xFF00`/Gamepad) и XREF к USB-дескрипторам и vendor-командам `0x50`/`0x77` |
| `re_adapter_proto.py` | — | `firmware/3c_plus_ad.bin` | Самописный дизассемблер адаптера (`va_to_off`, `dis32`, `dis16`, `dump`) для разбора USB/vendor-протокола |
| `re_adapter_rf.py` | `tools.archive.re_adapter_proto` | `firmware/3c_plus_ad.bin` | Разбирает таблицу переходов vendor-команд `0x51..0x5B` (`0x0002F8C4`) и функции инициализации RF/USB |
| `re_adapter_bridge.py` | — | `firmware/3c_plus_ad.bin` | Самописный дизассемблер адаптера для анализа моста RF ↔ USB |
| `re_adapter_packets.py` | `tools.archive.re_adapter_bridge` | `firmware/3c_plus_ad.bin` | Дампит RF RX/TX callback'и, RF TMOS-задачу, EP2/EP3 OUT, EP1 XInput IN и главный цикл моста (`0x20003B78`) |
| `re_adapter_details.py` | `tools.archive.re_adapter_bridge` | `3c_plus_ad.bin`, GP `.dat`, `r79_tool.py` | Дампит хвост XInput builder, RF type 34, LED/route=4, RF TX enqueue и ищет вызывающих `gp_usb_vendor_disp`/`gp_set_rumble_4ch` |

### E. Разбор 2.4G-части геймпада (3)

| Скрипт | Импортирует | Вход | Что делает |
| --- | --- | --- | --- |
| `re_gp_24g.py` | — | GP `.dat`, `r79_tool.py` | Самописный дизассемблер геймпада (`gp_off`, `dis32`, `dis16`, `dump`) |
| `re_24g_verify.py` | `tools.archive.re_gp_24g` | GP `.dat` | Дампит unified TX router (`0x20000B00`), RX-обработчик до `0x00014DE6` и хелпер ремапа лепестков (`0x20005324`) |
| `re_24g_finish.py` | `tools.archive.re_adapter_bridge`, `tools.archive.re_gp_24g` | `3c_plus_ad.bin`, GP `.dat` | Дампит `send_vendor_rsp`, RF-19 → USB EP3, сборщик 14B-пакета и обёртку вибры (`0x00015380..0x00015430`) + её вызывающих |

---

## Особенности и ограничения

- **Выполнение при импорте:** `inspect_boot.py`, `diag_ad_all.py` и большинство скриптов в `tools/archive/` (в отличие от `tools/inspect_adapter.py` и `tools/archive/diag_stage4.py`, у которых есть `if __name__ == "__main__":`) читают файлы и печатают вывод сразу при импорте. Запускайте их напрямую из корня репозитория.
- **Кастомный `objdump`:** `inspect_boot.py`, `diag_ad_all.py`, `inspect_ad_boot.py`, `check_ad_layout.py`, `diag_stage4.py`, `diag_stage5.py`, `diag_gp_input_rumble.py`, `diag_ad_gip.py`, `diag_ad_gip2.py`, `diag_bt_rumble.py`, `check_prereqs3.py` и `check_prereqs4.py` вызывают `find_gcc()` из `csrc/build.py` и используют рядом лежащий `riscv-none-elf-objdump`.
- **Граница ответственности:** все скрипты в `tools/archive/` содержат захардкоженные адреса под конкретные стоковые образы (`V1.02 / r79`) и не предназначены для переиспользования в рантайме или тестах.
