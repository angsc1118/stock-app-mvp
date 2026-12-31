"""
每日資產快照：由 GitHub Actions 在收盤後執行，把總資產、現金、股票市值寫入「資產歷史紀錄」。

- 設定與看盤工具共用 .streamlit/secrets.toml。
- 儲存庫是公開的，執行紀錄任何人都看得到：訊息只能有日期與固定文字，
  不可包含金額、股票代號、帳戶或例外的詳細內容。
"""
import os
import sys
import time
from datetime import datetime, timedelta, timezone

import pandas as pd

import database
import logic
import market_data

TW = timezone(timedelta(hours=8))
CLOSED_HOUR = 14                  # 13:30 收盤，14:00 後的成交價才視為當日收盤價
REFERENCE_STOCKS = ['2330', '0050']  # 幾乎每個交易日都有成交，用來判斷最近交易日
MAX_ATTEMPTS = 3
RETRY_WAIT_SECONDS = 60
REQUEST_INTERVAL_SECONDS = 1.1    # 富果基本方案每分鐘 60 次


class SnapshotError(Exception):
    """無法完成記錄；訊息會公開，只能用固定文字"""


def last_trading_date(quotes):
    """由最後成交時間判斷最近一個交易日；休市日 (含臨時休市) 會得到前一個交易日"""
    times = [q['closeTime'] for q in quotes if q and q.get('closeTime')]
    return datetime.fromtimestamp(max(times) / 1_000_000, TW).date() if times else None


def fetch_quotes(stock_ids, api_key):
    """抓報價；沒有有效股價的會重試，最後仍缺的不會出現在結果中"""
    quotes, pending = {}, list(stock_ids)
    for attempt in range(MAX_ATTEMPTS):
        if attempt: time.sleep(RETRY_WAIT_SECONDS)
        for sid in pending:
            quote = market_data.get_quote(sid, api_key)
            if market_data.price_from_quote(quote) is not None: quotes[sid] = quote
            time.sleep(REQUEST_INTERVAL_SECONDS)
        pending = [s for s in pending if s not in quotes]
        if not pending: break
    return quotes


def recorded_dates():
    dates = pd.to_datetime(pd.Series(database.load_asset_history_dates(), dtype=object),
                           errors='coerce', format='mixed')
    return set(dates.dropna().dt.date)


def take_snapshot(api_key, now=None):
    """執行一次快照，回傳可公開的結果訊息"""
    now = now or datetime.now(TW)

    ref_quotes = fetch_quotes(REFERENCE_STOCKS, api_key)
    trade_date = last_trading_date(ref_quotes.values())
    if trade_date is None:
        raise SnapshotError('無法從富果取得報價，未寫入。請確認 fugle_api_key 是否有效')
    if trade_date == now.date() and now.hour < CLOSED_HOUR:
        return '尚未收盤，未寫入'
    # 已有紀錄 (前次排程或手動按鈕) 一律不改寫
    if trade_date in recorded_dates():
        return f'{trade_date} 已有紀錄，不重複寫入'

    df = database.load_data()
    if df.empty:
        raise SnapshotError('讀不到交易紀錄，未寫入')
    balances = logic.calculate_account_balances(df)
    if not balances:
        raise SnapshotError('算不出現金餘額，未寫入。請確認交易紀錄的欄位')
    df_fifo = logic.calculate_fifo_report(df)
    stock_ids = df_fifo['股票代號'].unique().tolist() if not df_fifo.empty else []
    quotes = {**ref_quotes, **fetch_quotes([s for s in stock_ids if s not in ref_quotes], api_key)}
    prices = {s: market_data.price_from_quote(q) for s, q in quotes.items()}
    totals = logic.summarize_portfolio(logic.calculate_unrealized_pnl(df_fifo, prices))
    if totals['missing']:
        raise SnapshotError('部分持股抓不到股價，未寫入。可在首頁按「更新股價」查看是哪一檔')

    cash, stock = sum(balances.values()), totals['market_value']
    database.save_asset_history(trade_date, int(cash + stock), int(cash), int(stock))
    return f'已記錄 {trade_date} 的資產'


def run():
    """回傳 (是否成功, 可公開的訊息)"""
    import streamlit as st
    try:
        ready = all(k in st.secrets for k in ('gcp_service_account', 'spreadsheet_url', 'fugle_api_key'))
    except Exception:
        ready = False
    if not ready:
        return False, '設定不完整或格式錯誤：請確認 GitHub Secret「STREAMLIT_SECRETS」與 Streamlit 的 Secrets 內容相同'
    try:
        return True, take_snapshot(st.secrets['fugle_api_key'])
    except SnapshotError as e:
        return False, str(e)
    except BaseException as e:  # 含 st.stop()；例外內容可能帶有網址或資料，只公開類型
        return False, f'執行失敗，未確認寫入 ({type(e).__name__})'


if __name__ == '__main__':
    # 其他模組與套件的輸出可能含私人資料，全部丟棄，只印出結果訊息
    public = os.fdopen(os.dup(1), 'w', encoding='utf-8')
    devnull = os.open(os.devnull, os.O_WRONLY)
    os.dup2(devnull, 1)
    os.dup2(devnull, 2)
    ok, message = run()
    print(message if ok else f'::error::{message}', file=public, flush=True)
    sys.exit(0 if ok else 1)
