import unittest
from unittest.mock import Mock
from nexus_exchange.scoped_selection import select_scoped_inputs


class ScopedSelectionTests(unittest.TestCase):
    def test_single_and_double_selection_recheck(self):
        for two in (False, True):
            events = []
            def check():
                events.append('check')
                return 'a'*64
            def left():
                events.append('left')
                return 'left.csv'
            def right():
                events.append('right')
                return 'right.csv'
            self.assertEqual(select_scoped_inputs(check, left, right if two else None),
                             ('left.csv', 'right.csv' if two else None))
            self.assertEqual(events, ['check','left','check','right','check'] if two
                             else ['check','left','check'])

    def test_changed_scope_stops_next_dialog(self):
        check = Mock(side_effect=['a'*64,'b'*64])
        left, right = Mock(return_value='left.csv'), Mock(return_value='right.csv')
        with self.assertRaises(ValueError):
            select_scoped_inputs(check,left,right)
        right.assert_not_called()
        self.assertEqual(check.call_count,2)

    def test_halt_and_cancel(self):
        left, right = Mock(return_value=''), Mock(return_value='right.csv')
        check = Mock(side_effect=PermissionError('halt'))
        with self.assertRaises(PermissionError):
            select_scoped_inputs(check,left,right)
        left.assert_not_called()
        check = Mock(return_value='a'*64)
        self.assertIsNone(select_scoped_inputs(check,left,right))
        self.assertEqual(check.call_count,1)
        right.assert_not_called()

    def test_final_drift_and_invalid_pin(self):
        for pins in (['a'*64,'a'*64,'b'*64], ['a'*64,'a'*64,None]):
            with self.subTest(pins=pins), self.assertRaises(ValueError):
                select_scoped_inputs(Mock(side_effect=pins),lambda:'left.csv',lambda:'right.csv')
        left = Mock(return_value='left.csv')
        with self.assertRaises(ValueError):
            select_scoped_inputs(lambda:'not-a-pin',left)
        left.assert_not_called()
