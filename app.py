# ==============================================================================
# 檔案名稱: app.py
# 
# 修改歷程:
# 2026-12-31: [Feat] 新增各證券戶損益與資產成長趨勢 (按鈕彈出)；缺股價時不再顯示虧損 100%
# 2026-07-13 09:00:00: [Fix] Stock Allocation 圖表改用 go.Pie() 取代 px.pie()，排查「更新數據」後首次繪製圓餅圖時 Segmentation fault 的問題
# 2026-07-13 07:30:00: [Fix] 拿掉 KPI/Charts 兩個 Fragment 的 run_every=60，此參數並未帶來實際效益 (資料只在按下更新按鈕時才會變動)，且是先前「放置 60 秒後崩潰」的觸發點
# 2025-12-11 15:52:00: [Refactor] 方案 A 實作：將 Dashboard 拆分為 KPI(動)、Goals(靜)、Charts(動) 三區塊
# 2025-12-11 15:00:00: [UI] Fix: 強力修正 Expander 標題列背景變白問題
# ==============================================================================

import streamlit as st
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from datetime import date, datetime, timedelta
import html
import time
import math

import database
import logic
import market_data
import utils

# 1. 設定頁面配置
st.set_page_config(page_title="Global Asset Overview", layout="wide", page_icon="📊")

# --- [UI] 注入自定義 CSS ---
st.markdown("""
<style>
    /* 全局背景與字體 */
    .stApp { background-color: #0E1117; color: #FAFAFA; }
    
    /* Expander 樣式修正 */
    div[data-testid="stExpander"] {
        border: none !important;
        box-shadow: none !important;
        background-color: transparent !important;
        color: #FAFAFA !important;
    }
    div[data-testid="stExpander"] > details > summary {
        background-color: #1E2130 !important;
        color: #FAFAFA !important;
        border: 1px solid #333333 !important;
        border-radius: 8px !important;
        padding-left: 10px !important;
    }
    div[data-testid="stExpander"] > details > summary:hover {
        background-color: #262A3B !important;
        color: #29B6F6 !important;
    }
    div[data-testid="stExpanderDetails"] {
        background-color: #0E1117 !important;
        border-top: none !important;
    }
    
    /* 卡片容器樣式 */
    .dashboard-card {
        background-color: #1E2130; border-radius: 10px; padding: 20px;
        margin-bottom: 0px; box-shadow: 0 4px 6px rgba(0, 0, 0, 0.3);
        height: 100%; display: flex; flex-direction: column; justify-content: center;
    }
    .card-header-bar { height: 4px; width: 100%; border-radius: 4px 4px 0 0; margin-bottom: 12px; opacity: 0.8; }
    
    /* Metric 字體 */
    .metric-label { font-size: 14px; color: #B0B0B0; font-weight: 500; letter-spacing: 0.5px; }
    .metric-value { font-size: 32px; font-weight: 700; color: #FFFFFF; margin: 4px 0; }
    .metric-delta { font-size: 13px; font-weight: 500; margin-top: 4px; }
    
    /* 進度條樣式 */
    .goal-container {
        background-color: #1E2130; border-radius: 8px; padding: 15px 20px;
        margin-bottom: 15px; border: 1px solid #333333; position: relative;
    }
    .goal-header { display: flex; justify-content: space-between; margin-bottom: 8px; font-size: 15px; font-weight: 600; color: #E0E0E0; }
    .goal-stats { font-size: 13px; color: #A0A0A0; margin-bottom: 5px; display: flex; justify-content: space-between; }
    .progress-bg { width: 100%; height: 10px; background-color: #333333; border-radius: 5px; overflow: hidden; position: relative; }
    .progress-fill { height: 100%; border-radius: 5px; transition: width 0.5s ease; }
    .time-marker { position: absolute; top: -3px; height: 16px; width: 2px; background-color: #FFFFFF; box-shadow: 0 0 4px rgba(255,255,255,0.8); z-index: 10; }
    .goal-alert { color: #FF5252; font-weight: bold; margin-left: 10px; font-size: 13px; }
    .goal-advice { font-size: 12px; color: #FFAB91; margin-top: 5px; font-style: italic; }

    /* 彈出視窗：首頁固定為深色，視窗也固定深色，避免淺色主題下看不清楚 */
    div[data-testid="stDialog"] > div { background-color: #161925 !important; color: #FAFAFA !important; border: 1px solid #333333; }
    [role="dialog"] h1, [role="dialog"] h2, [role="dialog"] label p, [role="dialog"] button[aria-label="Close"] { color: #FAFAFA !important; }
    [role="dialog"] div[data-testid="stCaptionContainer"], [role="dialog"] div[data-testid="stCaptionContainer"] p { color: #B0B0B0 !important; opacity: 1 !important; }
    .dlg-tiles { display: flex; flex-wrap: wrap; gap: 12px; margin-bottom: 16px; }
    .dlg-tile { flex: 1 1 160px; background-color: #1E2130; border-radius: 10px; padding: 14px 18px; }
    .dlg-value { color: #FAFAFA; font-size: 24px; font-weight: 700; margin-top: 4px; }
    .dlg-scroll { overflow-x: auto; }
    .dlg-scroll table.dlg-table { width: 100%; border-collapse: collapse; font-size: 14px; font-variant-numeric: tabular-nums; }
    .dlg-scroll .dlg-table th, .dlg-scroll .dlg-table td { padding: 10px 12px; text-align: right; white-space: nowrap; border: none; border-bottom: 1px solid #2A2E3D; color: #FAFAFA; }
    .dlg-scroll .dlg-table th { color: #B0B0B0; font-weight: 500; }
    .dlg-scroll .dlg-table th:first-child, .dlg-scroll .dlg-table td:first-child { text-align: left; }
    .dlg-scroll .dlg-table tr.dlg-total td { font-weight: 700; background-color: #1E2130; border-bottom: none; }

    /* 其他元件 */
    .tight-list-item { display: flex; justify-content: space-between; padding: 8px 0; border-bottom: 1px solid #333333; font-size: 14px; }
    .tight-list-item:last-child { border-bottom: none; }
    .stock-name { font-weight: 600; color: #E0E0E0; }
    div.stButton > button { background-color: #29B6F6; color: white; border: none; border-radius: 6px; font-weight: 600; height: 42px; white-space: nowrap; transition: all 0.3s ease; }
    div.stButton > button:hover { background-color: #039BE5; color: white; box-shadow: 0 2px 4px rgba(0,0,0,0.2); }
    div.stButton > button:active { background-color: #0277BD; }
    .g-gtitle, .g-xtitle, .g-ytitle { fill: #E0E0E0 !important; }
</style>
""", unsafe_allow_html=True)

