import argparse
import ctypes
import ctypes.wintypes as wt
import time


class XINPUT_GAMEPAD(ctypes.Structure):
    _fields_ = [
        ("wButtons", ctypes.c_ushort),
        ("bLeftTrigger", ctypes.c_ubyte),
        ("bRightTrigger", ctypes.c_ubyte),
        ("sThumbLX", ctypes.c_short),
        ("sThumbLY", ctypes.c_short),
        ("sThumbRX", ctypes.c_short),
        ("sThumbRY", ctypes.c_short),
    ]


class XINPUT_STATE(ctypes.Structure):
    _fields_ = [("dwPacketNumber", ctypes.c_ulong), ("Gamepad", XINPUT_GAMEPAD)]


class XINPUT_VIBRATION(ctypes.Structure):
    _fields_ = [("wLeftMotorSpeed", ctypes.c_ushort), ("wRightMotorSpeed", ctypes.c_ushort)]


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wt.DWORD),
        ("Data2", wt.WORD),
        ("Data3", wt.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class GamepadVibration(ctypes.Structure):
    _fields_ = [
        ("LeftMotor", ctypes.c_double),
        ("RightMotor", ctypes.c_double),
        ("LeftTrigger", ctypes.c_double),
        ("RightTrigger", ctypes.c_double),
    ]


def make_guid(d1, d2, d3, d4_bytes):
    return GUID(d1, d2, d3, (ctypes.c_ubyte * 8)(*d4_bytes))


IID_IGamepadStatics = make_guid(0x8BBCE529, 0xD49C, 0x39E9, [0x95, 0x60, 0xE4, 0x7D, 0xDE, 0x96, 0xB7, 0xC8])

user32 = ctypes.WinDLL("user32.dll")
user32.CreateWindowExW.argtypes = [
    wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID,
]
user32.CreateWindowExW.restype = wt.HWND
user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
user32.ShowWindow.restype = wt.BOOL
user32.SetForegroundWindow.argtypes = [wt.HWND]
user32.SetForegroundWindow.restype = wt.BOOL
user32.GetForegroundWindow.argtypes = []
user32.GetForegroundWindow.restype = wt.HWND
user32.SetWindowTextW.argtypes = [wt.HWND, wt.LPCWSTR]
user32.SetWindowTextW.restype = wt.BOOL
user32.DestroyWindow.argtypes = [wt.HWND]
user32.DestroyWindow.restype = wt.BOOL
user32.PeekMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT, wt.UINT]
user32.PeekMessageW.restype = wt.BOOL
user32.TranslateMessage.argtypes = [ctypes.POINTER(wt.MSG)]
user32.TranslateMessage.restype = wt.BOOL
user32.DispatchMessageW.argtypes = [ctypes.POINTER(wt.MSG)]
user32.DispatchMessageW.restype = ctypes.c_ssize_t

combase = ctypes.WinDLL("combase.dll")
combase.RoInitialize.argtypes = [ctypes.c_int]
combase.RoInitialize.restype = ctypes.c_long
combase.WindowsCreateString.argtypes = [wt.LPCWSTR, wt.UINT, ctypes.POINTER(ctypes.c_void_p)]
combase.WindowsCreateString.restype = ctypes.c_long
combase.WindowsDeleteString.argtypes = [ctypes.c_void_p]
combase.WindowsDeleteString.restype = ctypes.c_long
combase.RoGetActivationFactory.argtypes = [
    ctypes.c_void_p,
    ctypes.POINTER(GUID),
    ctypes.POINTER(ctypes.c_void_p),
]
combase.RoGetActivationFactory.restype = ctypes.c_long


class FocusWindow:
    def __init__(self, title="8bitdont WGI Test (keep focused)"):
        self.hwnd = user32.CreateWindowExW(
            0, "STATIC", title, 0x10C80000, 120, 120, 360, 72, None, None, None, None
        )
        if not self.hwnd:
            raise OSError("CreateWindowExW failed")
        user32.ShowWindow(self.hwnd, 5)
        user32.SetForegroundWindow(self.hwnd)
        self.pump()

    def set_title(self, title):
        if self.hwnd:
            user32.SetWindowTextW(self.hwnd, title)

    def is_foreground(self):
        return bool(self.hwnd and user32.GetForegroundWindow() == self.hwnd)

    def pump(self):
        msg = wt.MSG()
        while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    def close(self):
        if self.hwnd:
            user32.DestroyWindow(self.hwnd)
            self.hwnd = None


