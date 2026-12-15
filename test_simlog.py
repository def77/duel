import io
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET
from zipfile import ZipFile
import paper
import simlog
import telegram_bot as tg


def fixture(root):
    now=time.time()
    run=paper.Run(root/'week.sqlite3',now-200)
    for i,status in enumerate(('both','exposed','depth','both','price','duel','book','funds','timeout','rounding')):
        at=now-180+i*15
        row=dict(venue='poly' if i%2==0 else 'predict',id=str(i),title='CS2: Spirit vs Falcons (BO3)',
                 teams=['Spirit','Falcons'],start=now+120,stamp=at,slug='cs2-'+str(i),live=False,
                 odds=[2,2],values=[])
        x=dict(feeRate=.02,bookTime=at,minimum=1,asks=[[.44,150]],worstAsk=.44,shares=100,roi=5)
        t=paper.initial(row,i%2,x,at)
        t.update(status=status,checked=at+5)
        if status in ('both','exposed','duel'):
            t.update(bought=at+2)
        if status=='both':
            t.update(profit=500,release=now+3600,finalOdds=2)
        if status=='exposed':
            t.update(reason='odds',finalOdds=1.6)
        with run.db:
            run.db.execute('INSERT INTO attempts VALUES(?,?)',(str(i),json.dumps(t)))
    with run.db:
        run.info['last']=now
        run.db.execute('UPDATE run SET body=? WHERE id=1',(json.dumps(run.info),))
    run.db.close()


class LogTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        mock=patch.object(paper,'ROOT',self.root)
        mock.start()
        self.addCleanup(mock.stop)
        fixture(self.root)
        self.data=simlog.snapshot()
        self.h=tg.Hub(dict(token='test',uid=2,bot=3,offset=1),self.root)
        self.send=patch.object(self.h.owner,'send').start()
        self.addCleanup(patch.stopall)

    def test_sides(self):
        rows={r['status']:r for r in self.data['rows']}
        self.assertIsNone(rows['depth']['exchange'])
        self.assertIsNone(rows['exposed']['duel'])
        self.assertEqual(rows['exposed']['risk'],rows['exposed']['exchange'])
        self.assertTrue(rows['exposed']['failed'])
        self.assertTrue(rows['both']['active'])
        self.assertEqual(rows['both']['profit'],500)
        self.assertEqual(rows['exposed']['a'],'Falcons')
        self.assertEqual(rows['exposed']['b'],'Spirit')

    def test_excel(self):
        self.data['rows'][0]['title']='=1+2 & <x>'
        for rows in ([],self.data['rows']):
            with ZipFile(io.BytesIO(simlog.export(rows))) as file:
                self.assertIsNone(file.testzip())
                sheet=ET.fromstring(file.read('xl/worksheets/sheet1.xml'))
                self.assertEqual(len(sheet.findall('.//{*}row')),len(rows)+1)
                self.assertFalse(sheet.findall('.//{*}f'))
                if rows:
                    self.assertEqual(sheet.find('.//{*}c[@r="B2"]/{*}is/{*}t').text,'=1+2 & <x>')

    def test_alerts_and_commands(self):
        self.h.owner.s['simAfter']=0
        with patch.object(tg,'local',return_value=self.data):
            for _ in range(5):
                self.h.next_sim=0
                self.h.sim_alerts()
            self.assertEqual(self.send.call_count,3)
            self.send.reset_mock()
            for uid in (8,2):
                self.h.dispatch({'message':{'chat':dict(type='private',id=uid),'from':dict(id=uid),'text':'/simfailed'}})
            self.send.assert_called_once()
            self.assertIn('Неудачные',self.send.call_args.args[0])
            self.h.simulation('/simlive')
            self.assertIn('Открытые',self.send.call_args.args[0])

    def test_document(self):
        with patch.object(tg.http,'open',side_effect=[io.BytesIO(simlog.export(self.data['rows'])),
                                                    io.BytesIO(b'{"ok":true}')]) as req:
            tg.send_export(self.h.owner)
            upload=req.call_args.args[0]
            self.assertIn('sendDocument',upload.full_url)
            self.assertIn(b'Edgeflow-sim.xlsx',upload.data)
            self.assertIn(b'PK',upload.data)
