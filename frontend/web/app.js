/* VoltSpace UI logic.
 *
 * Design rule: this file contains NO physics and NO tariffs. Every number shown comes
 * from the backend:
 *   GET  /appliances/presets   -> appliance library, circuit ceilings, reference rate
 *   GET  /household/appliances -> the saved household
 *   POST /household/dashboard  -> consumption + bill + load + recommendations
 *   PUT  /household/appliances -> save all
 * The original Flet prototype did the arithmetic in the client (a fixed circuit ceiling,
 * a guessed per-kWh rate and a bare watts/volts division). That is what this replaces:
 * the ceiling comes from the chosen circuit preset and the rate from the tariff table.
 */

const API = ""; // same origin
const state = {
  presets: [],
  circuits: [],
  plans: [],
  items: [],        // working list (unsaved edits included)
  savedIds: new Set(),
  limitAmps: 15,
  // The selected circuit is where new appliances go (and the one the big readout shows).
  // Every appliance also carries its own `circuit_id`, so each circuit is checked on its
  // own and the whole house is summed separately.
  circuitId: null,
  circuitVoltage: 110,
  circuitLabel: null,
  circuitLoads: [],
  wholeHouse: null,
  circuitEditingId: null,
  margin: 0.8,
  planId: null,
  month: null,
  busy: false,
  lastSummary: null,
};

const $ = (id) => document.getElementById(id);
const el = (tag, cls, text) => {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text !== undefined && text !== null) node.textContent = text;
  return node;
};
const fmt = (value, digits = 1) =>
  value === null || value === undefined ? "—" : Number(value).toFixed(digits);

/* ------------------------------------------------------------------ language */
/*
 * Two languages, chosen on the client and remembered in localStorage.
 *
 * Static markup carries data-i18n / data-i18n-ph / data-i18n-title attributes; dynamic
 * text calls t(). Anything the backend supplies in both languages (appliance names,
 * circuit labels, plan names, recommendations, warnings, disclaimers) is read through
 * pick(), which never returns an empty string.
 */

const LANG_KEY = "voltspace.lang";

