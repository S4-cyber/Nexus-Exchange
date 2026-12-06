"""Review-only cleanup for a trusted owner's newly created suspended child.

No native imports, process discovery, resume, or recovery authority. The
caller owns the exact process handle and guarantees the child is suspended
and has never run. Callbacks are trusted synchronous native-adapter methods,
not agent inputs. Assignment must raise on failure, not return a status.
"""


class CleanupDenied(PermissionError):
    pass


def assign_or_abort(process_handle, *, assign, terminate, wait_exited, timeout_ms=5000):
    """Assign once; on ordinary failure attempt direct termination and verify exit.

    A failed assignment always denies admission, even if the child exits.
    Direct-child exit is not evidence of job-tree drain or permission to
    recover a ledger. The coordinator must retain and close its own handles.
    The wait budget is cooperative, not a bound on native call latency or
    protection against coordinator death before assignment.
    """
    if type(process_handle) is not int or process_handle <= 0:
        raise ValueError('invalid owned process handle')
    if type(timeout_ms) is not int or not 1 <= timeout_ms <= 5000:
        raise ValueError('invalid exit wait budget')
    try:
        assign(process_handle)
    except Exception:
        try:
            terminate(process_handle)
        except Exception:
            # Termination may race an existing exit. Observe the handle even
            # when the termination call itself did not succeed.
            pass
        try:
            observed = wait_exited(process_handle, timeout_ms)
        except Exception:
            observed = False
        if observed is not True:
            raise CleanupDenied('CHILD_EXIT_UNCONFIRMED') from None
        raise CleanupDenied('ASSIGNMENT_FAILED_CHILD_EXIT_OBSERVED') from None
