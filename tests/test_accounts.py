import math
import random
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import database
import logic
import market_data

COLS = ['交易ID', '交易日期', '股票代號', '股票名稱', '交易類別', '股數', '單價',
        '手續費', '交易稅', '其他費用', '淨收付金額', '交易帳戶']


def txns(*rows):
    out = []
    for i, (day, sid, action, qty, price, account) in enumerate(rows):
        out.append([f'T{i}', day, sid, f'N{sid}', action, qty, price, 0, 0, 0, 0, account])
    return pd.DataFrame(out, columns=COLS)


def test_same_stock_in_two_accounts_uses_each_accounts_own_cost():
    df = txns(('2026-01-01', '2330', '買進', 1000, 100, 'A'),
              ('2026-01-02', '2330', '買進', 1000, 200, 'B'),
              ('2026-01-03', '2330', '賣出', 1000, 210, 'B'))
    realized = logic.calculate_realized_report(df)
    assert realized[['交易帳戶', '已實現損益']].values.tolist() == [['B', 10000]]
    held = logic.calculate_fifo_report(df)
    assert held[['交易帳戶', '總持有成本 (FIFO)']].values.tolist() == [['A', 100000]]


def test_combined_equals_sum_of_accounts():
    df = txns(('2026-01-01', '2330', '買進', 1000, 100, 'A'),
              ('2026-01-02', '2330', '買進', 500, 130, 'B'),
              ('2026-01-02', '0050', '買進', 777, 61.3, 'B'))
    by_account = logic.calculate_unrealized_pnl(logic.calculate_fifo_report(df), {'2330': 120, '0050': 60})
    combined = logic.combine_accounts(by_account)
    for col in ['庫存股數', '總持有成本 (FIFO)', '股票市值', '未實現損益']:
        assert combined[col].sum() == pytest.approx(by_account[col].sum())
    assert combined.set_index('股票代號').loc['2330', '平均成本'] == 110
    summary = logic.calculate_account_summary(df, by_account, logic.calculate_realized_report(df))
    assert summary['未實現損益'].sum() == pytest.approx(logic.summarize_portfolio(combined)['pnl'])


@pytest.mark.parametrize('prices', [{}, {'2330': 0}, {'2330': None}])
def test_missing_price_is_not_a_total_loss(prices):
    df = txns(('2026-01-01', '2330', '買進', 1000, 100, 'A'))
    by_account = logic.calculate_unrealized_pnl(logic.calculate_fifo_report(df), prices)
    for frame in (by_account, logic.combine_accounts(by_account)):
        assert math.isnan(frame.loc[0, '未實現損益']) and math.isnan(frame.loc[0, '報酬率 (%)'])
    total = logic.summarize_portfolio(by_account)
    assert total['pnl'] is None and total['market_value'] == 100000 and total['missing'] == ['N2330(2330)']


def test_partially_missing_price_only_counts_priced_stocks():
    df = txns(('2026-01-01', '2330', '買進', 1000, 100, 'A'), ('2026-01-01', '2454', '買進', 1000, 50, 'A'))
    total = logic.summarize_portfolio(
        logic.calculate_unrealized_pnl(logic.calculate_fifo_report(df), {'2330': 110}))
    assert total['pnl'] == 110000 - 100000 - int(110000 * .001425) - 330
    assert total['market_value'] == 160000


@pytest.mark.parametrize('sell_account', ['B', '', ' ', None])
def test_stock_sold_under_another_account_leaves_inventory(sell_account):
    df = txns(('2026-01-01', '2330', '買進', 1000, 100, 'A'),
              ('2026-01-02', '2330', '賣出', 1000, 110, sell_account))
    assert logic.calculate_fifo_report(df).empty
    assert logic.calculate_realized_report(df)['已實現損益'].tolist() == [10000]
    issues = logic.find_unmatched_sales(df)
    assert issues['該戶不足股數'].tolist() == [1000] and '其他證券戶' in issues['處理方式'][0]


def test_sale_without_any_purchase_is_flagged_not_counted_as_profit():
    df = txns(('2026-01-01', '2330', '買進', 1000, 100, 'A'), ('2026-01-03', '2330', '賣出', 2000, 110, 'A'))
    assert logic.calculate_realized_report(df)['已實現損益'].tolist() == [10000]
    assert '漏記買進' in logic.find_unmatched_sales(df)['處理方式'][0]


