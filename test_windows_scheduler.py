import datetime as dt
import unittest
import xml.etree.ElementTree as ET
import windows_scheduler as w

class SchedulerTests(unittest.TestCase):
    def test_modes(self):
        for mode in ('interval','once','daily','weekly','monthly'):
            settings = dict(schedule_mode=mode,schedule_start_date='2027-02-01',schedule_time='09:30',check_interval_minutes=20,schedule_weekday=5,schedule_weeks_interval=2,schedule_months_interval=3,schedule_month_day=31)
            root=ET.fromstring(w.task_xml(settings,r'C:\App\Monitor.exe','--scheduled-check',r'C:\App','S-1-5-21-1',dt.datetime(2027,1,1)))
            ns={'t':w.NS}
            self.assertIsNotNone(root.find('t:Triggers/*',ns))
            self.assertEqual(root.findtext('t:Actions/t:Exec/t:Arguments',namespaces=ns),'--scheduled-check')
            self.assertEqual(root.findtext('t:Settings/t:MultipleInstancesPolicy',namespaces=ns),'Parallel')
    def test_monthly_filter(self):
        s=dict(schedule_mode='monthly',schedule_months_interval=5,schedule_start_date='2027-01-01',schedule_month_day=31)
        self.assertTrue(w.due_today(s,dt.date(2027,6,30)))
        self.assertFalse(w.due_today(s,dt.date(2027,6,29)))
        self.assertFalse(w.due_today(s,dt.date(2027,7,31)))
    def test_past_once(self):
        with self.assertRaises(ValueError):
            w.task_xml(dict(schedule_mode='once',schedule_start_date='2026-01-01'), 'a','b','c','d',dt.datetime(2027,1,1))
