"""Private bounded adapter for an already owned nonblocking binary pipe.

No pipe creation, mode changes, descriptor duplication, child launch or model
calls. The trusted owner must transfer an original exclusive descriptor, keep
it binary and prevent aliases, external close/reuse and concurrent mode changes.
Metadata is only a drift check, not identity or authentication (especially on
Windows). Uncertain I/O is terminal; no replay or automatic descriptor repair.
"""
import errno
import os
import stat
import sys
from threading import current_thread


def _supported():
    # Windows support for os.get_blocking/set_blocking on pipes began in 3.12.
    # Older Windows Python keeps the rest of the application usable, but this
    # adapter must never substitute a blocking read or write.
    return (os.name == 'posix' or
            (os.name == 'nt' and sys.implementation.name == 'cpython'
             and sys.version_info >= (3, 12)))


def _identity(fd):
    info = os.fstat(fd)
    if not stat.S_ISFIFO(info.st_mode):
        raise PermissionError('owned pipe descriptor required')
    return info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode)


def _check_mode(fd):
    if os.get_blocking(fd) is not False or os.get_inheritable(fd) is not False:
        raise PermissionError('private nonblocking pipe required')


class _OwnedPipeEndpoint:
    def __init__(self, fd, *, direction):
        if type(fd) is not int or fd < 0 or type(direction) is not str or direction not in ('read', 'write'):
            raise ValueError('invalid owned pipe configuration')
        if not _supported():
            raise PermissionError('nonblocking pipe runtime unsupported')
        try:
            identity = _identity(fd)
            _check_mode(fd)
        except Exception:
            raise PermissionError('owned pipe admission denied') from None
        self._owner = current_thread()
        self._fd = fd
        self._identity = identity
        self._direction = direction
        self._busy = False
        self._poisoned = False
        self._ended = False
        self._closed = False

    def _require_owner(self):
        if current_thread() is not self._owner or self._busy:
            raise PermissionError('owned pipe access denied')

    def _io(self, direction, operation, value):
        self._require_owner()
        if self._fd is None or self._poisoned or self._ended or direction != self._direction:
            raise PermissionError('owned pipe access denied')
        self._busy = True
        try:
            if _identity(self._fd) != self._identity:
                raise PermissionError('owned pipe identity changed')
            _check_mode(self._fd)
            try:
                result = operation(self._fd, value)
            except BlockingIOError as exc:
                # Only a confirmed zero-transfer would-block is retryable.
                if exc.errno not in (errno.EAGAIN, errno.EWOULDBLOCK) or getattr(exc, 'characters_written', 0) != 0:
                    raise PermissionError('ambiguous pipe transfer') from None
                return None
            if direction == 'read':
                if type(result) is not bytes or len(result) > value:
                    raise PermissionError('invalid pipe read result')
                if not result:
                    self._ended = True
            elif type(result) is not int or not 1 <= result <= len(value):
                raise PermissionError('invalid pipe write result')
            return result
        except BaseException as exc:
            self._poisoned = True
            if isinstance(exc, Exception):
                raise PermissionError('owned pipe transfer denied') from None
            raise
        finally:
            self._busy = False

    def read_chunk(self, size):
        if type(size) is not int or not 1 <= size <= 4096:
            raise ValueError('invalid pipe read bound')
        return self._io('read', os.read, size)

    def write_chunk(self, chunk):
        if type(chunk) is not bytes or not 1 <= len(chunk) <= 4096:
            raise ValueError('invalid pipe write bound')
        return self._io('write', os.write, chunk)

    def close(self):
        """Close once; uncertainty consumes the slot and must be reconciled."""
        self._require_owner()
        if self._closed:
            return
        if self._fd is None:
            raise PermissionError('owned pipe close unconfirmed')
        self._busy = True
        fd, self._fd = self._fd, None
        try:
            if _identity(fd) != self._identity:
                raise PermissionError('owned pipe identity changed')
            os.close(fd)
            self._closed = True
        except Exception:
            raise PermissionError('owned pipe close unconfirmed') from None
        finally:
            self._busy = False
