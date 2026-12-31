# ==============================================================================
# 檔案名稱: app.py
# 
# 修改歷程:
# 2026-12-31: [Fix] 新增各證券戶損益；自動更新會實際抓股價；缺股價時不顯示虧損 100%、不記錄資產
# 2025-11-27 13:45:00: [UI] 優化首頁 UX (行動版更新按鈕、台股紅漲綠跌 Metric、Toast 回饋)
# 2025-11-24 16:45:00: [UI] 將戰情室控制台移回 Sidebar；移除主畫面 Container
# ==============================================================================

import streamlit as st
import pandas as pd
import plotly.express as px
from datetime import date, datetime, timedelta
import time

import database
import logic
import market_data

# 設定頁面配置
st.set_page_config(page_title="股票資產戰情室", layout="wide", page_icon="📈")

# 1. 初始化
if "realtime_prices" not in st.session_state: st.session_state["realtime_prices"] = {}
if "price_update_time" not in st.session_state: st.session_state["price_update_time"] = None
if "ta_data" not in st.session_state: st.session_state["ta_data"] = {}

try:
    df_raw = database.load_data()
except:
    df_raw = pd.DataFrame()

# ==============================================================================
# 2. 側邊欄 (保留導航與被動資訊，主動操作移至主畫面)
# ==============================================================================
with st.sidebar:
    st.header("戰情室導航")
    st.info("💡 提示：如需「新增交易」或「查詢明細」，請點擊左側頁籤前往 **帳務管理**。")

# ==============================================================================
# 3. 主畫面 Dashboard
# ==============================================================================

# --- [UI優化] 頂部區塊：標題 + 快速更新按鈕 (Mobile Friendly) ---
col_header, col_btn = st.columns([3, 1], gap="small")

with col_header:
    st.title("📈 股票資產戰情室")

with col_btn:
    # 增加垂直留白，讓按鈕對齊標題文字
    st.write("") 
    st.write("")
    if st.button("🔄 更新股價", use_container_width=True, help="連線 API 取得最新報價"):
        if not df_raw.empty:
            temp_fifo = logic.calculate_fifo_report(df_raw)
            if not temp_fifo.empty:
                stock_ids = temp_fifo['股票代號'].unique().tolist()
                
                # [UI優化] 使用 status 顯示詳細進度，取代 spinner
                with st.status("🚀 連線交易所主機中...", expanded=True) as status:
                    st.write("1. 正在抓取即時報價 (Fugle API)...")
                    prices = market_data.refresh_prices(stock_ids)
                    
                    st.write("2. 計算技術指標 (均線/量能)...")
                    ta_data = market_data.get_batch_technical_analysis(stock_ids)
                    
                    if prices: status.update(label="✅ 資料更新完成！", state="complete", expanded=False)
                    else: status.update(label="❌ 抓不到股價，請稍後再試", state="error", expanded=False)
                
                st.session_state["ta_data"] = ta_data
                
                # [UI優化] 使用 toast 進行輕量化通知
                if prices: st.toast("已更新最新股價資訊！", icon="🎉")
                time.sleep(1) # 稍作停留讓使用者看到 status 變綠
                st.rerun()
            else:
                st.toast("目前無庫存可更新", icon="ℹ️")

AUTO_REFRESH_SECONDS = 60

def render_account_summary(df_raw, df_unrealized):
    """各證券戶損益與合計"""
    st.subheader("🏦 各證券戶損益")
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
        .map(lambda v: "color: red" if v > 0 else "color: green" if v < 0 else "", subset=pnl_cols),
        use_container_width=True, hide_index=True
    )

    df_unmatched = logic.find_unmatched_sales(df_raw)
    if not df_unmatched.empty:
        with st.expander(f"⚠️ 有 {len(df_unmatched)} 筆賣出在該證券戶找不到足夠的買進紀錄，這些股數未計入已實現損益"):
            st.caption("通常是交易帳戶選錯、漏記買進，或股票曾在證券戶之間轉移。請核對下列交易。")
            st.dataframe(df_unmatched, use_container_width=True, hide_index=True)