const I18N = {
  zh: {
    "brand.tagline": "租屋用電估算與迴路安全檢查",
    "label.plan": "電價方案",
    "label.month": "月份",
    "conn.checking": "連線中…",
    "conn.ok": "後端 v{v}",
    "conn.bad": "後端未連線",
    "conn.title": "後端連線狀態",
    "toast.noBackend": "連不到後端，請確認伺服器是否啟動",
    "drawer.title": "家電庫",
    "drawer.hint": "點選即可加入，數字來自後端參考資料。",
    "drawer.custom": "＋ 自訂家電",
    "form.name": "名稱（例如 除濕機）",
    "form.watts": "功率 150 或 150W 都可",
    "form.volts": "電壓 110 或 110V 都可",
    "form.hours": "每日小時（例 6）",
    "form.days": "每月天數",
    "form.qty": "數量",
    "form.hint": "只要填數字，單位（W／V／小時）可以省略。",
    "form.add": "加入",
    "form.cancel": "取消",
    "centre.title": "主要迴路插座",
    "outlet.plugged": "已接上的電器",
    "outlet.empty": "點選左側家電或使用「自訂家電」加入",
    "circuit.label": "電路（家電加入這個電路）",
    "circuit.margin": "安全裕度",
    "circuit.add": "＋ 新增電路",
    "circuit.edit": "編輯",
    "circuit.delete": "刪除",
    "circuit.name": "電路名稱（例：房間插座）",
    "circuit.amps": "安培（例 15）",
    "circuit.volts": "電壓（110 或 220）",
    "circuit.isMain": "全戶總開關（不分配家電，只用來比對全屋總瓦數）",
    "circuit.hint": "每條電路各自檢查負載；全屋總瓦數可以和總開關比較。",
    "circuit.save": "新增電路",
    "circuit.update": "儲存電路",
    "circuit.saved": "已新增電路",
    "circuit.updated": "已更新電路",
    "circuit.deleted": "已刪除電路",
    "circuit.noData": "尚未計算",
    "wholeHouse.withMain": "全屋總瓦數 {w} W；總開關 {main} W（{pct}%，{verdict}）",
    "wholeHouse.total": "全屋總瓦數 {w} W（{n} 條電路）",
    "err.noCircuit": "請先新增一條電路。",
    "err.circuitName": "請輸入電路名稱。",
    "err.circuitAmps": "安培必須是 0 到 1000 的數字。",
    "err.circuitVolts": "電壓必須是 1 到 1000 的數字。",
    "err.circuitMainInUse": "還有家電在這條電路上，不能改成總開關。",
    "err.circuitVoltageInUse": "還有家電在這條電路上，不能改電壓。",
    "err.circuitHasAppliances": "還有家電在這條電路上，不能刪除。",
    "margin.80": "80%（建議）",
    "margin.70": "70%（保守）",
    "margin.100": "100%（只看是否超限）",
    "actions.save": "儲存我的家電",
    "actions.reload": "重新載入已存清單",
    "actions.clear": "全部清除",
    "results.title": "本月估算",
    "stat.kwh": "每月用電",
    "stat.cost": "預估電費",
    "stat.rate": "平均每度",
    "stat.season": "季節",
    "breakdown.title": "用電等級",
    "recs.title": "節電建議",
    "recs.none": "目前沒有可提供的建議。",
    "auth.login": "登入",
    "auth.register": "註冊",
    "auth.logout": "登出",
    "auth.title": "登入 / 註冊帳號",
    "auth.hint": "登入後，家電資料只屬於你自己的帳號。",
    "auth.email": "電子郵件",
    "auth.password": "密碼（至少 8 個字元）",
    "auth.name": "顯示名稱（註冊時可選）",
    "auth.signedIn": "已登入：{email}",
    "auth.loggedOut": "已登出",
    "auth.needFields": "請輸入電子郵件與密碼。",
    "guest.count": "{n} 台（訪客模式・只存在這台瀏覽器）",
    "guest.saved": "已存在這台瀏覽器（{n} 台）。登入帳號後才會同步到雲端。",
    "guest.hint": "沒登入時資料只會留在這台瀏覽器，不會影響其他訪客。",
    "recs.saving": "每月約可省 {kwh} 度（{twd} 元，約 {pct}% 用電）。",
    "products.title": "值得換的產品",
    "products.none": "沒有可推薦的產品（產品目錄目前是空的）。",
    "products.one": "換成 {name}，你的「{appliance}」每月約省 {kwh} 度（{twd} 元）。",
    "products.price": "售價 {price} 元",
    "products.unavailable": "產品目錄讀不到，其他功能不受影響。",
    "recs.perMonth": "預估每月省 {kwh} 度 / {twd} 元",
    "recs.adviceOnly": "此為用電安全建議，未估算節省度數。",
    "recs.assumption": "假設：{text}",
    "notes.summary": "計算假設與限制",
    "footer.text": "VoltSpace · Group 9 · 計算與電價皆由後端提供，",
    "footer.api": "API 文件",
    "month.any": "依目前季節",
    "preset.add": "加入 {name}",
    "preset.meta": "{w}W · {v}V · {h}h/日",
    "unit.kwh": "度",
    "unit.twd": "元",
    "unit.perKwh": "元/度",
    "saved.count": "已儲存 {n} 台家電（每月約 {kwh} 度）",
    "saved.empty": "目前沒有已儲存的家電，加入後按「儲存我的家電」。",
    "toast.saved": "已儲存 {n} 台家電",
    "toast.saveFailed": "儲存失敗：{msg}",
    "toast.calcFailed": "計算失敗：{msg}",
    "toast.cleared": "已清除",
    "toast.clearFailed": "清除失敗：{msg}",
    "toast.bootFailed": "啟動失敗：{msg}",
    "empty.status": "尚未接上電器",
    "verdict.within": "裕度內",
    "verdict.near": "接近上限",
    "verdict.over": "超過上限",
    "verdict.noLimit": "未設定迴路上限",
    "outlet.cost": "預估 {twd} 元 / 月",
    "amps.withLimit": "{a} A（上限 {limit} A）",
    "plug.line": "{name}（{w}W · {h}h/日{qty}）",
    "plug.qty": " ×{n}",
    "field.name": "名稱",
    "field.watts": "功率",
    "field.volts": "電壓",
    "field.hours": "每日小時",
    "field.days": "每月天數",
    "field.qty": "數量",
    "hint.watts": "150 或 150W",
    "hint.volts": "110 或 110V",
    "hint.hours": "0 到 24，例 6",
    "hint.days": "0 到 31",
    "hint.qty": "1 到 999",
    "err.missing": "請填「{label}」（{hint}）",
    "err.notNumber": "「{label}」請填數字，例如 {hint}",
    "err.min": "「{label}」必須大於等於 {min}",
    "err.max": "「{label}」必須小於等於 {max}",
    "err.name": "請填「名稱」，例如 除濕機",
    "err.voltageAppliance": "這台是 {v} V，但目前選的迴路是 {circuit} V。負載檢查只加總同一電壓的電流；請先改選 {v} V 的迴路。",
    "title.remove": "移除",
    "lang.button": "EN",
    "lang.title": "Switch to English",
  },
  en: {
    "brand.tagline": "Electricity estimates and circuit safety for rented rooms",
    "label.plan": "Tariff plan",
    "label.month": "Month",
    "conn.checking": "Connecting…",
    "conn.ok": "Backend v{v}",
    "conn.bad": "Backend offline",
    "conn.title": "Backend connection status",
    "toast.noBackend": "Cannot reach the backend. Is the server running?",
    "drawer.title": "Appliance library",
    "drawer.hint": "Click one to add it. The numbers come from the backend.",
    "drawer.custom": "+ Custom appliance",
    "form.name": "Name (e.g. dehumidifier)",
    "form.watts": "Power: 150 or 150W",
    "form.volts": "Voltage: 110 or 110V",
    "form.hours": "Hours per day (e.g. 6)",
    "form.days": "Days per month",
    "form.qty": "Quantity",
    "form.hint": "Numbers only; units (W / V / hours) are optional.",
    "form.add": "Add",
    "form.cancel": "Cancel",
    "centre.title": "Main circuit outlet",
    "outlet.plugged": "Plugged in",
    "outlet.empty": "Pick an appliance on the left, or use \"Custom appliance\"",
    "circuit.label": "Circuit (new appliances join here)",
    "circuit.margin": "Safety margin",
    "circuit.add": "＋ Add circuit",
    "circuit.edit": "Edit",
    "circuit.delete": "Delete",
    "circuit.name": "Circuit name (e.g. room sockets)",
    "circuit.amps": "Amps (e.g. 15)",
    "circuit.volts": "Voltage (110 or 220)",
    "circuit.isMain": "Main switch (no appliances; compares the whole-house total)",
    "circuit.hint": "Each circuit is checked on its own; the total can be compared with a main switch.",
    "circuit.save": "Add circuit",
    "circuit.update": "Save circuit",
    "circuit.saved": "Circuit added",
    "circuit.updated": "Circuit updated",
    "circuit.deleted": "Circuit deleted",
    "circuit.noData": "Not calculated yet",
    "wholeHouse.withMain": "Whole house {w} W; main switch {main} W ({pct}%, {verdict})",
    "wholeHouse.total": "Whole house total {w} W ({n} circuits)",
    "err.noCircuit": "Add a circuit first.",
    "err.circuitName": "Please enter a circuit name.",
    "err.circuitAmps": "Amps must be a number from 0 to 1000.",
    "err.circuitVolts": "Voltage must be a number from 1 to 1000.",
    "err.circuitMainInUse": "Appliances are still on this circuit, so it cannot become the main switch.",
    "err.circuitVoltageInUse": "Appliances are still on this circuit, so its voltage cannot change.",
    "err.circuitHasAppliances": "Appliances are still on this circuit, so it cannot be deleted.",
    "margin.80": "80% (recommended)",
    "margin.70": "70% (conservative)",
    "margin.100": "100% (overload only)",
    "actions.save": "Save my appliances",
    "actions.reload": "Reload saved list",
    "actions.clear": "Clear all",
    "results.title": "This month",
    "stat.kwh": "Monthly use",
    "stat.cost": "Estimated bill",
    "stat.rate": "Average rate",
    "stat.season": "Season",
    "breakdown.title": "Usage breakdown",
    "recs.title": "Saving tips",
    "recs.none": "No suggestions right now.",
    "auth.login": "Log in",
    "auth.register": "Sign up",
    "auth.logout": "Log out",
    "auth.title": "Log in / Create an account",
    "auth.hint": "After logging in, your appliances belong to your account only.",
    "auth.email": "Email",
    "auth.password": "Password (at least 8 characters)",
    "auth.name": "Display name (optional when signing up)",
    "auth.signedIn": "Signed in as {email}",
    "auth.loggedOut": "Logged out",
    "auth.needFields": "Please enter your email and password.",
    "guest.count": "{n} appliances (guest mode - stored in this browser only)",
    "guest.saved": "Saved in this browser ({n}). Log in to sync them to your account.",
    "guest.hint": "While logged out, data stays in this browser only and never affects other visitors.",
    "recs.saving": "Saves about {kwh} kWh a month ({twd} TWD, roughly {pct}% of usage).",
    "products.title": "Products worth buying",
    "products.none": "No products to suggest (the catalogue is empty).",
    "products.one": "Switch your {appliance} to {name} and save about {kwh} kWh ({twd} TWD) a month.",
    "products.price": "{price} TWD",
    "products.unavailable": "The product catalogue is unavailable; everything else still works.",
    "recs.perMonth": "Estimated saving {kwh} kWh / {twd} TWD per month",
    "recs.adviceOnly": "Safety advice; no kWh saving is estimated.",
    "recs.assumption": "Assumption: {text}",
    "notes.summary": "Assumptions and limits",
    "footer.text": "VoltSpace · Group 9 · all calculations and tariffs come from the backend.",
    "footer.api": "API docs",
    "month.any": "Current season",
    "preset.add": "Add {name}",
    "preset.meta": "{w}W · {v}V · {h}h/day",
    "unit.kwh": "kWh",
    "unit.twd": "TWD",
    "unit.perKwh": "TWD/kWh",
    "saved.count": "{n} appliance(s) saved (about {kwh} kWh a month)",
    "saved.empty": "No saved appliances yet. Add some, then press \"Save my appliances\".",
    "toast.saved": "Saved {n} appliance(s)",
    "toast.saveFailed": "Save failed: {msg}",
    "toast.calcFailed": "Calculation failed: {msg}",
    "toast.cleared": "Cleared",
    "toast.clearFailed": "Clear failed: {msg}",
    "toast.bootFailed": "Startup failed: {msg}",
    "empty.status": "Nothing plugged in",
    "verdict.within": "WITHIN MARGIN",
    "verdict.near": "NEAR LIMIT",
    "verdict.over": "OVER LIMIT",
    "verdict.noLimit": "NO LIMIT SET",
    "outlet.cost": "About {twd} TWD / month",
    "amps.withLimit": "{a} A (limit {limit} A)",
    "plug.line": "{name} ({w}W · {h}h/day{qty})",
    "plug.qty": " ×{n}",
    "field.name": "Name",
    "field.watts": "Power",
    "field.volts": "Voltage",
    "field.hours": "Hours per day",
    "field.days": "Days per month",
    "field.qty": "Quantity",
    "hint.watts": "150 or 150W",
    "hint.volts": "110 or 110V",
    "hint.hours": "0 to 24, e.g. 6",
    "hint.days": "0 to 31",
    "hint.qty": "1 to 999",
    "err.missing": "Please fill in \"{label}\" ({hint})",
    "err.notNumber": "\"{label}\" must be a number, e.g. {hint}",
    "err.min": "\"{label}\" must be at least {min}",
    "err.max": "\"{label}\" must be at most {max}",
    "err.name": "Please enter a name, e.g. dehumidifier",
    "err.voltageAppliance": "This appliance runs on {v} V, but the selected circuit is {circuit} V. A load check adds currents at one voltage — pick the {v} V circuit first.",
    "title.remove": "Remove",
    "lang.button": "中文",
    "lang.title": "切換成中文",
  },
};

