import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from nexus_exchange.model_pack import inspect_pack, PackInspection


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


class ModelPackTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.weights = b'GGUF\x03\x00\x00\x00' + b'synthetic weights, not a usable model'
        (self.root / 'weights.gguf').write_bytes(self.weights)
        self.manifest = dict(schema=1, capability='reasoning', backend='llama_cpp',
                             revision='a' * 40, files=[dict(name='weights.gguf', size=len(self.weights),
                             sha256=digest(self.weights))])
        self.halted = False

    def check(self, *, raw=None, pin=None, **changes):
        if raw is None:
            raw = json.dumps(self.manifest).encode()
        opts = dict(expected_sha256=digest(raw) if pin is None else pin,
                    approved=True, halt_check=lambda: self.halted,
                    byte_budget=1024, timeout_seconds=10)
        opts.update(changes)
        return inspect_pack(self.root, raw, **opts)

    def test_exact_bytes_verified_not_executable(self):
        receipt = self.check()
        self.assertIsInstance(receipt, PackInspection)
        self.assertEqual(receipt.capability, 'reasoning')
        self.assertEqual(receipt.total_bytes, len(self.weights))
        self.assertEqual(receipt.file_count, 1)
        self.assertFalse(receipt.execution_authority)
        self.assertFalse(receipt.model_validated)
        self.assertFalse(receipt.external_authority)
        self.assertNotIn(str(self.root), repr(receipt))

    def test_pinned_manifest_and_strict_schema(self):
        with self.assertRaises(ValueError):
            self.check(pin='0'*64)
        for field, value in [('schema', True), ('backend', 'remote'), ('capability', 'video'),
                             ('revision', 'latest'), ('command', 'arbitrary')]:
            with self.subTest(field=field), patch.dict(self.manifest, {field: value}), self.assertRaises(ValueError):
                self.check()
        raw = json.dumps(self.manifest).replace('"schema": 1', '"schema": 1, "schema": 1').encode()
        with self.assertRaises(ValueError):
            self.check(raw=raw)

    def test_file_names_reject_escape_devices_and_unsafe_formats(self):
        for name in ('../weights.gguf', 'C:weights.gguf', 'a/b.gguf', 'NUL.gguf',
                     'com1.gguf', 'a.pth', 'a.exe', 'a.gguf:stream', 'a.GGUF', 'a..gguf'):
            with self.subTest(name=name), patch.dict(self.manifest['files'][0], {'name':name}), self.assertRaises(ValueError):
                self.check()

    def test_wrong_file_size_hash_and_magic(self):
        with patch.dict(self.manifest['files'][0], {'size':len(self.weights)+1}), self.assertRaises(ValueError):
            self.check()
        with patch.dict(self.manifest['files'][0], {'sha256':'0'*64}), self.assertRaises(ValueError):
            self.check()
        wrong = b'NOTG'+self.weights[4:]
        (self.root/'weights.gguf').write_bytes(wrong)
        with patch.dict(self.manifest['files'][0], {'sha256':digest(wrong)}), self.assertRaises(ValueError):
            self.check()

    def test_budget_and_consent_fail_before_open(self):
        for opts in (dict(approved=1), dict(byte_budget=1), dict(timeout_seconds=True), dict(byte_budget=True)):
            with self.subTest(opts=opts), patch('nexus_exchange.model_pack.os.open') as opened, self.assertRaises((PermissionError, ValueError)):
                self.check(**opts)
            opened.assert_not_called()
        self.halted = True
        with self.assertRaises(PermissionError):
            self.check()

    def test_case_collision_and_duplicate_names(self):
        for name in ('weights.gguf', 'Weights.gguf'):
            with self.subTest(name=name), patch.dict(self.manifest, {'files':[self.manifest['files'][0], dict(self.manifest['files'][0], name=name)]}), self.assertRaises(ValueError):
                self.check()

    def test_symlink_not_followed(self):
        src = self.root / 'other.gguf'
        src.write_bytes(self.weights)
        path = self.root / 'weights.gguf'
        path.unlink()
        try:
            path.symlink_to(src)
        except (OSError, NotImplementedError):
            self.skipTest('symlink creation unavailable')
        with self.assertRaises((ValueError, OSError)):
            self.check()

    def test_halt_during_read(self):
        from nexus_exchange import model_pack
        original = model_pack.os.read
        def reading(fd, length):
            data = original(fd, length)
            self.halted = True
            return data
        with patch('nexus_exchange.model_pack.os.read', side_effect=reading), self.assertRaises(PermissionError):
            self.check()

    def test_earlier_file_changed_during_later_read(self):
        from nexus_exchange import model_pack
        (self.root/'second.gguf').write_bytes(self.weights)
        self.manifest['files'].append(dict(self.manifest['files'][0], name='second.gguf'))
        original = model_pack.os.read
        reads = 0
        def reading(fd, length):
            nonlocal reads
            data = original(fd, length)
            reads += 1
            if reads == 2:
                (self.root/'weights.gguf').write_bytes(b'X' * len(self.weights))
            return data
        with patch('nexus_exchange.model_pack.os.read', side_effect=reading), self.assertRaises(ValueError):
            self.check()

    def test_same_size_rewrite_with_unchanged_stat_stamp(self):
        """Coarse or unchanged timestamps cannot certify earlier weight bytes."""
        from nexus_exchange import model_pack
        (self.root/'second.gguf').write_bytes(self.weights)
        self.manifest['files'].append(dict(self.manifest['files'][0], name='second.gguf'))
        original = model_pack.os.read
        reads = 0
        def reading(fd, length):
            nonlocal reads
            data = original(fd, length)
            reads += 1
            if reads == 2:
                changed = self.weights[:-1] + b'!'
                (self.root/'weights.gguf').write_bytes(changed)
            return data
        # Model a filesystem whose path and handle metadata do not reveal
        # the same-size rewrite. Real file reads and hashes remain active.
        def coarse_stamp(info):
            return info.st_dev, info.st_ino, info.st_size
        with patch.object(model_pack, '_stamp', side_effect=coarse_stamp), \
                patch.object(model_pack.os, 'read', side_effect=reading), \
                self.assertRaisesRegex(ValueError, 'MODEL_PACK_FILE_CHANGED_OR_HASH'):
            self.check()

    def test_revalidation_reads_remain_halt_gated(self):
        from nexus_exchange import model_pack
        original = model_pack.os.read
        reads = 0
        def reading(fd, length):
            nonlocal reads
            data = original(fd, length)
            reads += 1
            if reads == 2:
                self.halted = True
            return data
        with patch.object(model_pack.os, 'read', side_effect=reading), \
                self.assertRaises(PermissionError):
            self.check()

    def test_deadline_is_cooperative_and_checked(self):
        with patch('nexus_exchange.model_pack.monotonic', side_effect=[0, 0, 11]), self.assertRaises(TimeoutError):
            self.check()

    def test_missing_or_unlisted_files_do_not_become_approved(self):
        (self.root/'unlisted.exe').write_bytes(b'not executed')
        self.assertEqual(self.check().file_count, 1)
        (self.root/'weights.gguf').unlink()
        with self.assertRaises(OSError):
            self.check()

    def test_media_format_and_capability_pairing(self):
        raw = b'\x08\x00\x00\x00\x00\x00\x00\x00'+b'{"x":1} '+b'synthetic'
        (self.root/'media.safetensors').write_bytes(raw)
        for capability in ('image', 'video'):
            self.manifest.update(capability=capability, backend='diffusers', files=[dict(name='media.safetensors', size=len(raw), sha256=digest(raw))])
            self.assertEqual(self.check().capability, capability)
        self.manifest['files'][0]['name'] = 'weights.gguf'
        with self.assertRaises(ValueError):
            self.check()


if __name__ == '__main__':
    unittest.main()
