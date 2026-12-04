import struct
import unittest

from nexus_exchange.pe_preflight import check_native_header, PREFIX_LIMIT


def fixture_pe(dll=False):
    """Synthetic layout only; not a runnable executable."""
    raw = bytearray(1024)
    raw[:2] = b'MZ'
    struct.pack_into('<I', raw, 60, 128)
    raw[128:132] = b'PE\0\0'
    struct.pack_into('<HHIIIHH', raw, 132, 0x8664, 1, 0, 0, 0, 240,
                     0x2022 if dll else 0x22)
    opt = 152
    struct.pack_into('<H', raw, opt, 0x20b)
    struct.pack_into('<I', raw, opt + 16, 4096)
    struct.pack_into('<II', raw, opt + 32, 4096, 512)
    struct.pack_into('<II', raw, opt + 56, 8192, 512)
    struct.pack_into('<H', raw, opt + 68, 3)
    struct.pack_into('<I', raw, opt + 108, 16)
    sec = opt + 240
    raw[sec:sec+5] = b'.text'
    struct.pack_into('<IIII', raw, sec+8, 512, 4096, 512, 512)
    struct.pack_into('<I', raw, sec+36, 0x60000020)
    return bytes(raw)


def changed(raw, offset, fmt, value):
    buf = bytearray(raw)
    struct.pack_into(fmt, buf, offset, value)
    return bytes(buf)


class PePreflightTests(unittest.TestCase):
    def check(self, raw, dll=False, size=None):
        return check_native_header(raw[:PREFIX_LIMIT], len(raw) if size is None else size, dll=dll)

    def test_fixture_header_only(self):
        self.assertIsNone(self.check(fixture_pe()))
        self.assertIsNone(self.check(fixture_pe(True), True))

    def test_dos_only_and_invalid_offsets(self):
        for raw in (b'MZ'+b'\0'*62, changed(fixture_pe(), 60, '<I', 0),
                    changed(fixture_pe(), 60, '<I', 0xffffffff)):
            with self.subTest(raw=raw[:64]), self.assertRaises(ValueError):
                self.check(raw)

    def test_architecture_and_type(self):
        for offset, fmt, value in ((132, '<H', 0x14c), (132, '<H', 0xaa64),
                                   (152, '<H', 0x10b), (150, '<H', 0x20),
                                   (150, '<H', 0x2022), (220, '<H', 1)):
            with self.subTest(offset=offset, value=value), self.assertRaises(ValueError):
                self.check(changed(fixture_pe(), offset, fmt, value))
        with self.assertRaises(ValueError):
            self.check(fixture_pe(), True)

    def test_truncated_and_excessive_headers(self):
        raw = fixture_pe()
        for value in (raw[:63], raw[:151], raw[:391], raw[:431],
                      changed(raw, 134, '<H', 97), changed(raw, 148, '<H', 111),
                      changed(raw, 148, '<H', 65535), changed(raw, 212, '<I', 400)):
            with self.subTest(size=len(value)), self.assertRaises(ValueError):
                self.check(value)

    def test_directory_count_and_managed_code(self):
        raw = fixture_pe()
        for offset, value in ((260, 17), (260, 0xffffffff), (376, 4096), (380, 72)):
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                self.check(changed(raw, offset, '<I', value))

    def test_raw_and_virtual_bounds(self):
        raw = fixture_pe()
        for offset, value in ((404, 0xffffffff), (408, 1024), (412, 0),
                              (400, 0xffffffff), (208, 4096), (168, 8192), (428, 0x40000040)):
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                self.check(changed(raw, offset, '<I', value))

    def test_prefix_contract(self):
        raw = fixture_pe()
        for prefix, size, dll in ((raw, 1025, False), (raw, 1024, 0),
                                  (raw, True, False), (bytearray(raw), 1024, False)):
            with self.assertRaises(ValueError):
                check_native_header(prefix, size, dll=dll)


if __name__ == '__main__':
    unittest.main()
