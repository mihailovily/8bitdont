import threading
from pathlib import Path

from rich.text import Text
from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Container, Horizontal, Vertical, VerticalScroll
from textual.events import Key
from textual.screen import ModalScreen
from textual.widgets import (
    Button,
    Checkbox,
    DataTable,
    Footer,
    Header,
    Input,
    Label,
    ProgressBar,
    RichLog,
    Select,
    Static,
    TabbedContent,
    TabPane,
)

from core.config_proto import (
    AD_FLAG_GIP_RATE_MASK,
    AD_FLAG_GIP_RATE_SHIFT,
    AD_MODE_GIP,
    AD_MODE_HID0B22,
    AD_MODE_NAMES,
    AD_MODE_XINPUT,
    ConfigV1,
    FLAG_INV_LY,
    FLAG_INV_RY,
    FLAG_SAME_BDADDR,
    FLAG_SHARE_STAR,
    GIP_RATE_HZ,
    HZ_TO_GIP_RATE,
    LED_OFF,
    LED_PROFILE_BLINK,
    LED_STOCK,
    PADDLE_BUTTON_BITS,
    PADDLE_SLOTS,
    PROFILE_0B13,
    PROFILE_0B22,
    PROFILE_DINPUT,
    RUMBLE_MIRROR_TRIG,
    RUMBLE_NATIVE_4CH,
    RUMBLE_OFF,
    RUMBLE_TRIG_ON_PRESS,
    RUMBLE_TRIG_PROPORTIONAL,
)
from core.device_manager import (
    BUILD_PRESETS,
    HID_LOCK,
    ROOT,
    BuildController,
    DatImageInfo,
    DeviceSummary,
    list_device_summaries,
    open_client_for_target,
    run_build_preset,
    scan_dat_files,
    sha256_bytes,
    smart_flash,
    timestamped_dump_path,
)


class ConfirmModal(ModalScreen[bool]):
    BINDINGS = [
        Binding("escape", "cancel", "Cancel"),
        Binding("n", "cancel", "No"),
        Binding("y", "confirm", "Yes"),
    ]

    DEFAULT_CSS = """
    ConfirmModal {
        align: center middle;
        background: rgba(0, 0, 0, 0.72);
    }
    #modal-box {
        width: 68;
        height: auto;
        border: solid #22d3ee;
        background: #11161d;
        padding: 1 2;
    }
    #modal-title {
        text-style: bold;
        color: #22d3ee;
        margin-bottom: 1;
    }
    #modal-body {
        margin-bottom: 1;
        color: #e6edf5;
    }
    #modal-buttons {
        height: auto;
        align-horizontal: right;
    }
    #modal-buttons Button {
        margin-left: 1;
    }
    """

    def __init__(self, title: str, body: str, confirm_label: str = "Подтвердить [Y]") -> None:
        super().__init__()
        self._title = title
        self._body = body
        self._confirm_label = confirm_label

    def compose(self) -> ComposeResult:
        with Container(id="modal-box"):
            yield Static(self._title, id="modal-title")
            yield Static(self._body, id="modal-body")
            with Horizontal(id="modal-buttons"):
                yield Button("Отмена [N]", id="btn-no")
                yield Button(self._confirm_label, variant="primary", id="btn-yes")

    @on(Button.Pressed, "#btn-yes")
    def action_confirm(self) -> None:
        self.dismiss(True)

    @on(Button.Pressed, "#btn-no")
    def action_cancel(self) -> None:
        self.dismiss(False)


PADDLE_BASE_OPTIONS: list[tuple[str, int]] = [(k, v) for k, v in PADDLE_BUTTON_BITS.items()]