# 2. 輔助函式
def dashboard_card(title, value, delta_text, delta_color, bar_color):
    delta_html = ""
    if delta_text:
        color_hex = "#00E676" if delta_color == "green" else "#FF5252"
        delta_html = f'<div class="metric-delta" style="color: {color_hex};">{delta_text}</div>'
    
    html_code = f"""
    <div class="dashboard-card" style="min-height: 140px;">
        <div class="card-header-bar" style="background-color: {bar_color};"></div>
        <div class="metric-label">{title.upper()}</div>
        <div class="metric-value">{value}</div>
        {delta_html}
    </div>
    """
    st.markdown(html_code, unsafe_allow_html=True)

def notice(text):
    """深色背景上的提示文字 (st.warning 在淺色主題下會看不清楚)"""
    st.markdown(f'<div style="color:#FFB74D; margin-bottom:12px;">⚠️ {text}</div>', unsafe_allow_html=True)

def goal_progress_bar(name, current, target, percent, time_info, zen_mode):
    if percent < 30: bar_color = "linear-gradient(90deg, #FF5252, #FF8A65)" 
    elif percent < 70: bar_color = "linear-gradient(90deg, #FFB74D, #FFD54F)" 
    else: bar_color = "linear-gradient(90deg, #66BB6A, #00E676)" 
    
    time_marker_html = ""
    alert_html = ""
    advice_html = ""
    
    if not zen_mode and time_info['has_date']:
        t_pct = min(max(time_info['time_pct'], 0), 100)
        time_marker_html = f'<div class="time-marker" style="left: {t_pct}%;" title="目前時間進度: {t_pct:.1f}%"></div>'
        
        if time_info['status'] == 'behind':
            alert_html = '<span class="goal-alert">🔴 落後進度</span>'
            needed = time_info['monthly_needed']
            if needed > 0:
                advice_html = f'<div class="goal-advice">💡 為準時達成，建議月存：${int(needed):,}</div>'
        elif time_info['status'] == 'ahead':
            alert_html = '<span style="color:#00E676; margin-left:10px; font-size:13px;">🚀 超前進度</span>'

    goal_html = f"""
    <div class="goal-container">
        <div class="goal-header">
            <span>🎯 {name} {alert_html}</span>
            <span>{percent:.1f}%</span>
        </div>
        <div class="goal-stats">
            <span>目前: ${int(current):,}</span>
            <span>目標: ${int(target):,}</span>
        </div>
        <div class="progress-bg">
            <div class="progress-fill" style="width: {percent}%; background: {bar_color};"></div>
            {time_marker_html}
        </div>
        {advice_html}
    </div>
    """
    st.markdown(goal_html, unsafe_allow_html=True)

