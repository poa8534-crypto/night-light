"""Run with:  python3 -m unittest -v test_nightlight
The screen is faked, so running these never changes your colours or settings."""

import json
import os
import tempfile
import unittest
from unittest import mock

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PyQt5.QtCore import QPoint, Qt  # noqa: E402
from PyQt5.QtTest import QTest  # noqa: E402
from PyQt5.QtWidgets import QApplication, QSystemTrayIcon  # noqa: E402

import gamma  # noqa: E402
import nightlight  # noqa: E402
import settings  # noqa: E402

qt = QApplication.instance() or QApplication([])


class FakeScreen:
    def __init__(self):
        self.kelvin, self.writes, self.screens = gamma.NEUTRAL, 0, 1

    def apply(self, kelvin, only_if_changed=False):
        if not (only_if_changed and kelvin == self.kelvin):
            self.kelvin, self.writes = kelvin, self.writes + 1
        return self.screens, self.screens


class Colours(unittest.TestCase):
    def test_neutral_is_untouched(self):
        red, green, blue = gamma.ramps(1024, gamma.NEUTRAL)
        self.assertEqual(red, green)
        self.assertEqual(green, blue)
        self.assertEqual((red[0], red[-1]), (0, 65535))

    def test_warmer_means_less_blue(self):
        blues = [gamma.white_point(k)[2] for k in range(2000, 6501, 50)]
        self.assertEqual(blues, sorted(blues))
        self.assertEqual(gamma.white_point(2000)[0], 1.0)

    def test_ramps_stay_in_range_and_rise(self):
        for kelvin in (-5, 2000, 3333, 6500, 99999):
            for channel in gamma.ramps(256, kelvin):
                self.assertEqual(channel, sorted(channel))
                self.assertTrue(0 <= channel[0] and channel[-1] <= 65535)

    def test_percent_round_trip(self):
        for percent in range(101):
            self.assertLessEqual(abs(settings.to_percent(settings.to_kelvin(percent)) - percent), 1)
        self.assertEqual((settings.to_kelvin(0), settings.to_kelvin(100)), (6500, 2000))


