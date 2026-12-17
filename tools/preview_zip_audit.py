"""Audit an unsigned v2 or v3 preview ZIP against independently obtained CI pins.

No extraction, execution, network access, signature or release authority.
This is a byte-consistency check, not a replacement for preview_bundle's
semantic validation or an owner-machine installation/recovery drill.
"""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import zipfile

NAMES = {'NexusExchange.exe': 128 * 1024**2, 'SHA256.txt': 65,
         'PREVIEW.json': 65536, 'GENESIS.json': 65536,
         'BUILD-INVENTORY.json': 256 * 1024, 'SOURCE-REVIEW.json': 256 * 1024}
MAX_ZIP = 128 * 1024**2


def _hex(value, length):
    if type(value) is not str or not re.fullmatch('[0-9a-f]{%d}' % length, value):
        raise ValueError('invalid expected digest')
    return value


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _canonical(data):
    return json.dumps(data, ensure_ascii=True, sort_keys=True,
                      separators=(',', ':'), allow_nan=False).encode('ascii')


def _decode(raw, field):
    data = json.loads(raw.decode('ascii'))
    if type(data) is not dict or _canonical(data) + b'\n' != raw:
        raise ValueError('noncanonical preview metadata')
    claimed = _hex(data.get(field), 64)
    if _digest(_canonical({k: v for k, v in data.items() if k != field})) != claimed:
        raise ValueError('metadata digest mismatch')
    return data