# 3. 初始化 Session
if "realtime_prices" not in st.session_state: st.session_state["realtime_prices"] = {}
if "price_update_time" not in st.session_state: st.session_state["price_update_time"] = None
if "ta_data" not in st.session_state: st.session_state["ta_data"] = {}

try:
    df_raw = database.load_data()
except:
    df_raw = pd.DataFrame()

# ==============================================================================
# 4. 側邊欄
# ==============================================================================
utils.render_sidebar_status()

with st.sidebar:
    zen_mode = st.toggle("🧘 專注模式 (Zen Mode)", value=False, help="開啟後將隱藏進度落後警示與時間壓力，只專注於累積金額。")

# ==============================================================================
# 5. Dashboard 分區渲染邏輯 (Split Rendering)
# ==============================================================================

# 頂部標題與更新按鈕
# 橫向容器：視窗較窄時按鈕會整顆換行，文字不會被擠壓
with st.container(horizontal=True, vertical_alignment="center"):
    st.markdown("## 🌐 Global Asset Overview", width="stretch")
    with st.container(horizontal=True, width="content"):
        open_accounts = not df_raw.empty and st.button("🏦 各證券戶損益")
        open_trend = not df_raw.empty and st.button("📈 資產成長趨勢")
        refresh = st.button("🔄 更新數據")

if refresh:
    if not df_raw.empty:
        temp_fifo = logic.calculate_fifo_report(df_raw)
        if not temp_fifo.empty:
            stock_ids = temp_fifo['股票代號'].unique().tolist()
            with st.status("🚀 連線交易所主機中...", expanded=True) as status:
                st.write("1. 抓取即時報價...")
                prices = market_data.refresh_prices(stock_ids)
                st.write("2. 計算技術指標...")
                ta_data = market_data.get_batch_technical_analysis(stock_ids)
                if prices: status.update(label="✅ 更新完成", state="complete", expanded=False)
                else: status.update(label="❌ 抓不到股價，請稍後再試", state="error", expanded=False)
            st.session_state["ta_data"] = ta_data
            st.rerun()