def vtbl_fn(obj_ptr, index, restype, *argtypes):
    vtbl_ptr = ctypes.cast(obj_ptr.value, ctypes.POINTER(ctypes.c_void_p))[0]
    methods = ctypes.cast(vtbl_ptr, ctypes.POINTER(ctypes.c_void_p))
    proto = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)
    return proto(methods[index])


class WgiGamepad:
    def __init__(self, timeout_s=8.0, pump_fn=None, index=0):
        if index < 0:
            raise ValueError(f"WGI index must be >= 0, got {index}")
        hr = combase.RoInitialize(1)
        if hr < 0 and (hr & 0xFFFFFFFF) != 0x80010106:
            raise OSError(f"RoInitialize failed: 0x{hr & 0xFFFFFFFF:08X}")

        name = "Windows.Gaming.Input.Gamepad"
        hstr = ctypes.c_void_p()
        hr = combase.WindowsCreateString(name, len(name), ctypes.byref(hstr))
        if hr < 0:
            raise OSError(f"WindowsCreateString failed: 0x{hr & 0xFFFFFFFF:08X}")

        self.factory = ctypes.c_void_p()
        try:
            hr = combase.RoGetActivationFactory(hstr, ctypes.byref(IID_IGamepadStatics), ctypes.byref(self.factory))
        finally:
            combase.WindowsDeleteString(hstr)
        if hr < 0 or not self.factory.value:
            raise OSError(f"RoGetActivationFactory failed: 0x{hr & 0xFFFFFFFF:08X}")

        get_gamepads = vtbl_fn(self.factory, 10, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p))
        self.gamepad = None
        self.device_count = 0
        self.index = index

        deadline = time.monotonic() + timeout_s
        prompted = False
        while time.monotonic() < deadline:
            if pump_fn:
                pump_fn()
            vec = ctypes.c_void_p()
            hr = get_gamepads(self.factory, ctypes.byref(vec))
            if hr >= 0 and vec.value:
                get_size = vtbl_fn(vec, 7, ctypes.c_long, ctypes.POINTER(wt.UINT))
                get_at = vtbl_fn(vec, 6, ctypes.c_long, wt.UINT, ctypes.POINTER(ctypes.c_void_p))
                release_vec = vtbl_fn(vec, 2, wt.ULONG)
                size = wt.UINT(0)
                if get_size(vec, ctypes.byref(size)) >= 0 and size.value > index:
                    gp = ctypes.c_void_p()
                    if get_at(vec, index, ctypes.byref(gp)) >= 0 and gp.value:
                        self.gamepad = gp
                        self.device_count = int(size.value)
                        release_vec(vec)
                        break
                release_vec(vec)
            if not prompted:
                print("Ожидаю WGI-геймпад (нажми любую кнопку на геймпаде)...")
                prompted = True
            time.sleep(0.05)

        if not self.gamepad:
            raise RuntimeError(f"WGI-геймпад [{index}] не найден (убедись, что адаптер в Mode 2 / 045E:0B00)")

        self._put_vib = vtbl_fn(self.gamepad, 7, ctypes.c_long, ctypes.POINTER(GamepadVibration))
        self._release_gp = vtbl_fn(self.gamepad, 2, wt.ULONG)
        self._release_factory = vtbl_fn(self.factory, 2, wt.ULONG)

    def set_vibration(self, l=0.0, r=0.0, lt=0.0, rt=0.0):
        vib = GamepadVibration(l, r, lt, rt)
        hr = self._put_vib(self.gamepad, ctypes.byref(vib))
        return hr >= 0, hr & 0xFFFFFFFF

    def close(self):
        try:
            if self.gamepad:
                self.set_vibration(0.0, 0.0, 0.0, 0.0)
        finally:
            if self.gamepad:
                self._release_gp(self.gamepad)
                self.gamepad = None
            if self.factory:
                self._release_factory(self.factory)
                self.factory = None


