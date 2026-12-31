# ==============================================================================
# 檔案名稱: logic.py
# 
# 修改歷程:
# 2026-12-31: [Fix] 買賣帳戶對不上的股票改用跨帳戶配對，已賣出的股票不再留在庫存
# 2026-12-31: [Fix] 庫存與損益改依證券戶分開做 FIFO；缺股價不再當成 0 元；保留代號前導零
# 2025-12-11 14:00:00: [Feat] 第四階段：目標進度增加時間維度運算 (Time Pacer)
# 2025-12-11 13:30:00: [Feat] 第三階段：支援「還款」邏輯 (視為負向現金流)
# 2025-11-24 17:10:00: [Fix] 修正 calculate_volume_ratio 量比公式；統一單位為「張」(將 Vol10 除以 1000)
# 2025-11-24 13:00:00: [Fix] 強化 calculate_account_balances，使用 regex 強制清除 $ 與 , 避免字串串接錯誤
# 2025-11-24 09:45:00: [Fix] 強制同日交易排序：先買進後賣出
# ==============================================================================

import pandas as pd
from collections import deque
import uuid
from datetime import datetime

# --- 常數設定 ---
COMMISSION_RATE = 0.001425
MIN_FEE = 1
TAX_RATE = 0.003       # 一般股票交易稅
ETF_TAX_RATE = 0.001   # ETF 交易稅

def calculate_fees(qty, price, action, discount=1.0, stock_id=""):
    """計算單筆交易的費用與淨收付"""
    gross_amount = int(qty * price)
    commission = 0
    tax = 0
    
    if action in ['買進', '賣出']:
        raw_commission = int(gross_amount * COMMISSION_RATE * discount)
        commission = max(raw_commission, MIN_FEE) if gross_amount > 0 else 0

    if action == '賣出':
        clean_id = normalize_stock_id(stock_id)
        current_tax_rate = ETF_TAX_RATE if clean_id.startswith("00") else TAX_RATE
        tax = int(gross_amount * current_tax_rate)
    
    other_fees = 0
    total_fees = commission + tax + other_fees
    
    net_cash_flow = 0
    if action in ['買進', '現金增資']:
        net_cash_flow = -(gross_amount + total_fees)
    elif action == '賣出':
        net_cash_flow = gross_amount - total_fees
    elif action == '現金股利':
        net_cash_flow = gross_amount - total_fees
    elif action == '入金':
        net_cash_flow = gross_amount
    elif action in ['出金', '還款']:
        net_cash_flow = -gross_amount
        
    return {
        "gross_amount": gross_amount,
        "commission": commission,
        "tax": tax,
        "other_fees": other_fees,
        "total_fees": total_fees,
        "net_cash_flow": net_cash_flow
    }

def generate_txn_id():
    return f"TXN-{str(uuid.uuid4())[:8].upper()}"

def _safe_float(value):
    """輔助函式：安全轉換字串為浮點數"""
    try:
        if isinstance(value, (int, float)):
            return float(value)
        # 使用 regex 移除非數字字元 (保留 . 和 -)
        clean_val = str(value).replace(',', '').replace('$', '').strip()
        if not clean_val:
            return 0.0
        return float(clean_val)
    except:
        return 0.0

def _get_action_sort_order(action):
    if action in ['買進', '現金增資', '股票股利']: return 1
    elif action == '賣出': return 2
    else: return 3

UNKNOWN_ACCOUNT = '未指定帳戶'
EPSILON = 0.001

def normalize_stock_id(value):
    """
    統一股票代號格式，保留 / 補回前導零。
    在試算表直接輸入 0050、00878 會被存成數字 50、878。台股代號至少 4 碼，
    因此 3 碼以下的純數字必定是遺失前導零的 00 開頭代號。
    (006208 被存成 6208 時與一般 4 碼股票無法區分，不自動更動)
    """
    if value is None or (isinstance(value, float) and pd.isna(value)): return ""
    if isinstance(value, float) and value.is_integer(): value = int(value)
    sid = str(value).strip().replace(',', '')  # 數字格式的儲存格可能帶千分位
    if sid.isascii() and sid.isdigit() and 0 < int(sid) and len(sid) <= 3:
        return sid.zfill(5) if len(sid) == 3 else sid.zfill(4)
    return sid

