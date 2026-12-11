import struct
import unittest

from nexus_exchange.pe_imports import inspect_imports


def import_fixture(names=(), *, delay=False):
    """Synthetic layout, not executable. Header at 128, one file-backed section."""
    raw = bytearray(4096)
    raw[:2] = b'MZ'
    struct.pack_into('<I', raw, 60, 128)
    raw[128:132] = b'PE\0\0'
    struct.pack_into('<HHIIIHH', raw, 132, 0x8664, 1, 0, 0, 0, 240, 0x22)
    opt = 152
    struct.pack_into('<H', raw, opt, 0x20b)
    struct.pack_into('<I', raw, opt+16, 4096)
    struct.pack_into('<II', raw, opt+32, 4096, 512)
    struct.pack_into('<II', raw, opt+56, 8192, 512)
    struct.pack_into('<H', raw, opt+68, 3)
    struct.pack_into('<I', raw, opt+108, 16)
    sec = opt+240
    raw[sec:sec+5] = b'.text'
    struct.pack_into('<IIII', raw, sec+8, 3584, 4096, 3584, 512)
    struct.pack_into('<I', raw, sec+36, 0x60000020)
    if names:
        struct.pack_into('<II', raw, opt+120, 4096, (len(names)+1)*20)
        for i, name in enumerate(names):
            off = 1024+i*128
            struct.pack_into('<IIIII', raw, 512+i*20, 4096+256, 0, 0,
                             4096+off-512, 4096+384)
            raw[off:off+len(name)] = name
    if delay:
        struct.pack_into('<II', raw, opt+112+13*8, 4096, 32)
    return bytes(raw)


def modify(raw, offset, fmt, value):
    result = bytearray(raw)
    struct.pack_into(fmt, result, offset, value)
    return bytes(result)


class PeImportsTests(unittest.TestCase):
    def inspect(self, raw, reader=None):
        return inspect_imports(raw[:65536], len(raw), dll=False,
                               read_at=reader or (lambda offset, count: raw[offset:offset+count]))

    def test_empty_and_sorted_casefolded_imports(self):
        self.assertEqual(self.inspect(import_fixture()), ())
        raw = import_fixture((b'KERNEL32.dll', b'ggml.dll', b'kernel32.DLL'))
        self.assertEqual(self.inspect(raw), ('ggml.dll', 'kernel32.dll'))

    def test_delay_bound_and_inconsistent_directory_rejected(self):
        base = import_fixture((b'ggml.dll',))
        for raw in (import_fixture(delay=True), modify(base, 152+112+11*8, '<I', 4096),
                    modify(base, 152+120, '<I', 0), modify(base, 152+124, '<I', 0)):
            with self.assertRaises(ValueError):
                self.inspect(raw)

    def test_out_of_range_rva_and_directory_cap(self):
        base = import_fixture((b'ggml.dll',))
        for raw in (modify(base, 152+120, '<I', 0xffffffff),
                    modify(base, 152+124, '<I', 10260),
                    modify(base, 152+124, '<I', 39),
                    modify(base, 524, '<I', 0xffffffff),
                    modify(base, 524, '<I', 64)):
            with self.assertRaises(ValueError):
                self.inspect(raw)

    def test_requires_terminator_and_zero_trailing_descriptors(self):
        base = import_fixture((b'ggml.dll',))
        for raw in (modify(base, 152+124, '<I', 20),
                    modify(modify(base, 152+124, '<I', 60), 552, '<I', 1)):
            with self.assertRaises(ValueError):
                self.inspect(raw)

    def test_rejects_path_and_non_ascii_and_unterminated_name(self):
        for name in (b'../ggml.dll', b'c:bad.dll', b'bad\\x.dll', b'bad\xff.dll',
                     b'not-dll.exe', b'x'*128):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.inspect(import_fixture((name,)))

    def test_short_read_and_wrong_type_rejected(self):
        raw = import_fixture((b'ggml.dll',))
        for reader in (lambda a,b: b'', lambda a,b: bytearray(raw[a:a+b])):
            with self.assertRaises(ValueError):
                self.inspect(raw, reader)

    def test_unmapped_tail_and_bound_timestamp(self):
        base = import_fixture((b'ggml.dll',))
        for raw in (modify(base, 516, '<I', 1),
                    modify(base, 524, '<I', 4096+3584),
                    modify(base, 524, '<I', 4096+3583)):
            with self.assertRaises(ValueError):
                self.inspect(raw)

    def test_reads_bounded_and_never_outside_file(self):
        raw = import_fixture((b'ggml.dll', b'kernel32.dll'))
        calls = []
        def read_at(offset, count):
            self.assertGreaterEqual(offset, 512)
            self.assertLessEqual(offset+count, len(raw))
            calls.append(count)
            return raw[offset:offset+count]
        self.assertEqual(self.inspect(raw, read_at), ('ggml.dll', 'kernel32.dll'))
        self.assertLessEqual(sum(calls), 60+2*128)


if __name__ == '__main__':
    unittest.main()
