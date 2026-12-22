"""Stargate's launcher: no window of its own any more.

start-windows.bat, start.sh and start.command run this. It makes sure
Stargate is running in the background on this computer, then opens it in
your browser:

  * on the hub: https://localhost:8765, already signed in, where Menu ›
    This computer has everything the old Stargate window had (the connection
    switch, folders, privacy switches, pairing, start at sign-in...);
  * on any other computer (or the first time, before you've chosen): this
    computer's own page at http://127.0.0.1:8764, which only this computer
    can open (linking to the hub, folders, away mode, sharing on/off).

  stargate_app.py               start if needed, then open the browser
  stargate_app.py --background  start if needed, no browser (start at sign-in)
  stargate_app.py --check       check this Python can run Stargate
"""
import http.client
import json
import os
import socket
import ssl
import subprocess
import stargate_proc  # every child program starts without a console window
import sys
import time
import webbrowser

APP_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, APP_DIR)

import stargate  # noqa: E402


def say(title, text, error=False):
    """A message when there's no console (pythonw)."""
    if os.name == "nt" and (not sys.stdout or "pythonw" in os.path.basename(sys.executable).lower()):
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, text, title, 0x10 if error else 0x40)
            return
        except Exception:
            pass
    try:
        print(f"{title}: {text}", file=sys.stderr if error else sys.stdout)
    except Exception:
        pass


def port_open(port):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.4):
            return True
    except OSError:
        return False


def log_file():
    os.makedirs(stargate.SECRETS_DIR, exist_ok=True)
    for path in (os.path.join(stargate.SECRETS_DIR, "hub.log"),
                 os.path.join(stargate.SECRETS_DIR, f"hub-{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}.log")):
        try:
            return open(path, "ab"), path
        except OSError:
            continue
    return open(os.devnull, "ab"), None


def start_service():
    """stargate.py --service, detached, so it keeps running with no window."""
    log, path = log_file()
    start_at = log.tell()
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    exe = sys.executable
    if os.name == "nt" and exe.lower().endswith("python.exe"):
        w = exe[:-10] + "pythonw.exe"
        exe = w if os.path.exists(w) else exe
    try:
        p = stargate_proc.Popen([exe, os.path.join(APP_DIR, "stargate.py"), "--service"], cwd=APP_DIR,
                             env=dict(os.environ, STARGATE_APP_MANAGED="1", PYTHONIOENCODING="utf-8"),
                             stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                             creationflags=flags, start_new_session=os.name != "nt")
    finally:
        log.close()
    return p, path, start_at


def tail(path, start_at):
    try:
        with open(path, "rb") as f:
            f.seek(start_at)
            lines = [x for x in f.read().decode("utf-8", "replace").splitlines() if x.strip()]
        return "\n".join(lines[-12:]) or "(it wrote nothing)"
    except (OSError, TypeError):
        return "(no log)"


def wait_up(port, proc, path, start_at, seconds=25):
    end = time.time() + seconds
    while time.time() < end:
        if port_open(port):
            return True
        if proc is not None and proc.poll() is not None:
            if proc.returncode == 0 and port_open(port):
                return True
            say("Stargate couldn't start", f"It stopped right after starting (exit code {proc.returncode}). "
                f"Its last messages:\n\n{tail(path, start_at)}\n\nFull log: {path}", error=True)
            return False
        time.sleep(0.25)
    say("Stargate is slow to start", f"It didn't answer within {seconds} seconds. See {path}.", error=True)
    return False


def hub_signin_url(port, page=""):
    """A one-time, already-signed-in link from the running hub (the app token
    in .secrets lets this computer ask; nobody else can)."""
    try:
        with open(os.path.join(stargate.SECRETS_DIR, "app-token"), encoding="ascii") as f:
            tok = f.read().strip()
        ctx = ssl.create_default_context(cafile=stargate.CA_CERT)
        ctx.check_hostname = False
        c = http.client.HTTPSConnection("127.0.0.1", port, context=ctx, timeout=10)
        c.request("POST", "/api/app/signin", body=json.dumps({"page": page}).encode(),
                  headers={"Authorization": f"App {tok}", "X-Stargate": "1", "Content-Type": "application/json",
                           "Host": f"127.0.0.1:{port}", "Origin": f"https://127.0.0.1:{port}"})
        r = c.getresponse()
        data = json.loads(r.read() or b"{}")
        c.close()
        return data.get("url")
    except (OSError, ValueError):
        return None


def main():
    if "--check" in sys.argv:
        print("ok")
        return
    background = "--background" in sys.argv
    cfg, _ = stargate.load_config()
    stargate.CFG = cfg
    link = stargate.load_link()
    role = stargate.computer_role(cfg, link)
    if role == "hub":
        port = int(os.environ.get("STARGATE_PORT") or cfg.get("port", 8765))
    else:
        port = int(os.environ.get("STARGATE_CONTROL_PORT") or cfg.get("control_port") or 8764)
    if not port_open(port):
        proc, path, start_at = start_service()
        if not wait_up(port, proc, path, start_at):
            sys.exit(1)
        time.sleep(0.5)
    if background:
        return
    if role == "hub":
        page = "computer" if "--computer" in sys.argv else ""
        url = None
        for _ in range(8):
            url = hub_signin_url(port, page)
            if url:
                break
            time.sleep(0.5)
        webbrowser.open(url or f"https://localhost:{port}/")
    else:
        try:
            with open(os.path.join(stargate.SECRETS_DIR, "control-token"), encoding="ascii") as f:
                tok = f.read().strip()
        except OSError:
            tok = ""
        webbrowser.open(f"http://127.0.0.1:{port}/#k={tok}")


if __name__ == "__main__":
    main()
