# ==============================================================================
# 檔案名稱: journal.py
#
# 【檢討邏輯層】買賣理由與計畫價的欄位定義、買賣配對、計畫與實際成交比對。
# 只做運算，不連線 Google Sheets，也不依賴 Streamlit。
# ==============================================================================

import pandas as pd

import logic

# --- 下拉選單選項：可直接在這裡增刪或改名，舊紀錄會保留當時存下的文字 ---
UNSET = "（未填）"
ENTRY_REASONS = ["基本部位", "技術突破", "拉回支撐", "基本面／財報", "籌碼面", "題材／消息", "存股／配息", "加碼攤平", "其他"]
EXIT_REASONS = ["到價停損", "到價停利", "移動停利", "看法改變", "換股", "資金調度", "臨時起意", "其他"]
PLAN_FOLLOWED = ["照計畫", "部分照計畫", "沒照計畫"]

# --- 「交易檢討」工作表欄位；一筆交易可有多列，以最後一列為準 ---
JOURNAL_COLUMNS = ["交易ID", "紀錄時間", "來源", "交易類別", "理由", "預計停損價", "目標價", "是否照計畫", "檢討備註"]
SOURCE_LIVE = "交易當下"
SOURCE_LATER = "事後補登"

# --- 判定結果 ---
STOP_LATE = "停損拖延"
STOP_OK = "照價停損"
STOP_EARLY = "未到停損價就賣"
TARGET_OK = "達標停利"
TARGET_EARLY = "未達目標就停利"
WIN_NO_TARGET = "獲利出場（未設目標價）"
LOSS_NO_STOP = "虧損出場（未設停損價）"
NO_PLAN = "沒有計畫價"
NO_BUY = "找不到買進紀錄"

LEG_COLUMNS = ["賣出交易ID", "買進交易ID", "交易帳戶", "股票代號", "股票名稱", "買進日期", "賣出日期",
               "股數", "買進價", "賣出價", "損益", "買進備註", "賣出備註"]


def _text(value):
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    return str(value).strip()


def validate_plan(price, stop_price, target_price):
    """檢查買進計畫價是否合理；0 代表不設定。回傳錯誤訊息清單。"""
    errors = []
    if stop_price and price and stop_price >= price:
        errors.append("❌ 「預計停損價」應低於買進單價")
    if target_price and price and target_price <= price:
        errors.append("❌ 「目標價」應高於買進單價")
    return errors


def build_entry(txn_id, action, source, recorded_at, reason="", stop_price=0, target_price=0, followed="", note=""):
    """組成一筆檢討紀錄；買進與賣出只保留各自適用的欄位。"""
    clean = lambda v: "" if v == UNSET else _text(v)
    is_buy = action == "買進"
    return {
        "交易ID": txn_id, "紀錄時間": recorded_at, "來源": source, "交易類別": action, "理由": clean(reason),
        "預計停損價": stop_price if is_buy and stop_price else "",
        "目標價": target_price if is_buy and target_price else "",
        "是否照計畫": "" if is_buy else clean(followed),
        "檢討備註": _text(note),
    }


def has_content(entry):
    return any(entry[c] != "" for c in ["理由", "預計停損價", "目標價", "是否照計畫", "檢討備註"])


def latest_entries(df_journal):
    """{交易ID: 最後一筆檢討紀錄}"""
    if df_journal is None or df_journal.empty or "交易ID" not in df_journal.columns:
        return {}
    return {_text(r["交易ID"]): r for r in df_journal.to_dict("records") if _text(r["交易ID"])}


