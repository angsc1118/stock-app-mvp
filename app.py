# ==============================================================================
# 檔案名稱: app.py
# 
# 修改歷程:
# 2026-12-31: [Feat] 新增各證券戶損益與資產成長趨勢；缺股價時不再顯示虧損 100%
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

    /* 其他元件 */
    .tight-list-item { display: flex; justify-content: space-between; padding: 8px 0; border-bottom: 1px solid #333333; font-size: 14px; }
    .tight-list-item:last-child { border-bottom: none; }
    .stock-name { font-weight: 600; color: #E0E0E0; }
    div.stButton > button { background-color: #29B6F6; color: white; border: none; border-radius: 6px; font-weight: 600; height: 42px; transition: all 0.3s ease; }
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

    html = f"""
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
    st.markdown(html, unsafe_allow_html=True)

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
c_head, c_btn = st.columns([7, 1])
with c_head:
    st.markdown("## 🌐 Global Asset Overview")
with c_btn:
    if st.button("🔄 更新數據", use_container_width=True):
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
def render_account_summary(df_raw):
    """各證券戶損益與合計"""
    st.markdown("##### 🏦 各證券戶損益")
    df_unrealized = logic.calculate_unrealized_pnl(
        logic.calculate_fifo_report(df_raw), st.session_state.get("realtime_prices", {}))
    df_acc = logic.calculate_account_summary(df_raw, df_unrealized, logic.calculate_realized_report(df_raw))
    if df_acc.empty:
        st.info("尚無帳戶資料")
        return

    total = logic.summarize_portfolio(df_unrealized)
    sum_cols = ['現金餘額', '持股成本', '股票市值', '已實現損益 (含股息)', '總資產']
    total_row = {'證券戶': '合計', **df_acc[sum_cols].sum().to_dict(),
                 '未實現損益': total['pnl'], '報酬率 (%)': total['return_pct']}
    df_show = pd.concat([df_acc.drop(columns='缺股價檔數'), pd.DataFrame([total_row])], ignore_index=True)
    pnl_cols = ['未實現損益', '報酬率 (%)', '已實現損益 (含股息)']
    df_show[pnl_cols] = df_show[pnl_cols].astype(float)

    formats = {c: "{:,.0f}" for c in df_show.columns if c != '證券戶'}
    formats['報酬率 (%)'] = "{:,.2f}%"
    st.dataframe(
        df_show.style.format(formats, na_rep="—")
        .map(lambda v: "color: #00A152" if v > 0 else "color: #E53935" if v < 0 else "", subset=pnl_cols),
        use_container_width=True, hide_index=True
    )

    df_unmatched = logic.find_unmatched_sales(df_raw)
    if not df_unmatched.empty:
        with st.expander(f"⚠️ 有 {df_unmatched['股票'].nunique()} 檔股票的買賣帳戶對不上，分戶數字僅供參考 (點擊查看)"):
            st.caption("這些賣出在記錄的證券戶裡沒有足夠庫存，通常是帳戶選錯、空白，或股票曾轉戶。"
                       "這些股票已改用各戶合計計算，合計庫存不受影響；修正試算表的「交易帳戶」後，分戶數字就會正確。")
            st.dataframe(df_unmatched, use_container_width=True, hide_index=True)

def render_asset_trend(df_raw):
    """資產成長趨勢 (資料來自每日自動快照與手動記錄)"""
    c_title, c_record = st.columns([4, 1])
    c_title.markdown("##### 📈 資產成長趨勢")
    today_tw = (datetime.utcnow() + timedelta(hours=8)).date()

    if c_record.button("📝 記錄今日資產", use_container_width=True):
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

    df_history = database.load_asset_history()
    if df_history.empty:
        st.info("尚無歷史資產紀錄")
        return
    df_history['日期'] = pd.to_datetime(df_history['日期'])
    df_history = df_history.sort_values('日期').drop_duplicates(subset=['日期'], keep='last')
    latest = df_history['日期'].iloc[-1].date()
    st.caption(f"最近一筆紀錄：{latest}（每個交易日收盤後自動記錄）")
    # 連假最長約 10 天，超過 14 天代表自動記錄可能已停止
    if (today_tw - latest).days > 14:
        notice("資產已超過 14 天沒有自動記錄，請到 GitHub 儲存庫的 Actions 頁面查看「每日資產快照」是否停用或失敗。")
    fig = go.Figure(go.Scatter(x=df_history['日期'], y=df_history['總資產'], mode='lines+markers',
                               line=dict(color='#29B6F6', width=3)))
    fig.update_layout(template="plotly_dark", height=300, margin=dict(t=10, b=10, l=10, r=10), yaxis=dict(tickformat=",.0f"),
                      paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)', font=dict(color='#E0E0E0'))
    st.plotly_chart(fig, use_container_width=True)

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
    # 區塊 1: KPI (動態)
    render_kpi_section(df_raw)
    st.markdown("<br>", unsafe_allow_html=True)
    
    render_account_summary(df_raw)
    render_asset_trend(df_raw)
    st.markdown("<br>", unsafe_allow_html=True)

    # 區塊 2: Goals (靜態 - 解決閃爍問題)
    render_goals_section(df_raw, zen_mode)
    st.markdown("<br>", unsafe_allow_html=True)
    
    # 區塊 3: Charts (動態)
    render_charts_section(df_raw)
