"""A stand-in for Proton's "proton-drive" command-line tool, for tests.

It answers the same commands with the same --json shapes as the real tool
(github.com/ProtonDriveApps/sdk, cli/src/commands), keeping "My files" in a
local folder: $PROTON_DRIVE_CACHE_DIR/fake/my-files. Sign-in prints a
signInUrl and then waits for a file named "approve" to appear, the way the
real tool waits for the browser. Every call is appended to calls.jsonl so
tests can check exactly what was asked of Proton.
"""
import json
import os
import shutil
import sys
import time

HOME = os.path.join(os.environ["PROTON_DRIVE_CACHE_DIR"], "fake")
DRIVE = os.path.join(HOME, "my-files")
SESSION = os.path.join(HOME, "session")
os.makedirs(DRIVE, exist_ok=True)


def local(path):
    if not path.startswith("/my-files"):
        fail("Path must start with /my-files")
    rest = path[len("/my-files"):].strip("/")
    return os.path.join(DRIVE, *rest.split("/")) if rest else DRIVE


def fail(msg, code=1):
    sys.stderr.write(msg + "\n")
    sys.exit(code)


def out(obj):
    print(json.dumps(obj))


def main(argv):
    with open(os.path.join(HOME, "calls.jsonl"), "a") as f:
        f.write(json.dumps(argv) + "\n")
    if argv[:1] == ["version"]:
        print("proton-drive cli-drive@0.9.0 (fake)")
        return
    args = [a for a in argv if a not in ("--json", "-j")]
    opts, pos, i = {}, [], 0
    while i < len(args):
        if args[i].startswith("--"):
            opts[args[i][2:]] = args[i + 1]
            i += 2
        else:
            pos.append(args[i])
            i += 1
    group, cmd, rest = pos[0], pos[1] if len(pos) > 1 else "", pos[2:]
    if (group, cmd) == ("auth", "login"):
        out({"signInUrl": "https://account.proton.me/fake-signin?x=1"})
        sys.stdout.flush()
        for _ in range(600):
            if os.path.exists(os.path.join(HOME, "approve")):
                open(SESSION, "w").close()
                os.remove(os.path.join(HOME, "approve"))
                return
            time.sleep(0.1)
        fail("Sign-in timed out")
    if (group, cmd) == ("auth", "logout"):
        if os.path.exists(SESSION):
            os.remove(SESSION)
        return
    if not os.path.exists(SESSION):
        fail("You need to login first")
    if os.path.exists(os.path.join(HOME, "offline")):
        fail("fetch failed: network error")
    if (group, cmd) == ("filesystem", "info"):
        p = local(rest[0])
        if not os.path.exists(p):
            fail(f"Node not found: {rest[0]}")
        out({"uid": "x", "name": os.path.basename(p), "type": "folder" if os.path.isdir(p) else "file"})
    elif (group, cmd) == ("filesystem", "create-folder"):
        p = os.path.join(local(rest[0]), rest[1])
        if os.path.exists(p):
            fail(f"A node with the same name already exists: {rest[1]}")
        os.makedirs(p)
        out({"uid": "f", "name": rest[1]})
    elif (group, cmd) == ("filesystem", "upload"):
        dest = local(rest[-1])
        delay = float(os.environ.get("FAKE_PROTON_UPLOAD_DELAY") or 0)
        time.sleep(delay)
        for src in rest[:-1]:
            target = os.path.join(dest, os.path.basename(os.path.normpath(src)))
            if os.path.isdir(src):
                shutil.copytree(src, target, dirs_exist_ok=True)
            else:
                shutil.copy2(src, target)
        out({"operation": "upload", "succeeded": 1, "failed": 0})
    elif (group, cmd) == ("filesystem", "trash"):
        trash = os.path.join(HOME, "trash")
        os.makedirs(trash, exist_ok=True)
        for r in rest:
            p = local(r)
            if not os.path.exists(p):
                fail(f"Node not found: {r}")
            shutil.move(p, os.path.join(trash, os.path.basename(p) + "-" + str(time.time())))
        print("[\n" + json.dumps({"uid": "x", "ok": True}) + "\n]")
    elif (group, cmd) == ("sharing", "set-url"):
        p = local(rest[0])
        if not os.path.exists(p):
            fail(f"Node not found: {rest[0]}")
        url = {"uid": "u", "role": opts.get("role", "viewer"), "url": "https://drive.proton.me/urls/FAKE123#abcDEF",
               "numberOfInitializedDownloads": 0}
        if opts.get("password"):
            url["customPassword"] = opts["password"]
        if opts.get("expiration"):
            url["expirationTime"] = opts["expiration"]
        with open(p + ".link.json" if os.path.isfile(p) else os.path.join(p, ".link.json"), "w") as f:
            json.dump(url, f)
        out({"protonInvitations": [], "nonProtonInvitations": [], "members": [], "urlAccess": url, "editorsCanShare": False})
    elif (group, cmd) == ("sharing", "remove-url"):
        out({"protonInvitations": [], "nonProtonInvitations": [], "members": [], "editorsCanShare": False})
    else:
        fail(f"Unknown command: {group} {cmd}")


if __name__ == "__main__":
    main(sys.argv[1:])