def normalize_account(value):
    """統一帳戶名稱；空白者歸到「未指定帳戶」"""
    if value is None or (isinstance(value, float) and pd.isna(value)): return UNKNOWN_ACCOUNT
    return str(value).strip() or UNKNOWN_ACCOUNT

def run_fifo(df):
    """
    先進先出配對，庫存與已實現損益共用此結果。

    依「證券戶 + 股票」分開配對；但只要某檔股票有賣出在該戶找不到足夠的買進，
    就表示這檔的帳戶紀錄不可靠 (帳戶選錯、空白或曾轉戶)，整檔改為跨帳戶合併配對，
    否則已賣出的股票會一直留在買進那一戶的庫存。

    回傳 dict: _match_fifo 的內容，另加
      account_issues: 分戶配對時股數不足的賣出 (同 sales 格式)
      pooled_ids:     改為跨帳戶配對的股票代號
    """
    by_account = _match_fifo(df)
    issues = [s for s in by_account['sales'] if s['unmatched_qty']]
    pooled_ids = {s['stock_id'] for s in issues}
    result = _match_fifo(df, pooled_ids) if pooled_ids else by_account
    return {**result, 'account_issues': issues, 'pooled_ids': pooled_ids}

def _match_fifo(df, pooled_ids=frozenset()):
    """
    依「證券戶 + 股票」配對；pooled_ids 內的股票不分證券戶。

    回傳 dict:
      open_lots: {(帳戶, 代號): [批次, ...]} 尚未賣出的買進批次，帳戶為買進時的帳戶
      sales:     每筆賣出一個 dict，matches 為其對應的買進批次，
                 unmatched_qty 為找不到買進紀錄的股數
      dividends: 現金股利
      names:     {代號: 股票名稱}
    """
    if df.empty: return {'open_lots': {}, 'sales': [], 'dividends': [], 'names': {}}
    df = df.copy()
    df.columns = df.columns.str.strip()
    df['交易日期'] = pd.to_datetime(df['交易日期'])
    df['sort_order'] = df['交易類別'].apply(_get_action_sort_order)
    df = df.sort_values(by=['交易日期', 'sort_order']).reset_index(drop=True)

    queues, sales, dividends, names = {}, [], [], {}

    for _, row in df.iterrows():
        action = row.get('交易類別', '')
        if action in ['入金', '出金', '還款']: continue
        sid = normalize_stock_id(row.get('股票代號', ''))
        name = str(row.get('股票名稱', '')).strip()
        account = normalize_account(row.get('交易帳戶', ''))
        if sid and name: names[sid] = name

        qty = _safe_float(row.get('股數'))
        price = _safe_float(row.get('單價'))
        fee = _safe_float(row.get('手續費'))
        tax = _safe_float(row.get('交易稅'))
        other = _safe_float(row.get('其他費用'))
        base = {'txn_id': str(row.get('交易ID', '')).strip(), 'date': row['交易日期'],
                'account': account, 'stock_id': sid, 'name': name, 'price': price}
        lots = queues.setdefault((None if sid in pooled_ids else account, sid), deque())

        if action in ['買進', '現金增資', '股票股利']:
            if qty <= 0: continue
            cost = fee + other + (0 if action == '股票股利' else qty * price)
            lots.append({**base, 'action': action, 'qty': qty, 'unit_cost': cost / qty})
        elif action == '賣出':
            remaining = qty
            matches = []
            while remaining > EPSILON and lots:
                lot = lots[0]
                used = min(lot['qty'], remaining)
                matches.append({**lot, 'qty': used})
                lot['qty'] -= used
                remaining -= used
                if lot['qty'] <= EPSILON: lots.popleft()
            sales.append({**base, 'qty': qty, 'net_proceeds': qty * price - fee - tax - other,
                          'matches': matches, 'unmatched_qty': remaining if remaining > EPSILON else 0})
        elif action == '現金股利':
            dividends.append({**base, 'net_amount': qty * price - fee - tax - other})

    open_lots = {}
    for lots in queues.values():
        for lot in lots: open_lots.setdefault((lot['account'], lot['stock_id']), []).append(lot)
    return {'open_lots': open_lots,
            'sales': sales, 'dividends': dividends, 'names': names}

