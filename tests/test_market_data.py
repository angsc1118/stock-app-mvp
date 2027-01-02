"""以假日線驗證技術指標，不連線富果。"""
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import market_data


def analyse(monkeypatch, closes, last_day):
    """closes 由舊到新，最後一筆的日期為 last_day"""
    days = pd.date_range(end=last_day, periods=len(closes))
    rows = [{'date': str(d.date()), 'close': c, 'volume': 1000} for d, c in zip(days, closes)]

    class Response:
        status_code = 200
        def json(self): return {'data': rows[::-1]}
    monkeypatch.setattr(market_data.requests, 'get', lambda *a, **k: Response())
    return market_data.get_technical_analysis('2330', 'key')


def taiwan_today():
    return (datetime.utcnow() + timedelta(hours=8)).date()


@pytest.mark.parametrize('last,expected', [(110, 9.82), (90, -9.85), (100, 0)])
def test_ma60_gap_sign(monkeypatch, last, expected):
    result = analyse(monkeypatch, [100] * 59 + [last], taiwan_today() - timedelta(days=1))
    assert result['Bias60'] == pytest.approx(expected, abs=0.01)


def test_ma60_gap_ignores_today(monkeypatch):
    assert analyse(monkeypatch, [100] * 59 + [110, 500], taiwan_today())['Bias60'] == pytest.approx(9.82, abs=0.01)


def test_ma60_gap_needs_60_days(monkeypatch):
    assert analyse(monkeypatch, [100] * 59, taiwan_today() - timedelta(days=1))['Bias60'] is None


def test_taiwan_date_before_8am(monkeypatch):
    """主機為 UTC 時，台灣清晨仍要採用前一日收盤價"""
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None): return cls(2026, 12, 30, 23, 0)
        @classmethod
        def utcnow(cls): return cls(2026, 12, 30, 23, 0)
    monkeypatch.setattr(market_data, 'datetime', Clock)
    assert analyse(monkeypatch, [100] * 59 + [110], '2026-12-30')['Bias60'] == pytest.approx(9.82, abs=0.01)


@pytest.mark.parametrize('quote,expected', [
    ({'closePrice': 568, 'referencePrice': 566, 'previousClose': 566}, 0.35),
    ({'closePrice': 95, 'referencePrice': 96, 'previousClose': 100}, -1.04),  # 除息日以參考價計算
    ({'closePrice': 100, 'referencePrice': 100, 'changePercent': 9.9}, 0),  # 不採用含試撮的漲跌幅
    ({'previousClose': 100, 'referencePrice': 100, 'changePercent': 9.9}, None),
    (None, None),
])
def test_change_pct(quote, expected):
    assert market_data.change_pct_from_quote(quote) == expected


def test_refresh_keeps_price_and_change_together(monkeypatch):
    """抓不到的股票沿用前次的股價與漲跌幅"""
    quotes = {'2330': {'closePrice': 110, 'referencePrice': 100}}
    state = {'realtime_prices': {'0050': 60.0}, 'change_pcts': {'0050': 1.0, '2330': 5.0}}
    monkeypatch.setattr(market_data, 'get_quote', lambda s, k: quotes.get(s))
    monkeypatch.setattr(market_data.time, 'sleep', lambda s: None)
    monkeypatch.setattr(market_data.st, 'secrets', {'fugle_api_key': 'key'})
    monkeypatch.setattr(market_data.st, 'session_state', state)
    market_data.refresh_prices(['2330', '0050'])
    assert state['realtime_prices'] == {'2330': 110.0, '0050': 60.0}
    assert state['change_pcts'] == {'2330': 10.0, '0050': 1.0}
