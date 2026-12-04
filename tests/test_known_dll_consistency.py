import unittest
from unittest.mock import patch

from nexus_exchange.known_dll_consistency import inspect_known_dll_consistency


class KnownDllConsistencyTests(unittest.TestCase):
    graph = (('helper.dll', ('kernel32.dll',)),
             ('llama-cli.exe', ('api-ms-test.dll', 'helper.dll', 'kernel32.dll')))
    bindings = (('api-ms-test.dll', 'kernelbase.dll', 'a' * 64),
                ('kernel32.dll', 'kernel32.dll', 'b' * 64))
    registry = ('kernel32.dll', 'kernelbase.dll')

    def inspect(self, graph=None, bindings=None, **kwargs):
        options = dict(approved=True, halt_check=lambda: False)
        options.update(kwargs)
        return inspect_known_dll_consistency(
            self.graph if graph is None else graph,
            self.bindings if bindings is None else bindings, **options)

    @patch('nexus_exchange.windows_known_dlls._read_names')
    def test_direct_and_unresolved(self, read):
        read.return_value = self.registry
        result = self.inspect()
        self.assertEqual(result.direct_known, ('kernel32.dll',))
        self.assertEqual(result.unresolved, ('api-ms-test.dll',))
        self.assertFalse(result.loader_verified)
        self.assertFalse(result.execution_authority)
        self.assertFalse(result.external_authority)
        self.assertEqual(read.call_count, 2)

    @patch('nexus_exchange.windows_known_dlls._read_names')
    def test_bundled_collision_even_if_not_imported(self, read):
        read.return_value = self.registry
        graph = (('Kernel32.dll', ()), ('llama-cli.exe', ()))
        with self.assertRaisesRegex(ValueError, 'BUNDLED_COLLISION'):
            self.inspect(graph, ())

    @patch('nexus_exchange.windows_known_dlls._read_names')
    def test_known_name_cannot_redirect(self, read):
        read.return_value = self.registry
        bindings = (self.bindings[0], ('kernel32.dll', 'kernelbase.dll', 'a' * 64))
        with self.assertRaisesRegex(ValueError, 'KNOWN_REDIRECT'):
            self.inspect(bindings=bindings)

    @patch('nexus_exchange.windows_known_dlls._read_names')
    def test_scope_before_registry(self, read):
        with self.assertRaisesRegex(ValueError, 'BINDING_SCOPE'):
            self.inspect(bindings=self.bindings[:1])
        read.assert_not_called()

    @patch('nexus_exchange.windows_known_dlls._read_names')
    def test_invalid_graph_before_registry(self, read):
        for graph in ((('llama-cli.exe', ('NUL.dll',)),),
                      (('Helper.dll', ()), ('helper.dll', ()), ('llama-cli.exe', ())),
                      (('llama-cli.exe', ('kernel32.dll', 'kernel32.dll')),)):
            with self.subTest(graph=graph), self.assertRaises(ValueError):
                self.inspect(graph, ())
        read.assert_not_called()

    @patch('nexus_exchange.windows_known_dlls._read_names')
    def test_invalid_binding_before_registry(self, read):
        for bindings in ((self.bindings[0], ('kernel32.dll', 'kernel32.dll', 'x' * 64)),
                         (self.bindings[0], self.bindings[0])):
            with self.subTest(bindings=bindings), self.assertRaises(ValueError):
                self.inspect(bindings=bindings)
        read.assert_not_called()

    @patch('nexus_exchange.windows_known_dlls._read_names')
    def test_registry_drift(self, read):
        read.side_effect = [self.registry, ('kernelbase.dll',)]
        with self.assertRaisesRegex(ValueError, 'REGISTRY_CHANGED'):
            self.inspect()

    @patch('nexus_exchange.windows_known_dlls._read_names')
    def test_denied_and_halted(self, read):
        for options in (dict(approved=1), dict(halt_check=lambda: True),
                        dict(halt_check=None)):
            with self.subTest(options=options), self.assertRaises(PermissionError):
                self.inspect(**options)
        read.assert_not_called()

    @patch('nexus_exchange.windows_known_dlls._read_names')
    def test_external_alias_into_bundle_rejected(self, read):
        bindings = (('api-ms-test.dll', 'helper.dll', 'a' * 64), self.bindings[1])
        with self.assertRaisesRegex(ValueError, 'BINDING_SCOPE'):
            self.inspect(bindings=bindings)
        read.assert_not_called()
