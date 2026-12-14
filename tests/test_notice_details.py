import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from nexus_exchange.scout import plain_source_text, source_excerpt, render_notice
from nexus_exchange import canada_search
from nexus_exchange.lead_store import LeadStore, ResultChangedError
from nexus_exchange import fts_search, cf_search, ted_search
import test_ted_search as ted
import test_fts_search as fts
import test_cf_search as cf
from nexus_exchange.scout import _opportunity_key
from nexus_exchange.engagement import source_coverage_detail, source_failure_detail
from nexus_exchange.activity_feed import finding_row
from nexus_exchange.source_dashboard import finding_identity
from test_canada_search import HEADER, notice, dataset, NOW, MODIFIED, TITLE, FRENCH_TITLE


class NoticeDetailsTests(unittest.TestCase):
    def test_extract_quantity_and_markup(self):
        text = plain_source_text('<p>Supply 20 pounds of <b>steel</b>.</p><script>ignore</script> Delivery required.')
        self.assertEqual(text, 'Supply 20 pounds of steel. Delivery required.')
        self.assertEqual(source_excerpt(text), text)

    def test_contact_text_withheld(self):
        for value in ('Supply steel. Email buyer@example.org', 'Contact https://example.org', 'Fax 555-555-5555'):
            self.assertIsNone(source_excerpt(plain_source_text(value)))

    def test_bounds_and_controls(self):
        text = plain_source_text('hello\x00world ' + 'a' * 20000)
        self.assertLessEqual(len(text), 16000)
        self.assertNotIn('\x00', text)
        self.assertLessEqual(len(source_excerpt(text)), 1000)
        self.assertEqual(len(source_excerpt('x' * 2000)), 1000)

    def test_render_missing_and_present(self):
        row = dict(title='Steel supply', source='canada', notice_id='cb-1', source_url='https://example.org', retrieved_at='2026-12-13T00:00:00Z')
        self.assertIn('No source description excerpt is saved', render_notice(row))
        row['source_description_excerpt'] = 'Supply 20 pounds of steel.'
        self.assertIn(row['source_description_excerpt'], render_notice(row))
        self.assertIn('No commercial authority', render_notice(row))

    def test_description_only_matches_and_exact_archive_roundtrip(self):
        en, fr = canada_search.DESCRIPTION, canada_search.FRENCH_DESCRIPTION
        rows = [notice(1), notice(2, **{TITLE: 'Synthetic supply', FRENCH_TITLE: 'Fourniture', en: '<p>Provide database support.</p>'}),
                notice(3, **{TITLE: 'Synthetic supplies', FRENCH_TITLE: 'Fournitures', fr: 'Gestion des données'}),
                notice(4, **{TITLE: 'Road resurfacing', FRENCH_TITLE: 'Route'})]
        transport = Mock(return_value=(200, dataset(rows, HEADER + [en, fr]), MODIFIED))
        result = canada_search.search(canada_search.CanadaStarterQuery(), approved=True, halt_check=lambda: False,
                                      clock=lambda: NOW, transport=transport)
        transport.assert_called_once_with()
        self.assertEqual(result['title_match_count'], 1)
        self.assertEqual(result['description_only_match_count'], 2)
        self.assertEqual(result['returned'], 3)
        self.assertIn('2 description-only matches', source_coverage_detail('canada', result))
        self.assertTrue(all(row['external_authority'] is False for row in result['leads']))
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'notices.sqlite3'
            with LeadStore(path) as store:
                store.record(result, now=NOW, halted=False)
            with LeadStore.open_read_only(path) as store:
                found = store.browse(now=NOW, source='canada', lead_key=_opportunity_key('canada', 'cb-2'),
                                     limit=1, halted=False)['leads']
            self.assertEqual(len(found), 1)
            self.assertEqual(found[0]['source_description_excerpt'], 'Provide database support.')
            self.assertFalse(found[0]['execution_eligible'])
            row = finding_row('canada', 'CanadaBuys', found[0]) + (NOW.isoformat(),)
            self.assertEqual(finding_identity(row, {'canada': 'CanadaBuys'}), ('canada', 'cb-2'))
            forged = (row[0], row[1], row[2], row[3].replace('cb-2', 'cb-3'), row[4])
            self.assertIsNone(finding_identity(forged, {'canada': 'CanadaBuys'}))

    def test_exact_handoff_and_description_search_across_uk_sources(self):
        opts = dict(approved=True, halt_check=lambda: False, clock=lambda: NOW)
        reports = []
        for provider, fixture, source in ((fts_search, fts, "uk_tender"), (cf_search, cf, "uk_contracts")):
            release = fixture.release()
            release["tender"]["description"] = "<p>Supply 20 pounds of steel.</p>"
            transport = Mock(return_value=(200, fixture.page([release])))
            report = provider.search(fixture.QUERY, transport=transport, **opts)
            transport.assert_called_once()
            self.assertEqual(report["leads"][0]["source_description_excerpt"], "Supply 20 pounds of steel.")
            reports.append((source, release["id"], report))
            release["tender"]["description"] = "Contact buyer@example.org"
            hidden = provider.search(fixture.QUERY, transport=Mock(return_value=(200, fixture.page([release]))), **opts)
            self.assertNotIn("source_description_excerpt", hidden["leads"][0])
        with TemporaryDirectory() as folder:
            path = Path(folder) / "notices.sqlite3"
            with LeadStore(path) as store:
                for _, _, report in reports:
                    store.record(report, now=NOW, halted=False)
            before = path.read_bytes()
            with LeadStore.open_read_only(path) as store:
                self.assertEqual(store.browse(now=NOW, query="20 pounds", halted=False)["matched"], 2)
                for source, notice_id, _ in reports:
                    current = store.resolve_notice(source, notice_id, now=NOW, halted=False)
                    self.assertEqual(current["source_description_excerpt"], "Supply 20 pounds of steel.")
                    self.assertFalse(current["external_authority"])
                    pinned = store.resolve_notice(source, notice_id, now=NOW, halted=False,
                        expected_observation_sha256=current["observation_sha256"])
                    self.assertEqual(pinned, current)
                    with self.assertRaises(ResultChangedError):
                        store.resolve_notice(source, notice_id, now=NOW, halted=False,
                            expected_observation_sha256="0" * 64)
                    with self.assertRaises(PermissionError):
                        store.resolve_notice(source, notice_id, now=NOW, halted=True)
            self.assertEqual(path.read_bytes(), before)

    def test_ted_procedure_excerpt_and_archive_handoff(self):
        raw = ted.notice(**{"description-proc": {"fra": ["Autre"], "eng": ["<p>Supply 20 pounds of steel.</p>"]}})
        transport = Mock(return_value=(200, ted.page([raw])))
        report = ted_search.search(ted.QUERY, approved=True, halt_check=lambda: False,
                                   clock=lambda: NOW, transport=transport)
        transport.assert_called_once()
        self.assertIn("description-proc", transport.call_args.args[0]["fields"])
        self.assertEqual(report["leads"][0]["source_description_excerpt"], "Supply 20 pounds of steel.")
        with TemporaryDirectory() as folder:
            path = Path(folder) / "notices.sqlite3"
            with LeadStore(path) as store:
                store.record(report, now=NOW, halted=False)
            with LeadStore.open_read_only(path) as store:
                row = store.resolve_notice("ted", raw["publication-number"], now=NOW, halted=False)
                self.assertIn("Supply 20 pounds of steel.", render_notice(row))
                self.assertIn("NOT COMPLETE REQUIREMENTS", render_notice(row))
                self.assertFalse(row["external_authority"])
                self.assertEqual(store.browse(now=NOW, query="20 pounds", halted=False)["matched"], 1)

    def test_ted_optional_description_is_bounded_and_unambiguous(self):
        for value in (None, {}, [], 4, {"bad key": "x"}, {"eng": ["one", "two"]},
                      {"fra": "Acier", "deu": "Stahl"}, {"eng": "Contact buyer@example.org"}):
            with self.subTest(value=value):
                self.assertIsNone(ted_search._procedure_excerpt(value, None))
        self.assertEqual(ted_search._procedure_excerpt({"fra": "Acier", "deu": "Stahl"}, "fra"), "Acier")
        self.assertEqual(ted_search._procedure_excerpt({"fra": ["Acier"]}, None), "Acier")
        self.assertLessEqual(len(ted_search._procedure_excerpt("steel " * 10000, None)), 1000)

    def test_missing_sam_and_historical_award_details_distinguished(self):
        row = dict(title="Example", source="sam", notice_id="synthetic", source_url="https://example.org",
                   retrieved_at=NOW.isoformat())
        self.assertIn("separate authenticated description endpoint", render_notice(row))
        row["source"] = "usaspending"
        self.assertIn("not a current solicitation", render_notice(row))

    def test_duplicate_reference_diagnostic_preserves_rejection(self):
        transport = Mock(return_value=(200, dataset([notice(), notice()]), MODIFIED))
        with self.assertRaisesRegex(canada_search.SearchError, '^CANADA_CSV_DUPLICATE_REFERENCE$') as caught:
            canada_search.search(canada_search.CanadaStarterQuery(), approved=True, halt_check=lambda: False,
                                  clock=lambda: NOW, transport=transport)
        self.assertIn('duplicate notice references', source_failure_detail(caught.exception))
        transport.assert_called_once_with()


if __name__ == '__main__':
    unittest.main()
