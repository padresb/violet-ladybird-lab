#!/usr/bin/env python3
"""Boot a disposable VioletOS AArch64 emulator and optionally install a VBDL1 app.

Only the OS build and emulator executable are read from the installed app.
The disk, device identity, RAM and application state belong to this run.
The default run is headless. Optional --view mirrors the guest scanout.
No normal Preview, pairing, VioletGlass or network relay is used.
"""
import argparse
import ctypes
import hashlib
import json
import math
import mmap
import os
from pathlib import Path
import re
import secrets
import signal
import struct
import subprocess
import sys
import tempfile
import time
import zlib

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
MIB = 1 << 20
FRAME = 0x79450000 - 0x40000000
CONTROL, GUEST, EVENTS, LOG, REPLY, COMMAND = (
    0x9124000, 0x9128000, 0x9129000, 0x9130000, 0x9138000, 0x9140000)
VSHM = 0x4d485356
BULK, BULK_SIZE = 0x9150000, 256 * 1024
WIDTH, HEIGHT = 720, 1600


class Shutdown:
    """Defer cancellation to safe points outside Popen and cleanup."""
    def __init__(self, interactive):
        self.parent = os.getppid() if interactive else None
        self.signum = None

    def request(self, signum, frame):
        if self.signum is None:
            self.signum = signum

    def __enter__(self):
        self.previous = {sig: signal.signal(sig, self.request)
                         for sig in (signal.SIGHUP, signal.SIGTERM, signal.SIGINT)}
        return self

    def __exit__(self, *args):
        for sig, handler in self.previous.items():
            signal.signal(sig, handler)

    def check(self):
        # The capacity launcher may itself have been closed by Terminal.
        if self.parent is not None and os.getppid() != self.parent:
            self.request(signal.SIGHUP, None)
        if self.signum:
            raise InterruptedError("Simulator cancelled")


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(MIB), b""):
            h.update(chunk)
    return h.hexdigest()


def dump_frame(memory, path):
    """Lossless screenshot of the emulator's own BGRA scanout, without scaling."""
    def block(kind, data):
        return (struct.pack(">I", len(data)) + kind + data +
                struct.pack(">I", zlib.crc32(kind + data)))
    bgra = memory[FRAME:FRAME + WIDTH * HEIGHT * 4]
    rgb = bytearray(WIDTH * HEIGHT * 3)
    rgb[0::3], rgb[1::3], rgb[2::3] = bgra[2::4], bgra[1::4], bgra[0::4]
    rows = b"".join(b"\0" + rgb[i:i+WIDTH*3] for i in range(0, len(rgb), WIDTH*3))
    png = (b"\x89PNG\r\n\x1a\n" +
           block(b"IHDR", struct.pack(">IIBBBBB", WIDTH, HEIGHT, 8, 2, 0, 0, 0)) +
           block(b"IDAT", zlib.compress(rows, 4)) + block(b"IEND", b""))
    path.write_bytes(png)
    return hashlib.sha256(png).hexdigest()


