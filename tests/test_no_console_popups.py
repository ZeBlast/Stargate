"""No program the hub starts may flash a console window on Windows.

The hub runs under pythonw. Any console program it starts without CREATE_NO_WINDOW gets its own
console window for a moment.
Every app module must start programs through stargate_proc, which adds the flag.
"""
import ast
import glob
import os
import subprocess
import sys
import unittest
from unittest import mock

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, APP)

import stargate_proc  # noqa: E402

# Ways to start a program that bypass stargate_proc.
SUBPROCESS_CALLS = {"run", "Popen", "call", "check_call", "check_output", "getoutput", "getstatusoutput"}
OS_CALLS = {"system", "popen", "spawnl", "spawnle", "spawnlp", "spawnlpe", "spawnv", "spawnve", "spawnvp",
            "spawnvpe", "execl", "execle", "execlp", "execlpe", "execv", "execve", "execvp", "execvpe", "posix_spawn",
            "posix_spawnp"}
ASYNCIO_CALLS = {"create_subprocess_exec", "create_subprocess_shell"}
# Restarting Stargate itself with the same interpreter: pythonw stays pythonw, so no console appears.
ALLOWED = {("stargate.py", "os.execv(...)"), ("stargate_control.py", "os.execv(...)")}


def app_modules():
    """Every Python file that ships and runs on the hub or a member (not tests, not dev tools)."""
    return sorted(p for p in glob.glob(os.path.join(APP, "stargate*.py"))
                  if os.path.basename(p) != "stargate_proc.py")


def direct_launches(path):
    """(line, text) for each call that starts a program without going through stargate_proc."""
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read(), path)
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module in ("subprocess", "asyncio.subprocess"):
            names = {a.name for a in node.names}
            if names & (SUBPROCESS_CALLS | ASYNCIO_CALLS) or "*" in names:
                found.append((node.lineno, f"from {node.module} import {', '.join(sorted(names))}"))
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        attr, base = node.func.attr, node.func.value
        owner = base.id if isinstance(base, ast.Name) else (base.attr if isinstance(base, ast.Attribute) else "")
        if (owner == "subprocess" and attr in SUBPROCESS_CALLS) or (owner == "os" and attr in OS_CALLS) \
                or (owner == "asyncio" and attr in ASYNCIO_CALLS):
            found.append((node.lineno, f"{owner}.{attr}(...)"))
    # Passing subprocess.run around as a default argument also bypasses the helper.
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "subprocess" \
                and node.attr in SUBPROCESS_CALLS and not any(
                    isinstance(c, ast.Call) and c.func is node for c in ast.walk(tree)):
            found.append((node.lineno, f"subprocess.{node.attr} (as a value)"))
    return found


class NoDirectLaunches(unittest.TestCase):
    def test_every_module_uses_stargate_proc(self):
        mods = app_modules()
        self.assertGreater(len(mods), 20, "app modules not found")
        bad = [f"{os.path.basename(p)}:{line} {what}" for p in mods for line, what in direct_launches(p)
               if (os.path.basename(p), what) not in ALLOWED]
        self.assertEqual(bad, [], "start programs with stargate_proc.run / stargate_proc.Popen so Windows shows no "
                                  "console window:\n  " + "\n  ".join(bad))

    def test_the_check_catches_a_direct_call(self):
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8") as f:
            f.write("import os, subprocess\nfrom subprocess import check_output\n"
                    "def f(run=subprocess.run):\n    subprocess.run(['tailscale', 'status'])\n"
                    "    subprocess.Popen(['rclone'])\n    os.system('x')\n")
        try:
            whats = [w for _, w in direct_launches(f.name)]
        finally:
            os.unlink(f.name)
        for w in ("subprocess.run(...)", "subprocess.Popen(...)", "os.system(...)", "subprocess.run (as a value)"):
            self.assertIn(w, whats)
        self.assertTrue(any(w.startswith("from subprocess") for w in whats))

    def test_overlay_status_poll_uses_helper(self):
        """The call that caused the popups: the remote channel's `tailscale` checks."""
        import stargate_overlay
        with mock.patch.object(stargate_overlay, "find_client", return_value="tailscale.exe"), \
                mock.patch.object(stargate_proc, "is_windows", return_value=True), \
                mock.patch.object(subprocess, "run") as run:
            run.return_value = subprocess.CompletedProcess([], 0, stdout="{}", stderr="")
            stargate_overlay._run(["status", "--json"])
        self.assertEqual(run.call_args.kwargs.get("creationflags", 0) & stargate_proc.CREATE_NO_WINDOW,
                         stargate_proc.CREATE_NO_WINDOW)


class HelperFlags(unittest.TestCase):
    def flags(self, windows, fn="run", **kw):
        with mock.patch.object(stargate_proc, "is_windows", return_value=windows), \
                mock.patch.object(subprocess, fn) as real:
            getattr(stargate_proc, fn)(["x"], **kw)
        return real.call_args.kwargs.get("creationflags")

    def test_windows_adds_no_window(self):
        self.assertEqual(self.flags(True), stargate_proc.CREATE_NO_WINDOW)
        self.assertEqual(self.flags(True, "Popen"), stargate_proc.CREATE_NO_WINDOW)

    def test_keeps_callers_flags_and_drops_ones_that_cancel_it(self):
        group = 0x00000200  # CREATE_NEW_PROCESS_GROUP
        self.assertEqual(self.flags(True, "Popen", creationflags=group), group | stargate_proc.CREATE_NO_WINDOW)
        self.assertEqual(self.flags(True, creationflags=0x10 | 0x08), stargate_proc.CREATE_NO_WINDOW)

    def test_window_true_for_commands_run_by_hand(self):
        self.assertIsNone(self.flags(True, window=True))

    def test_other_systems_get_no_flag(self):
        self.assertIsNone(self.flags(False))

    def test_really_runs(self):
        r = stargate_proc.run([sys.executable, "-c", "print('ok')"], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.stdout.strip(), "ok")


if __name__ == "__main__":
    unittest.main()
