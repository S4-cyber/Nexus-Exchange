"""One-use owner-side staged frame send through a trusted nonblocking adapter.

No pipe creation, native activation, ledger mutation or model dispatch. The
exclusive owner must bind one acquired claim to one sender and one worker,
retain independent pins and original handles, and quarantine every uncertain
transfer. A callback that blocks cannot be interrupted by this helper.
"""
from threading import current_thread
from time import monotonic_ns, sleep

from .ollama_staging import _require_running, open_staged_generate


class _StagedSender:
    def __init__(self, *, frame, ticket, expected_body_sha256, write_chunk,
                 close_writer, halt_check, timeout_ms=5000):
        if not all(callable(cb) for cb in (write_chunk, close_writer, halt_check)):
            raise TypeError('owned writer and halt callbacks required')
        if type(timeout_ms) is not int or not 1 <= timeout_ms <= 5000:
            raise ValueError('invalid staged send budget')
        # Validate the whole immutable frame against independent pins before I/O.
        open_staged_generate(frame, ticket, expected_body_sha256)
        self._owner = current_thread()
        self._frame = frame
        self._write = write_chunk
        self._close = close_writer
        self._halt = halt_check
        self._timeout_ms = timeout_ms
        self._used = False

    def send(self, *, approved=None):
        """Attempt one transfer; None means the callbacks reported completion.

        write_chunk receives <=4096 bytes and returns a positive count or None
        for a confirmed would-block with zero bytes transferred. An exception
        or invalid count is terminal; do not retransmit ambiguous writes.
        close_writer must close the exclusive writer and return None. Before
        successful EOF, failures leave closure to the owner: terminate and
        reconcile rather than accidentally admitting a complete failed frame.
        Even successful EOF is not authenticated receipt, drain or authority.
        """
        if current_thread() is not self._owner or self._used:
            raise PermissionError('staged send owner or attempt denied')
        self._used = True
        frame, self._frame = self._frame, None
        if approved is not True:
            raise PermissionError('explicit staged send consent required')
        last = monotonic_ns()
        deadline = last + self._timeout_ms * 1_000_000

        def guard():
            nonlocal last
            _require_running(self._halt)
            now = monotonic_ns()
            if now < last:
                raise PermissionError('staged send clock invalid')
            last = now
            if now >= deadline:
                raise TimeoutError('staged send deadline exceeded')

        offset = 0
        while offset < len(frame):
            guard()
            chunk = frame[offset:offset + 4096]
            try:
                count = self._write(chunk)
            except Exception:
                raise PermissionError('staged stream write failed') from None
            guard()
            if count is None:
                sleep(min(0.01, (deadline - last) / 1_000_000_000))
                continue
            if type(count) is not int or not 1 <= count <= len(chunk):
                raise ValueError('invalid staged stream write count')
            offset += count
        guard()
        try:
            closed = self._close()
        except Exception:
            raise PermissionError('staged stream close failed') from None
        if closed is not None:
            raise PermissionError('staged stream close unconfirmed')
        guard()
