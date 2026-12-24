"""« A besoin d'aide » : une seule notification, remplacée puis retirée quand l'aspirateur repart ou rentre (sans lanceur
installé : org.freedesktop.Notifications ; un faux serveur la reçoit).

    dbus-run-session -- python3.12 -m unittest tests.test_notify
"""

import os
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from gi.repository import Gio, GLib  # noqa: E402

from eole.ui import notify  # noqa: E402

NAME, PATH = "org.freedesktop.Notifications", "/org/freedesktop/Notifications"
XML = f"""<node><interface name="{NAME}">
<method name="Notify"><arg type="s" direction="in"/><arg type="u" direction="in"/><arg type="s" direction="in"/>
<arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="as" direction="in"/>
<arg type="a{{sv}}" direction="in"/><arg type="i" direction="in"/><arg type="u" direction="out"/></method>
<method name="CloseNotification"><arg type="u" direction="in"/></method></interface></node>"""


def pump(cond, timeout=3):
    end = time.time() + timeout
    while time.time() < end and not cond():
        GLib.MainContext.default().iteration(False)
        time.sleep(0.005)
    return cond()


@unittest.skipUnless(os.environ.get("DBUS_SESSION_BUS_ADDRESS"), "bus de session : dbus-run-session")
class NotifyTest(unittest.TestCase):
    def setUp(self):
        self.calls, flags = [], Gio.DBusConnectionFlags
        self.server, self.client = (Gio.DBusConnection.new_for_address_sync(
            Gio.dbus_address_get_for_bus_sync(Gio.BusType.SESSION, None),
            flags.AUTHENTICATION_CLIENT | flags.MESSAGE_BUS_CONNECTION, None, None) for _ in range(2))

        def call(_c, _s, _p, _i, method, params, inv):
            args = params.unpack()
            self.calls.append((method, args[0]) if method != "Notify" else (method, args[1], args[3], args[6]["urgency"]))
            inv.return_value(GLib.Variant("(u)", (args[1] or 41,)) if method == "Notify" else None)
        self.server.register_object(PATH, Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0], call, None, None)
        self.server.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "RequestName",
                              GLib.Variant("(su)", (NAME, 4)), None, Gio.DBusCallFlags.NONE, 2000, None)

    def tearDown(self):
        self.client.close_sync(None)
        self.server.close_sync(None)

    def test_help_replaced_then_withdrawn(self):
        app = mock.Mock(get_dbus_connection=lambda: self.client)
        n = notify.Notifier(app)
        with mock.patch.object(notify, "installed", lambda: False):
            n.withdraw("x:error")                                    # rien de montré : rien à retirer
            n.send("x:error", "a besoin d'aide", "Coincé", "eole-vacuum", urgent=True)
            self.assertTrue(pump(lambda: "x:error" in n._ids))
            n.send("x:error", "est arrêté hors de sa base", "Coincé", "eole-vacuum", urgent=True)
            self.assertTrue(pump(lambda: len(self.calls) == 2))
            n.withdraw("x:error")
            n.withdraw("x:error")
            self.assertTrue(pump(lambda: len(self.calls) == 3))
        self.assertFalse(pump(lambda: len(self.calls) > 3, 0.2))
        self.assertEqual(self.calls, [("Notify", 0, "a besoin d'aide", 2), ("Notify", 41, "est arrêté hors de sa base", 2),
                                      ("CloseNotification", 41)])
        app.withdraw_notification.assert_called_once_with("x:error")  # installée : par Gio.Notification


if __name__ == "__main__":
    unittest.main()
