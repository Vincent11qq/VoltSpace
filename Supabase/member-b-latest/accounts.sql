-- VoltSpace — 帳號表（註冊 / 登入）
--
-- 帳號存在 Supabase 時，Render 重新部署或休眠後才不會消失。
-- 後端以 service key 讀寫這張表（見 server/app/accounts.py）；RLS 開啟但「不建任何
-- 公開政策」—— 一般用戶端無法直接讀取，密碼雜湊不會外流。
--
-- 欄位說明
--   email          一律小寫（後端驗證時會轉小寫）
--   password_salt  / password_hash   PBKDF2-HMAC-SHA256（21 萬次）
--   household_id   這個帳號擁有的「戶」；家電表的 household_id 對應到這個值
--
-- 用法：Supabase → SQL Editor → 貼上執行。可重複執行。

create table if not exists public.accounts (
    id            bigint generated always as identity primary key,
    email         text not null unique,
    name          text not null default '',
    password_salt text not null,
    password_hash text not null,
    household_id  uuid not null unique,
    created_at    timestamptz not null default now()
);

alter table public.accounts enable row level security;

-- 不建立任何 policy：只有 service key（後端）能存取。
revoke all on public.accounts from anon, authenticated;

-- 檢查：表存在且欄位齊全
select column_name, data_type
from information_schema.columns
where table_schema = 'public' and table_name = 'accounts'
order by ordinal_position;
