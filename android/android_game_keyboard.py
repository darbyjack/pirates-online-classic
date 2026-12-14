"""Android native soft-keyboard (IME) -> real Panda keyboard device.

Mirrors the iOS bridge (ios/game/ios_game_keyboard.py): a proxy
native editor owns the IME, committed-text snapshots cross to
Python, and the bridge diffs each snapshot against the focused
DirectEntry and replays synthetic keystrokes through the Panda
keyboard device.  That keeps every PGEntry behavior (cursor,
command callbacks, overflow/sliding-window chat handling) intact
without the game knowing anything about Android IMEs.

Transport: C exports in libp3android.so (patched engine,
jni_PandaActivity.cxx) -- POCAndroidKeyboardSync (show/update/hide
the proxy editor) and POCAndroidKeyboardDrain (JSON snapshot queue).

While a session is active the bridge sets the
``poc-android-ime-active`` config variable so the engine drops raw
key events (the IME owns the keyboard; accepting both paths would
double input from hardware keyboards).
"""

import ctypes
import json


def replacement(old, new):
    """Return a code-point range and committed insertion (never UTF-16 offsets)."""
    start = 0
    while start < min(len(old), len(new)) and old[start] == new[start]:
        start += 1
    end = len(old)
    tail = len(new)
    while end > start and tail > start and old[end - 1] == new[tail - 1]:
        end -= 1
        tail -= 1
    return start, end, new[start:tail]


class _Native:
    """ctypes adapter over libp3android.so keyboard exports."""

    def __init__(self, lib):
        self.lib = lib

    def sync(self, session, text_bytes, obscured):
        self.lib.POCAndroidKeyboardSync(session, text_bytes, obscured)

    def drain(self):
        return json.loads(self.lib.POCAndroidKeyboardDrain().decode('utf-8'))


class AndroidKeyboardBridge:
    def __init__(self, native, focused_entry, device, buttons,
                 set_active=None, notify=None):
        self.native = native
        self.focused_entry = focused_entry
        self.device = device
        self.buttons = buttons
        self.set_active = set_active or (lambda active: None)
        self.notify = notify or (lambda event: None)
        self.entry = None
        self.session = 0
        self.blur_after_input = None
        self.pending = []
        self._was_active = False
        self._last_sync = None

    def press(self, button):
        self.device.button_down(button)
        self.device.button_up(button)

    def tick(self):
        # A queued Return must traverse dataLoop/eventManager before focus is cleared.
        if self.blur_after_input is not None:
            entry = self.blur_after_input
            self.blur_after_input = None
            if self.focused_entry() is entry:
                entry["focus"] = 0
        entry = self.focused_entry()
        if entry is not self.entry:
            self.entry = entry
            self.session += 1
            self.pending.clear()
        active = entry is not None
        if active != self._was_active:
            self._was_active = active
            self.set_active(active)
            self.notify('poc-ime-show' if active else 'poc-ime-hide')
        events = self.native.drain()
        self.pending.extend(event for event in events
                            if event["session"] == self.session and entry is not None)
        # Process at most one snapshot per Panda frame: text/overflow handlers may
        # alter the field, hide it, or even destroy it when input is traversed.
        if self.pending:
            event = self.pending.pop(0)
            kind = event["kind"]
            if kind == "edit":
                start, end, text = replacement(entry.get(), event["text"])
                entry.setCursorPosition(end)
                for _ in range(end - start):
                    self.press(self.buttons.backspace())
                for char in text:
                    if char not in "\r\n":
                        self.device.keystroke(ord(char))
                return
            if kind == "submit":
                self.press(self.buttons.enter())
                self.blur_after_input = entry
                return
            if kind == "dismiss":
                entry["focus"] = 0
                self.entry = None
                self.pending.clear()
                entry = None
        # Only cross JNI when the sync state actually changed: the
        # Java side posts a UI-thread runnable per call, and syncing
        # every frame floods the activity thread (ANRs).
        sync_args = (
            self.session if entry is not None else 0,
            entry.get().encode("utf-8") if entry is not None else b"",
            int(entry["obscured"]) if entry is not None else 0,
        )
        if sync_args != self._last_sync:
            self._last_sync = sync_args
            self.native.sync(*sync_args)


def _load_native():
    lib = ctypes.CDLL('libp3android.so', mode=ctypes.RTLD_GLOBAL)
    lib.POCAndroidKeyboardSync.argtypes = [
        ctypes.c_ulonglong, ctypes.c_char_p, ctypes.c_int]
    lib.POCAndroidKeyboardSync.restype = None
    lib.POCAndroidKeyboardDrain.argtypes = []
    lib.POCAndroidKeyboardDrain.restype = ctypes.c_char_p
    return _Native(lib)


def create_bridge():
    from direct.gui.DirectEntry import DirectEntry
    from direct.gui.DirectGuiBase import DirectGuiWidget
    from direct.showbase import ShowBaseGlobal
    from panda3d.core import ConfigVariableBool, KeyboardButton, PGItem

    native = _load_native()
    ime_active = ConfigVariableBool('poc-android-ime-active')

    def focused_entry():
        focus = PGItem.getFocusItem()
        if focus is None:
            return None
        entry = DirectGuiWidget.guiDict.get(focus.getId())
        # NOTE: no isEmpty() check (unlike the iOS bridge): the chat
        # entry starts empty, and excluding empty entries would mean
        # the IME never appears to type the first character.
        if (isinstance(entry, DirectEntry)
                and not entry.isHidden() and entry.guiItem.getActive()):
            return entry
        return None

    class Device:
        def __getattr__(self, name):
            # ShowBase/window do not exist yet when the bootstrap installs us.
            return getattr(ShowBaseGlobal.base.win.getInputDevice(0), name)

    def notify(event):
        from direct.showbase.MessengerGlobal import messenger
        messenger.send(event)

    return AndroidKeyboardBridge(
        native, focused_entry, Device(), KeyboardButton,
        set_active=lambda active: ime_active.setValue(bool(active)),
        notify=notify)


_SAFE_AREA_LIB = None


def safe_area_fractions():
    """(top, left, bottom, right) fractions from WindowInsets, or None.

    Installed as ``base.androidSafeAreaFractions`` by the boot code;
    consumed by pirates.piratesgui.SafeArea.
    """
    global _SAFE_AREA_LIB
    if _SAFE_AREA_LIB is None:
        lib = ctypes.CDLL('libp3android.so', mode=ctypes.RTLD_GLOBAL)
        lib.POCAndroidSafeAreaFractions.argtypes = [
            ctypes.POINTER(ctypes.c_float)]
        lib.POCAndroidSafeAreaFractions.restype = ctypes.c_int
        _SAFE_AREA_LIB = lib
    fractions = (ctypes.c_float * 4)()
    if not _SAFE_AREA_LIB.POCAndroidSafeAreaFractions(fractions):
        return None
    return tuple(fractions)
