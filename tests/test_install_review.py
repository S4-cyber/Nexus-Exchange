import hashlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import install_review as setup


class Download(io.BytesIO):
    status = 200
    url = "https://example.invalid/file"


class InstallTests(unittest.TestCase):
    def test_plan_is_offline_and_does_not_touch_disk(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(setup, "urlopen", side_effect=AssertionError),
        ):
            root = Path(tmp) / "new"
            with (
                patch("sys.argv", ["setup", "--model", "deepseek", "--store", str(root)]),
                patch("sys.stdout", new_callable=io.StringIO) as output,
            ):
                setup.main()
            self.assertIn("1117321312", output.getvalue())
            self.assertFalse(root.exists())

    def test_pins_reject_corrupt_large_small_and_downgraded_responses(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "weight"
            for data in (b"test!", b"test?", b"tes", b"fake", b"test"):
                response = Download(data)
                if data == b"test":
                    response.url = "http://example.invalid/file"
                with patch.object(setup, "urlopen", return_value=response), self.assertRaises(ValueError):
                    setup.fetch(
                        dest, "https://example.invalid/file", 4, hashlib.sha256(b"test").hexdigest()
                    )
                self.assertFalse(dest.exists())

    def test_reuse_without_downloading_and_never_overwrite_a_bad_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "weight"
            args = (dest, "https://example.invalid/file", 4, hashlib.sha256(b"test").hexdigest())
            with patch.object(setup, "urlopen", return_value=Download(b"test")) as get:
                setup.fetch(*args)
                setup.fetch(*args)
                self.assertEqual(get.call_count, 1)
                dest.chmod(0o600)
                dest.write_bytes(b"bad!")
                with self.assertRaises(ValueError):
                    setup.fetch(*args)
                self.assertEqual(dest.read_bytes(), b"bad!")
                self.assertEqual(get.call_count, 1)

    def test_archive_projection_never_loads_other_backends(self):
        for name in ("ggml-rpc.dll", "llama-server.exe", "libggml-rpc.so", "llama-server", ".env"):
            self.assertIsNone(setup.selected(name, "win32"))
            self.assertIsNone(setup.selected(name, "linux"))
        self.assertEqual(setup.selected("libggml.so.1.3.0", "linux"), "libggml.so.1")
        self.assertEqual(setup.selected("llama-completion.exe", "win32"), "llama-completion.exe")
