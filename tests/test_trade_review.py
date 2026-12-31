"""交易檢討：配對、判定，以及用假試算表實際跑過輸入與檢討畫面。"""
import sys
from pathlib import Path

import gspread
import pandas as pd
import pytest
import yfinance as yf
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import database
import journal
import logic

HEADER = ["交易ID", "交易日期", "股票代號", "股票名稱", "交易類別", "股數", "單價", "手續費", "交易稅",
          "其他費用", "成交總金額", "總費用", "淨收付金額", "交易帳戶", "備註"]


def txn(txn_id, day, action, qty, price, account="元大A", sid="2330", note=""):
    fee = logic.calculate_fees(qty, price, action, 0.6, sid)
    return [txn_id, day, sid, "測試股", action, qty, price, fee["commission"], fee["tax"], 0,
            fee["gross_amount"], fee["total_fees"], fee["net_cash_flow"], account, note]


class FakeSheet:
    def __init__(self, book, rows):
        self.spreadsheet, self.rows, self.row_count = book, rows, 1000

    def get_all_values(self, **_): return [[str(v) for v in r] for r in self.rows]

    def get_all_records(self, **_): return [dict(zip(self.rows[0], r)) for r in self.rows[1:]]

    def update(self, range_name, values):
        assert int(range_name[1:]) == len(self.rows) + 1, "不可覆寫既有列"
        self.rows += values


class FakeBook:
    def __init__(self, rows):
        self.sheets = {"交易紀錄": FakeSheet(self, [HEADER] + rows)}

    def worksheet(self, name):
        if name not in self.sheets: raise gspread.WorksheetNotFound(name)
        return self.sheets[name]

    def add_worksheet(self, title, rows, cols):
        self.sheets[title] = FakeSheet(self, [])
        return self.sheets[title]


@pytest.fixture
def book(monkeypatch):
    fake = FakeBook([txn("OLD-1", "2025-01-02", "買進", 1000, 100.0, note="舊備註"),
                     txn("OLD-2", "2025-02-03", "賣出", 500, 90.0)])
    monkeypatch.setattr(database, "get_worksheet", lambda name: fake.sheets.get(name))
    monkeypatch.setattr(yf, "download", lambda *a, **k: pd.DataFrame())  # 不連線抓 K 線
    database.st.cache_data.clear()
    return fake


def page(name):
    at = AppTest.from_file(str(ROOT / "pages" / name), default_timeout=30).run()
    assert not at.exception
    return at


def review_table(at): return next(d.value for d in at.dataframe if "判定" in d.value.columns)


def by_label(items, label): return next(i for i in items if i.label == label)


@pytest.mark.parametrize("sell,stop,target,verdict,gap", [
    (85, 95, 120, journal.STOP_LATE, 10000), (95, 95, 120, journal.STOP_OK, 0),
    (94.5, 95, 120, journal.STOP_OK, 0), (98, 95, 120, journal.STOP_EARLY, 0),
    (110, 95, 120, journal.TARGET_EARLY, 10000), (125, 95, 120, journal.TARGET_OK, 0),
    (110, 95, 0, journal.WIN_NO_TARGET, 0), (90, 0, 120, journal.LOSS_NO_STOP, 0),
    (90, 0, 0, journal.NO_PLAN, 0),
])
def test_judge(sell, stop, target, verdict, gap):
    assert journal.judge(100, sell, stop, target, 1000) == (verdict, gap)


def test_match_is_fifo_per_account():
    df = pd.DataFrame([txn("A1", "2025-01-01", "買進", 1000, 100.0), txn("B1", "2025-01-01", "買進", 1000, 50.0, "華南"),
                       txn("A2", "2025-01-02", "買進", 1000, 110.0), txn("S", "2025-01-03", "賣出", 1500, 120.0),
                       txn("X", "2025-01-04", "賣出", 100, 10.0, sid="9999")], columns=HEADER)
    before = df.copy()
    legs = journal.match_trades(df)
    assert legs[["賣出交易ID", "買進交易ID", "股數"]].values.tolist() == [["S", "A1", 1000], ["S", "A2", 500], ["X", "", 100]]
    pd.testing.assert_frame_equal(df, before)
    assert journal.build_review(df, None)["判定"].tolist() == [journal.NO_PLAN, journal.NO_PLAN, journal.NO_BUY]


