#!/usr/bin/env python3
"""Headless end-to-end check of GuestView.m using the built-in address field.

Use the same executable, read-only guest framebuffer, mouse-coordinate
conversion, and touch stream as interactive mode. The --check branch stops
before NSApplication starts. No window is opened.
"""
from pathlib import Path
import tempfile
from types import SimpleNamespace

import run_isolated as sim


def main():
    folder = Path(tempfile.mkdtemp(dir=sim.HERE, prefix="view-test-"))
    print("Results:", folder)
    args = SimpleNamespace(
        repo=Path.home() / "Developer/VioletOS", app=Path("/Applications/Violet Agent.app"),
        initfs=None, accel="tcg", bundle=None, name=None, title=None,
        fixture_bundle=None, launch="ladybird", start_url=None, transient=False,
        tap=None, tap_delay=2, expect="ladybird: loaded about:home", seconds=4, resume=False, checkpoint=None,
        view=True)

    def check(mon, folder, temp):
        if mon.telemetry()["foreground"] != "ladybird":
            raise RuntimeError("Guest browser shell not ready")
        tail = sim.FRAME + sim.WIDTH * sim.HEIGHT * 4
        if mon.word(tail) != 0x54524944:
            raise RuntimeError("Stock guest did not publish a framebuffer change counter")
        sequence, seen = mon.word(tail+12), mon.word(tail+16)
        lower = sim.FRAME + 1100 * sim.WIDTH * 4
        before = mon.mem[lower:lower+300*sim.WIDTH*4]
        sim.run_viewer(mon, folder, temp, check=True)
        mon.wait(2)
        sim.dump_frame(mon.mem, folder / "viewer-tap.png")
        after = mon.mem[lower:lower+300*sim.WIDTH*4]
        if sum(a != b for a,b in zip(before, after)) < len(before) // 10:
            raise RuntimeError("No keyboard response to test tap on guest address field")
        updated = mon.word(tail+12)
        if updated == sequence or mon.word(tail+16) != seen:
            raise RuntimeError("Expected a new framebuffer sequence without a viewer acknowledgement")
        print(f"Guest framebuffer sequence {sequence} -> {updated}. Read-only acknowledgement {seen} unchanged.")

    report = {}
    with tempfile.TemporaryDirectory(dir=sim.HERE, prefix="temporary-") as d:
        sim.start(args, folder, report, Path(d), viewer=check)
    print("Headless viewer check passed. Review screen.png and viewer-tap.png.")


if __name__ == "__main__":
    main()