def calculate_fifo_report(df):
    """庫存成本 (每個證券戶、每檔股票一列)；跨帳戶合計請用 combine_accounts"""
    result = run_fifo(df)
    report_data = []
    for (account, sid), lots in result['open_lots'].items():
        total_shares = sum(lot['qty'] for lot in lots)
        if total_shares > EPSILON:
            total_cost = sum(lot['qty'] * lot['unit_cost'] for lot in lots)
            report_data.append({
                '交易帳戶': account,
                '股票代號': sid,
                '股票名稱': result['names'].get(sid, '未命名'),
                '庫存股數': int(total_shares),
                '總持有成本 (FIFO)': int(total_cost),
                '平均成本': round(total_cost / total_shares, 2)
            })
    return pd.DataFrame(report_data)

def _add_ratios(df):
    """由金額欄位計算報酬率與持股佔比；沒有股價的列維持空值"""
    cost = df['總持有成本 (FIFO)']
    df['報酬率 (%)'] = (df['未實現損益'] / cost.where(cost != 0) * 100).where(cost != 0, df['未實現損益'] * 0)
    total = df['股票市值'].sum()
    df['佔總資產比例 (%)'] = df['股票市值'] / total * 100 if total else df['股票市值'] * 0
    return df.sort_values(by='佔總資產比例 (%)', ascending=False, na_position='last').reset_index(drop=True)

def _format_sell_costs(df):
    return df.apply(
        lambda r: '-' if pd.isna(r['預估手續費'])
        else f"{int(r['預估手續費'] + r['預估交易稅'])} ({int(r['預估手續費'])}+{int(r['預估交易稅'])})", axis=1)

def calculate_unrealized_pnl(df_fifo, current_price_map):
    """計算未實現損益。沒有有效股價的持股，市值與損益為空值 (NaN)，不會當成 0 元。"""
    if df_fifo.empty: return df_fifo
    df = df_fifo.copy()
    df['股票'] = df['股票名稱'] + '(' + df['股票代號'] + ')'
    prices = pd.to_numeric(df['股票代號'].map(current_price_map), errors='coerce').astype(float)
    df['目前市價'] = prices.where(prices > 0)
    df['股票市值'] = df['庫存股數'] * df['目前市價']

    def get_sell_costs(row):
        if pd.isna(row['股票市值']): return float('nan'), float('nan')
        market_value = int(row['股票市值'])
        tax_rate = ETF_TAX_RATE if row['股票代號'].startswith("00") else TAX_RATE
        return max(int(market_value * COMMISSION_RATE), MIN_FEE), int(market_value * tax_rate)

    costs = [get_sell_costs(row) for _, row in df.iterrows()]
    df['預估手續費'] = [float(c[0]) for c in costs]
    df['預估交易稅'] = [float(c[1]) for c in costs]
    df['未實現損益'] = df['股票市值'] - df['總持有成本 (FIFO)'] - df['預估手續費'] - df['預估交易稅']
    df['賣出額外費用'] = _format_sell_costs(df)
    df['配息金額'] = 0
    return _add_ratios(df)