def test_profit_matches_realized_report():
    df = pd.DataFrame([txn("A1", "2025-01-01", "買進", 1000, 100.0), txn("D", "2025-01-02", "股票股利", 100, 0),
                       txn("A2", "2025-01-03", "買進", 1000, 110.0), txn("S1", "2025-01-04", "賣出", 1050, 120.0),
                       txn("S2", "2025-01-05", "賣出", 500, 90.0), txn("S3", "2025-01-06", "賣出", 1000, 95.0)], columns=HEADER)
    report = logic.calculate_realized_report(df.copy())["已實現損益"].tolist()
    legs = journal.match_trades(df).groupby("賣出交易ID")["損益"].sum()
    assert [int(v) for v in legs] == report


def test_old_trades_work_without_journal_sheet(book):
    at = page("4_🔎_交易回顧.py")
    assert review_table(at)["判定"].tolist() == [journal.NO_PLAN]
    assert "交易檢討" not in book.sheets, "只看不該建立工作表"
    page("1_📝_帳務管理.py")


def submit(at, action, price, **fields):
    next(r for r in at.radio if "操作模式" in r.label).set_value("📝 新增交易").run()
    at.selectbox(key="_ui_action_stock").set_value(action).run()
    at.text_input(key="txn_stock_id").set_value("2454")
    at.text_input(key="txn_stock_name").set_value("聯發科")
    at.number_input(key="txn_qty").set_value(1000)
    at.number_input(key="txn_price").set_value(price)
    for key, value in fields.items():
        (at.number_input if isinstance(value, float) else at.selectbox)(key=key).set_value(value)
    by_label(at.button, "💾 提交交易").click().run()
    assert not at.exception
    return at


def test_enter_buy_and_sell_then_review(book):
    at = page("1_📝_帳務管理.py")
    submit(at, "買進", 100.0, txn_entry_reason="技術突破", txn_stop=95.0, txn_target=120.0)
    assert not at.error
    assert at.session_state["txn_stop"] == 0.0
    submit(at, "賣出", 85.0, txn_exit_reason="到價停損", txn_followed="沒照計畫")

    rows = book.sheets["交易紀錄"].rows
    assert rows[0] == HEADER and all(len(r) == 15 for r in rows)
    assert float(rows[-2][12]) == logic.calculate_fees(1000, 100.0, "買進", 0.6, "2454")["net_cash_flow"]
    saved = book.sheets["交易檢討"].rows
    assert saved[0] == journal.JOURNAL_COLUMNS and [r[0] for r in saved[1:]] == [rows[-2][0], rows[-1][0]]

    top = review_table(page("4_🔎_交易回顧.py")).iloc[0]
    assert (top["判定"], top["差額"], top["是否照計畫"], top["進場理由"]) == (journal.STOP_LATE, 10000, "沒照計畫", "技術突破")


def test_wrong_stop_price_is_rejected(book):
    at = submit(page("1_📝_帳務管理.py"), "買進", 100.0, txn_stop=105.0)
    assert any("停損價" in e.value for e in at.error)
    assert len(book.sheets["交易紀錄"].rows) == 3


def test_journal_failure_does_not_invite_resubmit(book, monkeypatch):
    def fail(entry): raise RuntimeError("網路中斷")
    monkeypatch.setattr(database, "save_journal", fail)
    at = submit(page("1_📝_帳務管理.py"), "買進", 100.0, txn_stop=95.0)
    assert len(book.sheets["交易紀錄"].rows) == 4
    assert not at.error
    assert any("請勿重複提交" in w.value for w in at.warning)


def test_fill_old_trade_later(book):
    at = page("4_🔎_交易回顧.py")
    by_label(at.selectbox, "選擇交易").set_value("OLD-1").run()
    by_label(at.number_input, "預計停損價（0 為不設定）").set_value(95.0)
    by_label(at.button, "💾 儲存").click().run()
    assert not at.exception
    row = review_table(at).iloc[0]
    assert (row["判定"], row["差額"], row["計畫來源"]) == (journal.STOP_LATE, 2500, journal.SOURCE_LATER)
    assert len(book.sheets["交易紀錄"].rows) == 3
