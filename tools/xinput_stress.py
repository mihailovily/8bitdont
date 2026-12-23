import ctypes
import ctypes.wintypes as wt
import time


# --- XInput structs ---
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


# --- WinRT / Windows.Gaming.Input (WGI) minimal ctypes wrapper ---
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


# {8BBCE529-D49C-39E9-9560-E47DDE96B7C8}
IID_IGamepadStatics = make_guid(0x8BBCE529, 0xD49C, 0x39E9, [0x95, 0x60, 0xE4, 0x7D, 0xDE, 0x96, 0xB7, 0xC8])

combase = ctypes.WinDLL("combase.dll")
combase.RoInitialize.argtypes = [ctypes.c_int]
combase.RoInitialize.restype = ctypes.c_long
combase.WindowsCreateString.argtypes = [
    wt.LPCWSTR,
    wt.UINT,
    ctypes.POINTER(ctypes.c_void_p),
]
combase.WindowsCreateString.restype = ctypes.c_long
combase.WindowsDeleteString.argtypes = [ctypes.c_void_p]
combase.WindowsDeleteString.restype = ctypes.c_long
combase.RoGetActivationFactory.argtypes = [
    ctypes.c_void_p,
    ctypes.POINTER(GUID),
    ctypes.POINTER(ctypes.c_void_p),
]
combase.RoGetActivationFactory.restype = ctypes.c_long


def vtbl_fn(obj_ptr, index, restype, *argtypes):
    vtbl_ptr = ctypes.cast(obj_ptr.value, ctypes.POINTER(ctypes.c_void_p))[0]
    methods = ctypes.cast(vtbl_ptr, ctypes.POINTER(ctypes.c_void_p))
    proto = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)
    return proto(methods[index])


class WgiGamepad:
    """Minimal WGI Gamepad client for 4-channel vibration (L, R, LT, RT)."""

    def __init__(self, timeout_s=8.0):
        hr = combase.RoInitialize(1)  # RO_INIT_MULTITHREADED
        if hr < 0 and (hr & 0xFFFFFFFF) != 0x80010106:  # RPC_E_CHANGED_MODE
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

        # IGamepadStatics::get_Gamepads is vtable index 10 (after 4 event add/remove methods)
        get_gamepads = vtbl_fn(self.factory, 10, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p))
        self.gamepad = None

        deadline = time.monotonic() + timeout_s
        prompted = False
        while time.monotonic() < deadline:
            vec = ctypes.c_void_p()
            hr = get_gamepads(self.factory, ctypes.byref(vec))
            if hr >= 0 and vec.value:
                get_size = vtbl_fn(vec, 7, ctypes.c_long, ctypes.POINTER(wt.UINT))
                get_at = vtbl_fn(vec, 6, ctypes.c_long, wt.UINT, ctypes.POINTER(ctypes.c_void_p))
                release_vec = vtbl_fn(vec, 2, wt.ULONG)
                size = wt.UINT(0)
                if get_size(vec, ctypes.byref(size)) >= 0 and size.value > 0:
                    gp = ctypes.c_void_p()
                    if get_at(vec, 0, ctypes.byref(gp)) >= 0 and gp.value:
                        self.gamepad = gp
                        release_vec(vec)
                        break
                release_vec(vec)
            if not prompted:
                print("Ожидаю WGI-геймпад (нажми любую кнопку на геймпаде)...")
                prompted = True
            time.sleep(0.1)

        if not self.gamepad:
            raise RuntimeError("WGI-геймпад не найден (убедись, что адаптер в Mode 2 / 045E:02D1)")

        # IGamepad::put_Vibration (index 7); on Win x64, 32B struct is passed by pointer
        self._put_vib = vtbl_fn(self.gamepad, 7, ctypes.c_long, ctypes.POINTER(GamepadVibration))
        self._release_gp = vtbl_fn(self.gamepad, 2, wt.ULONG)
        self._release_factory = vtbl_fn(self.factory, 2, wt.ULONG)

    def set_vibration(self, l=0.0, r=0.0, lt=0.0, rt=0.0):
        vib = GamepadVibration(l, r, lt, rt)
        hr = self._put_vib(self.gamepad, ctypes.byref(vib))
        return hr >= 0

    def close(self):
        try:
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