def combine_accounts(df_unrealized):
    """把各證券戶的庫存合併成每檔股票一列；金額為各戶加總，因此合計必等於分戶之和"""
    if df_unrealized.empty: return df_unrealized
    money_cols = ['股票市值', '未實現損益', '預估手續費', '預估交易稅']
    grouped = df_unrealized.groupby('股票代號', sort=False)
    df = grouped[['庫存股數', '總持有成本 (FIFO)', '配息金額']].sum()
    df[money_cols] = grouped[money_cols].sum(min_count=1)
    df[['股票名稱', '股票', '目前市價']] = grouped[['股票名稱', '股票', '目前市價']].first()
    df['平均成本'] = (df['總持有成本 (FIFO)'] / df['庫存股數']).round(2)
    df = df.reset_index()
    df['賣出額外費用'] = _format_sell_costs(df)
    return _add_ratios(df)

def summarize_portfolio(df_unrealized):
    """
    庫存總計。沒有股價的持股以「持有成本」估算市值，且不列入未實現損益；
    missing 列出這些股票，畫面必須據此提示，也不可將估算值存入資產歷史。
    """
    if df_unrealized.empty:
        return {'market_value': 0, 'cost': 0, 'pnl': 0, 'return_pct': 0, 'missing': []}
    priced = df_unrealized['股票市值'].notna()
    cost = df_unrealized['總持有成本 (FIFO)']
    priced_cost = cost[priced].sum()
    pnl = df_unrealized.loc[priced, '未實現損益'].sum() if priced.any() else None
    return {
        'market_value': df_unrealized['股票市值'].fillna(cost).sum(),
        'cost': cost.sum(),
        'pnl': pnl,
        'return_pct': None if pnl is None else (pnl / priced_cost * 100 if priced_cost else 0),
        'missing': df_unrealized.loc[~priced, '股票'].unique().tolist()
    }

def calculate_realized_report(df):
    """已實現損益 (含股息)，每筆附證券戶"""
    result = run_fifo(df)
    realized_records = []
    for sale in result['sales']:
        matched_qty = sum(m['qty'] for m in sale['matches'])
        # 完全沒有買進紀錄時成本未知，不可當成 0 成本獲利；由 find_unmatched_sales 提示
        if matched_qty <= EPSILON: continue
        cost_basis = sum(m['qty'] * m['unit_cost'] for m in sale['matches'])
        proceeds = sale['net_proceeds']
        if sale['unmatched_qty']: proceeds *= matched_qty / sale['qty']
        realized_pnl = proceeds - cost_basis
        realized_records.append({
            '交易日期': sale['date'], '交易帳戶': sale['account'], '股票代號': sale['stock_id'],
            '股票名稱': sale['name'], '交易類別': '賣出', '已實現損益': int(realized_pnl),
            '報酬率 (%)': (realized_pnl / cost_basis * 100) if cost_basis > 0 else 0, '本金(成本)': int(cost_basis)
        })
    for div in result['dividends']:
        realized_records.append({
            '交易日期': div['date'], '交易帳戶': div['account'], '股票代號': div['stock_id'],
            '股票名稱': div['name'], '交易類別': '股息', '已實現損益': int(div['net_amount']),
            '報酬率 (%)': 0, '本金(成本)': 0
        })
    df_res = pd.DataFrame(realized_records)
    if not df_res.empty:
        df_res = df_res.sort_values('交易日期', kind='stable').reset_index(drop=True)
        df_res['年'] = df_res['交易日期'].dt.year
        df_res['月'] = df_res['交易日期'].dt.strftime('%Y-%m')
        df_res['股票'] = df_res['股票名稱'] + '(' + df_res['股票代號'] + ')'
    return df_res