class Monitor:
    """Violet's QEMU-only shared command ring (runtime/open/shm_ring.rs)."""
    def __init__(self, memory, process, log, session, shutdown=None):
        self.mem, self.proc, self.log = memory, process, log
        self.session, self.last_log, self.head = session, 0, 0
        self.shutdown = shutdown
        self.text = ""
        self.bulk_head = 0

    def word(self, addr):
        return struct.unpack_from("<I", self.mem, addr)[0]

    def collect(self):
        if self.shutdown:
            self.shutdown.check()
        end = struct.unpack_from("<Q", self.mem, GUEST + 0x28)[0]
        if end != self.last_log:
            src = max(self.last_log, end - 32768)
            if src > self.last_log:
                self.log.write(b"\n[host] skipped overwritten log lines\n")
            while src < end:
                p = LOG + src % 32768
                n = min(end - src, LOG + 32768 - p)
                data = self.mem[p:p+n]
                self.text = (self.text + data.decode("utf-8", "replace"))[-65536:]
                self.log.write(data)
                src += n
            self.log.flush()
            self.last_log = end
        if self.proc.poll() is not None:
            raise RuntimeError(f"QEMU exited ({self.proc.returncode}). Check serial.log.")

    def until(self, predicate, seconds, why):
        deadline = time.monotonic() + seconds
        while True:
            self.collect()
            if predicate():
                return
            if time.monotonic() >= deadline:
                raise TimeoutError(why)
            time.sleep(.002)

    def wait(self, seconds):
        end = time.monotonic() + seconds
        self.until(lambda: time.monotonic() >= end, seconds + 1, "settle")

    def tap(self, x, y):
        # The same 6-byte events as tools/run.py and targets/qemu/test_ladybird.py.
        stream = self.proc.stdin
        stream.write(bytes((9, x >> 4, y >> 4, ((x & 15) << 4) | (y & 15), 1, 1)))
        stream.flush()
        self.wait(.15)
        stream.write(bytes(6))
        stream.flush()

    def telemetry(self):
        def string(offset):
            return self.mem[GUEST + offset:GUEST + offset + 32].split(b"\0")[0].decode(errors="replace")
        for _ in range(200):
            seq = self.word(GUEST + 0x80)
            flags = self.word(GUEST + 0x84)
            data = {"foreground": string(0xa0), "mode": string(0xc0),
                    "paired": bool(flags & 64), "frames": self.word(GUEST + 0x94),
                    "pid": self.word(GUEST + 0x88), "running": self.word(GUEST + 0x8c)}
            if seq % 2 == 0 and self.word(GUEST + 0x80) == seq:
                return data
            time.sleep(.001)
        raise RuntimeError("Unstable guest telemetry")

    def processes(self):
        # Read-only DEV queries supported by the ARM64 guest command ring.
        return {"running_paths": self.request(19, "running").decode().split(),
                "slots": self.request(19, "memory").decode().strip()}

    def request(self, op, text, arg0=0, bulk=b''):
        # Single synchronous producer and at most one pending request.
        data = text if isinstance(text, bytes) else text.encode()
        if len(data) > 484:
            raise ValueError("VSHM text too long")
        start = self.word(GUEST + 0x1c)
        pos = COMMAND + (self.head % 128) * 512
        self.head += 1
        bulk_start = self.bulk_head
        if bulk:
            if len(bulk) > BULK_SIZE or struct.unpack_from("<Q", self.mem, GUEST + 0x20)[0] != bulk_start:
                raise RuntimeError("Bulk buffer not ready")
            a = BULK + bulk_start % BULK_SIZE
            cut = min(len(bulk), BULK + BULK_SIZE - a)
            self.mem[a:a+cut] = bulk[:cut]
            self.mem[BULK:BULK+len(bulk)-cut] = bulk[cut:]
            self.bulk_head += len(bulk)
            struct.pack_into("<Q", self.mem, CONTROL + 0x18, self.bulk_head)
        struct.pack_into("<IHHIIQHH484s", self.mem, pos,
                         self.head, op, 0, arg0, len(bulk), bulk_start, len(data), 0, data)
        self.mem.flush(COMMAND, 65536)
        # Publish the command with a single aligned write; pack_into can briefly
        # clear its destination, which looks like a different cursor to the guest.
        ctypes.c_uint32.from_buffer(self.mem, CONTROL + 0x10).value = self.head
        ctypes.c_uint32.from_buffer(self.mem, CONTROL + 0x14).value = self.head
        self.until(lambda: self.word(GUEST + 0x1c) > start, 90, "Guest request timeout")
        pos = EVENTS + (start % 64) * 256
        seq, kind, flags, req, status, n, _, _, size = struct.unpack_from("<IHHIiIIQH", self.mem, pos)
        if (seq, kind, req) != (start + 1, 1, self.head):
            raise ValueError("Unexpected VSHM reply")
        data = self.mem[REPLY:REPLY+min(n,32768)] if flags & 1 else self.mem[pos+36:pos+36+min(size,220)]
        if status:
            raise RuntimeError(f"Guest request {op} refused ({status}): {data!r}")
        return data if op in (14, 19) else json.loads(data)


