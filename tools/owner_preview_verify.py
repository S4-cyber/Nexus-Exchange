"""Explicit owner-machine smoke checks of a reviewed, unsigned v3 preview.

Run from a trusted source checkout, in a separate offline test account with
no commercial data or credentials. Pins must come from independently reviewed
CI evidence, not from the selected bundle. This is not a sandbox, signature,
authentication, process-tree containment, or release acceptance mechanism.
"""
import argparse
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys

from nexus_exchange.preview_bundle import verify_bundle

_STAGES = (('self-test', 180), ('gui-self-test', 240),
           ('fixture-process-self-test', 180), ('recovery-self-test', 240),
           ('genesis-self-test', 240))
_ENV = frozenset(('SYSTEMROOT', 'WINDIR', 'SYSTEMDRIVE', 'COMSPEC', 'PATH',
                 'PATHEXT', 'TEMP', 'TMP', 'USERPROFILE', 'LOCALAPPDATA',
                 'APPDATA', 'PROGRAMDATA', 'HOMEDRIVE', 'HOMEPATH', 'OS',
                 'PROCESSOR_ARCHITECTURE', 'NUMBER_OF_PROCESSORS'))


def _hex(value, width):
    return type(value) is str and re.fullmatch('[0-9a-f]{%d}' % width, value) is not None


def _ordinary_directory(path):
    if '..' in path.parts or str(path).startswith('\\\\'):
        raise ValueError('local ordinary preview directory required')
    for item in (*path.parents, path):
        info = item.lstat()
        if (not stat.S_ISDIR(info.st_mode) or getattr(info, 'st_file_attributes', 0)
                & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0)):
            raise ValueError('local ordinary preview directory required')