def pooled_inventory(df):
    """不分帳戶的先進先出 (分戶功能上線前的算法)，回傳 {代號: (股數, 成本)}"""
    lots = {}
    order = df.assign(k=df['交易類別'].map({'買進': 1, '賣出': 2})).sort_values(['交易日期', 'k'], kind='stable')
    for r in order.to_dict('records'):
        held = lots.setdefault(r['股票代號'], [])
        if r['交易類別'] == '買進': held.append([r['股數'], r['單價']]); continue
        left = r['股數']
        while left and held:
            used = min(left, held[0][0]); left -= used; held[0][0] -= used
            if not held[0][0]: held.pop(0)
    return {s: (sum(q for q, _ in h), sum(q * p for q, p in h)) for s, h in lots.items() if h}


def test_combined_inventory_always_matches_pooled_calculation():
    rng = random.Random(1)
    for _ in range(150):
        rows = [(f'2026-01-{rng.randint(1, 28):02d}', rng.choice(['2330', '2454', '0050']), rng.choice(['買進', '賣出']),
                 rng.randint(1, 5) * 100, rng.randint(10, 99), rng.choice(['A', 'B', ''])) for _ in range(20)]
        df = txns(*rows)
        report = logic.calculate_fifo_report(df)
        expected = pooled_inventory(df)
        shares = report.groupby('股票代號')['庫存股數'].sum().to_dict() if not report.empty else {}
        assert shares == {s: q for s, (q, _) in expected.items()}
        # 帳戶對不上的股票，連成本也與不分帳戶的算法一致
        for sid in logic.run_fifo(df)['pooled_ids'] & expected.keys():
            assert report.loc[report['股票代號'] == sid, '總持有成本 (FIFO)'].sum() == expected[sid][1]


def test_fifo_matches_carry_purchase_details():
    df = txns(('2026-01-01', '2330', '買進', 1000, 100, 'A'), ('2026-01-02', '2330', '買進', 1000, 120, 'A'),
              ('2026-01-03', '2330', '賣出', 1500, 130, 'A'))
    sale = logic.run_fifo(df)['sales'][0]
    assert [(m['txn_id'], m['qty'], m['price']) for m in sale['matches']] == [('T0', 1000, 100), ('T1', 500, 120)]


@pytest.mark.parametrize('raw,expected', [
    ('0050', '0050'), (50, '0050'), ('50', '0050'), (878, '00878'), ('00631L', '00631L'),
    (2330, '2330'), (2330.0, '2330'), (' 006208 ', '006208'), ('3,017', '3017'), ('', ''), (None, '')])
def test_normalize_stock_id(raw, expected):
    assert logic.normalize_stock_id(raw) == expected


def test_input_dataframe_is_not_modified():
    df = txns(('2026-01-01', '2330', '買進', 1000, 100, 'A'))
    before = df.copy(deep=True)
    logic.calculate_fifo_report(df); logic.calculate_realized_report(df); logic.calculate_account_balances(df)
    pd.testing.assert_frame_equal(df, before)


def test_sheet_reader_keeps_leading_zeros_and_numbers():
    import gspread

    class Sheet(gspread.Worksheet):
        def __init__(self): pass
        def get(self, *a, **k): return [['股票代號', '股數', '單價', '備註'], ['0050', '1,000', '61.5', '']]
        def get_all_values(self, *a, **k): return self.get()

    assert database._read_records(Sheet()) == [{'股票代號': '0050', '股數': 1000, '單價': 61.5, '備註': ''}]


@pytest.mark.parametrize('body,expected', [
    ({'lastPrice': 105, 'closePrice': 100}, 100.0),
    ({'lastPrice': 105, 'previousClose': 99}, 99.0),
    ({'total': {'tradeVolume': 1}}, None)])
def test_price_is_last_trade_and_never_zero(monkeypatch, body, expected):
    class Response:
        status_code = 200
        def json(self): return body
    monkeypatch.setattr(market_data.requests, 'get', lambda *a, **k: Response())
    assert market_data.get_price_from_fugle('2330', 'x') == expected
