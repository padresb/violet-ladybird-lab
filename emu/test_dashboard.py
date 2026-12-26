#!/usr/bin/env python3
"""Offline checks of the demo detector on synthetic 720 by 1600 BGRA displays."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

if __package__:
    from .dashboard import visible
    from . import run_isolated as sim
else:
    from dashboard import visible
    import run_isolated as sim


SIZE = 720 * 1600 * 4
OFFSET = 4096
# Half-open horizontal and vertical bounds in the browser, BGR bytes, minimum.
MARKS = (
    (480, 688, 520, 608, b'\xc7\x9a\x00', 11000),
    (390, 684, 866, 960, b'\x07\xc1\xff', 9000),
    (35, 109, 757, 831, b'\x4d\xa2\xff', 200),
    (125, 267, 765, 797, b'\x14\x14\x14', 350),
)


def put(data, x, y, pixel, count=1):
    start = OFFSET + (720 * y + x) * 4
    data[start:start + 4 * count] = pixel * count


def display(toolbar, encode=lambda bgr: bgr + b'\xff'):
    data = bytearray(OFFSET + SIZE)
    shift = 0 if toolbar else 80
    for left, right, top, bottom, bgr, count in MARKS:
        # Reach the threshold exactly. Keep the last hit at the far corner.
        rows, rest = divmod(count - 1, right - left)
        for y in range(top, top + rows):
            put(data, left, y - shift, encode(bgr), right - left)
        put(data, left, top + rows - shift, encode(bgr), rest)
        put(data, right - 1, bottom - 1 - shift, encode(bgr))
    return data


class DashboardTests(unittest.TestCase):
    def test_both_layouts_need_the_correct_toolbar_offset(self):
        for toolbar in (True, False):
            with self.subTest(toolbar=toolbar):
                raw = bytes(display(toolbar))
                self.assertTrue(visible(raw, OFFSET, toolbar))
                self.assertTrue(visible(raw[OFFSET:], 0, toolbar))
                self.assertFalse(visible(raw, OFFSET, not toolbar))
                self.assertFalse(visible(raw, 0, toolbar))

    def test_each_region_needs_its_own_minimum(self):
        for toolbar in (True, False):
            shift = 0 if toolbar else 80
            for left, right, top, bottom, bgr, _ in MARKS:
                with self.subTest(toolbar=toolbar, bgr=bgr):
                    data = display(toolbar)
                    put(data, right - 1, bottom - 1 - shift, bytes(4))
                    self.assertFalse(visible(data, OFFSET, toolbar))
                    # All four just-outside pixels must be ignored.
                    for x, y in ((left - 1, top), (right, top), (left, top - 1), (left, bottom)):
                        put(data, x, y - shift, bgr + b'\xff')
                    self.assertFalse(visible(data, OFFSET, toolbar))

    def test_pixel_alignment_order_and_alpha(self):
        self.assertTrue(visible(display(True, lambda bgr: bgr + b'\0'), OFFSET, True))
        self.assertFalse(visible(display(True, lambda bgr: bgr[::-1] + b'\xff'), OFFSET, True))
        self.assertFalse(visible(display(True, lambda bgr: b'\xff' + bgr), OFFSET, True))

    def test_blank_short_or_negative_frame(self):
        self.assertFalse(visible(bytes(SIZE), 0, True))
        raw = display(True)
        self.assertFalse(visible(raw[:-1], OFFSET, True))
        self.assertFalse(visible(raw[OFFSET + 1:], -1, True))


class StartupTests(unittest.TestCase):
    def run_observer(self, states, limit):
        clock = SimpleNamespace(now=0)
        def wait(seconds):
            clock.now += 0.25
        def telemetry():
            state = dict(pid=111, mode='app', foreground='ladybird-web', paired=False)
            state.update(states.get(int(clock.now), {}))
            return state
        mon = SimpleNamespace(mem=display(False), telemetry=telemetry, collect=lambda: None, tap=Mock())
        report = {'launch': {'pid': 111}}
        with TemporaryDirectory() as folder, patch.object(sim, 'FRAME', OFFSET), \
                patch.object(sim.time, 'monotonic', lambda: clock.now), patch.object(sim.time, 'sleep', wait):
            try:
                sim.observe(mon, Path(folder), 'ladybird-web', report, limit, dashboard='dashboard')
            except TimeoutError:
                self.assertTrue((Path(folder) / 'dashboard-timeout.png').is_file())
                raise
            finally:
                mon.tap.assert_not_called()
        return report['dashboard_visible_seconds']

    def test_requires_two_consecutive_observations_of_the_same_guest(self):
        self.assertEqual(self.run_observer({}, 9), 6)
        for change in [dict(pid=112), dict(mode='home'), dict(foreground='other'), dict(paired=True)]:
            with self.subTest(change=change):
                self.assertEqual(self.run_observer({6:change}, 9), 8)

    def test_timeout_saves_an_image_without_a_touch(self):
        with self.assertRaisesRegex(TimeoutError, 'Dashboard controls'):
            self.run_observer({}, 5.5)


if __name__ == '__main__':
    unittest.main()
