"""Historical provenance for aggregate-only duplicate summaries."""
import copy
from hashlib import sha256
import json
import unittest

from nexus_exchange.scoped_provenance import build_provenance, validate_provenance
from nexus_exchange.service_handoff import review_scope

FLAGS = ('requirements_verified','commercial_facts_verified','zero_capital_verified',
         'delivery_feasibility_verified','independently_verified','execution_eligible',
         'external_authority','dispatch_enabled','source_bytes_checked')
STAMP = '2026-11-25T00:01:00.000000+00:00'
CREATED = '2026-11-25T00:02:00.000000+00:00'


def seal(value, key):
    value.pop(key, None)
    value[key] = sha256(json.dumps(value, ensure_ascii=True, sort_keys=True,
        separators=(',', ':'), allow_nan=False).encode('ascii')).hexdigest()
    return value


def fixture():
    context = dict(version=1, source='sam', lead_key='a'*64, profile_revision='b'*64,
                   observation_sha256='c'*64, retrieved_at='2026-11-25T00:00:00.000000+00:00')
    spec = dict(input_sha256='d'*64, columns=['id','name'], key_column='id', expected_rows=2)
    declared = dict(input_format='UTF8_CSV',input_bytes=27,max_cell_chars=30,
        preserve_all_fields=False,requires_deduplication=False,requires_inference=False,
        requires_formulas=False,specification=copy.deepcopy(spec))
    assessment = seal(dict(format='nexus-declared-operator-requirements-v1',
        capability_id='csv_exact_duplicate_summary_v1',catalog_sha256='e'*64,
        declared_input=declared,declared_structure_fits=True,reasons=[],
        **dict.fromkeys((*FLAGS,'capability_verified_for_lead'),False)), 'assessment_sha256')
    review = seal(dict(format='nexus-scoped-service-review-v1',context=copy.deepcopy(context),
        evaluated_at=STAMP,state='DECLARED_STRUCTURE_FITS',source_hold=None,
        source_blockers=['CASH_EXPOSURE_UNKNOWN','OWNER_APPROVAL_REQUIRED'],
        title_assessment_sha256='f'*64,title_hint_matches_declared_service=False,
        requirements_assessment=assessment,**dict.fromkeys(FLAGS,False)),'review_sha256')
    contract = dict(format='nexus-csv-exact-duplicate-summary-contract-v1',context=context,specification=spec)
    report = dict(input_bytes=27)
    return review,contract,report


class DuplicateProvenanceTests(unittest.TestCase):
    def test_round_trip_historical_catalogue_and_detached_copy(self):
        review,contract,report=fixture()
        record=build_provenance(review,review_scope(review),contract,report)
        self.assertEqual(validate_provenance(record,contract,report,CREATED),record)
        self.assertEqual(record['review'],review)
        review['source_blockers'].append('ALTERED')
        self.assertNotEqual(record['review'],review)

    def test_resealed_unsupported_declarations_remain_denied(self):
        for changes in (dict(preserve_all_fields=True),dict(requires_deduplication=True),
                        dict(right_input_bytes=27),dict(input_format='UTF8_JSON_RECORDS')):
            review,contract,report=fixture()
            assessment=review['requirements_assessment']
            assessment['declared_input'].update(changes)
            seal(assessment,'assessment_sha256'); seal(review,'review_sha256')
            with self.subTest(changes=changes),self.assertRaises(ValueError):
                build_provenance(review,review_scope(review),contract,report)

    def test_wrong_contract_byte_count_and_authority_are_denied(self):
        review,contract,report=fixture()
        with self.assertRaises(ValueError):
            build_provenance(review,review_scope(review),dict(contract,format='nexus-csv-deliverable-contract-v2'),report)
        with self.assertRaises(ValueError):
            build_provenance(review,review_scope(review),contract,dict(input_bytes=28))
        review['external_authority']=True
        seal(review,'review_sha256')
        with self.assertRaises(ValueError):
            build_provenance(review,review_scope(review),contract,report)