class Saved(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = os.path.join(folder.name, "a", "settings.json")

    def test_round_trip(self):
        settings.save({"on": True, "kelvin": 3200}, self.path)
        self.assertEqual(settings.load(self.path), {"on": True, "kelvin": 3200})

    def test_damaged_files_give_defaults(self):
        self.assertEqual(settings.load(self.path), settings.DEFAULTS)
        os.makedirs(os.path.dirname(self.path))
        for text in ("", "{", "[1]", '{"on": "yes", "kelvin": "warm"}', '{"kelvin": NaN}',
                     '{"kelvin": true}', '{"kelvin": Infinity}'):
            with open(self.path, "w") as f:
                f.write(text)
            self.assertEqual(settings.load(self.path), settings.DEFAULTS, text)
        with open(self.path, "w") as f:
            json.dump({"kelvin": 10}, f)
        self.assertEqual(settings.load(self.path)["kelvin"], 2000)

    def test_autostart(self):
        settings.set_autostart(True, self.path)
        with open(self.path) as f:
            self.assertIn("--hidden", f.read())
        settings.set_autostart(False, self.path)
        settings.set_autostart(False, self.path)
        self.assertFalse(os.path.exists(self.path))


class Entries(unittest.TestCase):
    def test_switched_off_in_session_settings(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "night-light.desktop")
            settings.set_autostart(True, path)
            self.assertTrue(settings.autostart_enabled(path))
            with open(path, "a") as f:
                f.write("Hidden=true\n")
            self.assertFalse(settings.autostart_enabled(path))

    def test_awkward_paths_are_escaped(self):
        self.assertEqual(settings.quoted('/a "b" $c 5%'), '/a \\\\"b\\\\" \\\\$c 5%%')


class Behaviour(unittest.TestCase):
    def setUp(self):
        self.saved = []
        for target, value in (("settings.load", lambda: dict(settings.DEFAULTS)),
                              ("settings.save", lambda values: self.saved.append(dict(values))),
                              ("settings.autostart_enabled", lambda: False),
                              ("settings.set_autostart", mock.Mock())):
            patcher = mock.patch(target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.screen = FakeScreen()
        self.app = nightlight.App(self.screen)
        self.addCleanup(self.app.keeper.stop)
        self.window = self.app.window

    def test_switch_turns_on_and_back_off(self):
        self.window.switch.click()
        self.assertEqual(self.screen.kelvin, 4000)
        self.assertTrue(self.window.switch.isChecked())
        self.window.switch.click()
        self.assertEqual(self.screen.kelvin, gamma.NEUTRAL)
        self.assertFalse(self.window.switch.isChecked())
        self.assertFalse(self.saved[-1]["on"])

    def test_slider_turns_on_and_applies(self):
        self.window.slider.setValue(100)
        self.assertEqual(self.screen.kelvin, 2000)
        self.assertTrue(self.window.switch.isChecked())
        self.assertEqual(self.window.slider.value(), 100)

    def test_every_slider_position_stays_put(self):
        for percent in range(101):
            self.window.slider.setValue(percent)
            self.assertEqual(self.window.slider.value(), percent)

    def test_click_on_track_jumps_there(self):
        self.app.show()
        slider = self.window.slider
        right = QPoint(slider.width() - 1, slider.height() // 2)
        QTest.mouseClick(slider, Qt.LeftButton, Qt.NoModifier, right)
        self.assertEqual(slider.value(), 100)
        self.assertEqual(self.screen.kelvin, 2000)
        QTest.mouseClick(slider, Qt.LeftButton, Qt.NoModifier, QPoint(1, slider.height() // 2))
        self.assertEqual(slider.value(), 0)
        self.window.hide()

    def test_presets(self):
        for name, kelvin in nightlight.PRESETS:
            self.window.presets[kelvin].click()
            self.assertEqual(self.screen.kelvin, kelvin, name)
            self.assertEqual([k for k, b in self.window.presets.items() if b.isChecked()], [kelvin])
            self.window.presets[kelvin].click()  # a second click must not un-highlight it
            self.assertTrue(self.window.presets[kelvin].isChecked())

    def test_keeper_repairs_only_while_on(self):
        self.screen.kelvin = 3000  # someone else changed the screen
        self.app.keep()
        self.assertEqual(self.screen.kelvin, 3000)
        self.app.toggle()
        self.screen.kelvin = gamma.NEUTRAL  # e.g. after screen sleep
        self.app.keep()
        self.assertEqual(self.screen.kelvin, 4000)

    def test_quit_restores_but_remembers(self):
        self.app.toggle()
        with mock.patch.object(QApplication, "quit"):
            self.app.quit()
        self.assertEqual(self.screen.kelvin, gamma.NEUTRAL)
        self.assertTrue(self.saved[-1]["on"])

    def test_off_leaves_the_screen_alone(self):
        self.assertEqual(self.screen.writes, 0)
        with mock.patch.object(QApplication, "quit"):
            self.app.quit()
        self.assertEqual(self.screen.writes, 0)

    def test_save_error_survives_the_colour_check(self):
        self.app.toggle()
        with mock.patch("settings.save", side_effect=OSError(28, "No space left")):
            self.app.save()
        self.app.keep()
        self.assertIn("Could not save", self.window.hint.text())
        self.app.save()
        self.assertNotIn("Could not save", self.window.hint.text())

    def test_quit_with_nothing_running_clears_the_tint(self):
        screen = FakeScreen()
        screen.kelvin = 3000
        with mock.patch.object(nightlight, "Screen", return_value=screen), \
                mock.patch.object(nightlight, "QApplication"), \
                mock.patch.object(nightlight.QLockFile, "tryLock", return_value=True):
            self.assertEqual(nightlight.main(["nightlight.py", "--quit"]), 0)
        self.assertEqual(screen.kelvin, gamma.NEUTRAL)

    def test_failure_is_shown(self):
        self.screen.screens = 0
        self.app.toggle()
        self.assertIn("Could not", self.window.hint.text())

    def test_closing_hides(self):
        with mock.patch.object(QSystemTrayIcon, "isSystemTrayAvailable", return_value=True):
            self.window.hide_on_close = lambda: True
            self.app.show()
            self.window.close()
        self.assertFalse(self.window.isVisible())


if __name__ == "__main__":
    unittest.main()
