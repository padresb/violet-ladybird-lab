"""Recognize visible controls in the pinned demo's 360 CSS pixel layout."""


def visible(memory, frame, toolbar):
    """Read the display only. A match never authorizes a tap or a permission."""
    # Next demo button, brightness bar, floor lamp glyph and lamp label.
    regions = (
        (480, 520, 208, 88, "009ac7", 11000),
        (390, 866, 294, 94, "ffc107", 9000),
        (35, 757, 74, 74, "ffa24d", 200),
        (125, 765, 142, 32, "141414", 350),
    )
    if frame < 0 or len(memory) < frame + 720 * 1600 * 4:
        return False
    for x, y, w, h, color, minimum in regions:
        bgr = bytes.fromhex(color)[::-1]
        top = y if toolbar else y - 80
        hits = 0
        for row in range(top, top+h):
            start = frame + 4*(row*720 + x)
            line = memory[start:start+4*w]
            hits += sum(line[i:i+3] == bgr for i in range(0, 4*w, 4))
        if hits < minimum:
            return False
    return True


def drawer_test(mon, frame, report, toolbar):
    """Opt-in test against the pinned demo. Measure page pixels far from touch feedback."""
    import time

    def foreground():
        state = mon.telemetry()
        return (state["pid"] == report["launch"]["pid"] and state["foreground"] == 'ladybird-web'
                and state["mode"] == "app" and not state["paired"])

    def region(x, y, w, h, step=4):
        # One colour channel, sampled every four pixels.
        y += 80 if toolbar else 0
        return b''.join(mon.mem[offset:offset+4*w:4*step] for offset in
                        (frame + 4*(720*i+x) for i in range(y, y+h, step)))

    def clock():
        return time.monotonic_ns() / 1e6

    def measure():
        if not foreground() or not visible(mon.mem, frame, toolbar):
            raise RuntimeError('Expected the pinned demo before timing a gesture')
        aside = region(540, 1020, 150, 200)
        def open_drawer():
            # The Demo item in the open navigation drawer is pale blue.
            return region(35, 213, 420, 45).count(248) > 850
        before = clock()
        mon.tap(54, 205 if toolbar else 125)
        release = clock()
        limit = release + 12000
        first = None
        while clock() < limit:
            mon.collect()
            current = region(540, 1020, 150, 200)
            if first is None and sum(a!=b for a,b in zip(aside, current)) > 300:
                first = clock()
            if first is not None and open_drawer():
                break
            time.sleep(.005)
        else:
            raise RuntimeError('Did not see the drawer in the demo')
        opened = clock()
        mon.wait(.7)
        if not foreground() or not open_drawer():
            raise RuntimeError('Drawer state changed before dismissal')
        mon.tap(630, 585)
        close = clock()
        mon.until(lambda: foreground() and visible(mon.mem, frame, toolbar), 12,
                  'Did not return to the dashboard after the drawer test')
        return dict(hold_ms=round(release-before), first_change_ms=round(first-release),
                    drawer_ms=round(opened-release), return_ms=round(clock()-close))

    report["drawer_test"] = []
    for _ in range(2):
        mon.wait(1)
        sample = measure()
        report["drawer_test"].append(sample)
        print("Drawer timing", sample, flush=True)
