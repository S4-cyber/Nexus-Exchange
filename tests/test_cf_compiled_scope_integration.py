"""Real SQLite cross-store linkage using owned synthetic release data."""
from datetime import timedelta
from hashlib import sha256
import unittest

from nexus_exchange.cf_compiled_scope import link_cf_compiled_scope
from nexus_exchange.cf_search import CfQuery, _notice
from nexus_exchange.lead_store import LeadStore
from nexus_exchange.ocds_adapter import map_active_tender
from nexus_exchange.opportunity_archive import OpportunityArchive
from test_cf_compiled_scope import NOW, RELEASE, PUBLISHER, URL, KEY, manifest


class CompiledScopeIntegrationTests(unittest.TestCase):
    def test_real_archives_preserve_scope_and_reject_newer_observation(self):
        raw = manifest()
        item = map_active_tender(PUBLISHER, RELEASE, URL, NOW.isoformat())
        query = CfQuery(NOW-timedelta(hours=2), NOW, '30')
        event = dict(RELEASE, tag=['tender'], initiationType='tender')
        event['tender'] = dict(RELEASE['tender'],
                               classification=dict(scheme='CPV', id='30200000'))
        observed = _notice(event, query, NOW)
        report = dict(format='nexus-cf-research-v1', leads=[observed],
                      returned=1, page_sha256=['e'*64], truncated=False)
        with LeadStore(':memory:') as store, OpportunityArchive(':memory:') as archive:
            store.record(report, now=NOW, halted=False)
            archive.record([item])
            selected = store.browse(now=NOW, source='uk_contracts', lead_key=KEY,
                                    limit=1, halted=False)['leads'][0]
            args = dict(raw=raw, manifest_sha256=sha256(raw).hexdigest(), scout_key=KEY,
                        scout_sha256=selected['observation_sha256'],
                        compiled_key=item.opportunity.key,
                        compiled_sha256=archive.match_latest_observation(item, now=NOW),
                        lead_store=store, archive=archive, confirmed=True,
                        halt_check=lambda:False)
            result = link_cf_compiled_scope(now=NOW, **args)
            self.assertNotEqual(result.scout_key, result.compiled_key)
            self.assertTrue(set(selected['blockers']) <= set(result.holds))
            self.assertFalse(result.external_authority)
            later = NOW+timedelta(minutes=1)
            report['leads'] = [_notice(event, query, later)]
            store.record(report, now=later, halted=False)
            with self.assertRaises(ValueError):
                link_cf_compiled_scope(now=later, **args)
