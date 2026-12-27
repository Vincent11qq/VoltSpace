# VoltSpace — 租屋用電估算與迴路安全檢查

給外宿學生與租屋族的用電工具：選好家電，估算每月用電與電費、看插座迴路離上限多遠，
並給出可以照著做的節電建議。**整套系統可一鍵在本機執行，也可部署成網站。**

| 成員 | 負責 | 放在哪裡 |
| --- | --- | --- |
| **Member C（喬元震）** | 計算核心、API、儲存、測試、部署 | `server/` |
| **Member A（郭潼）** | 介面設計（網頁版 + Flet）| `frontend/web/`、`frontend/desktop/` |
| **Member B（呂婉菲）** | 資料庫 schema、Supabase 表 | `server/db/schema.sql`、`Supabase/member-b-latest/` |

**目前狀態**（數字皆由程式產生，`python tools/check_docs_numbers.py` 會驗證）

| 項目 | 值 |
| --- | --- |
| 版本 | `0.2.0` |
| 測試 | **916 passed** |
| API | **27 條路由**（26 個 JSON 端點 + 1 個網頁介面）|
| 介面 | 網頁版（中／英切換）、Flet 版（桌面視窗、網頁、手機同 Wi-Fi）|
| 儲存 | 本機 SQLite（預設）或 Supabase（有設定就用）|
| 帳號 | 註冊／登入；訪客資料只存在自己的瀏覽器 |
| Python 比例 | **89%**（含測試與工具）、**78%**（只算產品程式碼）|

## 目錄

