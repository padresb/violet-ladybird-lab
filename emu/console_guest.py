"""Interact with the foreground app in one disposable test guest over stdin."""
import json
import select
import sys
import time


def in_front(mon, pid):
    state = mon.telemetry()
    return state["pid"] == pid and state["mode"] == "app" and not state["paired"]


def drag(mon, pid, x0, y0, x1, y1):
    stream = mon.proc.stdin
    try:
        for i in range(13):
            if not in_front(mon, pid):
                raise RuntimeError("Foreground changed during drag")
            x, y = x0 + (x1-x0)*i//12, y0 + (y1-y0)*i//12
            stream.write(bytes((9, x >> 4, y >> 4, ((x & 15) << 4) | (y & 15), 1, 1)))
            stream.flush()
            mon.wait(.04)
    finally:
        stream.write(bytes(6))
        stream.flush()


def interact(mon, folder, report, capture):
    pid = report["launch"]["pid"]
    samples = report["console"] = []
    start = time.monotonic()

    def snapshot(action):
        path = folder / f"frame-{len(samples):03d}.png"
        entry = {"action":action, "file":path.name, "seconds":round(time.monotonic()-start, 2),
                 "telemetry":mon.telemetry(), "png_sha256":capture(mon.mem, path)}
        entry.update(mon.processes())
        with (folder/"console.jsonl").open("a") as f:
            f.write(json.dumps(entry)+"\n")
        samples.append(entry)
        print(entry, flush=True)

    commands = "frame, tap X Y, drag X Y X Y, view, quit"
    print(f"Commands: {commands}. Idle timeout 15 min.", flush=True)
    inactivity = time.monotonic() + 900
    with (folder/"console.jsonl").open("x"):
        pass
    snapshot("open")
    while time.monotonic() < inactivity:
        mon.collect()
        if not select.select([sys.stdin], [], [], .05)[0]:
            continue
        line = sys.stdin.readline()
        if not line or line.strip() == "quit":
            break
        cmd = line.split()
        if cmd == ["frame"]:
            snapshot("frame")
        elif cmd == ["view"] and in_front(mon, pid):
            snapshot("view")
            report["open_viewer"] = True
            break
        elif (cmd and len(cmd) == {"tap":3, "drag":5}.get(cmd[0])
              and all(s.isdecimal() and len(s)<=4 for s in cmd[1:])):
            coords = list(map(int, cmd[1:]))
            if (not in_front(mon, pid) or any(x >= 720 for x in coords[::2])
                    or any(y >= 1600 for y in coords[1::2])):
                print("Input refused. Check foreground app, prompt or bounds.", flush=True)
                continue
            if cmd[0] == "tap":
                mon.tap(*coords)
            else:
                drag(mon, pid, *coords)
            mon.wait(2)
            snapshot(" ".join(cmd))
        else:
            print(f"Expected {commands}.", flush=True)
            continue
        inactivity = time.monotonic() + 900
    report["last"] = mon.telemetry()
    report.update(mon.processes())
    if report["last"]["pid"] != pid or report["last"]["mode"] != "app":
        raise RuntimeError("Foreground app lost while observing")
