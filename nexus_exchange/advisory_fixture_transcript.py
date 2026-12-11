"""Owner-side exact transcript verification for the fixed synthetic fixture.

Call only after reconstructing the trusted advisory request. This does not
establish child identity, source authenticity, inference or action authority.
"""
from hashlib import sha256
import json

FIXTURE_MODEL_SHA256 = sha256(b"nexus-owned-advisory-fixture-v1;not-model-weights").hexdigest()


def verify_fixed_fixture_transcript(raw, request):
    """Independently enforce the fixture's full output at the review boundary.

    Other model IDs retain the general advisory schema. This is not a model
    allowlist: the runtime still permits only its fixed synthetic worker.
    """
    if request['model_sha256'] != FIXTURE_MODEL_SHA256:
        return
    rows = []
    for field in request['fields']:
        refs = field['reference_ids']
        rows.append({'field': field['field'], 'reason': field['state'],
                     'reference_id': refs[0] if refs else None})
    expected = {'format': 'nexus-local-advice-response-v1',
                'model_sha256': request['model_sha256'],
                'request_sha256': request['request_sha256'], 'advice': rows}
    encoded = json.dumps(expected, ensure_ascii=True, sort_keys=True,
                         separators=(',', ':'), allow_nan=False).encode('ascii')
    if type(raw) is not bytes or raw != encoded:
        raise ValueError('fixed synthetic advisory transcript mismatch')