- [快速開始](#快速開始)
- [功能一覽](#功能一覽)
- [目錄結構](#目錄結構)
- [帳號、訪客與資料儲存](#帳號訪客與資料儲存)
- [計算與電價規則](#計算與電價規則)
- [API 一覽](#api-一覽)
- [前端](#前端)
- [測試與工具](#測試與工具)
- [部署](#部署)
- [已知限制](#已知限制)
- [疑難排解](#疑難排解)
- [文件索引](#文件索引)

---

## 快速開始

### 第一次使用（下載後）

只需要 **Python 3.10 以上**。在專案最上層（看得到 `run_app.bat` 的那一層）執行：

```
run_app.bat --setup            # Windows：建立 .venv 並安裝套件（約 1 分鐘）
./run_app.sh --setup           # macOS / Linux
```

`start.py` 會**自己尋找**這台電腦上的 Python（`.venv` → `py` → `python` → `python3`
→ 常見安裝路徑），**沒有寫死的路徑**，複製到任何電腦都能用。

### 之後每次

```
run_app.bat            # Windows：雙擊即可，會開瀏覽器到 http://127.0.0.1:8000/
./run_app.sh           # macOS / Linux
```

| 指令 | 作用 |
| --- | --- |
| `run_app.bat` | 啟動並開瀏覽器（網頁版 + API）|
| `run_app.bat --setup` | 建立 `.venv` 並安裝套件 |
| `run_app.bat --check` | 只檢查環境與資料檔，不啟動 |
| `run_app.bat --port 8080` | 換連接埠 |
| `run_app.bat --host 0.0.0.0` | 讓同一 Wi-Fi 的其他裝置連得到 |
| `run_app.bat --flet` | 同時開 Flet 桌面視窗（需 `requirements-desktop.txt`）|
| `run_app.bat --flet-web` | 把 Flet 介面開成網頁（預設埠 8550，手機會印出區網網址）|
| `run_app.bat --reload` | 開發用：改程式自動重載 |

### 第一次打開會看到什麼

| 介面 | 沒登入時 | 登入方式 |
| --- | --- | --- |
| **網頁版** <http://127.0.0.1:8000/> | 可直接試用；家電存在**這個瀏覽器**（localStorage）| 右上角「登入」|
| **Flet** | Home 畫面、家電空白 | 右上角 **Profile** → 登入／註冊 |

- 登入後家電跟著**帳號**走（每個帳號有自己的 `household_id`）。
- 訪客資料只存在**這台瀏覽器**，不會跟其他訪客混在一起；換瀏覽器／清除資料就沒了。
- 本機預設用 SQLite（`server/.data/voltspace.db`），**帳號也存同一個檔**，完全不用雲端。

### 用手機看（同一個 Wi-Fi，不用裝 App）

```powershell
run_app.bat --flet-web
```

畫面會印出本機網址與區網網址（例如 `http://192.168.x.x:8550/`），手機用瀏覽器打開即可。
Python 還是在電腦上跑，App 呼叫後端仍走 `127.0.0.1:8000`；只需要開放 **8550**，
Windows 防火牆第一次會問（選「允許私人網路」）。

> 只是要「手機看得到」也可以開已部署的網站（見 [部署](#部署)）；`--flet-web` 是為了展示
> Flet 的設計。

---

## 功能一覽

| 功能 | 說明 |
| --- | --- |
| **用電量** | 家電瓦數 × 每日時數 × 每月天數（數量）|
| **電費** | 依級距／時間電價／單一費率方案計算；夏月／非夏月判斷；支援兩期帳單 |
| **負載檢查** | 「同時使用」的家電電流加總 vs 迴路容量（`WITHIN MARGIN` / `NEAR LIMIT` / `OVER LIMIT`，**不宣稱安全**）|
| **多迴路** | 新增／編輯／刪除電路（名稱、安培、電壓）並把家電分配到各電路；每條電路各自檢查，全屋總瓦數可和選用的總開關比較；舊家電會依電壓自動歸到預設電路；Flet 版 Home 可切換要看的電路（Auto／各電路／總開關） |
| **節電建議** | 10 條規則式建議（中英雙語，附預估節省金額）|
| **產品建議** | 依家電分類從 Supabase `products` 表找更省電的機型 |
| **情境模擬** | 改時數／換機種，比較前後差異；**不改動已儲存的資料** |
| **例外日** | 某幾天用得比較多：`例外日（日期＋時數）` 與 `本月額外時數` |
| **帳號** | 註冊／登入、密碼雜湊、簽章 token；每個帳號一戶家電 |
| **訪客模式** | 未登入可用，資料只存在自己的瀏覽器 |
| **雙語** | 網頁版右上角切換中／英，所有文字由後端提供 |

---

## 目錄結構

```
VoltSpace/
├── run_app.bat / run_app.sh     一鍵啟動（挑 Python、起伺服器、開瀏覽器）
├── Dockerfile · render.yaml · .env.example
├── README.md
├── server/                      ← 伺服器：API、計算、儲存、測試
│   ├── app/
│   │   ├── main.py              27 條路由
│   │   ├── accounts.py          帳號、密碼雜湊、token
│   │   ├── storage.py           依環境變數挑 SQLite / Supabase
│   │   ├── store.py             SQLite 儲存（含 household 隔離）
│   │   ├── store_supabase.py    Supabase（PostgREST）儲存
│   │   ├── data/                tariffs.json、appliances.json
│   │   ├── calculators/         用電量、電費、負載
│   │   └── services/            建議、模擬
│   ├── db/schema.sql            Supabase schema（含 circuits 表）
│   ├── db/add-circuits.sql      既有 Supabase 專案加電路（一次性）
│   ├── tests/                   42 個檔案（41 個測試檔＋conftest.py）、916 個測試
│   ├── tools/                   檢查與匯出工具
│   ├── docs/                    integration.md、supabase.md、openapi.json、examples/
│   └── start.py                 啟動器
├── frontend/
│   ├── web/                     網頁版（HTML/CSS/JS）
│   └── desktop/app.py           Flet 版
├── docs/                        deploy.md、server-status.md
└── Supabase/member-b-latest/    帳號、例外日、電路、建議、產品等 SQL
```

---

## 帳號、訪客與資料儲存

### 帳號

- 端點：`POST /auth/register`、`POST /auth/login`、`GET /auth/me`。
- 密碼以 **PBKDF2-HMAC-SHA256**（每帳號 salt、21 萬次迭代）儲存，絕不明文回傳。
- 登入後拿到 **HMAC-SHA256 簽章 token**（30 天）；金鑰可用 `VOLTSPACE_SECRET_KEY` 指定，
  沒設定會自動產生並存在資料目錄。
- 每個帳號有自己的 `household_id`；家電存取的查詢都帶 household 條件，看不到別人的資料。
- 帳號表：有設 Supabase 就存 Supabase `accounts` 表，否則存本機 SQLite。
  **程式變數不會留存 token**（Flet 多訪客共用一個 process）。

### 訪客模式

- **網頁版**：未登入時讀寫瀏覽器 `localStorage`（`voltspace.guest.v1`），不呼叫
  `/household/appliances`；計算仍走後端（把家電清單一起送給 `/household/dashboard`）。
- **Flet**：未登入時家電存在 Flet 的 `SharedPreferences`（web = 瀏覽器 localStorage），
  登入 token 也按瀏覽器分開記住（`voltspace.token.v1`）。
- 換裝置／換瀏覽器／清資料就看不到；同一台電腦不同人會共用同一份訪客資料。

### 儲存位置

| 方式 | 設定 |
| --- | --- |
| 本機 SQLite（預設）| `VOLTSPACE_STORAGE=local` 或沒有 Supabase 設定；檔案在 `server/.data/voltspace.db` |
| Supabase | `VOLTSPACE_STORAGE=supabase`（或 `auto`）＋ `VOLTSPACE_SUPABASE_URL`、`VOLTSPACE_SUPABASE_SERVICE_KEY` |
| 其他 | `VOLTSPACE_SUPABASE_TABLE`（預設 `appliances`）、`VOLTSPACE_DATA_DIR`、`VOLTSPACE_DB` |

**Supabase 初次建置（依序在 SQL Editor 執行）**

1. `server/db/schema.sql`
2. `Supabase/member-b-latest/accounts.sql`（帳號表）
3. `Supabase/member-b-latest/add-exception-days.sql`（`extra_hours`、`overrides` 欄位）
4. `Supabase/member-b-latest/add-circuits.sql`（`circuits` 表、`appliances.circuit_id`；既有專案必跑）
5. `Supabase/member-b-latest/recommendations.sql`（產品建議紀錄）
6. `Supabase/member-b-latest/products.sql`（產品型錄；`seed-products.sql` 為選用示範資料）

設定完成後開 `/health`，`"storage"` 應為 `supabase`；若顯示 `local-sqlite` 代表退回本機了。

---

## 計算與電價規則

### 台電住宅累進電價（`tw_residential_tiered`）

目前採用 **2025-10-01 生效**的費率（2026 適用）；舊費率（2024-04-01 ～ 2025-09-30）
記錄在 `tariffs.json` 的 `notes` 方便對照。

| 每月用電度數分段 | 夏月（6/1–9/30）| 非夏月 |
| --- | --- | --- |
| 120 度以下 | 1.78 元/度 | 1.78 元/度 |
| 121–330 度 | 2.55 | 2.26 |
| 331–500 度 | 3.80 | 3.13 |
| 501–700 度 | 5.14 | 4.24 |
| 701–1000 度 | 6.44 | 5.27 |
| 1001 度以上 | 8.86 | 7.03 |

**累進計算範例（同時是測試案例）**：7 月用電 700 度

```
1.78×120 + 2.55×210 + 3.80×170 + 5.14×200 = 2,423.10 元
```

（與台電公布範例 2,423 元相符；測試斷言 `2423.1`。）

其他方案：

| `plan_id` | 類型 | 說明 |
| --- | --- | --- |
| `tw_residential_tou` | 時間電價（二段式）| 尖峰／離峰估算，需 `peak_share` |
| `flat_rate_resell_reference` | 單一費率 | 租屋房東轉售價 5.5 元/度（區間 5.0–6.5）|

### 例外日與額外時數

原本只能表達「每天 N 小時 × 每月 D 天」；現在多了兩個選填欄位：

```json
{
  "name": "冷氣機",
  "power_watts": 900,
  "hours_per_day": 6,
  "days_per_month": 30,
  "extra_hours": 20,
  "overrides": [
    {"date": "2026-12-05", "hours": 12}
  ]
}
```

```
monthly_hours = hours_per_day × (days_per_month − 例外天數)
              + Σ 例外日時數
              + extra_hours
```

- 例外日以日期為單位；同一天重複時以最後一筆為準。
- 月份過濾：`/household/dashboard` 與 `/calculate/cost` 帶 `month` 時只計入該月的例外日。
- 天數工具：`days_in_month(month, year)`（2026-02 = 28、2024-02 = 29、12 月 = 31）。
- Flet 的編輯表單有「Days that broke the habit」與「Extra hours this month」；
  網頁版目前只會保留已存的例外日、尚無輸入介面。

### 驗證數字（由範例產生）

| 情境 | 數字 |
| --- | --- |
| 夏月 **381.6 度**（範例 `cost_summer_tiered.json`，`tw_residential_tiered`）| 總額 **945.18** 元、有效費率 **2.4769** 元/度 |
| 夏月 500 度（對照用）| 120×1.78 + 210×2.55 + 170×3.80 = **1,395.10** 元 |
| 學生房間建議（同一組家電）| 每度 2.4769 元；每月可省 **116.1** 度 / **287.56** 元；每年 **3450.72** 元 |
| 模擬：冷氣時數減少 | 945.18 → **674.13** 元，省 **271.05** 元 |

### 重要假設與限制

- 用電量以「功率 × 時數 × 天數」估算，**未考慮變頻、待機與實際負載率**；
  壓縮機家電實際耗電通常低於額定功率全時運轉的估算。
- 電費**不含**公共電費、基本費、分攤與節電折扣。
- 負載估算只算運轉電流，且**不保證電路安全**，介面也只給中性用語。
- 級距以「每期」為單位；`billing_period=bi_monthly` 會放大級距上限。

---

## API 一覽

互動文件：<http://127.0.0.1:8000/docs>（OpenAPI 3.1，額外提供 `/redoc`）。

| 方法 | 路徑 | 說明 |
| --- | --- | --- |
| POST | `/calculate/consumption` | 用電量（每日、每月、每台明細）|
| POST | `/calculate/cost` | 電費（級距計算、有效費率、每級明細）|
| POST | `/calculate/load` | 電流與負載估算（不宣稱安全）|
| POST | `/calculate/loads` | 多電路負載：每條電路各自檢查＋全屋總瓦數（可選總開關）|
| POST | `/recommendations` | 規則式節電建議（中英雙語）|
| POST | `/simulate` | 情境模擬（不改儲存資料）|
| POST | `/auth/register` | 註冊（email + 密碼）→ token、household_id |
| POST | `/auth/login` | 登入 → token |
| GET | `/auth/me` | 目前 token 的帳號（未登入 401）|
| GET | `/household/appliances` | 已儲存家電清單 |
| POST | `/household/appliances` | 新增一台 |
| PUT | `/household/appliances/{id}` | 修改（部分欄位）|
| DELETE | `/household/appliances/{id}` | 刪除 |
| PUT | `/household/appliances` | 整批覆蓋 |
| POST | `/household/dashboard` | 一次取得用電量、電費、負載、建議 |
| GET | `/household/circuits` | 這戶的電路（第一次會自動建立預設電路）|
| POST | `/household/circuits` | 新增電路（名稱、安培、電壓；可設為總開關）|
| PUT | `/household/circuits/{id}` | 修改電路（有家電時不可改電壓或改為總開關）|
| DELETE | `/household/circuits/{id}` | 刪除電路（有家電時拒絕）|
| POST | `/product-recommendations` | 依用電量推薦產品；回應含 `rate_per_kwh`、`saved` |
| GET | `/household/product-recommendations` | 讀回已存進 `recommendations` 表的建議 |
| GET | `/appliances/presets` | 家電庫（12 種）、迴路、預設值 |
| GET | `/tariffs` | 電價方案（3 種）|
| GET | `/appliances` | 參考家電規格 |
| GET | `/health` | 健康檢查（含 `storage` 模式）|
| GET | `/api` | 服務說明 |
| GET | `/` | 網頁介面 |

```bash
curl -s http://127.0.0.1:8000/calculate/cost \
  -H "Content-Type: application/json" \
  -d '{"consumption_kwh": 500, "month": 7}'
```

所有錯誤都是同一個格式：`{error, code, message, field, details}`；
`code` 為 `validation_error`、`invalid_value`、`appliance_not_found`、`storage_error`、
`invalid_email`、`invalid_password`、`email_taken`、`invalid_credentials`、`not_authenticated`。

---

## 前端

### 網頁版（`frontend/web/`）

- 原生 HTML/CSS/JS，**沒有建置流程**；由 FastAPI 在同源提供（`/` 與 `/app/*`）。
- 所有數字來自 API；前端不含公式與電費費率（有測試掃描）。
- 右上角切換中／英（`localStorage` 記住 `voltspace.lang`）。
- 靜態資源網址帶 `?v=<修改時間>`、HTML 送 `no-cache`，改檔後不會看到舊畫面。
- 未登入時家電存瀏覽器（`voltspace.guest.v1`）、登入後跟帳號。
- 電壓規則：家電的 Voltage 必須等於所選迴路的電壓才能加入；有不同電壓的家電時不能切換迴路；
  選擇記在 `voltspace.circuit.v1`（迴路選單的選項值用 `amps:voltage`，110V/15A 與 220V/15A 不再撞在一起）。

### Flet 版（`frontend/desktop/app.py`）

- 螢幕：Home、Safety Logs、My appliances、Add/Edit、Cost Estimation、Suggestion、
  App guide、Settings、Log in/Register。
- 每個數字來自 API；只有圖示與「同時使用」開關是介面偏好。
- 電壓：每台家電帶自己的 Voltage 到後端；與 Settings 的迴路電壓不同時顯示提示且不能加入，
  也不能在還有不同電壓家電時切換迴路電壓；breaker／voltage 記在瀏覽器（SharedPreferences）。
- **Profile 按鈕**：未登入 → 登入頁；已登入 → Settings（有 Log out）。
- 例外日編輯、Quick fill、返回箭頭、所有可點元素的水波回饋。
- 版面依視窗大小縮放（設計框 414×896，手機 390×700 會縮到視窗大小；旋轉會重繪）。
- 對慢速／受限平台：
  - 啟動先 `warm_up()` 等 `/health`（`VOLTSPACE_WAIT`，預設 20 秒）；
  - `presets`／`tariffs` 快取 1 小時（請求數 6 → 3）；
  - 429 / 5xx 重試 3 次、退避並尊重 `Retry-After`。
- 平台變數：`VOLTSPACE_API`（後端網址）、`VOLTSPACE_FLET_WEB=1`、`VOLTSPACE_FLET_HOST`、
  `VOLTSPACE_FLET_PORT`（或平台的 `PORT`）。

---

## 測試與工具

```bash
cd server
python -m pytest                      # 916 passed
python tools/check_web_ui.py          # 網頁版靜態檢查
python tools/check_web_i18n.py        # 中英字串一致
python tools/check_docs_numbers.py    # 文件數字對得上程式
python tools/check_desktop.py         # Flet 畫面渲染檢查（需後端在跑）
python tools/lint_unused.py           # 未使用 import
```

- 測試分層：純計算（公式與邊界值）、API 與儲存（SQLite／MockTransport 模擬 Supabase）、
  前端靜態檢查、部署/結構、文件一致性。
- `check_docs_numbers.py --fix` 會同步文件裡的測試數與 Python 比例。
- 工具另有 `export_openapi.py`、`export_examples.py`、`smoke_api.py`、`benchmark.py`、
  `import_tariff.py`、`supabase_doctor.py`、`fetch_wheels.py`／`install_wheels.py`（離線安裝）。
- 對抗式審查紀錄：`server/docs/code-review-audit.md`。

---

## 部署

| 方式 | 說明 |
| --- | --- |
| **Render** | `render.yaml`：`voltspace`（API + 網頁，`rootDir: server`）＋ `voltspace-flet`（Flet 網頁，`python frontend/desktop/app.py`，`VOLTSPACE_API` 指向 API）|
| **Docker** | `Dockerfile`：`COPY server/`、`COPY frontend/`，監聽 `PORT`（預設 7860）|
| **Cloudflare Tunnel** | 展示用：`cloudflared tunnel --url http://127.0.0.1:8000` |
| **Hugging Face Spaces** | Docker 即可（監聽 7860）；Flet 與 API 可同放一個 container |

環境變數（範例見 `.env.example`）：

| 變數 | 用途 |
| --- | --- |
| `VOLTSPACE_STORAGE` | `auto`（預設）／`supabase`／`local` |
| `VOLTSPACE_SUPABASE_URL`、`VOLTSPACE_SUPABASE_SERVICE_KEY` | Supabase 連線 |
| `VOLTSPACE_SECRET_KEY` | 簽章 token 的固定金鑰（沒設會自動產生）|
| `VOLTSPACE_HOUSEHOLD_ID` | 舊版單戶模式用；帳號模式不需要 |
| `VOLTSPACE_API` | Flet 用戶端要打的後端網址 |
| `VOLTSPACE_WAIT` | Flet 啟動等 `/health` 的秒數（預設 20）|

詳細步驟與安全提醒見 [`docs/deploy.md`](docs/deploy.md)。

> 免費方案注意：Render 免費實例 15 分鐘無活動就休眠（冷啟動約 30–50 秒），
> 而且每月免費時數有限（多個服務 24/7 會超額）；HF Spaces 閒置 48 小時才休眠。

---

## 已知限制

- **沒有 email 驗證與忘記密碼**；帳號刪除需手動到資料庫刪。
- `/household/*` 的匿名存取仍會落在共享的 `local` 戶（介面已不使用，但 API 仍開放給舊資料）。
- `CORS` 為 `allow_origins=["*"]`，正式對外建議限制成自己的網域並加登入限流。
- 產品型錄的 `seed-products.sql` 是示範資料（正式型錄為後續工作）。
- `saved: 0`：`recommendations` 表有外鍵（households/products），資料不齊時寫不進去，
  寫入為 best-effort，不影響建議本身。
- 24 小時負載圖尚未完成（`Coming soon`）。
- 負載估算**不保證電路安全**。

---

## 疑難排解

| 問題 | 解法 |
| --- | --- |
| `pip install` 編 `pydantic-core` 失敗 | 用 `tools/fetch_wheels.py` + `install_wheels.py` 離線安裝 wheel（見舊紀錄／工具說明）|
| `python -m venv` 失敗（沒有 ensurepip）| 用專案內附的 wheel 解壓到 `.pylibs`，`start.py` 會自動加進路徑 |
| 網頁顯示 `HTTP 429` | 是平台限流不是後端（後端只回上面列出的錯誤碼）；重試即可，或確認部署到最新版 |
| 文件數字對不上測試 | `python tools/check_docs_numbers.py --fix` |
| Flet 畫面是舊的 | 關掉分頁重開（Flutter 客戶端會被快取）|
| 部署後 `/health` 顯示 `local-sqlite` | Supabase URL/KEY 沒設好或連不上；檢查 Render 環境變數與 Supabase 專案狀態 |
| 例外日存不進去（`extra_hours` 欄位錯誤）| 在 Supabase 跑 `add-exception-days.sql` 並 `notify pgrst, 'reload schema'` |
| 電路存不進去（`circuits` 表不存在或 `circuit_id` 欄位錯誤）| 在 Supabase 跑 `add-circuits.sql`；重新整理一次頁面，後端會自動建立預設電路 |

---

## 文件索引

| 文件 | 內容 |
| --- | --- |
| [`docs/deploy.md`](docs/deploy.md) | 部署（Render／Docker／Tunnel）與安全提醒 |
| [`docs/server-status.md`](docs/server-status.md) | 伺服器完成度、測試與限制的總整理 |
| [`server/docs/integration.md`](server/docs/integration.md) | 三位成員的成果如何整合 |
| [`server/docs/supabase.md`](server/docs/supabase.md) | Supabase 設定、schema 對齊、錯誤排查 |
| [`server/docs/openapi.json`](server/docs/openapi.json) | 產生的 OpenAPI 3.1 規格 |
| [`server/docs/examples/`](server/docs/examples/) | 13 個真實請求／回應範例 |
| [`server/docs/code-review-audit.md`](server/docs/code-review-audit.md) | 對抗式程式碼審查紀錄 |
