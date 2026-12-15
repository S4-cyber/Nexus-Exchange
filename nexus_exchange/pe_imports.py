"""Bounded normal PE import-name inventory, not dependency or loader validation.

Delay/bound imports are unsupported. Dynamic loading, forwarded exports,
API-set resolution, thunk contents and executable behavior remain unverified.
"""
import re
import struct

from .pe_preflight import check_native_header

MAX_DESCRIPTORS = 128
MAX_NAME_BYTES = 128
_NAME = re.compile(rb'[A-Za-z0-9][A-Za-z0-9_.-]{0,122}\.dll', re.I | re.ASCII)


def inspect_imports(prefix, file_size, *, dll, read_at):
    """Return sorted unique lowercase normal DLL names from bounded reads.

    The trusted caller provides exact-length reads of the same open file.
    Header validation runs first. Every requested range is file-backed;
    no memory allocation or read scales with untrusted file size.
    """
    check_native_header(prefix, file_size, dll=dll)
    pe = struct.unpack_from('<I', prefix, 60)[0]
    count = struct.unpack_from('<H', prefix, pe+6)[0]
    opt = pe+24
    table = opt+struct.unpack_from('<H', prefix, pe+20)[0]
    directories = struct.unpack_from('<I', prefix, opt+108)[0]

    def directory(index):
        if index >= directories:
            return (0, 0)
        return struct.unpack_from('<II', prefix, opt+112+8*index)

    if any(directory(11)) or any(directory(13)):
        raise ValueError('RUNTIME_PE_UNSUPPORTED_IMPORTS')
    start, size = directory(1)
    if not start and not size:
        return ()
    if not start or not 20 <= size <= 20*MAX_DESCRIPTORS or size % 20:
        raise ValueError('RUNTIME_PE_IMPORT_DIRECTORY')
    sections = []
    for i in range(count):
        virtual, rva, raw_size, raw_start = struct.unpack_from('<IIII', prefix, table+40*i+8)
        sections.append((rva, min(virtual or raw_size, raw_size), raw_start))

    def mapped(rva):
        for base, length, raw_start in sections:
            if base <= rva < base+length:
                return raw_start+rva-base, base+length-rva
        raise ValueError('RUNTIME_PE_IMPORT_RVA')

    def read(offset, length):
        if not 0 <= offset < offset+length <= file_size:
            raise ValueError('RUNTIME_PE_IMPORT_RANGE')
        data = read_at(offset, length)
        if type(data) is not bytes or len(data) != length:
            raise ValueError('RUNTIME_PE_IMPORT_READ')
        return data

    offset, remaining = mapped(start)
    if size > remaining:
        raise ValueError('RUNTIME_PE_IMPORT_RANGE')
    descriptors = read(offset, size)
    names = set()
    for i in range(0, size, 20):
        original, stamp, chain, name, thunk = struct.unpack_from('<IIIII', descriptors, i)
        if not any((original, stamp, chain, name, thunk)):
            if any(descriptors[i+20:]):
                raise ValueError('RUNTIME_PE_IMPORT_TRAILING')
            return tuple(sorted(names))
        if stamp or chain or not name or not thunk:
            raise ValueError('RUNTIME_PE_IMPORT_DESCRIPTOR')
        offset, remaining = mapped(name)
        raw = read(offset, min(remaining, MAX_NAME_BYTES))
        end = raw.find(b'\0')
        if end < 0 or not _NAME.fullmatch(raw[:end]):
            raise ValueError('RUNTIME_PE_IMPORT_NAME')
        names.add(raw[:end].decode('ascii').lower())
    raise ValueError('RUNTIME_PE_IMPORT_TERMINATOR')
