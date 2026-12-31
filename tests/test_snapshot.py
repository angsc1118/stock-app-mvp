"""每日資產快照：以假報價與假工作表測試，不連線。"""
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
import database
import market_data
import snapshot
from test_accounts import txns


class FakeSheet:
    def __init__(self, rows): self.rows = [['日期', '總資產', '現金', '股票市值']] + rows
    def col_values(self, n): return [r[n - 1] for r in self.rows]
    def get_all_values(self): return self.rows
    def update(self, range_name, values):
        i = int(range_name.split(':')[0][1:]) - 1
        self.rows[i:i + 1] = values


def quote(price, traded):
    return {'closePrice': price, 'closeTime': int(datetime.fromisoformat(traded + '+08:00').timestamp() * 1e6)}


def at(text): return datetime.fromisoformat(text + '+08:00')


@pytest.fixture
def env(monkeypatch):
    df = txns(('2026-01-01', '', '入金', 0, 0, 'A'), ('2026-01-02', '2330', '買進', 1000, 100, 'A'),
              ('2026-01-02', '2454', '買進', 100, 50, 'B'))
    df['淨收付金額'] = ['500,000', -100000, -5000]
    t = '2026-01-08T13:30:00'
    state = {'sheet': FakeSheet([]), 'df': df,
             'quotes': {'2330': quote(150, t), '0050': quote(60, t), '2454': quote(70, t)}}
    monkeypatch.setattr(database, 'load_data', lambda: state['df'])
    monkeypatch.setattr(database, 'get_worksheet', lambda name: state['sheet'])
    monkeypatch.setattr(market_data, 'get_quote', lambda s, k: state['quotes'].get(s))
    monkeypatch.setattr(snapshot.time, 'sleep', lambda s: None)
    return state


def take(now='2026-01-08T14:47:00'): return snapshot.take_snapshot('key', at(now))


def test_records_once_per_trading_day(env):
    take()
    row = ['2026-01-08', '552,000', '395,000', '157,000']
    assert env['sheet'].rows[1:] == [row]
    assert '不重複' in take('2026-01-08T17:17:00')
    assert '不重複' in take('2026-01-09T14:47:00')  # 隔天休市，最後成交仍是 1/8
    assert env['sheet'].rows[1:] == [row]


@pytest.mark.parametrize('text', ['2026-01-08', '2026/1/8', '2026/01/08'])
def test_keeps_existing_record(env, text):
    env['sheet'] = FakeSheet([['備註', '', '', ''], [text, '1', '1', '0']])
    take()
    assert env['sheet'].rows[2:] == [[text, '1', '1', '0']]


def test_not_closed_yet(env):
    assert '尚未收盤' in take('2026-01-08T13:59:00')
    assert env['sheet'].rows[1:] == []


@pytest.mark.parametrize('bad', [None, {'closePrice': 0}])
def test_missing_price_writes_nothing(env, bad):
    env['quotes']['2454'] = bad
    with pytest.raises(snapshot.SnapshotError) as e: take()
    assert '2454' not in str(e.value)
    assert env['sheet'].rows[1:] == []


def test_no_quotes_or_no_transactions_writes_nothing(env):
    env['df'] = pd.DataFrame()
    with pytest.raises(snapshot.SnapshotError): take()
    env['quotes'].clear()
    with pytest.raises(snapshot.SnapshotError): take()
    assert env['sheet'].rows[1:] == []


def test_unreadable_history_writes_nothing(env, monkeypatch):
    def fail(n): raise RuntimeError('boom')
    monkeypatch.setattr(env['sheet'], 'col_values', fail)
    with pytest.raises(RuntimeError): take()
    assert env['sheet'].rows[1:] == []


def test_retries_temporary_failure(env, monkeypatch):
    calls = []
    def flaky(s, k):
        calls.append(s)
        return None if s == '2454' and calls.count(s) < 3 else env['quotes'][s]
    monkeypatch.setattr(market_data, 'get_quote', flaky)
    take()
    assert len(env['sheet'].rows) == 2


def test_no_holdings_records_cash(env):
    env['df'] = env['df'].iloc[:1]
    take()
    assert env['sheet'].rows[1] == ['2026-01-08', '500,000', '500,000', '0']
