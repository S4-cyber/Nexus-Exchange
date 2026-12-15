"""Conservative bounded PE32+ header preflight, not Windows loader validation.

Only the first 64 KiB of an already streamed, pinned native file is inspected.
No import resolution, code inspection, publisher check or execution permission.
"""
import struct

PREFIX_LIMIT = 65536


def check_native_header(prefix, file_size, *, dll):
    """Raise ValueError on unsupported/malformed native-header layout."""
    if (type(prefix) is not bytes or type(file_size) is not int or file_size < 64 or
            len(prefix) != min(file_size, PREFIX_LIMIT) or type(dll) is not bool):
        raise ValueError('RUNTIME_PE_PREFIX')

    def u16(offset):
        return struct.unpack_from('<H', prefix, offset)[0]

    def u32(offset):
        return struct.unpack_from('<I', prefix, offset)[0]

    if prefix[:2] != b'MZ':
        raise ValueError('RUNTIME_PE_DOS')
    pe = u32(60)
    if pe < 64 or pe + 24 > len(prefix) or prefix[pe:pe+4] != b'PE\0\0':
        raise ValueError('RUNTIME_PE_SIGNATURE')
    count = u16(pe+6)
    optional_size = u16(pe+20)
    flags = u16(pe+22)
    if (u16(pe+4) != 0x8664 or not 1 <= count <= 96 or not flags & 2 or
            bool(flags & 0x2000) != dll):
        raise ValueError('RUNTIME_PE_MACHINE_OR_TYPE')
    opt = pe+24
    table = opt+optional_size
    end = table+40*count
    if optional_size < 112 or end > len(prefix) or u16(opt) != 0x20b:
        raise ValueError('RUNTIME_PE_OPTIONAL_HEADER')
    entry, section_align, file_align = u32(opt+16), u32(opt+32), u32(opt+36)
    image_size, headers = u32(opt+56), u32(opt+60)
    subsystem, directories = u16(opt+68), u32(opt+108)
    if (not 512 <= file_align <= 65536 or file_align & (file_align-1) or
            section_align < file_align or section_align & (section_align-1) or
            (section_align < 4096 and section_align != file_align) or
            not end <= headers <= min(file_size, PREFIX_LIMIT) or headers % file_align or
            not headers < image_size <= 0x80000000 or image_size % section_align or
            (subsystem not in (2, 3) if dll else subsystem != 3) or
            directories > 16 or 112+8*directories > optional_size):
        raise ValueError('RUNTIME_PE_LAYOUT')
    if directories > 14 and (u32(opt+112+14*8) or u32(opt+116+14*8)):
        raise ValueError('RUNTIME_PE_MANAGED')
    raw_ranges = []
    virtual_end = headers
    executable_entry = False
    for index in range(count):
        sec = table+40*index
        virtual_size, rva, raw_size, raw_start = struct.unpack_from('<IIII', prefix, sec+8)
        span = max(virtual_size, raw_size)
        if (not span or rva < virtual_end or rva % section_align or
                rva+span > image_size):
            raise ValueError('RUNTIME_PE_SECTION_VIRTUAL')
        virtual_end = rva+span
        if raw_size:
            if (raw_start < headers or raw_start % file_align or raw_size % file_align or
                    raw_start+raw_size > file_size):
                raise ValueError('RUNTIME_PE_SECTION_RAW')
            raw_ranges.append((raw_start, raw_start+raw_size))
        if rva <= entry < rva+min(span, raw_size) and u32(sec+36) & 0x20000000:
            executable_entry = True
    raw_ranges.sort()
    if any(a[1] > b[0] for a, b in zip(raw_ranges, raw_ranges[1:])):
        raise ValueError('RUNTIME_PE_SECTION_OVERLAP')
    if not (dll and entry == 0) and not executable_entry:
        raise ValueError('RUNTIME_PE_ENTRY')
