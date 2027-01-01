"""Native per-installation Windows Task Scheduler registration."""
import calendar
import datetime as dt
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

NS = 'http://schemas.microsoft.com/windows/2004/02/mit/task'

def task_name(folder):
    return 'GitHubSubscriptionMonitor-' + hashlib.sha256(os.path.normcase(str(Path(folder).resolve())).encode()).hexdigest()[:16]

def task_xml(settings, executable, arguments, folder, sid, now=None):
    now = now or dt.datetime.now()
    root = ET.Element('Task', xmlns=NS, version='1.2')
    def add(parent, name, value=None):
        node = ET.SubElement(parent, name)
        if value is not None: node.text = str(value)
        return node
    triggers = add(root, 'Triggers')
    mode = settings['schedule_mode']
    anchor = dt.date.fromisoformat(settings.get('schedule_start_date') or now.date().isoformat())
    clock = dt.time.fromisoformat(settings.get('schedule_time', '09:00'))
    start = dt.datetime.combine(anchor, clock)
    def trigger(kind, boundary, minutes=None):
        t = add(triggers, kind)
        if minutes:
            r = add(t, 'Repetition'); add(r, 'Interval', f'PT{minutes}M')
        add(t, 'StartBoundary', boundary.isoformat(timespec='seconds'))
        add(t, 'Enabled', 'true')
        return t
    if mode == 'interval':
        minutes = int(settings['check_interval_minutes'])
        trigger('TimeTrigger', now + dt.timedelta(minutes=minutes), minutes)
    elif mode == 'once':
        if start <= now: raise ValueError('Scheduled time must be in the future')
        trigger('TimeTrigger', start)
    elif mode == 'daily':
        t = trigger('CalendarTrigger', start); add(add(t, 'ScheduleByDay'), 'DaysInterval', 1)
    elif mode == 'weekly':
        weekday = int(settings['schedule_weekday']); weeks = int(settings['schedule_weeks_interval'])
        first = anchor + dt.timedelta(days=(weekday-anchor.weekday()) % 7)
        # Preserve the Saturday-based anchor week used by the original UI.
        if (first-anchor).days and (first.weekday()-5)%7 < (anchor.weekday()-5)%7:
            first += dt.timedelta(weeks=weeks-1)
        t = trigger('CalendarTrigger', dt.datetime.combine(first, clock))
        w = add(t, 'ScheduleByWeek'); add(w, 'WeeksInterval', weeks)
        add(add(w, 'DaysOfWeek'), ("Monday","Tuesday","Wednesday","Thursday","Friday","Saturday","Sunday")[weekday])
    elif mode == 'monthly':
        step = int(settings['schedule_months_interval']); day = int(settings['schedule_month_day'])
        # Native month masks repeat annually; non-divisors of 12 need a rolling
        # sequence of exact calendar triggers instead of an incorrect month mask.
        if 12 % step:
            t = trigger('CalendarTrigger', start); add(add(t, 'ScheduleByDay'), 'DaysInterval', 1)
        groups = {}
        for offset in (range(0, 12, step) if 12 % step == 0 else []):
            month = (anchor.month-1+offset)%12+1
            actual = 'Last' if day > calendar.monthrange(2024, month)[1] or (month == 2 and day >= 29) else str(day)
            groups.setdefault(actual, []).append(month)
        for actual, months in groups.items():
            t = trigger('CalendarTrigger', start); m = add(t, 'ScheduleByMonth')
            add(add(m, 'DaysOfMonth'), 'Day', actual)
            ms = add(m, 'Months')
            for month in sorted(months): add(ms, ("January","February","March","April","May","June","July","August","September","October","November","December")[month-1])
    else: raise ValueError('Unknown schedule mode')
    principals = add(root, 'Principals'); p = add(principals, 'Principal'); p.set('id','Author')
    add(p,'UserId',sid); add(p,'LogonType','InteractiveToken'); add(p,'RunLevel','LeastPrivilege')
    s = add(root,'Settings'); add(s,'MultipleInstancesPolicy','Parallel'); add(s,'DisallowStartIfOnBatteries','false'); add(s,'StopIfGoingOnBatteries','false'); add(s,'StartWhenAvailable','true'); add(s,'ExecutionTimeLimit','PT0S'); add(s,'Enabled','true')
    actions = add(root,'Actions'); actions.set('Context','Author'); e = add(actions,'Exec'); add(e,'Command',executable); add(e,'Arguments',arguments); add(e,'WorkingDirectory',folder)
    return ET.tostring(root, encoding='utf-16', xml_declaration=True)

def run(args):
    result = subprocess.run(args, capture_output=True, text=True, errors='replace', timeout=45, creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if result.returncode: raise RuntimeError((result.stderr or result.stdout or str(result.returncode)).strip())
    return result.stdout

def configure(settings, folder, script):
    if os.name != 'nt': raise RuntimeError('Windows Task Scheduler requires Windows')
    name = task_name(folder)
    if not settings.get('schedule_enabled'):
        # PowerShell distinguishes an absent task from an unregister failure.
        run(['powershell.exe','-NoProfile','-NonInteractive','-Command', f"$ErrorActionPreference='Stop'; $t=Get-ScheduledTask | Where-Object {{ $_.TaskName -eq '{name}' -and $_.TaskPath -eq '\\' }}; if ($t) {{ $t | Unregister-ScheduledTask -Confirm:$false }}"])
        return
    import csv
    sid = next(csv.reader(run(['whoami.exe','/user','/fo','csv','/nh']).splitlines()))[1]
    args = ['--scheduled-check'] if getattr(sys,'frozen',False) else [str(script),'--scheduled-check']
    xml = task_xml(settings, sys.executable, subprocess.list2cmdline(args), str(folder), sid)
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)/'task.xml'; path.write_bytes(xml)
        run(['schtasks.exe','/Create','/TN',name,'/XML',str(path),'/F'])


def due_today(settings, today=None):
    """Filter daily native triggers for monthly periods not dividing a year."""
    if settings.get('schedule_mode') != 'monthly': return True
    step = int(settings.get('schedule_months_interval', 1))
    if 12 % step == 0: return True
    today = today or dt.date.today()
    anchor = dt.date.fromisoformat(settings['schedule_start_date'])
    elapsed = (today.year-anchor.year)*12 + today.month-anchor.month
    return today >= anchor and elapsed % step == 0 and today.day == min(int(settings['schedule_month_day']), calendar.monthrange(today.year,today.month)[1])