# Dashboard Fragment (開啟自動更新時才定時重跑)
def render_dashboard(df_raw, auto_refresh=False):
    # 計算
    acc_balances = logic.calculate_account_balances(df_raw)
    total_cash = sum(acc_balances.values())
    
    df_fifo = logic.calculate_fifo_report(df_raw)
    stock_ids = df_fifo['股票代號'].unique().tolist() if not df_fifo.empty else []

    # 用時間差判斷，避免按下其他按鈕造成的重跑也去抓股價 (預留 5 秒計時誤差)
    elapsed = time.time() - st.session_state.get("price_attempt_ts", 0)
    if auto_refresh and stock_ids and elapsed >= AUTO_REFRESH_SECONDS - 5:
        market_data.refresh_prices(stock_ids)

    df_by_account = logic.calculate_unrealized_pnl(df_fifo, st.session_state["realtime_prices"])
    df_unrealized = logic.combine_accounts(df_by_account)
    
    totals = logic.summarize_portfolio(df_by_account)
    total_market_value = totals['market_value']
    total_assets = total_cash + total_market_value
    cash_ratio = (total_cash / total_assets * 100) if total_assets > 0 else 0

    # 股價狀態
    price_time = st.session_state["price_update_time"]
    missing = totals['missing']
    failed = [s for s in st.session_state.get("price_failed", []) if s in stock_ids]
    prefix = "⚡ 自動更新中 (每60秒)｜" if auto_refresh else ""
    st.caption(f"{prefix}🕒 股價最後更新: {price_time or '尚未更新'}")
    if missing and len(missing) == df_unrealized['股票'].nunique():
        st.warning("尚未取得股價：股票市值與總資產暫以持股成本估算，未實現損益 (欄位顯示 None) 待更新股價後計算。")
    elif missing:
        st.warning(f"以下股票沒有股價，市值暫以成本估算，且未計入未實現損益：{'、'.join(missing)}")
    stale = [s for s in failed if s in st.session_state["realtime_prices"]]
    if stale:
        st.warning(f"以下股票本次更新失敗，沿用前次股價：{'、'.join(stale)}")
    
    # --- A. KPI 指標列 ---
    st.markdown("###") # 增加一點間距
    k1, k2, k3, k4 = st.columns(4)
    
    k1.metric("💰 總資產淨值", f"${int(total_assets):,}")
    k2.metric("💵 總現金餘額", f"${int(total_cash):,}")
    
    # 現金水位邏輯 (保持中性顏色或警告色，這裡設為 off 由數值自行解釋)
    ratio_label = "💧 現金水位"
    k3.metric(ratio_label, f"{cash_ratio:.1f}%") 
    
    # [UI優化] 關鍵修正：套用 delta_color="inverse"
    # Streamlit 預設: 正=綠, 負=紅
    # Inverse: 正=紅 (台股漲), 負=綠 (台股跌)
    k4.metric(
        "📈 未實現損益", 
        "尚未更新" if totals['pnl'] is None else f"${int(totals['pnl']):,}", 
        delta=None if totals['pnl'] is None else f"{totals['return_pct']:.2f}%", 
        delta_color="inverse"
    )

    st.divider()

    render_account_summary(df_raw, df_by_account)

    st.divider()

    # B. 圖表區 (資產趨勢)
    # [UI優化] 記錄資產按鈕區塊 (放在圖表旁或上方)
    col_chart_header, col_record_btn = st.columns([4, 1])
    with col_chart_header:
        st.subheader("📈 資產成長趨勢")
    with col_record_btn:
        if st.button("📝 記錄今日資產", use_container_width=True, help="將當前資產寫入歷史紀錄"):
            today_tw = (datetime.utcnow() + timedelta(hours=8)).date()
            # 股價不完整或不是今天抓的，存進去會讓資產歷史失真
            if stock_ids and (missing or failed or not str(price_time).startswith(str(today_tw))):
                st.error("股價尚未在今天完整更新，未寫入紀錄。請先按「更新股價」。")
            else:
                try:
                    database.save_asset_history(today_tw, int(total_assets), int(total_cash), int(total_market_value))
                    st.toast(f"✅ 已記錄今日資產: ${int(total_assets):,}", icon="💾")
                except Exception as e:
                    st.toast(f"❌ 記錄失敗: {e}", icon="⚠️")

    df_history = database.load_asset_history()
    if not df_history.empty:
        df_history['日期'] = pd.to_datetime(df_history['日期'])
        df_history = df_history.sort_values('日期').drop_duplicates(subset=['日期'], keep='last')
        
        latest = df_history['日期'].iloc[-1].date()
        st.caption(f"最近一筆紀錄：{latest}（每個交易日收盤後自動記錄）")
        # 連假最長約 10 天，超過 14 天代表自動記錄可能已停止
        if ((datetime.utcnow() + timedelta(hours=8)).date() - latest).days > 14:
            st.warning("資產已超過 14 天沒有自動記錄，請到 GitHub 儲存庫的 Actions 頁面查看「每日資產快照」是否停用或失敗。")

        # [UI優化] 線圖顏色調整
        fig_trend = px.line(df_history, x='日期', y='總資產', markers=True)
        fig_trend.update_traces(line_color='#1E88E5', line_width=3, marker_size=8) # 使用穩重的藍色
        fig_trend.update_layout(
            xaxis_title=None, 
            yaxis_title=None, 
            yaxis=dict(tickformat=",.0f"), 
            height=300,
            margin=dict(l=20, r=20, t=20, b=20)
        )
        st.plotly_chart(fig_trend, use_container_width=True)
    
    st.markdown("<br>", unsafe_allow_html=True)

    # C. 圓餅圖
    col_chart1, col_chart2 = st.columns(2)
    with col_chart1:
        st.subheader("🍰 資產配置 (現金 vs 持股)")
        if total_assets > 0:
            pie_data = []
            # 整合現金
            if total_cash > 0:
                pie_data.append({'類別': '現金部位', '金額': total_cash, 'Color': '#90CAF9'}) # 淺藍
            # 整合股票
            if total_market_value > 0:
                pie_data.append({'類別': '股票部位', '金額': total_market_value, 'Color': '#EF5350'}) # 淺紅
            
            df_pie_alloc = pd.DataFrame(pie_data)
            if not df_pie_alloc.empty:
                fig_alloc = px.pie(df_pie_alloc, values='金額', names='類別', hole=0.5, 
                                   color='類別', 
                                   color_discrete_map={'現金部位': '#42A5F5', '股票部位': '#EF5350'})
                fig_alloc.update_traces(textinfo='percent+label')
                fig_alloc.update_layout(showlegend=False, margin=dict(t=20, b=20, l=20, r=20))
                st.plotly_chart(fig_alloc, use_container_width=True)
            else:
                st.info("無資產資料")

    with col_chart2:
        st.subheader("📊 持股分佈 (依市值)")
        if not df_unrealized.empty and df_unrealized['股票市值'].sum() > 0:
            # [UI優化] 自動顯示前幾大持股，避免太亂
            fig_stock_pie = px.pie(df_unrealized, values='股票市值', names='股票', hole=0.5)
            fig_stock_pie.update_traces(textposition='inside', textinfo='percent+label')
            fig_stock_pie.update_layout(showlegend=True, margin=dict(t=20, b=20, l=20, r=20)) 
            st.plotly_chart(fig_stock_pie, use_container_width=True)
        else:
            st.info("更新股價後顯示持股分佈" if missing else "尚無持股資料")

# 4. 主程式執行
if df_raw.empty:
    st.info("目前沒有任何交易資料，請前往「帳務管理」頁面新增第一筆交易。")
else:
    col_toggle, _ = st.columns([1, 1])
    auto_refresh_on = col_toggle.toggle("啟用盤中自動更新 (每60秒)", value=False)
    run_every = AUTO_REFRESH_SECONDS if auto_refresh_on else None
    st.fragment(render_dashboard, run_every=run_every)(df_raw, auto_refresh=auto_refresh_on)
