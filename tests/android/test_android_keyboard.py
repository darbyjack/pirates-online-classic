"""Host tests for the Android IME keyboard bridge.

Mirrors ios/game/test_keyboard.py: the bridge logic is identical to
the proven iOS one; only the native transport (ctypes libp3android
exports) and the poc-android-ime-active gate differ.  Fakes stand in
for the native library, DirectEntry, and the Panda keyboard device.
"""

import importlib.util
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    'android_game_keyboard', REPO / 'android' / 'android_game_keyboard.py')
keyboard = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(keyboard)


class Entry:
    def __init__(self, text=""):
        self.text = text
        self.options = {"focus": 1, "obscured": 0}
        self.cursor = 0

    def get(self):
        return self.text

    def setCursorPosition(self, position):
        self.cursor = position

    def __getitem__(self, key):
        return self.options[key]

    def __setitem__(self, key, value):
        self.options[key] = value


class Native:
    def __init__(self):
        self.events = []
        self.synced = []

    def drain(self):
        events, self.events = self.events, []
        return events

    def sync(self, session, text_bytes, obscured):
        self.synced.append((session, text_bytes, obscured))


class Device:
    def __init__(self):
        self.events = []

    def button_down(self, button):
        self.events.append(("down", button))

    def button_up(self, button):
        self.events.append(("up", button))

    def keystroke(self, codepoint):
        self.events.append(("text", codepoint))

    @staticmethod
    def backspace():
        return "backspace"

    @staticmethod
    def enter():
        return "enter"


class AndroidKeyboardTests(unittest.TestCase):
    def setUp(self):
        self.entry = Entry("A😀éZ")
        self.native = Native()
        self.device = Device()
        self.active_calls = []
        self.notify_calls = []
        self.bridge = keyboard.AndroidKeyboardBridge(
            self.native, self.focus, self.device, self.device,
            set_active=self.active_calls.append,
            notify=self.notify_calls.append)
        self.bridge.tick()

    def focus(self):
        if self.entry is not None and self.entry["focus"]:
            return self.entry
        return None

    def queue(self, kind, **values):
        self.native.events.append(
            dict(session=self.bridge.session, kind=kind, **values))

    def test_unicode_replacement_and_composed_delete_use_codepoints(self):
        self.assertEqual(keyboard.replacement("A😀éZ", "A海Z"), (1, 3, "海"))
        self.queue("edit", text="A海Z")
        self.bridge.tick()
        self.assertEqual(self.entry.cursor, 3)
        self.assertEqual(self.device.events, [
            ("down", "backspace"), ("up", "backspace"),
            ("down", "backspace"), ("up", "backspace"), ("text", ord("海"))])
        self.assertEqual(keyboard.replacement("é", ""), (0, 2, ""))

    def test_session_activation_gates_engine_keys_and_notifies(self):
        # First tick with a focused entry turns the IME gate on and
        # reports poc-ime-show exactly once while focus is held.
        self.assertEqual(self.active_calls, [True])
        self.assertEqual(self.notify_calls, ['poc-ime-show'])
        self.bridge.tick()
        self.assertEqual(self.active_calls, [True])
        self.entry["focus"] = 0
        self.bridge.tick()
        self.assertEqual(self.active_calls, [True, False])
        self.assertEqual(self.notify_calls, ['poc-ime-show', 'poc-ime-hide'])

    def test_return_is_panda_button_then_blur_next_frame(self):
        self.queue("submit")
        self.bridge.tick()
        self.assertEqual(self.device.events, [("down", "enter"), ("up", "enter")])
        self.assertEqual(self.entry["focus"], 1)
        self.bridge.tick()
        self.assertEqual(self.entry["focus"], 0)
        self.assertEqual(self.native.synced[-1], (0, b"", 0))

    def test_hide_and_focus_loss_do_not_submit_or_reopen(self):
        self.queue("dismiss")
        self.bridge.tick()
        self.bridge.tick()
        self.assertEqual(self.device.events, [])
        self.assertEqual(self.native.synced[-1], (0, b"", 0))

    def test_destroy_or_switch_discards_stale_events(self):
        self.queue("edit", text="wrong field")
        self.entry = Entry("new")
        self.bridge.tick()
        self.assertEqual(self.device.events, [])
        self.assertEqual(self.native.synced[-1][1], b"new")

    def test_snapshots_wait_for_panda_traversal_and_callbacks(self):
        self.queue("edit", text="A海Z")
        self.queue("submit")
        self.bridge.tick()
        self.assertNotIn(("down", "enter"), self.device.events)
        self.entry.text = "A海Z"
        self.bridge.tick()
        self.assertEqual(self.device.events[-2:],
                         [("down", "enter"), ("up", "enter")])

    def test_utf8_sync_and_no_linebreak_keystrokes(self):
        self.assertEqual(self.native.synced[-1][1], "A😀éZ".encode("utf-8"))
        self.queue("edit", text="A😀éZ\r\n海")
        self.bridge.tick()
        self.assertEqual(self.device.events, [("text", ord("海"))])


if __name__ == '__main__':
    unittest.main()