try:
    xi = ctypes.WinDLL("xinput1_4.dll")
except OSError:
    xi = ctypes.WinDLL("xinput9_1_0.dll")

xi.XInputGetState.argtypes = [wt.DWORD, ctypes.POINTER(XINPUT_STATE)]
xi.XInputGetState.restype = wt.DWORD
xi.XInputSetState.argtypes = [wt.DWORD, ctypes.POINTER(XINPUT_VIBRATION)]
xi.XInputSetState.restype = wt.DWORD


def find_xinput_slots(get_state_fn=None):
    fn = get_state_fn or xi.XInputGetState
    active = []
    for slot in range(4):
        st = XINPUT_STATE()
        if fn(slot, ctypes.byref(st)) == 0:
            active.append(slot)
    return active


def select_xinput_slot(explicit_slot=None, get_state_fn=None):
    active = find_xinput_slots(get_state_fn)
    if not active:
        raise SystemExit("XInput-геймпад не найден ни на одном слоте (0..3)")
    if explicit_slot is not None:
        if explicit_slot not in active:
            raise SystemExit(f"XInput слот {explicit_slot} не активен (доступны: {active})")
        return explicit_slot, active
    return active[0], active


def set_xinput_rumble(slot, l=0, r=0, set_state_fn=None):
    fn = set_state_fn or xi.XInputSetState
    v = XINPUT_VIBRATION(l, r)
    rc = int(fn(slot, ctypes.byref(v)))
    return rc == 0, rc


