#!/usr/bin/env python3
"""Exercise launcher shutdown with three fresh stock guests, without opening a window."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent


def observed_runner():
    import run_isolated as sim
    sim.HERE = Path.cwd()  # Keep temporary guest storage inside this test's own directory.
    (sim.HERE / "GuestView.m").symlink_to(HERE / "GuestView.m")
    spawn = subprocess.Popen

    def observe(command, *args, **kwargs):
        name = Path(command[0]).name
        if name == "guest-view":
            command = [*command, "--check"]
        child = spawn(command, *args, **kwargs)
        if name in ("guest-view", "qemu-system-aarch64"):
            with open("children", "a") as log:
                print(name, child.pid, file=log)
        if name == "guest-view":
            # Interrupt right after spawn, before the caller can enter its try/finally.
            os.kill(os.getpid(), signal.SIGTERM)
        return child

    subprocess.Popen = observe
    sim.main()


def verify(sig, marker, *options):
    with tempfile.TemporaryDirectory(dir=HERE, prefix="cancel-test-") as directory:
        path = Path(directory)
        transcript = path / "transcript"
        cmd = [sys.executable, "-B", str(Path(__file__).resolve()), "--observe",
               "--out", "result", "--seconds", "1", *options]
        with transcript.open("wb") as log, subprocess.Popen(
                cmd, cwd=path, stdin=subprocess.PIPE, stdout=log, stderr=log) as runner:
            try:
                deadline = time.monotonic() + 60
                while marker and marker not in transcript.read_bytes():
                    if runner.poll() is not None or time.monotonic() >= deadline:
                        raise RuntimeError(transcript.read_text())
                    time.sleep(.02)
                if marker:
                    runner.send_signal(sig)
                if runner.wait(timeout=15) != 128 + sig:
                    raise RuntimeError(transcript.read_text())
            finally:
                if runner.poll() is None:
                    runner.terminate()
        result = json.loads((path / "result/run.json").read_text())
        assert result["verified_boot"] and not result["success"] and result["cancelled"] == sig.name
        assert not list(path.glob("temporary-*")), "Guest storage survived shutdown"
        children = dict(line.split() for line in (path / "children").read_text().splitlines())
        assert "qemu-system-aarch64" in children and (marker or "guest-view" in children)
        for name, pid in children.items():
            try:
                os.kill(int(pid), 0)
            except ProcessLookupError:
                continue
            raise AssertionError(f"{name} survived shutdown")
        print(f"{sig.name} passed. Temporary disk and RAM removed. Reaped {', '.join(children)}.")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--observe"]:
        del sys.argv[1]
        observed_runner()
    else:
        fixture = HERE.parent / "fixture/gzip-hademo.vbdl"
        verify(signal.SIGHUP, b"Transfer ", "--bundle", str(fixture), "--name", "hademo", "--view")
        verify(signal.SIGINT, b"Commands: ", "--launch", "ladybird", "--console")
        verify(signal.SIGTERM, None, "--launch", "ladybird", "--view")
