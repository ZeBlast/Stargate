"""Every program Stargate starts goes through here, so none of them flashes a window on Windows.

The hub runs under pythonw (no console). On Windows, when a process without a console starts a
console program (tailscale, rclone, proton-drive, powershell, icacls, getmac, Defender's
MpCmdRun ...), Windows opens a fresh console window for it, which shows for a split second and
closes. Doing that on a timer (the remote channel asks `tailscale status` every few seconds)
looks like a terminal popping up over and over. CREATE_NO_WINDOW stops it.

Use stargate_proc.run / stargate_proc.Popen instead of subprocess.run / subprocess.Popen.
tests/test_no_console_popups.py fails if an app module calls subprocess directly.
Pass window=True only for commands a person runs by hand from a terminal and wants to see.
"""
import os
import subprocess

CREATE_NO_WINDOW = 0x08000000
_DETACHED_PROCESS = 0x00000008     # either of these makes Windows ignore CREATE_NO_WINDOW
_CREATE_NEW_CONSOLE = 0x00000010


def is_windows():
    return os.name == "nt"


def _flags(kw, window):
    """The creationflags to use: the caller's own, plus CREATE_NO_WINDOW on Windows."""
    flags = kw.pop("creationflags", 0) or 0
    if is_windows() and not window:
        flags = (flags | CREATE_NO_WINDOW) & ~(_DETACHED_PROCESS | _CREATE_NEW_CONSOLE)
    if flags:
        kw["creationflags"] = flags
    return kw


def run(args, *, window=False, **kw):
    """subprocess.run with no console window on Windows."""
    return subprocess.run(args, **_flags(kw, window))


def Popen(args, *, window=False, **kw):
    """subprocess.Popen with no console window on Windows."""
    return subprocess.Popen(args, **_flags(kw, window))
