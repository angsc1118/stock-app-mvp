"""以假資料實際執行畫面 (streamlit AppTest)，不連線試算表與富果。"""
import re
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


def record_in_dialog(at):
    """AppTest 每次都整頁重跑而會關閉視窗，因此同一次重跑內同時按下開啟視窗與記錄"""
    click(at, '資產成長趨勢')
    next(b for b in at.button if '資產成長趨勢' in b.label).click()
    next(b for b in at.button if '記錄今日資產' in b.label).click()
    at.run()
    assert not at.exception


def pnl(at):
    return next(m.value for m in at.markdown if 'TOTAL NET WORTH' in m.value).split('Unrealized: ')[1].split('<')[0]


def test_no_price_shows_not_updated_and_blocks_saving(env):
    at = run()
    assert pnl(at) == '尚未更新'
    record_in_dialog(at)
    assert env['saved'] == [] and any('未寫入紀錄' in m.value for m in at.markdown)


def test_after_update_shows_accounts_and_allows_saving(env):
    at = run()
    click(at, '更新數據')
    assert pnl(at).startswith('$')
    assert not any('<table' in m.value for m in at.markdown), '首頁不應常駐顯示'
    click(at, '各證券戶損益')
    source = next(m.value for m in at.markdown if '<table' in m.value)
    rows = [[re.sub('<[^>]+>', '', c) for c in re.findall('<td>(.*?)</td>', r)] for r in re.findall('<tr.*?</tr>', source)][1:]
    assert sorted(r[0] for r in rows[:-1]) == ['A', 'B', 'C'] and rows[-1][0] == '合計'
    pnls = [float(r[5].replace(',', '')) for r in rows]
    assert pnls[-1] == pytest.approx(sum(pnls[:-1]), abs=2)
    record_in_dialog(at)
    assert len(env['saved']) == 1


def test_partial_failure_blocks_saving(env):
    env['prices'] = {'2330': 150.0}
    at = run()
    click(at, '更新數據')
    record_in_dialog(at)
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
    assert next(d.value for d in at.dataframe if '庫存股數' in d.value.columns)['庫存股數'].tolist() == [1000]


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
    click(at, '資產成長趨勢')
    assert any(str(day) in c.value for c in at.caption)


@pytest.mark.parametrize('days_ago,shown', [(30, True), (500, False)])
def test_account_mismatch_only_lists_recent_sales(env, monkeypatch, days_ago, shown):
    sold = str(pd.Timestamp.now('Asia/Taipei').date() - pd.Timedelta(days=days_ago))
    df = txns(('2020-01-01', '2330', '買進', 1000, 100, 'A'), ('2020-01-01', '2454', '買進', 1000, 50, 'A'),
              (sold, '2330', '賣出', 1000, 110, 'B'))
    monkeypatch.setattr(database, 'load_data', lambda: df.copy())
    at = run('pages/1_📝_帳務管理.py')
    assert any('對不上' in e.label for e in at.expander) == shown
    assert next(d.value for d in at.dataframe if '庫存股數' in d.value.columns)['股票'].tolist() == ['N2454(2454)']
    assert not any('對不上' in e.label for e in run().expander), '首頁不再顯示'


def test_account_page_holdings_columns(env):
    at = AppTest.from_file(str(ROOT / 'pages/1_📝_帳務管理.py'), default_timeout=20)
    at.session_state['change_pcts'] = {'2330': 1.25, '0050': None}
    at.session_state['ta_data'] = {'2330': {'Bias60': -3.5}, '0050': {'Signal': '無資料'}}
    at.run()
    assert not at.exception
    table = next(d.value for d in at.dataframe if '庫存股數' in d.value.columns).set_index('股票')
    assert table.columns.tolist() == ['庫存股數', '漲跌幅', '月線(20MA)', '技術訊號', '距季線 % (昨收)', '股票市值',
                                      '未實現損益', '報酬率 (%)', '佔總資產比例 (%)']
    assert table['漲跌幅']['N2330(2330)'] == 1.25 and pd.isna(table['漲跌幅']['N0050(0050)'])
    gap = table['距季線 % (昨收)']
    assert gap['N2330(2330)'] == -3.5 and pd.isna(gap['N0050(0050)'])
