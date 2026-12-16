"""Bounded machine-wide telemetry archive, independent of Qt.

Only numeric machine observations are stored; no prompts, paths or model text.
Use from background workers. A failed archive never prevents live monitoring.
"""
from __future__ import annotations

import csv
import datetime as dt
import math
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import time

INTERVAL = 15
RETENTION = 7 * 86400
MAX_ROWS = 150000
METRICS = {
    'cpu_percent': ('cpu', 'util', '%'),
    'cpu_mhz': ('cpu', 'frequency_avg_mhz', 'MHz'),
    'cpu_temp': ('cpu', 'temperature_max_c', '°C'),
    'ram_gib': ('ram', 'ram', 'GiB'),
    'swap_gib': ('ram', 'swap', 'GiB'),
    'gpu_percent': ('gpu', 'gpu', '%'),
    'vram_mib': ('gpu', 'vram', 'MiB'),
    'gpu_temp': ('gpu', 'temp', '°C'),
    'power_w': ('gpu', 'power', 'W'),
}
COLUMNS = ('util', 'used', 'total', 'temp', 'power', 'frequency', 'swap')
SQL_METRIC = dict(zip(METRICS, ('util', 'frequency', 'temp', 'used', 'swap', 'util', 'used', 'temp', 'power')))
CSV_FIELDS = ('timestamp_utc', 'source', 'device', 'util_percent', 'memory_used',
              'memory_total', 'temperature_c', 'power_w', 'frequency_mhz', 'swap_gib',
              'memory_unit', 'available')


def numeric(value, low=0, high=1e12):
    return value if type(value) in (int, float) and math.isfinite(value) and low <= value <= high else None


def rows_for(source, value):
    """Normalize separately collected channels without mixing stale values."""
    if source == 'cpu':
        d = value if isinstance(value, dict) else {}
        return [('cpu', -1, numeric(d.get('util'), high=100), None, None,
                 numeric(d.get('temperature_max_c'), -50, 150), None,
                 numeric(d.get('frequency_avg_mhz'), high=100000), None, bool(d))]
    if source == 'ram':
        d = value if isinstance(value, dict) else {}
        return [('ram', -1, None, numeric(d.get('ram')), numeric(d.get('ram_total')),
                 None, None, None, numeric(d.get('swap')), bool(d))]
    if source == 'gpus':
        result = []
        for d in value if isinstance(value, list) else []:
            if not isinstance(d, dict) or type(d.get('index')) is not int or not 0 <= d['index'] <= 1024:
                continue
            result.append(('gpu', d['index'], numeric(d.get('gpu'), high=100), numeric(d.get('vram')),
                           numeric(d.get('vram_total')), numeric(d.get('temp'), -50, 150),
                           numeric(d.get('power')), None, None, True))
        return result or [('gpu', -1, None, None, None, None, None, None, None, False)]
    raise ValueError('Unknown telemetry source')


