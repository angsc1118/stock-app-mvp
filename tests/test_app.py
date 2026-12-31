"""以假資料實際執行畫面 (streamlit AppTest)，不連線試算表與富果。"""
import sys
from pathlib import Path

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
import database
import market_data
from test_accounts import txns


@pytest.fixture
def env(monkeypatch):
    df = txns(('2026-01-01', '2330', '買進', 1000, 100, 'A'), ('2026-01-02', '2330', '買進', 1000, 200, 'B'),
              ('2026-01-02', '0050', '買進', 1000, 60, 'B'), ('2026-01-05', '2330', '賣出', 500, 210, 'B'),
              ('2026-01-06', '2454', '賣出', 100, 50, 'C'))
    state = {'saved': [], 'fetched': [], 'prices': {'2330': 150.0, '0050': 66.0}}
    monkeypatch.setattr(database, 'load_data', lambda: df.copy())
    monkeypatch.setattr(database, 'load_asset_history', lambda: pd.DataFrame())
    monkeypatch.setattr(database, 'get_stock_info_map', lambda: {'2330': '台積電'})
    monkeypatch.setattr(database, 'get_account_settings', lambda: {'A': 0.6, 'B': 0.6})
    monkeypatch.setattr(database, 'load_mp_table', lambda: pd.DataFrame())
    monkeypatch.setattr(database, 'load_goals', lambda: pd.DataFrame())
    monkeypatch.setattr(database, 'load_watchlist', lambda: pd.DataFrame())
    monkeypatch.setattr(database, 'save_asset_history', lambda *a: state['saved'].append(a))

    def fetch(ids):
        state['fetched'].append(sorted(ids))
        return {k: v for k, v in state['prices'].items() if k in ids}
    monkeypatch.setattr(market_data, 'get_realtime_prices', fetch)
    monkeypatch.setattr(market_data, 'get_batch_technical_analysis', lambda ids: {})
    return state


def run(name='app.py'):
    at = AppTest.from_file(str(ROOT / name), default_timeout=20).run()
    assert not at.exception
    return at


def click(at, label):
    next(b for b in at.button if label in b.label).click()
    at.run()
    assert not at.exception


def pnl(at):
    return next(m.value for m in at.markdown if 'TOTAL NET WORTH' in m.value).split('Unrealized: ')[1].split('<')[0]


def test_no_price_shows_not_updated_and_blocks_saving(env):
    at = run()
    assert pnl(at) == '尚未更新'
    click(at, '記錄今日資產')
    assert env['saved'] == [] and any('未寫入紀錄' in m.value for m in at.markdown)


def test_after_update_shows_accounts_and_allows_saving(env):
    at = run()
    click(at, '更新數據')
    assert pnl(at).startswith('$')
    table = next(d.value for d in at.dataframe if '證券戶' in d.value.columns)
    assert table['證券戶'].tolist() == ['A', 'B', 'C', '合計']
    pnl_col = table['未實現損益']
    assert pnl_col.iloc[-1] == pytest.approx(pnl_col.iloc[:-1].sum())
    click(at, '記錄今日資產')
    assert len(env['saved']) == 1


def test_partial_failure_blocks_saving(env):
    env['prices'] = {'2330': 150.0}
    at = run()
    click(at, '更新數據')
    click(at, '記錄今日資產')
    assert env['saved'] == []


def test_missing_price_is_not_shown_as_loss(env):
    at = run()
    text = ' '.join(m.value for m in at.markdown)
    assert '檔缺股價' in text and '&lt; -20%' not in text and 'All Clear' not in text


def test_performance_page_filters_by_account(env):
    at = run('pages/3_📊_績效分析.py')
    next(s for s in at.selectbox if '證券戶' in s.label).set_value('B').run()
    assert not at.exception
    assert at.dataframe[0].value['交易帳戶'].tolist() == ['B']


def test_account_page_filters_by_account(env):
    at = run('pages/1_📝_帳務管理.py')
    select = next(s for s in at.selectbox if '檢視證券戶' in s.label)
    assert select.options == ['全部 (合計)', 'A', 'B']
    select.set_value('A').run()
    assert not at.exception
    assert at.dataframe[0].value['庫存股數'].tolist() == [1000]


@pytest.mark.parametrize('change,expected', [(0.35, '0.35%'), (-0.5, '-0.50%'), (2.5, '2.50%')])
def test_monitor_change_percent(env, monkeypatch, change, expected):
    monkeypatch.setattr(market_data, 'get_batch_detailed_quotes',
                        lambda ids: {'2330': {'price': 150.0, 'change_pct': change, 'volume': 1}})
    at = run('pages/2_🚀_盤中監控.py')
    table = next(d.value for d in at.dataframe if '代號' in d.value.columns).set_index('代號')
    assert table.loc['2330', '漲跌幅'] == expected
    assert table.loc['0050', '漲跌幅'] == '-'


def test_debug_page_runs(env):
    run('pages/9_🐞_除錯工具.py')


@pytest.mark.parametrize('days_ago,warned', [(3, False), (20, True)])
def test_stale_history_warning(env, monkeypatch, days_ago, warned):
    day = pd.Timestamp.now('Asia/Taipei').date() - pd.Timedelta(days=days_ago)
    monkeypatch.setattr(database, 'load_asset_history',
                        lambda: pd.DataFrame({'日期': [str(day)], '總資產': [100]}))
    at = run()
    assert any('14 天' in m.value for m in at.markdown) == warned
    assert any(str(day) in c.value for c in at.caption)
