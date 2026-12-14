"""Synthetic integration coverage for native public discovery presets."""
from datetime import datetime, timezone, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from nexus_exchange import canada_search, engagement
from nexus_exchange.owner_profile import ProfileStore
from nexus_exchange.discovery_phrases import PUBLIC_SOURCES, CANADA_TITLE_TERMS
from test_canada_search import dataset, notice, NOW, MODIFIED, TITLE, FRENCH_TITLE


class NativeScoutStarterTests(unittest.TestCase):
    def test_canada_one_download_multiple_terms_and_legacy_query(self):
        rows = [notice(1, **{TITLE: 'Software and database support'}),
                notice(2, **{TITLE: 'Document conversion'}),
                notice(3, **{TITLE: '', FRENCH_TITLE: 'Gestion des données'}),
                notice(4, **{TITLE: 'Road repair', FRENCH_TITLE: 'Travaux routiers'})]
        transport = Mock(return_value=(200, dataset(rows), MODIFIED))
        kwargs = dict(approved=True, halt_check=lambda: False, clock=lambda: NOW, transport=transport)
        result = canada_search.search(canada_search.CanadaStarterQuery(), **kwargs)
        transport.assert_called_once_with()
        self.assertEqual(result['source_row_count'], 4)
        self.assertEqual(result['reported_total'], 3)
        self.assertEqual(result['returned'], 3)
        self.assertEqual(result['query'], {'title_keywords': list(CANADA_TITLE_TERMS)})
        self.assertEqual(len({row['notice_id'] for row in result['leads']}), 3)
        self.assertTrue(all(row['external_authority'] is False for row in result['leads']))
        old = canada_search.search(canada_search.CanadaQuery('software'), **kwargs)
        self.assertEqual(old['query'], {'title_keyword': 'software'})
        self.assertEqual(old['returned'], 1)

    def test_source_health_distinguishes_provider_failure_and_stale_snapshot(self):
        from nexus_exchange.sam_search import SearchError
        for code, expected in (("TED_HTTP_FAILURE_400", "HTTP 400"),
                               ("TED_PROVIDER_TIMEOUT", "timed out"),
                               ("CANADA_CSV_INVALID_OR_SCHEMA_CHANGED", "CSV validation"),
                               ("CANADA_RESPONSE_TOO_LARGE_OR_INVALID", "invalid HTTP framing")):
            self.assertIn(expected, engagement.source_failure_detail(SearchError(code)))
        detail = engagement.source_coverage_detail("canada", dict(returned=0, leads=[],
            source_row_count=20, reported_total=0, dataset_freshness="DATASET_STALE"), 0)
        self.assertIn("Dataset is stale", detail)
        self.assertIn("20 dataset rows scanned", detail)
        self.assertNotIn("untrusted", engagement.source_failure_detail(SearchError("untrusted")))

    def test_starter_dispatch_fixed_routes_and_halt(self):
        now = datetime(2026, 12, 13, 12, tzinfo=timezone.utc)
        for source, name in (('ted', 'ted_search'), ('uk_tender', 'fts_search'),
                             ('uk_contracts', 'cf_search'), ('canada', 'canada_search')):
            with self.subTest(source=source), patch('nexus_exchange.engagement.' + name + '.search') as fetch:
                stop = lambda: False
                engagement.search_starter(source, now, stop, prefixes=['72310000'])
                query = fetch.call_args.args[0]
                if source in ('ted', 'uk_contracts'):
                    self.assertEqual(query.cpv_prefix, '72310000')
                if source == 'canada':
                    self.assertTrue(query.include_general)
                self.assertIs(fetch.call_args.kwargs['halt_check'], stop)
                self.assertIs(fetch.call_args.kwargs['approved'], True)
                fetch.reset_mock()
                with self.assertRaises(PermissionError):
                    engagement.search_starter(source, now, lambda: True)
                fetch.assert_not_called()

    def test_first_run_and_saved_source_selection_without_profile_creation(self):
        formats = {'ted': 'nexus-ted-research-v1', 'uk_tender': 'nexus-fts-research-v1',
                   'uk_contracts': 'nexus-cf-research-v1', 'canada': 'nexus-canada-research-v1'}
        seen = []
        def fetch(source, now, stopped, *, prefixes):
            seen.append((source, prefixes))
            return dict(format=formats[source], returned=0, leads=[], truncated=False,
                        page_sha256=['a'*64])
        with TemporaryDirectory() as directory:
            path = Path(directory)
            brief = engagement.cycle(path, lambda: False, lambda _: None,
                                     starter=True, starter_fetch=fetch, clock=lambda: NOW)
            self.assertEqual([row[0] for row in seen], list(PUBLIC_SOURCES))
            self.assertEqual(len(brief['sources']), len(PUBLIC_SOURCES) + 1)
            sam = next(row for row in brief['sources'] if row['source'] == 'sam')
            self.assertEqual(sam['status'], 'Skipped')
            self.assertIn('Accounts', sam['detail'])
            self.assertFalse((path/'owner-profile.sqlite3').exists())
            with ProfileStore(path/'owner-profile.sqlite3') as store:
                store.save(dict(mode='genesis', budget='0', hours_per_week=2,
                    sources=['ted'], naics=[], cpv=['72310000'], keywords=[]), halted=False)
            seen.clear()
            engagement.cycle(path, lambda: False, lambda _: None,
                             starter=True, starter_fetch=fetch, clock=lambda: NOW)
            self.assertEqual(seen, [('ted', ['72310000'])])
            with ProfileStore(path/'owner-profile.sqlite3') as store:
                self.assertEqual(store.load(halted=False)['sources'], ['ted'])


    def test_native_sam_saved_key_and_keywords_use_one_request(self):
        with TemporaryDirectory() as directory:
            path = Path(directory)
            with ProfileStore(path/'owner-profile.sqlite3') as store:
                store.save(dict(mode='genesis', budget='0', hours_per_week=2,
                    sources=['sam'], naics=[], cpv=[], keywords=['document processing']), halted=False)
            report = dict(format='nexus-sam-research-v1', returned=0, leads=[],
                          truncated=False, page_sha256=['a'*64], reported_total=0)
            with patch('nexus_exchange.engagement.AccountVault') as vault, patch(
                    'nexus_exchange.engagement.sam_search.search', return_value=report) as fetch, patch(
                    'nexus_exchange.engagement.execute_discovery') as old:
                vault.return_value.load.side_effect = lambda kind: (
                    {'key': 'synthetic-fixture-key'} if kind == 'sam' else None)
                brief = engagement.cycle(path, lambda: False, lambda _: None,
                                         starter=True, clock=lambda: NOW)
                old.assert_not_called()
                fetch.assert_called_once()
                query, key = fetch.call_args.args
                self.assertEqual(query.title, 'document processing')
                self.assertEqual((query.posted_to-query.posted_from).days, 30)
                self.assertIn(query.procurement_type, ('k', 'o'))
                self.assertEqual(key, 'synthetic-fixture-key')
                self.assertEqual(fetch.call_args.kwargs['request_limit'], 1)
                self.assertIs(fetch.call_args.kwargs['approved'], True)
            self.assertEqual(brief['sources'][0]['status'], 'Searched')
            self.assertTrue(any('renewal date unknown' in note for note in brief['notes']))
            self.assertNotIn('synthetic-fixture-key', repr(brief))


    def test_native_sam_due_or_invalid_date_prevents_automatic_requests(self):
        for record in (dict(key='synthetic-fixture-key',
                            renewed_on=(NOW.date()-timedelta(days=90)).isoformat()),
                       dict(key='synthetic-fixture-key', renewed_on='synthetic-fixture-key')):
            with self.subTest(record=record), TemporaryDirectory() as directory:
                path = Path(directory)
                with ProfileStore(path/'owner-profile.sqlite3') as store:
                    store.save(dict(mode='genesis', budget='0', hours_per_week=2,
                        sources=['sam'], naics=[], cpv=[], keywords=[]), halted=False)
                with patch('nexus_exchange.engagement.AccountVault') as vault, patch(
                        'nexus_exchange.engagement.sam_search.search') as fetch:
                    vault.return_value.load.side_effect = lambda kind: record if kind == 'sam' else None
                    brief = engagement.cycle(path, lambda: False, lambda _: None,
                                             starter=True, clock=lambda: NOW)
                    fetch.assert_not_called()
                self.assertEqual(brief['sources'][0]['status'], 'Skipped')
                self.assertIn('Accounts', brief['sources'][0]['detail'])
                self.assertNotIn('synthetic-fixture-key', repr(brief))