# --- PART A: KPI 卡片 (動態) ---
@st.fragment()
def render_kpi_section(df_raw):
    # 重複必要的計算 (Fragment 獨立性)
    acc_balances = logic.calculate_account_balances(df_raw)
    total_cash = sum(acc_balances.values())
    df_fifo = logic.calculate_fifo_report(df_raw)
    current_prices = st.session_state.get("realtime_prices", {})
    df_by_account = logic.calculate_unrealized_pnl(df_fifo, current_prices)
    totals = logic.summarize_portfolio(df_by_account)
    total_market_value = totals['market_value']
    total_unrealized_pnl = totals['pnl']
    total_cost = totals['cost']
    
    total_assets = total_cash + total_market_value
    cash_ratio = (total_cash / total_assets * 100) if total_assets > 0 else 0

    # 股價狀態
    stock_ids = df_fifo['股票代號'].unique().tolist() if not df_fifo.empty else []
    missing = totals['missing']
    failed = [s for s in st.session_state.get("price_failed", []) if s in stock_ids]
    if missing and len(missing) == len(stock_ids):
        notice("尚未取得股價：總資產暫以持股成本估算，未實現損益待按「更新數據」後計算。")
    elif missing:
        notice(f"以下股票沒有股價，市值暫以成本估算，且未計入未實現損益：{'、'.join(missing)}")
    stale = [s for s in failed if s in current_prices]
    if stale:
        notice(f"以下股票本次更新失敗，沿用前次股價：{'、'.join(stale)}")
    pnl_text = "Unrealized: 尚未更新" if total_unrealized_pnl is None else f"Unrealized: ${int(total_unrealized_pnl):+,}"

    k1, k2, k3 = st.columns(3)
    with k1:
        dashboard_card("Total Net Worth", f"${int(total_assets):,}", pnl_text, "green" if (total_unrealized_pnl or 0) >= 0 else "red", "#29B6F6")
    with k2:
        dashboard_card("Liquidity / Cash", f"${int(total_cash):,}", f"{cash_ratio:.1f}% of Portfolio", "green", "#AB47BC")
    with k3:
        dashboard_card("Invested Cost", f"${int(total_cost):,}", "Total Cost Basis", "green", "#78909C")

# --- 各證券戶損益與資產趨勢 ---
def pnl_html(value, fmt="{:+,.0f}"):
    if pd.isna(value): return '<span style="color:#8A8F9C;">—</span>'
    if value == 0: return fmt.replace("+", "").format(value)
    color = "#00E676" if value > 0 else "#FF5252"
    return f'<span style="color:{color};">{fmt.format(value)}</span>'

def summary_tiles(tiles):
    """彈出視窗上方的重點數字；tiles 為 [(標題, 內容 HTML), ...]"""
    cells = "".join(f'<div class="dlg-tile"><div class="metric-label">{label}</div><div class="dlg-value">{value}</div></div>'
                    for label, value in tiles)
    st.markdown(f'<div class="dlg-tiles">{cells}</div>', unsafe_allow_html=True)

@st.dialog("🏦 各證券戶損益", width="large")
def show_account_summary(df_raw):
    df_unrealized = logic.calculate_unrealized_pnl(
        logic.calculate_fifo_report(df_raw), st.session_state.get("realtime_prices", {}))
    df_acc = logic.calculate_account_summary(df_raw, df_unrealized, logic.calculate_realized_report(df_raw))
    if df_acc.empty:
        notice("尚無帳戶資料")
        return

    total = logic.summarize_portfolio(df_unrealized)
    if total['missing']:
        notice(f"有 {len(total['missing'])} 檔缺股價，市值暫以成本估算。請先按「更新數據」。")
    sum_cols = ['現金餘額', '持股成本', '股票市值', '已實現損益 (含股息)', '總資產']
    total_row = {'證券戶': '合計', **df_acc[sum_cols].sum().to_dict(),
                 '未實現損益': total['pnl'], '報酬率 (%)': total['return_pct']}
    summary_tiles([("總資產", f"${total_row['總資產']:,.0f}"),
                   ("未實現損益", pnl_html(total_row['未實現損益'])),
                   ("已實現損益 (含股息)", pnl_html(total_row['已實現損益 (含股息)']))])

    def row_html(r, css=""):
        numbers = [f"{r[c]:,.0f}" for c in ['總資產', '現金餘額', '股票市值', '持股成本']]
        numbers += [pnl_html(r['未實現損益']), pnl_html(r['報酬率 (%)'], "{:+,.2f}%"), pnl_html(r['已實現損益 (含股息)'])]
        return f'<tr class="{css}"><td>{html.escape(str(r["證券戶"]))}</td>' + "".join(f"<td>{n}</td>" for n in numbers) + "</tr>"

    rows = df_acc.sort_values('總資產', ascending=False).to_dict('records')
    heads = ['證券戶', '總資產', '現金', '股票市值', '持股成本', '未實現損益', '報酬率', '已實現損益']
    st.markdown('<div class="dlg-scroll"><table class="dlg-table"><thead><tr>' + "".join(f"<th>{h}</th>" for h in heads)
                + "</tr></thead><tbody>" + "".join(row_html(r) for r in rows) + row_html(total_row, "dlg-total")
                + "</tbody></table></div>", unsafe_allow_html=True)

