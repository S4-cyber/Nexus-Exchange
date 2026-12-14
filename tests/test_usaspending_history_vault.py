import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from test_usaspending_history import AWARD, NOW, page
from nexus_exchange.usaspending_history_vault import TransactionHistory


class VaultHistoryTests(unittest.TestCase):
    @unittest.skipUnless(os.name == 'nt', 'native current-user DPAPI requires Windows')
    def test_native_restart_replay_and_revision(self):
        with tempfile.TemporaryDirectory() as directory:
            first = TransactionHistory(directory)
            first.record([page()], award_id=AWARD, retrieved_at=NOW)
            path = Path(directory) / 'scout-usaspending-history.dpapi'
            before = path.read_bytes()
            self.assertNotIn(AWARD.encode(), before)
            second = TransactionHistory(directory)
            second.record([page()], award_id=AWARD, retrieved_at=NOW)
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual(second.read(award_id=AWARD)['transactions'][0]['obligation_cents'], -100)
            from datetime import timedelta
            second.record([page(3)], award_id=AWARD, retrieved_at=NOW+timedelta(seconds=1))
            self.assertEqual([r['obligation_cents'] for r in first.read(award_id=AWARD)['transactions']], [-100,300])

    def test_protection_failure_leaves_no_file(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch('nexus_exchange.account_vault._crypt', side_effect=OSError('test failure')):
                with self.assertRaises(OSError):
                    TransactionHistory(directory).record([page()], award_id=AWARD, retrieved_at=NOW)
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_unreadable_record_is_not_replaced(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'scout-usaspending-history.dpapi'
            path.write_bytes(b'invalid test record')
            with patch('nexus_exchange.account_vault._crypt', side_effect=OSError('test failure')):
                with self.assertRaises(OSError):
                    TransactionHistory(directory).record([page()], award_id=AWARD, retrieved_at=NOW)
            self.assertEqual(path.read_bytes(), b'invalid test record')


if __name__ == '__main__':
    unittest.main()
