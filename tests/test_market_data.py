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