class Archive:
    def __init__(self, path, *, clock=time.time, interval=INTERVAL, retention=RETENTION,
                 max_rows=MAX_ROWS):
        self.path = Path(path)
        self.clock = clock
        self.interval = max(1, int(interval))
        self.retention = max(1, int(retention))
        self.max_rows = max(1, int(max_rows))
        self.lock = threading.Lock()
        self.next_bucket = {}
        self.errors = {}

    def _connect(self, write=False):
        if write:
            self.path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            except FileExistsError:
                pass
            else:
                os.close(fd)
            conn = sqlite3.connect(self.path, timeout=.25)
        else:
            conn = sqlite3.connect(self.path.resolve().as_uri() + '?mode=ro', uri=True, timeout=1)
        try:
            if write:
                conn.execute('PRAGMA max_page_count=16384')
                conn.execute('''CREATE TABLE IF NOT EXISTS samples (
                    bucket INTEGER NOT NULL, ts INTEGER NOT NULL, source TEXT NOT NULL,
                    device INTEGER NOT NULL, util REAL, used REAL, total REAL, temp REAL,
                    power REAL, frequency REAL, swap REAL, available INTEGER NOT NULL,
                    PRIMARY KEY (bucket,source,device)) WITHOUT ROWID''')
            return conn
        except BaseException:
            conn.close()
            raise

    def record(self, source, value):
        now = int(self.clock())
        bucket = now // self.interval
        with self.lock:
            if self.next_bucket.get(source) == bucket:
                return False
            self.next_bucket[source] = bucket
        rows = [(bucket, now, *row) for row in rows_for(source, value)]
        conn = self._connect(write=True)
        try:
            with conn:
                conn.executemany('INSERT OR IGNORE INTO samples VALUES (?,?,?,?,?,?,?,?,?,?,?,?)', rows)
                conn.execute('DELETE FROM samples WHERE bucket < ?', ((now-self.retention)//self.interval,))
                # Bounded row count even with many GPUs or a clock rollback.
                count = conn.execute('SELECT count(*) FROM samples').fetchone()[0]
                if count > self.max_rows:
                    conn.execute('''DELETE FROM samples WHERE (bucket,source,device) IN
                        (SELECT bucket,source,device FROM samples ORDER BY bucket,source,device LIMIT ?)''',
                                 (count-self.max_rows,))
        finally:
            conn.close()
        return True

    def wrap(self, source, collect):
        def run():
            try:
                value = collect()
            except Exception:
                self._safe_record(source, None)
                raise
            self._safe_record(source, value)
            return value
        return run

    def _safe_record(self, source, value):
        try:
            written = self.record(source, value)
            if written:
                with self.lock:
                    self.errors.pop(source, None)
        except Exception as exc:
            with self.lock:
                self.errors[source] = str(exc)[:200]

    def status(self):
        with self.lock:
            return dict(self.errors)

    @staticmethod
    def _range(start, end):
        if type(start) is not int or type(end) is not int or not 0 <= start < end or end-start > RETENTION:
            raise ValueError('History range must be positive and at most seven days')

    def devices(self):
        if not self.path.is_file():
            return []
        conn = self._connect()
        try:
            return [r[0] for r in conn.execute("SELECT DISTINCT device FROM samples WHERE source='gpu' AND device>=0 ORDER BY device")]
        finally:
            conn.close()

    def series(self, metric, device, start, end, *, points=240):
        self._range(start, end)
        if metric not in METRICS or type(device) is not int or not 1 <= points <= 1200:
            raise ValueError('Invalid telemetry selection')
        source = METRICS[metric][0]
        device = device if source == 'gpu' else -1
        column = SQL_METRIC[metric]
        width = max(self.interval, math.ceil((end-start)/points))
        result = {'metric': metric, 'start': start, 'end': end, 'width': width,
                  'samples': [], 'count': 0, 'min': None, 'max': None, 'mean': None,
                  'devices': [], 'errors': self.status()}
        if not self.path.is_file():
            return result
        conn = self._connect()
        try:
            result['devices'] = [r[0] for r in conn.execute("SELECT DISTINCT device FROM samples WHERE source='gpu' AND device>=0 ORDER BY device")]
            where = ' WHERE source=? AND device=? AND ts>=? AND ts<? AND available=1'
            args = (source, device, start, end)
            query = f'SELECT count({column}),min({column}),max({column}),avg({column}) FROM samples' + where
            result['count'], result['min'], result['max'], result['mean'] = conn.execute(query, args).fetchone()
            query = (f'SELECT (ts-?)/? AS slot,avg({column}),min({column}),max({column}),count({column}) FROM samples'
                     + where + f' AND {column} IS NOT NULL GROUP BY slot ORDER BY slot')
            result['samples'] = [{'seconds': slot*width+width/2, metric: avg, 'min': lo, 'max': hi, 'count': n}
                                 for slot, avg, lo, hi, n in conn.execute(query, (start,width,*args))]
        finally:
            conn.close()
        return result

    def export_csv(self, destination, start, end):
        """Export all retained channels in a period; atomically create a NEW file."""
        self._range(start, end)
        dest = Path(destination)
        if dest.exists() or dest.is_symlink() or dest.resolve() == self.path.resolve():
            raise FileExistsError('Choose a new CSV filename')
        count = 0
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8-sig', newline='',
                                             dir=dest.parent, prefix='.telemetry-', delete=False) as stream:
                temporary = Path(stream.name)
                writer = csv.writer(stream)
                writer.writerow(CSV_FIELDS)
                if self.path.is_file():
                    conn = self._connect()
                    try:
                        query = 'SELECT ts,source,device,util,used,total,temp,power,frequency,swap,available FROM samples WHERE ts>=? AND ts<? ORDER BY ts,source,device'
                        for ts, source, device, *values in conn.execute(query, (start,end)):
                            timestamp = dt.datetime.fromtimestamp(ts, dt.timezone.utc).isoformat()
                            writer.writerow((timestamp, source, device if device >= 0 else '',
                                             *values[:-1], 'MiB' if source == 'gpu' else 'GiB' if source == 'ram' else '', values[-1]))
                            count += 1
                    finally:
                        conn.close()
            # Hard link publishes atomically without replacing an existing file.
            os.link(temporary, dest)
            return count
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)


def report_range(path):
    """Read a completed benchmark's time bounds; no extrapolation or attribution."""
    import json
    with Path(path).open(encoding='utf-8') as stream:
        data = json.load(stream)
    def timestamp(key):
        value = dt.datetime.fromisoformat(data[key])
        if value.tzinfo is None:
            raise ValueError('Report timestamp has no timezone')
        return value.timestamp()
    start, end = math.floor(timestamp('started_at')), math.ceil(timestamp('finished_at'))
    Archive._range(start, end)
    return start, end
