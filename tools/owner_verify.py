"""Run fixed source/fixture checks in an owner-controlled clean development checkout.

Not a sandbox, package build, signing tool, or release acceptance. Never run
unreviewed checkout code or use a workstation holding commercial credentials.
Use a dedicated clean checkout with no ignored files; keep virtual environments
and build outputs outside it. Use an exact-byte checkout (no line-ending
conversion or content filters).
Only the final NEXUS_OWNER_VERIFY JSON line is intended for sharing.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys

_PIN = re.compile(r'[0-9a-f]{40}')
_STAGES = (
    ('source', ('-m', 'nexus_exchange.release_security', 'source', '.'), 120),
    ('unit', ('-m', 'unittest', 'discover', '-s', 'tests', '-q'), 1200),
    ('desktop', ('desktop.py', '--self-test'), 120),
    ('gui', ('desktop.py', '--gui-self-test'), 180),
    ('fixture-process', ('desktop.py', '--fixture-process-self-test'), 120),
    ('genesis', ('desktop.py', '--genesis-self-test'), 180),
    ('recovery', ('desktop.py', '--recovery-self-test'), 180),
)


_MAX_TRACKED_FILES = 4096
_MAX_TRACKED_FILE_BYTES = 32 * 1024 * 1024
_MAX_TRACKED_BYTES = 128 * 1024 * 1024
_INDEX_ENTRY = re.compile(r'H 100(?:644|755) ([0-9a-f]{40}) 0\t(.+)', re.DOTALL)


def _ordinary_stat(path, *, directory):
    info = path.lstat()
    if (getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or not (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode))):
        raise ValueError('Nonordinary tracked path.')
    return info


def _exact_index_bytes(root, listing):
    """Compare physical bytes to stage-zero Git blob identities, without filters.

    This supplements status checks on a trusted, closed development checkout;
    it is not OS isolation, a concurrent filesystem lock or a signature.
    """
    entries = listing.split('\0')
    if not 1 <= len(entries) - 1 <= _MAX_TRACKED_FILES or entries[-1] != '':
        return False
    remaining = _MAX_TRACKED_BYTES
    seen = set()
    for entry in entries[:-1]:
        match = _INDEX_ENTRY.fullmatch(entry)
        if match is None:
            return False
        expected, name = match.groups()
        parts = name.split('/')
        if (name in seen or '\\' in name or ':' in name or '\ufffd' in name
                or any(part in ('', '.', '..') or part.casefold() == '.git' for part in parts)):
            return False
        seen.add(name)
        path = root
        for part in parts[:-1]:
            path = path / part
            _ordinary_stat(path, directory=True)
        path = path / parts[-1]
        info = _ordinary_stat(path, directory=False)
        size = info.st_size
        if not 0 <= size <= min(remaining, _MAX_TRACKED_FILE_BYTES):
            return False
        remaining -= size
        # Git's SHA-1 blob identity, not a new cryptographic trust mechanism.
        digest = hashlib.sha1(usedforsecurity=False)
        digest.update(('blob %d\0' % size).encode('ascii'))
        with path.open('rb') as stream:
            unread = size
            while unread:
                block = stream.read(min(unread, 65536))
                if not block:
                    return False
                digest.update(block)
                unread -= len(block)
            if stream.read(1):
                return False
        if digest.hexdigest() != expected:
            return False
    return True


def verify(root, expected_commit, *, platform=None, run=None):
    """Return a bounded, redacted receipt. The trusted runner is injectable for tests."""
    if type(expected_commit) is not str or not _PIN.fullmatch(expected_commit):
        raise ValueError('Expected a full lowercase Git commit SHA.')
    root = Path(root).resolve()
    platform = sys.platform if platform is None else platform
    run = subprocess.run if run is None else run
    windows = platform == 'win32'
    # Descendant Python fixture processes should not inherit alternate module
    # paths or create bytecode in the clean checkout. Git must also inspect
    # the requested checkout, not an inherited alternate index or worktree.
    # These checks are not OS isolation or protection against a hostile Git.
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(('PYTHON', 'GIT_'))}
    env.update(PYTHONDONTWRITEBYTECODE='1', PYTHONNOUSERSITE='1')
    report = dict(format='nexus-owner-verify-v1', commit=expected_commit,
                  platform='windows' if windows else 'non-windows',
                  python='.'.join(str(v) for v in sys.version_info[:3]),
                  status='blocked', checks=[], windows_native_checks_run=False,
                  frozen_executable_verified=False, release_accepted=False,
                  external_authority=False)

    def git(*args):
        result = run(['git', '--no-replace-objects', '--no-optional-locks',
                      '-c', 'core.fsmonitor=false', *args],
                     cwd=root, shell=False, timeout=15, capture_output=True,
                     encoding='utf-8', errors='replace', check=False, env=env)
        if result.returncode != 0:
            raise OSError('Git verification failed.')
        return result.stdout

    def ready():
        try:
            return (Path(git('rev-parse', '--show-toplevel').strip()).resolve() == root
                    and git('rev-parse', '--verify', 'HEAD^{commit}').strip() == expected_commit
                    # A replacement object may retain the pinned HEAD name while
                    # changing the tree it denotes. Reject even benign replacements.
                    and git('for-each-ref', '--format=%(refname)', 'refs/replace') == ''
                    and _exact_index_bytes(root, git('ls-files', '-v', '--stage', '-z'))
                    and git('status', '--porcelain=v1', '--untracked-files=all',
                            '--ignored=matching', '--ignore-submodules=none') == '')
        except (OSError, ValueError, subprocess.SubprocessError):
            return False

    if not ready():
        report['reason'] = 'CHECKOUT_NOT_CLEAN_OR_NOT_PINNED'
        return report
    for name, args, timeout in _STAGES:
        if name == 'gui' and not windows:
            report['checks'].append(dict(name=name, status='not_run_non_windows'))
            continue
        try:
            result = run([sys.executable, '-B', '-E', '-s', *args], cwd=root,
                         shell=False, timeout=timeout, check=False, env=env)
        except subprocess.TimeoutExpired:
            report['checks'].append(dict(name=name, status='timed_out'))
            report['status'] = 'failed'
            return report
        except (OSError, subprocess.SubprocessError):
            report['checks'].append(dict(name=name, status='unable_to_run'))
            report['status'] = 'failed'
            return report
        passed = result.returncode == 0
        report['checks'].append(dict(name=name, status='passed' if passed else 'failed',
                                     exit_code=result.returncode))
        if not passed:
            report['status'] = 'failed'
            return report
        if not ready():
            report['reason'] = 'CHECKOUT_CHANGED_DURING_VERIFICATION'
            return report
    report['status'] = 'passed'
    report['windows_native_checks_run'] = windows
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--expected-commit', required=True, help='Reviewed full Git SHA')
    args = parser.parse_args(argv)
    try:
        receipt = verify(Path(__file__).resolve().parents[1], args.expected_commit)
    except ValueError:
        parser.error('Expected a full lowercase Git commit SHA.')
    print('NEXUS_OWNER_VERIFY ' + json.dumps(receipt, sort_keys=True), flush=True)
    return 0 if receipt['status'] == 'passed' else 1


if __name__ == '__main__':
    sys.exit(main())
