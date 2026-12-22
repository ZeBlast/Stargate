"""A phone sharing its folders keeps ONE connection waiting on the
hub while nothing is asked of it (it used to keep three), and opens spares
only while it is answering, so the hub never sees it as gone mid-transfer."""
import os
import shutil
import subprocess
import tempfile
import textwrap
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "android", "src", "local", "stargate", "app")


def read(name):
    with open(os.path.join(SRC, name), encoding="utf-8") as f:
        return f.read()


class AgentUsesPollers(unittest.TestCase):
    def test_service_starts_one_standing_connection(self):
        svc = read("AgentService.java")
        self.assertIn("agent.start();", svc)
        self.assertNotIn("agent.start(3)", svc)

    def test_agent_hands_every_decision_to_pollers(self):
        a = read("Agent.java")
        self.assertIn("new Pollers(3)", a)
        loop = a[a.index("void loop()"):a.index("static void sleep")]
        self.assertIn("pollers.took()", loop)
        self.assertIn("pollers.done()", loop)
        self.assertIn("pollers.idle()", loop)
        # no fixed set of threads any more
        self.assertNotIn("for (int i = 0; i < threads", a)

    def test_pollers_has_no_android_dependency(self):
        self.assertNotIn("import android", read("Pollers.java"))


DRIVER = textwrap.dedent("""
    package local.stargate.app;
    public class PollersCheck {
        static void eq(String what, int want, int got) {
            if (want != got) throw new AssertionError(what + ": want " + want + ", got " + got);
        }
        static void is(String what, boolean want, boolean got) {
            if (want != got) throw new AssertionError(what + ": want " + want + ", got " + got);
        }
        public static void main(String[] a) {
            Pollers p = new Pollers(3);
            is("first thread starts", true, p.first());
            is("only one first thread", false, p.first());
            eq("idle: one connection", 1, p.threads);
            is("lone thread never retires", false, p.idle());
            // a request arrives: nobody else is waiting, so a spare opens
            is("spare for first request", true, p.took());
            eq("two threads", 2, p.threads);
            // the spare takes a second request while the first is still busy
            is("spare for second request", true, p.took());
            eq("three threads", 3, p.threads);
            // a third concurrent request: already at the cap
            is("no fourth thread", false, p.took());
            eq("capped at three", 3, p.threads);
            p.done(); p.done();
            // one still busy; two back to polling; the first empty poll retires one
            is("extra waiting poller retires", true, p.idle());
            eq("one busy, one waiting", 2, p.threads);
            is("last waiting poller stays while another is busy", false, p.idle());
            p.done();
            is("back to idle: spare retires", true, p.idle());
            eq("idle again: one connection", 1, p.threads);
            is("the standing one stays", false, p.idle());
            // a request while another poller is already waiting needs no spare
            Pollers q = new Pollers(3);
            q.first(); q.took(); q.done();
            eq("spare still around", 2, q.threads);
            is("someone is waiting, no new spare", false, q.took());
            System.out.println("OK");
        }
    }
""")


@unittest.skipUnless(shutil.which("javac") and shutil.which("java"), "needs a JDK")
class PollerRules(unittest.TestCase):
    def test_rules(self):
        with tempfile.TemporaryDirectory() as d:
            drv = os.path.join(d, "PollersCheck.java")
            with open(drv, "w", encoding="utf-8") as f:
                f.write(DRIVER)
            subprocess.run(["javac", "-d", d, os.path.join(SRC, "Pollers.java"), drv], check=True)
            out = subprocess.run(["java", "-ea", "-cp", d, "local.stargate.app.PollersCheck"],
                                 capture_output=True, text=True)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertIn("OK", out.stdout)


if __name__ == "__main__":
    unittest.main()