const MONTHS_EN = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December",
];

let LANG = (() => {
  try {
    const stored = localStorage.getItem(LANG_KEY);
    if (stored === "zh" || stored === "en") return stored;
  } catch (error) {
    /* localStorage can be blocked; fall through to the default. */
  }
  return "zh";
})();

/** Translate a UI key, substituting {placeholders}. Missing keys fall back to Chinese. */
function t(key, vars) {
  const table = I18N[LANG] || I18N.zh;
  let text = table[key];
  if (text === undefined) text = I18N.zh[key];
  if (text === undefined) return key;
  if (vars) {
    for (const [name, value] of Object.entries(vars)) {
      text = text.split(`{${name}}`).join(String(value));
    }
  }
  return text;
}

/** Choose the text the backend supplied in both languages. */
function pick(zh, en) {
  return LANG === "en" ? en || zh : zh || en;
}

/*
 * Appliances are stored with whatever name they were added under, so a Chinese user who
 * added "Air conditioner" would keep seeing English after switching back. The stored name
 * stays as-is (it is the identity the backend matches on), and only the *display* name is
 * localised by looking it up in the appliance library, which carries both languages.
 * A name we do not recognise (a custom appliance) is shown exactly as typed.
 */
let nameIndex = new Map();

function rebuildNameIndex() {
  nameIndex = new Map();
  for (const preset of state.presets || []) {
    const zh = preset.name_zh;
    const en = preset.name_en || preset.name_zh;
    if (!zh) continue;
    const entry = { zh, en };
    nameIndex.set(String(zh).trim().toLowerCase(), entry);
    if (en) nameIndex.set(String(en).trim().toLowerCase(), entry);
  }
}

/** The name to show for a stored appliance name, in the current language. */
function displayName(name) {
  const key = String(name ?? "").trim().toLowerCase();
  const entry = nameIndex.get(key);
  return entry ? pick(entry.zh, entry.en) : name;
}

/*
 * Month labels are language-specific rather than a template: Chinese says "7 月" while
 * English names the month. Keeping this in one function avoids a dictionary key whose
 * placeholder would differ between the two languages.
 */
const monthLabel = (month) =>
  LANG === "en" ? MONTHS_EN[month - 1] : `${month} 月`;

/** "3 度" / "3 kWh" */
const unitKwh = (value, digits = 1) =>
  LANG === "en"
    ? `${fmt(value, digits)} ${t("unit.kwh")}`
    : `${fmt(value, digits)} ${t("unit.kwh")}`;

/** "120 元" / "120 TWD" */
const unitTwd = (value, digits = 0) => `${fmt(value, digits)} ${t("unit.twd")}`;

const unitRate = (value) =>
  LANG === "en"
    ? `${fmt(value, 2)} ${t("unit.perKwh")}`
    : `${fmt(value, 2)} ${t("unit.perKwh")}`;

/** Update every element that carries a translation attribute. */
function applyStatic() {
  document.documentElement.lang = LANG === "en" ? "en" : "zh-Hant";
  document.title =
    LANG === "en"
      ? "VoltSpace — Electricity and circuit safety for renters"
      : "VoltSpace — 租屋用電與迴路安全";

  for (const node of document.querySelectorAll("[data-i18n]")) {
    node.textContent = t(node.dataset.i18n);
  }
  for (const node of document.querySelectorAll("[data-i18n-ph]")) {
    node.placeholder = t(node.dataset.i18nPh);
  }
  for (const node of document.querySelectorAll("[data-i18n-title]")) {
    node.title = t(node.dataset.i18nTitle);
  }

  const toggle = $("langToggle");
  if (toggle) {
    toggle.textContent = t("lang.button");
    toggle.title = t("lang.title");
    toggle.setAttribute("aria-label", t("lang.title"));
  }
}

/** Switch language, remember it, and redraw everything the user can see. */
function setLanguage(next) {
  LANG = next === "en" ? "en" : "zh";
  try {
    localStorage.setItem(LANG_KEY, LANG);
  } catch (error) {
    /* not fatal - the choice just will not persist */
  }
  applyStatic();
  if (state.plans.length) {
    buildPlanSelect({ plans: state.plans, default_plan_id: state.planId });
    buildMonthSelect(state.month);
    buildCircuitSelect();
    renderPresets();
    if (state.items.length) refresh();
    else applyEmpty();
  }
}

/* ------------------------------------------------------------------ accounts */

const AUTH_KEY = "voltspace.token";
let authToken = localStorage.getItem(AUTH_KEY) || "";
let currentUser = null;

function setAuthMessage(key, vars) {
  const node = $("authMsg");
  if (node) node.textContent = key ? t(key, vars) : "";
}

function renderAuthState() {
  const button = $("authToggle");
  const logout = $("authLogoutBtn");
  if (!button) return;
  button.textContent = currentUser ? t("auth.logout") : t("auth.login");
  if (logout) logout.hidden = !currentUser;
}

async function submitAuth(path, successKey) {
  const email = ($("authEmail").value || "").trim();
  const password = $("authPassword").value || "";
  const name = ($("authName").value || "").trim();
  if (!email || !password) {
    setAuthMessage("auth.needFields");
    return;
  }
  try {
    const answer = await api(path, { method: "POST", body: { email, password, name } });
    authToken = answer.token;
    localStorage.setItem(AUTH_KEY, authToken);
    currentUser = answer.user;
    setAuthMessage("auth.signedIn", { email: currentUser.email });
    $("authPanel").hidden = true;
    $("authPassword").value = "";
    renderAuthState();
    toast(t("auth.signedIn", { email: currentUser.email }));
    // The household just changed: reload circuits and the saved list, then recalculate.
    await loadCircuits();
    buildCircuitSelect();
    await loadSaved();
    if (state.items.length) refresh(); else applyEmpty();
  } catch (error) {
    setAuthMessage(null);
    $("authMsg").textContent = error.message;
  }
}

async function logout() {
  authToken = "";
  currentUser = null;
  localStorage.removeItem(AUTH_KEY);
  renderAuthState();
  setAuthMessage("auth.loggedOut");
  await loadCircuits();
  buildCircuitSelect();
  await loadSaved();
  if (state.items.length) refresh(); else applyEmpty();
}

function initAuth() {
  renderAuthState();
  const toggle = $("authToggle");
  if (!toggle) return;
  toggle.addEventListener("click", () => {
    if (currentUser) {
      logout();
      return;
    }
    $("authPanel").hidden = !$("authPanel").hidden;
  });
  $("authLoginBtn").addEventListener("click", () => submitAuth("/auth/login", "auth.signedIn"));
  $("authRegisterBtn").addEventListener("click", () => submitAuth("/auth/register", "auth.signedIn"));
  $("authLogoutBtn").addEventListener("click", logout);
}

async function restoreSession() {
  if (!authToken) return;
  try {
    const answer = await api("/auth/me");
    currentUser = answer.user;
  } catch {
    authToken = "";
    currentUser = null;
    localStorage.removeItem(AUTH_KEY);
  }
  renderAuthState();
}


/* ------------------------------------------------------------------ guest mode */

// While signed out, appliances live in this browser only. Nothing is read from or written
// to the server's shared anonymous household, so two visitors never see each other's data.
const GUEST_KEY = "voltspace.guest.v1";

