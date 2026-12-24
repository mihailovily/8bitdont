import argparse
import json
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from rich.text import Text
from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Container, Horizontal, Vertical, VerticalScroll
from textual.events import DescendantBlur, DescendantFocus, Key, Leave, MouseDown, MouseMove, MouseUp
from textual.message import Message
from textual.reactive import reactive
from textual.screen import ModalScreen
from textual.widget import Widget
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
    PROFILE_NAMES,
    RUMBLE_MIRROR_TRIG,
    RUMBLE_NATIVE_4CH,
    RUMBLE_OFF,
    RUMBLE_TRIG_ON_PRESS,
    RUMBLE_TRIG_PROPORTIONAL,
)
from core.device_manager import (
    BUILD_PRESETS,
    HID_LOCK,
    BuildController,
    DatImageInfo,
    DeviceSummary,
    get_work_dir,
    list_device_summaries,
    open_client_for_target,
    run_build_preset,
    scan_dat_files,
    sha256_bytes,
    smart_flash,
    timestamped_dump_path,
)
from core.flasher import FlashPlan, REBOOT_CONFIRMED, build_flash_plan, crc16_modbus
from core.i18n import SUPPORTED_LANGS, set_lang, t

PADDLE_BASE_OPTIONS: list[tuple[str, int]] = [(k, v) for k, v in PADDLE_BUTTON_BITS.items()]
PADDLE_COMBO_ITEMS: list[tuple[str, int]] = [(k, v) for k, v in PADDLE_BUTTON_BITS.items() if v != 0]
PADDLE_KNOWN_MASK = 0
for _, _m in PADDLE_COMBO_ITEMS:
    PADDLE_KNOWN_MASK |= _m

def _gp_target_label(key: str | None) -> str:
    if key in ("gp_usb", "gp_24g", "import", "defaults"):
        return t(f"gp.src.{key}")
    return key or t("gp.src.unread")


@dataclass
class GpTargetSync:
    dev_id: str = ""
    active_profile: int | None = None
    boot_same_bdaddr: bool | None = None
    saved_same_bdaddr: bool | None = None
    synced: bool = False


HINT_IDS: frozenset[str] = frozenset({
    "chk-autoboot",
    "chk-verify",
    "chk-force",
    "chk-backup",
    "btn-flash",
    "btn-flash-cancel",
    "ad-mode-sel",
    "ad-rate-sel",
    "ad-share-star",
    "btn-ad-save",
    "btn-ad-save-reboot",
    "btn-ad-reset",
    "gp-target-sel",
    "gp-profile-sel",
    "gp-rmode-sel",
    "gp-lmode-sel",
    "gp-flag-ly",
    "gp-flag-ry",
    "gp-flag-star",
    "gp-flag-mac",
    "gp-g0",
    "gp-g1",
    "gp-g2",
    "gp-g3",
    "gp-d0",
    "gp-d1",
    "gp-d2",
    "gp-d3",
    "gp-p2",
    "gp-p3",
    "gp-p1",
    "gp-p0",
    "btn-combo-2",
    "btn-combo-3",
    "btn-combo-1",
    "btn-combo-0",
    "btn-gp-preview",
    "btn-gp-defaults",
    "btn-gp-save",
    "btn-gp-save-reboot",
    "btn-gp-reset",
    "btn-svc-df",
    "btn-svc-boot",
    "btn-svc-enter-boot",
})


class IntSlider(Widget, can_focus=True):
    BAR_W = 16
    BAR_START = 6
    BAR_END = BAR_START + BAR_W - 1

    DEFAULT_CSS = """
    IntSlider {
        height: 1;
        width: 31;
        margin-right: 2;
    }
    IntSlider:focus {
        background: #1b2533;
    }
    """

    value: reactive[int] = reactive(0)

    class Changed(Message):
        def __init__(self, slider: "IntSlider", value: int) -> None:
            super().__init__()
            self.slider = slider
            self.value = value

    def __init__(
        self,
        label: str,
        min_val: int,
        max_val: int,
        value: int = 0,
        step: int = 5,
        unit: str = "%",
        fill_style: str = "cyan",
        tooltip: str = "",
        id: str | None = None,
    ) -> None:
        super().__init__(id=id)
        self._label = label
        self.min_val = min_val
        self.max_val = max_val
        self.step = step
        self._unit = unit
        self._fill_style = fill_style
        self._dragging = False
        self._buf = ""
        self._buf_timer = None
        self.value = max(min_val, min(max_val, value))
        self._pre_edit = self.value
        if tooltip:
            self.tooltip = tooltip

    def _clear_buf(self) -> None:
        if self._buf_timer is not None:
            self._buf_timer.stop()
            self._buf_timer = None
        if self._buf:
            self._buf = ""
            self.refresh()

    def on_blur(self) -> None:
        self._clear_buf()

    def render(self) -> Text:
        span = max(1, self.max_val - self.min_val)
        pos = round((self.value - self.min_val) * (self.BAR_W - 1) / span)
        t = Text()
        t.append(f"{self._label:<3s} ", style="#93a4b8")
        t.append("◀ ", style="bold #22d3ee" if self.has_focus else "#64748b")
        if pos > 0:
            t.append("━" * pos, style=self._fill_style)
        t.append("●", style="bold white" if self.has_focus else self._fill_style)
        rem = self.BAR_W - 1 - pos
        if rem > 0:
            t.append("─" * rem, style="#30363d")
        t.append(" ▶ ", style="bold #22d3ee" if self.has_focus else "#64748b")
        val_style = "bold yellow underline" if self._buf else f"bold {self._fill_style}"
        t.append(f"{self.value:3d}{self._unit}", style=val_style)
        return t

    def _set_user_value(self, new_val: int) -> None:
        clamped = max(self.min_val, min(self.max_val, new_val))
        if clamped != self.value:
            self.value = clamped
            self.post_message(self.Changed(self, clamped))

    def _value_for_x(self, x: int) -> int:
        clamped_x = max(self.BAR_START, min(self.BAR_END, x))
        ratio = (clamped_x - self.BAR_START) / (self.BAR_W - 1)
        return round(self.min_val + ratio * (self.max_val - self.min_val))

    def on_mouse_down(self, event: MouseDown) -> None:
        if event.button != 1:
            return
        self._clear_buf()
        self.focus()
        if event.x in (3, 4, 5):
            self._set_user_value(self.value - self.step)
        elif event.x in (self.BAR_END + 1, self.BAR_END + 2, self.BAR_END + 3):
            self._set_user_value(self.value + self.step)
        elif self.BAR_START <= event.x <= self.BAR_END:
            self._dragging = True
            self.capture_mouse()
            self._set_user_value(self._value_for_x(event.x))
        event.stop()

    def on_mouse_move(self, event: MouseMove) -> None:
        if self._dragging:
            self._set_user_value(self._value_for_x(event.x))
            event.stop()

    def on_mouse_up(self, event: MouseUp) -> None:
        if self._dragging:
            self._dragging = False
            self.release_mouse()
            event.stop()

    def on_key(self, event: Key) -> None:
        if event.character and event.character.isdigit():
            if not self._buf:
                self._pre_edit = self.value
            cand = (self._buf + event.character)[-3:]
            num = min(self.max_val, int(cand))
            self._buf = str(num)
            self._set_user_value(num)
            if self._buf_timer is not None:
                self._buf_timer.stop()
            self._buf_timer = self.set_timer(1.2, self._clear_buf)
            self.refresh()
            event.stop()
            return
        if event.key == "backspace":
            if not self._buf:
                self._pre_edit = self.value
                cand = str(self.value)[:-1]
            else:
                cand = self._buf[:-1]
            self._buf = cand
            self._set_user_value(int(cand) if cand else self.min_val)
            if self._buf_timer is not None:
                self._buf_timer.stop()
            self._buf_timer = self.set_timer(1.2, self._clear_buf) if cand else None
            self.refresh()
            event.stop()
            return
        if event.key == "enter" and self._buf:
            self._clear_buf()
            event.stop()
            return
        if event.key == "escape" and self._buf:
            prev = self._pre_edit
            self._clear_buf()
            self._set_user_value(prev)
            event.stop()
            return

        self._clear_buf()
        if event.key == "left":
            self._set_user_value(self.value - self.step)
            event.stop()
        elif event.key == "right":
            self._set_user_value(self.value + self.step)
            event.stop()
        elif event.character in ("-", "["):
            self._set_user_value(self.value - 1)
            event.stop()
        elif event.character in ("+", "=", "]"):
            self._set_user_value(self.value + 1)
            event.stop()
        elif event.key == "home":
            self._set_user_value(self.min_val)
            event.stop()
        elif event.key == "end":
            self._set_user_value(self.max_val)
            event.stop()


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
        width: 72;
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

    def __init__(self, title: str, body: str, confirm_label: str | None = None) -> None:
        super().__init__()
        self._title = title
        self._body = body
        self._confirm_label = confirm_label if confirm_label is not None else t("modal.confirm_yes")

    def compose(self) -> ComposeResult:
        with Container(id="modal-box"):
            yield Static(self._title, id="modal-title")
            yield Static(self._body, id="modal-body")
            with Horizontal(id="modal-buttons"):
                yield Button(t("modal.confirm_no"), id="btn-no")
                yield Button(self._confirm_label, variant="primary", id="btn-yes")

    @on(Button.Pressed, "#btn-yes")
    def action_confirm(self) -> None:
        self.dismiss(True)

    @on(Button.Pressed, "#btn-no")
    def action_cancel(self) -> None:
        self.dismiss(False)