def _identity(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _ordinary(info):
    return (stat.S_ISREG(info.st_mode)
            and not getattr(info, 'st_file_attributes', 0) & 0x400
            and 1 <= info.st_size <= MAX_ZIP)


def _path_binding(info):
    # Windows path stat and CRT descriptor stat can report different IDs
    # and timestamp precision. Bind native IDs and size across sources;
    # retain full same-source stability checks below.
    identity = _identity(info)
    return identity[:3] if os.name == 'nt' else identity


def _windows_binding(basic, extended, *, wide):
    index = (basic.index_high << 32) | basic.index_low
    full_index = int.from_bytes(bytes(extended.file_id), 'little')
    size = (basic.size_high << 32) | basic.size_low
    if (basic.attributes & 0x410 or not full_index or not 1 <= size <= MAX_ZIP
            or (not wide and (not index or full_index != index))):
        raise ValueError('invalid native archive identity')
    return (extended.volume, full_index, size) if wide else (basic.volume, index, size)


def _opened_snapshot(fd):
    info = os.fstat(fd)
    if not _ordinary(info):
        raise ValueError('invalid opened archive type or size')
    if os.name != 'nt':
        identity = _identity(info)
        return identity, identity
    import ctypes
    from ctypes import wintypes
    import msvcrt
    import sys

    class Basic(ctypes.Structure):
        _fields_ = [('attributes', wintypes.DWORD), ('created', wintypes.FILETIME),
                    ('accessed', wintypes.FILETIME), ('written', wintypes.FILETIME),
                    ('volume', wintypes.DWORD), ('size_high', wintypes.DWORD),
                    ('size_low', wintypes.DWORD), ('links', wintypes.DWORD),
                    ('index_high', wintypes.DWORD), ('index_low', wintypes.DWORD)]

    class Extended(ctypes.Structure):
        _fields_ = [('volume', ctypes.c_uint64), ('file_id', ctypes.c_ubyte * 16)]

    kernel = ctypes.WinDLL('kernel32.dll', winmode=0x800)
    query = kernel.GetFileInformationByHandle
    query.argtypes = [wintypes.HANDLE, ctypes.POINTER(Basic)]
    query.restype = wintypes.BOOL
    wide_query = kernel.GetFileInformationByHandleEx
    wide_query.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    wide_query.restype = wintypes.BOOL
    handle = msvcrt.get_osfhandle(fd)
    basic, extended = Basic(), Extended()
    if (not query(handle, ctypes.byref(basic))
            or not wide_query(handle, 18, ctypes.byref(extended), ctypes.sizeof(extended))):
        raise ValueError('native archive identity unavailable')
    binding = _windows_binding(basic, extended, wide=sys.version_info >= (3, 12))
    if binding[2] != info.st_size:
        raise ValueError('native archive size mismatch')
    return binding, (_identity(info), extended.volume, bytes(extended.file_id),
                     basic.attributes, basic.links, basic.created.dwLowDateTime,
                     basic.created.dwHighDateTime, basic.written.dwLowDateTime,
                     basic.written.dwHighDateTime)


def _ci_number(value):
    if type(value) is not int or not 1 <= value <= 10**16:
        raise ValueError('invalid CI identifier')
    return value


def _build_identity(build):
    if type(build) is not dict or set(build) != {
            'checkout_commit', 'checkout_tree', 'run_id', 'run_attempt', 'event'}:
        raise ValueError('invalid build identity')
    _hex(build['checkout_commit'], 40)
    _hex(build['checkout_tree'], 40)
    _ci_number(build['run_id'])
    _ci_number(build['run_attempt'])
    if type(build['event']) is not str or build['event'] not in (
            'push', 'pull_request', 'workflow_dispatch'):
        raise ValueError('unsupported CI event')
    return build


def _expected_checkout(expected, expected_checkout_commit, expected_event):
    """Require all five independent CI pins for exact checkout verification."""
    if expected_checkout_commit is None and expected_event is None:
        return None
    _hex(expected[0], 40)
    _ci_number(expected[1])
    _ci_number(expected[2])
    _hex(expected_checkout_commit, 40)
    if type(expected_event) is not str or expected_event not in (
            'push', 'pull_request', 'workflow_dispatch'):
        raise ValueError('unsupported expected CI event')
    return expected_checkout_commit, expected_event


def _check_checkout(build, expected_checkout):
    if expected_checkout is None:
        return False
    if (build['checkout_commit'], build['event']) != expected_checkout:
        raise ValueError('preview checkout scope mismatch')
    return True


def _check_smoke_declarations(manifest, require_recovery_smoke):
    """Verify the producer's versioned sequence even without checkout pins."""
    version = manifest.get('format')
    if version not in ('nexus-windows-preview-bundle-v2', 'nexus-windows-preview-bundle-v3'):
        raise ValueError('unsupported preview format')
    recovery = version == 'nexus-windows-preview-bundle-v3'
    if require_recovery_smoke and not recovery:
        raise ValueError('dedicated recovery declaration required')
    steps = ['self-test', 'gui-self-test', 'fixture-process-self-test']
    if recovery:
        steps.append('recovery-self-test')
    steps.append('genesis-self-test')
    if manifest.get('packaged_smoke_steps') != steps:
        raise ValueError('preview packaged smoke declarations mismatch')
    return recovery


def audit_zip(path, *, zip_sha256, manifest_sha256, expected_tree=None,
              expected_run_id=None, expected_run_attempt=None,
              expected_checkout_commit=None, expected_event=None, require_recovery_smoke=False):
    """Check trusted digest pins and, optionally, an entire expected CI scope.

    Obtain scope pins independently of the downloaded archive. A tree pin
    permits a PR merge checkout only when its reviewed source tree matches.
    Supply both checkout commit and event in addition to the three existing pins
    to check exact CI scope. The declared smoke sequence must match the
    manifest version. Only v3 declares the dedicated recovery check. This
    does not establish actual smoke execution, publisher identity or release acceptance.
    """
    if type(require_recovery_smoke) is not bool:
        raise ValueError('explicit recovery policy required')
    _hex(zip_sha256, 64)
    _hex(manifest_sha256, 64)
    expected = (expected_tree, expected_run_id, expected_run_attempt)
    check_build = any(value is not None for value in expected)
    if check_build:
        _hex(expected_tree, 40)
        _ci_number(expected_run_id)
        _ci_number(expected_run_attempt)
    expected_checkout = _expected_checkout(expected, expected_checkout_commit, expected_event)
    path = Path(path)
    observed = path.lstat()
    if not _ordinary(observed):
        raise ValueError('invalid archive size or type')
    flags = os.O_RDONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
    with os.fdopen(os.open(path, flags), 'rb') as handle, io.BytesIO() as snapshot:
        binding, initial = _opened_snapshot(handle.fileno())
        if _path_binding(observed) != binding:
            raise ValueError('archive changed before audit')
        digest = hashlib.sha256()
        total = 0
        while True:
            chunk = handle.read(65536)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_ZIP:
                raise ValueError('archive exceeds byte budget')
            digest.update(chunk)
            snapshot.write(chunk)
        if total != observed.st_size or digest.hexdigest() != zip_sha256:
            raise ValueError('archive digest mismatch')
        # Parse the same bounded bytes that were hashed, not a second read
        # from a potentially mutable source. Retain the final identity checks.
        snapshot.seek(0)
        with zipfile.ZipFile(snapshot) as archive:
            entries = archive.infolist()
            if len(entries) != len(NAMES) or {i.filename for i in entries} != set(NAMES):
                raise ValueError('unexpected archive layout')
            refs, metadata = {}, {}
            for info in entries:
                name = info.filename
                mode = stat.S_IFMT(info.external_attr >> 16)
                if (info.orig_filename != name or info.is_dir() or mode not in (0, stat.S_IFREG)
                        or info.flag_bits & 1 or not 1 <= info.file_size <= NAMES[name]
                        or info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)):
                    raise ValueError('unsupported archive member')
                member_hash = hashlib.sha256()
                size = 0
                retained = bytearray()
                with archive.open(info) as member:
                    while True:
                        chunk = member.read(65536)
                        if not chunk:
                            break
                        if name == 'NexusExchange.exe' and size == 0 and not chunk.startswith(b'MZ'):
                            raise ValueError('missing Windows executable header')
                        size += len(chunk)
                        if size > NAMES[name]:
                            raise ValueError('member exceeds byte budget')
                        member_hash.update(chunk)
                        if name != 'NexusExchange.exe':
                            retained.extend(chunk)
                if size != info.file_size:
                    raise ValueError('member size mismatch')
                refs[name] = dict(bytes=size, sha256=member_hash.hexdigest())
                if name != 'NexusExchange.exe':
                    metadata[name] = bytes(retained)
        manifest = _decode(metadata['PREVIEW.json'], 'manifest_sha256')
        if (manifest['manifest_sha256'] != manifest_sha256
                or manifest.get('kind') != 'UNSIGNED_PORTABLE_PREVIEW'
                or manifest.get('platform') != 'windows-x64'
                or any(manifest.get(k) is not False for k in ('signed', 'publisher_authenticated',
                    'production_ready', 'release_eligible', 'external_authority', 'actual_revenue_verified'))):
            raise ValueError('unexpected manifest identity or authority')
        build = _build_identity(manifest.get('build'))
        if check_build and (build['checkout_tree'], build['run_id'], build['run_attempt']) != expected:
            raise ValueError('preview build scope mismatch')
        exact_checkout_checked = _check_checkout(build, expected_checkout)
        recovery = _check_smoke_declarations(manifest, require_recovery_smoke)
        exe = refs['NexusExchange.exe']
        if (manifest.get('executable') != dict(name='NexusExchange.exe', **exe)
                or metadata['SHA256.txt'] != (exe['sha256'] + '\n').encode('ascii')):
            raise ValueError('executable digest mismatch')
        genesis = _decode(metadata['GENESIS.json'], 'report_sha256')
        if manifest.get('source_diagnostic') != dict(name='GENESIS.json',
                report_sha256=genesis['report_sha256'], **refs['GENESIS.json']):
            raise ValueError('diagnostic digest mismatch')
        security = {}
        for name in ('BUILD-INVENTORY.json', 'SOURCE-REVIEW.json'):
            report = _decode(metadata[name], 'report_sha256')
            security[name] = dict(report_sha256=report['report_sha256'], **refs[name])
        if manifest.get('security_reports') != security:
            raise ValueError('security report digest mismatch')
        final_binding, final = _opened_snapshot(handle.fileno())
        latest = path.lstat()
        if (not _ordinary(latest) or binding != final_binding or initial != final
                or _identity(observed) != _identity(latest) or _path_binding(latest) != final_binding):
            raise ValueError('archive changed during audit')
    return dict(zip_sha256=zip_sha256, manifest_sha256=manifest_sha256,
                executable_sha256=exe['sha256'], build=build, build_pins_checked=check_build,
                exact_checkout_pins_checked=exact_checkout_checked,
                recovery_smoke_declared=recovery,
                verified_members=len(NAMES), release_accepted=False, external_authority=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive')
    parser.add_argument('--zip-sha256', required=True)
    parser.add_argument('--manifest-sha256', required=True)
    parser.add_argument('--expected-tree')
    parser.add_argument('--expected-run-id', type=int)
    parser.add_argument('--expected-run-attempt', type=int)
    parser.add_argument('--expected-checkout-commit')
    parser.add_argument('--expected-event')
    parser.add_argument('--require-recovery-smoke', action='store_true',
                        help='Require the v3 packaged recovery check declaration')
    args = parser.parse_args()
    try:
        receipt = audit_zip(args.archive, zip_sha256=args.zip_sha256,
                            manifest_sha256=args.manifest_sha256, expected_tree=args.expected_tree,
                            expected_run_id=args.expected_run_id,
                            expected_run_attempt=args.expected_run_attempt,
                            expected_checkout_commit=args.expected_checkout_commit,
                            expected_event=args.expected_event,
                            require_recovery_smoke=args.require_recovery_smoke)
    except (OSError, ValueError, KeyError, RuntimeError, zipfile.BadZipFile, RecursionError, MemoryError):
        parser.exit(1, 'Preview archive audit failed.\n')
    print(json.dumps(receipt, sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