function readGuestItems() {
  try {
    const raw = localStorage.getItem(GUEST_KEY);
    const parsed = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

function writeGuestItems(items) {
  try {
    localStorage.setItem(GUEST_KEY, JSON.stringify(items));
  } catch {
    /* private mode / quota: the session still works, it just will not persist */
  }
}

const GUEST_CIRCUITS_KEY = "voltspace.circuits.v1";

function readGuestCircuits() {
  try {
    const raw = localStorage.getItem(GUEST_CIRCUITS_KEY);
    const parsed = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
}

function writeGuestCircuits(circuits) {
  try {
    localStorage.setItem(GUEST_CIRCUITS_KEY, JSON.stringify(circuits));
  } catch {
    /* private mode / quota: keep working in memory */
  }
}

/**
 * Keep a guest's circuits and items consistent. Old visitors stored appliances with no
 * circuit at all; those are grouped by voltage (15 A each) the same way the backend
 * bootstraps a signed-in household. A visitor with no data gets one 110 V / 15 A circuit.
 */
function ensureGuestHouse() {
  const circuits = readGuestCircuits().filter((c) => c && c.id !== undefined && c.id !== null);
  const items = readGuestItems().map((item) => ({ ...item }));
  const selectable = () => circuits.filter((c) => !c.is_main);
  let nextId = circuits.reduce((max, c) => Math.max(max, Number(c.id) || 0), 0) + 1;
  const newCircuit = (name, amps, voltage) => {
    const circuit = {
      id: nextId++,
      name,
      amps: Number(amps) || 15,
      voltage: Number(voltage) || 110,
      is_main: false,
      max_watts: Number(amps) * Number(voltage),
    };
    circuits.push(circuit);
    return circuit;
  };

  if (!selectable().length) {
    const voltages = [...new Set(items.map((item) => Number(item.voltage) || 110))].sort((a, b) => a - b);
    if (!circuits.length) {
      const values = voltages.length ? voltages : [110];
      for (const voltage of values) {
        newCircuit(values.length > 1 ? `Default circuit ${voltage} V` : "Default circuit", 15, voltage);
      }
    } else {
      newCircuit("Default circuit", 15, 110);
    }
  }

  for (const item of items) {
    const voltage = Number(item.voltage) || 110;
    let circuit = selectable().find((c) => Number(c.id) === Number(item.circuit_id));
    if (!circuit || Math.abs(Number(circuit.voltage) - voltage) > 0.01) {
      circuit = selectable().find((c) => Math.abs(Number(c.voltage) - voltage) < 0.01)
        || newCircuit(`Default circuit ${voltage} V`, 15, voltage);
    }
    item.circuit_id = circuit.id;
    item.voltage = Number(circuit.voltage);
  }
  writeGuestCircuits(circuits);
  if (items.length) writeGuestItems(items);
  return circuits;
}

/* ------------------------------------------------------------------ network */

const RETRY_CODES = new Set([429, 500, 502, 503, 504]);
const RETRY_ATTEMPTS = 5;
// A free-tier service can be limited for several seconds while it wakes up, so the wait has
// to grow. Jitter keeps several parallel requests from retrying in lockstep.
const RETRY_BASE_MS = 800;
const RETRY_MAX_MS = 8000;
// The catalogue and the tariff table only change when the backend is redeployed.
const CATALOGUE_TTL_MS = 60 * 60 * 1000;
const CATALOGUE_KEY = "voltspace.catalogue.v1";

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function backoffMs(attempt) {
  const base = Math.min(RETRY_BASE_MS * 2 ** attempt, RETRY_MAX_MS);
  return base + Math.random() * 250;
}

function readCatalogueCache() {
  try {
    const raw = localStorage.getItem(CATALOGUE_KEY);
    if (!raw) return null;
    const saved = JSON.parse(raw);
    if (!saved || Date.now() - saved.at > CATALOGUE_TTL_MS) return null;
    return saved;
  } catch {
    return null;
  }
}

function writeCatalogueCache(presets, tariffs) {
  try {
    localStorage.setItem(CATALOGUE_KEY, JSON.stringify({ at: Date.now(), presets, tariffs }));
  } catch {
    /* private mode / quota: caching is an optimisation, never a requirement */
  }
}

async function api(path, { method = "GET", body, attempts = RETRY_ATTEMPTS } = {}) {
  const options = { method, headers: {} };
  if (authToken) options.headers["Authorization"] = `Bearer ${authToken}`;
  if (body !== undefined) {
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  // 429 comes from the platform edge (a cold or busy service hit by a burst), not from this
  // app: the API only returns validation_error, invalid_value, appliance_not_found and
  // storage_error. It clears on its own, so retry instead of showing "HTTP 429".
  let response;
  for (let attempt = 0; attempt < attempts; attempt += 1) {
    response = await fetch(API + path, options);
    if (!RETRY_CODES.has(response.status) || attempt === attempts - 1) break;
    const retryAfter = Number(response.headers.get("Retry-After"));
    const wait = Number.isFinite(retryAfter) && retryAfter > 0 ? retryAfter * 1000 : backoffMs(attempt);
    await sleep(Math.min(wait, RETRY_MAX_MS));
  }
  const text = await response.text();
  let payload = null;
  try {
    payload = text ? JSON.parse(text) : null;
  } catch {
    payload = { message: text };
  }
  if (!response.ok) {
    // A 422 from Pydantic says "Extra inputs are not permitted" without saying which
    // input, which is impossible to act on. Include the field the backend named.
    const detail = (payload && payload.field) ||
      (payload && Array.isArray(payload.details) && payload.details[0] && payload.details[0].field);
    const base = (payload && (payload.message || payload.code)) || `HTTP ${response.status}`;
    const error = new Error(detail ? `${base} (${detail})` : base);
    error.status = response.status;
    error.payload = payload;
    error.field = detail || null;
    throw error;
  }
  return payload;
}

function toast(message, isError = false) {
  const node = $("toast");
  node.textContent = message;
  node.classList.toggle("error", !!isError);
  node.hidden = false;
  clearTimeout(toast._timer);
  toast._timer = setTimeout(() => (node.hidden = true), 3800);
}

/* ------------------------------------------------------- number input parsing */

/* Users type units. "150W", "150 W", "1,200" and "150" all mean 150 watts, and a
 * <input type="number"> refuses the first three with the browser's own
 * "請輸入有效的值" tooltip, which says nothing about which field is wrong.
 * So the fields are plain text and parsed here, with a message that names the field. */

function parseNumber(raw) {
  if (raw === null || raw === undefined) return null;
  // Keep digits, a decimal point and a leading minus; drop units, spaces and commas.
  const cleaned = String(raw)
    .replace(/[,，\s]/g, "")
    // A trailing unit ("150W", "150 瓦", "6小時", "110V") is ignored; anything after it is
    // not part of the number either.
    .replace(/(?:瓦|小時|度|時|天|日|台|個|w|v|h|a).*$/i, "")
    .replace(/[^0-9.\-]/g, "");
  if (cleaned === "" || cleaned === "-" || cleaned === ".") return null;
  const value = Number(cleaned);
  return Number.isFinite(value) ? value : null;
}

/**
 * Read a field, returning a value or showing a message that names the field.
 * `label` is what the user sees; `hint` is the range, e.g. "0.1 到 100000".
 */
function readField(id, { label, hint, min, max, integer = false, fallback = null }) {
  const raw = $(id).value;
  if (String(raw).trim() === "") {
    if (fallback !== null) return fallback;
    toast(t("err.missing", { label, hint }), true);
    return undefined;
  }
  let value = parseNumber(raw);
  if (value === null) {
    toast(t("err.notNumber", { label, hint }), true);
    return undefined;
  }
  if (integer) value = Math.round(value);
  if (min !== undefined && value < min) {
    toast(t("err.min", { label, min }), true);
    return undefined;
  }
  if (max !== undefined && value > max) {
    toast(t("err.max", { label, max }), true);
    return undefined;
  }
  return value;
}

/* ------------------------------------------------------------- circuits */

// A household has any number of user circuits. Each appliance belongs to one circuit; a
// load check adds currents at ONE voltage, so an appliance added here must match the
// selected circuit's voltage (the backend rejects a mismatch for saved rows too).
const circuitVolts = () => Number(state.circuitVoltage) || 110;
const selectableCircuits = () => state.circuits.filter((c) => !c.is_main);

/** The neutral label of an API verdict value (same words as the Flet interface). */
function verdictLabel(verdict) {
  return {
    safe: t("verdict.within"),
    near_limit: t("verdict.near"),
    over_limit: t("verdict.over"),
    no_limit: t("verdict.noLimit"),
  }[verdict] || "—";
}

/** Does this appliance voltage differ from the circuit (or the given circuit voltage)? */
function voltageDiffers(itemVolts, circuitVoltage = circuitVolts()) {
  if (itemVolts === null || itemVolts === undefined || !circuitVoltage) return false;
  return Math.abs(Number(itemVolts) - Number(circuitVoltage)) > 0.01;
}

function applyCircuit(circuit) {
  state.circuitId = circuit ? Number(circuit.id) : null;
  state.circuitVoltage = circuit ? Number(circuit.voltage) : 110;
  state.circuitLabel = circuit ? circuit.name : null;
  state.limitAmps = circuit ? Number(circuit.amps) : 15;
}

function selectedCircuit() {
  return state.circuits.find((c) => Number(c.id) === Number(state.circuitId)) || null;
}

/** Load the circuits from the backend (signed in) or from this browser (guest mode). */
async function loadCircuits() {
  if (authToken) {
    const listing = await api("/household/circuits");
    state.circuits = listing.circuits;
  } else {
    state.circuits = ensureGuestHouse();
  }
  const selected = selectableCircuits().find((c) => Number(c.id) === Number(state.circuitId));
  if (!selected) applyCircuit(selectableCircuits()[0] || null);
  return state.circuits;
}

/* -------------------------------------------------------------------- setup */

async function boot() {
  applyStatic();
  try {
    const health = await api("/health");
    $("conn").textContent = t("conn.ok", { v: health.version });
    $("conn").className = "pill ok";
  } catch (error) {
    $("conn").textContent = t("conn.bad");
    $("conn").className = "pill bad";
    toast(t("toast.noBackend"), true);
    return;
  }

  // Reuse the catalogue if this browser fetched it within the last hour: two fewer
  // requests per visit, which is exactly what a rate-limited edge punishes.
  const cached = readCatalogueCache();
  let presets;
  let tariffs;
  if (cached) {
    ({ presets, tariffs } = cached);
  } else {
    [presets, tariffs] = await Promise.all([api("/appliances/presets"), api("/tariffs")]);
    writeCatalogueCache(presets, tariffs);
  }
  state.presets = presets.presets;
  state.plans = tariffs.plans;
  state.planId = tariffs.default_plan_id;
  rebuildNameIndex();

  buildPlanSelect(tariffs);
  buildMonthSelect();
  await loadCircuits();
  buildCircuitSelect();
  // Set once at startup. buildCircuitSelect is also called when the language changes, and
  // must not reset a margin the user already picked.
  $("margin").value = String(state.margin);
  renderPresets();
  await loadSaved();
  bindEvents();
}

function buildPlanSelect(tariffs) {
  const select = $("plan");
  select.innerHTML = "";
  for (const plan of tariffs.plans) {
    const option = el("option", null, pick(plan.name_zh, plan.name_en) || plan.id);
    option.value = plan.id;
    if (plan.id === (tariffs.default_plan_id || state.planId)) option.selected = true;
    select.append(option);
  }
}

function buildMonthSelect(preselect) {
  const select = $("month");
  select.innerHTML = "";
  const any = el("option", null, t("month.any"));
  any.value = "";
  select.append(any);

  const chosen = preselect === undefined ? new Date().getMonth() + 1 : preselect;
  for (let month = 1; month <= 12; month += 1) {
    const option = el("option", null, monthLabel(month));
    option.value = String(month);
    if (month === chosen) option.selected = true;
    select.append(option);
  }
  state.month = chosen || null;
}

function buildCircuitSelect() {
  const select = $("circuit");
  select.innerHTML = "";
  const options = selectableCircuits();
  const chosen = options.find((c) => Number(c.id) === Number(state.circuitId)) || options[0] || null;
  for (const circuit of options) {
    const option = el(
      "option",
      null,
      `${circuit.name} (${fmt(circuit.amps, 1)} A × ${fmt(circuit.voltage, 0)} V = ` +
        `${fmt(circuit.max_watts ?? circuit.amps * circuit.voltage, 0)} W)`
    );
    option.value = String(circuit.id);
    if (chosen && Number(chosen.id) === Number(circuit.id)) option.selected = true;
    select.append(option);
  }
  applyCircuit(chosen);
  const voltsField = $("cVolts");
  if (voltsField) voltsField.value = String(state.circuitVoltage || 110);
  renderCircuitList();
}

/** Every circuit's own result (from /calculate/loads) plus the whole-house total. */
function renderCircuitList() {
  const list = $("circuitList");
  const wholeBox = $("wholeHouse");
  if (!list) return;
  list.innerHTML = "";
  const loads = state.circuitLoads || [];
  for (const circuit of selectableCircuits()) {
    const load = loads.find((l) => Number(l.circuit_id) === Number(circuit.id));
    const item = el(
      "li",
      "circuit-item" + (Number(circuit.id) === Number(state.circuitId) ? " active" : "")
    );
    item.append(el("span", "circuit-name", circuit.name));
    item.append(
      el(
        "span",
        "circuit-meta muted",
        load
          ? `${fmt(load.total_power_watts, 0)} W / ${fmt(load.limit_watts, 0)} W · ` +
            `${verdictLabel(load.verdict)} ${fmt(load.usage_percent_of_limit, 0)}%`
          : t("circuit.noData")
      )
    );
    item.addEventListener("click", () => {
      applyCircuit(circuit);
      $("circuit").value = String(circuit.id);
      const voltsField = $("cVolts");
      if (voltsField) voltsField.value = String(circuit.voltage);
      refresh();
    });
    list.append(item);
  }
  if (!wholeBox) return;
  const whole = state.wholeHouse;
  if (!whole) {
    wholeBox.textContent = "";
  } else if (whole.main) {
    wholeBox.textContent = t("wholeHouse.withMain", {
      w: fmt(whole.total_power_watts, 0),
      main: fmt(whole.main.limit_watts, 0),
      pct: fmt(whole.main.usage_percent_of_limit, 0),
      verdict: verdictLabel(whole.main.verdict),
    });
  } else {
    wholeBox.textContent = t("wholeHouse.total", {
      w: fmt(whole.total_power_watts, 0),
      n: whole.circuit_count,
    });
  }
}

function renderPresets() {
  const list = $("presets");
  list.innerHTML = "";
  for (const preset of state.presets) {
    const name = pick(preset.name_zh, preset.name_en);
    const button = el("button", "preset");
    button.type = "button";
    button.title = t("preset.add", { name });

    const left = el("div");
    const label = el("div", "preset-name", name);
    if (preset.is_high_power) label.append(el("span", "high-power", " ⚡"));
    left.append(label);
    left.append(
      el(
        "div",
        "preset-meta",
        t("preset.meta", {
          w: preset.power_watts,
          v: preset.voltage,
          h: preset.hours_per_day,
        })
      )
    );

    const plus = el("span", "preset-add", "＋");
    button.append(left, plus);
    button.addEventListener("click", () => addPreset(preset));
    list.append(button);
  }
}

function addPreset(preset) {
  const circuit = selectedCircuit();
  if (!circuit) {
    toast(t("err.noCircuit"), true);
    return;
  }
  if (voltageDiffers(preset.voltage)) {
    toast(t("err.voltageAppliance", { v: preset.voltage, circuit: circuitVolts() }), true);
    return;
  }
  state.items.push({
    // Store the catalogue's canonical (Chinese) name, not the label on screen. The same
    // appliance then has one identity whichever language it was added in, and displayName()
    // renders it in the current language.
    name: preset.name_zh,
    category: preset.category,
    power_watts: preset.power_watts,
    hours_per_day: preset.hours_per_day,
    days_per_month: preset.days_per_month,
    quantity: 1,
    voltage: preset.voltage,
    circuit_id: circuit.id,
    savedId: null,
  });
  refresh();
}

/* ------------------------------------------------------------------ load/save */

async function loadSaved() {
  if (!authToken) {
    state.items = readGuestItems().map((item) => ({ ...item, savedId: null }));
    state.savedIds = new Set();
    $("saveNote").textContent = state.items.length
      ? t("guest.count", { n: state.items.length })
      : t("saved.empty");
    refresh();
    return;
  }
  const listing = await api("/household/appliances");
  state.items = listing.appliances.map((row) => ({
    name: row.name,
    category: row.category,
    power_watts: row.power_watts,
    hours_per_day: row.hours_per_day,
    days_per_month: row.days_per_month,
    quantity: row.quantity,
    voltage: row.voltage,
    circuit_id: row.circuit_id,
    savedId: row.id,
  }));
  state.savedIds = new Set(listing.appliances.map((row) => row.id));
  $("saveNote").textContent = listing.count
    ? t("saved.count", { n: listing.count, kwh: fmt(listing.total_monthly_kwh) })
    : t("saved.empty");
  refresh();
}

function toPayload(item) {
  return {
    name: item.name,
    category: item.category || null,
    power_watts: Number(item.power_watts),
    hours_per_day: Number(item.hours_per_day),
    days_per_month: Number(item.days_per_month ?? 30),
    quantity: Number(item.quantity ?? 1),
    voltage: item.voltage === null || item.voltage === undefined ? null : Number(item.voltage),
    circuit_id: item.circuit_id ?? null,
    extra_hours: Number(item.extra_hours || 0),
    overrides: item.overrides || [],
  };
}

async function saveAll() {
  if (!authToken) {
    writeGuestItems(state.items.map(toPayload));
    $("saveNote").textContent = t("guest.count", { n: state.items.length });
    toast(t("guest.saved", { n: state.items.length }));
    refresh();
    return;
  }
  try {
    const body = { appliances: state.items.map(toPayload) };
    const listing = await api("/household/appliances", { method: "PUT", body });
    state.items = listing.appliances.map((row) => ({
      name: row.name,
      category: row.category,
      power_watts: row.power_watts,
      hours_per_day: row.hours_per_day,
      days_per_month: row.days_per_month,
      quantity: row.quantity,
      voltage: row.voltage,
      circuit_id: row.circuit_id,
      extra_hours: row.extra_hours || 0,
      overrides: row.overrides || [],
      savedId: row.id,
    }));
    state.savedIds = new Set(listing.appliances.map((row) => row.id));
    toast(t("toast.saved", { n: listing.count }));
    // The PUT response already contains the household (same shape as GET), so skip the
    // extra round trip and recalculate straight from it.
    $("saveNote").textContent = listing.count
      ? t("saved.count", { n: listing.count, kwh: fmt(listing.total_monthly_kwh) })
      : t("saved.empty");
    refresh();
  } catch (error) {
    toast(t("toast.saveFailed", { msg: error.message }), true);
  }
}

/* ------------------------------------------------------------------ dashboard */

async function refresh() {
  renderPlugged();
  if (state.items.length === 0) {
    applyEmpty();
    return;
  }
  if (state.busy) return;
  state.busy = true;
  try {
    const body = {
      appliances: state.items.map(toPayload),
      load_limit_amps: state.limitAmps || undefined,
      // The dashboard still gets the selected circuit for its single-circuit `load` field;
      // the per-circuit answer comes from /calculate/loads below.
      voltage: state.circuitVoltage || undefined,
      circuit_label: state.circuitLabel || undefined,
      safety_margin: state.margin,
      include_recommendations: true,
      max_recommendations: 6,
    };
    if (state.planId) body.plan_id = state.planId;
    if (state.month) body.month = state.month;

    const loadsBody = {
      circuits: state.circuits.map((circuit) => ({
        id: circuit.id,
        name: circuit.name,
        amps: Number(circuit.amps),
        voltage: Number(circuit.voltage),
        is_main: Boolean(circuit.is_main),
      })),
      appliances: body.appliances,
      safety_margin: state.margin,
    };

    const [data, loads] = await Promise.all([
      api("/household/dashboard", { method: "POST", body }),
      api("/calculate/loads", { method: "POST", body: loadsBody }),
    ]);
    state.lastSummary = data.summary;
    state.circuitLoads = loads.circuits;
    state.wholeHouse = loads.whole_house;
    renderDashboard(data);
    // Not awaited: the dashboard is already usable; product cards fill in when ready.
    refreshProducts(body.appliances, body.plan_id);
  } catch (error) {
    toast(t("toast.calcFailed", { msg: error.message }), true);
  } finally {
    state.busy = false;
  }
}

function applyEmpty() {
  const outlet = $("outlet");
  outlet.className = "card outlet";
  $("status").textContent = t("empty.status");
  $("status").className = "status";
  $("watts").textContent = "0 W";
  $("amps").textContent = "0 A";
  $("cost").textContent = "—";
  $("bar").style.width = "0%";
  $("sKwh").textContent = "—";
  $("sCost").textContent = "—";
  $("sRate").textContent = "—";
  $("sSeason").textContent = "—";
  $("breakdown").innerHTML = "";
  $("recs").innerHTML = "";
  $("saving").textContent = "";
  state.circuitLoads = [];
  state.wholeHouse = null;
  renderCircuitList();
}

function renderDashboard(data) {
  const summary = data.summary;
  const outlet = $("outlet");
  const selected = (state.circuitLoads || []).find(
    (load) => Number(load.circuit_id) === Number(state.circuitId)
  );
  const severity = !selected
    ? ""
    : selected.severity === "danger" ? "danger"
    : selected.severity === "warning" ? "warn" : "";
  outlet.className = `card outlet ${severity}`.trim();

  // Neutral wording only (same labels as the Flet interface).
  $("status").textContent = selected ? verdictLabel(selected.verdict) : t("verdict.noLimit");
  $("status").className = `status ${severity}`.trim();

  const totalWatts = selected ? selected.total_power_watts : 0;
  const limitWatts = selected ? selected.limit_watts : null;
  $("watts").textContent =
    `${Math.round(totalWatts)} W` +
    (limitWatts ? ` / ${Math.round(limitWatts)} W` : "");
  $("amps").textContent = selected
    ? t("amps.withLimit", {
        a: fmt(selected.estimated_total_current_amps, 2),
        limit: fmt(selected.limit_amps, 1),
      })
    : "—";

  const ratio = selected && selected.usage_percent_of_limit !== null
    && selected.usage_percent_of_limit !== undefined
    ? Math.min(Number(selected.usage_percent_of_limit) / 100, 1)
    : 0;
  const bar = $("bar");
  bar.style.width = `${(ratio * 100).toFixed(1)}%`;
  bar.style.background = ratio >= 1 ? "var(--danger)" : ratio > state.margin ? "var(--warn)" : "var(--ok)";

  $("cost").textContent = t("outlet.cost", {
    twd: fmt(summary.estimated_monthly_cost_twd, 0),
  });

  $("sKwh").textContent = unitKwh(summary.total_monthly_kwh, 1);
  $("sCost").textContent = unitTwd(summary.estimated_monthly_cost_twd, 0);
  $("sRate").textContent = unitRate(summary.effective_rate_per_kwh);
  $("sSeason").textContent =
    pick(summary.season_label_zh, summary.season_label_en) || "—";

  renderBreakdown(data.consumption.appliances);
  renderRecommendations(data.recommendations);
  renderDisclaimer(data);
  renderCircuitList();
}

function renderBreakdown(appliances) {
  const list = $("breakdown");
  list.innerHTML = "";
  const sorted = [...appliances].sort((a, b) => b.monthly_kwh - a.monthly_kwh);
  for (const appliance of sorted) {
    const li = el("li");
    const head = el("div", "bd-head");
    head.append(el("span", null, displayName(appliance.name)));
    head.append(
      el(
        "span",
        "muted",
        `${unitKwh(appliance.monthly_kwh, 1)} · ${fmt(appliance.share_of_total_percent, 1)}%`
      )
    );
    const track = el("div", "bd-track");
    const fill = el("div", "bd-fill");
    fill.style.width = `${Math.min(appliance.share_of_total_percent || 0, 100)}%`;
    track.append(fill);
    li.append(head, track);
    list.append(li);
  }
}

/* Product advice from Member B's /product-recommendations (Supabase `products` table).
   It is an extra: an empty catalogue or a missing table just hides the section. */
async function refreshProducts(appliances, planId) {
  renderProducts(null);
  try {
    const body = { appliances };
    if (planId) body.plan_id = planId;
    const data = await api("/product-recommendations", { method: "POST", body });
    renderProducts(data);
  } catch (error) {
    renderProducts({ unavailable: true });
  }
}

function renderProducts(data) {
  const list = $("products");
  const note = $("product-note");
  if (!list || !note) return;
  list.innerHTML = "";
  if (data === null) {
    note.textContent = "";
    return;
  }
  if (data.unavailable) {
    note.textContent = t("products.unavailable");
    return;
  }
  const rows = (data && data.recommendations) || [];
  if (rows.length === 0) {
    note.textContent = t("products.none");
    return;
  }
  note.textContent = t("recs.saving", {
    kwh: fmt(data.recommendations.reduce((sum, r) => sum + (r.estimated_savings_kwh || 0), 0), 1),
    twd: fmt(data.recommendations.reduce((sum, r) => sum + (r.estimated_savings_cost || 0), 0), 0),
    pct: "-",
  });
  for (const item of rows) {
    const box = el("li", "rec");
    const head = el("div", "rec-head");
    const name = [item.brand, item.product_name].filter(Boolean).join(" ");
    head.append(el("span", "rec-sev low", t("products.title")));
    head.append(el("span", "rec-title", name || "-"));
    box.append(head);
    box.append(
      el(
        "p",
        null,
        t("products.one", {
          name: name || "-",
          appliance: pick(item.appliance_zh, item.appliance) || item.appliance || "-",
          kwh: fmt(item.estimated_savings_kwh, 1),
          twd: fmt(item.estimated_savings_cost, 0),
        })
      )
    );
    if (item.price) box.append(el("p", "muted", t("products.price", { price: fmt(item.price, 0) })));
    list.append(box);
  }
}

function renderRecommendations(recommendations) {
  const list = $("recs");
  list.innerHTML = "";
  const note = $("saving");
  if (!recommendations || recommendations.recommendations.length === 0) {
    note.textContent = t("recs.none");
    return;
  }
  note.textContent = t("recs.saving", {
    kwh: fmt(recommendations.total_potential_monthly_saving_kwh, 1),
    twd: fmt(recommendations.total_potential_monthly_saving_twd, 0),
    pct: fmt(recommendations.potential_saving_percent_of_usage, 0),
  });

  for (const item of recommendations.recommendations) {
    const box = el("li", "rec");
    const head = el("div", "rec-head");
    head.append(el("span", `rec-sev ${item.severity}`, item.severity.toUpperCase()));
    head.append(el("span", "rec-title", pick(item.title_zh, item.title_en)));
    box.append(head);
    box.append(el("p", "muted", pick(item.reason_zh, item.reason_en)));
    box.append(el("p", null, pick(item.suggestion_zh, item.suggestion_en)));
    if (item.estimated_monthly_saving_kwh > 0) {
      box.append(
        el(
          "p",
          "rec-saving",
          t("recs.perMonth", {
            kwh: fmt(item.estimated_monthly_saving_kwh, 1),
            twd: fmt(item.estimated_monthly_saving_twd, 0),
          })
        )
      );
    } else if (item.advice_only) {
      box.append(el("p", "muted small", t("recs.adviceOnly")));
    }
    box.append(
      el("p", "small muted", t("recs.assumption", {
        text: pick(item.assumption_zh, item.assumption_en),
      }))
    );
    list.append(box);
  }
}

function renderDisclaimer(data) {
  const list = $("disclaimer");
  list.innerHTML = "";
  const notes = new Set();
  if (data.load) {
    notes.add(pick(data.load.disclaimer_zh, data.load.disclaimer_en));
    for (const warning of data.load.warnings) {
      const text = pick(warning.message_zh, warning.message_en);
      if (text) notes.add(text);
    }
  }
  if (data.bill) {
    for (const warning of data.bill.warnings) {
      const text = pick(warning.message_zh, warning.message_en);
      if (text) notes.add(text);
    }
  }
  if (data.recommendations) {
    notes.add(pick(data.recommendations.disclaimer_zh, data.recommendations.disclaimer_en));
  }
  for (const note of notes) {
    if (note) list.append(el("li", null, note));
  }
}

function renderPlugged() {
  const list = $("plugged");
  list.innerHTML = "";
  if (state.items.length === 0) {
    list.append(el("li", "empty", t("outlet.empty")));
    return;
  }
  const circuits = state.circuits || [];
  state.items.forEach((item, index) => {
    const li = el("li");
    const line = el("div", "plug-line");
    line.append(
      el(
        "span",
        null,
        t("plug.line", {
          name: displayName(item.name),
          w: item.power_watts,
          h: item.hours_per_day,
          qty: item.quantity > 1 ? t("plug.qty", { n: item.quantity }) : "",
        })
      )
    );
    const circuit = circuits.find((c) => Number(c.id) === Number(item.circuit_id));
    if (circuit) line.append(el("span", "plug-circuit muted", ` · ${circuit.name}`));

    // Move the appliance to another circuit of the SAME voltage. The voltage belongs to the
    // appliance; the backend refuses a mismatch too.
    const options = circuits.filter(
      (c) => !c.is_main && (item.voltage === null || item.voltage === undefined
        || Math.abs(Number(c.voltage) - Number(item.voltage)) < 0.01)
    );
    if (options.length > 1) {
      const select = el("select", "plug-circuit-select");
      for (const optionCircuit of options) {
        const option = el("option", null, optionCircuit.name);
        option.value = String(optionCircuit.id);
        if (Number(optionCircuit.id) === Number(item.circuit_id)) option.selected = true;
        select.append(option);
      }
      select.addEventListener("change", () => {
        item.circuit_id = Number(select.value);
        refresh();
      });
      line.append(select);
    }
    li.append(line);

    const remove = el("button", "unplug", "✕");
    remove.type = "button";
    remove.title = t("title.remove");
    remove.addEventListener("click", () => {
      state.items.splice(index, 1);
      refresh();
    });
    li.append(remove);
    list.append(li);
  });
}

/* ------------------------------------------------------------------ circuit management */

function openCircuitForm(circuit) {
  state.circuitEditingId = circuit ? Number(circuit.id) : null;
  $("circuitForm").hidden = false;
  $("circName").value = circuit ? circuit.name : "";
  $("circAmps").value = circuit ? String(circuit.amps) : "15";
  $("circVolts").value = circuit ? String(circuit.voltage) : String(circuitVolts());
  $("circMain").checked = circuit ? Boolean(circuit.is_main) : false;
  $("circuitMsg").textContent = "";
  $("circuitSave").textContent = circuit ? t("circuit.update") : t("circuit.save");
  $("circName").focus();
}

function closeCircuitForm() {
  state.circuitEditingId = null;
  $("circuitForm").hidden = true;
  $("circuitForm").reset();
  $("circuitMsg").textContent = "";
  $("circuitSave").textContent = t("circuit.save");
}

function readCircuitInputs() {
  const name = $("circName").value.trim();
  if (!name) {
    toast(t("err.circuitName"), true);
    $("circName").focus();
    return null;
  }
  const amps = parseNumber($("circAmps").value);
  if (amps === null || amps <= 0 || amps > 1000) {
    toast(t("err.circuitAmps"), true);
    $("circAmps").focus();
    return null;
  }
  const voltage = parseNumber($("circVolts").value);
  if (voltage === null || voltage <= 0 || voltage > 1000) {
    toast(t("err.circuitVolts"), true);
    $("circVolts").focus();
    return null;
  }
  return { name, amps, voltage, is_main: Boolean($("circMain").checked) };
}

/** Guest mode: apply a circuit add/edit to the browser-local list. */
function applyGuestCircuitChange(editing, payload) {
  const circuits = state.circuits.map((c) => ({ ...c }));
  if (editing) {
    const target = circuits.find((c) => Number(c.id) === Number(editing));
    if (!target) throw new Error(t("err.circuitName"));
    const inUse = state.items.some((item) => Number(item.circuit_id) === Number(editing));
    if (inUse && payload.is_main) throw new Error(t("err.circuitMainInUse"));
    if (inUse && Math.abs(Number(target.voltage) - Number(payload.voltage)) > 0.01) {
      throw new Error(t("err.circuitVoltageInUse"));
    }
    Object.assign(target, {
      name: payload.name,
      amps: payload.amps,
      voltage: payload.voltage,
      is_main: payload.is_main,
      max_watts: payload.amps * payload.voltage,
    });
    if (payload.is_main) {
      for (const other of circuits) if (Number(other.id) !== Number(editing)) other.is_main = false;
    }
  } else {
    const nextId = circuits.reduce((max, c) => Math.max(max, Number(c.id) || 0), 0) + 1;
    if (payload.is_main) for (const other of circuits) other.is_main = false;
    circuits.push({
      id: nextId,
      name: payload.name,
      amps: payload.amps,
      voltage: payload.voltage,
      is_main: payload.is_main,
      max_watts: payload.amps * payload.voltage,
    });
  }
  state.circuits = circuits;
  writeGuestCircuits(circuits);
}

async function submitCircuitForm(event) {
  event.preventDefault();
  const payload = readCircuitInputs();
  if (!payload) return;
  const editing = state.circuitEditingId;
  try {
    if (authToken) {
      if (editing) {
        await api(`/household/circuits/${editing}`, { method: "PUT", body: payload });
      } else {
        await api("/household/circuits", { method: "POST", body: payload });
      }
    } else {
      applyGuestCircuitChange(editing, payload);
    }
    const keepId = editing || state.circuitId;
    closeCircuitForm();
    await loadCircuits();
    const keep = selectableCircuits().find((c) => Number(c.id) === Number(keepId));
    if (keep) applyCircuit(keep);
    buildCircuitSelect();
    toast(t(editing ? "circuit.updated" : "circuit.saved"));
    refresh();
  } catch (error) {
    $("circuitMsg").textContent = error.message;
    toast(error.message, true);
  }
}

async function deleteSelectedCircuit() {
  const circuit = selectedCircuit();
  if (!circuit) return;
  try {
    if (authToken) {
      await api(`/household/circuits/${circuit.id}`, { method: "DELETE" });
    } else {
      if (state.items.some((item) => Number(item.circuit_id) === Number(circuit.id))) {
        throw new Error(t("err.circuitHasAppliances"));
      }
      state.circuits = state.circuits.filter((c) => Number(c.id) !== Number(circuit.id));
      writeGuestCircuits(state.circuits);
    }
    closeCircuitForm();
    await loadCircuits();
    buildCircuitSelect();
    toast(t("circuit.deleted"));
    refresh();
  } catch (error) {
    toast(error.message, true);
  }
}

/* -------------------------------------------------------------------- events */

function bindEvents() {
  $("langToggle").addEventListener("click", () => {
    setLanguage(LANG === "en" ? "zh" : "en");
  });

  $("plan").addEventListener("change", (event) => {
    state.planId = event.target.value;
    refresh();
  });
  $("month").addEventListener("change", (event) => {
    state.month = event.target.value ? Number(event.target.value) : null;
    refresh();
  });
  $("circuit").addEventListener("change", (event) => {
    const chosen = selectableCircuits().find((c) => String(c.id) === event.target.value);
    if (!chosen) return;
    applyCircuit(chosen);
    const voltsField = $("cVolts");
    if (voltsField) voltsField.value = String(state.circuitVoltage || 110);
    refresh();
  });
  $("margin").addEventListener("change", (event) => {
    state.margin = Number(event.target.value);
    refresh();
  });

  $("circuitAddToggle").addEventListener("click", () => openCircuitForm(null));
  $("circuitEdit").addEventListener("click", () => {
    const circuit = selectedCircuit();
    if (circuit) openCircuitForm(circuit);
  });
  $("circuitDelete").addEventListener("click", deleteSelectedCircuit);
  $("circuitCancel").addEventListener("click", closeCircuitForm);
  $("circuitForm").addEventListener("submit", submitCircuitForm);

  $("saveAll").addEventListener("click", saveAll);
  $("reload").addEventListener("click", () => loadSaved().catch((e) => toast(e.message, true)));
  $("clearAll").addEventListener("click", async () => {
    state.items = [];
    andThenClearSaved();
    refresh();
  });

  $("customToggle").addEventListener("click", () => {
    $("customForm").hidden = !$("customForm").hidden;
  });
  $("customCancel").addEventListener("click", () => {
    $("customForm").hidden = true;
  });
  $("customForm").addEventListener("submit", (event) => {
    event.preventDefault();

    const name = $("cName").value.trim();
    if (!name) {
      toast(t("err.name"), true);
      $("cName").focus();
      return;
    }
    if (!state.circuitId) {
      toast(t("err.noCircuit"), true);
      return;
    }

    const watts = readField("cWatts", {
      label: t("field.watts"), hint: t("hint.watts"), min: 0.1, max: 100000,
    });
    if (watts === undefined) return describeFieldError("cWatts");

    const volts = readField("cVolts", {
      label: t("field.volts"), hint: t("hint.volts"), min: 1, max: 1000, fallback: 110,
    });
    if (volts === undefined) return describeFieldError("cVolts");
    if (voltageDiffers(volts)) {
      toast(t("err.voltageAppliance", { v: volts, circuit: circuitVolts() }), true);
      return describeFieldError("cVolts");
    }

    const hours = readField("cHours", {
      label: t("field.hours"), hint: t("hint.hours"), min: 0, max: 24,
    });
    if (hours === undefined) return describeFieldError("cHours");

    const days = readField("cDays", {
      label: t("field.days"), hint: t("hint.days"),
      min: 0, max: 31, integer: true, fallback: 30,
    });
    if (days === undefined) return describeFieldError("cDays");

    const qty = readField("cQty", {
      label: t("field.qty"), hint: t("hint.qty"),
      min: 1, max: 999, integer: true, fallback: 1,
    });
    if (qty === undefined) return describeFieldError("cQty");

    const item = {
      name,
      category: null,
      power_watts: watts,
      hours_per_day: hours,
      days_per_month: days,
      quantity: qty,
      voltage: volts,
      circuit_id: state.circuitId,
      savedId: null,
    };
    state.items.push(item);
    $("customForm").reset();
    $("cVolts").value = String(circuitVolts());
    $("cDays").value = "30";
    $("cQty").value = "1";
    $("customForm").hidden = true;
    refresh();
  });
}

/** Highlight the field that failed so the message is easy to act on. */
function describeFieldError(id) {
  const node = $(id);
  if (!node) return;
  node.classList.add("field-error");
  node.focus();
  node.select?.();
  setTimeout(() => node.classList.remove("field-error"), 2000);
}

async function andThenClearSaved() {
  if (!authToken) {
    writeGuestItems([]);
    $("saveNote").textContent = t("saved.empty");
    toast(t("toast.cleared"));
    loadSaved();
    return;
  }
  try {
    await api("/household/appliances", { method: "PUT", body: { appliances: [] } });
    $("saveNote").textContent = t("toast.cleared");
    toast(t("toast.cleared"));
  } catch (error) {
    toast(t("toast.clearFailed", { msg: error.message }), true);
  }
}

document.addEventListener("DOMContentLoaded", () => {
  initAuth();
  restoreSession().finally(() => boot()).catch((error) => {
    console.error(error);
    toast(t("toast.bootFailed", { msg: error.message }), true);
  });
});
