"""
VoltSpace - Desktop frontend (Flet)   See the unseen power.

Member A's design; the numbers come from the FastAPI backend, not from this file.

    1) start the server    ->  run_app.bat   (from the repo root)
    2) start the desktop   ->  run_app.bat --flet

Every figure on screen is produced by the backend:

  appliances   /household/appliances      (stored in SQLite or Supabase)
  usage, bill  /household/dashboard       (consumption + bill + recommendations)
  circuit load /calculate/load            (only the appliances marked "used at the same time")
  catalogue    /appliances/presets
  tariff       /tariffs                   (read-only: rates live in the backend)

So the desktop window, the web page and the API docs always show the same numbers.

Only two things are local: the icon of each appliance and the "used at the same time"
switch. Those are interface preferences, not data. They live in desktop_prefs.json.

Backend location: VOLTSPACE_API (default http://127.0.0.1:8000).

Optional assets (used when present):
  assets/fonts/CormorantGaramond-Bold.ttf, assets/fonts/RozhaOne-Regular.ttf
  assets/plug_safe.png, plug_moderate.png, plug_danger.png, assets/profile.png
"""
import json
import os
import time
import urllib.error
import urllib.request

import flet as ft

W, H = 414, 896

YELLOW = "#FFC61A"
NAVY = "#0A0047"
CARD = "#0A0047"       # colour block
DARK = "#0A0B0E"       # background
WHITE = "#FFF4EA"
GREEN = "#2ECC71"
ORANGE = "#F39C12"
RED = "#E74C3C"

BODY_FONT_FILE = "assets/fonts/CormorantGaramond-Bold.ttf"
LOGO_FONT_FILE = "assets/fonts/RozhaOne-Regular.ttf"
FONTS = {}
if os.path.exists(BODY_FONT_FILE):
    FONTS["Cormorant"] = "fonts/CormorantGaramond-Bold.ttf"
if os.path.exists(LOGO_FONT_FILE):
    FONTS["Logo"] = "fonts/RozhaOne-Regular.ttf"
BODY = "Cormorant" if "Cormorant" in FONTS else None
LOGO = "Logo" if "Logo" in FONTS else None

ICONS = getattr(ft, "Icons", None) or getattr(ft, "icons")

# ==================================================================
# 資料層：所有數字都來自後端（這一層原本是前端自己算）
# ==================================================================
API = os.environ.get("VOLTSPACE_API", "http://127.0.0.1:8000").rstrip("/")

# The signed-in account's bearer token lives on each Store instance (one per page/session),
# never in a module global: Flet web serves several visitors from one Python process.
# It is remembered in the CLIENT's SharedPreferences (this browser/device), not in the
# server-side prefs file.
#
# Guest appliances live in this browser/device only too. Filled in main(): prefs is the
# client storage service, page lets async writes be scheduled.
CLIENT = {"prefs": None, "page": None}
GUEST_KEY = "voltspace.guest.v1"
TOKEN_KEY = "voltspace.token.v1"
GUEST_CIRCUITS_KEY = "voltspace.circuits.v1"


def _persist_token(store):
    """Remember/forget the session token in this browser's SharedPreferences only."""

    prefs = CLIENT.get("prefs")
    page = CLIENT.get("page")
    if prefs is None or page is None:
        return
    value = store.token

    async def _write():
        try:
            if value:
                await prefs.set(TOKEN_KEY, value)
            else:
                await prefs.remove(TOKEN_KEY)
        except Exception:
            pass

    try:
        page.run_task(_write)
    except Exception:
        pass


async def _restore_session(app):
    """Read this browser's token, then the guest list if signed out."""

    prefs = CLIENT.get("prefs")
    token = None
    if prefs is not None:
        try:
            token = await prefs.get(TOKEN_KEY)
        except Exception:
            token = None
    if token:
        app.store.token = str(token)
        app.store.reload()
        app.rebuild()
    await _load_guest(app)


def _guest_prefs_write(store, items, circuits):
    """Write the guest list + circuits to this browser's storage (best effort)."""

    prefs = CLIENT.get("prefs")
    page = CLIENT.get("page")
    if prefs is None or page is None:
        return
    items_payload = json.dumps(items, ensure_ascii=False)
    circuits_payload = json.dumps(circuits, ensure_ascii=False)

    async def _write():
        try:
            await prefs.set(GUEST_KEY, items_payload)
            await prefs.set(GUEST_CIRCUITS_KEY, circuits_payload)
        except Exception:
            pass

    try:
        page.run_task(_write)
    except Exception:
        pass


def _persist_guest_circuits(store):
    """Remember only the guest circuits in this browser."""

    items = [{k: v for k, v in a.items() if k != "kwh"} for a in store.st["appliances"]]
    _guest_prefs_write(store, items, store.st.get("circuits") or [])


def ensure_guest_circuits(items, circuits):
    """Keep a guest's browser items and circuits consistent (same rule as the backend).

    Old visitors saved appliances with no circuit at all: those are grouped by voltage
    (15 A each). A visitor with no data gets one 110 V / 15 A circuit.
    """

    circuits = [
        dict(c) for c in (circuits or [])
        if isinstance(c, dict) and c.get("id") is not None
    ]
    items = [dict(a) for a in (items or []) if isinstance(a, dict)]
    next_id = max((int(c.get("id") or 0) for c in circuits), default=0) + 1

    def selectable():
        return [c for c in circuits if not c.get("is_main")]

    def new_circuit(name, amps, voltage):
        nonlocal next_id
        circuit = {
            "id": next_id, "name": name, "amps": float(amps),
            "voltage": float(voltage), "is_main": False,
        }
        next_id += 1
        circuits.append(circuit)
        return circuit

    if not selectable():
        voltages = sorted({float(a.get("voltage") or 110) for a in items})
        if not circuits:
            values = voltages or [110.0]
            for voltage in values:
                name = "Default circuit" if len(values) == 1 else f"Default circuit {voltage:g} V"
                new_circuit(name, 15, voltage)
        else:
            new_circuit("Default circuit", 15, 110)

    for item in items:
        voltage = float(item.get("voltage") or 110)
        circuit = next((c for c in selectable() if c.get("id") == item.get("circuit_id")), None)
        if circuit is None or abs(float(circuit.get("voltage") or 0) - voltage) > 0.01:
            circuit = next(
                (c for c in selectable() if abs(float(c.get("voltage") or 0) - voltage) < 0.01),
                None,
            ) or new_circuit(f"Default circuit {voltage:g} V", 15, voltage)
        item["circuit_id"] = circuit["id"]
        item["voltage"] = float(circuit["voltage"])
    return items, circuits


def _persist_guest(store):
    """Write the guest list (and its circuits) to this browser only - no server call."""

    items = [{k: v for k, v in a.items() if k != "kwh"} for a in store.st["appliances"]]
    _guest_prefs_write(store, items, store.st.get("circuits") or [])


async def _load_guest(app):
    """Restore the browser-local guest circuits and list at start (signed-out users only)."""

    if app.store.token:
        return
    prefs = CLIENT.get("prefs")
    if prefs is None:
        return
    try:
        raw = await prefs.get(GUEST_KEY)
        raw_circuits = await prefs.get(GUEST_CIRCUITS_KEY)
    except Exception:
        return
    items = []
    circuits = []
    for text, kind in ((raw, "items"), (raw_circuits, "circuits")):
        if not text:
            continue
        try:
            parsed = json.loads(text)
        except ValueError:
            continue
        if isinstance(parsed, list):
            if kind == "items":
                items = parsed
            else:
                circuits = parsed

    items, circuits = ensure_guest_circuits(items, circuits)
    if raw or raw_circuits:
        # Old items had no circuit (or the list was normalised): write the migration back.
        prefs_payload = json.dumps([
            {k: v for k, v in a.items() if k != "kwh"} for a in items
        ], ensure_ascii=False)
        circuits_payload = json.dumps(circuits, ensure_ascii=False)
        page = CLIENT.get("page")
        if page is not None:
            async def _write():
                try:
                    await prefs.set(GUEST_KEY, prefs_payload)
                    await prefs.set(GUEST_CIRCUITS_KEY, circuits_payload)
                except Exception:
                    pass
            try:
                page.run_task(_write)
            except Exception:
                pass

    app.store.st["circuits"] = circuits
    app.store.st["appliances"] = items
    if items:
        app.store._recalculate()
    # Even an empty guest has a default circuit now, so redraw to show the circuit list and
    # the whole-house line.
    app.rebuild()


def _logout(app):
    """Forget the account, show the guest list again."""

    app.store.store_token("")
    app.store.st["appliances"] = []
    app.store.st["circuits"] = []
    app.store.st["focus_circuit_id"] = None
    app.store.reload()
    app.history.clear()
    app.go("home")
    page = CLIENT.get("page")
    if page is not None:
        try:
            page.run_task(_load_guest, app)
        except Exception:
            pass

# 圖示與「是否同時使用」是介面偏好，不是資料，所以留在本機。
PREFS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "desktop_prefs.json")


class ApiError(RuntimeError):
    """The backend refused the request or could not be reached."""


# The catalogue and the tariff table change only when the backend is redeployed, so a
# cached copy keeps the Flet service from shouting six requests at the API per start.
CATALOGUE_TTL = 3600
RETRY_CODES = {429, 500, 502, 503, 504}
RETRY_ATTEMPTS = 3
RETRY_DELAY = 0.6


