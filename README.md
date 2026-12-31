# stock-app-mvp
stock-app-mvp/
├── app.py             # 【表現層】只負責 UI：按鈕、表格、側邊欄
├── logic.py           # 【邏輯層】純數學運算：FIFO 算法、手續費計算
├── database.py        # 【資料層】負責跟 Google Sheets 溝通
├── requirements.txt   # 套件清單 (維持不變)
└── .streamlit/        # (本地開發用，Cloud 上是用 Secrets 設定)


## 每日資產快照

`.github/workflows/daily-snapshot.yml` 在週一至週五 14:47（台灣時間）執行 `snapshot.py`，把總資產、現金、股票市值寫入「資產歷史紀錄」工作表；17:17 與 20:37 為備援。GitHub 的排程可能延遲。

- 日期以最近一個交易日為準，該日已有紀錄（含手動記錄）就不寫入，因此休市日不會多出紀錄。
- 任何一檔持股抓不到股價時不寫入。
- 執行紀錄是公開的，只會顯示日期與結果，不顯示金額、股票或帳戶。

設定（只需一次）：

1. 在 [Streamlit Cloud](https://share.streamlit.io) 開啟此 App 的 Settings → Secrets，複製全部內容。
2. 在 GitHub 儲存庫開啟 Settings → Secrets and variables → Actions → New repository secret，名稱填 `STREAMLIT_SECRETS`，內容貼上後儲存。
3. 程式合併到 `main` 後，到 Actions → 每日資產快照 → Run workflow 執行一次，確認結果為成功。