class ComboModal(ModalScreen[int | None]):
    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    DEFAULT_CSS = """
    ComboModal {
        align: center middle;
        background: rgba(0, 0, 0, 0.72);
    }
    #combo-box {
        width: 74;
        height: auto;
        border: solid #22d3ee;
        background: #11161d;
        padding: 1 2;
    }
    #combo-title {
        text-style: bold;
        color: #22d3ee;
        margin-bottom: 1;
    }
    #combo-mask {
        color: #10b981;
        margin-bottom: 1;
    }
    .combo-row {
        height: auto;
    }
    .combo-row Checkbox {
        width: 22;
    }
    #combo-buttons {
        height: auto;
        align-horizontal: right;
        margin-top: 1;
    }
    #combo-buttons Button {
        margin-left: 1;
    }
    """

    def __init__(self, slot_name: str, p_label: str, mask: int) -> None:
        super().__init__()
        self._slot_name = slot_name
        self._p_label = p_label
        self._extra_bits = mask & ~PADDLE_KNOWN_MASK
        self._mask = mask & 0xFFFFFFFF

    def compose(self) -> ComposeResult:
        with Container(id="combo-box"):
            yield Static(t("modal.combo_title", slot_name=self._slot_name, p_label=self._p_label), id="combo-title")
            yield Static(self._format_mask(), id="combo-mask")
            for row_start in range(0, len(PADDLE_COMBO_ITEMS), 3):
                with Horizontal(classes="combo-row"):
                    for idx in range(row_start, min(row_start + 3, len(PADDLE_COMBO_ITEMS))):
                        name, bit_mask = PADDLE_COMBO_ITEMS[idx]
                        yield Checkbox(name, value=bool(self._mask & bit_mask), id=f"cb-bit-{idx}")
            if self._extra_bits:
                yield Checkbox(t("modal.combo_extra", bits=self._extra_bits), value=True, id="cb-extra")
            with Horizontal(id="combo-buttons"):
                yield Button(t("modal.combo_clear"), id="btn-combo-clear")
                yield Button(t("modal.combo_cancel"), id="btn-combo-cancel")
                yield Button(t("modal.combo_ok"), variant="primary", id="btn-combo-ok")

    def _format_mask(self) -> str:
        return t("modal.combo_mask", mask=self._mask)

    def _recalc(self) -> None:
        mask = 0
        for idx, (_, bit_mask) in enumerate(PADDLE_COMBO_ITEMS):
            if self.query_one(f"#cb-bit-{idx}", Checkbox).value:
                mask |= bit_mask
        if self._extra_bits and self.query_one("#cb-extra", Checkbox).value:
            mask |= self._extra_bits
        self._mask = mask & 0xFFFFFFFF
        self.query_one("#combo-mask", Static).update(self._format_mask())

    @on(Checkbox.Changed)
    def _on_cb_changed(self) -> None:
        self._recalc()

    @on(Button.Pressed, "#btn-combo-clear")
    def _on_clear(self) -> None:
        for idx in range(len(PADDLE_COMBO_ITEMS)):
            self.query_one(f"#cb-bit-{idx}", Checkbox).value = False
        if self._extra_bits:
            self.query_one("#cb-extra", Checkbox).value = False
        self._recalc()

    @on(Button.Pressed, "#btn-combo-cancel")
    def action_cancel(self) -> None:
        self.dismiss(None)

    @on(Button.Pressed, "#btn-combo-ok")
    def _on_ok(self) -> None:
        self.dismiss(self._mask)


class ConfigPreviewModal(ModalScreen[None]):
    BINDINGS = [Binding("escape", "close", "Close")]

    DEFAULT_CSS = """
    ConfigPreviewModal {
        align: center middle;
        background: rgba(0, 0, 0, 0.72);
    }
    #preview-box {
        width: 78;
        height: auto;
        max-height: 90%;
        border: solid #22d3ee;
        background: #11161d;
        padding: 1 2;
    }
    #preview-title {
        text-style: bold;
        color: #22d3ee;
        margin-bottom: 1;
    }
    #preview-scroll {
        height: auto;
        max-height: 24;
        border: solid #30363d;
        background: #090d12;
        padding: 1;
        margin-bottom: 1;
    }
    #preview-buttons {
        height: auto;
        align-horizontal: right;
    }
    #preview-buttons Button {
        margin-left: 1;
    }
    """

    def __init__(self, cfg: ConfigV1) -> None:
        super().__init__()
        self._cfg = cfg
        self._json_str = json.dumps(cfg.to_dict(), indent=2)

    def compose(self) -> ComposeResult:
        raw = self._cfg.to_bytes()
        crc = crc16_modbus(raw[:-2])
        lines = [
            f"ConfigV1 (36 B, <H6B4B4B4IHH, CRC-16/MODBUS = 0x{crc:04X}):",
            f"  [00..03] hdr:     {raw[0:4].hex(' ').upper()}",
            f"  [04..07] modes:   {raw[4:8].hex(' ').upper()}  (prof={raw[4]}, flags=0x{raw[5]:02X}, rmode={raw[6]}, lmode={raw[7]})",
            f"  [08..11] gain:    {raw[8:12].hex(' ').upper()}  ({list(self._cfg.rumble_gain)})",
            f"  [12..15] dz:      {raw[12:16].hex(' ').upper()}  ({list(self._cfg.deadzone)})",
            f"  [16..31] paddles: {raw[16:32].hex(' ').upper()}  ([PR, PL, L4, R4])",
            f"  [32..35] rsv/crc: {raw[32:36].hex(' ').upper()}",
            "",
            "cfg.json:",
            self._json_str,
        ]
        with Container(id="preview-box"):
            yield Static(t("modal.preview_title"), id="preview-title")
            with VerticalScroll(id="preview-scroll"):
                yield Static("\n".join(lines))
            with Horizontal(id="preview-buttons"):
                yield Button(t("modal.preview_copy"), id="btn-prev-copy")
                yield Button(t("modal.preview_close"), variant="primary", id="btn-prev-close")

    @on(Button.Pressed, "#btn-prev-copy")
    def _on_copy(self) -> None:
        self.app.copy_to_clipboard(self._json_str)
        self.dismiss(None)

    @on(Button.Pressed, "#btn-prev-close")
    def action_close(self) -> None:
        self.dismiss(None)


