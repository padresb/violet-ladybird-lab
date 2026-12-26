"""Interact with the foreground app in one disposable test guest over stdin."""
import json
import select
import sys
import time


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

    print("Commands: frame, tap X Y, quit. Idle timeout 15 min.", flush=True)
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
        elif len(cmd) == 3 and cmd[0]=="tap" and all(s.isdecimal() and len(s)<=4 for s in cmd[1:]):
            x, y = map(int, cmd[1:])
            live = mon.telemetry()
            if (live["pid"]!=pid or live["mode"]!="app" or live["paired"] or
                    not (0<=x<720 and 0<=y<1600)):
                print("Input refused. Check foreground app, prompt or bounds.", flush=True)
                continue
            mon.tap(x,y)
            mon.wait(2)
            snapshot(f"tap {x} {y}")
        else:
            print("Expected frame, tap X Y, or quit.", flush=True)
            continue
        inactivity = time.monotonic() + 900
    report["last"] = mon.telemetry()
    report.update(mon.processes())
    if report["last"]["pid"] != pid or report["last"]["mode"] != "app":
        raise RuntimeError("Foreground app lost while observing")