def request(path, *, method="GET", payload=None, timeout=25, token=None):
    """Minimal JSON client. urllib keeps Flet dependency-free.

    A platform edge can answer 429 while a service is cold or after a burst of requests
    (nothing in this project emits 429 - it only returns validation_error, invalid_value,
    appliance_not_found and storage_error). Those are transient, so retry briefly instead of
    reporting "the backend is unreachable" to the user.
    """

    data = None if payload is None else json.dumps(payload).encode("utf-8")
    last_error = None

    for attempt in range(RETRY_ATTEMPTS):
        req = urllib.request.Request(
            f"{API}{path}",
            data=data,
            method=method,
            headers={
                "Content-Type": "application/json",
                **({"Authorization": f"Bearer {token}"} if token else {}),
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as response:
                body = response.read().decode("utf-8")
            return json.loads(body) if body else None
        except urllib.error.HTTPError as error:
            if error.code in RETRY_CODES and attempt < RETRY_ATTEMPTS - 1:
                delay = RETRY_DELAY * (attempt + 1)
                try:
                    delay = max(delay, float(error.headers.get("Retry-After") or 0))
                except (TypeError, ValueError):
                    pass
                time.sleep(min(delay, 5.0))
                last_error = error
                continue
            raw = error.read().decode("utf-8", "replace")
            try:
                detail = json.loads(raw)
            except ValueError:
                raise ApiError(f"HTTP {error.code} from {path}") from error
            message = detail.get("message") or f"HTTP {error.code}"
            field = detail.get("field")
            raise ApiError(f"{message}" + (f" ({field})" if field else "")) from error
        except urllib.error.URLError as error:
            raise ApiError(f"cannot reach {API} - start the backend first ({error.reason})") from error

    raise ApiError(f"HTTP {last_error.code} from {path} (after {RETRY_ATTEMPTS} attempts)")


def _icon(name):
    return getattr(ICONS, name, ICONS.POWER)


ICON_MAP = {
    "air_conditioner": _icon("AC_UNIT"),
    "refrigerator": _icon("KITCHEN"),
    "washing_machine": _icon("LOCAL_LAUNDRY_SERVICE"),
    "microwave": _icon("MICROWAVE"),
    "hair_dryer": _icon("AIR"),
    "tv": _icon("TV"),
    "electric_fan": _icon("TOYS"),
    "desktop_computer": _icon("POWER"),
    "lighting": _icon("LIGHTBULB_OUTLINE"),
    "rice_cooker": _icon("KITCHEN"),
    "electric_water_heater": _icon("POWER"),
    "electric_heater": _icon("POWER"),
    "custom": ICONS.POWER,
}

# 後端 verdict -> 這個介面使用的三種顏色 / 中性用語（不寫「安全」）
VERDICT_UI = {
    "safe": "safe",
    "near_limit": "near",
    "over_limit": "over",
    "no_limit": "none",
}
STATUS_LABEL = {
    "safe": "WITHIN MARGIN",
    "near": "NEAR LIMIT",
    "over": "OVER LIMIT",
    "none": "NO LIMIT SET",
}
STATUS_COLOR = {"safe": GREEN, "near": ORANGE, "over": RED, "none": "#888888"}

# 由 Store.reload() 從 /appliances/presets 填入：(顯示名稱, key, 瓦數, 每日時數)
PRESETS = []
# preset key -> nameplate voltage (110 / 220), filled from /appliances/presets
PRESET_VOLTAGE = {}
# 由 Store.reload() 填入：名稱（中英）-> preset key，用來決定圖示
NAME_INDEX = {}


def guess_icon(name):
    return NAME_INDEX.get(str(name).strip().lower(), "custom")


def icon_of(a):
    return ICON_MAP.get(a.get("icon") or "custom", ICONS.POWER)


# ------------------------------------------------------------------ 純呈現輔助
def kwh_of(a):
    """Per-appliance monthly kWh, as computed by the backend."""
    return a.get("kwh") or 0.0


def total_kwh(st):
    return st.get("total_kwh") or 0.0


def bill_of(st, kwh=None):
    return st.get("bill") or 0.0


def cost_breakdown(st):
    """(bill, total kWh, [(appliance, kWh, cost)]) - cost is the bill's share."""
    tk = total_kwh(st)
    bill = bill_of(st)
    rows = []
    for a in st["appliances"]:
        k = kwh_of(a)
        rows.append((a, k, bill * k / tk if tk else 0.0))
    return bill, tk, rows


def safety_for(load):
    """(percent of limit used, ui key, watts in use, limit watts) for one load dict."""
    load = load or {}
    key = VERDICT_UI.get(load.get("verdict") or "no_limit", "none")
    used = load.get("total_power_watts") or 0.0
    limit = load.get("limit_watts") or 0.0
    pct = (used / limit * 100.0) if limit else 0.0
    return pct, key, used, limit


def safety_of(st):
    """The backend's automatic focus: the main switch, or the circuit nearest its limit."""
    return safety_for(st.get("load") or {})


def focused_load(st):
    """What Home's big figure shows: the circuit the user picked, or the automatic one."""

    focus = st.get("focus_circuit_id")
    if focus is None:
        return st.get("load") or {}
    circuit = next(
        (c for c in (st.get("circuits") or []) if c.get("id") == focus), None
    )
    if circuit is None:
        return st.get("load") or {}
    if circuit.get("is_main"):
        return (st.get("whole_house") or {}).get("main") or {}
    return next(
        (
            load for load in (st.get("circuit_loads") or [])
            if load.get("circuit_id") == focus
        ),
        {},
    )


def load_line(used, limit):
    if not limit:
        return f"{used:,.0f} W (no circuit limit set)"
    return f"{used:,.0f} W / {limit:,.0f} W  ({used / limit * 100:.0f}% of limit)"


def record_safety(st):
    """Log a line when the backend's verdict changes. Never claims safety."""
    load = st.get("load") or {}
    key = VERDICT_UI.get(load.get("verdict") or "no_limit", "none")
    if st.get("last_status") is None:
        st["last_status"] = key
        return
    if key != st["last_status"]:
        used = load.get("total_power_watts") or 0.0
        limit = load.get("limit_watts") or 0.0
        st["logs"].insert(0, {
            "time": time.strftime("%Y-%m-%d %H:%M"),
            "status": key,
            "pct": round(used / limit * 100) if limit else None,
            "detail": load_line(used, limit),
        })
        st["logs"] = st["logs"][:50]
    st["last_status"] = key


def make_suggestions(st):
    if st.get("error"):
        return [f"Backend unreachable: {st['error']}"]
    if not st["appliances"]:
        return ["Add your appliances first, then VoltSpace can give you suggestions."]
    recs = st.get("recs") or []
    if not recs:
        return ["No suggestions right now - your usage looks typical for these appliances."]
    tips = []
    for r in recs[:6]:
        title = r.get("title_en") or r.get("title_zh") or ""
        body = r.get("suggestion_en") or r.get("suggestion_zh") or ""
        line = f"{title}\n{body}"
        saving = r.get("estimated_monthly_saving_twd") or 0
        if saving:
            line += f"\nSave about NT$ {saving:,.0f} / month"
        tips.append(line)
    return tips


def product_tips(st):
    """Product advice from /product-recommendations, one line per product."""

    rows = st.get("products") or []
    if not rows:
        return []
    lines = []
    for item in rows[:4]:
        name = " ".join(
            part for part in (item.get("brand"), item.get("product_name")) if part
        ).strip() or "Suggested product"
        saving = item.get("estimated_savings_cost")
        money = f"Save about NT$ {saving:,.0f} / month" if saving else "Lower power draw"
        price = item.get("price")
        price_line = f"NT$ {price:,.0f}" if price else ""
        lines.append(f"{name}\nFor your {item.get('appliance') or 'appliance'}: {money}"
                     + (f"\n{price_line}" if price_line else ""))
    return lines


def default_state():
    return {
        "appliances": [],
        "circuits": [],
        "circuit_loads": [],
        "whole_house": {},
        "focus_circuit_id": None,
        "amps": 15.0,
        "volts": 110.0,
        "plan_id": None,
        "plan_name": "",
        "season": "",
        "rate": None,
        "bill": 0.0,
        "total_kwh": 0.0,
        "load": {},
        "recs": [],
        "products": [],
        "error": None,
        "logs": [],
        "last_status": None,
    }


def to_api(a):
    """UI appliance -> ApplianceIn (no icon / on: those are local only)."""
    payload = {
        "name": a["name"],
        "power_watts": a["watts"],
        "hours_per_day": a["hours"],
        "days_per_month": a["days"],
        "quantity": 1,
    }
    # Baseline plus exceptions: a month where the AC ran all weekend is not the same as
    # one where it ran its usual hours every day.
    if a.get("extra_hours"):
        payload["extra_hours"] = float(a["extra_hours"])
    if a.get("overrides"):
        payload["overrides"] = [
            {"date": entry["date"], "hours": float(entry["hours"])}
            for entry in a["overrides"]
        ]
    # Voltage belongs to the appliance. Without it the backend falls back to the circuit
    # voltage, which made a 220 V air conditioner look like a 110 V one (twice the current).
    if a.get("voltage"):
        payload["voltage"] = float(a["voltage"])
    if a.get("circuit_id"):
        payload["circuit_id"] = int(a["circuit_id"])
    return payload


def voltage_mismatch(appliance_volts, circuit_volts):
    """Refuse an appliance whose voltage differs from the circuit being checked.

    Load checks describe one circuit, so adding 110 V and 220 V appliances together would
    add currents that were computed at different voltages. Changing Settings -> Circuit
    voltage is the way to check the other circuit.
    """
    if appliance_volts is None or circuit_volts is None:
        return None
    appliance, circuit = float(appliance_volts), float(circuit_volts)
    if abs(appliance - circuit) < 0.01:
        return None
    return (
        f"{appliance:g} V is not the circuit voltage ({circuit:g} V). "
        "This appliance can't be added to that circuit. Pick a circuit with "
        f"{appliance:g} V, or add one in Settings -> Circuits first."
    )


class Store:
    """The backend's saved household, plus the local interface preferences."""

    def __init__(self, prefs_path=None, token=""):
        # Resolved here, not as a default argument: a default would bind the module
        # constant at import time and ignore later overrides (tests, packaged builds).
        self.path = prefs_path or PREFS_FILE
        self.prefs = {}
        self.token = token or ""
        self.st = default_state()
        self._read_prefs()
        self.load_token()      # drop any legacy server-side token before loading
        self.reload()

    # --- local preferences -------------------------------------------------
    def _read_prefs(self):
        try:
            with open(self.path, encoding="utf-8") as handle:
                loaded = json.load(handle)
            if isinstance(loaded, dict):
                self.prefs = loaded
        except Exception:
            self.prefs = {}

    def _remember_cached(self, name, value):
        """Store a catalogue/tariff snapshot with the time it was fetched."""

        cached = dict(self.prefs.get("cached") or {})
        cached[name] = value
        fetched = dict(self.prefs.get("fetched_at") or {})
        fetched[name] = time.time()
        self.prefs["cached"] = cached
        self.prefs["fetched_at"] = fetched
        self._write_prefs()

    def _write_prefs(self):
        try:
            with open(self.path, "w", encoding="utf-8") as handle:
                json.dump(self.prefs, handle, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def load_token(self):
        """Drop the legacy server-side token; sessions are restored from the browser now.

        Older builds wrote ``auth_token`` into desktop_prefs.json, which is shared by every
        visitor of the hosted Flet page. That is why a visitor appeared already logged in.
        """

        if "auth_token" in self.prefs:
            self.prefs.pop("auth_token", None)
            self._write_prefs()
        return bool(self.token)

    def store_token(self, token):
        self.token = token or ""
        _persist_token(self)

    def has_account(self):
        return bool(self.token)

    def remember(self, name, icon=None, on=None):
        entry = self.prefs.setdefault(str(name).strip().lower(), {})
        if icon:
            entry["icon"] = icon
        if on is not None:
            entry["on"] = bool(on)
        self._write_prefs()

    # --- backend ----------------------------------------------------------
    def reload(self):
        """Load the catalogue, the plan and the household - each independently.

        They used to share one try block, so a single 429 discarded all three and left the
        app showing "NO LIMIT SET" with no appliances. Now a failure only loses its own
        piece, and the catalogue/plan fall back to the last good copy cached on disk.
        """

        st = self.st
        st["error"] = None
        cached = self.prefs.get("cached") or {}
        fetched_at = self.prefs.get("fetched_at") or {}
        now = time.time()

        def fresh(name):
            """A cached copy younger than CATALOGUE_TTL seconds is good enough."""

            stored = fetched_at.get(name)
            return (
                cached.get(name) is not None
                and isinstance(stored, (int, float))
                and now - stored < CATALOGUE_TTL
            )

        if fresh("presets"):
            presets = cached["presets"]
        else:
            try:
                presets = request("/appliances/presets", token=self.token)
                self._remember_cached("presets", presets)
            except ApiError as error:
                presets = cached.get("presets")
                st["error"] = str(error)

        if fresh("tariffs"):
            tariffs = cached["tariffs"]
        else:
            try:
                tariffs = request("/tariffs", token=self.token)
                self._remember_cached("tariffs", tariffs)
            except ApiError as error:
                tariffs = cached.get("tariffs")
                st["error"] = st["error"] or str(error)

        circuits = None
        if self.token:
            try:
                circuits = request("/household/circuits", token=self.token).get("circuits") or []
            except ApiError as error:
                circuits = []
                st["error"] = st["error"] or str(error)

        saved = None
        if self.token:
            try:
                saved = request("/household/appliances", token=self.token)
            except ApiError as error:
                saved = {"appliances": []}
                st["error"] = st["error"] or str(error)
        # Signed out: keep whatever the guest list currently is (loaded from the browser
        # by _load_guest). Never read the server's shared anonymous household.

        if presets:
            PRESETS[:] = [
                (p["name_en"], p["key"], p["power_watts"], p["hours_per_day"])
                for p in presets["presets"]
            ]
            PRESET_VOLTAGE.clear()
            for p in presets["presets"]:
                if p.get("voltage"):
                    PRESET_VOLTAGE[str(p["key"])] = float(p["voltage"])
            NAME_INDEX.clear()
            for p in presets["presets"]:
                NAME_INDEX[str(p["name_en"]).lower()] = p["key"]
                NAME_INDEX[str(p["name_zh"]).lower()] = p["key"]

            if not st.get("amps"):
                st["amps"] = float(presets["default_circuit_amps"])
            if not st.get("volts"):
                st["volts"] = float(presets["default_voltage"])

        if tariffs:
            if not st.get("plan_id"):
                st["plan_id"] = tariffs["default_plan_id"]
            st["plan_name"] = next(
                (p["name_en"] for p in tariffs["plans"] if p["id"] == st["plan_id"]),
                st["plan_id"],
            )

        if saved is not None:
            st["appliances"] = [
                {
                    "id": row["id"],
                    "name": row["name"],
                    "icon": self.prefs.get(str(row["name"]).lower(), {}).get("icon")
                    or guess_icon(row["name"]),
                    "watts": row["power_watts"],
                    "hours": row["hours_per_day"],
                    "days": row["days_per_month"],
                    "voltage": row.get("voltage"),
                    "circuit_id": row.get("circuit_id"),
                    "on": self.prefs.get(str(row["name"]).lower(), {}).get("on", True),
                    "extra_hours": row.get("extra_hours") or 0.0,
                    "overrides": row.get("overrides") or [],
                    "kwh": 0.0,
                }
                for row in saved["appliances"]
            ]
        if circuits is not None:
            st["circuits"] = circuits
        self._recalculate()

    def _recalculate(self):
        """One dashboard call for usage/bill/advice, one multi-circuit load call."""

        st = self.st
        if not st["appliances"]:
            st["bill"], st["total_kwh"], st["load"], st["recs"], st["rate"] = 0.0, 0.0, {}, [], None
            st["products"] = []
            st["circuit_loads"] = []
            st["whole_house"] = {}
            return
        circuits = [
            c for c in (st.get("circuits") or []) if c.get("id") is not None
        ]
        first = next((c for c in circuits if not c.get("is_main")), None) or (
            circuits[0] if circuits else None
        )
        payload = {
            "appliances": [to_api(a) for a in st["appliances"]],
            "load_limit_amps": float(first.get("amps") or 15.0) if first else float(st.get("amps") or 15.0),
            "voltage": float(first.get("voltage") or 110.0) if first else float(st.get("volts") or 110.0),
            "safety_margin": 0.8,
            "include_recommendations": True,
            "max_recommendations": 6,
        }
        if st.get("plan_id"):
            payload["plan_id"] = st["plan_id"]
        try:
            dash = request("/household/dashboard", method="POST", payload=payload, token=self.token)
            marked = [to_api(a) for a in st["appliances"] if a.get("on")]
            loads = request(
                "/calculate/loads",
                method="POST",
                token=self.token,
                payload={
                    "circuits": [
                        {
                            "id": c.get("id"),
                            "name": c.get("name") or "Circuit",
                            "amps": float(c.get("amps") or 0),
                            "voltage": float(c.get("voltage") or 0),
                            "is_main": bool(c.get("is_main")),
                        }
                        for c in circuits
                    ],
                    "appliances": marked or [to_api(a) for a in st["appliances"]],
                    "safety_margin": 0.8,
                },
            )
        except ApiError as error:
            st["error"] = str(error)
            return

        st["bill"] = dash["bill"]["total_amount"]
        st["total_kwh"] = dash["consumption"]["total_monthly_kwh"]
        st["season"] = dash["bill"].get("season_label_en") or ""
        st["rate"] = dash["summary"].get("effective_rate_per_kwh")
        for appliance, row in zip(st["appliances"], dash["consumption"]["appliances"]):
            appliance["kwh"] = row["monthly_kwh"]
        st["circuit_loads"] = loads.get("circuits") or []
        st["whole_house"] = loads.get("whole_house") or {}
        # Home's big figure: the main switch if one is set, otherwise the circuit nearest
        # its limit. The whole-house total is shown as its own line.
        main = (st["whole_house"] or {}).get("main")
        if main:
            st["load"] = main
        else:
            ranked = [c for c in st["circuit_loads"] if c.get("appliance_count")]
            st["load"] = max(
                ranked, key=lambda c: c.get("usage_percent_of_limit") or 0.0, default={}
            )
        if st.get("focus_circuit_id") is not None and not any(
            c.get("id") == st.get("focus_circuit_id") for c in circuits
        ):
            st["focus_circuit_id"] = None
        st["recs"] = (dash.get("recommendations") or {}).get("recommendations") or []
        record_safety(st)
        # Product advice is only shown on the Suggestion screen; fetching it here made
        # every save wait ~1.3 s for nothing.
        st["products"] = []

    def _load_products(self):
        """Product advice from /product-recommendations, if any.

        Run after the household is loaded, so the request carries real appliances.
        An empty catalogue (or no Supabase) just means no product cards - never an error.
        """

        st = self.st
        try:
            answer = request(
                "/product-recommendations",
                method="POST",
                token=self.token,
                payload={
                    "appliances": [to_api(a) for a in st["appliances"]],
                    **({"plan_id": st["plan_id"]} if st.get("plan_id") else {}),
                },
            )
            st["products"] = answer.get("recommendations") or []
        except ApiError:
            st["products"] = []

    # --- actions ----------------------------------------------------------
    def save(self):
        """Replace the stored list with what the UI currently holds."""
        if not self.token:
            # Recalculate before persisting: without this the Home screen kept showing the
            # old Safety Status after "Clear all data" or "Load sample appliances".
            self._recalculate()
            _persist_guest(self)
            return True
        try:
            request(
                "/household/appliances",
                method="PUT",
                token=self.token,
                payload={"appliances": [to_api(a) for a in self.st["appliances"]]},
            )
        except ApiError as error:
            self.st["error"] = str(error)
            return False
        self.reload()
        return True

    def load_sample(self):
        # Sample rows go on a circuit of their own voltage (the 220 V air conditioner is
        # skipped when only a 110 V circuit exists).
        circuits = [
            c for c in (self.st.get("circuits") or [])
            if not c.get("is_main") and c.get("id") is not None
        ]

        def matching_for(value):
            return [
                p for p in PRESETS
                if abs(float(PRESET_VOLTAGE.get(p[1], value)) - value) < 0.01
            ]

        circuit = next(
            (c for c in circuits if matching_for(float(c.get("voltage") or 0))),
            circuits[0] if circuits else None,
        )
        target = float(circuit.get("voltage") or 0) if circuit else float(self.st.get("volts") or 110.0)
        matching = matching_for(target)[:5]
        self.st["appliances"] = []
        for index, (name, key, watts, hours) in enumerate(matching, start=1):
            row = {
                "id": index, "name": name, "icon": key, "watts": watts, "hours": hours,
                "days": 30, "on": True, "voltage": PRESET_VOLTAGE.get(key, target), "kwh": 0.0,
            }
            if circuit:
                row["circuit_id"] = circuit.get("id")
            self.st["appliances"].append(row)
        if not self.token:
            # Guest list: recompute locally from the backend and save to this browser.
            self._recalculate()
            _persist_guest(self)
            return
        self.save()

    def clear(self):
        self.st["appliances"] = []
        self.save()
        self.st["logs"] = []
        self.st["last_status"] = None


# ==================================================================
# UI 小工具
# ==================================================================
def viewport(page, fallback_w=None, fallback_h=None):
    """The frame to draw in: the design size, shrunk to the real viewport.

    A phone browser is narrower and shorter than the 414x896 design frame (an iPhone
    reports about 390x700 CSS pixels once the browser chrome is subtracted). Drawing a
    fixed larger frame clipped the right-hand column and pushed the bottom navigation
    off-screen, so every screen is built into this instead.
    """

    width = getattr(page, "width", None) or fallback_w or W
    height = getattr(page, "height", None) or fallback_h or H
    # Never grow beyond the design frame; a wide desktop window gets the phone layout.
    return int(min(width, W)), int(min(height, H))


def give_ink(node):
    """Turn on ripple feedback for every Container that can be tapped.

    Cards, preset chips, function cells and the bottom navigation were plain Containers
    with on_click, so they gave no visual feedback. One pass over the finished tree keeps
    every helper unchanged and guarantees none is missed.
    """

    if isinstance(node, ft.Container) and node.on_click is not None:
        node.ink = True
    for attribute in ("controls", "content"):
        child = getattr(node, attribute, None)
        if isinstance(child, list):
            for item in child:
                give_ink(item)
        elif child is not None and not isinstance(child, (str, int, float)):
            give_ink(child)


def warm_up(timeout=None):
    """Poll /health until the backend answers, so the first real load is not a burst.

    A cold platform answers the sixth request with 429 but answers /health immediately;
    waiting here turns that into a normal start. Returns True when the backend answered.

    The wait is bounded (VOLTSPACE_WAIT seconds, default 20) and every failure is ignored:
    an unreachable backend must still reach the screens, where the error is visible.
    """

    if timeout is None:
        try:
            timeout = float(os.environ.get("VOLTSPACE_WAIT", "20"))
        except ValueError:
            timeout = 20.0
    deadline = time.time() + max(timeout, 0.0)
    while True:
        try:
            answer = request("/health", timeout=10)
            if isinstance(answer, dict) and answer.get("status") == "ok":
                return True
        except Exception:      # noqa: BLE001 - a probe must never break startup
            pass
        if time.time() >= deadline:
            return False
        time.sleep(1.0)


def radius(tl=0, tr=0, bl=0, br=0):
    return ft.BorderRadius(top_left=tl, top_right=tr, bottom_left=bl, bottom_right=br)


def pad(left=0, top=0, right=0, bottom=0):
    return ft.Padding(left=left, top=top, right=right, bottom=bottom)


def center():
    return ft.Alignment(0, 0)


def txt(value, size=16, color=WHITE, bold=False, font=BODY, italic=False, align=None):
    return ft.Text(
        value, size=size, color=color,
        weight=ft.FontWeight.BOLD if bold else ft.FontWeight.NORMAL,
        font_family=font, italic=italic, text_align=align,
    )


def circle(icon, size, bg, fg, icon_size):
    return ft.Container(
        content=ft.Icon(icon, color=fg, size=icon_size),
        width=size, height=size, border_radius=size / 2, bgcolor=bg, alignment=center(),
    )


def logo(color=WHITE):
    return ft.Column(
        [txt("Volt", 20, color, True, LOGO, True), txt("Space", 20, color, True, LOGO, True)],
        spacing=0, tight=True,
    )


def button(label, on_click, bg=YELLOW, fg=NAVY, height=50):
    face = ft.Container(
        content=txt(label, 20, fg, True),
        alignment=center(),
        height=height,
        bgcolor=bg,
        border_radius=height / 2,
        ink=True,
        scale=ft.Scale(1.0),
        animate_scale=ft.Animation(
            120,
            ft.AnimationCurve.EASE_OUT,
        ),
    )

    def press(e):
        face.scale = ft.Scale(1.05)
        face.update()

    def release(e):
        face.scale = ft.Scale(1.0)
        face.update()

    return ft.GestureDetector(
        content=face,
        on_tap_down=press,
        on_tap_up=release,
        on_tap_cancel=release,
        on_tap=on_click,
    )


def field(label, value="", number=False, disabled=False, width=None):
    return ft.TextField(
        label=label,
        value="" if value is None else str(value),
        keyboard_type=ft.KeyboardType.NUMBER if number else ft.KeyboardType.TEXT,
        bgcolor=WHITE, filled=True, border=ft.InputBorder.NONE, border_radius=14,
        color=NAVY, cursor_color=NAVY, disabled=disabled, width=width,
        label_style=ft.TextStyle(color=NAVY, size=14, font_family=BODY, weight=ft.FontWeight.BOLD),
        text_style=ft.TextStyle(color=NAVY, size=18, font_family=BODY, weight=ft.FontWeight.BOLD),
    )


def parse_num(s, lo, hi):
    try:
        v = float(str(s).strip())
    except Exception:
        return None
    return v if lo <= v <= hi else None


def fmt_hours(h):
    return f"{h:g}"


# ==================================================================
# 共用版面
# ==================================================================
def bottom_nav(app):
    items = []
    for key, label, icon in [
        ("home", "Home", ICONS.HOME),
        ("logs", "Safety Logs", ICONS.VERIFIED_USER),
        ("appliances", "My appliances", ICONS.BOLT),
        ("settings", "Settings", ICONS.SETTINGS),
    ]:
        items.append(ft.Container(
            content=ft.Column([ft.Icon(icon, color=NAVY, size=38), txt(label, 15, NAVY, True)],
                              spacing=0, horizontal_alignment=ft.CrossAxisAlignment.CENTER),
            on_click=lambda e, k=key: app.go(k),
        ))
    return ft.Container(
        content=ft.Row(items, alignment=ft.MainAxisAlignment.SPACE_AROUND),
        height=100, bgcolor=YELLOW, border_radius=radius(tl=30, tr=30), padding=pad(left=5, right=5, top=8),
    )


def yellow_header(app, title, size=40, back=None):
    """Yellow title bar with a tappable back arrow on the left.

    Previously the arrow was an absolutely positioned Container with no width/height inside
    a Stack, and the title Container (left=0/right=0/top=0/bottom=0) was drawn on top of it -
    so the arrow had no visible target and swallowed no taps. A Row gives it a real 56x56
    hit rectangle that sits above the title.
    """

    arrow = ft.Container(
        content=ft.Icon(ICONS.ARROW_BACK, color=NAVY, size=30),
        width=56, height=56, border_radius=28,
        alignment=center(), ink=True, tooltip="Back",
        on_click=lambda e: app.back(),
    )
    return ft.Container(
        content=ft.Row(
            [
                arrow,
                ft.Container(
                    content=txt(title, size, NAVY, True, align=ft.TextAlign.CENTER),
                    expand=True, alignment=center(),
                ),
                ft.Container(width=56, height=56),   # keeps the title optically centred
            ],
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        ),
        height=125, bgcolor=YELLOW, border_radius=radius(bl=30, br=30),
        padding=pad(left=8, right=8),
    )


def scroll_body(controls, left=42, right=42, top=30, spacing=14):
    return ft.Container(
        content=ft.Column(controls, spacing=spacing, scroll=ft.ScrollMode.AUTO),
        padding=pad(left=left, right=right, top=top, bottom=10), expand=True,
    )


# ==================================================================
# Home
# ==================================================================
SEARCH_INDEX = {
    "cost": ["cost", "estimation", "bill", "price", "電費"],
    "load": ["load", "24", "profile"],
    "suggest": ["suggest", "tip", "建議"],
    "guide": ["guide", "help", "說明"],
    "appliances": ["appliance", "device", "家電"],
    "logs": ["safety", "log", "安全"],
    "settings": ["setting", "tariff", "breaker", "設定"],
}


def home_header(app):
    def do_search(e):
        q = (e.control.value or "").strip().lower()
        for target, words in SEARCH_INDEX.items():
            if q and any(w in q or q in w for w in words):
                app.go(target)
                return
        e.control.value = ""
        e.control.hint_text = "No match, try 'cost'"
        app.page.update()

    sf = ft.TextField(
        hint_text="Search functions...",
        hint_style=ft.TextStyle(color=NAVY, size=16, font_family=BODY, weight=ft.FontWeight.BOLD),
        text_style=ft.TextStyle(color=NAVY, size=16, font_family=BODY, weight=ft.FontWeight.BOLD),
        border=ft.InputBorder.NONE, expand=True,
        content_padding=pad(), cursor_color=NAVY, on_submit=do_search,
    )
    search = ft.Container(
        content=ft.Row([sf, ft.Icon(ICONS.SEARCH, color=NAVY, size=24)],
                       vertical_alignment=ft.CrossAxisAlignment.CENTER),
        width=228, height=42, bgcolor=YELLOW, border_radius=21, padding=pad(left=22, right=14),
    )
    if os.path.exists("assets/profile.png"):
        avatar = ft.Container(ft.Image(src="profile.png", width=40, height=40),
                              width=40, height=40, border_radius=20, clip_behavior=ft.ClipBehavior.ANTI_ALIAS)
    else:
        avatar = circle(ICONS.PERSON, 40, "#E6E6E6", "#888888", 26)
    def open_profile(e):
        # Not signed in -> login/register screen. Signed in -> Settings, where Log out lives.
        app.go("settings" if app.store.token else "login")

    profile = ft.Container(
        content=ft.Column([avatar, txt("Profile", 12, WHITE, True)], spacing=2,
                          horizontal_alignment=ft.CrossAxisAlignment.CENTER, tight=True),
        padding=pad(left=4, right=4, top=4, bottom=4),
        border_radius=16, ink=True, tooltip="Profile / Log in",
        on_click=open_profile,
    )
    return ft.Container(
        content=ft.Row([logo(WHITE), search, profile], alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                       vertical_alignment=ft.CrossAxisAlignment.CENTER),
        height=125, bgcolor=NAVY, border_radius=radius(bl=40, br=40), padding=pad(left=20, right=22, top=18),
    )


def plug_graphic(key, color):
    path = f"assets/plug_{key}.png"
    if os.path.exists(path):
        return ft.Image(src=f"plug_{key}.png", width=250, height=200)
    return ft.Stack([
        ft.Icon(ICONS.POWER_OUTLINED, color=color, size=110, left=0, top=20),
        ft.Icon(ICONS.BOLT, color=color, size=200, left=60, top=0),
        ft.Icon(ICONS.POWER_OUTLINED, color=color, size=110, left=140, top=70),
    ], width=260, height=200)


def home_screen(app, p):
    st = app.store.st
    score, key, load, cap = safety_for(focused_load(st))
    color = STATUS_COLOR[key]

    circuits = [c for c in (st.get("circuits") or []) if c.get("id") is not None]
    focus_id = st.get("focus_circuit_id")
    focus_circuit = next((c for c in circuits if c.get("id") == focus_id), None)
    auto_load = st.get("load") or {}
    auto_name = auto_load.get("name") or ""
    auto_circuit = next(
        (c for c in circuits if c.get("id") == auto_load.get("circuit_id")), None
    )
    if auto_circuit is not None:
        auto_name = auto_circuit.get("name") or auto_name
        if auto_circuit.get("is_main"):
            auto_name += " (main switch)"
    if focus_circuit is not None:
        note = ("Main switch: " if focus_circuit.get("is_main") else "") + str(
            focus_circuit.get("name") or ""
        )
    else:
        note = f"Auto: {auto_name}" if auto_name else "Auto"

    def choose_focus(e):
        value = None
        if e is not None and getattr(e, "control", None) is not None:
            value = getattr(e.control, "value", None)
        if value in (None, "", "auto"):
            app.store.st["focus_circuit_id"] = None
        else:
            try:
                app.store.st["focus_circuit_id"] = int(value)
            except (TypeError, ValueError):
                app.store.st["focus_circuit_id"] = None
        # Redraw only this screen (app.go would push another entry on the Back history).
        app.current = ("home", {})
        app.holder.content = app.build("home")
        app.page.update()

    focus_rows = []
    if circuits:
        options = [ft.dropdown.Option(key="auto", text="Auto (main / worst circuit)")]
        for circuit in circuits:
            option_label = (
                f"{circuit.get('name')} ({float(circuit.get('amps') or 0):g} A / "
                f"{float(circuit.get('voltage') or 0):g} V)"
            )
            if circuit.get("is_main"):
                option_label += " - main"
            options.append(
                ft.dropdown.Option(key=str(circuit.get("id")), text=option_label)
            )
        focus_dd = ft.Dropdown(
            label="Showing",
            options=options,
            value=str(focus_id) if focus_circuit is not None else "auto",
            text_size=14, bgcolor=CARD, color=WHITE, border_radius=14, filled=True,
            border_color=CARD, focused_border_color=YELLOW,
            label_style=ft.TextStyle(color="#BBBBBB", size=12, font_family=BODY,
                                     weight=ft.FontWeight.BOLD),
            text_style=ft.TextStyle(color=WHITE, size=14, font_family=BODY,
                                    weight=ft.FontWeight.BOLD),
            on_select=choose_focus, width=250,
        )
        focus_rows = [
            ft.Container(focus_dd, alignment=center()),
            ft.Container(txt(note, 12, "#BBBBBB", True), alignment=center()),
        ]

    def action(icon, label, target):
        return ft.Container(
            content=ft.Row([circle(icon, 36, YELLOW, NAVY, 26), txt(label, 17, WHITE, True)], spacing=10),
            on_click=lambda e: app.go(target, **({"mode": "add"} if target == "form" else {})),
        )

    quick = ft.Container(
        content=ft.Row([action(ICONS.ADD, "Add appliance", "form"), action(ICONS.CHECK, "Safety logs", "logs")],
                       alignment=ft.MainAxisAlignment.SPACE_AROUND,
                       vertical_alignment=ft.CrossAxisAlignment.CENTER),
        height=75, bgcolor=CARD, border_radius=20,
    )

    # Four fixed 88px cells do not fit a 390px phone (they were clipped on the right),
    # so the cell width follows the frame and the row is allowed to wrap.
    gaps = 8
    cell_w = max(68, int((app.size[0] - 84 - 3 * gaps) / 4))
    cells = []
    for target, label, icon in [
        ("cost", "Cost\nEstimation", ICONS.PAYMENTS_OUTLINED),
        ("load", "24-hour\nload profile", ICONS.INSIGHTS),
        ("suggest", "Suggestion", ICONS.LIGHTBULB_OUTLINE),
        ("guide", "App guide", ICONS.SEARCH),
    ]:
        cells.append(ft.Container(
            content=ft.Column([
                ft.Container(ft.Icon(icon, color=YELLOW, size=28), width=44, height=44,
                             bgcolor=CARD, border_radius=4, alignment=center()),
                txt(label, 11, WHITE, True, align=ft.TextAlign.CENTER),
            ], spacing=4, horizontal_alignment=ft.CrossAxisAlignment.CENTER, tight=True),
            width=cell_w, on_click=lambda e, t=target: app.go(t),
        ))

    whole = st.get("whole_house") or {}
    circuits_all = st.get("circuits") or []
    whole_line = ""
    if circuits_all:
        whole_line = f"Whole house: {float(whole.get('total_power_watts') or 0):,.0f} W"
        main_load = whole.get("main")
        if main_load and main_load.get("limit_watts"):
            whole_line += (
                f" - main switch {float(main_load.get('limit_watts') or 0):,.0f} W "
                f"({float(main_load.get('usage_percent_of_limit') or 0):.0f}% of limit)"
            )

    banner = []
    if st.get("error"):
        banner = [ft.Container(
            txt(f"Backend unreachable: {st['error']}", 13, RED, True),
            bgcolor=CARD, border_radius=16, padding=pad(left=14, right=14, top=10, bottom=10),
        )]
    body = scroll_body(banner + [
        quick,
        ft.Container(height=8),
        txt("Functions", 22, WHITE, True),
        ft.Row(cells, alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
               vertical_alignment=ft.CrossAxisAlignment.START,
               spacing=gaps, run_spacing=12, wrap=True),
        ft.Container(height=8),
        txt("Safety Status", 22, WHITE, True),
        *focus_rows,
        ft.Container(txt(STATUS_LABEL[key], 38, WHITE, True), alignment=center()),
        # Member A's big figure, re-described: a percentage of the circuit limit is a
        # fact from /calculate/load, not a safety rating.
        ft.Container(
            txt(f"{score:.0f}% of limit" if cap else "-", 30, color, True),
            alignment=center(),
        ),
        ft.Container(txt(load_line(load, cap), 14, "#BBBBBB", True), alignment=center()),
        *( [ft.Container(txt(whole_line, 12, "#BBBBBB", True), alignment=center())] if whole_line else [] ),
        ft.Container(txt("Estimate from the backend - not a guarantee of electrical safety.",
                         11, "#888888", True), alignment=center()),
        ft.Container(plug_graphic(key, color), alignment=center()),
    ], spacing=8)
    return home_header(app), body


# ==================================================================
# My appliances + 新增/編輯表單
# ==================================================================
def appliance_card(app, a):
    return ft.Container(
        content=ft.Row([
            ft.Row([circle(ICON_MAP.get(a["icon"], ICONS.POWER), 36, YELLOW, NAVY, 24),
                    txt(a["name"], 18, WHITE, True)], spacing=12),
            txt(f"Monthly Usage\n{kwh_of(a):,.1f} kWh", 14, YELLOW, True, align=ft.TextAlign.CENTER),
        ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN, vertical_alignment=ft.CrossAxisAlignment.CENTER),
        height=52, bgcolor=CARD, border_radius=26, padding=pad(left=14, right=22),
        on_click=lambda e, i=a["id"]: app.go("form", mode="edit", id=i),
    )


def appliances_screen(app, p):
    st = app.store.st
    items = [appliance_card(app, a) for a in st["appliances"]]
    if not items:
        items.append(ft.Container(
            txt("No appliances yet.\nTap 'Or dial manually' to add one.", 18, "#BBBBBB", True,
                align=ft.TextAlign.CENTER),
            alignment=center(), height=90))
    manual = ft.Container(
        content=ft.Row([circle(ICONS.EDIT, 36, YELLOW, NAVY, 22), txt("Or dial manually", 18, WHITE, True)], spacing=12),
        height=64, bgcolor=CARD, border_radius=26, padding=pad(left=14, right=22),
        on_click=lambda e: app.go("form", mode="add"),
    )
    return yellow_header(app, "My appliances", 38), scroll_body(items + [manual], top=40, spacing=24)


def form_screen(app, p):
    st = app.store.st
    edit = next((a for a in st["appliances"] if a["id"] == p.get("id")), None) if p.get("mode") == "edit" else None

    circuits = [
        c for c in (st.get("circuits") or [])
        if not c.get("is_main") and c.get("id") is not None
    ]
    if edit:
        default_circuit = next(
            (c for c in circuits if c["id"] == edit.get("circuit_id")),
            circuits[0] if circuits else None,
        )
    else:
        default_circuit = circuits[0] if circuits else None
    circuit_volts = (
        float(default_circuit.get("voltage") or 110)
        if default_circuit else float(st.get("volts") or 110)
    )
    # Voltage belongs to the circuit, not to a free number in this form. `form_volts`
    # remembers what a quick-filled preset (or the edited appliance) is rated for; Save
    # refuses a circuit whose voltage is different.
    form_volts = {"v": float(edit["voltage"]) if edit and edit.get("voltage") else None}
    name_tf = field("Appliance name", edit["name"] if edit else "")
    watts_tf = field("Power (W)", f"{edit['watts']:g}" if edit else "", number=True)
    circuit_dd = ft.Dropdown(
        label="Circuit",
        options=[
            ft.dropdown.Option(
                key=str(c["id"]),
                text=f"{c['name']} ({float(c['amps']):g} A x {float(c['voltage']):g} V)",
            )
            for c in circuits
        ],
        value=str(default_circuit["id"]) if default_circuit else None,
        bgcolor=WHITE, filled=True, border_radius=14, color=NAVY, text_size=16,
        border_color=WHITE, focused_border_color=YELLOW,
    )
    hours_tf = field("Hours per day", fmt_hours(edit["hours"]) if edit else "", number=True)
    days_tf = field("Days per month", f"{edit['days']:g}" if edit else "30", number=True)
    on_sw = ft.Switch(value=edit["on"] if edit else True, active_color=YELLOW)
    msg = txt("", 15, RED, True)
    icon_key = {"v": edit["icon"] if edit else "custom"}

    # --- baseline plus exceptions ---------------------------------------------
    # Most months look like the baseline; a few days do not. Recording just the exceptions
    # keeps the form short while letting the bill reflect "the AC ran all weekend".
    extra_tf = field(
        "Extra hours this month (optional)",
        f"{edit.get('extra_hours'):g}" if edit and edit.get("extra_hours") else "",
        number=True,
    )
    overrides = [dict(entry) for entry in (edit.get("overrides") or [])] if edit else []
    override_list = ft.Column(spacing=6)
    date_tf = field("Exception date (YYYY-MM-DD)", "", width=190)
    day_hours_tf = field("Hours that day", "", number=True, width=110)

    def render_overrides():
        override_list.controls.clear()
        if not overrides:
            override_list.controls.append(txt("No exception days.", 13, "#888888", True))
            return
        for index, entry in enumerate(overrides):
            override_list.controls.append(
                ft.Row(
                    [
                        txt(f"{entry['date']}  ·  {float(entry['hours']):g} h", 14, WHITE, True),
                        ft.Container(
                            ft.Icon(ICONS.CLOSE, color=WHITE, size=18),
                            width=32, height=32, border_radius=16, bgcolor=RED,
                            alignment=center(), ink=True,
                            on_click=lambda e, i=index: drop_override(i),
                        ),
                    ],
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                )
            )

    def drop_override(index):
        if 0 <= index < len(overrides):
            overrides.pop(index)
        render_overrides()
        app.page.update()

    def add_override(e):
        date_text = (date_tf.value or "").strip()
        hours = parse_num(day_hours_tf.value, 0, 24)
        if len(date_text) != 10 or date_text[4] != "-" or date_text[7] != "-":
            return set_msg("Date must look like 2026-12-05.")
        if hours is None:
            return set_msg("Hours that day must be 0 - 24.")
        overrides[:] = [o for o in overrides if o["date"] != date_text]
        overrides.append({"date": date_text, "hours": hours})
        date_tf.value, day_hours_tf.value = "", ""
        render_overrides()
        set_msg("")

    render_overrides()

    
    def set_msg(t):
        msg.value = t
        app.page.update()

    def show_success(message):
        snack = ft.SnackBar(
            content=ft.Row(
                [
                    ft.Icon(ICONS.CHECK_CIRCLE, color=WHITE),
                    txt(message, 15, WHITE, True),
                ],
                spacing=10,
            ),
            bgcolor=GREEN,
            behavior=ft.SnackBarBehavior.FLOATING,
            duration=2500,
            width=330,
        )
    
        if hasattr(app.page, "show_dialog"):
            app.page.show_dialog(snack)
        else:
            app.page.open(snack)


    def show_warning(message):
        snack = ft.SnackBar(
            content=ft.Row(
                [ft.Icon(ICONS.WARNING_AMBER, color=WHITE),
                 txt(message, 14, WHITE, True)],
                spacing=10,
            ),
            bgcolor=RED,
            behavior=ft.SnackBarBehavior.FLOATING,
            duration=4000,
            width=330,
        )
        try:
            if hasattr(app.page, "show_dialog"):
                app.page.show_dialog(snack)
            else:
                app.page.open(snack)
        except Exception:
            pass

    def preset(pr):
        name_tf.value, icon_key["v"] = pr[0], pr[1]
        watts_tf.value, hours_tf.value = f"{pr[2]:g}", f"{pr[3]:g}"
        wanted = float(PRESET_VOLTAGE.get(pr[1], circuit_volts))
        form_volts["v"] = wanted
        match = next((c for c in circuits if abs(float(c["voltage"]) - wanted) < 0.01), None)
        if match:
            circuit_dd.value = str(match["id"])
        app.page.update()

    def save(e):
        guest = not app.store.token
        name = (name_tf.value or "").strip()
        w = parse_num(watts_tf.value, 1, 10000)
        h = parse_num(hours_tf.value, 0, 24)
        d = parse_num(days_tf.value, 1, 31)
        if not name:
            return set_msg("Please enter a name.")
        if w is None:
            return set_msg("Power must be 1 - 10000 W.")
        if h is None:
            return set_msg("Hours per day must be 0 - 24.")
        if d is None:
            return set_msg("Days per month must be 1 - 31.")
        chosen = next((c for c in circuits if str(c["id"]) == str(circuit_dd.value)), None)
        if chosen is None:
            return set_msg("Please add a circuit first (Settings -> Circuits).")
        v = float(chosen["voltage"])
        wanted = form_volts["v"] if form_volts["v"] is not None else v
        mismatch = voltage_mismatch(wanted, v)
        if mismatch:
            show_warning(mismatch)
            return set_msg(mismatch)
        extra = parse_num(extra_tf.value or "0", 0, 744) or 0.0
        row = {
            "name": name,
            "power_watts": w,
            "hours_per_day": h,
            "days_per_month": d,
            "voltage": v,
            "circuit_id": int(chosen["id"]),
            "extra_hours": extra,
            "overrides": overrides,
        }
        if guest:
            # Guest mode: keep the appliance in this browser only (no server write).
            item = {
                "name": name, "icon": icon_key["v"], "watts": w, "hours": h, "days": d,
                "voltage": v, "circuit_id": int(chosen["id"]), "on": bool(on_sw.value),
                "extra_hours": extra,
                "overrides": [dict(entry) for entry in overrides], "kwh": 0.0,
            }
            if edit:
                edit.update(item)
            else:
                st["appliances"].append({"id": max((a.get("id", 0) for a in st["appliances"]), default=0) + 1, **item})
            app.store.remember(name, icon=icon_key["v"], on=bool(on_sw.value))
            app.store._recalculate()
            _persist_guest(app.store)
            app.go("appliances")
            
            show_success(
                "Appliance updated successfully!"
                if edit else "Appliance added successfully!"
            )
            return
        try:
            if edit:
                request(f"/household/appliances/{edit['id']}", method="PUT", payload=row,
                        token=app.store.token)
            else:
                request("/household/appliances", method="POST", payload={"appliance": row},
                        token=app.store.token)
        except ApiError as error:
            return set_msg(str(error))
        # icon and the "used at the same time" switch are UI preferences: kept locally.
        app.store.remember(name, icon=icon_key["v"], on=bool(on_sw.value))
        app.store.reload()
        app.go("appliances")
        
        show_success(
            "Appliance updated successfully!"
            if edit else "Appliance added successfully!"
        )

    def delete(e):
        if not app.store.token:
            st["appliances"] = [a for a in st["appliances"] if a.get("id") != edit.get("id")]
            app.store._recalculate()
            _persist_guest(app.store)
            app.go("appliances")
            return
        try:
            request(f"/household/appliances/{edit['id']}", method="DELETE", token=app.store.token)
        except ApiError as error:
            return set_msg(str(error))
        app.store.reload()
        app.go("appliances")

    controls = []
    if not edit:
        controls.append(txt("Quick fill", 18, WHITE, True))
        controls.append(ft.Row(
            [ft.Container(txt(pr[0], 14, NAVY, True), bgcolor=YELLOW, border_radius=16,
                          padding=pad(left=12, right=12, top=6, bottom=6),
                          on_click=lambda e, pr=pr: preset(pr)) for pr in PRESETS],
            wrap=True, spacing=8, run_spacing=8))
    controls += [
        name_tf, watts_tf, circuit_dd, hours_tf, days_tf,
        ft.Row([txt("Used at the same time", 18, WHITE, True), on_sw],
               alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
        txt("Days that broke the habit", 18, WHITE, True),
        txt("Leave empty if every day is the same.", 13, "#BBBBBB", True),
        override_list,
        ft.Row([date_tf, day_hours_tf], spacing=8),
        button("Add exception day", add_override, bg=CARD, fg=WHITE, height=44),
        extra_tf,
        msg,
        button("Save", save),
    ]
    if edit:
        controls.append(button("Delete", delete, bg=RED, fg=WHITE))
    controls.append(button("Cancel", lambda e: app.go("appliances"), bg=CARD, fg=WHITE))
    title = "Edit\nappliance" if edit else "Add\nappliance"
    return yellow_header(app, title, 32, back="appliances"), scroll_body(controls, top=20)


# ==================================================================
# Cost Estimation
# ==================================================================
def cost_screen(app, p):
    st = app.store.st
    bill, tk, rows = cost_breakdown(st)
    top = ft.Container(
        content=txt(f"MONTHLY COST\nNT$ {bill:,.0f}", 28, NAVY, True, align=ft.TextAlign.CENTER),
        bgcolor=YELLOW, alignment=center(), height=84)
    bottom = ft.Container(
        content=ft.Row([
            ft.Column([txt("Daily Cost", 12, WHITE, True), txt(f"NT$ {bill / 30:,.0f}", 17, WHITE, True)], spacing=2),
            ft.Column([txt("Monthly Usage", 12, WHITE, True), txt(f"{tk:,.0f} kWh", 17, WHITE, True)], spacing=2),
        ], spacing=70),
        bgcolor=CARD, height=50, padding=pad(left=30, top=2))
    summary = ft.Container(content=ft.Column([top, bottom], spacing=0), border_radius=20,
                           clip_behavior=ft.ClipBehavior.ANTI_ALIAS)

    def row(a, k, c):
        return ft.Container(
            content=ft.Row([
                ft.Row([circle(ICON_MAP.get(a["icon"], ICONS.POWER), 52, NAVY, YELLOW, 30),
                        txt(a["name"], 22, NAVY, True)], spacing=10),
                txt(f"Monthly Cost\nNT$ {c:,.0f}", 15, NAVY, True, align=ft.TextAlign.CENTER),
            ], alignment=ft.MainAxisAlignment.SPACE_BETWEEN, vertical_alignment=ft.CrossAxisAlignment.CENTER),
            height=76, bgcolor=YELLOW, border_radius=24, padding=pad(left=12, right=18))

    head = ft.Container(content=txt("COST BREAKDOWN", 28, NAVY, True), bgcolor=YELLOW, alignment=center(), height=52)
    rlist = [row(*r) for r in rows] or [ft.Container(txt("Add appliances to see the breakdown.", 16, WHITE, True),
                                                      alignment=center(), height=60)]
    breakdown = ft.Container(
        content=ft.Column([head, ft.Container(ft.Column(rlist, spacing=20),
                                              padding=pad(left=16, right=16, top=20, bottom=16))], spacing=0),
        bgcolor=CARD, border_radius=20, clip_behavior=ft.ClipBehavior.ANTI_ALIAS)
    return yellow_header(app, "Cost\nEstimation", 34), scroll_body([summary, breakdown], left=15, right=15, top=18)


# ==================================================================
# Safety Logs / Suggestion / App guide / Load profile
# ==================================================================
def logs_screen(app, p):
    st = app.store.st

    def clear(e):
        st["logs"] = []
        app.store.save()
        app.go("logs")

    cards = []
    for lg in st["logs"]:
        c = STATUS_COLOR.get(lg["status"], GREEN)
        cards.append(ft.Container(
            content=ft.Row([
                circle(ICONS.WARNING_AMBER if lg["status"] != "safe" else ICONS.CHECK, 40, c, WHITE, 26),
                ft.Column([
                    txt(STATUS_LABEL.get(lg["status"], lg["status"])
                        + (f" - {lg['pct']}% of limit" if lg.get("pct") is not None else ""),
                        20, WHITE, True),
                    txt(lg["detail"], 13, "#CCCCCC", True),
                    txt(lg["time"], 12, YELLOW, True),
                ], spacing=1, expand=True),
            ], spacing=12),
            bgcolor=CARD, border_radius=20, padding=pad(left=14, right=14, top=10, bottom=10)))
    if not cards:
        cards.append(ft.Container(txt("No safety events yet.", 18, "#BBBBBB", True), alignment=center(), height=80))
    else:
        cards.append(button("Clear logs", clear, bg=CARD, fg=WHITE, height=44))
    return yellow_header(app, "Safety Logs", 38), scroll_body(cards, top=30)


def suggest_screen(app, p):
    st = app.store.st
    if not st.get("products"):
        # Fill in the product advice when the screen is actually opened.
        app.store._load_products()

    def card(text, icon, tint=YELLOW):
        return ft.Container(
            content=ft.Row([circle(icon, 40, tint, NAVY, 26),
                            ft.Column([txt(text, 16, WHITE, True)], expand=True)], spacing=12,
                           vertical_alignment=ft.CrossAxisAlignment.START),
            bgcolor=CARD, border_radius=20,
            padding=pad(left=14, right=14, top=12, bottom=12))

    controls = [card(t, ICONS.LIGHTBULB_OUTLINE) for t in make_suggestions(st)]

    products = product_tips(st)
    if products:
        controls.append(txt("Products worth buying", 20, WHITE, True))
        controls += [card(t, ICONS.SHOPPING_BAG_OUTLINED) for t in products]

    return yellow_header(app, "Suggestion", 38, back="home"), scroll_body(controls, top=30)


def guide_screen(app, p):
    steps = [
        "1. Go to My appliances and tap 'Or dial manually' to register a device (power, hours per day, days per month).",
        "2. Turn on 'Used at the same time' for devices that may run together. This drives your Safety Status.",
        "3. Open Cost Estimation to see your monthly bill and each appliance's share.",
        "4. Set your breaker amps and voltage in Settings. The tariff is read-only there: rates live in the backend's tariff table, so every screen quotes the official rate.",
        "5. Check Suggestion for ways to lower cost and avoid overloads.",
    ]
    cards = [ft.Container(txt(s, 16, WHITE, True), bgcolor=CARD, border_radius=20,
                          padding=pad(left=16, right=16, top=12, bottom=12)) for s in steps]
    return yellow_header(app, "App guide", 38, back="home"), scroll_body(cards, top=30)


def load_screen(app, p):
    """24 小時負載圖:假設每個家電在『同一個時段』使用,依每日使用時數估算,先做簡易版"""
    st = app.store.st
    body = scroll_body([
        ft.Container(txt("Coming soon:\nhourly load chart needs a start time\nfor each appliance.",
                         18, "#BBBBBB", True, align=ft.TextAlign.CENTER), alignment=center(), height=200)
    ])
    return yellow_header(app, "24-hour\nload profile", 30, back="home"), body


# ==================================================================
# Settings
# ==================================================================
def settings_screen(app, p):
    st = app.store.st
    circuits = list(st.get("circuits") or [])
    selectable = [c for c in circuits if not c.get("is_main")]
    main = next((c for c in circuits if c.get("is_main")), None)
    summary = ", ".join(
        f"{c['name']} ({float(c['amps']):g} A / {float(c['voltage']):g} V)"
        for c in selectable[:3]
    ) + (" ..." if len(selectable) > 3 else "")
    if not selectable:
        summary = "No circuits yet."

    def load_sample(e):
        app.store.load_sample()
        app.go("appliances")

    def clear_all(e):
        app.store.clear()
        app.go("home")

    rate = st.get("rate")
    controls = [
        txt("Circuits", 22, WHITE, True),
        txt(f"{len(selectable)} circuit(s): {summary}", 13, "#BBBBBB", True),
        txt(
            f"Main switch: {main['name']} ({float(main['amps']):g} A x {float(main['voltage']):g} V)"
            if main else "No main switch set (optional: compare the whole-house total).",
            13, "#BBBBBB", True,
        ),
        txt("Each circuit is checked on its own. Add circuits and set breaker / voltage there.",
            13, "#BBBBBB", True),
        button("Circuits", lambda e: app.go("circuits"), bg=CARD, fg=WHITE),
        txt("Electricity tariff", 22, WHITE, True),
        txt(f"Plan: {st.get('plan_name') or '-'}", 13, "#BBBBBB", True),
        txt(f"Season: {st.get('season') or '-'}", 13, "#BBBBBB", True),
        txt(f"Current rate: NT$ {rate:.2f} / kWh" if rate else "Current rate: -", 13, "#BBBBBB", True),
        txt("Read-only. Rates come from the backend's tariff table, so this window, "
            "the web page and the API always agree.", 13, "#BBBBBB", True),
        button("Log out", lambda e: _logout(app), bg=CARD, fg=WHITE),
        button("Load sample appliances", load_sample, bg=CARD, fg=WHITE),
        button("Clear all data", clear_all, bg=RED, fg=WHITE),
    ]
    return yellow_header(app, "Settings", 38), scroll_body(controls, top=20)


def circuits_screen(app, p):
    """Add/edit/delete circuits, see each circuit's check and the whole-house total."""

    st = app.store.st
    msg = txt("", 15, RED, True)
    editing = {"id": None}
    circuits = list(st.get("circuits") or [])
    selectable = [c for c in circuits if not c.get("is_main") and c.get("id") is not None]
    first_volts = float(selectable[0]["voltage"]) if selectable else float(st.get("volts") or 110)

    name_tf = field("Circuit name", "")
    amps_tf = field("Breaker (A)", "15", number=True)
    volts_tf = field("Voltage (V)", f"{first_volts:g}", number=True)
    main_sw = ft.Switch(label="Whole-house main switch", value=False, active_color=YELLOW)
    form_title = txt("Add a circuit", 20, WHITE, True)
    form_msg = txt("", 14, RED, True)

    def set_msg(text):
        form_msg.value = text
        app.page.update()

    def load_into_form(circuit):
        editing["id"] = circuit.get("id")
        name_tf.value = circuit.get("name") or ""
        amps_tf.value = f"{float(circuit.get('amps') or 0):g}"
        volts_tf.value = f"{float(circuit.get('voltage') or 0):g}"
        main_sw.value = bool(circuit.get("is_main"))
        form_title.value = "Edit circuit"
        form_msg.value = ""
        app.page.update()

    def reset_form(e=None):
        editing["id"] = None
        name_tf.value = ""
        amps_tf.value = "15"
        volts_tf.value = f"{first_volts:g}"
        main_sw.value = False
        form_title.value = "Add a circuit"
        form_msg.value = ""
        app.page.update()

    def rows():
        loads = {}
        for load in st.get("circuit_loads") or []:
            if load.get("circuit_id") is not None:
                loads[load["circuit_id"]] = load
        whole = st.get("whole_house") or {}
        controls = []
        for circuit in st.get("circuits") or []:
            cid = circuit.get("id")
            if circuit.get("is_main"):
                main = whole.get("main") or {}
                meta = (
                    f"whole house {float(main.get('total_power_watts') or 0):,.0f} W / "
                    f"{float(main.get('limit_watts') or 0):,.0f} W "
                    f"({float(main.get('usage_percent_of_limit') or 0):.0f}% of limit)"
                    if main else "compares the whole-house total"
                )
            else:
                load = loads.get(cid)
                if load:
                    verdict = VERDICT_UI.get(load.get("verdict") or "no_limit", "none")
                    meta = (
                        f"{float(load.get('total_power_watts') or 0):,.0f} W / "
                        f"{float(load.get('limit_watts') or 0):,.0f} W - "
                        f"{STATUS_LABEL[verdict]} "
                        f"({float(load.get('usage_percent_of_limit') or 0):.0f}%)"
                    )
                else:
                    meta = "Not calculated yet"
            controls.append(
                ft.Container(
                    content=ft.Column(
                        [
                            txt(f"{circuit.get('name') or 'Circuit'}"
                                + ("  [MAIN SWITCH]" if circuit.get("is_main") else ""),
                                16, WHITE, True),
                            txt(
                                f"{float(circuit.get('amps') or 0):g} A x "
                                f"{float(circuit.get('voltage') or 0):g} V - {meta}",
                                12, "#BBBBBB", True,
                            ),
                        ],
                        spacing=2,
                    ),
                    bgcolor=CARD, border_radius=14,
                    padding=pad(left=14, right=14, top=10, bottom=10),
                    ink=True,
                    on_click=lambda e, c=circuit: load_into_form(c),
                )
            )
        if not controls:
            controls.append(txt("No circuits yet.", 13, "#888888", True))
        return controls

    def save_circuit(e):
        name = (name_tf.value or "").strip()
        amps = parse_num(amps_tf.value, 1, 1000)
        volts = parse_num(volts_tf.value, 1, 1000)
        if not name:
            return set_msg("Please enter a circuit name.")
        if amps is None:
            return set_msg("Breaker must be 1 - 1000 A.")
        if volts is None:
            return set_msg("Voltage must be 1 - 1000 V.")
        body = {"name": name, "amps": amps, "voltage": volts, "is_main": bool(main_sw.value)}
        cid = editing["id"]
        if app.store.token:
            try:
                if cid is None:
                    request("/household/circuits", method="POST", token=app.store.token, payload=body)
                else:
                    request(f"/household/circuits/{cid}", method="PUT", token=app.store.token, payload=body)
            except ApiError as error:
                return set_msg(str(error))
            app.store.reload()
            app.rebuild()
            return
        # Guest: change the browser-local circuits with the same guards as the backend.
        circuits_now = [dict(c) for c in (st.get("circuits") or [])]
        if cid is not None:
            target = next((c for c in circuits_now if c.get("id") == cid), None)
            if target is None:
                return set_msg("Circuit not found.")
            in_use = [a for a in st["appliances"] if a.get("circuit_id") == cid]
            if in_use and body["is_main"]:
                return set_msg("Appliances are still on this circuit, so it cannot become the main switch.")
            if in_use and abs(float(target.get("voltage") or 0) - volts) > 0.01:
                return set_msg("Appliances are still on this circuit, so its voltage cannot change.")
            target.update(body)
            if body["is_main"]:
                for other in circuits_now:
                    if other is not target:
                        other["is_main"] = False
        else:
            next_id = max((int(c.get("id") or 0) for c in circuits_now), default=0) + 1
            if body["is_main"]:
                for other in circuits_now:
                    other["is_main"] = False
            circuits_now.append({"id": next_id, **body})
        st["circuits"] = circuits_now
        _persist_guest_circuits(app.store)
        app.store._recalculate()
        app.rebuild()

    def delete_circuit(e):
        cid = editing["id"]
        if cid is None:
            return set_msg("Select a circuit to delete first.")
        in_use = [a for a in st["appliances"] if a.get("circuit_id") == cid]
        if in_use:
            return set_msg("Appliances are still on this circuit; move them to another circuit first.")
        if app.store.token:
            try:
                request(f"/household/circuits/{cid}", method="DELETE", token=app.store.token)
            except ApiError as error:
                return set_msg(str(error))
            app.store.reload()
            app.rebuild()
            return
        remaining = [c for c in (st.get("circuits") or []) if c.get("id") != cid]
        if not remaining:
            remaining.append(
                {"id": 1, "name": "Default circuit", "amps": 15.0,
                 "voltage": float(st.get("volts") or 110), "is_main": False}
            )
        st["circuits"] = remaining
        _persist_guest_circuits(app.store)
        app.store._recalculate()
        app.rebuild()

    whole = st.get("whole_house") or {}
    whole_line = (
        f"Whole house: {float(whole.get('total_power_watts') or 0):,.0f} W "
        f"({whole.get('appliance_count', len(st['appliances']))} appliances, "
        f"{whole.get('circuit_count', len(selectable))} circuits)"
        if st.get("appliances") else "Whole house: - (no appliances yet)"
    )
    controls = [
        ft.Row(
            [txt("Your circuits", 22, WHITE, True),
             button("Add new", reset_form, bg=CARD, fg=WHITE, height=40)],
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        ),
        txt("Tap a circuit to edit it. Each one is checked on its own; the main switch "
            "(optional) is compared with the whole house.", 13, "#BBBBBB", True),
        ft.Column(rows(), spacing=8),
        txt(whole_line, 14, "#BBBBBB", True),
        form_title,
        name_tf, amps_tf, volts_tf, main_sw,
        form_msg,
        button("Save circuit", save_circuit),
        button("Delete selected circuit", delete_circuit, bg=RED, fg=WHITE),
        msg,
    ]
    return yellow_header(app, "Circuits", 36, back="settings"), scroll_body(controls, top=20)


# ==================================================================
# Accounts
# ==================================================================
def login_screen(app, p):
    """Log in / create an account. Skipped only when a saved token exists."""

    email_tf = field("Email", "", width=300)
    password_tf = field("Password (at least 8 characters)", "", width=300)
    password_tf.password = True
    name_tf = field("Display name (optional)", "", width=300)
    msg = txt("", 14, RED, True)

    def attempt(path):
        email = (email_tf.value or "").strip()
        password = password_tf.value or ""
        if not email or not password:
            msg.value = "Please enter your email and password."
            msg.color = RED
            app.page.update()
            return
        try:
            answer = request(path, method="POST", payload={
                "email": email, "password": password, "name": (name_tf.value or "").strip(),
            })
        except ApiError as error:
            msg.value = str(error)
            msg.color = RED
            app.page.update()
            return
        app.store.store_token(answer.get("token", ""))
        app.store.st["focus_circuit_id"] = None
        app.store.reload()
        app.history.clear()
        app.go("home")

    heading = ft.Container(
        content=txt("VoltSpace", 42, NAVY, True, align=ft.TextAlign.CENTER),
        height=125, bgcolor=YELLOW, border_radius=radius(bl=30, br=30),
        alignment=center(),
    )
    body = scroll_body([
        txt("Sign in to keep your appliances in your own account.", 14, "#BBBBBB", True),
        email_tf, password_tf, name_tf, msg,
        button("Log in", lambda e: attempt("/auth/login")),
        button("Create account", lambda e: attempt("/auth/register"), bg=CARD, fg=WHITE),
        txt("You can browse before logging in; saving appliances needs an account.",
            12, "#888888", True),
    ], top=30, spacing=14)
    return heading, body


SCREENS = {
    "home": home_screen, "appliances": appliances_screen, "form": form_screen,
    "cost": cost_screen, "logs": logs_screen, "suggest": suggest_screen,
    "guide": guide_screen, "load": load_screen, "settings": settings_screen,
    "circuits": circuits_screen, "login": login_screen,
}


# ==================================================================
# App
# ==================================================================
class App:
    def __init__(self, page, store=None):
        self.page = page
        self.store = store or Store()
        self.holder = ft.Container()
        self.size = viewport(page)
        self.current = None
        self.history = []

    def build(self, name, **params):
        # Screens lay themselves out for this size (see home_screen's function grid).
        self.size = viewport(self.page)
        header, body = SCREENS[name](self, params)
        frame = ft.Container(
            content=ft.Column([header, body, bottom_nav(self)], spacing=0),
            width=self.size[0], height=self.size[1], bgcolor=DARK,
            clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
        )
        give_ink(frame)
        return frame

    def go(self, name, **params):
        if self.current is not None:
            self.history.append(self.current)
        self.current = (name, params)
        self.holder.content = self.build(name, **params)
        self.page.update()

    def back(self):
        """The header arrow: previous screen, or Home when there is nothing to pop."""

        if self.history:
            name, params = self.history.pop()
            self.current = (name, params)
            self.holder.content = self.build(name, **params)
            self.page.update()
            return
        self.current = None
        self.go("home")

    def rebuild(self):
        """Redraw after the window changed size or the phone rotated."""

        if getattr(self, "current", None):
            self.go(*self.current[:1], **self.current[1])


def main(page: ft.Page):
    page.title = "VoltSpace"
    page.bgcolor = "#000000"
    page.padding = 0
    page.horizontal_alignment = ft.CrossAxisAlignment.CENTER
    page.vertical_alignment = ft.MainAxisAlignment.CENTER
    if FONTS:
        page.fonts = FONTS
    try:
        page.window.width = W + 16
        page.window.height = H + 39
    except Exception:
        try:
            page.window_width = W + 16
            page.window_height = H + 39
        except Exception:
            pass

    # One cheap probe before the burst of loading requests (see warm_up).
    warm_up()

    prefs = ft.SharedPreferences()      # client-side key-value store (auto-registers)
    CLIENT["prefs"] = prefs
    CLIENT["page"] = page

    app = App(page)
    page.add(app.holder)
    # Drop any token an older build left in the shared server-side prefs file.
    app.store.load_token()

    # A phone rotates, and the web client resizes when browser chrome appears.
    def on_resized(_event=None):
        app.size = viewport(page)
        app.rebuild()

    page.on_resized = on_resized
    # Always start on Home: an account is optional. Guests keep their list in this browser.
    app.go("home")
    page.run_task(_restore_session, app)


def run() -> None:
    """Open the UI as a window, or serve it as a web page for phones and other devices.

    Flet web mode keeps the Python side on the machine that runs this file: the browser only
    renders. That means the app can call the backend at 127.0.0.1:8000 locally, or at any
    URL when it is hosted (set VOLTSPACE_API).

    Environment:
        VOLTSPACE_FLET_WEB=1        serve as a web page instead of opening a window
        VOLTSPACE_FLET_HOST         bind address (default 0.0.0.0, so a phone can reach it)
        VOLTSPACE_FLET_PORT         port (defaults to $PORT when a host sets it, else 8550)
        VOLTSPACE_API               backend base URL (default http://127.0.0.1:8000)
    """

    if os.environ.get("VOLTSPACE_FLET_WEB", "").strip() not in {"", "0"}:
        host = os.environ.get("VOLTSPACE_FLET_HOST", "0.0.0.0")
        # A hosting platform (Render, Railway, ...) injects PORT and expects the process to
        # listen there; falling back to it means the start command needs no arguments.
        port = int(os.environ.get("VOLTSPACE_FLET_PORT") or os.environ.get("PORT") or "8550")
        ft.run(
            main,
            assets_dir="assets",
            view=ft.AppView.WEB_BROWSER,
            host=host,
            port=port,
        )
        return

    if hasattr(ft, "run"):
        ft.run(main, assets_dir="assets")
    else:  # Flet 0.x fallback
        ft.app(target=main, assets_dir="assets")


if __name__ == "__main__":
    run()
