#!/usr/bin/env python3
"""Read an isolated run directory, even during boot. No simulator access."""
import argparse
from collections import Counter
from contextlib import redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import re
import struct
import sys
import zlib

sys.dont_write_bytecode = True
ROOT = "/apps/ladybird-web"
HELPER = ROOT + "/libexec/ladybird-"
START = re.compile(r"^\[open\] started (\S+) as pid (\d+) in \d+ ms \((\d+) KiB free\)")
EXEC = re.compile(r"^\[open\] pid (\d+) execve (\S+) \((\d+) KiB free\)")
EXIT = re.compile(r"^\[open\] (\S+) \(pid (\d+)\) exited with status (-?\d+)")
# Keep normal net prompts, expected boot fault probes and Home's offline clock
# lookup separate from real resource failures.
DIAGNOSTICS = {
    "loader": r"Error (?:loading shared library|relocating)|symbol not found|Exec format error|execve \S+: |bad ELF|invalid ELF",
    "install": r"bundle-push .* failed|install commit failed|sealed directory and was refused",
    "slots": r"apps: no slot for a new process",
    "slot_reclaim": r"app slot limit: closed",
    "memory": r"low on app memory:|app memory low|out of memory|used too much memory|not enough memory|cannot allocate memory|ENOMEM|KiB cap|pressure=(?:low|critical)",
    "ipc": r"pipes: none|net: no socket|broken pipe|EMFILE|ENFILE|too many open files|IPC.*(?:fail|disconnect|closed|error)",
    "crash": r"renderer crashed|bad memory access|\(pid \d+\): fault|runtime fault|killed by signal|PANIC|panicked at|VERIFY.*failed",
    "startup": r"violet_webview_\w+ failed|violet-webview:|violet-ladybird: no network",
    "platform": r"unsupported system call|The system probe failed|Unable to monitor system time zone|Could not install crash report handler",
    "shield_warning": r"shield \d+: scorer says warn",
    "shield_action": r"shield \d+: (?:denied|froze|ended|quarantined)",
    "missing_logs": r"skipped overwritten log",
    "service_restart": r"faulted and was started again \((?:[2-9]|\d{2,}) since boot\)",
}


def js_check(folder, run):
    if run.get("launch", {}).get("path") != ROOT or not run.get("start_url_sha256"):
        return "no probe result"
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
    try:
        import probe
        if hashlib.sha256(probe.url_bytes()).hexdigest() != run["start_url_sha256"]:
            return "different startup URL"
        with redirect_stdout(io.StringIO()):
            probe.check(folder)
        return "tap and color checks passed"
    except (ImportError, OSError, KeyError, IndexError, ValueError, struct.error, zlib.error) as err:
        return f"unverified ({err})"
    finally:
        sys.path.pop(0)