def install(mon, bundle, name, title, report):
    size = bundle.stat().st_size
    with bundle.open("rb") as f:
        if not 64 <= size <= 512 * MIB or f.read(8) != b"VBDL1\0\0\0":
            raise ValueError("Expected a VioletOS VBDL1 bundle (max 512 MiB)")
    report.update(bundle_sha256=digest(bundle), bundle_bytes=size)
    tick = time.monotonic()
    next_print = 0
    def progress(done, total):
        nonlocal next_print
        mon.collect()
        if done >= next_print:
            print(f"Transfer {done:,}/{total:,}", flush=True)
            next_print = done + 16 * MIB
    mon.request(9, name + "\0" + (title or name), size)
    sent = 0
    with bundle.open("rb") as source:
        for chunk in iter(lambda: source.read(65536), b""):
            mon.request(10, "", sent, chunk)
            sent += len(chunk)
            progress(sent, size)
    commit = mon.request(11, bytes.fromhex(report["bundle_sha256"]), size)
    if commit["bytes"] != size or not commit["ok"]:
        raise RuntimeError("Failed to commit entire bundle")
    report["commit"] = commit
    report["install_seconds"] = round(time.monotonic() - tick, 3)
    report["installed"] = True


def network_prompt(mon, name, report):
    """Match the wording of the guest's system prompt and the requesting app."""
    state = mon.telemetry()
    pid = report["launch"]["pid"]
    if (not pid or state["pid"] != pid or state["mode"] != "prompt" or state["paired"]
            or f"[open] policy: {name} (pid {pid}) may not use net (asking)" not in mon.text):
        return False
    # Exact RGB signature of 'USE THE INTERNET' in Violet's default system UI.
    # Unknown prompts, layouts or versions stop and leave the PNG for review.
    pixels = b"".join(mon.mem[FRAME + 4*(y*WIDTH+180):FRAME + 4*(y*WIDTH+540)]
                      for y in range(776, 806))
    rgb = bytearray(len(pixels)//4 * 3)
    rgb[0::3], rgb[1::3], rgb[2::3] = pixels[2::4], pixels[1::4], pixels[0::4]
    return hashlib.sha256(rgb).hexdigest() == "c880331ce4f016a05bab1747df70211e3975d23082cb9955d4a362bccf703260"


def observe(mon, folder, name, report, seconds, marker=None, fixture=False, checkpoint=None, dashboard=None):
    started = time.monotonic()
    end = started + seconds
    due = checkpoint
    if dashboard:
        if __package__:
            from .dashboard import visible
        else:
            from dashboard import visible
        sample_at = 5
        matched = False
    while time.monotonic() < end:
        mon.collect()
        if marker and marker in mon.text:
            return
        state = mon.telemetry()
        elapsed = time.monotonic() - started
        if dashboard and elapsed >= sample_at:
            sample_at = elapsed + 1
            found = (state["mode"] == "app" and not state["paired"] and state["foreground"] == name
                     and state["pid"] == report["launch"]["pid"]
                     and visible(mon.mem, FRAME, dashboard == "browser"))
            if found and matched:
                report["dashboard_visible_seconds"] = round(elapsed, 3)
                print(f"Dashboard controls visible after {elapsed:.1f}s", flush=True)
                return
            matched = found
        if due and elapsed >= due:
            saved = report.setdefault("checkpoints", [])
            path = folder / f"checkpoint-{len(saved)+1:03d}.png"
            entry = {"seconds": round(elapsed, 3), "telemetry": state, "file": path.name,
                     "png_sha256": dump_frame(mon.mem, path)}
            entry.update(mon.processes())
            saved.append(entry)
            with (folder / "checkpoints.jsonl").open("a") as events:
                events.write(json.dumps(entry) + "\n")
            due = (math.floor(elapsed / checkpoint) + 1) * checkpoint
        if state["mode"] == "prompt":
            mon.wait(.85)
            path = folder / f"{name}-prompt.png"
            report["prompt_png_sha256"] = dump_frame(mon.mem, path)
            if fixture and not report.get("network_tap") and network_prompt(mon, name, report):
                print("Guest loopback permission for", name, flush=True)
                mon.tap(510, 965)
                mon.until(lambda: mon.telemetry()["mode"] != "prompt", 5, "Guest network prompt stayed open")
                report["network_tap"] = True
                continue
            raise RuntimeError(f"Guest permission prompt. Review {path}")
        time.sleep(.02)
    if dashboard:
        dump_frame(mon.mem, folder / "dashboard-timeout.png")
        raise TimeoutError("Dashboard controls did not appear. See dashboard-timeout.png and runtime.log.")
    if marker:
        raise TimeoutError(f"Missing guest marker: {marker}")


def run_viewer(mon, folder, temp, check=False):
    """Read the guest's pixels and send taps to its serial input. No web APIs."""
    if not check:
        print("Opening the isolated guest. Close its window to finish.", flush=True)
    viewer = temp / "guest-view"
    subprocess.run(["/usr/bin/clang", "-fobjc-arc", "-O2", "-Wall", "-Wextra",
                    "-framework", "AppKit", "-framework", "CoreGraphics",
                    HERE / "GuestView.m", "-o", viewer], check=True)
    mon.collect()
    with (folder / "viewer.log").open("xb") as log, (temp / "ram").open("rb") as ram:
        cmd = [viewer, str(ram.fileno()), str(FRAME)] + (["--check"] if check else [])
        child = subprocess.Popen(cmd, pass_fds=(ram.fileno(),), stdin=subprocess.DEVNULL,
                                 stdout=mon.proc.stdin, stderr=log)
        try:
            while child.poll() is None:
                mon.collect()
                time.sleep(.025)
            if child.returncode == 8:
                raise SystemExit("No active display. Open the simulator launcher in Finder on your Mac.")
            if child.returncode:
                raise RuntimeError(f"Viewer exited ({child.returncode}). Check viewer.log.")
        finally:
            if child.poll() is None:
                import run
                run.finish(child)


def start(args, folder, report, temp, viewer=run_viewer, shutdown=None):
    # No state or endpoints are inherited from a development session.
    for key in list(os.environ):
        if key.startswith("VIOLET_"):
            del os.environ[key]
    os.environ["VIOLET_NETWORKS"] = "[]"
    sys.path.insert(0, str(args.repo.resolve() / "tools"))
    import run
    image = args.app / "Contents/Resources/Emulator/image"
    executable = args.app / "Contents/Helpers/emulator/qemu-system-aarch64"
    os.environ["PATH"] = str(executable.resolve().parent) + os.pathsep + os.environ["PATH"]
    initfs = (args.initfs or image / "initfs.cpio").resolve(strict=True)
    if not 0 < initfs.stat().st_size <= 96 * MIB:
        raise ValueError("Expected an initfs up to 96 MiB")
    boot = temp / "image"
    boot.mkdir()
    for asset in ["qemu64.bin", "qemu64.json"]:
        (boot / asset).symlink_to((image / asset).resolve(strict=True))
    (boot / "initfs.cpio").symlink_to(initfs)
    report.update(initfs_sha256=digest(initfs), kernel_sha256=digest(boot / "qemu64.bin"),
                  accel=args.accel, arch="aarch64", glass=False, net_relay=False,
                  disk="fresh disposable 1 GiB")
    ram, disk = temp / "ram", temp / "disk"
    for path in [ram, disk]:
        with path.open("xb") as stream:
            stream.truncate(1024 * MIB)
    session = secrets.randbits(31) + 1
    with ram.open("r+b") as stream, mmap.mmap(stream.fileno(), 0) as memory:
        struct.pack_into("<III", memory, CONTROL, VSHM, 1, session)
        cmd = run.machine(image=boot, disk=disk, arch="aarch64", accel=args.accel)
        actual = cmd[cmd.index("-accel")+1]
        if actual not in ("tcg", "hvf") or (args.accel != "auto" and actual != args.accel):
            raise RuntimeError("Unexpected CPU accelerator")
        report.update(requested_accel=args.accel, accel=actual)
        print(f"CPU acceleration: {actual}", flush=True)
        (folder / "acceleration.txt").write_text(actual + "\n")
        if [cmd[i+1] for i, s in enumerate(cmd) if s == "-netdev"] != ["user,id=wifi,restrict=on"]:
            raise RuntimeError("Expected one restricted network interface")
        cmd[0] = str(executable)
        cmd += ["-object", f"memory-backend-file,id=ram,size=1G,mem-path={str(ram).replace(',', ',,')},share=on",
                "-machine", "memory-backend=ram", "-serial", "stdio"]
        with (folder / "serial.log").open("xb") as uart, (folder / "runtime.log").open("xb") as log:
            t0 = time.monotonic()
            if shutdown:
                shutdown.check()
            guest = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=uart, stderr=subprocess.STDOUT)
            try:
                mon = Monitor(memory, guest, log, session, shutdown)
                mon.until(lambda: mon.word(GUEST + 8) == session and "home: ready" in mon.text,
                          90, "Home did not become ready")
                report["ready_seconds"] = round(time.monotonic() - t0, 3)
                report["verified_boot"] = b"VioletOS loader: verified boot" in (folder / "serial.log").read_bytes()
                if not report["verified_boot"]:
                    raise RuntimeError("No verified boot confirmation in serial log")
                mon.wait(.6)
                report["home"] = mon.telemetry()
                if report["home"]["paired"]:
                    raise RuntimeError("Expected fresh unpaired guest")
                report["home_png_sha256"] = dump_frame(memory, folder / "home.png")
                print(f"Boot in {report['ready_seconds']}s", report["home"], flush=True)
                if args.fixture_bundle:
                    fixture = report["fixture"] = {}
                    install(mon, args.fixture_bundle, "hademo", "HA Demo", fixture)
                    fixture["launch"] = mon.request(5, "hademo")
                    observe(mon, folder, "hademo", fixture, 30, "hademo ready on 127.0.0.1:8123", fixture=True)
                    fixture["ready"] = mon.telemetry()
                    print("Guest fixture ready", fixture["ready"], flush=True)
                if args.bundle:
                    install(mon, args.bundle, args.name, args.title, report)
                    if args.start_url:
                        data = (args.start_url + "\n").encode()
                        rel = f"{args.name}/start-url"
                        report["start_url_sha256"] = hashlib.sha256(data).hexdigest()
                        for pos in range(0, len(data), 65536):
                            mon.request(13, rel, pos, data[pos:pos+65536])
                        mon.request(13, rel, len(data))
                        for pos in range(0, len(data), 32768):
                            if mon.request(14, rel, pos) != data[pos:pos+32768]:
                                raise RuntimeError("Guest start-url readback mismatch")
                        report["start_url_verified"] = True
                if args.bundle or args.launch:
                    app = args.name if args.bundle else args.launch
                    # The regular running count omits processes prewarmed behind Home.
                    report["slots_before_launch"] = mon.request(19, "memory").decode().strip()
                    print("Guest slots", report["slots_before_launch"], flush=True)
                    log_start = log.tell()
                    report["launch"] = mon.request(5, app)
                    print("Launch", report["launch"], flush=True)
                    observe(mon, folder, app, report, args.seconds, fixture=bool(args.fixture_bundle),
                            checkpoint=args.checkpoint, dashboard=getattr(args, "wait_dashboard", None))
                    if getattr(args, "test_drawer", False):
                        from dashboard import drawer_test
                        drawer_test(mon, FRAME, report, args.wait_dashboard == 'browser')
                        (folder/"timing.json").write_text(json.dumps(report["drawer_test"], indent=2))
                    report["last"] = mon.telemetry()
                    report["screen_png_sha256"] = dump_frame(memory, folder / "screen.png")
                    report.update(mon.processes())
                    if args.tap:
                        report["taps"] = []
                        for i, (x, y) in enumerate(args.tap, 1):
                            active = mon.telemetry()
                            if active["mode"] != "app" or active["pid"] != report["launch"]["pid"]:
                                raise RuntimeError("Tap cancelled: expected active app without system prompts")
                            mon.tap(x, y)
                            observe(mon, folder, app, report, args.tap_delay, fixture=bool(args.fixture_bundle))
                            sha = dump_frame(memory, folder / f"tap-{i}.png")
                            report["taps"].append({"x": x, "y": y, "png_sha256": sha, "telemetry": mon.telemetry()})
                        report["last"] = mon.telemetry()
                    pid = report["launch"]["pid"]
                    if not args.transient and (report["last"]["pid"] != pid or report["last"]["mode"] != "app"):
                        raise RuntimeError("App no longer in foreground. Check runtime.log.")
                    if args.resume:
                        mon.request(6, "")
                        mon.until(lambda: mon.telemetry()["mode"] == "home", 10, "Failed to return Home")
                        mon.wait(1)
                        report["background"] = mon.telemetry()
                        report["resume"] = mon.request(5, app)
                        if not report["resume"]["already_running"] or report["resume"]["pid"] != pid:
                            raise RuntimeError("App was restarted instead of resumed")
                        observe(mon, folder, app, report, args.tap_delay, fixture=bool(args.fixture_bundle))
                        report["resumed_png_sha256"] = dump_frame(memory, folder / "resumed.png")
                        report["last"] = mon.telemetry()
                        if report["last"]["mode"] != "app" or report["last"]["pid"] != pid:
                            raise RuntimeError("Resumed app lost focus")
                    if getattr(args, "console", False):
                        from console_guest import interact
                        interact(mon, folder, report, dump_frame)
                    emitted = (folder / "runtime.log").read_bytes()[log_start:].decode(errors="replace")
                    if args.expect:
                        report["expected_marker"] = args.expect
                    if args.expect and args.expect not in emitted:
                        raise RuntimeError(f"Expected guest log marker missing: {args.expect}")
                    if args.transient:
                        if f"(pid {pid}) exited with status 0 " not in emitted:
                            raise RuntimeError("Transient app did not exit successfully")
                        report["exit_status"] = 0
                if args.view or report.get("open_viewer"):
                    viewer(mon, folder, temp)
                    report["viewer_closed"] = True
                mon.collect()
            finally:
                try:
                    guest.stdin.close()
                finally:
                    run.finish(guest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path.home() / "Developer/VioletOS")
    parser.add_argument("--app", type=Path, default=Path("/Applications/Violet Agent.app"))
    parser.add_argument("--initfs", type=Path, help="Use a separate initfs.cpio with the installed kernel")
    parser.add_argument("--accel", choices=("tcg", "hvf", "auto"), default="tcg")
    g = parser.add_mutually_exclusive_group()
    g.add_argument("--bundle", type=Path, help="Install this VBDL1 and launch it")
    g.add_argument("--launch", help="Launch a built-in app by name")
    parser.add_argument("--fixture-bundle", "--fixture", type=Path,
                        help="First install and launch a guest-only hademo server at 127.0.0.1:8123")
    parser.add_argument("--name", default="ladybird-web", help="Installed app name")
    parser.add_argument("--title", help="Installed app title")
    parser.add_argument("--seconds", type=float, default=3, help="Guest observation time after launch")
    parser.add_argument("--wait-dashboard", choices=["dashboard", "browser"],
                        help="Wait up to --seconds for the pinned demo controls before opening the viewer")
    parser.add_argument("--test-drawer", action="store_true",
                        help="Time opening and closing the offline navigation drawer twice")
    parser.add_argument("--checkpoint", type=float, metavar="N",
                        help="Save guest PNG and live telemetry every N seconds while observing startup")
    urls = parser.add_mutually_exclusive_group()
    urls.add_argument("--start-url", help="Write an offline URL in the guest start-url file")
    urls.add_argument("--start-url-file", type=Path, help="Read a single offline URL from this text file")
    parser.add_argument("--tap", nargs=2, action="append", type=int, metavar=("X", "Y"),
                        help="Tap on the guest display after screenshot, repeat as needed")
    parser.add_argument("--tap-delay", type=float, default=2, help="Seconds to wait after each tap")
    parser.add_argument("--resume", action="store_true", help="Go Home, resume the same PID and capture its screen")
    parser.add_argument("--console", action="store_true",
                        help="Capture frames, send taps or drags, or switch to the live viewer from stdin")
    parser.add_argument("--view", action="store_true",
                        help="After the checks, show guest pixels and forward clicks and drags until closed")
    parser.add_argument("--transient", action="store_true", help="Allow a test program to return to Home after printing the marker")
    parser.add_argument("--expect", help="Require this guest log marker")
    parser.add_argument("--out", type=Path, help="New results directory. Defaults to a unique local run.")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,11}", args.name) or (args.launch and not re.fullmatch(r"[a-z][a-z0-9_-]{0,11}", args.launch)):
        parser.error("Invalid guest app name")
    if args.transient and not args.expect:
        parser.error("--transient requires --expect")
    if args.expect and not (args.bundle or args.launch):
        parser.error("--expect requires an application")
    if args.console and (args.view or args.transient or not (args.bundle or args.launch)):
        parser.error("--console requires an interactive app without --view or --transient")
    if args.resume and (args.transient or not (args.bundle or args.launch)):
        parser.error("--resume requires an interactive application")
    if args.wait_dashboard and not (args.name == "ladybird-web" and args.fixture_bundle and args.bundle):
        parser.error("--wait-dashboard requires a demo fixture and the full browser")
    if args.test_drawer and not args.wait_dashboard:
        parser.error("--test-drawer requires --wait-dashboard")
    if not all(math.isfinite(n) and n > 0 for n in [args.seconds, args.tap_delay]):
        parser.error("Expected finite positive wait times")
    if args.checkpoint is not None and (not (args.bundle or args.launch)
                                        or not 0.25 <= args.checkpoint < args.seconds):
        parser.error("--checkpoint requires an app and an interval from 0.25 to under --seconds")
    if args.title and not re.fullmatch(r"[\w -]{1,40}", args.title):
        parser.error("Invalid title")
    if args.start_url_file:
        args.start_url = args.start_url_file.read_text(encoding="utf8").strip()
        if not args.start_url:
            parser.error("Empty URL file")
    if args.tap and (not args.launch and not args.bundle or args.transient or any(
            not 0 <= x < WIDTH or not 0 <= y < HEIGHT for x,y in args.tap)):
        parser.error("Tap requires an active application and coordinates within 720 by 1600")
    if args.start_url and any(c in args.start_url for c in "\r\n\0"):
        parser.error("Expected a single line URL")
    if args.fixture_bundle and (not args.bundle or args.name == "hademo"):
        parser.error("--fixture-bundle requires a separate --bundle application")
    urls = ("data:", "about:", "file:///apps/")
    if args.fixture_bundle:
        urls += ("http://127.0.0.1:8123/",)
    if args.start_url and (not args.bundle or not args.start_url.startswith(urls)):
        parser.error("Use an offline URL with --bundle")
    os.umask(0o077)
    if args.out:
        folder = args.out.resolve()
        folder.mkdir(parents=True, exist_ok=False)
    else:
        folder = Path(tempfile.mkdtemp(dir=HERE, prefix="result-"))
    print("Results:", folder, flush=True)
    report = {"success": False}
    with Shutdown(args.view or args.console) as shutdown:
        try:
            def boot():
                with tempfile.TemporaryDirectory(dir=HERE, prefix="temporary-") as d:
                    start(args, folder, report, Path(d).resolve(), shutdown=shutdown)
            try:
                boot()
            except (RuntimeError, TimeoutError) as exc:
                shutdown.check()
                # A single fresh retry only for a failed automatic HVF boot.
                # Never retry policy, verification, install or user-input errors.
                early = str(exc).startswith("QEMU exited (") or str(exc) == "Home did not become ready"
                if not (args.accel == "auto" and report.get("accel") == "hvf"
                        and early and "ready_seconds" not in report):
                    raise
                for name in ("serial.log", "runtime.log", "acceleration.txt"):
                    path = folder / name
                    if path.exists():
                        path.rename(folder / ("hvf-" + name))
                print("Hardware startup failed. Retrying with software emulation.", flush=True)
                report["hvf_startup_failure"] = str(exc)
                args.accel = "tcg"
                try:
                    boot()
                finally:
                    report["requested_accel"] = "auto"
            shutdown.check()
            report["success"] = True
        except (Exception, SystemExit, KeyboardInterrupt) as e:
            if shutdown.signum:
                reason = signal.Signals(shutdown.signum).name
                report.update(cancelled=reason, error=f"Simulator cancelled ({reason})")
                raise SystemExit(128 + shutdown.signum) from None
            report["error"] = str(e)
            raise
        finally:
            (folder / "run.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
