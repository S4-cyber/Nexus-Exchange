import unittest

from nexus_exchange.ranking_scope import SourceScope

SOURCES = ('sam', 'ted', 'usaspending')


class SourceScopeTests(unittest.TestCase):
    def test_global_selection_and_empty_scope(self):
        scope = SourceScope(SOURCES)
        self.assertEqual(scope.choices, ('All', *SOURCES))
        self.assertEqual(scope.initial, 'All')
        self.assertIsNone(scope.resolve('All'))
        self.assertEqual(scope.resolve('ted'), 'ted')
        self.assertEqual(scope.label('All'), 'All sources')

    def test_locked_source_never_widens(self):
        scope = SourceScope(SOURCES, 'sam')
        self.assertEqual(scope.choices, ('sam',))
        self.assertEqual(scope.initial, 'sam')
        self.assertEqual(scope.resolve('sam'), 'sam')
        self.assertEqual(scope.label('sam'), 'Source: sam')
        for invalid in ('All', 'ted', '', None, True, []):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                scope.resolve(invalid)

    def test_invalid_initial_source_rejected(self):
        for invalid in ('All', 'SAM', '', True, []):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                SourceScope(SOURCES, invalid)

    def test_mixed_or_mismatched_rows_denied_before_display(self):
        scope = SourceScope(SOURCES, 'sam')
        row = {'source': 'sam', 'context': {'source': 'sam'}}
        scope.check_rows('sam', [row])
        scope.check_rows('sam', [])
        for bad in ({'source': 'ted', 'context': {'source': 'ted'}},
                    {'source': 'sam', 'context': {'source': 'ted'}},
                    {'source': 'sam'}, None):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                scope.check_rows('sam', [row, bad])
        with self.assertRaises(ValueError):
            scope.check_rows('All', [])
        SourceScope(SOURCES).check_rows('All', [row, {'source': 'ted', 'context': {'source': 'ted'}}])


if __name__ == '__main__':
    unittest.main()