def run_preview_checks(directory, *, commit, tree, run_id, attempt, event,
                       manifest_sha256, confirmed=None, platform=None, run=None):
    """Require every CI pin and explicit consent; stop on any failure or drift.

    The optional platform and process runner are trusted fixture hooks only.
    A passing receipt describes local smoke exit codes, not independent
    acceptance or actual commercial operation. Rechecks are snapshots only.
    """
    if (not _hex(commit, 40) or not _hex(tree, 40) or not _hex(manifest_sha256, 64)
            or any(type(n) is not int or not 1 <= n <= 10**16 for n in (run_id, attempt))
            or type(event) is not str or event not in ('push', 'pull_request', 'workflow_dispatch')):
        raise ValueError('independent CI pins required')
    platform = sys.platform if platform is None else platform
    run = subprocess.run if run is None else run
    build = dict(checkout_commit=commit, checkout_tree=tree, run_id=run_id,
                 run_attempt=attempt, event=event)
    receipt = dict(format='nexus-owner-preview-smoke-v1', build=build,
                   manifest_sha256=manifest_sha256, status='blocked', checks=[],
                   frozen_smoke_checks_passed=False, publisher_authenticated=False,
                   release_accepted=False, external_authority=False)
    if confirmed is not True or platform != 'win32':
        receipt['reason'] = 'WINDOWS_AND_EXPLICIT_CONFIRMATION_REQUIRED'
        return receipt
    path = Path(directory).absolute()
    pins = dict(expected_commit=commit, expected_tree=tree, expected_run=run_id,
                expected_attempt=attempt, expected_event=event,
                expected_manifest_sha256=manifest_sha256, require_security_reports=True,
                require_recovery_smoke=True, strict_directory=True)

    def inspect():
        _ordinary_directory(path)
        value = verify_bundle(path, **pins)
        if value['build'] != build or value['manifest_sha256'] != manifest_sha256:
            raise ValueError('preview identity mismatch')
        return value

    try:
        initial = inspect()
        genesis = initial['source_diagnostic']['report_sha256']
        if not _hex(genesis, 64):
            raise ValueError('invalid Genesis pin')
    except (ValueError, OSError, KeyError, TypeError):
        receipt['reason'] = 'BUNDLE_NOT_VERIFIED'
        return receipt
    env = {key: value for key, value in os.environ.items() if key.upper() in _ENV}
    for name, timeout in _STAGES:
        args = [str(path / 'NexusExchange.exe'), '--' + name]
        if name == 'genesis-self-test':
            args.append('--genesis-expected-sha256=' + genesis)
        try:
            result = run(args, cwd=path, shell=False, check=False, timeout=timeout,
                         env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            receipt['checks'].append(dict(name=name, status='timed_out'))
            receipt['status'] = 'failed'
            return receipt
        except (OSError, subprocess.SubprocessError):
            receipt['checks'].append(dict(name=name, status='unable_to_run'))
            receipt['status'] = 'failed'
            return receipt
        code = result.returncode
        passed = type(code) is int and code == 0
        receipt['checks'].append(dict(name=name, status='passed' if passed else 'failed'))
        if not passed:
            receipt['status'] = 'failed'
            return receipt
        try:
            if inspect() != initial:
                raise ValueError('preview changed')
        except (ValueError, OSError, KeyError, TypeError):
            receipt['reason'] = 'BUNDLE_CHANGED_DURING_VERIFICATION'
            return receipt
    receipt['status'] = 'passed'
    receipt['frozen_smoke_checks_passed'] = True
    return receipt


def inspect_pass_receipt(line, *, commit, tree, run_id, attempt, event, manifest_sha256):
    """Compare an untrusted claimed pass to independent CI pins; never authenticate it."""
    denied = 'owner preview receipt not matched'
    if (not _hex(commit, 40) or not _hex(tree, 40) or not _hex(manifest_sha256, 64)
            or any(type(n) is not int or not 1 <= n <= 10**16 for n in (run_id, attempt))
            or type(event) is not str or event not in ('push', 'pull_request', 'workflow_dispatch')):
        raise ValueError(denied)
    prefix = 'NEXUS_OWNER_PREVIEW '
    if (type(line) is not str or len(line) > 4096 or not line.isascii()
            or not line.startswith(prefix) or any(ord(c) < 32 or ord(c) == 127 for c in line)):
        raise ValueError(denied)

    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(denied)
            result[key] = value
        return result

    expected = dict(format='nexus-owner-preview-smoke-v1',
                    build=dict(checkout_commit=commit, checkout_tree=tree, run_id=run_id,
                               run_attempt=attempt, event=event),
                    manifest_sha256=manifest_sha256, status='passed',
                    checks=[dict(name=name, status='passed') for name, _ in _STAGES],
                    frozen_smoke_checks_passed=True, publisher_authenticated=False,
                    release_accepted=False, external_authority=False)
    try:
        supplied = json.loads(line[len(prefix):], object_pairs_hook=unique)
        # Canonical JSON comparison distinguishes booleans, integers and floats.
        if json.dumps(supplied, sort_keys=True, allow_nan=False) != json.dumps(expected, sort_keys=True):
            raise ValueError(denied)
    except (ValueError, TypeError, RecursionError, OverflowError):
        raise ValueError(denied) from None
    return dict(receipt_matches=True, owner_authenticated=False, execution_verified=False,
                release_accepted=False, external_authority=False)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory')
    parser.add_argument('--commit', required=True)
    parser.add_argument('--tree', required=True)
    parser.add_argument('--run-id', required=True, type=int)
    parser.add_argument('--attempt', required=True, type=int)
    parser.add_argument('--event', required=True, choices=('push', 'pull_request', 'workflow_dispatch'))
    parser.add_argument('--manifest-sha256', required=True)
    parser.add_argument('--confirm-reviewed-unsigned', action='store_true',
                        help='Confirm independent review and isolated offline test environment')
    args = parser.parse_args(argv)
    try:
        receipt = run_preview_checks(args.directory, commit=args.commit, tree=args.tree,
                                     run_id=args.run_id, attempt=args.attempt, event=args.event,
                                     manifest_sha256=args.manifest_sha256,
                                     confirmed=args.confirm_reviewed_unsigned)
    except ValueError:
        parser.error('Valid independent CI pins required.')
    print('NEXUS_OWNER_PREVIEW ' + json.dumps(receipt, sort_keys=True), flush=True)
    return 0 if receipt['status'] == 'passed' else 1


if __name__ == '__main__':
    sys.exit(main())