def load_history():
    df = database.load_asset_history()
    if df.empty: return df
    df['日期'] = pd.to_datetime(df['日期'])
    return df.sort_values('日期').drop_duplicates(subset=['日期'], keep='last')

def record_today(df_raw):
    today_tw = (datetime.utcnow() + timedelta(hours=8)).date()
    df_fifo = logic.calculate_fifo_report(df_raw)
    stock_ids = df_fifo['股票代號'].unique().tolist() if not df_fifo.empty else []
    totals = logic.summarize_portfolio(
        logic.calculate_unrealized_pnl(df_fifo, st.session_state.get("realtime_prices", {})))
    failed = [s for s in st.session_state.get("price_failed", []) if s in stock_ids]
    # 股價不完整或不是今天抓的，存進去會讓資產歷史失真
    if stock_ids and (totals['missing'] or failed
                      or not str(st.session_state.get("price_update_time")).startswith(str(today_tw))):
        notice("股價尚未在今天完整更新，未寫入紀錄。請先按「更新數據」。")
    else:
        cash, stock = sum(logic.calculate_account_balances(df_raw).values()), totals['market_value']
        try:
            database.save_asset_history(today_tw, int(cash + stock), int(cash), int(stock))
            st.toast(f"✅ 已記錄今日資產: ${int(cash + stock):,}", icon="💾")
        except Exception as e:
            st.toast(f"❌ 記錄失敗: {e}", icon="⚠️")

TREND_RANGES = {"近 3 個月": 90, "近 1 年": 365, "全部": None}

@st.dialog("📈 資產成長趨勢", width="large")
def show_asset_trend(df_raw):
    """資料來自每日自動快照與手動記錄"""
    c_range, c_record = st.columns([3, 1], vertical_alignment="center")
    days = TREND_RANGES[c_range.radio("期間", list(TREND_RANGES), index=1, horizontal=True, label_visibility="collapsed")]
    if c_record.button("📝 記錄今日資產", use_container_width=True): record_today(df_raw)

    df_history = load_history()
    if df_history.empty:
        notice("尚無歷史資產紀錄")
        return
    latest = df_history['日期'].iloc[-1]
    if days: df_history = df_history[df_history['日期'] >= latest - timedelta(days=days)]
    values = df_history['總資產'].map(logic._safe_float)
    summary_tiles([("最新總資產", f"${values.iloc[-1]:,.0f}"),
                   ("較前一筆", pnl_html(values.iloc[-1] - values.iloc[-2] if len(values) > 1 else float('nan'))),
                   ("期間變化", pnl_html(values.iloc[-1] - values.iloc[0] if len(values) > 1 else float('nan')))])

    fig = go.Figure(go.Scatter(x=df_history['日期'], y=values, mode='lines+markers' if len(values) <= 40 else 'lines',
                               line=dict(color='#29B6F6', width=3), hovertemplate='%{x|%Y-%m-%d}<br>$%{y:,.0f}<extra></extra>'))
    axis = dict(gridcolor='#2A2E3D', zeroline=False, tickfont=dict(color='#B0B0B0'))
    fig.update_layout(height=340, margin=dict(t=10, b=40, l=90, r=30), showlegend=False,
                      xaxis=dict(axis, showgrid=False, tickformat='%Y-%m-%d', nticks=6), yaxis=dict(axis, tickformat=",.0f"),
                      paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)', font=dict(color='#E0E0E0'))
    st.plotly_chart(fig, use_container_width=True, theme=None, config={'displayModeBar': False})
    st.caption(f"最近一筆紀錄：{latest.date()}（每個交易日收盤後自動記錄）")

