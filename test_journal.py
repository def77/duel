import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
import journal


class LedgerTest(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        db=patch.object(journal,'DB',Path(folder.name)/'journal.sqlite3')
        db.start()
        self.addCleanup(db.stop)
        self.row=dict(match='A · B',market='Серия',a='Predict.fun',b='Duel',
                      sa=4020,sb=6000,oa=2600000,ob=1800000,pa=0,pb=0,
                      mode='live',status='open',when='2026-12-14T08:01')

    def test_roundtrip(self):
        r=journal.ledger(dict(action='save',row=self.row))['rows'][0]
        self.assertEqual(journal.ledger()['rows'],[r])
        edit=dict(action='save',id=r['id'],rev=r['rev'],row=dict(r,status='manual',pa=10300))
        updated=journal.ledger(edit)['rows'][0]
        self.assertEqual(updated['pa'],10300)
        self.assertIn('error',journal.ledger(edit))
        self.assertIn('error',journal.ledger(dict(edit,action='delete')))
        self.assertEqual(journal.ledger(dict(edit,action='delete',rev=updated['rev']))['rows'],[])

    def test_reject_invalid(self):
        for bad in (dict(sa=0,sb=0),dict(oa=0),dict(sa=-1),dict(sa=1.5),
                    dict(status='won'),dict(b='predict.fun'),dict(when='2026-02-31T12:00')):
            with self.assertRaises(ValueError):
                journal.ledger(dict(action='save',row=dict(self.row,**bad)))
        self.assertFalse(journal.ledger()['rows'])