def find_unmatched_sales(df):
    """列出「賣出股數超過該證券戶庫存」的交易，通常是帳戶選錯、空白、曾轉戶或漏記買進"""
    result = run_fifo(df)
    still_missing = {s['stock_id'] for s in result['sales'] if s['unmatched_qty']}
    return pd.DataFrame([{
        '交易日期': s['date'].date(), '賣出記在': s['account'], '股票': f"{s['name']}({s['stock_id']})",
        '賣出股數': int(s['qty']), '該戶不足股數': int(s['unmatched_qty']),
        '處理方式': '各戶合計仍不足，可能漏記買進' if s['stock_id'] in still_missing else '已改從其他證券戶的庫存扣除'
    } for s in result['account_issues']])

def calculate_account_balances(df):
    """統計各帳戶的現金餘額 (暴力清洗版)"""
    if df.empty: return {}
    df_calc = df.copy()
    df_calc.columns = df_calc.columns.str.strip()
    col_account = '交易帳戶'
    col_net_cash = '淨收付金額'
    if col_account not in df_calc.columns or col_net_cash not in df_calc.columns: return {}

    # [關鍵修正] 使用 regex=True 一次移除 , 和 $，並強制轉字串
    df_calc[col_net_cash] = df_calc[col_net_cash].astype(str).str.replace(r'[$,]', '', regex=True)
    df_calc[col_net_cash] = pd.to_numeric(df_calc[col_net_cash], errors='coerce').fillna(0)
    
    df_calc[col_account] = df_calc[col_account].apply(normalize_account)
    df_calc = df_calc[df_calc[col_account] != UNKNOWN_ACCOUNT]
    return df_calc.groupby(col_account)[col_net_cash].sum().to_dict()

def calculate_account_summary(df, df_unrealized, df_realized):
    """各證券戶的現金、持股與損益 (每戶一列)"""
    balances = calculate_account_balances(df)
    accounts = list(balances)
    for part in (df_unrealized, df_realized):
        if not part.empty: accounts += [a for a in part['交易帳戶'].unique() if a not in accounts]
    rows = []
    for account in accounts:
        held = df_unrealized[df_unrealized['交易帳戶'] == account] if not df_unrealized.empty else df_unrealized
        total = summarize_portfolio(held)
        realized = df_realized.loc[df_realized['交易帳戶'] == account, '已實現損益'].sum() if not df_realized.empty else 0
        cash = balances.get(account, 0)
        rows.append({
            '證券戶': account, '現金餘額': cash, '持股成本': total['cost'],
            '股票市值': total['market_value'], '未實現損益': total['pnl'], '報酬率 (%)': total['return_pct'],
            '已實現損益 (含股息)': realized, '總資產': cash + total['market_value'],
            '缺股價檔數': len(total['missing'])
        })
    return pd.DataFrame(rows)

def get_volume_multiplier(current_time_str, mp_df):
    if mp_df.empty: return 1.0
    mp_df.columns = mp_df.columns.str.strip()
    col_time = "時間點迄 (HH:MM)"
    col_mult = "量能倍數"
    if col_time not in mp_df.columns or col_mult not in mp_df.columns: return 1.0
    try:
        for index, row in mp_df.iterrows():
            limit_time = str(row[col_time]).strip()
            if ':' in limit_time:
                h, m = limit_time.split(':')
                limit_time = f"{int(h):02d}:{int(m):02d}"
            if current_time_str <= limit_time: return float(row[col_mult])
        return 1.0
    except: return 1.0

def calculate_volume_ratio(current_vol, vol_10ma, multiplier):
    """
    計算量比
    current_vol: 現量 (張)
    vol_10ma: 10日均量 (股) -> [Fix] 需轉為張
    multiplier: 量能倍數
    """
    if vol_10ma is None or vol_10ma == 0: return 0, 0
    
    # 預估量 (張)
    est_vol = current_vol * multiplier
    
    # [Fix] 單位轉換：10日均量 (股) -> 10日均量 (張)
    vol_10ma_sheets = vol_10ma / 1000
    
    # 避免分母為 0
    if vol_10ma_sheets == 0:
        return int(est_vol), 0
        
    ratio = est_vol / vol_10ma_sheets
    return int(est_vol), round(ratio, 2)

