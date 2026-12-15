"""Review-only observation of a newly created suspended job member.

The exclusive trusted coordinator must own a fresh, unnamed job and the exact
process handle returned by creation with the job-list attribute. This module
neither launches nor resumes anything. Membership and count are observations,
not proof of suspension, atomic creation, OS isolation, or recovery authority.
"""


class CreationDenied(PermissionError):
    pass


def verify_created_member(job_handle, process_handle, *, contains, active):
    """Require exact membership and a single active member; no fallback assign.

    Trusted synchronous callbacks must raise on OS failure. Any denial leaves
    cleanup with the owner. No external action or retry is authorized.
    """
    if any(type(h) is not int or h <= 0 for h in (job_handle, process_handle)):
        raise CreationDenied('CREATION_HANDLE_INVALID')
    def query(callback, *args):
        try:
            return callback(*args)
        except Exception:
            raise CreationDenied('CREATION_QUERY_FAILED') from None

    if query(contains, job_handle, process_handle) is not True:
        raise CreationDenied('CREATION_MEMBERSHIP_UNCONFIRMED')
    count = query(active, job_handle)
    if type(count) is not int or count != 1:
        raise CreationDenied('CREATION_COUNT_UNCONFIRMED')
    if query(contains, job_handle, process_handle) is not True:
        raise CreationDenied('CREATION_MEMBERSHIP_UNCONFIRMED')
