import hashlib
import json
import unittest

from nexus_exchange.dependency_review import review_dependencies

RUNTIME = 'a' * 64
MODEL = 'b' * 64
REVISION = 'c' * 40
GRAPH = (('ggml.dll', ('kernel32.dll',)),
         ('llama-cli.exe', ('ggml.dll', 'kernel32.dll')))


def policy(**updates):
    value = dict(schema=1, runtime_sha256=RUNTIME, model_manifest_sha256=MODEL,
                 revision=REVISION, platform='windows-x64',
                 imports=[dict(binary=n, dlls=list(names)) for n, names in GRAPH],
                 external=[dict(name='kernel32.dll', evidence_sha256='d'*64)])
    value.update(updates)
    return json.dumps(value).encode()


def check(raw=None, **updates):
    raw = policy() if raw is None else raw
    args = dict(expected_sha256=hashlib.sha256(raw).hexdigest(),
                runtime_sha256=RUNTIME, model_manifest_sha256=MODEL,
                revision=REVISION, platform='windows-x64', static_imports=GRAPH,
                unbundled_imports=('kernel32.dll',), approved=True,
                halt_check=lambda: False)
    args.update(updates)
    return review_dependencies(raw, **args)


class DependencyReviewTests(unittest.TestCase):
    def test_exact_match_never_grants_authority(self):
        result = check()
        self.assertEqual(result.external_count, 1)
        self.assertEqual(result.binary_count, 2)
        self.assertFalse(result.execution_authority)
        self.assertFalse(result.external_authority)
        self.assertFalse(result.loader_verified)

    def test_pin_and_scope(self):
        for change in (dict(expected_sha256='f'*64), dict(runtime_sha256='f'*64),
                       dict(model_manifest_sha256='f'*64), dict(revision='f'*40),
                       dict(platform='linux-x64')):
            with self.subTest(change=change), self.assertRaises(ValueError):
                check(**change)

    def test_exact_graph_not_just_external_names(self):
        with self.assertRaises(ValueError):
            check(static_imports=(('ggml.dll', ()), GRAPH[1]))
        with self.assertRaises(ValueError):
            check(static_imports=(GRAPH[0], ('llama-cli.exe', ('kernel32.dll',))))

    def test_exact_external_set(self):
        for external in ([], [dict(name='kernel32.dll', evidence_sha256='d'*64),
                               dict(name='extra.dll', evidence_sha256='e'*64)],
                         [dict(name='ggml.dll', evidence_sha256='d'*64)]):
            with self.subTest(external=external), self.assertRaises(ValueError):
                check(policy(external=external))
        with self.assertRaises(ValueError):
            check(unbundled_imports=())

    def test_unsafe_or_unreviewed_names(self):
        for name in ('../kernel32.dll', 'KERNEL32.dll', 'x.dll:stream', 'con.dll'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                check(policy(external=[dict(name=name, evidence_sha256='d'*64)]))
        with self.assertRaises(ValueError):
            check(policy(external=[dict(name='kernel32.dll', evidence_sha256='latest')]))

    def test_duplicate_and_unknown_fields(self):
        for raw in (b'{"schema":1,"schema":1}', policy(extra=True), policy(schema=True),
                    policy(imports=[dict(binary='llama-cli.exe', dlls=['ggml.dll']*2)]),
                    b'x'*65537):
            with self.subTest(raw=raw[:80]), self.assertRaises(ValueError):
                check(raw)

    def test_no_external_imports_is_valid_only_with_exact_empty_set(self):
        graph = (('llama-cli.exe', ()),)
        raw = policy(imports=[dict(binary='llama-cli.exe', dlls=[])], external=[])
        self.assertEqual(check(raw, static_imports=graph, unbundled_imports=()).external_count, 0)

    def test_consent_and_halt(self):
        for updates in (dict(approved=False), dict(approved=1), dict(halt_check=lambda: True),
                        dict(halt_check=lambda: None)):
            with self.assertRaises(PermissionError):
                check(b'bad', **updates)
        calls = iter((False, True))
        with self.assertRaises(PermissionError):
            check(halt_check=lambda: next(calls))

    def test_receipt_shape_and_bounds(self):
        for graph in (list(GRAPH), (GRAPH[0], GRAPH[0], GRAPH[1]),
                      (('llama-cli.exe', tuple('a%d.dll'%i for i in range(128))),),
                      (('ggml.dll', ()),), tuple(reversed(GRAPH))):
            with self.subTest(graph=str(graph)[:70]), self.assertRaises(ValueError):
                check(static_imports=graph)


if __name__ == '__main__':
    unittest.main()
