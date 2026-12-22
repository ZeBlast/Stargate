"""A real browser trusts the hub's certificate for localhost and 127.0.0.1
once its CA is installed, and refuses it before ("Not secure"). Uses Chromium (Playwright) with its own NSS certificate store;
skipped when node, Playwright or certutil aren't available."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

from hubtest import Hub


def have_tools():
    if not (shutil.which("node") and shutil.which("certutil")):
        return False
    r = subprocess.run(["node", "-e", "require('playwright')"], capture_output=True, cwd=tempfile.gettempdir())
    return r.returncode == 0


@unittest.skipUnless(have_tools(), "needs node + Playwright Chromium + NSS certutil")
class BrowserTrustTests(unittest.TestCase):
    def visit(self, hub, trust):
        home = tempfile.mkdtemp()
        db = "sql:" + os.path.join(home, ".pki", "nssdb")
        os.makedirs(db[4:])
        subprocess.run(["certutil", "-d", db, "-N", "--empty-password"], check=True, capture_output=True)
        if trust:
            subprocess.run(["certutil", "-d", db, "-A", "-t", "C,,", "-n", "stargate", "-i", hub.ca], check=True)
        js = os.path.join(home, "visit.js")
        with open(js, "w") as f:
            f.write(f"""const {{ chromium }} = require('playwright');
(async () => {{
  const b = await chromium.launch({{ env: {{ ...process.env, HOME: {json.dumps(home)} }} }});
  const p = await b.newPage(), out = {{}};
  for (const h of ['localhost', '127.0.0.1']) {{
    try {{ const r = await p.goto('https://' + h + ':{hub.port}/#/setup'); out[h] = r.status(); }}
    catch (e) {{ out[h] = e.message.includes('ERR_CERT') ? 'cert error' : e.message.split('\\n')[0]; }}
  }}
  console.log(JSON.stringify(out)); await b.close();
}})();""")
        r = subprocess.run(["node", js], capture_output=True, text=True, cwd=tempfile.gettempdir(), timeout=120)
        return json.loads(r.stdout.strip().splitlines()[-1])

    def test_trusted_after_installing_ca(self):
        hub = Hub()
        try:
            self.assertEqual(self.visit(hub, trust=False), {"localhost": "cert error", "127.0.0.1": "cert error"})
            self.assertEqual(self.visit(hub, trust=True), {"localhost": 200, "127.0.0.1": 200})
        finally:
            hub.proc.kill()


if __name__ == "__main__":
    unittest.main()