def set_xinput_rumble(l=0, r=0):
    v = XINPUT_VIBRATION(l, r)
    xi.XInputSetState(0, ctypes.byref(v))


def summarize(label, dts, st, target_hz=500.0):
    if not dts:
        print(f"  [{label}] Нет данных")
        return
    pauses = [x for x in dts if x > 20.0]
    active = [x for x in dts if x <= 20.0]
    if active:
        avg = sum(active) / len(active)
        gt35 = sum(x > 3.5 for x in active)
        gt55 = sum(x > 5.5 for x in active)
        loss = max(0.0, (1.0 - (1000.0 / avg) / target_hz) * 100.0)
        print(
            f"  active={len(active)}  avg={avg:.3f} ms ({1000/avg:.1f} Hz)  "
            f"min={min(active):.2f}  max={max(active):.2f}  "
            f">3.5ms={gt35} ({gt35/len(active)*100:.2f}%)  >5.5ms={gt55}  "
            f"loss_vs_500={loss:.2f}%  pauses(>20ms)={len(pauses)}"
        )
    else:
        print(f"  Только паузы (>20ms): {len(pauses)}")
    print(f"  final triggers: LT={st.Gamepad.bLeftTrigger}, RT={st.Gamepad.bRightTrigger}")


def measure(label, seconds=6.0, mode="none", wgi=None, vib_hz=50):
    st = XINPUT_STATE()
    if xi.XInputGetState(0, ctypes.byref(st)) != 0:
        raise SystemExit("XInput-геймпад на слоте 0 не найден")
    print(f"\n[{label}] Крути стики и жми/отпускай курки ({seconds:.0f} с)...")
    t0 = time.perf_counter_ns()
    t_end = t0 + int(seconds * 1e9)
    period_ns = int(1e9 / vib_hz)
    last_pkt, last_t, next_rmb, phase = st.dwPacketNumber, None, t0, 0
    dts = []
    try:
        while True:
            now = time.perf_counter_ns()
            if now >= t_end:
                break
            if mode != "none" and now >= next_rmb:
                phase ^= 1
                if mode == "wgi4":
                    if phase:
                        wgi.set_vibration(0.35, 0.25, 0.50, 0.50)
                    else:
                        wgi.set_vibration(0.20, 0.15, 0.25, 0.25)
                elif mode == "xi2":
                    set_xinput_rumble(20000 if phase else 12000, 14000 if phase else 8000)
                next_rmb = now + period_ns
            if xi.XInputGetState(0, ctypes.byref(st)) == 0 and st.dwPacketNumber != last_pkt:
                if last_t is not None:
                    dts.append((now - last_t) / 1e6)
                last_pkt, last_t = st.dwPacketNumber, now
    finally:
        if mode == "wgi4" and wgi:
            wgi.set_vibration(0.0, 0.0, 0.0, 0.0)
        elif mode == "xi2":
            set_xinput_rumble(0, 0)

    summarize(label, dts, st)


def main():
    wgi = None
    try:
        try:
            wgi = WgiGamepad(timeout_s=8.0)
            print("WGI 4-ch vibration: OK (L, R, LT, RT)")
        except Exception as exc:
            print(f"WGI недоступен ({exc}) — пропущу 4-кан. фазу.")

        measure("БЕЗ ВИБРЫ", seconds=6.0, mode="none")
        measure("XINPUT 2-КАН. 50 Гц", seconds=6.0, mode="xi2", vib_hz=50)
        if wgi:
            measure("WGI 4-КАН. (L+R+LT+RT) 50 Гц", seconds=6.0, mode="wgi4", wgi=wgi, vib_hz=50)
            measure("WGI 4-КАН. (L+R+LT+RT) 100 Гц", seconds=6.0, mode="wgi4", wgi=wgi, vib_hz=100)
    finally:
        if wgi:
            wgi.close()


if __name__ == "__main__":
    main()