def inspect(folder):
    def lines(name):
        f = folder / name
        return f.read_text(errors="replace").splitlines() if f.exists() else []

    try:
        run = json.loads("\n".join(lines("run.json")) or "{}")
    except json.JSONDecodeError:  # Interrupted final write. Use the independent samples and logs.
        run = {"error": "Incomplete run.json"}
    samples = []
    for stream in ("checkpoints", "console"):
        if stream in run:
            samples.extend(run[stream])
        else:
            for item in lines(stream + ".jsonl"):
                try:
                    samples.append(json.loads(item))
                except json.JSONDecodeError:
                    break  # A live runner may still be writing the last record.
    samples.append(run)
    paths = [path for sample in samples for path in sample.get("running_paths", [])]
    used = [run.get("slots_before_launch", "")] + [s.get("slots", "") for s in samples]
    slots = [(int(a), int(b)) for a, b in re.findall(r"apps=(\d+) limit=(\d+)", " ".join(used))]
    helpers = {p.split("/")[-1] for p in paths if p.startswith(HELPER)}
    family = [sum(p == ROOT or p.startswith(ROOT + "/") for p in s["running_paths"])
              for s in samples if "running_paths" in s]
    launch = run.get("launch", {})
    events, diagnostics, free, pressure = [], [], [], []
    exits, traffic = {}, Counter()
    library = False
    seen_app = launch.get("path") == ROOT or ROOT in paths
    logs = lines("runtime.log")
    for n, line in enumerate(logs, 1):
        message = line.removeprefix("[open] ")
        library |= message.startswith("violet-ladybird: bundle " + ROOT + " starting LibWebView")
        first, child, end = START.match(line), EXEC.match(line), EXIT.match(line)
        if first or child:
            if first:
                exe, pid, kib = first.groups()
            else:
                pid, exe, kib = child.groups()
            events.append(dict(line=n, pid=int(pid), operation="start" if first else "exec",
                               program=exe, free_kib=int(kib)))
            if exe.startswith(HELPER):
                helpers.add(exe.split("/")[-1])
        if end:
            name, pid, status = end.groups()
            exits[int(pid)] = {"exit_name": name, "status": int(status)}
            if name.startswith("ladybird-") and name != "ladybird-web":
                helpers.add(name)
        # Exclude free disk KiB and the runtime's heap statistics.
        if first or child or re.match(r"^\[open\] (?:lifecycle: app memory low|app slot limit:|low on app memory:|.*bad memory access)", line):
            free.extend(int(v) for v in re.findall(r"(\d+) KiB free", line))
        if "apps_pool=" in line:
            free.extend(int(v) for v in re.findall(r"\bfree=(\d+)", line))
        oom = re.match(r"^\[open\] memory: (\S+) holds (\d+) KiB in (\d+) page tables; its app holds "
                       r"(\d+) of a (\d+) KiB cap; the pool has (\d+) KiB", line)
        if oom:
            free.append(int(oom[6]))
            pressure.append(dict(line=n, process=oom[1], process_kib=int(oom[2]), tables=int(oom[3]),
                                 family_kib=int(oom[4]), cap_kib=int(oom[5]), pool_free_kib=int(oom[6])))
        hit = re.match(r"^hademo GET (\S+) 200 ", message)
        if hit:
            path = hit[1]
            key = ("index" if path == "/index.html" else "main_js" if path.startswith("/frontend_latest/main.")
                   else "js_chunk" if path.endswith(".js") else "other")
            traffic[key] += 1
        if message.startswith("hademo response "):
            traffic["errors"] += 1
        if message.startswith("haclient GET ") and "HTTP/1.1 200 " in message:
            traffic["probe_client_200"] += 1
        for kind, pattern in DIAGNOSTICS.items():
            if re.search(pattern, line, re.I):
                diagnostics.append({"line": n, "kind": kind, "message": line[:240]})
                break
    for e in events:
        e.update(exits.get(e["pid"], {}))
        if e["pid"] == launch.get("pid"):
            e["app"] = launch.get("path")
    return dict(guest=launch.get("path"), completed=run.get("success"), error=run.get("error"),
                browser_launch=seen_app, libwebview_start=library, helper_names=sorted(helpers),
                renderer_observed="ladybird-render" in helpers, js_probe=js_check(folder, run),
                peak_sampled_slots=max(slots, default=None), peak_sampled_browser_processes=max(family, default=None),
                lowest_sampled_free_kib=min(free, default=None), memory_failures=pressure,
                logged_http=dict(traffic), processes=events, diagnostics=diagnostics)


def report(result):
    def listed(items):
        return ", ".join(items) or "none observed"
    print("Guest", result["guest"] or "unknown", "  Run success", result["completed"])
    if result["error"]:
        print("Run error", result["error"])
    print("LibWebView start", result["libwebview_start"], "  Helpers", listed(result["helper_names"]))
    print("JS probe", result["js_probe"], "  Logged HTTP", result["logged_http"])
    peak = result["peak_sampled_slots"]
    print("Peak sampled slots", "%d/%d" % peak if peak else "unknown",
          "  Peak browser processes", result["peak_sampled_browser_processes"],
          "  Lowest sampled free KiB", result["lowest_sampled_free_kib"])
    for p in result["processes"]:
        alias = p.get("app") or p.get("exit_name") or ""
        if alias == p["program"]:
            alias = ""
        status = f"exit {p['status']}" if "status" in p else ""
        print(f"L{p['line']:<4} PID {p['pid']} {p['operation']:<5} {p['free_kib']:>6} KiB free  {p['program']} {alias} {status}".rstrip())
    for d in result["diagnostics"][:20]:
        print(f"L{d['line']:<4} {d['kind']}  {d['message']}")
    if len(result["diagnostics"]) > 20:
        print("Additional findings available with --json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--json", action="store_true")
    opt = parser.parse_args()
    if not (opt.run / "runtime.log").is_file():
        parser.error("Pass the directory containing runtime.log")
    result = inspect(opt.run)
    if opt.json:
        print(json.dumps(result, indent=2))
    else:
        report(result)