def warn_if_history_stale():
    # 連假最長約 10 天，超過 14 天代表自動記錄可能已停止；平常不顯示
    df_history = load_history()
    if not df_history.empty and (datetime.utcnow() + timedelta(hours=8) - df_history['日期'].iloc[-1]).days > 14:
        notice("資產已超過 14 天沒有自動記錄，請到 GitHub 儲存庫的 Actions 頁面查看「每日資產快照」是否停用或失敗。")

# --- PART B: Financial Goals (靜態, 不自動刷新) ---
def render_goals_section(df_raw, zen_mode):
    df_goals = database.load_goals()
    if not df_goals.empty:
        goals_progress = logic.calculate_goal_progress(df_goals, df_raw)
        
        if goals_progress:
            expander_title = "🎯 Financial Goals (目標累積)" if zen_mode else "🎯 Financial Goals (進度與配速)"
            
            with st.expander(expander_title, expanded=True):
                g_cols = st.columns(2)
                for i, goal in enumerate(goals_progress):
                    with g_cols[i % 2]:
                        goal_progress_bar(
                            goal['name'], 
                            goal['current'], 
                            goal['target'], 
                            goal['percent'],
                            goal['time_info'],
                            zen_mode
                        )

# --- PART C: Charts & Alerts (動態) ---
@st.fragment()
def render_charts_section(df_raw):
    # 重複必要的計算
    acc_balances = logic.calculate_account_balances(df_raw)
    total_cash = sum(acc_balances.values())
    df_fifo = logic.calculate_fifo_report(df_raw)
    current_prices = st.session_state.get("realtime_prices", {})
    df_unrealized = logic.combine_accounts(logic.calculate_unrealized_pnl(df_fifo, current_prices))
    totals = logic.summarize_portfolio(df_unrealized)
    total_market_value = totals['market_value']
    total_assets = total_cash + total_market_value
    cash_ratio = (total_cash / total_assets * 100) if total_assets > 0 else 0

    c1, c2, c3 = st.columns(3)
    
    # Asset Allocation
    with c1:
        with st.container(border=True):
            st.markdown("##### Stock Allocation")
            if not df_unrealized.empty and df_unrealized['股票市值'].sum() > 0:
                sorted_stocks = df_unrealized.dropna(subset=['股票市值']).sort_values('股票市值', ascending=False)
                fig_pie = go.Figure(data=[go.Pie(
                    labels=sorted_stocks['股票名稱'], values=sorted_stocks['股票市值'], hole=0.6,
                    textinfo='percent', textposition='inside'
                )])
                fig_pie.update_layout(template="plotly_dark", showlegend=True, legend=dict(orientation="h", y=-0.2, font=dict(color="#E0E0E0")), margin=dict(t=10, b=10, l=10, r=10), height=250, paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)', font=dict(color='#E0E0E0'))
                st.plotly_chart(fig_pie, use_container_width=True)
            else:
                st.info("更新數據後顯示持股分佈" if totals['missing'] else "尚無持股資料")
                st.write(""); st.write("")

    # Cash by Account
    with c2:
        with st.container(border=True):
            st.markdown("##### Cash by Account")
            if total_cash > 0:
                pie_data = [{'Account': k, 'Value': v} for k, v in acc_balances.items() if v > 0]
                df_cash = pd.DataFrame(pie_data)
                fig_cash = px.pie(df_cash, values='Value', names='Account', hole=0.6, color_discrete_sequence=px.colors.qualitative.Pastel)
                fig_cash.update_traces(textinfo='percent', textposition='inside')
                fig_cash.update_layout(template="plotly_dark", showlegend=True, legend=dict(orientation="h", y=-0.2, font=dict(color="#E0E0E0")), margin=dict(t=10, b=10, l=10, r=10), height=250, paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)', font=dict(color='#E0E0E0'))
                st.plotly_chart(fig_cash, use_container_width=True)
            else:
                st.info("無現金餘額")
                st.write(""); st.write("")

    # Alerts & Actions
    with c3:
        with st.container(border=True):
            st.markdown("##### ⚠️ Alerts & Actions")
            alerts_html = ""
            if cash_ratio < 10: alerts_html += f"<div class='tight-list-item'><span class='stock-name'>🔴 Cash Level</span><span>Critical (&lt;10%)</span></div>"
            elif cash_ratio > 80: alerts_html += f"<div class='tight-list-item'><span class='stock-name'>🟡 Cash Level</span><span>High (&gt;80%)</span></div>"
            else: alerts_html += f"<div class='tight-list-item'><span class='stock-name'>🟢 Cash Level</span><span>Healthy ({cash_ratio:.0f}%)</span></div>"
            
            if not df_unrealized.empty:
                danger_count = len(df_unrealized[df_unrealized['報酬率 (%)'] < -20])
                if danger_count > 0: alerts_html += f"<div class='tight-list-item'><span class='stock-name'>🔴 Stop Loss</span><span>{danger_count} stocks &lt; -20%</span></div>"
                elif totals['missing']: alerts_html += f"<div class='tight-list-item'><span class='stock-name'>⚪ Stop Loss</span><span>{len(totals['missing'])} 檔缺股價</span></div>"
                else: alerts_html += f"<div class='tight-list-item'><span class='stock-name'>🟢 Stop Loss</span><span>All Clear</span></div>"
            
            if not df_unrealized.empty:
                best_stock = df_unrealized.sort_values('報酬率 (%)', ascending=False).iloc[0]
                if best_stock['報酬率 (%)'] > 0: alerts_html += f"<div class='tight-list-item'><span class='stock-name'>🏆 Best Performer</span><span>{best_stock['股票名稱']} (+{best_stock['報酬率 (%)']:.1f}%)</span></div>"

            st.markdown(alerts_html, unsafe_allow_html=True)
            st.write(""); st.write(""); st.write("")

    st.markdown("<br>", unsafe_allow_html=True)

    # Top Movers & Losers
    b1, b2 = st.columns(2)
    with b1:
        with st.container(border=True):
            st.markdown("##### 🚀 Top Gainers")
            if not df_unrealized.empty:
                top_gainers = df_unrealized[df_unrealized['報酬率 (%)'] > 0].sort_values('報酬率 (%)', ascending=False).head(5)
                if not top_gainers.empty:
                    html_list = ""
                    for _, row in top_gainers.iterrows():
                        html_list += f"<div class='tight-list-item'><span class='stock-name'>{row['股票名稱']} ({row['股票代號']})</span><span style='color:#00E676; font-weight:bold;'>+{row['報酬率 (%)']:.2f}%</span></div>"
                    st.markdown(html_list, unsafe_allow_html=True)
                else: st.caption("No positive returns yet.")
            else: st.caption("No Data")

    with b2:
        with st.container(border=True):
            st.markdown("##### 📉 Top Losers")
            if not df_unrealized.empty:
                top_losers = df_unrealized[df_unrealized['報酬率 (%)'] < 0].sort_values('報酬率 (%)', ascending=True).head(5)
                if not top_losers.empty:
                    html_list = ""
                    for _, row in top_losers.iterrows():
                        html_list += f"<div class='tight-list-item'><span class='stock-name'>{row['股票名稱']} ({row['股票代號']})</span><span style='color:#FF5252; font-weight:bold;'>{row['報酬率 (%)']:.2f}%</span></div>"
                    st.markdown(html_list, unsafe_allow_html=True)
                else: st.caption("No negative returns.")
            else: st.caption("No Data")

# 6. 主程式執行 (依序呼叫三個區塊)
if df_raw.empty:
    st.info("目前沒有任何交易資料，請前往「帳務管理」頁面新增第一筆交易。")
else:
    if open_accounts: show_account_summary(df_raw)
    if open_trend: show_asset_trend(df_raw)

    # 區塊 1: KPI (動態)
    render_kpi_section(df_raw)
    st.markdown("<br>", unsafe_allow_html=True)
    warn_if_history_stale()

    # 區塊 2: Goals (靜態 - 解決閃爍問題)
    render_goals_section(df_raw, zen_mode)
    st.markdown("<br>", unsafe_allow_html=True)
    
    # 區塊 3: Charts (動態)
    render_charts_section(df_raw)
