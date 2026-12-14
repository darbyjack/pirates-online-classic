"""canOpenChatAndNotGetBooted: frozen dev builds must keep typed chat.

The developer login path never populates the chat privilege fields,
so an optimized (``__debug__`` False) dev build would otherwise
disable typed chat entirely (the Android/iOS frozen clients).
``want-dev`` restores the unfrozen dev behavior; production config
stays gated on the account flags.
"""

import unittest

from panda3d.core import ConfigVariableBool

from otp.uberdog.AccountDetailRecord import AccountDetailRecord


class CanOpenChatTests(unittest.TestCase):
    def setUp(self):
        self.record = AccountDetailRecord()
        self.want_dev = ConfigVariableBool('want-dev', False)
        self._old = self.want_dev.getValue()
        self.addCleanup(self.want_dev.setValue, self._old)

    def test_frozen_dev_build_can_open_chat(self):
        if __debug__:
            self.skipTest('unfrozen interpreter always allows chat')
        self.want_dev.setValue(True)
        self.assertTrue(self.record.canOpenChatAndNotGetBooted())

    def test_production_stays_gated_on_account_flags(self):
        if __debug__:
            self.skipTest('unfrozen interpreter always allows chat')
        self.want_dev.setValue(False)
        self.assertFalse(self.record.canOpenChatAndNotGetBooted())
        self.record.openChatEnabled = True
        self.assertTrue(self.record.canOpenChatAndNotGetBooted())


if __name__ == '__main__':
    unittest.main()
