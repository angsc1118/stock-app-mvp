# ==============================================================================
# 檔案名稱: trade_review.py
#
# 【交易檢討畫面】供「交易回顧」頁使用：比對買進時的計畫價與實際賣出價，
# 並可補登舊交易的理由與計畫。補登只寫入「交易檢討」工作表，不改動交易紀錄。
# ==============================================================================

import streamlit as st

import database
import journal
import logic


def render_review(df_raw, df_journal):
    """計畫與實際成交比對"""
    c1, c2, c3 = st.columns(3)
    tolerance = c3.slider("容許誤差 (%)", 0.0, 5.0, 1.0, 0.5,
                          help="成交價與計畫價相差在此範圍內，視為照計畫價成交") / 100
    review = journal.build_review(df_raw, df_journal, tolerance)

    if review.empty:
        st.info("還沒有賣出紀錄可以檢討。")
    else:
        years = sorted(review["賣出日期"].dt.year.unique().tolist(), reverse=True)
        year = c1.selectbox("賣出年度", ["全部"] + years)
        account = c2.selectbox("交易帳戶", ["全部"] + sorted(a for a in review["交易帳戶"].unique() if a))
        view = review
        if year != "全部": view = view[view["賣出日期"].dt.year == year]
        if account != "全部": view = view[view["交易帳戶"] == account]

        late = view[view["判定"] == journal.STOP_LATE]
        early = view[view["判定"] == journal.TARGET_EARLY]
        answered = view.drop_duplicates("賣出交易ID")
        answered = answered[answered["是否照計畫"] != journal.UNSET]
        followed = (answered["是否照計畫"] == journal.PLAN_FOLLOWED[0]).sum()

        k1, k2, k3 = st.columns(3)
        k1.metric("停損拖延", f"{len(late)} 筆", help="賣出價低於預計停損價。多賠＝(停損價－賣出價)×股數")
        k2.metric("未達目標就停利", f"{len(early)} 筆", help="獲利賣出但未到目標價。少賺＝(目標價－賣出價)×股數，不代表股價後來真的到過目標價")
        if len(late): k1.caption(f"多賠 ${late['差額'].sum():,.0f}")
        if len(early): k2.caption(f"距目標少賺 ${early['差額'].sum():,.0f}")
        k3.metric("自評照計畫", f"{followed} / {len(answered)} 次" if len(answered) else "尚無紀錄",
                  help="以賣出時填寫的「是否照計畫」計算，未填的不列入")

        no_plan = int((view["判定"] == journal.NO_PLAN).sum())
        if no_plan:
            st.caption(f"有 {no_plan} 筆沒有計畫價，無法判定；可到「補登理由與計畫」補上。")

        verdicts = st.multiselect("只看這些判定（留空顯示全部）", view["判定"].unique().tolist())
        if verdicts: view = view[view["判定"].isin(verdicts)]

        shown = view.sort_values("賣出日期", ascending=False, kind="stable").copy()
        shown["股票"] = shown["股票名稱"] + "(" + shown["股票代號"] + ")"
        shown["買進日期"], shown["賣出日期"] = shown["買進日期"].dt.date, shown["賣出日期"].dt.date
        money = st.column_config.NumberColumn(format="localized", step=1)
        price = st.column_config.NumberColumn(format="%.2f")
        st.dataframe(
            shown[["賣出日期", "股票", "判定", "差額", "損益", "是否照計畫", "進場理由", "出場原因",
                   "買進價", "停損價", "目標價", "賣出價", "股數", "買進日期", "交易帳戶", "買進備註", "賣出備註", "計畫來源"]]
            .round({"差額": 0, "損益": 0}),
            column_config={"差額": money, "損益": money, "股數": money,
                           "買進價": price, "停損價": price, "目標價": price, "賣出價": price},
            hide_index=True, width="stretch",
        )
        st.caption("一次賣出若對應多筆買進，會依先進先出拆成多列，各自與當時的計畫比對。損益已扣手續費與交易稅。")


def render_fill(df_raw, df_journal):
    """補登理由與計畫"""
    if st.session_state.get("review_msg"):
        st.success(st.session_state.pop("review_msg"))

    trades = journal.list_editable_trades(df_raw, df_journal)
    if not trades.empty and st.toggle("只列出還沒填的交易", value=True):
        trades = trades[~trades["已填"]]

    if trades.empty:
        st.info("沒有需要補登的交易。")
    else:
        by_id = {r["交易ID"]: r for r in trades.to_dict("records")}

        def label(txn_id):
            r = by_id[txn_id]
            return f"{r['交易日期']:%Y-%m-%d} {r['交易類別']} {r['股票名稱']}({r['股票代號']}) {r['股數']} 股 @ {r['單價']}｜{r.get('交易帳戶', '')}"

        txn_id = st.selectbox("選擇交易", list(by_id), format_func=label)
        txn = by_id[txn_id]
        old = journal.latest_entries(df_journal).get(txn_id, {})
        is_buy = txn["交易類別"] == "買進"

        def pick(title, options, saved):
            # 選項改名後，舊紀錄的文字仍要能顯示與保留
            choices = [journal.UNSET] + options + ([saved] if saved and saved not in options else [])
            return st.selectbox(title, choices, index=choices.index(saved) if saved else 0)

        with st.form(f"fill_{txn_id}"):
            stop = target = 0.0
            followed = ""
            if is_buy:
                reason = pick("進場理由", journal.ENTRY_REASONS, str(old.get("理由", "")))
                a, b = st.columns(2)
                stop = a.number_input("預計停損價（0 為不設定）", min_value=0.0, step=0.5, format="%.2f",
                                      value=logic._safe_float(old.get("預計停損價")))
                target = b.number_input("目標價（0 為不設定）", min_value=0.0, step=0.5, format="%.2f",
                                        value=logic._safe_float(old.get("目標價")))
            else:
                reason = pick("出場原因", journal.EXIT_REASONS, str(old.get("理由", "")))
                followed = pick("是否照計畫", journal.PLAN_FOLLOWED, str(old.get("是否照計畫", "")))
            note = st.text_area("檢討備註", value=str(old.get("檢討備註", "")))

            if st.form_submit_button("💾 儲存"):
                entry = journal.build_entry(txn_id, txn["交易類別"], journal.SOURCE_LATER, database.now_tw(),
                                            reason, stop, target, followed, note)
                errors = journal.validate_plan(logic._safe_float(txn["單價"]), stop, target) if is_buy else []
                if not old and not journal.has_content(entry):
                    errors.append("❌ 請至少填一個欄位")
                for message in errors: st.error(message)
                if not errors:
                    try:
                        database.save_journal(entry)
                    except Exception as e:
                        st.error(f"寫入失敗: {e}")
                    else:
                        st.session_state["review_msg"] = f"✅ 已儲存：{label(txn_id)}"
                        st.rerun()