def match_trades(df):
    """把每筆賣出拆成對應的買進批次，每批一列。配對規則與已實現損益共用 logic.run_fifo。"""
    if df is None or df.empty:
        return pd.DataFrame(columns=LEG_COLUMNS)
    df = df.rename(columns=lambda c: str(c).strip())
    notes = {_text(r.get("交易ID")): _text(r.get("備註")) for r in df.to_dict("records")}
    notes.pop("", None)

    legs = []
    for sale in logic.run_fifo(df)["sales"]:
        if sale["qty"] <= 0:
            continue
        unit_net = sale["net_proceeds"] / sale["qty"]
        common = {"賣出交易ID": sale["txn_id"], "交易帳戶": sale["account"], "股票代號": sale["stock_id"],
                  "股票名稱": sale["name"], "賣出日期": sale["date"], "賣出價": sale["price"],
                  "賣出備註": notes.get(sale["txn_id"], "")}
        for lot in sale["matches"]:
            legs.append({**common, "買進交易ID": lot["txn_id"], "買進日期": lot["date"], "股數": lot["qty"],
                         "買進價": 0 if lot["action"] == "股票股利" else lot["price"],
                         "損益": lot["qty"] * (unit_net - lot["unit_cost"]),
                         "買進備註": notes.get(lot["txn_id"], "")})
        if sale["unmatched_qty"]:
            # 沒有成本可算，損益留空，與獲利分析頁不計入的做法一致
            legs.append({**common, "買進交易ID": "", "買進日期": pd.NaT, "股數": sale["unmatched_qty"],
                         "買進價": None, "損益": None, "買進備註": ""})
    return pd.DataFrame(legs, columns=LEG_COLUMNS)


def judge(buy_price, sell_price, stop_price, target_price, qty, tolerance=0.01):
    """
    比對計畫價與賣出價，回傳 (判定, 差額)。
    差額：停損拖延為多賠的金額；未達目標就停利為距離目標價少賺的金額；其餘為 0。
    tolerance：與計畫價相差在此比例內視為照計畫成交。
    """
    if buy_price is None or pd.isna(buy_price):
        return NO_BUY, 0
    if not stop_price and not target_price:
        return NO_PLAN, 0
    if stop_price and sell_price < stop_price * (1 - tolerance):
        return STOP_LATE, (stop_price - sell_price) * qty
    if stop_price and sell_price <= stop_price * (1 + tolerance):
        return STOP_OK, 0
    if target_price and sell_price >= target_price * (1 - tolerance):
        return TARGET_OK, 0
    if sell_price > buy_price:
        return (TARGET_EARLY, (target_price - sell_price) * qty) if target_price else (WIN_NO_TARGET, 0)
    return (STOP_EARLY, 0) if stop_price else (LOSS_NO_STOP, 0)


def build_review(df_txn, df_journal, tolerance=0.01):
    """檢討明細：每列是一組「買進批次 → 賣出」，附上理由、計畫價與判定。"""
    legs = match_trades(df_txn)
    entries = latest_entries(df_journal)
    rows = []
    for leg in legs.to_dict("records"):
        buy = entries.get(leg["買進交易ID"], {})
        sell = entries.get(leg["賣出交易ID"], {})
        stop, target = logic._safe_float(buy.get("預計停損價")), logic._safe_float(buy.get("目標價"))
        verdict, gap = judge(leg["買進價"], leg["賣出價"], stop, target, leg["股數"], tolerance)
        note = lambda first, entry: "；".join(t for t in [first, _text(entry.get("檢討備註"))] if t)
        rows.append({
            **leg,
            "進場理由": _text(buy.get("理由")) or UNSET,
            "停損價": stop or None, "目標價": target or None,
            "計畫來源": _text(buy.get("來源")),
            "出場原因": _text(sell.get("理由")) or UNSET,
            "是否照計畫": _text(sell.get("是否照計畫")) or UNSET,
            "判定": verdict, "差額": gap,
            "買進備註": note(leg["買進備註"], buy), "賣出備註": note(leg["賣出備註"], sell),
        })
    columns = LEG_COLUMNS + ["進場理由", "停損價", "目標價", "計畫來源", "出場原因", "是否照計畫", "判定", "差額"]
    return pd.DataFrame(rows, columns=columns)


def list_editable_trades(df_txn, df_journal):
    """可補登的買賣交易（新到舊）。沒有交易ID或ID重複的列無法對應，因此排除。"""
    if df_txn is None or df_txn.empty:
        return pd.DataFrame()
    df = df_txn.copy()
    df.columns = df.columns.str.strip()
    if "交易ID" not in df.columns:
        return pd.DataFrame()
    df["交易ID"] = df["交易ID"].map(_text)
    df = df[(df["交易ID"] != "") & ~df["交易ID"].duplicated(keep=False) & df["交易類別"].isin(["買進", "賣出"])].copy()
    df["交易日期"] = pd.to_datetime(df["交易日期"])
    df["已填"] = df["交易ID"].isin(latest_entries(df_journal))
    return df.sort_values("交易日期", ascending=False, kind="stable")
