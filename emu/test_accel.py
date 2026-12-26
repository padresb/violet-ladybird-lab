#!/usr/bin/env python3
"""Exercise the real launcher retry policy with no emulator or display."""
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import signal
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

if __package__:
    from . import run_isolated as sim
else:
    import run_isolated as sim


EXIT = "QEMU exited (1). Check serial.log."
TIMEOUT = "Home did not become ready"
LOGS = ("serial.log", "runtime.log", "acceleration.txt")


class AccelerationTests(unittest.TestCase):
    def exercise(self, policy, *attempts, ready=False, cancel=False):
        """Each (effective accelerator, exception or None) describes one expected boot."""
        calls, storage = [], []

        def start(args, folder, report, temp, shutdown):
            actual, failure = attempts[len(calls)]
            calls.append(args.accel)
            self.assertTrue(temp.is_dir())
            self.assertFalse(any(path.exists() for path in storage))
            storage.append(temp)
            report.update(accel=actual, requested_accel=args.accel)
            for name in LOGS:
                with (folder / name).open("x") as f:
                    f.write(actual)
            if ready or not failure:
                report["ready_seconds"] = 0.0
            if cancel:
                shutdown.request(signal.SIGTERM, None)
            if failure:
                raise failure

        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            out = root / "results"
            argv = ["run_isolated.py", "--accel", policy, "--out", str(out)]
            failure = attempts[-1][1]
            with patch.object(sim, "HERE", root), patch.object(sim, "start", start), \
                    patch.object(sys, "argv", argv), patch.object(os, "umask"), redirect_stdout(StringIO()):
                if cancel:
                    with self.assertRaises(SystemExit) as stopped:
                        sim.main()
                    self.assertEqual(stopped.exception.code, 128 + signal.SIGTERM)
                elif failure:
                    with self.assertRaises(type(failure)) as caught:
                        sim.main()
                    self.assertEqual(str(caught.exception), str(failure))
                else:
                    sim.main()
            self.assertEqual(calls, [policy] + ["tcg"] * (len(attempts) - 1))
            self.assertFalse(any(path.exists() for path in storage))
            result = json.loads((out / "run.json").read_text())
            self.assertEqual(result["success"], failure is None)
            self.assertEqual(result["accel"], attempts[-1][0])
            self.assertEqual(result["requested_accel"], policy)
            if cancel:
                self.assertEqual(result["cancelled"], "SIGTERM")
            if len(attempts) == 2:
                self.assertEqual(result["hvf_startup_failure"], str(attempts[0][1]))
                for name in LOGS:
                    self.assertEqual((out / ("hvf-" + name)).read_text(), "hvf")
                    self.assertEqual((out / name).read_text(), "tcg")
            else:
                self.assertNotIn("hvf_startup_failure", result)
            return result

    def test_automatic_hardware_failure_retries_once_with_fresh_storage(self):
        for error in (RuntimeError(EXIT), TimeoutError(TIMEOUT)):
            with self.subTest(error=error):
                result = self.exercise("auto", ("hvf", error), ("tcg", None))
                self.assertEqual(result["requested_accel"], "auto")

    def test_failed_software_retry_stops(self):
        self.exercise("auto", ("hvf", RuntimeError(EXIT)), ("tcg", TimeoutError(TIMEOUT)))

    def test_explicit_hardware_and_software_failures_propagate(self):
        for policy, actual in (("hvf", "hvf"), ("auto", "tcg"), ("tcg", "tcg")):
            with self.subTest(policy=policy):
                self.exercise(policy, (actual, RuntimeError(EXIT)))

    def test_post_boot_exit_is_final(self):
        self.exercise("auto", ("hvf", RuntimeError(EXIT)), ready=True)

    def test_unrelated_errors_fail_closed(self):
        for message in ("Expected one restricted network interface",
                        "No verified boot confirmation in serial log", "Guest request timeout"):
            with self.subTest(message=message):
                self.exercise("auto", ("hvf", RuntimeError(message)))

    def test_cancellation_takes_precedence_over_early_exit(self):
        self.exercise("auto", ("hvf", RuntimeError(EXIT)), cancel=True)


if __name__ == "__main__":
    unittest.main()
