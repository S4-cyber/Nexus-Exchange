import hashlib
import json
import unittest

from nexus_exchange.dependency_evidence import inspect_dependency_evidence

RUNTIME = 'a' * 64
MODEL = 'b' * 64
REVISION = 'c' * 40
BUILD = '10.0.26100.1234'
NAME = 'kernel32.dll'


def encode(value):
    return json.dumps(value, sort_keys=True).encode()


def pin(raw):
    return hashlib.sha256(raw).hexdigest()


def record(name=NAME, **changes):
    value = dict(schema=1, name=name, runtime_sha256=RUNTIME,
                 model_manifest_sha256=MODEL, revision=REVISION,
                 platform='windows-x64', windows_build=BUILD,
                 resolved_name=name, resolved_sha256='d'*64)
    value.update(changes)
    return encode(value)


def policy(records, **changes):
    names = sorted(records)
    value = dict(schema=1, runtime_sha256=RUNTIME, model_manifest_sha256=MODEL,
                 revision=REVISION, platform='windows-x64',
                 imports=[dict(binary='llama-cli.exe', dlls=names)],
                 external=[dict(name=n, evidence_sha256=pin(records[n])) for n in names])
    value.update(changes)
    return encode(value)


def check(records=None, raw=None, **changes):
    records = {NAME: record()} if records is None else records
    raw = policy(records) if raw is None else raw
    args = dict(expected_sha256=pin(raw), runtime_sha256=RUNTIME,
                model_manifest_sha256=MODEL, revision=REVISION,
                windows_build=BUILD, records=records, approved=True,
                halt_check=lambda: False)
    args.update(changes)
    return inspect_dependency_evidence(raw, **args)


class DependencyEvidenceTests(unittest.TestCase):
    def test_matches_bytes_and_scope_without_authority(self):
        receipt = check()
        self.assertEqual(receipt.record_count, 1)
        self.assertEqual(receipt.runtime_sha256, RUNTIME)
        self.assertEqual(receipt.windows_build, BUILD)
        self.assertFalse(receipt.loader_verified)
        self.assertFalse(receipt.binary_bytes_verified)
        self.assertFalse(receipt.evidence_authenticated)
        self.assertFalse(receipt.execution_authority)
        self.assertFalse(receipt.external_authority)

    def test_missing_extra_and_changed_records(self):
        original = policy({NAME: record()})
        for records in ({}, {NAME: record(), 'other.dll': record('other.dll')},
                        {NAME: record(resolved_sha256='e'*64)}):
            with self.subTest(records=records.keys()), self.assertRaises(ValueError):
                check(records, original)

    def test_re_pinned_wrong_scope_rejected(self):
        for changes in (dict(runtime_sha256='f'*64), dict(model_manifest_sha256='f'*64),
                        dict(revision='f'*40), dict(windows_build='10.0.26000.1'),
                        dict(platform='linux-x64'), dict(name='other.dll'),
                        dict(resolved_name='../bad.dll'), dict(resolved_sha256='latest'),
                        dict(extra=True), dict(schema=True)):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                check({NAME: record(**changes)})

    def test_policy_pin_scope_and_order(self):
        for changes in (dict(expected_sha256='f'*64), dict(runtime_sha256='f'*64),
                        dict(windows_build='latest')):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                check(**changes)
        records = {NAME: record()}
        raw = policy(records, external=[dict(name=NAME, evidence_sha256=pin(record()))]*2)
        with self.assertRaises(ValueError):
            check(records, raw)

    def test_duplicate_json_and_bounded_records(self):
        for raw in (b'{"schema":1,"schema":1}', b'x'*32769, b''):
            with self.subTest(size=len(raw)), self.assertRaises(ValueError):
                check({NAME: raw})
        with self.assertRaises(ValueError):
            check(raw=b'{"schema":1,"schema":1}')

    def test_empty_and_multiple_records(self):
        self.assertEqual(check({}).record_count, 0)
        records = {NAME: record(), 'api-ms-win-core-test.dll': record('api-ms-win-core-test.dll', resolved_name=NAME)}
        self.assertEqual(check(records).record_count, 2)

    def test_decline_and_halt(self):
        for changes in (dict(approved=False), dict(approved=1), dict(halt_check=lambda: None),
                        dict(halt_check=lambda: True)):
            with self.assertRaises(PermissionError):
                check(raw=b'bad', **changes)
        calls = iter((False, True))
        with self.assertRaises(PermissionError):
            check(halt_check=lambda: next(calls))

    def test_policy_does_not_inherit_review_authority(self):
        receipt = check()
        self.assertFalse(receipt.policy_graph_verified)
        self.assertFalse(receipt.execution_authority)


if __name__ == '__main__':
    unittest.main()
