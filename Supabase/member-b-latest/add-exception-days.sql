-- VoltSpace — 既有 Supabase 專案要加的兩個欄位（例外日 + 額外時數）
--
-- 為什麼需要：原本的家電只有「每天幾小時 × 每月幾天」的均勻假設，無法表達
-- 「這個月有三天冷氣開了一整天」。新版多了：
--   extra_hours  這個月多開的時數（快速輸入，沒有指定日期）
--   overrides    [{"date":"2026-12-05","hours":12}, ...] 某一天實際使用的時數
--
-- 用法：Supabase → SQL Editor → 貼上執行。可重複執行（if not exists）。
-- 執行後重啟服務即可，舊資料會自動落在 0 與空陣列。

alter table public.appliances
    add column if not exists extra_hours double precision not null default 0;

alter table public.appliances
    add column if not exists overrides jsonb not null default '[]'::jsonb;

-- 檢查：兩個欄位都應該出現
select column_name, data_type, column_default
from information_schema.columns
where table_schema = 'public' and table_name = 'appliances'
  and column_name in ('extra_hours', 'overrides')
order by column_name;
