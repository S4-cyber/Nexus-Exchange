"""Canonical offline task identity for the fixed SAM registration query.

A trusted owner coordinator must supply the existing protected ledger key and
validated request inputs. Neither agents nor callers may select a task ID for
future dispatch. This helper does not allocate permission, provision storage,
verify key role or enable a network call. Never log its inputs or outputs.
"""
from hashlib import sha256
import hmac

from .sam_registration_binding import request_binding

_TASK_DOMAIN = b'nexus.sam-registration-task.v1\0'


def canonical_registration_scope(secret, uei, api_key):
    """Derive opaque task and exact request binding without retaining inputs.

    One entity has one lifetime research task under this key and domain. A
    changed API key changes the request binding, not the task; existing ledger
    rules then require review instead of resetting attempts. A later authorized
    revalidation campaign needs an independently reviewed allocation policy.
    Existing arbitrary-ID histories are not migrated or reconciled here.
    """
    binding = request_binding(secret, uei, api_key)
    task = hmac.new(secret, _TASK_DOMAIN + uei.encode('ascii'), sha256).hexdigest()[:32]
    return {'task': task, 'binding': binding}
