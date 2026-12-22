"""Releasing a held file whose delivery fails says why, instead of a broken request."""
import os
import shutil
import tempfile
import unittest

from hubtest import Hub  # also puts the app folder on the path
import stargate_scan


class ReleaseReturnsTheItem(unittest.TestCase):
    def test_failed_delivery_returns_the_item_with_its_error(self):
        d = tempfile.mkdtemp()
        try:
            def boom(it, src):
                raise OSError("the folder is gone")
            z = stargate_scan.Landing(d, None, True, boom, workers=0)
            item_id, path = z.new_slot("a.txt")
            with open(path, "wb") as f:
                f.write(b"hi")
            z.submit(item_id, "a.txt", {"share": "S", "path": ""})
            z.process(item_id)  # no scanner and one is required: held
            self.assertEqual(z.get(item_id)["status"], "held")
            it = z.release(item_id)
            self.assertIsNotNone(it)
            self.assertEqual(it["status"], "error")
            self.assertIn("the folder is gone", it["detail"])
        finally:
            shutil.rmtree(d, ignore_errors=True)


class ReleaseThroughTheHub(unittest.TestCase):
    def test_release_into_a_missing_folder_answers_with_the_reason(self):
        h = Hub(scanner=False)
        try:
            h.login()
            st, obj, _ = h.request("PUT", "/api/upload", body=b"hi",
                                   headers={"X-Share": "Phone uploads", "X-Path": "", "X-Name": "u.txt"})
            self.assertEqual(obj["status"], "held")
            item = h.request("GET", "/api/landing")[1]["items"][0]
            shutil.rmtree(h.shares["Phone uploads"])
            with open(h.shares["Phone uploads"], "wb") as f:  # a file where the folder was: delivery must fail
                f.write(b"x")
            st, obj, _ = h.post("/api/landing/release", {"id": item["id"]})
            self.assertEqual(st, 200, obj)
            self.assertFalse(obj["ok"])
            self.assertEqual(obj["status"], "error")
            self.assertIn("Couldn't deliver it", obj["detail"])
        finally:
            h.stop()


if __name__ == "__main__":
    unittest.main()