class EightBitDontApp(App):
    TITLE = "8bitdont TUI"
    SUB_TITLE = "Ultimate 3C+ Flasher / Configurator / Builder"

    CSS = """
    Screen {
        background: #0d1117;
        color: #e6edf5;
    }
    Header {
        background: #161b22;
        color: #22d3ee;
        text-style: bold;
    }
    Footer {
        background: #161b22;
    }
    #dev-bar {
        height: auto;
        max-height: 5;
        border: solid #30363d;
        background: #11161d;
        padding: 0 1;
        margin: 0 1;
    }
    #main-tabs {
        height: 1fr;
        margin: 0 1;
    }
    TabPane {
        padding: 0 1;
    }
    .panel {
        border: solid #30363d;
        background: #11161d;
        padding: 1 1;
        margin-bottom: 1;
        height: auto;
    }
    .panel-title {
        color: #22d3ee;
        text-style: bold;
        margin-bottom: 1;
    }
    .row {
        height: auto;
        align-vertical: middle;
        margin-bottom: 1;
    }
    .row-tight {
        height: auto;
        align-vertical: middle;
    }
    .field-lbl {
        width: 18;
        color: #93a4b8;
        padding-top: 1;
    }
    .num-lbl {
        width: 5;
        color: #93a4b8;
        padding-top: 1;
        text-align: right;
        margin-right: 1;
    }
    .num-in {
        width: 9;
        margin-right: 1;
    }
    Select {
        width: 38;
        margin-right: 1;
    }
    .pad-sel {
        width: 24;
        margin-right: 1;
    }
    Button {
        margin-right: 1;
    }
    DataTable {
        height: 1fr;
        min-height: 7;
        border: solid #30363d;
        background: #0d1117;
        margin-bottom: 1;
    }
    DataTable:focus {
        border: solid #22d3ee;
    }
    #build-table {
        height: 9;
        min-height: 9;
    }
    #build-log {
        height: 1fr;
        min-height: 8;
        border: solid #30363d;
        background: #090d12;
        padding: 0 1;
    }
    #event-log {
        height: 6;
        border: solid #30363d;
        background: #090d12;
        margin: 0 1;
        padding: 0 1;
    }
    #event-log.hidden {
        display: none;
    }
    ProgressBar {
        width: 1fr;
        margin-right: 1;
    }
    .status-line {
        color: #93a4b8;
        margin-bottom: 1;
    }
    """

    BINDINGS = [
        Binding("f1", "switch_tab('tab-flash')", "1:Flash"),
        Binding("f2", "switch_tab('tab-adapter')", "2:Adapter"),
        Binding("f3", "switch_tab('tab-gamepad')", "3:Gamepad"),
        Binding("f4", "switch_tab('tab-service')", "4:Service"),
        Binding("f5", "switch_tab('tab-build')", "5:Build"),
        Binding("f6", "refresh_all", "Refresh"),
        Binding("f9", "toggle_log", "Log"),
        Binding("ctrl+q", "quit", "Quit"),
    ]

    def __init__(self) -> None:
        super().__init__()
        self._task_active = threading.Event()
        self._dat_images: list[DatImageInfo] = []
        self._selected_dat: DatImageInfo | None = None
        self._selected_build_key: str = BUILD_PRESETS[0].key
        self._last_dev_sig: tuple = ()
        self._flash_cancel = threading.Event()
        self._build_ctrl = BuildController()

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static("Устройства: сканирование...", id="dev-bar")

        with TabbedContent(id="main-tabs"):
            with TabPane("1: Flash", id="tab-flash"):
                yield DataTable(id="dat-table", cursor_type="row")
                with Vertical(classes="panel"):
                    yield Static("Выберите .dat файл стрелками и нажмите Enter для прошивки.", id="flash-info", classes="status-line")
                    with Horizontal(classes="row"):
                        yield Checkbox("Auto-boot (0x50)", value=True, id="chk-autoboot")
                        yield Checkbox("Verify CRC", value=True, id="chk-verify")
                        yield Checkbox("Force erase", value=False, id="chk-force")
                        yield Checkbox("Backup .dat", value=True, id="chk-backup")
                    with Horizontal(classes="row"):
                        yield Button("Прошить [Enter]", variant="primary", id="btn-flash")
                        yield Button("Отменить ожидание", variant="error", id="btn-flash-cancel", disabled=True)
                        yield Button("Обновить список", id="btn-flash-rescan")
                    with Horizontal(classes="row-tight"):
                        yield ProgressBar(total=100, show_eta=False, id="flash-progress")
                        yield Static("Готов", id="flash-stage")

            with TabPane("2: Adapter", id="tab-adapter"):
                with VerticalScroll():
                    with Vertical(classes="panel"):
                        yield Static("Адаптер 2.4G (локально 0xFFA0 — 2069 / 207D / 0B22)", classes="panel-title")
                        yield Static("Статус: не считан (нажми «Считать»)", id="ad-status", classes="status-line")
                        with Horizontal(classes="row"):
                            yield Label("USB-режим:", classes="field-lbl")
                            yield Select(
                                [(AD_MODE_NAMES[m], m) for m in (AD_MODE_XINPUT, AD_MODE_HID0B22, AD_MODE_GIP)],
                                value=AD_MODE_GIP,
                                allow_blank=False,
                                id="ad-mode-sel",
                            )
                        with Horizontal(classes="row"):
                            yield Label("Частота GIP:", classes="field-lbl")
                            yield Select(
                                [("500 Hz (bInterval=2)", 500), ("250 Hz (bInterval=4)", 250), ("125 Hz (bInterval=8)", 125)],
                                value=500,
                                allow_blank=False,
                                id="ad-rate-sel",
                            )
                        with Horizontal(classes="row"):
                            yield Label("Опции Mode 1:", classes="field-lbl")
                            yield Checkbox("SHARE_STAR (Star -> Share в 0B22)", value=False, disabled=True, id="ad-share-star")
                        with Horizontal(classes="row-tight"):
                            yield Button("Считать", id="btn-ad-read")
                            yield Button("Сохранить", variant="success", id="btn-ad-save")
                            yield Button("Сохранить + Ребут (0xA4)", variant="primary", id="btn-ad-save-reboot")
                            yield Button("Ребут (0xA4)", id="btn-ad-reboot")
                            yield Button("Сброс (0xA3)", variant="error", id="btn-ad-reset")

            with TabPane("3: Gamepad", id="tab-gamepad"):
                with VerticalScroll():
                    with Vertical(classes="panel"):
                        yield Static("Геймпад MultiV2 (ConfigV1)", classes="panel-title")
                        yield Static("Статус: не считан", id="gp-status", classes="status-line")
                        with Horizontal(classes="row"):
                            yield Label("Транспорт:", classes="field-lbl")
                            yield Select(
                                [("USB напрямую (2DC8:2066)", "gp_usb"), ("2.4G туннель (2DC8:2069)", "gp_24g")],
                                value="gp_usb",
                                allow_blank=False,
                                id="gp-target-sel",
                            )
                            yield Button("Считать", id="btn-gp-read")
                        with Horizontal(classes="row"):
                            yield Label("BLE-профиль:", classes="field-lbl")
                            yield Select(
                                [
                                    ("0 — DInput (Stock 2DC8:2067)", PROFILE_DINPUT),
                                    ("1 — Xbox Series (045E:0B13)", PROFILE_0B13),
                                    ("2 — Xbox Elite 2 (045E:0B22)", PROFILE_0B22),
                                ],
                                value=PROFILE_0B22,
                                allow_blank=False,
                                id="gp-profile-sel",
                            )
                        with Horizontal(classes="row"):
                            yield Label("Вибрация / LED:", classes="field-lbl")
                            yield Select(
                                [
                                    ("0 — Нативная 4-кан.", RUMBLE_NATIVE_4CH),
                                    ("1 — Дубль на курки", RUMBLE_MIRROR_TRIG),
                                    ("2 — Выкл", RUMBLE_OFF),
                                    ("3 — Курки при нажатии", RUMBLE_TRIG_ON_PRESS),
                                    ("4 — Адаптивные курки", RUMBLE_TRIG_PROPORTIONAL),
                                ],
                                value=RUMBLE_NATIVE_4CH,
                                allow_blank=False,
                                id="gp-rmode-sel",
                            )
                            yield Select(
                                [("0 — Мигнуть + сток", LED_PROFILE_BLINK), ("1 — Сток", LED_STOCK), ("2 — Выкл", LED_OFF)],
                                value=LED_PROFILE_BLINK,
                                allow_blank=False,
                                id="gp-lmode-sel",
                            )
                        with Horizontal(classes="row"):
                            yield Label("Флаги:", classes="field-lbl")
                            yield Checkbox("INV_LY", id="gp-flag-ly")
                            yield Checkbox("INV_RY", id="gp-flag-ry")
                            yield Checkbox("SHARE_STAR", id="gp-flag-star")
                            yield Checkbox("SAME_BDADDR", id="gp-flag-mac")
                        with Horizontal(classes="row"):
                            yield Label("Rumble Gain %:", classes="field-lbl")
                            yield Label("L:", classes="num-lbl")
                            yield Input("100", id="gp-g0", classes="num-in")
                            yield Label("R:", classes="num-lbl")
                            yield Input("100", id="gp-g1", classes="num-in")
                            yield Label("LT:", classes="num-lbl")
                            yield Input("100", id="gp-g2", classes="num-in")
                            yield Label("RT:", classes="num-lbl")
                            yield Input("100", id="gp-g3", classes="num-in")
                        with Horizontal(classes="row"):
                            yield Label("Deadzone %:", classes="field-lbl")
                            yield Label("LS:", classes="num-lbl")
                            yield Input("0", id="gp-d0", classes="num-in")
                            yield Label("RS:", classes="num-lbl")
                            yield Input("0", id="gp-d1", classes="num-in")
                            yield Label("LT:", classes="num-lbl")
                            yield Input("0", id="gp-d2", classes="num-in")
                            yield Label("RT:", classes="num-lbl")
                            yield Input("0", id="gp-d3", classes="num-in")
                        with Horizontal(classes="row"):
                            yield Label("Лепестки (PR/PL):", classes="field-lbl")
                            for i in (0, 1):
                                yield Label(f"{PADDLE_SLOTS[i]}:", classes="num-lbl")
                                yield Select(PADDLE_BASE_OPTIONS, value=0, allow_blank=False, id=f"gp-p{i}", classes="pad-sel")
                        with Horizontal(classes="row"):
                            yield Label("Лепестки (L4/R4):", classes="field-lbl")
                            for i in (2, 3):
                                yield Label(f"{PADDLE_SLOTS[i]}:", classes="num-lbl")
                                yield Select(PADDLE_BASE_OPTIONS, value=0, allow_blank=False, id=f"gp-p{i}", classes="pad-sel")
                        with Horizontal(classes="row"):
                            yield Label("JSON файл:", classes="field-lbl")
                            yield Input("cfg.json", id="gp-json-path")
                            yield Button("Экспорт", id="btn-gp-export")
                            yield Button("Импорт", id="btn-gp-import")
                        with Horizontal(classes="row-tight"):
                            yield Button("Записать", variant="success", id="btn-gp-save")
                            yield Button("Записать + Ребут (0xA4)", variant="primary", id="btn-gp-save-reboot")
                            yield Button("Ребут (0xA4)", id="btn-gp-reboot")
                            yield Button("Сброс (0xA3)", variant="error", id="btn-gp-reset")

            with TabPane("4: Service", id="tab-service"):
                with Vertical(classes="panel"):
                    yield Static("Сервис 0xAE (дампы) и управление питанием / BOOT", classes="panel-title")
                    with Horizontal(classes="row"):
                        yield Label("Цель:", classes="field-lbl")
                        yield Select(
                            [
                                ("Геймпад USB (2DC8:2066)", "gp_usb"),
                                ("Геймпад 2.4G туннель (2DC8:2069)", "gp_24g"),
                                ("Адаптер 2.4G локально (2069/207D/0B22)", "adapter"),
                            ],
                            value="adapter",
                            allow_blank=False,
                            id="svc-target-sel",
                        )
                    with Horizontal(classes="row"):
                        yield Label("Папка дампов:", classes="field-lbl")
                        yield Input("backups", id="svc-out-dir")
                    with Horizontal(classes="row"):
                        yield Button("Ping (0x77)", id="btn-svc-ping")
                        yield Button("Info (0xA0)", id="btn-svc-info")
                        yield Button("Dump DataFlash (4 KB)", variant="primary", id="btn-svc-df")
                        yield Button("Dump Bootloader (24 KB)", variant="primary", id="btn-svc-boot")
                    with Horizontal(classes="row"):
                        yield Button("Soft Reboot (0xA4)", id="btn-svc-reboot")
                        yield Button("Enter BOOT (0x50)", variant="error", id="btn-svc-enter-boot")
                    with Horizontal(classes="row-tight"):
                        yield ProgressBar(total=100, show_eta=False, id="svc-progress")
                        yield Static("Готов", id="svc-stage")

            with TabPane("5: Build / Patch", id="tab-build"):
                yield DataTable(id="build-table", cursor_type="row")
                with Horizontal(classes="row"):
                    yield Button("Запустить [Enter]", variant="primary", id="btn-build-run")
                    yield Button("Остановить", variant="error", id="btn-build-stop", disabled=True)
                    yield Button("Очистить лог", id="btn-build-clear")
                yield RichLog(id="build-log", highlight=False, markup=False)

        yield RichLog(id="event-log", highlight=False, markup=False)
        yield Footer()

    def on_mount(self) -> None:
        dt = self.query_one("#dat-table", DataTable)
        dt.add_columns("Target", "Файл", "Ver", "Размер", "Статус")

        bt = self.query_one("#build-table", DataTable)
        bt.add_columns("Задача", "Команды")
        for p in BUILD_PRESETS:
            bt.add_row(p.name, p.desc, key=p.key)

        self._refresh_dat_table()
        self._poll_devices(force_probe=True)
        self.set_interval(2.0, self._device_timer)

    def on_unmount(self) -> None:
        self._flash_cancel.set()
        self._build_ctrl.cancel_sync()

    def on_key(self, event: Key) -> None:
        if (
            isinstance(self.focused, Input)
            or len(self.screen_stack) > 1
            or any(sel.expanded for sel in self.query(Select))
        ):
            return
        tab_map = {
            "1": "tab-flash",
            "2": "tab-adapter",
            "3": "tab-gamepad",
            "4": "tab-service",
            "5": "tab-build",
        }
        if event.character in tab_map:
            self.action_switch_tab(tab_map[event.character])
            event.stop()
        elif event.character == "q":
            self.exit()
            event.stop()

    def _begin_task(self) -> bool:
        if self._task_active.is_set():
            self.log_event("[WARN] Дождись завершения текущей операции.")
            return False
        self._task_active.set()
        return True

    def _end_task(self, refresh_devs: bool = False) -> None:
        self._task_active.clear()
        if refresh_devs:
            self._poll_devices(force_probe=True)

    def log_event(self, msg: str) -> None:
        self.query_one("#event-log", RichLog).write(msg)

    def _set_static(self, selector: str, text: str) -> None:
        self.query_one(selector, Static).update(text)

    def _set_progress(self, bar_sel: str, stage_sel: str, total: int, progress: int, stage: str | None = None) -> None:
        self.query_one(bar_sel, ProgressBar).update(total=max(total, 1), progress=progress)
        if stage is not None:
            self.query_one(stage_sel, Static).update(stage)

    def _set_flash_buttons(self, running: bool) -> None:
        self.query_one("#btn-flash", Button).disabled = running
        self.query_one("#btn-flash-cancel", Button).disabled = not running

    def _set_build_buttons(self, running: bool) -> None:
        self.query_one("#btn-build-run", Button).disabled = running
        self.query_one("#btn-build-stop", Button).disabled = not running

    def _write_build_line(self, line: str) -> None:
        self.query_one("#build-log", RichLog).write(Text.from_ansi(line))

    def action_switch_tab(self, tab_id: str) -> None:
        self.query_one("#main-tabs", TabbedContent).active = tab_id

    def action_toggle_log(self) -> None:
        self.query_one("#event-log", RichLog).toggle_class("hidden")

    def action_refresh_all(self) -> None:
        self._refresh_dat_table()
        self._poll_devices(force_probe=True)
        self.log_event("[INFO] Обновлены списки .dat и HID-устройств.")

    def _device_timer(self) -> None:
        if not self._task_active.is_set():
            self._poll_devices(force_probe=False)

    @work(thread=True, exclusive=True, group="poll")
    def _poll_devices(self, force_probe: bool = False) -> None:
        if self._task_active.is_set():
            return
        try:
            quick = list_device_summaries(probe=False)
            sig = tuple((d.role, d.vid, d.pid, d.path_str) for d in quick)
            if not force_probe and sig == self._last_dev_sig:
                return
            self._last_dev_sig = sig
            detailed = list_device_summaries(probe=True)
            self.call_from_thread(self._render_dev_bar, detailed)
        except Exception as exc:
            self.call_from_thread(self._set_static, "#dev-bar", f"Ошибка опроса HID: {exc}")

    def _render_dev_bar(self, devs: list[DeviceSummary]) -> None:
        if not devs:
            self._set_static(
                "#dev-bar",
                "Устройства: не найдено (если адаптер в Mode 2 045E:0B00 — выключи геймпад для 2DC8:207D)",
            )
            return
        lines = []
        for d in devs:
            tag = "BOOT" if d.role == "boot" else "RUN "
            tail = f" — {d.detail}" if d.detail else ""
            lines.append(f"[{tag}] {d.vid:04X}:{d.pid:04X} ({d.product or d.id_str}){tail}")
        self._set_static("#dev-bar", "\n".join(lines))

    def _refresh_dat_table(self) -> None:
        self._dat_images = scan_dat_files(ROOT)
        dt = self.query_one("#dat-table", DataTable)
        dt.clear()
        for idx, img in enumerate(self._dat_images):
            ver = f"v{img.version / 100:.2f} r{img.rev}" if img.valid else "-"
            sz = f"{img.size} B ({img.sectors}s)" if img.valid else f"{img.size} B"
            st = "OK" if img.valid else f"ERR: {img.error[:36]}"
            dt.add_row(img.target, img.rel_path, ver, sz, st, key=str(idx))
        if self._dat_images:
            self._select_dat_index(0)
        else:
            self._selected_dat = None
            self._set_static("#flash-info", "Файлы .dat не найдены в firmware/ и backups/.")

    def _select_dat_index(self, idx: int) -> None:
        if 0 <= idx < len(self._dat_images):
            img = self._dat_images[idx]
            self._selected_dat = img
            if img.valid:
                txt = (
                    f"Выбран: {img.rel_path} | Target={img.target} (PID=0x{img.pid:04X}) | "
                    f"{img.size} B ({img.sectors} сект.) | CS1={img.cs1:08X} CS2={img.cs2:08X}"
                )
            else:
                txt = f"Битый образ: {img.rel_path} — {img.error}"
            self._set_static("#flash-info", txt)

    @on(DataTable.RowHighlighted, "#dat-table")
    def _on_dat_highlight(self, event: DataTable.RowHighlighted) -> None:
        if event.row_key and event.row_key.value is not None:
            self._select_dat_index(int(event.row_key.value))

    @on(DataTable.RowSelected, "#dat-table")
    def _on_dat_selected(self, event: DataTable.RowSelected) -> None:
        if event.row_key and event.row_key.value is not None:
            self._select_dat_index(int(event.row_key.value))
            self._confirm_and_flash()

    @on(Button.Pressed, "#btn-flash")
    def _on_flash_btn(self) -> None:
        self._confirm_and_flash()

    @on(Button.Pressed, "#btn-flash-rescan")
    def _on_flash_rescan(self) -> None:
        self._refresh_dat_table()

    @on(Button.Pressed, "#btn-flash-cancel")
    def _on_flash_cancel(self) -> None:
        self._flash_cancel.set()
        self.log_event("[WARN] Запрошена отмена ожидания устройства...")

    def _confirm_and_flash(self) -> None:
        if self._task_active.is_set():
            self.log_event("[WARN] Дождись завершения текущей операции.")
            return
        img = self._selected_dat
        if img is None:
            self.log_event("[ERR] Сначала выбери .dat файл.")
            return
        if not img.valid:
            self.log_event(f"[ERR] Образ не прошёл проверку: {img.error}")
            return
        auto_boot = self.query_one("#chk-autoboot", Checkbox).value
        force = self.query_one("#chk-force", Checkbox).value
        verify = self.query_one("#chk-verify", Checkbox).value
        backup_dir = (ROOT / "backups") if self.query_one("#chk-backup", Checkbox).value else None

        body = (
            f"Файл:   {img.rel_path}\n"
            f"Цель:   {img.target} (PID=0x{img.pid:04X}, {img.sectors} сект., {img.size} B)\n"
            f"CS1/2:  {img.cs1:08X} / {img.cs2:08X} [OK]\n"
            f"Опции:  auto_boot={auto_boot}, force={force}, verify={verify}, backup={backup_dir is not None}"
        )

        def after_modal(ok: bool | None) -> None:
            if ok and self._begin_task():
                self._flash_cancel.clear()
                self._set_flash_buttons(True)
                self._set_progress("#flash-progress", "#flash-stage", 100, 0, "Подготовка...")
                self._run_flash(img, auto_boot, force, verify, backup_dir)

        self.push_screen(ConfirmModal("Подтверждение прошивки", body, "Прошить [Y]"), after_modal)

    @work(thread=True)
    def _run_flash(
        self,
        img: DatImageInfo,
        auto_boot: bool,
        force: bool,
        verify: bool,
        backup_dir: Path | None,
    ) -> None:
        def on_status(msg: str) -> None:
            self.call_from_thread(self._set_static, "#flash-stage", msg)
            self.call_from_thread(self.log_event, f"[FLASH] {msg}")

        def on_progress(done: int, total: int, stage: str) -> None:
            self.call_from_thread(
                self._set_progress,
                "#flash-progress",
                "#flash-stage",
                total,
                done,
                f"{stage} ({done}/{total} B)",
            )

        try:
            stats = smart_flash(
                img.path,
                auto_boot=auto_boot,
                force_erase=force,
                verify=verify,
                backup_dir=backup_dir,
                cancel_event=self._flash_cancel,
                on_status=on_status,
                on_progress=on_progress,
            )
            msg = (
                f"Готово: {stats['total_bytes']} B "
                f"(written={stats['written_sectors']}, skipped={stats['skipped_sectors']})"
            )
            self.call_from_thread(self._set_static, "#flash-stage", msg)
            self.call_from_thread(self.log_event, f"[OK] {msg}")
            if stats.get("backup_path"):
                self.call_from_thread(self._refresh_dat_table)
        except Exception as exc:
            self.call_from_thread(self._set_static, "#flash-stage", f"Ошибка: {exc}")
            self.call_from_thread(self.log_event, f"[FAIL] Прошивка: {exc}")
        finally:
            self.call_from_thread(self._set_flash_buttons, False)
            self.call_from_thread(self._end_task, True)

    @on(Select.Changed, "#ad-mode-sel")
    def _on_ad_mode_changed(self, event: Select.Changed) -> None:
        cb = self.query_one("#ad-share-star", Checkbox)
        is_0b22 = event.value == AD_MODE_HID0B22
        cb.disabled = not is_0b22
        if not is_0b22:
            cb.value = False

    @on(Button.Pressed, "#btn-ad-read")
    def _on_ad_read(self) -> None:
        if self._begin_task():
            self._adapter_read_worker()

    @on(Button.Pressed, "#btn-ad-save")
    def _on_ad_save(self) -> None:
        self._start_adapter_write(reboot=False)

    @on(Button.Pressed, "#btn-ad-save-reboot")
    def _on_ad_save_reboot(self) -> None:
        self._start_adapter_write(reboot=True)

    def _start_adapter_write(self, reboot: bool) -> None:
        mode = int(self.query_one("#ad-mode-sel", Select).value)
        hz = int(self.query_one("#ad-rate-sel", Select).value)
        share_star = 1 if (mode == AD_MODE_HID0B22 and self.query_one("#ad-share-star", Checkbox).value) else 0
        if self._begin_task():
            self._adapter_write_worker(mode, hz, share_star, reboot)

    @on(Button.Pressed, "#btn-ad-reboot")
    def _on_ad_reboot(self) -> None:
        if self._begin_task():
            self._adapter_cmd_worker("reboot")

    @on(Button.Pressed, "#btn-ad-reset")
    def _on_ad_reset(self) -> None:
        def after_modal(ok: bool | None) -> None:
            if ok and self._begin_task():
                self._adapter_cmd_worker("reset")

        self.push_screen(
            ConfirmModal("Сброс адаптера", "Сбросить AdConfigV1 адаптера к Stock XInput (0xA3)?"),
            after_modal,
        )

    def _apply_adapter_ui(self, saved_mode: int, hz: int, flags: int, status_text: str) -> None:
        self.query_one("#ad-mode-sel", Select).value = saved_mode
        self.query_one("#ad-rate-sel", Select).value = hz
        cb = self.query_one("#ad-share-star", Checkbox)
        cb.disabled = saved_mode != AD_MODE_HID0B22
        cb.value = bool(flags & 1) if saved_mode == AD_MODE_HID0B22 else False
        self._set_static("#ad-status", status_text)
        self.log_event(f"[OK] Адаптер считан: {status_text}")

    @work(thread=True)
    def _adapter_read_worker(self) -> None:
        try:
            with HID_LOCK:
                tr, cli = open_client_for_target("adapter")
                try:
                    info = cli.get_info()
                    if not info.is_adapter_v2:
                        raise RuntimeError(f"Подключённый адаптер не на Adapter v2 ({info.profile_name})")
                    saved_mode, flags = cli.read_adapter_config()
                finally:
                    tr.close()
            hz = GIP_RATE_HZ[(flags & AD_FLAG_GIP_RATE_MASK) >> AD_FLAG_GIP_RATE_SHIFT]
            st = f"Active: {info.profile_name} | Saved: {AD_MODE_NAMES.get(saved_mode)} | {hz} Hz | flags=0x{flags:02X}"
            self.call_from_thread(self._apply_adapter_ui, saved_mode, hz, flags, st)
        except Exception as exc:
            self.call_from_thread(self._set_static, "#ad-status", f"Ошибка: {exc}")
            self.call_from_thread(self.log_event, f"[FAIL] Адаптер: {exc}")
        finally:
            self.call_from_thread(self._end_task, False)

    @work(thread=True)
    def _adapter_write_worker(self, mode: int, hz: int, share_star: int, reboot: bool) -> None:
        try:
            if share_star and mode != AD_MODE_HID0B22:
                raise ValueError("SHARE_STAR доступен только в режиме 0B22")
            flags = (HZ_TO_GIP_RATE[hz] << AD_FLAG_GIP_RATE_SHIFT) | share_star
            with HID_LOCK:
                tr, cli = open_client_for_target("adapter")
                try:
                    info = cli.get_info()
                    if not info.is_adapter_v2:
                        raise RuntimeError("Адаптер не на прошивке Adapter v2")
                    cli.set_adapter_mode(mode, flags)
                    if reboot:
                        cli.reboot()
                finally:
                    tr.close()
            msg = f"Сохранено: {AD_MODE_NAMES[mode]}, {hz} Hz, flags=0x{flags:02X}" + (" + ребут 0xA4" if reboot else "")
            self.call_from_thread(self._set_static, "#ad-status", msg)
            self.call_from_thread(self.log_event, f"[OK] {msg}")
        except Exception as exc:
            self.call_from_thread(self._set_static, "#ad-status", f"Ошибка: {exc}")
            self.call_from_thread(self.log_event, f"[FAIL] Адаптер: {exc}")
        finally:
            self.call_from_thread(self._end_task, reboot)

    @work(thread=True)
    def _adapter_cmd_worker(self, action: str) -> None:
        try:
            with HID_LOCK:
                tr, cli = open_client_for_target("adapter")
                try:
                    info = cli.get_info()
                    if not info.is_adapter_v2:
                        raise RuntimeError(f"Операция '{action}' требует Adapter v2 (получено: {info.profile_name})")
                    if action == "reset":
                        cli.reset_config()
                        msg = "AdConfigV1 сброшен к Stock XInput (0xA3)."
                    else:
                        cli.reboot()
                        msg = "Отправлен софт-ребут адаптера (0xA4)."
                finally:
                    tr.close()
            self.call_from_thread(self._set_static, "#ad-status", msg)
            self.call_from_thread(self.log_event, f"[OK] {msg}")
        except Exception as exc:
            self.call_from_thread(self.log_event, f"[FAIL] Адаптер {action}: {exc}")
        finally:
            self.call_from_thread(self._end_task, True)

    def _apply_cfg_to_ui(self, cfg: ConfigV1, status_text: str) -> None:
        self.query_one("#gp-profile-sel", Select).value = cfg.ble_profile
        self.query_one("#gp-rmode-sel", Select).value = cfg.rumble_mode
        self.query_one("#gp-lmode-sel", Select).value = cfg.led_mode
        self.query_one("#gp-flag-ly", Checkbox).value = bool(cfg.flags & FLAG_INV_LY)
        self.query_one("#gp-flag-ry", Checkbox).value = bool(cfg.flags & FLAG_INV_RY)
        self.query_one("#gp-flag-star", Checkbox).value = bool(cfg.flags & FLAG_SHARE_STAR)
        self.query_one("#gp-flag-mac", Checkbox).value = bool(cfg.flags & FLAG_SAME_BDADDR)
        for i in range(4):
            self.query_one(f"#gp-g{i}", Input).value = str(cfg.rumble_gain[i])
            self.query_one(f"#gp-d{i}", Input).value = str(cfg.deadzone[i])
            sel = self.query_one(f"#gp-p{i}", Select)
            mask = cfg.paddles[i]
            opts = list(PADDLE_BASE_OPTIONS)
            if mask not in PADDLE_BUTTON_BITS.values():
                opts.append((f"Combo (0x{mask:08X})", mask))
            sel.set_options(opts)
            sel.value = mask
        self._set_static("#gp-status", status_text)

    def _read_cfg_from_ui(self) -> ConfigV1:
        flags = 0
        if self.query_one("#gp-flag-ly", Checkbox).value:
            flags |= FLAG_INV_LY
        if self.query_one("#gp-flag-ry", Checkbox).value:
            flags |= FLAG_INV_RY
        if self.query_one("#gp-flag-star", Checkbox).value:
            flags |= FLAG_SHARE_STAR
        if self.query_one("#gp-flag-mac", Checkbox).value:
            flags |= FLAG_SAME_BDADDR
        gains = tuple(int(self.query_one(f"#gp-g{i}", Input).value.strip()) for i in range(4))
        dz = tuple(int(self.query_one(f"#gp-d{i}", Input).value.strip()) for i in range(4))
        pads = tuple(int(self.query_one(f"#gp-p{i}", Select).value) for i in range(4))
        cfg = ConfigV1(
            ble_profile=int(self.query_one("#gp-profile-sel", Select).value),
            flags=flags,
            rumble_mode=int(self.query_one("#gp-rmode-sel", Select).value),
            led_mode=int(self.query_one("#gp-lmode-sel", Select).value),
            rumble_gain=gains,
            deadzone=dz,
            paddles=pads,
        )
        cfg.validate()
        return cfg

    @on(Button.Pressed, "#btn-gp-read")
    def _on_gp_read(self) -> None:
        target = str(self.query_one("#gp-target-sel", Select).value)
        if self._begin_task():
            self._gp_read_worker(target)

    @on(Button.Pressed, "#btn-gp-save")
    def _on_gp_save(self) -> None:
        self._start_gp_write(reboot=False)

    @on(Button.Pressed, "#btn-gp-save-reboot")
    def _on_gp_save_reboot(self) -> None:
        self._start_gp_write(reboot=True)

    def _start_gp_write(self, reboot: bool) -> None:
        try:
            cfg = self._read_cfg_from_ui()
        except Exception as exc:
            self.log_event(f"[FAIL] Валидация ConfigV1: {exc}")
            return
        target = str(self.query_one("#gp-target-sel", Select).value)
        if self._begin_task():
            self._gp_write_worker(target, cfg, reboot)

    @on(Button.Pressed, "#btn-gp-reboot")
    def _on_gp_reboot(self) -> None:
        target = str(self.query_one("#gp-target-sel", Select).value)
        if self._begin_task():
            self._gp_cmd_worker(target, "reboot")

    @on(Button.Pressed, "#btn-gp-reset")
    def _on_gp_reset(self) -> None:
        target = str(self.query_one("#gp-target-sel", Select).value)

        def after_modal(ok: bool | None) -> None:
            if ok and self._begin_task():
                self._gp_cmd_worker(target, "reset")

        self.push_screen(
            ConfirmModal("Сброс геймпада", "Сбросить ConfigV1 на геймпаде к дефолтам (0xA3)?"),
            after_modal,
        )

    @on(Button.Pressed, "#btn-gp-export")
    def _on_gp_export(self) -> None:
        try:
            cfg = self._read_cfg_from_ui()
            p = Path(self.query_one("#gp-json-path", Input).value.strip() or "cfg.json")
            if not p.is_absolute():
                p = ROOT / p
            p.parent.mkdir(parents=True, exist_ok=True)
            cfg.save_json(p)
            self.log_event(f"[OK] Конфиг экспортирован в {p}")
        except Exception as exc:
            self.log_event(f"[FAIL] Экспорт JSON: {exc}")

    @on(Button.Pressed, "#btn-gp-import")
    def _on_gp_import(self) -> None:
        try:
            p = Path(self.query_one("#gp-json-path", Input).value.strip() or "cfg.json")
            if not p.is_absolute():
                p = ROOT / p
            cfg = ConfigV1.load_json(p)
            self._apply_cfg_to_ui(cfg, f"Загружен из {p.name} (не записан на геймпад)")
            self.log_event(f"[OK] Конфиг загружен из {p}")
        except Exception as exc:
            self.log_event(f"[FAIL] Импорт JSON: {exc}")

    @work(thread=True)
    def _gp_read_worker(self, target: str) -> None:
        try:
            with HID_LOCK:
                tr, cli = open_client_for_target(target)
                try:
                    info = cli.get_info()
                    if info.is_dumper or info.is_adapter_v2:
                        raise RuntimeError(f"Нужен геймпад MultiV2 (получено: {info.profile_name})")
                    cfg = cli.read_config()
                finally:
                    tr.close()
            st = f"MultiV2 v{info.version} | Active: {info.profile_name} | target={target}"
            self.call_from_thread(self._apply_cfg_to_ui, cfg, st)
            self.call_from_thread(self.log_event, f"[OK] {st}")
        except Exception as exc:
            self.call_from_thread(self._set_static, "#gp-status", f"Ошибка: {exc}")
            self.call_from_thread(self.log_event, f"[FAIL] Чтение ConfigV1: {exc}")
        finally:
            self.call_from_thread(self._end_task, False)

    @work(thread=True)
    def _gp_write_worker(self, target: str, cfg: ConfigV1, reboot: bool) -> None:
        try:
            with HID_LOCK:
                tr, cli = open_client_for_target(target)
                try:
                    info = cli.get_info()
                    if info.is_dumper or info.is_adapter_v2:
                        raise RuntimeError(f"Запись ConfigV1 требует MultiV2 (получено: {info.profile_name})")
                    cli.write_config(cfg)
                    if reboot:
                        cli.reboot()
                finally:
                    tr.close()
            msg = "ConfigV1 записан в DataFlash" + (" + ребут 0xA4" if reboot else "")
            self.call_from_thread(self._set_static, "#gp-status", msg)
            self.call_from_thread(self.log_event, f"[OK] {msg}")
        except Exception as exc:
            self.call_from_thread(self._set_static, "#gp-status", f"Ошибка: {exc}")
            self.call_from_thread(self.log_event, f"[FAIL] Запись ConfigV1: {exc}")
        finally:
            self.call_from_thread(self._end_task, reboot)

    @work(thread=True)
    def _gp_cmd_worker(self, target: str, action: str) -> None:
        try:
            with HID_LOCK:
                tr, cli = open_client_for_target(target)
                try:
                    info = cli.get_info()
                    if info.is_dumper or info.is_adapter_v2:
                        raise RuntimeError(f"Команда '{action}' требует MultiV2 (получено: {info.profile_name})")
                    if action == "reset":
                        cli.reset_config()
                        cfg = cli.read_config()
                        self.call_from_thread(self._apply_cfg_to_ui, cfg, "ConfigV1 сброшен к дефолтам")
                        msg = "ConfigV1 сброшен (0xA3)."
                    else:
                        cli.reboot()
                        msg = "Отправлен софт-ребут геймпада (0xA4)."
                finally:
                    tr.close()
            self.call_from_thread(self.log_event, f"[OK] {msg}")
        except Exception as exc:
            self.call_from_thread(self.log_event, f"[FAIL] Геймпад {action}: {exc}")
        finally:
            self.call_from_thread(self._end_task, action == "reboot")

    def _start_service_op(self, op: str) -> None:
        target = str(self.query_one("#svc-target-sel", Select).value)
        out_dir_raw = self.query_one("#svc-out-dir", Input).value.strip() or "backups"
        out_dir = Path(out_dir_raw) if Path(out_dir_raw).is_absolute() else (ROOT / out_dir_raw)
        if self._begin_task():
            if op == "dump_df":
                self._set_progress("#svc-progress", "#svc-stage", 0x1000, 0, "Чтение DataFlash...")
            elif op == "dump_boot":
                self._set_progress("#svc-progress", "#svc-stage", 0x6000, 0, "Чтение Bootloader...")
            self._service_worker(target, op, out_dir)

    @on(Button.Pressed, "#btn-svc-ping")
    def _on_svc_ping(self) -> None:
        self._start_service_op("ping")

    @on(Button.Pressed, "#btn-svc-info")
    def _on_svc_info(self) -> None:
        self._start_service_op("info")

    @on(Button.Pressed, "#btn-svc-df")
    def _on_svc_df(self) -> None:
        self._start_service_op("dump_df")

    @on(Button.Pressed, "#btn-svc-boot")
    def _on_svc_boot(self) -> None:
        self._start_service_op("dump_boot")

    @on(Button.Pressed, "#btn-svc-reboot")
    def _on_svc_reboot(self) -> None:
        self._start_service_op("reboot")

    @on(Button.Pressed, "#btn-svc-enter-boot")
    def _on_svc_enter_boot(self) -> None:
        target = str(self.query_one("#svc-target-sel", Select).value)
        if target == "gp_24g":
            self.log_event("[ERR] Вход в BOOT (0x50) запрещён по 2.4G-туннелю.")
            return
        self.push_screen(
            ConfirmModal("Вход в BOOT (0x50)", f"Перевести устройство ({target}) в режим загрузчика BOOT?"),
            lambda ok: self._start_service_op("enter_boot") if ok else None,
        )

    @work(thread=True)
    def _service_worker(self, target: str, op: str, out_dir: Path) -> None:
        def on_prog(done: int, total: int) -> None:
            self.call_from_thread(self._set_progress, "#svc-progress", "#svc-stage", total, done, f"{done}/{total} B")

        try:
            with HID_LOCK:
                tr, cli = open_client_for_target(target)
                try:
                    if op == "ping":
                        ok = cli.ping()
                        msg = "Ping 0x77: OK" if ok else "Ping 0x77: TIMEOUT"
                    elif op == "info":
                        info = cli.get_info()
                        msg = f"0xA0: ver={info.version}, profile={info.profile_name}, cfg={info.cfg_size}B, feat=0x{info.features:02X}"
                    elif op == "dump_df":
                        data = cli.dump_dataflash(0x1000, on_progress=on_prog)
                        out_dir.mkdir(parents=True, exist_ok=True)
                        dst = timestamped_dump_path(out_dir, "dataflash_ad" if target == "adapter" else "dataflash_gp")
                        dst.write_bytes(data)
                        msg = f"Дамп сохранён: {dst.name} ({len(data)} B, sha256={sha256_bytes(data)[:16]}...)"
                    elif op == "dump_boot":
                        data = cli.dump_bootloader(on_progress=on_prog)
                        out_dir.mkdir(parents=True, exist_ok=True)
                        dst = timestamped_dump_path(out_dir, "bootloader_ad" if target == "adapter" else "bootloader_gp")
                        dst.write_bytes(data)
                        msg = f"Дамп сохранён: {dst.name} ({len(data)} B, sha256={sha256_bytes(data)[:16]}...)"
                    elif op == "reboot":
                        info = cli.get_info()
                        if info.is_dumper:
                            raise RuntimeError("Ребут 0xA4 не поддерживается на Service Dumper")
                        cli.reboot()
                        msg = "Soft reboot (0xA4) подтверждён."
                    elif op == "enter_boot":
                        cli.enter_bootloader()
                        msg = "Команда входа в BOOT (0x50) отправлена."
                    else:
                        msg = f"Неизвестная операция: {op}"
                finally:
                    tr.close()
            self.call_from_thread(self._set_static, "#svc-stage", msg)
            self.call_from_thread(self.log_event, f"[OK] {msg}")
        except Exception as exc:
            self.call_from_thread(self._set_static, "#svc-stage", f"Ошибка: {exc}")
            self.call_from_thread(self.log_event, f"[FAIL] Service {op}: {exc}")
        finally:
            self.call_from_thread(self._end_task, op in ("reboot", "enter_boot"))

    @on(DataTable.RowHighlighted, "#build-table")
    def _on_build_highlight(self, event: DataTable.RowHighlighted) -> None:
        if event.row_key and event.row_key.value is not None:
            self._selected_build_key = str(event.row_key.value)

    @on(DataTable.RowSelected, "#build-table")
    def _on_build_selected(self, event: DataTable.RowSelected) -> None:
        if event.row_key and event.row_key.value is not None:
            self._selected_build_key = str(event.row_key.value)
            self._start_build(self._selected_build_key)

    @on(Button.Pressed, "#btn-build-run")
    def _on_build_run(self) -> None:
        self._start_build(self._selected_build_key)

    @on(Button.Pressed, "#btn-build-stop")
    def _on_build_stop(self) -> None:
        self._build_ctrl.cancel()

    @on(Button.Pressed, "#btn-build-clear")
    def _on_build_clear(self) -> None:
        self.query_one("#build-log", RichLog).clear()

    def _start_build(self, key: str) -> None:
        if not self._begin_task():
            return
        self._build_ctrl.reset()
        self._set_build_buttons(True)
        self.log_event(f"[BUILD] Запуск задачи: {key}")
        self._run_build_worker(key)

    @work(thread=True)
    def _run_build_worker(self, key: str) -> None:
        def emit(line: str) -> None:
            self.call_from_thread(self._write_build_line, line)

        try:
            ok = run_build_preset(key, on_line=emit, controller=self._build_ctrl)
            if ok:
                self.call_from_thread(self._refresh_dat_table)
                self.call_from_thread(self.log_event, f"[OK] Задача {key} завершена, список .dat обновлён.")
            else:
                self.call_from_thread(self.log_event, f"[FAIL] Задача {key} завершилась с ошибкой или отменена.")
        except Exception as exc:
            emit(f"[ERROR] {exc}")
            self.call_from_thread(self.log_event, f"[FAIL] Build {key}: {exc}")
        finally:
            self.call_from_thread(self._set_build_buttons, False)
            self.call_from_thread(self._end_task, False)


def main() -> None:
    EightBitDontApp().run()


if __name__ == "__main__":
    main()