class EightBitDontApp(App):
    TITLE = "8bitdont"
    SUB_TITLE = "Device: scanning..."
    PROBE_RETRY_DELAY = 4.0
    REBOOT_POLL_ATTEMPTS = 6
    REBOOT_POLL_DELAY = 0.4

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
    #hint-bar {
        height: 4;
        border: solid #30363d;
        background: #11161d;
        color: #93a4b8;
        padding: 0 1;
        margin: 0 1;
    }
    #hint-bar.visible {
        border: solid #22d3ee;
        color: #e6edf5;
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
    .sub-title {
        color: #22d3ee;
        text-style: bold;
        border-top: solid #243041;
        padding-top: 1;
        margin: 1 0 1 0;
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
        width: 17;
        color: #93a4b8;
        padding-top: 1;
    }
    .pad-lbl {
        width: 11;
        color: #93a4b8;
        padding-top: 1;
        text-align: right;
        margin-right: 1;
    }
    Select {
        width: 34;
        margin-right: 1;
    }
    .pad-sel {
        width: 22;
        margin-right: 1;
    }
    .btn-sm {
        min-width: 9;
        margin-right: 2;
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
        height: 5;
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
    Input {
        width: 1fr;
        margin-right: 1;
    }
    .status-line {
        color: #93a4b8;
        margin-bottom: 1;
    }
    .meta-bar {
        color: #10b981;
        background: #0d1219;
        border: solid #243041;
        padding: 0 1;
        margin-bottom: 1;
        height: auto;
    }
    .meta-bar.reboot {
        color: #f59e0b;
        border: solid #f59e0b;
    }
    """

    BINDINGS = [
        Binding("f1", "switch_tab('tab-flash')", "1:Flash"),
        Binding("f2", "switch_tab('tab-adapter')", "2:Adapter"),
        Binding("f3", "switch_tab('tab-gamepad')", "3:Gamepad"),
        Binding("f4", "switch_tab('tab-service')", "4:Service"),
        Binding("f5", "switch_tab('tab-build')", "5:Build"),
        Binding("f6", "switch_tab('tab-help')", "6:Help"),
        Binding("f7", "refresh_all", "Refresh"),
        Binding("f9", "toggle_log", "Log"),
        Binding("ctrl+q", "quit", "Quit"),
    ]

    def __init__(self, work_dir: Path | None = None) -> None:
        super().__init__()
        self._work_dir = get_work_dir(work_dir)
        self._task_active = threading.Event()
        self._dat_images: list[DatImageInfo] = []
        self._selected_dat: DatImageInfo | None = None
        self._selected_build_key: str = BUILD_PRESETS[0].key
        self._last_dev_sig: tuple = ()
        self._last_probe_ok: bool = True
        self._next_retry_mono: float = 0.0
        self._flash_state_lock = threading.Lock()
        self._flash_cancel = threading.Event()
        self._flash_critical = threading.Event()
        self._svc_cancel = threading.Event()
        self._quit_pending = threading.Event()
        self._build_ctrl = BuildController()
        self._ad_share_star: bool = False
        self._ad_form_stale: bool = False
        self._gp_source_target: str | None = None
        self._gp_current_target: str = "gp_usb"
        self._gp_target_sync: dict[str, GpTargetSync] = {}
        self._gp_drafts: dict[str, ConfigV1] = {}
        self._gp_draft_sources: dict[str, str | None] = {}
        self._active_hint_id: str | None = None
        self._hint_source: str | None = None

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static("", id="hint-bar")
        yield from self._compose_tabs()
        yield RichLog(id="event-log", highlight=False, markup=False)
        yield Footer()

    def _compose_tabs(self) -> ComposeResult:
        with TabbedContent(id="main-tabs"):
            with TabPane("1: Flash", id="tab-flash"):
                yield DataTable(id="dat-table", cursor_type="row")
                with Vertical(classes="panel"):
                    yield Static(t("flash.ui.scanning"), id="flash-info", classes="status-line")
                    with Horizontal(classes="row"):
                        yield Checkbox(t("flash.ui.chk_autoboot"), value=True, id="chk-autoboot")
                        yield Checkbox(t("flash.ui.chk_verify"), value=True, id="chk-verify")
                    with Horizontal(classes="row"):
                        yield Checkbox(t("flash.ui.chk_force"), value=False, id="chk-force")
                        yield Checkbox(t("flash.ui.chk_backup"), value=False, id="chk-backup")
                    with Horizontal(classes="row"):
                        yield Button(t("flash.ui.btn_flash"), variant="primary", id="btn-flash")
                        yield Button(t("flash.ui.btn_cancel"), variant="error", id="btn-flash-cancel", disabled=True)
                        yield Button(t("flash.ui.btn_rescan"), id="btn-flash-rescan")
                    with Horizontal(classes="row-tight"):
                        yield ProgressBar(total=100, show_eta=False, id="flash-progress")
                        yield Static(t("app.ready"), id="flash-stage")

            with TabPane("2: Adapter", id="tab-adapter"):
                with VerticalScroll():
                    with Vertical(classes="panel"):
                        yield Static(t("ad.ui.title"), classes="panel-title")
                        yield Static(t("ad.ui.status_unread"), id="ad-status", classes="status-line")
                        with Horizontal(classes="row"):
                            yield Label(t("ad.ui.lbl_mode"), classes="field-lbl")
                            yield Select(
                                [
                                    (t("ad.ui.mode_xinput"), AD_MODE_XINPUT),
                                    (t("ad.ui.mode_0b22"), AD_MODE_HID0B22),
                                    (t("ad.ui.mode_gip"), AD_MODE_GIP),
                                ],
                                value=AD_MODE_GIP,
                                allow_blank=False,
                                id="ad-mode-sel",
                            )
                        with Horizontal(classes="row"):
                            yield Label(t("ad.ui.lbl_rate"), classes="field-lbl")
                            yield Select(
                                [
                                    (t("ad.ui.rate_hz", hz=500), 500),
                                    (t("ad.ui.rate_hz", hz=250), 250),
                                    (t("ad.ui.rate_hz", hz=125), 125),
                                ],
                                value=500,
                                allow_blank=False,
                                id="ad-rate-sel",
                            )
                        with Horizontal(classes="row"):
                            yield Label(t("ad.ui.lbl_mode1_opts"), classes="field-lbl")
                            yield Checkbox(
                                t("ad.ui.chk_share_star"),
                                value=False,
                                disabled=True,
                                id="ad-share-star",
                            )
                        with Horizontal(classes="row"):
                            yield Button(t("ad.ui.btn_read"), id="btn-ad-read")
                            yield Button(t("ad.ui.btn_save"), variant="success", id="btn-ad-save")
                            yield Button(t("ad.ui.btn_save_reboot"), variant="primary", id="btn-ad-save-reboot")
                        with Horizontal(classes="row-tight"):
                            yield Button(t("ad.ui.btn_reboot"), id="btn-ad-reboot")
                            yield Button(t("ad.ui.btn_reset"), variant="error", id="btn-ad-reset")

            with TabPane("3: Gamepad", id="tab-gamepad"):
                with VerticalScroll():
                    with Vertical(classes="panel"):
                        yield Static(t("gp.ui.title"), classes="panel-title")
                        yield Static(t("gp.ui.status_unread"), id="gp-status", classes="status-line")
                        yield Static("", id="gp-live-meta", classes="meta-bar")

                        with Horizontal(classes="row"):
                            yield Label(t("gp.ui.lbl_transport"), classes="field-lbl")
                            yield Select(
                                [(t("gp.src.gp_usb"), "gp_usb"), (t("gp.src.gp_24g"), "gp_24g")],
                                value="gp_usb",
                                allow_blank=False,
                                id="gp-target-sel",
                            )
                            yield Button(t("gp.ui.btn_read"), id="btn-gp-read")
                        with Horizontal(classes="row"):
                            yield Label("", classes="field-lbl")
                            yield Button(t("gp.ui.btn_preview"), id="btn-gp-preview")
                            yield Button(t("gp.ui.btn_defaults"), id="btn-gp-defaults")

                        with Horizontal(classes="row"):
                            yield Label(t("gp.ui.lbl_profile"), classes="field-lbl")
                            yield Select(
                                [
                                    (t("gp.ui.profile_dinput"), PROFILE_DINPUT),
                                    (t("gp.ui.profile_0b13"), PROFILE_0B13),
                                    (t("gp.ui.profile_0b22"), PROFILE_0B22),
                                ],
                                value=PROFILE_0B22,
                                allow_blank=False,
                                id="gp-profile-sel",
                            )

                        with Horizontal(classes="row"):
                            yield Label(t("gp.ui.lbl_rumble"), classes="field-lbl")
                            yield Select(
                                [
                                    (t("gp.ui.rmode_native"), RUMBLE_NATIVE_4CH),
                                    (t("gp.ui.rmode_mirror"), RUMBLE_MIRROR_TRIG),
                                    (t("gp.ui.rmode_off"), RUMBLE_OFF),
                                    (t("gp.ui.rmode_trig_press"), RUMBLE_TRIG_ON_PRESS),
                                    (t("gp.ui.rmode_trig_prop"), RUMBLE_TRIG_PROPORTIONAL),
                                ],
                                value=RUMBLE_NATIVE_4CH,
                                allow_blank=False,
                                id="gp-rmode-sel",
                            )
                        with Horizontal(classes="row"):
                            yield Label(t("gp.ui.lbl_led"), classes="field-lbl")
                            yield Select(
                                [
                                    (t("gp.ui.lmode_blink"), LED_PROFILE_BLINK),
                                    (t("gp.ui.lmode_stock"), LED_STOCK),
                                    (t("gp.ui.lmode_off"), LED_OFF),
                                ],
                                value=LED_PROFILE_BLINK,
                                allow_blank=False,
                                id="gp-lmode-sel",
                            )

                        with Horizontal(classes="row"):
                            yield Label(t("gp.ui.lbl_flags"), classes="field-lbl")
                            yield Checkbox(t("gp.ui.flag_ly"), id="gp-flag-ly")
                            yield Checkbox(t("gp.ui.flag_ry"), id="gp-flag-ry")
                        with Horizontal(classes="row"):
                            yield Label("", classes="field-lbl")
                            yield Checkbox(t("gp.ui.flag_star"), id="gp-flag-star")
                            yield Checkbox(t("gp.ui.flag_mac"), id="gp-flag-mac")

                        yield Static(t("gp.ui.sec_gain"), classes="sub-title")
                        with Horizontal(classes="row"):
                            yield Button(t("gp.ui.btn_gain_100"), id="btn-gain-100")
                            yield Button(t("gp.ui.btn_gain_soft"), id="btn-gain-soft")
                            yield Button(t("gp.ui.btn_gain_grips"), id="btn-gain-grips")
                            yield Button(t("gp.ui.btn_gain_60"), id="btn-gain-60")
                        with Horizontal(classes="row"):
                            yield IntSlider("L", 0, 100, 100, step=5, fill_style="cyan", id="gp-g0")
                            yield IntSlider("R", 0, 100, 100, step=5, fill_style="cyan", id="gp-g1")
                        with Horizontal(classes="row"):
                            yield IntSlider("LT", 0, 100, 100, step=5, fill_style="green", id="gp-g2")
                            yield IntSlider("RT", 0, 100, 100, step=5, fill_style="green", id="gp-g3")

                        yield Static(t("gp.ui.sec_dz"), classes="sub-title")
                        with Horizontal(classes="row"):
                            yield IntSlider("LS", 0, 50, 0, step=5, fill_style="yellow", id="gp-d0")
                            yield IntSlider("RS", 0, 50, 0, step=5, fill_style="yellow", id="gp-d1")
                        with Horizontal(classes="row"):
                            yield IntSlider("LT", 0, 50, 0, step=5, fill_style="yellow", id="gp-d2")
                            yield IntSlider("RT", 0, 50, 0, step=5, fill_style="yellow", id="gp-d3")

                        yield Static(t("gp.ui.sec_paddles"), classes="sub-title")
                        with Horizontal(classes="row", id="paddles-top-row"):
                            yield Label("L4 (P3):", classes="pad-lbl")
                            yield Select(
                                PADDLE_BASE_OPTIONS,
                                value=0,
                                allow_blank=False,
                                id="gp-p2",
                                classes="pad-sel",
                            )
                            yield Button(t("gp.ui.btn_combo"), id="btn-combo-2", classes="btn-sm")
                            yield Label("R4 (P1):", classes="pad-lbl")
                            yield Select(
                                PADDLE_BASE_OPTIONS,
                                value=0,
                                allow_blank=False,
                                id="gp-p3",
                                classes="pad-sel",
                            )
                            yield Button(t("gp.ui.btn_combo"), id="btn-combo-3", classes="btn-sm")
                        with Horizontal(classes="row", id="paddles-bot-row"):
                            yield Label("PL (P4):", classes="pad-lbl")
                            yield Select(
                                PADDLE_BASE_OPTIONS,
                                value=0,
                                allow_blank=False,
                                id="gp-p1",
                                classes="pad-sel",
                            )
                            yield Button(t("gp.ui.btn_combo"), id="btn-combo-1", classes="btn-sm")
                            yield Label("PR (P2):", classes="pad-lbl")
                            yield Select(
                                PADDLE_BASE_OPTIONS,
                                value=0,
                                allow_blank=False,
                                id="gp-p0",
                                classes="pad-sel",
                            )
                            yield Button(t("gp.ui.btn_combo"), id="btn-combo-0", classes="btn-sm")

                        with Horizontal(classes="row"):
                            yield Label(t("gp.ui.lbl_json"), classes="field-lbl")
                            yield Input("cfg.json", id="gp-json-path")
                            yield Button(t("gp.ui.btn_export"), id="btn-gp-export")
                            yield Button(t("gp.ui.btn_import"), id="btn-gp-import")
                        with Horizontal(classes="row"):
                            yield Button(t("gp.ui.btn_save"), variant="success", id="btn-gp-save")
                            yield Button(t("gp.ui.btn_save_reboot"), variant="primary", id="btn-gp-save-reboot")
                        with Horizontal(classes="row-tight"):
                            yield Button(t("gp.ui.btn_reboot"), id="btn-gp-reboot")
                            yield Button(t("gp.ui.btn_reset"), variant="error", id="btn-gp-reset")

            with TabPane("4: Service", id="tab-service"):
                with Vertical(classes="panel"):
                    yield Static(t("svc.ui.title"), classes="panel-title")
                    with Horizontal(classes="row"):
                        yield Label(t("svc.ui.lbl_target"), classes="field-lbl")
                        yield Select(
                            [
                                (t("svc.ui.tgt_gp_usb"), "gp_usb"),
                                (t("svc.ui.tgt_gp_24g"), "gp_24g"),
                                (t("svc.ui.tgt_adapter"), "adapter"),
                            ],
                            value="adapter",
                            allow_blank=False,
                            id="svc-target-sel",
                        )
                    with Horizontal(classes="row"):
                        yield Label(t("svc.ui.lbl_out_dir"), classes="field-lbl")
                        yield Input("backups", id="svc-out-dir")
                    with Horizontal(classes="row"):
                        yield Button(t("svc.ui.btn_ping"), id="btn-svc-ping")
                        yield Button(t("svc.ui.btn_info"), id="btn-svc-info")
                        yield Button(t("svc.ui.btn_mac"), id="btn-svc-mac")
                    with Horizontal(classes="row"):
                        yield Button(t("svc.ui.btn_df"), variant="primary", id="btn-svc-df")
                        yield Button(t("svc.ui.btn_boot"), variant="primary", id="btn-svc-boot")
                        yield Button(t("svc.ui.btn_cancel"), variant="error", id="btn-svc-cancel", disabled=True)
                    with Horizontal(classes="row"):
                        yield Button(t("svc.ui.btn_reboot"), id="btn-svc-reboot")
                        yield Button(t("svc.ui.btn_enter_boot"), variant="error", id="btn-svc-enter-boot")
                    with Horizontal(classes="row-tight"):
                        yield ProgressBar(total=100, show_eta=False, id="svc-progress")
                        yield Static(t("app.ready"), id="svc-stage")

            with TabPane("5: Build / Patch", id="tab-build"):
                yield DataTable(id="build-table", cursor_type="row")
                with Horizontal(classes="row"):
                    yield Button(t("build.ui.btn_run"), variant="primary", id="btn-build-run")
                    yield Button(t("build.ui.btn_stop"), variant="error", id="btn-build-stop", disabled=True)
                    yield Button(t("build.ui.btn_clear"), id="btn-build-clear")
                yield RichLog(id="build-log", highlight=False, markup=False)

            with TabPane("6: Help", id="tab-help"):
                with VerticalScroll():
                    with Vertical(classes="panel"):
                        yield Static(t("help.body"))

    def on_mount(self) -> None:
        dt = self.query_one("#dat-table", DataTable)
        dt.add_columns(
            t("flash.ui.col_target"),
            t("flash.ui.col_file"),
            t("flash.ui.col_ver"),
            t("flash.ui.col_size"),
            t("flash.ui.col_status"),
        )

        bt = self.query_one("#build-table", DataTable)
        bt.add_columns(t("build.ui.col_task"), t("build.ui.col_cmds"))
        for p in BUILD_PRESETS:
            bt.add_row(p.name, p.desc, key=p.key)

        self._refresh_dat_table()
        self._update_cfg_summary()
        self._sync_service_target_buttons()
        self._poll_devices(force_probe=True)
        self.set_interval(2.0, self._device_timer)

    def on_unmount(self) -> None:
        with self._flash_state_lock:
            self._flash_cancel.set()
        self._svc_cancel.set()
        self._build_ctrl.cancel_sync()

    def action_quit(self) -> None:
        with self._flash_state_lock:
            if self._flash_critical.is_set():
                self._quit_pending.set()
                defer = True
            else:
                self._flash_cancel.set()
                self._svc_cancel.set()
                defer = False
        if defer:
            self.log_event(t("app.quit_deferred_log"))
            self._set_static("#flash-stage", t("app.quit_deferred_stage"))
            return
        self._build_ctrl.cancel()
        self.exit()

    @staticmethod
    def _find_hint_id(widget) -> str | None:
        cur = widget
        while cur is not None:
            wid = getattr(cur, "id", None)
            if wid and wid in HINT_IDS:
                return wid
            cur = getattr(cur, "parent", None)
        return None

    def _apply_hint(self, hint_id: str | None, source: str | None = None) -> None:
        self._active_hint_id = hint_id
        self._hint_source = source if hint_id else None
        bar = self.query_one("#hint-bar", Static)
        if not hint_id:
            bar.remove_class("visible")
            bar.update("")
            return
        title = t(f"hint.{hint_id}.title")
        body = t(f"hint.{hint_id}.body")
        bar.update(Text.assemble((f"{title}: ", "bold #22d3ee"), body))
        bar.add_class("visible")

    def on_descendant_focus(self, event: DescendantFocus) -> None:
        hid = self._find_hint_id(event.widget)
        if hid:
            self._apply_hint(hid, "focus")
        elif self._hint_source == "focus":
            self._apply_hint(None)

    def on_descendant_blur(self, event: DescendantBlur) -> None:
        if self._hint_source == "focus" and self._find_hint_id(event.widget) == self._active_hint_id:
            self._apply_hint(None)

    def on_mouse_move(self, event: MouseMove) -> None:
        if any(getattr(s, "expanded", False) for s in self.query(Select)):
            return
        hid = self._find_hint_id(event.control)
        if hid:
            if hid != self._active_hint_id or self._hint_source != "hover":
                self._apply_hint(hid, "hover")
        elif self._hint_source == "hover":
            self._apply_hint(None)

    def on_leave(self, event: Leave) -> None:
        if self._hint_source == "hover":
            self._apply_hint(None)

    def on_key(self, event: Key) -> None:
        if (
            isinstance(self.focused, Input)
            or len(self.screen_stack) > 1
            or any(getattr(sel, "expanded", False) for sel in self.query(Select))
        ):
            return
        tab_map = {
            "1": "tab-flash",
            "2": "tab-adapter",
            "3": "tab-gamepad",
            "4": "tab-service",
            "5": "tab-build",
            "6": "tab-help",
        }
        if event.character in tab_map and not isinstance(self.focused, IntSlider):
            self.action_switch_tab(tab_map[event.character])
            event.stop()
        elif event.character == "q":
            self.action_quit()
            event.stop()

    def _begin_task(self) -> bool:
        if self._task_active.is_set():
            self.log_event(t("app.task_busy"))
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

    def _set_flash_cancel_enabled(self, enabled: bool) -> None:
        self.query_one("#btn-flash-cancel", Button).disabled = not enabled

    def _set_build_buttons(self, running: bool) -> None:
        self.query_one("#btn-build-run", Button).disabled = running
        self.query_one("#btn-build-stop", Button).disabled = not running

    def _write_build_line(self, line: str) -> None:
        self.query_one("#build-log", RichLog).write(Text.from_ansi(line))

    def action_switch_tab(self, tab_id: str) -> None:
        tabs = self.query_one("#main-tabs", TabbedContent)
        if self.focused is not None and tabs in self.focused.ancestors:
            self.set_focus(None)
        tabs.active = tab_id

    def action_toggle_log(self) -> None:
        self.query_one("#event-log", RichLog).toggle_class("hidden")

    def action_refresh_all(self) -> None:
        self._refresh_dat_table()
        self._poll_devices(force_probe=True)
        self.log_event(t("app.refreshed"))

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
            now = time.monotonic()
            retry_due = (not self._last_probe_ok) and (now >= self._next_retry_mono)
            if not force_probe and sig == self._last_dev_sig and not retry_due:
                return
            detailed = list_device_summaries(probe=True)
            all_ok = all(d.probe_ok for d in detailed)
            self._last_dev_sig = sig
            self._last_probe_ok = all_ok
            self._next_retry_mono = 0.0 if all_ok else (time.monotonic() + self.PROBE_RETRY_DELAY)
            if self.is_running:
                self.call_from_thread(self._render_dev_bar, detailed)
        except Exception as exc:
            self._last_probe_ok = False
            self._next_retry_mono = time.monotonic() + self.PROBE_RETRY_DELAY
            if self.is_running:
                self.call_from_thread(self._set_device_subtitle, t("app.hid_error", err=exc))

    def _set_device_subtitle(self, text: str) -> None:
        self.sub_title = t("app.subtitle", text=text)

    def _render_dev_bar(self, devs: list[DeviceSummary]) -> None:
        if not devs:
            self._set_device_subtitle(t("app.dev_none"))
            return
        parts = []
        for d in devs:
            icon = "🎮" if d.pid in (0x2065, 0x2066) else "📡"
            tag = "BOOT" if d.role == "boot" else "RUN"
            label = d.detail or d.product or d.id_str
            parts.append(f"{icon} [{tag}] {d.vid:04X}:{d.pid:04X} ({label})")
        self._set_device_subtitle(" | ".join(parts))

    @staticmethod
    def _target_cell(img: DatImageInfo) -> Text:
        if not img.valid:
            return Text("⛔ ERR", style="bold red")
        if img.target == "GP":
            return Text("🎮 GP", style="bold cyan")
        if img.target == "AD":
            return Text("📡 AD", style="bold green")
        return Text(f"❓ {img.target}", style="bold yellow")

    @work(thread=True, exclusive=True, group="scan_dat")
    def _refresh_dat_table(self) -> None:
        try:
            images = scan_dat_files(self._work_dir)
        except Exception as exc:
            if self.is_running:
                self.call_from_thread(self._apply_dat_scan_error, str(exc))
            return
        if self.is_running:
            self.call_from_thread(self._apply_dat_images, images)

    def _apply_dat_scan_error(self, err: str) -> None:
        self._dat_images = []
        self._selected_dat = None
        self.query_one("#dat-table", DataTable).clear()
        self._set_static("#flash-info", t("flash.ui.scan_error", err=err))
        self.log_event(t("flash.ui.scan_error_log", err=err))

    def _apply_dat_images(self, images: list[DatImageInfo]) -> None:
        prev_path = self._selected_dat.path if self._selected_dat is not None else None
        self._dat_images = images
        dt = self.query_one("#dat-table", DataTable)
        dt.clear()
        keep_idx = 0
        for idx, img in enumerate(self._dat_images):
            if prev_path is not None and img.path == prev_path:
                keep_idx = idx
            ver = f"v{img.version / 100:.2f} r{img.rev}" if img.valid else "-"
            sz = f"{img.size} B ({img.sectors}s)" if img.valid else f"{img.size} B"
            st = Text("OK", style="green") if img.valid else Text(f"ERR: {img.error[:36]}", style="red")
            dt.add_row(self._target_cell(img), img.rel_path, ver, sz, st, key=str(idx))
        if self._dat_images:
            dt.move_cursor(row=keep_idx)
            self._select_dat_index(keep_idx)
        else:
            self._selected_dat = None
            self._set_static("#flash-info", t("flash.ui.none_found"))

    def _select_dat_index(self, idx: int) -> None:
        if 0 <= idx < len(self._dat_images):
            img = self._dat_images[idx]
            self._selected_dat = img
            if img.valid:
                icon = (
                    t("flash.ui.kind_gp")
                    if img.target == "GP"
                    else (t("flash.ui.kind_ad") if img.target == "AD" else img.target)
                )
                txt = t(
                    "flash.ui.info_valid",
                    icon=icon,
                    rel_path=img.rel_path,
                    pid=img.pid,
                    size=img.size,
                    sectors=img.sectors,
                    cs1=img.cs1,
                    cs2=img.cs2,
                )
            else:
                txt = t("flash.ui.info_broken", rel_path=img.rel_path, error=img.error)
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
        with self._flash_state_lock:
            if self._flash_critical.is_set():
                blocked = True
            else:
                self._flash_cancel.set()
                blocked = False
        if blocked:
            self.log_event(t("flash.ui.cancel_blocked"))
            return
        self.log_event(t("flash.ui.cancel_requested"))

    def _confirm_and_flash(self) -> None:
        if self._task_active.is_set():
            self.log_event(t("app.task_busy"))
            return
        img = self._selected_dat
        if img is None:
            self.log_event(t("flash.ui.select_first"))
            return
        if not img.valid:
            self.log_event(t("flash.ui.invalid_image", error=img.error))
            return
        try:
            plan = build_flash_plan(img.path, expected_sha256=img.sha256 or None)
        except Exception as exc:
            self.log_event(t("flash.ui.file_changed", err=exc))
            self._refresh_dat_table()
            return

        auto_boot = self.query_one("#chk-autoboot", Checkbox).value
        force = self.query_one("#chk-force", Checkbox).value
        verify = self.query_one("#chk-verify", Checkbox).value
        backup_dir = (self._work_dir / "backups") if self.query_one("#chk-backup", Checkbox).value else None
        icon = (
            t("flash.ui.kind_gp")
            if img.target == "GP"
            else (t("flash.ui.kind_ad") if img.target == "AD" else img.target)
        )
        chk0 = plan.section_checks[0]

        body = t(
            "flash.ui.confirm_body",
            rel_path=img.rel_path,
            icon=icon,
            pid=plan.target_pid,
            sectors=plan.sectors,
            total_bytes=plan.total_bytes,
            cs1=chk0["cs1"],
            cs2=chk0["cs2"],
            sha256=plan.sha256[:16],
            auto_boot=auto_boot,
            force=force,
            verify=verify,
            backup=backup_dir is not None,
        )

        def after_modal(ok: bool | None) -> None:
            if ok and self._begin_task():
                with self._flash_state_lock:
                    self._flash_cancel.clear()
                    self._flash_critical.clear()
                    self._quit_pending.clear()
                self._set_flash_buttons(True)
                self._set_progress("#flash-progress", "#flash-stage", 100, 0, t("flash.ui.preparing"))
                self._run_flash(plan, auto_boot, force, verify, backup_dir)

        self.push_screen(
            ConfirmModal(t("flash.ui.confirm_title"), body, t("flash.ui.confirm_btn")),
            after_modal,
        )

    def _finish_flash_ui(self) -> None:
        self._set_flash_buttons(False)
        with self._flash_state_lock:
            pending_quit = self._quit_pending.is_set()
            self._quit_pending.clear()
        self._end_task(refresh_devs=not pending_quit)
        if pending_quit:
            self.exit()

    @work(thread=True)
    def _run_flash(
        self,
        plan: FlashPlan,
        auto_boot: bool,
        force: bool,
        verify: bool,
        backup_dir: Path | None,
    ) -> None:
        def on_status(msg: str) -> None:
            if not self.is_running:
                return
            try:
                self.call_from_thread(self._set_static, "#flash-stage", msg)
                self.call_from_thread(self.log_event, f"[FLASH] {msg}")
            except Exception:
                pass

        def on_progress(done: int, total: int, stage: str) -> None:
            if not self.is_running:
                return
            try:
                self.call_from_thread(
                    self._set_progress,
                    "#flash-progress",
                    "#flash-stage",
                    total,
                    done,
                    f"{stage} ({done}/{total} B)",
                )
            except Exception:
                pass

        def on_phase(ph: str) -> None:
            if ph == "flashing":
                with self._flash_state_lock:
                    if self._flash_cancel.is_set():
                        return
                    self._flash_critical.set()
                if self.is_running:
                    try:
                        self.call_from_thread(self._set_flash_cancel_enabled, False)
                    except Exception:
                        pass
            elif ph == "done":
                with self._flash_state_lock:
                    self._flash_critical.clear()

        try:
            stats = smart_flash(
                plan,
                auto_boot=auto_boot,
                force_erase=force,
                verify=verify,
                backup_dir=backup_dir,
                cancel_event=self._flash_cancel,
                on_status=on_status,
                on_progress=on_progress,
                on_phase=on_phase,
            )
            fin_note = "" if stats.get("finish_status") == REBOOT_CONFIRMED else t("flash.ui.no_ack")
            msg = t(
                "flash.ui.done",
                total_bytes=stats["total_bytes"],
                written=stats["written_sectors"],
                skipped=stats["skipped_sectors"],
                fin_note=fin_note,
            )
            if self.is_running:
                try:
                    self.call_from_thread(self._set_static, "#flash-stage", msg)
                    self.call_from_thread(self.log_event, f"[OK] {msg}")
                    if stats.get("backup_path") and not self._quit_pending.is_set():
                        self.call_from_thread(self._refresh_dat_table)
                except Exception:
                    pass
        except Exception as exc:
            if self.is_running:
                try:
                    self.call_from_thread(self._set_static, "#flash-stage", t("app.error", err=exc))
                    self.call_from_thread(self.log_event, t("flash.ui.log_fail", err=exc))
                except Exception:
                    pass
        finally:
            with self._flash_state_lock:
                self._flash_critical.clear()
            if self.is_running:
                try:
                    self.call_from_thread(self._finish_flash_ui)
                except Exception:
                    self._task_active.clear()
            else:
                self._task_active.clear()

    @on(Select.Changed, "#ad-mode-sel")
    def _on_ad_mode_changed(self, event: Select.Changed) -> None:
        cb = self.query_one("#ad-share-star", Checkbox)
        is_0b22 = event.value == AD_MODE_HID0B22
        with cb.prevent(Checkbox.Changed):
            cb.disabled = not is_0b22
            cb.value = self._ad_share_star if is_0b22 else False

    @on(Checkbox.Changed, "#ad-share-star")
    def _on_ad_share_star_changed(self, event: Checkbox.Changed) -> None:
        if self.query_one("#ad-mode-sel", Select).value == AD_MODE_HID0B22:
            self._ad_share_star = bool(event.value)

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
        share_star = 1 if self._ad_share_star else 0
        if self._ad_form_stale:
            body = t("ad.ui.stale_body", mode=AD_MODE_NAMES.get(mode, mode), hz=hz)

            def after_modal(ok: bool | None) -> None:
                if ok and self._begin_task():
                    self._adapter_write_worker(mode, hz, share_star, reboot)

            self.push_screen(
                ConfirmModal(t("ad.ui.stale_title"), body, t("ad.ui.stale_btn")),
                after_modal,
            )
            return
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
            ConfirmModal(t("ad.ui.reset_title"), t("ad.ui.reset_body")),
            after_modal,
        )

    def _apply_adapter_ui(self, saved_mode: int, hz: int, flags: int, status_text: str) -> None:
        self._ad_share_star = bool(flags & 1)
        self._ad_form_stale = False
        mode_sel = self.query_one("#ad-mode-sel", Select)
        rate_sel = self.query_one("#ad-rate-sel", Select)
        cb = self.query_one("#ad-share-star", Checkbox)
        with mode_sel.prevent(Select.Changed), rate_sel.prevent(Select.Changed), cb.prevent(Checkbox.Changed):
            mode_sel.value = saved_mode
            rate_sel.value = hz
            is_0b22 = saved_mode == AD_MODE_HID0B22
            cb.disabled = not is_0b22
            cb.value = self._ad_share_star if is_0b22 else False
        self._set_static("#ad-status", status_text)
        self.log_event(t("ad.ui.log_ok", text=status_text))

    def _apply_adapter_write_ok(self, msg: str) -> None:
        self._ad_form_stale = False
        self._set_static("#ad-status", msg)
        self.log_event(f"[OK] {msg}")

    def _mark_adapter_stale(self, msg: str) -> None:
        self._ad_form_stale = True
        self._set_static("#ad-status", msg)
        self.log_event(f"[WARN] {msg}")

    @work(thread=True)
    def _adapter_read_worker(self) -> None:
        try:
            with HID_LOCK:
                tr, cli = open_client_for_target("adapter")
                try:
                    info = cli.get_info()
                    if not info.is_adapter_v2:
                        raise RuntimeError(t("ad.ui.err_not_v2_read", profile=info.profile_name))
                    saved_mode, flags = cli.read_adapter_config()
                finally:
                    tr.close()
            hz = GIP_RATE_HZ[(flags & AD_FLAG_GIP_RATE_MASK) >> AD_FLAG_GIP_RATE_SHIFT]
            dirty = t("ad.ui.dirty_reboot") if saved_mode != info.active_profile else ""
            st = t(
                "ad.ui.read_status",
                active=info.profile_name,
                saved=AD_MODE_NAMES.get(saved_mode),
                hz=hz,
                flags=flags,
                dirty=dirty,
            )
            self.call_from_thread(self._apply_adapter_ui, saved_mode, hz, flags, st)
        except Exception as exc:
            self.call_from_thread(self._set_static, "#ad-status", t("app.error", err=exc))
            self.call_from_thread(self.log_event, t("ad.ui.log_fail", err=exc))
        finally:
            self.call_from_thread(self._end_task, False)

    @work(thread=True)
    def _adapter_write_worker(self, mode: int, hz: int, share_star: int, reboot: bool) -> None:
        try:
            flags = (HZ_TO_GIP_RATE[hz] << AD_FLAG_GIP_RATE_SHIFT) | (1 if share_star else 0)
            reb_status = None
            with HID_LOCK:
                tr, cli = open_client_for_target("adapter")
                try:
                    info = cli.get_info()
                    if not info.is_adapter_v2:
                        raise RuntimeError(t("ad.ui.err_not_v2"))
                    cli.set_adapter_mode(mode, flags)
                    if reboot:
                        reb_status = cli.reboot()
                finally:
                    tr.close()
            if reboot:
                reb_tail = t("ad.ui.reb_confirmed") if reb_status == REBOOT_CONFIRMED else t("ad.ui.reb_no_ack")
            else:
                reb_tail = t("ad.ui.reb_needed")
            msg = t(
                "ad.ui.saved_status",
                mode=AD_MODE_NAMES[mode],
                hz=hz,
                flags=flags,
                reb_tail=reb_tail,
            )
            self.call_from_thread(self._apply_adapter_write_ok, msg)
        except Exception as exc:
            self.call_from_thread(self._set_static, "#ad-status", t("app.error", err=exc))
            self.call_from_thread(self.log_event, t("ad.ui.log_fail", err=exc))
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
                        raise RuntimeError(t("ad.ui.err_not_v2_op", action=action, profile=info.profile_name))
                    if action == "reset":
                        cli.reset_config()
                        try:
                            saved_mode, flags = cli.read_adapter_config()
                        except Exception as read_exc:
                            self.call_from_thread(
                                self._mark_adapter_stale,
                                t("ad.ui.reset_stale", err=read_exc),
                            )
                            return
                        hz = GIP_RATE_HZ[(flags & AD_FLAG_GIP_RATE_MASK) >> AD_FLAG_GIP_RATE_SHIFT]
                        dirty = t("ad.ui.dirty_reboot") if saved_mode != info.active_profile else ""
                        st = t(
                            "ad.ui.reset_status",
                            active=info.profile_name,
                            saved=AD_MODE_NAMES.get(saved_mode),
                            hz=hz,
                            flags=flags,
                            dirty=dirty,
                        )
                        self.call_from_thread(self._apply_adapter_ui, saved_mode, hz, flags, st)
                        return
                    reb_status = cli.reboot()
                    msg = (
                        t("ad.ui.reboot_confirmed")
                        if reb_status == REBOOT_CONFIRMED
                        else t("ad.ui.reboot_no_ack")
                    )
                finally:
                    tr.close()
            self.call_from_thread(self._set_static, "#ad-status", msg)
            self.call_from_thread(self.log_event, f"[OK] {msg}")
        except Exception as exc:
            self.call_from_thread(self.log_event, t("ad.ui.log_cmd_fail", action=action, err=exc))
        finally:
            self.call_from_thread(self._end_task, True)

    def _set_paddle_select_mask(self, slot_idx: int, mask: int) -> None:
        sel = self.query_one(f"#gp-p{slot_idx}", Select)
        opts = list(PADDLE_BASE_OPTIONS)
        if mask not in PADDLE_BUTTON_BITS.values():
            opts.append((t("gp.ui.combo_opt", mask=mask), mask))
        with sel.prevent(Select.Changed):
            sel.set_options(opts)
            sel.value = mask

    def _write_cfg_widgets(self, cfg: ConfigV1) -> None:
        prof = self.query_one("#gp-profile-sel", Select)
        rmode = self.query_one("#gp-rmode-sel", Select)
        lmode = self.query_one("#gp-lmode-sel", Select)
        c_ly = self.query_one("#gp-flag-ly", Checkbox)
        c_ry = self.query_one("#gp-flag-ry", Checkbox)
        c_star = self.query_one("#gp-flag-star", Checkbox)
        c_mac = self.query_one("#gp-flag-mac", Checkbox)
        with (
            prof.prevent(Select.Changed),
            rmode.prevent(Select.Changed),
            lmode.prevent(Select.Changed),
            c_ly.prevent(Checkbox.Changed),
            c_ry.prevent(Checkbox.Changed),
            c_star.prevent(Checkbox.Changed),
            c_mac.prevent(Checkbox.Changed),
        ):
            prof.value = cfg.ble_profile
            rmode.value = cfg.rumble_mode
            lmode.value = cfg.led_mode
            c_ly.value = bool(cfg.flags & FLAG_INV_LY)
            c_ry.value = bool(cfg.flags & FLAG_INV_RY)
            c_star.value = bool(cfg.flags & FLAG_SHARE_STAR)
            c_mac.value = bool(cfg.flags & FLAG_SAME_BDADDR)
        for i in range(4):
            self.query_one(f"#gp-g{i}", IntSlider).value = cfg.rumble_gain[i]
            self.query_one(f"#gp-d{i}", IntSlider).value = cfg.deadzone[i]
            self._set_paddle_select_mask(i, cfg.paddles[i])

    def _apply_cfg_to_ui(
        self,
        cfg: ConfigV1,
        status_text: str,
        active_profile: int | None = None,
        source_target: str | None = None,
        source_dev_id: str = "",
    ) -> None:
        self._write_cfg_widgets(cfg)
        if source_target is not None:
            self._gp_source_target = source_target
            if source_target in ("gp_usb", "gp_24g"):
                self._gp_drafts[source_target] = cfg
                self._gp_draft_sources[source_target] = source_target
        if active_profile is not None and source_target in ("gp_usb", "gp_24g"):
            same_mac = bool(cfg.flags & FLAG_SAME_BDADDR)
            self._gp_target_sync[source_target] = GpTargetSync(
                dev_id=source_dev_id,
                active_profile=active_profile,
                boot_same_bdaddr=same_mac,
                saved_same_bdaddr=same_mac,
                synced=True,
            )
        self._set_static("#gp-status", status_text)
        self._update_cfg_summary()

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
        gains = tuple(self.query_one(f"#gp-g{i}", IntSlider).value for i in range(4))
        dz = tuple(self.query_one(f"#gp-d{i}", IntSlider).value for i in range(4))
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

    def _update_cfg_summary(self) -> None:
        try:
            cfg = self._read_cfg_from_ui()
        except Exception:
            return
        target = str(self.query_one("#gp-target-sel", Select).value)
        meta = self.query_one("#gp-live-meta", Static)

        if self._gp_source_target is not None and self._gp_source_target != target:
            src_lbl = _gp_target_label(self._gp_source_target)
            tgt_lbl = _gp_target_label(target)
            meta.set_class(True, "reboot")
            meta.update(t("gp.ui.meta_unsynced", src=src_lbl, tgt=tgt_lbl))
            return

        sync = self._gp_target_sync.get(target)
        if sync is not None and sync.synced and sync.active_profile is None:
            meta.set_class(True, "reboot")
            meta.update(t("gp.ui.meta_unconfirmed"))
            return

        if sync is not None and sync.synced:
            cur_mac = bool(cfg.flags & FLAG_SAME_BDADDR)
            mac_changed = (
                (sync.boot_same_bdaddr is not None and cur_mac != sync.boot_same_bdaddr)
                or (sync.saved_same_bdaddr is not None and sync.boot_same_bdaddr is not None and sync.saved_same_bdaddr != sync.boot_same_bdaddr)
            )
            needs_reboot = (cfg.ble_profile != sync.active_profile) or mac_changed
        else:
            needs_reboot = (cfg.ble_profile != PROFILE_0B22) or bool(cfg.flags & FLAG_SAME_BDADDR)

        meta.set_class(needs_reboot, "reboot")
        meta.update(t("gp.ui.meta_needs_reboot") if needs_reboot else t("gp.ui.meta_live"))

    @on(Select.Changed, "#gp-target-sel")
    def _on_gp_target_changed(self, event: Select.Changed) -> None:
        new_target = str(event.value)
        if new_target == self._gp_current_target:
            return
        try:
            self._gp_drafts[self._gp_current_target] = self._read_cfg_from_ui()
            self._gp_draft_sources[self._gp_current_target] = self._gp_source_target
        except Exception:
            pass
        self._gp_current_target = new_target
        if new_target in self._gp_drafts:
            self._write_cfg_widgets(self._gp_drafts[new_target])
            self._gp_source_target = self._gp_draft_sources.get(new_target)
        self._update_cfg_summary()

    @on(IntSlider.Changed)
    def _on_slider_changed(self) -> None:
        self._update_cfg_summary()

    @on(Checkbox.Changed, "#gp-flag-ly, #gp-flag-ry, #gp-flag-star, #gp-flag-mac")
    def _on_gp_flag_changed(self) -> None:
        self._update_cfg_summary()

    @on(Select.Changed, "#gp-profile-sel, #gp-rmode-sel, #gp-lmode-sel, #gp-p0, #gp-p1, #gp-p2, #gp-p3")
    def _on_gp_select_changed(self) -> None:
        self._update_cfg_summary()

    def _apply_gain_preset(self, vals: tuple[int, int, int, int]) -> None:
        for i, v in enumerate(vals):
            self.query_one(f"#gp-g{i}", IntSlider).value = v
        self._update_cfg_summary()

    @on(Button.Pressed, "#btn-gain-100")
    def _on_gain_100(self) -> None:
        self._apply_gain_preset((100, 100, 100, 100))

    @on(Button.Pressed, "#btn-gain-soft")
    def _on_gain_soft(self) -> None:
        self._apply_gain_preset((100, 100, 40, 40))

    @on(Button.Pressed, "#btn-gain-grips")
    def _on_gain_grips(self) -> None:
        self._apply_gain_preset((100, 100, 0, 0))

    @on(Button.Pressed, "#btn-gain-60")
    def _on_gain_60(self) -> None:
        self._apply_gain_preset((60, 60, 60, 60))

    def _open_combo_for_slot(self, slot_idx: int) -> None:
        p_labels = ("P2", "P4", "P3", "P1")
        cur_mask = int(self.query_one(f"#gp-p{slot_idx}", Select).value)

        def after_combo(new_mask: int | None) -> None:
            if new_mask is not None:
                self._set_paddle_select_mask(slot_idx, new_mask)
                self._update_cfg_summary()

        self.push_screen(ComboModal(PADDLE_SLOTS[slot_idx], p_labels[slot_idx], cur_mask), after_combo)

    @on(Button.Pressed, "#btn-combo-0")
    def _on_combo_0(self) -> None:
        self._open_combo_for_slot(0)

    @on(Button.Pressed, "#btn-combo-1")
    def _on_combo_1(self) -> None:
        self._open_combo_for_slot(1)

    @on(Button.Pressed, "#btn-combo-2")
    def _on_combo_2(self) -> None:
        self._open_combo_for_slot(2)

    @on(Button.Pressed, "#btn-combo-3")
    def _on_combo_3(self) -> None:
        self._open_combo_for_slot(3)

    @on(Button.Pressed, "#btn-gp-preview")
    def _on_gp_preview(self) -> None:
        try:
            self.push_screen(ConfigPreviewModal(self._read_cfg_from_ui()))
        except Exception as exc:
            self.log_event(t("gp.ui.log_preview_fail", err=exc))

    @on(Button.Pressed, "#btn-gp-defaults")
    def _on_gp_defaults(self) -> None:
        self._apply_cfg_to_ui(
            ConfigV1(),
            t("gp.ui.status_defaults"),
            source_target="defaults",
        )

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
            self.log_event(t("gp.ui.log_validate_fail", err=exc))
            return
        target = str(self.query_one("#gp-target-sel", Select).value)
        if self._gp_source_target != target:
            src_lbl = _gp_target_label(self._gp_source_target)
            tgt_lbl = _gp_target_label(target)
            body = t("gp.ui.xfer_body", src=src_lbl, tgt=tgt_lbl)

            def after_modal(ok: bool | None) -> None:
                if ok and self._begin_task():
                    self._gp_write_worker(target, cfg, reboot)

            self.push_screen(
                ConfirmModal(t("gp.ui.xfer_title"), body, t("gp.ui.xfer_btn")),
                after_modal,
            )
            return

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
            ConfirmModal(t("gp.ui.reset_title"), t("gp.ui.reset_body")),
            after_modal,
        )

    @on(Button.Pressed, "#btn-gp-export")
    def _on_gp_export(self) -> None:
        try:
            cfg = self._read_cfg_from_ui()
            p = Path(self.query_one("#gp-json-path", Input).value.strip() or "cfg.json")
            if not p.is_absolute():
                p = self._work_dir / p
            p.parent.mkdir(parents=True, exist_ok=True)
            cfg.save_json(p)
            self.log_event(t("gp.ui.log_exported", path=p))
        except Exception as exc:
            self.log_event(t("gp.ui.log_export_fail", err=exc))

    @on(Button.Pressed, "#btn-gp-import")
    def _on_gp_import(self) -> None:
        try:
            p = Path(self.query_one("#gp-json-path", Input).value.strip() or "cfg.json")
            if not p.is_absolute():
                p = self._work_dir / p
            cfg = ConfigV1.load_json(p)
            self._apply_cfg_to_ui(cfg, t("gp.ui.status_imported", name=p.name), source_target="import")
            self.log_event(t("gp.ui.log_imported", path=p))
        except Exception as exc:
            self.log_event(t("gp.ui.log_import_fail", err=exc))

    def _poll_gp_post_reboot(self, target: str) -> tuple[int | None, ConfigV1 | None, str]:
        for attempt in range(self.REBOOT_POLL_ATTEMPTS):
            if attempt > 0 and self.REBOOT_POLL_DELAY > 0:
                time.sleep(self.REBOOT_POLL_DELAY)
            if not self.is_running:
                return None, None, ""
            try:
                with HID_LOCK:
                    tr, cli = open_client_for_target(target)
                    try:
                        info = cli.get_info()
                        if info.is_dumper or info.is_adapter_v2:
                            return None, None, ""
                        polled_cfg = cli.read_config()
                        return info.active_profile, polled_cfg, getattr(tr, "device_id", "")
                    finally:
                        tr.close()
            except Exception:
                continue
        return None, None, ""

    def _apply_gp_post_write(
        self,
        target: str,
        cfg: ConfigV1,
        dev_id: str,
        reboot: bool,
        active_profile: int | None,
        prev_same_bdaddr: bool | None,
        polled_cfg: ConfigV1 | None,
        status_msg: str,
    ) -> None:
        saved_mac = bool(cfg.flags & FLAG_SAME_BDADDR)
        if reboot:
            if active_profile is not None:
                boot_mac = bool(polled_cfg.flags & FLAG_SAME_BDADDR) if polled_cfg is not None else saved_mac
                self._gp_target_sync[target] = GpTargetSync(
                    dev_id=dev_id,
                    active_profile=active_profile,
                    boot_same_bdaddr=boot_mac,
                    saved_same_bdaddr=boot_mac,
                    synced=True,
                )
            else:
                self._gp_target_sync[target] = GpTargetSync(
                    dev_id=dev_id,
                    active_profile=None,
                    boot_same_bdaddr=None,
                    saved_same_bdaddr=saved_mac,
                    synced=True,
                )
        else:
            existing = self._gp_target_sync.get(target)
            boot_mac = (
                existing.boot_same_bdaddr
                if (existing is not None and existing.synced and existing.boot_same_bdaddr is not None)
                else prev_same_bdaddr
            )
            self._gp_target_sync[target] = GpTargetSync(
                dev_id=dev_id,
                active_profile=active_profile,
                boot_same_bdaddr=boot_mac,
                saved_same_bdaddr=saved_mac,
                synced=True,
            )

        self._gp_drafts[target] = cfg
        self._gp_draft_sources[target] = target
        if self._gp_current_target == target:
            self._gp_source_target = target
        self._set_static("#gp-status", status_msg)
        self._update_cfg_summary()
        self.log_event(f"[OK] {status_msg}")

    def _apply_gp_post_reboot(
        self,
        target: str,
        new_active_profile: int | None,
        polled_cfg: ConfigV1 | None,
        dev_id: str,
        msg: str,
    ) -> None:
        prev = self._gp_target_sync.get(target)
        if new_active_profile is not None:
            boot_mac = (
                bool(polled_cfg.flags & FLAG_SAME_BDADDR)
                if polled_cfg is not None
                else (prev.saved_same_bdaddr if prev is not None else None)
            )
            self._gp_target_sync[target] = GpTargetSync(
                dev_id=dev_id,
                active_profile=new_active_profile,
                boot_same_bdaddr=boot_mac,
                saved_same_bdaddr=boot_mac,
                synced=True,
            )
        else:
            self._gp_target_sync[target] = GpTargetSync(
                dev_id=dev_id,
                active_profile=None,
                boot_same_bdaddr=None,
                saved_same_bdaddr=prev.saved_same_bdaddr if prev is not None else None,
                synced=True,
            )
        self._set_static("#gp-status", msg)
        self._update_cfg_summary()
        self.log_event(f"[OK] {msg}")

    @work(thread=True)
    def _gp_read_worker(self, target: str) -> None:
        try:
            with HID_LOCK:
                tr, cli = open_client_for_target(target)
                try:
                    dev_id = getattr(tr, "device_id", "")
                    info = cli.get_info()
                    if info.is_dumper or info.is_adapter_v2:
                        raise RuntimeError(t("gp.ui.err_need_multiv2", profile=info.profile_name))
                    cfg = cli.read_config()
                finally:
                    tr.close()
            st = t("gp.ui.read_status", ver=info.version, profile=info.profile_name, target=target)
            self.call_from_thread(self._apply_cfg_to_ui, cfg, st, info.active_profile, target, dev_id)
            self.call_from_thread(self.log_event, f"[OK] {st}")
        except Exception as exc:
            self.call_from_thread(self._set_static, "#gp-status", t("app.error", err=exc))
            self.call_from_thread(self.log_event, t("gp.ui.log_read_fail", err=exc))
        finally:
            self.call_from_thread(self._end_task, False)

    @work(thread=True)
    def _gp_write_worker(self, target: str, cfg: ConfigV1, reboot: bool) -> None:
        try:
            reb_status = None
            prev_same_bdaddr: bool | None = None
            with HID_LOCK:
                tr, cli = open_client_for_target(target)
                try:
                    dev_id = getattr(tr, "device_id", "")
                    info = cli.get_info()
                    if info.is_dumper or info.is_adapter_v2:
                        raise RuntimeError(t("gp.ui.err_need_multiv2_write", profile=info.profile_name))
                    active_before = info.active_profile
                    if not reboot:
                        try:
                            prev_cfg = cli.read_config()
                            prev_same_bdaddr = bool(prev_cfg.flags & FLAG_SAME_BDADDR)
                        except Exception:
                            prev_same_bdaddr = None
                    cli.write_config(cfg)
                    if reboot:
                        reb_status = cli.reboot()
                finally:
                    tr.close()

            polled_cfg: ConfigV1 | None = None
            new_active: int | None = active_before
            if reboot:
                polled_prof, polled_cfg, polled_dev = self._poll_gp_post_reboot(target)
                new_active = polled_prof
                if polled_dev:
                    dev_id = polled_dev
                ack_note = "" if reb_status == REBOOT_CONFIRMED else t("gp.ui.ack_lost")
                if new_active is not None:
                    msg = t(
                        "gp.ui.wrote_reboot_ok",
                        ack_note=ack_note,
                        profile=PROFILE_NAMES.get(new_active, new_active),
                    )
                else:
                    msg = t("gp.ui.wrote_reboot_unconf", ack_note=ack_note)
            else:
                msg = t("gp.ui.wrote_ok")
            self.call_from_thread(
                self._apply_gp_post_write,
                target,
                cfg,
                dev_id,
                reboot,
                new_active,
                prev_same_bdaddr,
                polled_cfg,
                msg,
            )
        except Exception as exc:
            self.call_from_thread(self._set_static, "#gp-status", t("app.error", err=exc))
            self.call_from_thread(self.log_event, t("gp.ui.log_write_fail", err=exc))
        finally:
            self.call_from_thread(self._end_task, reboot)

    @work(thread=True)
    def _gp_cmd_worker(self, target: str, action: str) -> None:
        try:
            with HID_LOCK:
                tr, cli = open_client_for_target(target)
                try:
                    dev_id = getattr(tr, "device_id", "")
                    info = cli.get_info()
                    if info.is_dumper or info.is_adapter_v2:
                        raise RuntimeError(t("gp.ui.err_need_multiv2_cmd", action=action, profile=info.profile_name))
                    if action == "reset":
                        cli.reset_config()
                        cfg = cli.read_config()
                        self.call_from_thread(
                            self._apply_cfg_to_ui,
                            cfg,
                            t("gp.ui.reset_status"),
                            info.active_profile,
                            target,
                            dev_id,
                        )
                        self.call_from_thread(self.log_event, t("gp.ui.reset_log"))
                        return
                    reb_status = cli.reboot()
                finally:
                    tr.close()

            polled_prof, polled_cfg, polled_dev = self._poll_gp_post_reboot(target)
            ack_note = t("gp.ui.reb_confirmed") if reb_status == REBOOT_CONFIRMED else t("gp.ui.reb_no_ack")
            if polled_prof is not None:
                msg = t(
                    "gp.ui.reb_status_prof",
                    ack_note=ack_note,
                    profile=PROFILE_NAMES.get(polled_prof, polled_prof),
                )
            else:
                msg = t("gp.ui.reb_status", ack_note=ack_note)
            self.call_from_thread(self._apply_gp_post_reboot, target, polled_prof, polled_cfg, polled_dev or dev_id, msg)
        except Exception as exc:
            self.call_from_thread(self.log_event, t("gp.ui.log_cmd_fail", action=action, err=exc))
        finally:
            self.call_from_thread(self._end_task, action == "reboot")

    def _set_svc_cancel_enabled(self, enabled: bool) -> None:
        self.query_one("#btn-svc-cancel", Button).disabled = not enabled

    def _sync_service_target_buttons(self) -> None:
        target = str(self.query_one("#svc-target-sel", Select).value)
        self.query_one("#btn-svc-mac", Button).disabled = (target == "adapter")
        self.query_one("#btn-svc-enter-boot", Button).disabled = (target == "gp_24g")

    @on(Select.Changed, "#svc-target-sel")
    def _on_svc_target_changed(self) -> None:
        self._sync_service_target_buttons()

    @on(Button.Pressed, "#btn-svc-cancel")
    def _on_svc_cancel(self) -> None:
        self._svc_cancel.set()
        self.log_event(t("svc.ui.cancel_log"))

    def _start_service_op(self, op: str) -> None:
        target = str(self.query_one("#svc-target-sel", Select).value)
        out_dir_raw = self.query_one("#svc-out-dir", Input).value.strip() or "backups"
        out_dir = Path(out_dir_raw) if Path(out_dir_raw).is_absolute() else (self._work_dir / out_dir_raw)
        if self._begin_task():
            self._svc_cancel.clear()
            if op == "dump_df":
                self._set_svc_cancel_enabled(True)
                self._set_progress("#svc-progress", "#svc-stage", 0x1000, 0, t("svc.ui.reading_df"))
            elif op == "dump_boot":
                self._set_svc_cancel_enabled(True)
                self._set_progress("#svc-progress", "#svc-stage", 0x6000, 0, t("svc.ui.reading_boot"))
            self._service_worker(target, op, out_dir)

    @on(Button.Pressed, "#btn-svc-ping")
    def _on_svc_ping(self) -> None:
        self._start_service_op("ping")

    @on(Button.Pressed, "#btn-svc-info")
    def _on_svc_info(self) -> None:
        self._start_service_op("info")

    @on(Button.Pressed, "#btn-svc-mac")
    def _on_svc_mac(self) -> None:
        self._start_service_op("mac")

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
            self.log_event(t("svc.ui.boot_blocked_24g"))
            return
        self.push_screen(
            ConfirmModal(t("svc.ui.boot_title"), t("svc.ui.boot_body", target=target)),
            lambda ok: self._start_service_op("enter_boot") if ok else None,
        )

    @work(thread=True)
    def _service_worker(self, target: str, op: str, out_dir: Path) -> None:
        def on_prog(done: int, total: int) -> None:
            if self.is_running:
                try:
                    self.call_from_thread(self._set_progress, "#svc-progress", "#svc-stage", total, done, f"{done}/{total} B")
                except Exception:
                    pass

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
                    elif op == "mac":
                        bd = cli.read_bd_addr()
                        mac_s = ":".join(f"{b:02X}" for b in reversed(bd))
                        msg = f"0x1F BD_ADDR: {mac_s}"
                    elif op == "dump_df":
                        data = cli.dump_dataflash(0x1000, on_progress=on_prog, cancel_event=self._svc_cancel)
                        out_dir.mkdir(parents=True, exist_ok=True)
                        dst = timestamped_dump_path(out_dir, "dataflash_ad" if target == "adapter" else "dataflash_gp")
                        dst.write_bytes(data)
                        msg = t("svc.ui.dump_saved", name=dst.name, size=len(data), sha=sha256_bytes(data)[:16])
                    elif op == "dump_boot":
                        data = cli.dump_bootloader(on_progress=on_prog, cancel_event=self._svc_cancel)
                        out_dir.mkdir(parents=True, exist_ok=True)
                        dst = timestamped_dump_path(out_dir, "bootloader_ad" if target == "adapter" else "bootloader_gp")
                        dst.write_bytes(data)
                        msg = t("svc.ui.dump_saved", name=dst.name, size=len(data), sha=sha256_bytes(data)[:16])
                    elif op == "reboot":
                        info = cli.get_info()
                        if info.is_dumper:
                            raise RuntimeError(t("svc.ui.err_dumper_reboot"))
                        reb_status = cli.reboot()
                        msg = (
                            t("svc.ui.reboot_confirmed")
                            if reb_status == REBOOT_CONFIRMED
                            else t("svc.ui.reboot_no_ack")
                        )
                    elif op == "enter_boot":
                        cli.enter_bootloader()
                        msg = t("svc.ui.boot_sent")
                    else:
                        msg = t("svc.ui.unknown_op", op=op)
                finally:
                    tr.close()
            if self.is_running:
                self.call_from_thread(self._set_static, "#svc-stage", msg)
                self.call_from_thread(self.log_event, f"[OK] {msg}")
        except InterruptedError:
            if self.is_running:
                self.call_from_thread(self._set_static, "#svc-stage", t("svc.ui.dump_cancelled"))
                self.call_from_thread(self.log_event, t("svc.ui.dump_cancelled_log"))
        except Exception as exc:
            if self.is_running:
                self.call_from_thread(self._set_static, "#svc-stage", t("app.error", err=exc))
                self.call_from_thread(self.log_event, t("svc.ui.log_fail", op=op, err=exc))
        finally:
            if self.is_running:
                try:
                    self.call_from_thread(self._set_svc_cancel_enabled, False)
                    self.call_from_thread(self._end_task, op in ("reboot", "enter_boot"))
                except Exception:
                    self._task_active.clear()
            else:
                self._task_active.clear()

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
        self.log_event(t("build.ui.log_start", key=key))
        self._run_build_worker(key)

    @work(thread=True)
    def _run_build_worker(self, key: str) -> None:
        def emit(line: str) -> None:
            if self.is_running:
                self.call_from_thread(self._write_build_line, line)

        try:
            ok = run_build_preset(key, on_line=emit, controller=self._build_ctrl)
            if self.is_running:
                if ok:
                    self.call_from_thread(self._refresh_dat_table)
                    self.call_from_thread(self.log_event, t("build.ui.log_ok", key=key))
                else:
                    self.call_from_thread(self.log_event, t("build.ui.log_fail", key=key))
        except Exception as exc:
            if self.is_running:
                emit(f"[ERROR] {exc}")
                self.call_from_thread(self.log_event, t("build.ui.log_err", key=key, err=exc))
        finally:
            if self.is_running:
                self.call_from_thread(self._set_build_buttons, False)
                self.call_from_thread(self._end_task, False)
            else:
                self._task_active.clear()


def main() -> None:
    parser = argparse.ArgumentParser(description="8bitdont TUI — 8BitDo Ultimate 3C+ flasher & configurator")
    parser.add_argument("--lang", choices=SUPPORTED_LANGS, help="UI language (default: en or EIGHTBITDONT_LANG)")
    parser.add_argument("--work-dir", type=Path, help="Working directory for firmware/ and backups/")
    args = parser.parse_args()
    if args.lang:
        set_lang(args.lang)
    EightBitDontApp(work_dir=args.work_dir).run()


if __name__ == "__main__":
    main()
