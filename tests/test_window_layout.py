from unittest import TestCase

from client.window_layout import fit_bounds


class WindowLayoutTests(TestCase):
    def test_native_bounds_after_250_percent_scaling(self):
        self.assertEqual(fit_bounds((0, 0, 3840, 2040), 3150, 2050), (345, 16, 3150, 2008))

    def test_negative_monitor_origin_and_top_taskbar(self):
        self.assertEqual(fit_bounds((-1920, 40, 0, 1080), 1260, 820), (-1590, 150, 1260, 820))

    def test_small_monitor_with_left_taskbar(self):
        self.assertEqual(fit_bounds((48, 0, 1024, 600), 1260, 820), (64, 16, 944, 568))