# --- [Updated] 目標進度運算 (含時間維度 + 獲利目標自動追蹤) ---
def calculate_goal_progress(df_goals, df_txn):
    if df_goals.empty: return []

    # 1. 預先計算資料：還款累計
    current_repay_map = {}
    if not df_txn.empty:
        df_repay = df_txn[df_txn['交易類別'] == '還款'].copy()
        if not df_repay.empty:
            df_repay['淨收付金額'] = pd.to_numeric(df_repay['淨收付金額'].astype(str).str.replace(',', ''), errors='coerce').abs()
            current_repay_map = df_repay.groupby('股票名稱')['淨收付金額'].sum().to_dict()

    # 2. 預先計算資料：已實現損益 (供獲利目標使用)
    df_realized = calculate_realized_report(df_txn)
    if not df_realized.empty:
        # 確保日期格式為 datetime 以便比較
        df_realized['交易日期'] = pd.to_datetime(df_realized['交易日期'])

    goals_data = []
    today = datetime.now()

    for _, row in df_goals.iterrows():
        name = str(row.get('目標名稱', '')).strip()
        target = float(row.get('目標金額', 0))
        goal_type = str(row.get('目標類型', '還款')).strip() # 讀取類型
        
        if target <= 0: continue
        
        current = 0.0
        start_date_str = str(row.get('起始日期', ''))
        end_date_str = str(row.get('截止日期', ''))
        
        # --- 分流邏輯 ---
        if goal_type == '獲利':
            # 獲利型：計算區間內的已實現損益
            if not df_realized.empty:
                try:
                    s_dt = pd.to_datetime(start_date_str)
                    e_dt = pd.to_datetime(end_date_str)
                    # 篩選日期區間
                    mask = (df_realized['交易日期'] >= s_dt) & (df_realized['交易日期'] <= e_dt)
                    profit_sum = df_realized.loc[mask, '已實現損益'].sum()
                    # 若虧損 (負值)，顯示 0 (依需求不顯示負進度)
                    current = max(0, profit_sum)
                except:
                    current = 0
        else:
            # 還款型 (預設)：讀取還款累計 Map
            current = current_repay_map.get(name, 0.0)
        
        # --- 通用進度計算 ---
        pct = (current / target) * 100
        if pct > 100: pct = 100
        
        # 時間維度計算
        time_info = {
            'has_date': False,
            'time_pct': 0,
            'remaining_months': 0,
            'monthly_needed': 0,
            'status': 'normal'
        }
        
        try:
            start_dt = pd.to_datetime(start_date_str)
            end_dt = pd.to_datetime(end_date_str)
            
            if pd.notna(start_dt) and pd.notna(end_dt) and end_dt > start_dt:
                time_info['has_date'] = True
                total_days = (end_dt - start_dt).days
                elapsed_days = (today - start_dt).days
                
                if elapsed_days < 0: t_pct = 0
                elif elapsed_days > total_days: t_pct = 100
                else: t_pct = (elapsed_days / total_days) * 100
                
                time_info['time_pct'] = t_pct
                
                # 落後判斷 (寬容 5%)
                if pct < (t_pct - 5): time_info['status'] = 'behind'
                elif pct > (t_pct + 5): time_info['status'] = 'ahead'
                
                # 剩餘所需計算
                if current < target and end_dt > today:
                    remaining_days = (end_dt - today).days
                    remaining_months = max(remaining_days / 30, 1)
                    monthly_needed = (target - current) / remaining_months
                    time_info['remaining_months'] = remaining_months
                    time_info['monthly_needed'] = monthly_needed
        except:
            pass

        goals_data.append({
            'name': name,
            'target': target,
            'current': current,
            'percent': pct,
            'time_info': time_info
        })
        
    return goals_data