def detect_target_hz(active):
    s = sorted(active)
    med = s[len(s) // 2]
    est = 1000.0 / med if med > 0 else 500.0
    return min((1000.0, 500.0, 250.0, 125.0), key=lambda hz: abs(hz - est))


def summarize(
    label,
    dts,
    pn_skips,
    st,
    target_hz=None,
    wgi_fails=0,
    last_hr=0,
    xi_vib_fails=0,
    last_xi_err=0,
    focused=True,
    aborted=False,
    abort_reason="",
    ambiguous_note="",
):
    if aborted:
        print(f"  [INVALID / ABORTED] {abort_reason}")
    if ambiguous_note:
        print(f"  [WARN / AMBIGUOUS] {ambiguous_note}")
    if not dts:
        print(f"  [{label}] Нет данных")
        return
    pauses = [x for x in dts if x > 20.0]
    active = [x for x in dts if x <= 20.0]
    if active:
        s = sorted(active)
        n = len(s)
        hz = float(target_hz) if target_hz else detect_target_hz(active)
        period = 1000.0 / hz
        t1, t2 = period * 1.75, period * 2.75
        avg = sum(active) / n
        med = s[n // 2]
        p99 = s[min(n - 1, int(n * 0.99))]
        gt1 = sum(x > t1 for x in active)
        gt2 = sum(x > t2 for x in active)
        loss = max(0.0, (1.0 - (1000.0 / avg) / hz) * 100.0)
        print(
            f"  active={n}  avg={avg:.3f} ms ({1000/avg:.1f} Hz)  med={med:.2f}  p99={p99:.2f}  max={s[-1]:.2f}  "
            f">{t1:.1f}ms={gt1} ({gt1/n*100:.2f}%)  >{t2:.1f}ms={gt2}  pn_skip={pn_skips}  "
            f"loss_vs_{int(hz)}={loss:.2f}%  pauses(>20ms)={len(pauses)}"
        )
    else:
        print(f"  Только паузы (>20ms): {len(pauses)}")
    print(f"  final triggers: LT={st.Gamepad.bLeftTrigger}, RT={st.Gamepad.bRightTrigger}")
    if xi_vib_fails:
        print(f"  [WARN] XInputSetState errors: {xi_vib_fails} (last err={last_xi_err})")
    if wgi_fails:
        print(f"  [WARN] WGI put_Vibration errors: {wgi_fails} (last hr=0x{last_hr:08X})")
    if not focused:
        print("  [WARN] Окно WGI потеряло фокус — Windows могла заглушить WGI-вибру")


def run_vib_check(wgi, win):
    steps = [
        ("L grip",  (0.65, 0.0, 0.0, 0.0)),
        ("R grip",  (0.0, 0.65, 0.0, 0.0)),
        ("LT trig", (0.0, 0.0, 0.80, 0.0)),
        ("RT trig", (0.0, 0.0, 0.0, 0.80)),
    ]
    print("\n[WGI 4-CH CHECK] Проверка каналов по очереди (держи фокус на окне WGI)...")
    for name, vals in steps:
        win.set_title(f"8bitdont WGI — {name}")
        win.pump()
        ok, hr = wgi.set_vibration(*vals)
        print(f"  {name:8s} -> hr=0x{hr:08X} ({'OK' if ok else 'FAIL'})  focus={win.is_foreground()}")
        t_end = time.perf_counter() + 0.6
        while time.perf_counter() < t_end:
            win.pump()
            time.sleep(0.01)
        wgi.set_vibration(0.0, 0.0, 0.0, 0.0)
        time.sleep(0.15)


def measure(
    slot,
    label,
    seconds=6.0,
    mode="none",
    wgi=None,
    win=None,
    vib_hz=50,
    target_hz=None,
    ambiguous_note="",
    get_state_fn=None,
    set_state_fn=None,
    clock_ns_fn=None,
):
    get_state = get_state_fn or xi.XInputGetState
    now_ns = clock_ns_fn or time.perf_counter_ns
    st = XINPUT_STATE()
    init_rc = int(get_state(slot, ctypes.byref(st)))
    if init_rc != 0:
        raise RuntimeError(f"XInput-геймпад на слоте {slot} недоступен (err={init_rc})")
    if win:
        win.set_title(f"8bitdont — {label}")
        win.pump()
    print(f"\n[{label}] Крути стики и жми/отпускай курки ({seconds:.0f} с)...")
    t0 = now_ns()
    t_end = t0 + int(seconds * 1e9)
    period_ns = int(1e9 / vib_hz)
    pump_ns = 10_000_000
    last_pkt, last_t = st.dwPacketNumber, None
    next_rmb = next_pump = t0
    phase = 0
    dts = []
    pn_skips = 0
    wgi_fails = 0
    last_hr = 0
    xi_vib_fails = 0
    last_xi_err = 0
    focused = True
    aborted = False
    abort_reason = ""
    try:
        while True:
            now = now_ns()
            if now >= t_end:
                break
            if win and now >= next_pump:
                win.pump()
                if mode == "wgi4" and not win.is_foreground():
                    focused = False
                next_pump = now + pump_ns
            if mode != "none" and now >= next_rmb:
                phase ^= 1
                if mode == "wgi4":
                    ok, hr = wgi.set_vibration(
                        *(
                            (0.35, 0.25, 0.50, 0.50)
                            if phase
                            else (0.20, 0.15, 0.25, 0.25)
                        )
                    )
                    if not ok:
                        wgi_fails += 1
                        last_hr = hr
                elif mode == "xi2":
                    ok, rc = set_xinput_rumble(
                        slot,
                        20000 if phase else 12000,
                        14000 if phase else 8000,
                        set_state_fn=set_state_fn,
                    )
                    if not ok:
                        xi_vib_fails += 1
                        last_xi_err = rc
                        if rc == 1167:
                            aborted = True
                            abort_reason = f"XInputSetState(slot={slot}) disconnected (err=1167)"
                            break
                next_rmb = now + period_ns

            rc = int(get_state(slot, ctypes.byref(st)))
            if rc != 0:
                aborted = True
                abort_reason = f"XInputGetState(slot={slot}) lost device during run (err={rc})"
                break
            if st.dwPacketNumber != last_pkt:
                if last_t is not None:
                    dts.append((now - last_t) / 1e6)
                    dp = (st.dwPacketNumber - last_pkt) & 0xFFFFFFFF
                    if dp > 1:
                        pn_skips += dp - 1
                last_pkt, last_t = st.dwPacketNumber, now
    finally:
        if mode == "wgi4" and wgi:
            wgi.set_vibration(0.0, 0.0, 0.0, 0.0)
        elif mode == "xi2":
            set_xinput_rumble(slot, 0, 0, set_state_fn=set_state_fn)

    summarize(
        label,
        dts,
        pn_skips,
        st,
        target_hz=target_hz,
        wgi_fails=wgi_fails,
        last_hr=last_hr,
        xi_vib_fails=xi_vib_fails,
        last_xi_err=last_xi_err,
        focused=focused,
        aborted=aborted,
        abort_reason=abort_reason,
        ambiguous_note=ambiguous_note,
    )
    return {
        "aborted": aborted,
        "abort_reason": abort_reason,
        "xi_vib_fails": xi_vib_fails,
        "wgi_fails": wgi_fails,
        "ambiguous": bool(ambiguous_note),
        "samples": len(dts),
    }


def main():
    def _non_neg_int(val: str) -> int:
        n = int(val)
        if n < 0:
            raise argparse.ArgumentTypeError("value must be >= 0")
        return n

    parser = argparse.ArgumentParser(description="XInput + WGI 4-ch polling & vibration stress test")
    parser.add_argument("-s", "--seconds", type=float, default=6.0)
    parser.add_argument("-r", "--rate", type=int, choices=(1000, 500, 250, 125))
    parser.add_argument("--slot", type=int, choices=(0, 1, 2, 3), help="Explicit XInput slot")
    parser.add_argument("--wgi-index", type=_non_neg_int, default=0, help="Explicit WGI gamepad index (>= 0)")
    parser.add_argument("--wgi-only", action="store_true")
    parser.add_argument("--vib-check", action="store_true")
    args = parser.parse_args()

    slot, active_slots = select_xinput_slot(args.slot)
    print(f"XInput slot: {slot} (active slots: {active_slots})")

    win = FocusWindow()
    wgi = None
    ambiguous_reasons = []
    if len(active_slots) > 1:
        ambiguous_reasons.append(f"обнаружено {len(active_slots)} XInput-устройств ({active_slots})")

    any_invalid = False
    try:
        try:
            wgi = WgiGamepad(timeout_s=8.0, pump_fn=win.pump, index=args.wgi_index)
            print(f"WGI 4-ch vibration: OK (index={args.wgi_index}, count={wgi.device_count}, focus={win.is_foreground()})")
            if wgi.device_count > 1:
                ambiguous_reasons.append(f"обнаружено {wgi.device_count} WGI-устройств (XInput и WGI могут указывать на разные геймпады)")
        except Exception as exc:
            print(f"WGI недоступен ({exc}) — пропущу 4-кан. фазу.")

        ambiguous_note = "; ".join(ambiguous_reasons)
        if ambiguous_note:
            print(f"[WARN] Измерение неоднозначно: {ambiguous_note}")

        if args.vib_check:
            if not wgi:
                raise SystemExit("WGI недоступен для --vib-check")
            run_vib_check(wgi, win)
            return

        phases = [
            ("БЕЗ ВИБРЫ", "none", 50),
        ]
        if not args.wgi_only:
            phases.append(("XINPUT 2-КАН. 50 Гц", "xi2", 50))
        if wgi:
            phases.append(("WGI 4-КАН. (L+R+LT+RT) 50 Гц", "wgi4", 50))
            phases.append(("WGI 4-КАН. (L+R+LT+RT) 100 Гц", "wgi4", 100))

        for title, mode, vib_hz in phases:
            res = measure(
                slot,
                title,
                seconds=args.seconds,
                mode=mode,
                wgi=wgi,
                win=win,
                vib_hz=vib_hz,
                target_hz=args.rate,
                ambiguous_note=ambiguous_note if mode == "wgi4" else "",
            )
            if res["aborted"] or res["xi_vib_fails"] or res["wgi_fails"]:
                any_invalid = True
                if res["aborted"]:
                    break
    finally:
        if wgi:
            wgi.close()
        win.close()

    if any_invalid:
        raise SystemExit(1)


if __name__ == "__main__":
    main()