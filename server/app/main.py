"""VoltSpace FastAPI application (Member C - calculation core).

Endpoints
---------
POST /calculate/consumption   monthly kWh for one or many appliances
POST /calculate/cost          estimated electricity bill
POST /calculate/load          current estimate + load warning
POST /recommendations         rule-based energy-saving suggestions
POST /simulate                before/after scenario comparison
GET  /tariffs                 tariff plans available to the frontend
GET  /appliances              reference appliance catalogue
GET  /health                  readiness probe

Run locally::

    uvicorn app.main:app --reload --port 8000

Interactive documentation is then available at ``/docs`` (Swagger UI) and
``/redoc``.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from app.product_recommendations import (
    get_products,
    get_product_recommendations,
)
from app.saved_recommendations import latest as list_product_recommendations
from app.saved_recommendations import save as save_product_recommendations

from fastapi import Body, FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

# The web UI lives beside the server, not inside it: repo/frontend/web.
WEB_DIR = Path(__file__).resolve().parents[2] / "frontend" / "web"

from . import __version__
from .calculators.consumption import ValidationError, calculate_consumption
from .calculators.electricity_bill import (
    TariffError,
    calculate_bill,
    list_plans,
    load_tariffs,
)
from .calculators.load_estimator import (
    LoadError,
    estimate_circuit_loads,
    estimate_load,
    find_overload_combinations,
)
from .data_check import DataIntegrityError, validate_all
from .schemas import (
    ApplianceCreateRequest,
    ApplianceUpdateRequest,
    ConsumptionRequest,
    ConsumptionResponse,
    CostRequest,
    CostResponse,
    DashboardRequest,
    DashboardResponse,
    ErrorResponse,
    HealthResponse,
    CircuitIn,
    CircuitList,
    CircuitOut,
    CircuitUpdateRequest,
    HouseholdReplaceRequest,
    LoadRequest,
    MultiLoadRequest,
    MultiLoadResponse,
    LoadResponse,
    PresetsResponse,
    RecommendationRequest,
    RecommendationResponse,
    SavedAppliance,
    SavedApplianceList,
    SimulationRequest,
    SimulationResponse,
    TariffListResponse,
)
from .services.recommendations import (
    catalog_presets,
    catalog_summary,
    generate_recommendations,
    load_appliance_catalog,
)
from .services.simulation import SimulationError, simulate
from .store import ApplianceStore, StoreError, to_api_appliance
from .accounts import (
    AuthError,
    create_account_store,
    login as account_login,
    public_account,
    read_token,
    register as account_register,
)
from .storage import create_store as storage_create_store
from .storage import describe as storage_describe


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Fail fast when the data files are broken, and open the household store.

    The tariff table and appliance catalogue drive every calculation, so a typo should
    stop the server at boot with a precise message instead of quietly producing wrong
    bills for the first user who calls an endpoint.
    """

    try:
        summary = validate_all()
    except DataIntegrityError as exc:
        raise RuntimeError(f"VoltSpace data file is invalid: {exc}") from exc
    app.state.data_summary = summary

    store = storage_create_store()
    try:
        app.state.account_store = create_account_store()
    except Exception as exc:  # pragma: no cover - only when the host DB is broken
        print(f"[voltspace] account store unavailable: {exc}")
        app.state.account_store = None
    try:
        # Touch the store once so a permissions problem surfaces at boot, not on the
        # first save. ``count`` is the cheapest read that proves it is readable.
        store.count()
    except StoreError as exc:
        raise RuntimeError(f"VoltSpace cannot open its household store: {exc}") from exc
    app.state.store = store
    yield

TAGS_METADATA = [
    {
        "name": "calculations",
        "description": "用電量、電費與電流負載計算。These endpoints are pure functions of the "
        "request body: no database access is required, so Member A can integrate them first.",
    },
    {
        "name": "advice",
        "description": "規則式節電建議與情境模擬。",
    },
    {
        "name": "reference",
        "description": "電價方案與家用電器參考資料（供前端顯示選單與預設值）。",
    },
]

app = FastAPI(
    title="VoltSpace Calculation API",
    version=__version__,
    summary="Member C 的 Python 計算核心：用電量、電費、負載估算、節電建議與情境模擬。",
    description=__doc__,
    openapi_tags=TAGS_METADATA,
    contact={"name": "VoltSpace - Group 9 (Member C)"},
    license_info={"name": "Educational project (NTHU)"},
    lifespan=lifespan,
)

# Every calculation endpoint can return these two error shapes; declaring them as a
# single mapping keeps the OpenAPI document consistent without repeating the models.
CALCULATION_ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    400: {
        "model": ErrorResponse,
        "description": "輸入語意上無法計算（例如找不到指定的家電）。",
    },
    422: {
        "model": ErrorResponse,
        "description": "輸入格式或數值不合理，或電器資料無法通過驗證。",
    },
}

# The React Native client runs from a device/emulator, so the origin is not
# predictable during development. Calculations are stateless and read-only, which
# is why a permissive policy is acceptable for the MVP.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)


# --- Error handling ----------------------------------------------------------


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    """Turn Pydantic's error list into VoltSpace's flat error shape."""

    first = exc.errors()[0] if exc.errors() else {}
    location = [str(part) for part in first.get("loc", []) if part != "body"]
    return JSONResponse(
        status_code=422,
        content=ErrorResponse(
            code="validation_error",
            message=first.get("msg", "請求內容格式不正確"),
            field=".".join(location) or None,
            details=[
                {
                    "field": ".".join(str(part) for part in error.get("loc", []) if part != "body"),
                    "message": error.get("msg"),
                    "type": error.get("type"),
                }
                for error in exc.errors()
            ],
        ).model_dump(),
    )


def _calculation_error(status_code: int, code: str, message: str, **extra: Any) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content=ErrorResponse(code=code, message=message, **extra).model_dump(),
    )


@app.exception_handler(ValidationError)
async def domain_validation_handler(request: Request, exc: ValidationError) -> JSONResponse:
    return _calculation_error(422, exc.code, str(exc), field=exc.field_name)


@app.exception_handler(TariffError)
async def tariff_error_handler(request: Request, exc: TariffError) -> JSONResponse:
    return _calculation_error(400, exc.code, str(exc))


@app.exception_handler(SimulationError)
async def simulation_error_handler(request: Request, exc: SimulationError) -> JSONResponse:
    return _calculation_error(400, exc.code, str(exc))


@app.exception_handler(LoadError)
async def load_error_handler(request: Request, exc: LoadError) -> JSONResponse:
    return _calculation_error(400, exc.code, str(exc))


@app.exception_handler(StoreError)
async def store_error_handler(request: Request, exc: StoreError) -> JSONResponse:
    # A missing appliance is a client error; a genuine database failure is a server error.
    message = str(exc)
    if "not found" in message:
        code = "circuit_not_found" if "circuit" in message else "appliance_not_found"
        return _calculation_error(404, code, message)
    return _calculation_error(500, "storage_error", message)


@app.exception_handler(ValueError)
async def value_error_handler(request: Request, exc: ValueError) -> JSONResponse:
    return _calculation_error(400, "invalid_value", str(exc))


# --- 1. Consumption ----------------------------------------------------------


@app.post(
    "/calculate/consumption",
    response_model=ConsumptionResponse,
    tags=["calculations"],
    summary="計算單一或多個家電的每月用電量",
    responses=CALCULATION_ERROR_RESPONSES,
)
async def calculate_consumption_endpoint(
    payload: ConsumptionRequest = Body(
        ...,
        openapi_examples={
            "single": {
                "summary": "單一家電",
                "value": {
                    "appliances": [
                        {
                            "name": "冷氣機",
                            "power_watts": 900,
                            "hours_per_day": 6,
                            "days_per_month": 30,
                            "voltage": 220,
                        }
                    ]
                },
            },
            "household": {
                "summary": "租屋處常見家電",
                "value": {
                    "appliances": [
                        {
                            "appliance_id": "a1",
                            "name": "冷氣機",
                            "power_watts": 900,
                            "hours_per_day": 6,
                            "days_per_month": 30,
                            "voltage": 220,
                        },
                        {
                            "appliance_id": "a2",
                            "name": "冰箱",
                            "power_watts": 130,
                            "hours_per_day": 24,
                            "days_per_month": 30,
                            "voltage": 110,
                        },
                        {
                            "appliance_id": "a3",
                            "name": "桌上型電腦",
                            "power_watts": 250,
                            "hours_per_day": 6,
                            "days_per_month": 30,
                            "voltage": 110,
                        },
                    ]
                },
            },
        },
    )
) -> ConsumptionResponse:
    """Formula: ``kWh/month = W / 1000 * hours/day * days/month * quantity``."""

    result = calculate_consumption([item.model_dump() for item in payload.appliances])
    return ConsumptionResponse(**result)


# --- 2. Cost -----------------------------------------------------------------


@app.post(
    "/calculate/cost",
    response_model=CostResponse,
    tags=["calculations"],
    summary="估算電費（支援級距、季節與帳單期間）",
    responses=CALCULATION_ERROR_RESPONSES,
)
async def calculate_cost_endpoint(
    payload: CostRequest = Body(
        ...,
        openapi_examples={
            "summer_tiers": {
                "summary": "夏月 520 度（住宅累進電價）",
                "value": {
                    "consumption_kwh": 520,
                    "month": 8,
                    "billing_period": "monthly",
                    "plan_id": "tw_residential_tiered",
                },
            },
            "two_month_bill": {
                "summary": "台電兩個月一期（1040 度）",
                "value": {
                    "consumption_kwh": 1040,
                    "month": 8,
                    "billing_period": "bi_monthly",
                },
            },
            "landlord_flat_rate": {
                "summary": "房東單一費率 5.5 元/度",
                "value": {
                    "consumption_kwh": 400,
                    "plan_id": "flat_rate_resell_reference",
                },
            },
            "from_appliances": {
                "summary": "由家電清單直接估算",
                "value": {
                    "consumption_kwh": 0,
                    "month": 8,
                    "appliances": [
                        {
                            "name": "冷氣機",
                            "power_watts": 900,
                            "hours_per_day": 6,
                            "days_per_month": 30,
                            "voltage": 220,
                        }
                    ],
                },
            },
        },
    )
) -> CostResponse:
    """Prices come from ``app/data/tariffs.json``; no rate is hard-coded."""

    tariff_options: dict[str, Any] = {
        "plan_id": payload.plan_id,
        "month": payload.month,
        "season": payload.season,
        "billing_period": payload.billing_period,
        "billing_months": payload.billing_months,
        "peak_share": payload.peak_share,
    }

    computed_total: float | None = None
    if payload.appliances:
        consumption = calculate_consumption(
            [item.model_dump() for item in payload.appliances],
            month=payload.month,
            year=getattr(payload, "year", None),
        )
        computed_total = float(consumption["total_monthly_kwh"])
        consumption_kwh = computed_total
        source = "appliance_list"
    else:
        consumption_kwh = float(payload.consumption_kwh)
        source = "input_kwh"

    bill = calculate_bill(consumption_kwh, **tariff_options)
    bill["consumption_source"] = source
    bill["computed_total_monthly_kwh"] = (
        round(computed_total, 4) if computed_total is not None else None
    )
    return CostResponse(**bill)


# --- 3. Load -----------------------------------------------------------------


@app.post(
    "/calculate/load",
    response_model=LoadResponse,
    tags=["calculations"],
    summary="估算電流並比較負載上限（初步警示，不保證電路安全）",
    responses=CALCULATION_ERROR_RESPONSES,
)
async def calculate_load_endpoint(
    payload: LoadRequest = Body(
        ...,
        openapi_examples={
            "room_circuit": {
                "summary": "房間插座迴路 15A",
                "value": {
                    "appliances": [
                        {"name": "吹風機", "power_watts": 1200, "hours_per_day": 0.3, "voltage": 110},
                        {"name": "電暖器", "power_watts": 1200, "hours_per_day": 3, "voltage": 110},
                        {"name": "桌上型電腦", "power_watts": 250, "hours_per_day": 6, "voltage": 110},
                    ],
                    "voltage": 110,
                    "load_limit_amps": 15,
                    "safety_margin": 0.8,
                    "circuit_label": "房間插座迴路",
                    "include_overload_combinations": True,
                },
            },
            "without_limit": {
                "summary": "只估算電流，未提供上限",
                "value": {
                    "appliances": [
                        {"name": "冷氣機", "power_watts": 900, "hours_per_day": 6, "voltage": 220}
                    ]
                },
            },
        },
    )
) -> LoadResponse:
    """``I = P / (V * PF)`` — running current only; inrush current is not modelled."""

    appliances = [item.model_dump() for item in payload.appliances]
    result = estimate_load(
        appliances,
        voltage=payload.voltage,
        load_limit_amps=payload.load_limit_amps,
        safety_margin=payload.safety_margin,
        phases=payload.phases,
        breaker_amps=payload.breaker_amps,
        circuit_label=payload.circuit_label,
    )

    if payload.include_overload_combinations and payload.load_limit_amps:
        result["overload_combinations"] = find_overload_combinations(
            appliances,
            load_limit_amps=payload.load_limit_amps,
            voltage=float(payload.voltage or 110.0),
            max_combination_size=payload.max_combination_size,
            phases=payload.phases,
        )

    return LoadResponse(**result)


# --- 4. Recommendations ------------------------------------------------------


@app.post(
    "/recommendations",
    response_model=RecommendationResponse,
    tags=["advice"],
    summary="產生規則式節電建議（含原因與預估節省量）",
    responses=CALCULATION_ERROR_RESPONSES,
)
async def recommendations_endpoint(
    payload: RecommendationRequest = Body(
        ...,
        openapi_examples={
            "student_room": {
                "summary": "研究生宿舍常見情境",
                "value": {
                    "appliances": [
                        {
                            "appliance_id": "a1",
                            "name": "冷氣機",
                            "category": "cooling",
                            "power_watts": 900,
                            "hours_per_day": 9,
                            "days_per_month": 30,
                            "voltage": 220,
                        },
                        {
                            "appliance_id": "a2",
                            "name": "冰箱",
                            "category": "cooling",
                            "power_watts": 130,
                            "hours_per_day": 24,
                            "days_per_month": 30,
                            "voltage": 110,
                        },
                        {
                            "appliance_id": "a3",
                            "name": "電熱水器",
                            "category": "heating",
                            "power_watts": 4000,
                            "hours_per_day": 1,
                            "days_per_month": 30,
                            "voltage": 220,
                        },
                    ],
                    "month": 8,
                    "top_n": 3,
                },
            }
        },
    )
) -> RecommendationResponse:
    """Rule-based only: no machine-learning model is trained or required."""

    result = generate_recommendations(
        [item.model_dump() for item in payload.appliances],
        month=payload.month,
        plan_id=payload.plan_id,
        top_n=payload.top_n,
        max_recommendations=payload.max_recommendations,
    )
    return RecommendationResponse(**result)

@app.post(
    "/product-recommendations",
    tags=["advice"],
    summary="Generate energy-saving product recommendations",
)
async def product_recommendations_endpoint(payload: RecommendationRequest):
    appliances = [
        item.model_dump()
        for item in payload.appliances
    ]

    # The rate must come from the tariff table, never a constant. That is the rule the rest
    # of the backend follows (tests/test_electricity_bill.py checks that no rate is written
    # into the code). Use this household's own consumption so the figure matches
    # what /calculate/cost reports for the same appliances.
    consumption = calculate_consumption(appliances)
    bill = calculate_bill(
        consumption["total_monthly_kwh"],
        plan_id=payload.plan_id,
        month=payload.month,
    )
    tariff = bill["effective_rate_per_kwh"]

    # A missing products table or an unconfigured Supabase must not break the endpoint:
    # product advice is an extra, and the rest of the page still works without it.
    warning = None
    try:
        products = get_products()
    except RuntimeError as exc:
        products = []
        warning = f"product catalogue unavailable: {exc}"

    recommendations = get_product_recommendations(
        appliances=appliances,
        products=products,
        tariff=tariff,
    )

    # Keep the advice: Member B's `recommendations` table exists for exactly this, and
    # nothing used to write to it. Best effort - a missing table or foreign key must not
    # turn advice into an error, so `saved` simply reports how many rows landed.
    saved = save_product_recommendations(recommendations)

    response = {
        "recommendations": recommendations,
        "total": len(recommendations),
        "rate_per_kwh": round(tariff, 4),
        "currency": "TWD",
        "saved": saved,
    }
    if warning:
        response["warning"] = warning
    return response


@app.get(
    "/household/product-recommendations",
    tags=["advice"],
    summary="Saved product recommendations (Supabase recommendations table)",
)
async def saved_product_recommendations(limit: int = Query(20, ge=1, le=100)):
    """Read back what /product-recommendations stored.

    Empty when Supabase is not configured or nothing has been saved yet - the table is a
    log, not a cache the app depends on.
    """

    rows = list_product_recommendations(limit=limit)
    return {"recommendations": rows, "total": len(rows)}


# --- 5. Simulation -----------------------------------------------------------


@app.post(
    "/simulate",
    response_model=SimulationResponse,
    tags=["advice"],
    summary="比較修改前後的用電量與電費（不會修改原始家電資料）",
    responses=CALCULATION_ERROR_RESPONSES,
)
async def simulate_endpoint(
    payload: SimulationRequest = Body(
        ...,
        openapi_examples={
            "reduce_ac_hours": {
                "summary": "冷氣每天少吹 1 小時",
                "value": {
                    "appliances": [
                        {
                            "appliance_id": "a1",
                            "name": "冷氣機",
                            "power_watts": 900,
                            "hours_per_day": 6,
                            "days_per_month": 30,
                            "voltage": 220,
                        },
                        {
                            "appliance_id": "a2",
                            "name": "冰箱",
                            "power_watts": 130,
                            "hours_per_day": 24,
                            "days_per_month": 30,
                            "voltage": 110,
                        },
                    ],
                    "changes": [
                        {"appliance_id": "a1", "field": "hours_per_day", "value": 5}
                    ],
                    "month": 8,
                    "plan_id": "tw_residential_tiered",
                    "load_limit_amps": 15,
                },
            },
            "swap_efficient_ac": {
                "summary": "更換為一級能效變頻冷氣並調整時數",
                "value": {
                    "appliances": [
                        {
                            "appliance_id": "a1",
                            "name": "冷氣機",
                            "power_watts": 1400,
                            "hours_per_day": 8,
                            "days_per_month": 30,
                            "voltage": 220,
                        }
                    ],
                    "changes": [
                        {
                            "appliance_id": "a1",
                            "field": "replace_with",
                            "replacement": {
                                "label": "一級能效變頻冷氣",
                                "name": "變頻冷氣機",
                                "power_watts": 700,
                                "hours_per_day": 7,
                            },
                        }
                    ],
                    "month": 8,
                    "load_limit_amps": 15,
                },
            },
        },
    )
) -> SimulationResponse:
    """The original appliance list is copied, so saved user data is never mutated."""

    result = simulate(
        [item.model_dump() for item in payload.appliances],
        [change.model_dump() for change in payload.changes],
        month=payload.month,
        plan_id=payload.plan_id,
        billing_period=payload.billing_period,
        billing_months=payload.billing_months,
        load_limit_amps=payload.load_limit_amps,
        baseline_override_kwh=payload.baseline_override_kwh,
    )
    return SimulationResponse(**result)


# --- Saved household (persistence) -------------------------------------------


def _account_store(request: Request):
    store = getattr(request.app.state, "account_store", None)
    if store is None:
        raise AuthError("Accounts are not available on this server.", code="auth_unavailable")
    return store


def current_account(request: Request) -> dict[str, Any] | None:
    """The logged-in account, or ``None`` for the anonymous household."""

    header = request.headers.get("Authorization") or ""
    if not header.startswith("Bearer "):
        return None
    token = header[7:].strip()
    account_id = read_token(token)
    if account_id is None:
        return None
    try:
        store = _account_store(request)
    except AuthError:
        return None
    try:
        return store.get(account_id)
    except Exception:
        return None


def _require_account(request: Request) -> dict[str, Any]:
    account = current_account(request)
    if account is None:
        raise AuthError("Please log in first.", code="not_authenticated")
    return account


def _store(request: Request) -> ApplianceStore:
    base = getattr(request.app.state, "store", None)
    if base is None:  # pragma: no cover - only if lifespan did not run
        raise RuntimeError("the appliance store is not initialised")

    # Logged in: that account's own household. Anonymous visitors keep the shared
    # "local" household so existing data and every unauthenticated test still work.
    account = current_account(request)
    if account is None:
        return base
    household = account.get("household_id")
    if not household:
        return base
    cache = getattr(request.app.state, "store_cache", None)
    if cache is None:
        cache = {}
        request.app.state.store_cache = cache
    if household in cache:
        return cache[household]
    try:
        scoped = storage_create_store(household_id=household)
    except StoreError:
        scoped = ApplianceStore(household_id=household)
    cache[household] = scoped
    return scoped


def _clear_store_cache(app_state) -> None:
    """Drop cached stores (tests switch databases between cases)."""

    cache = getattr(app_state, "store_cache", None)
    if cache:
        for store in cache.values():
            close = getattr(store, "close", None)
            if close:
                close()
        app_state.store_cache = {}


# --- Accounts ----------------------------------------------------------------


@app.exception_handler(AuthError)
async def auth_error_handler(request: Request, exc: AuthError) -> JSONResponse:
    status = {
        "invalid_email": 422,
        "invalid_password": 422,
        "email_taken": 409,
        "invalid_credentials": 401,
        "not_authenticated": 401,
    }.get(exc.code, 400)
    return JSONResponse(
        status_code=status,
        content=ErrorResponse(
            code=exc.code, message=str(exc), field=exc.field, details=[]
        ).model_dump(),
    )


@app.post("/auth/register", tags=["accounts"], summary="Create an account (email + password)")
async def auth_register(request: Request):
    body = await request.json()
    store = _account_store(request)
    account, token = account_register(
        store, (body or {}).get("email"), (body or {}).get("password"), (body or {}).get("name", "")
    )
    return {"token": token, "user": public_account(account)}


@app.post("/auth/login", tags=["accounts"], summary="Log in and receive a bearer token")
async def auth_login(request: Request):
    body = await request.json()
    store = _account_store(request)
    account, token = account_login(store, (body or {}).get("email"), (body or {}).get("password"))
    return {"token": token, "user": public_account(account)}


@app.get("/auth/me", tags=["accounts"], summary="The account behind the bearer token")
async def auth_me(request: Request):
    return {"user": public_account(_require_account(request))}


DEFAULT_CIRCUIT_AMPS = 15.0
DEFAULT_CIRCUIT_VOLTAGE = 110.0


def _ensure_circuits(store) -> list[dict[str, Any]]:
    """The household's circuits, creating sensible defaults the first time.

    Older households predate circuits. Their appliances are grouped by voltage and each
    group gets a 15 A default circuit, so no saved appliance loses its home. A household
    with no appliances gets one 110 V / 15 A default circuit.
    """

    circuits = store.list_circuits()
    if circuits:
        return circuits

    rows = store.list_appliances()
    if not rows:
        store.add_circuit(
            {
                "name": "Default circuit",
                "amps": DEFAULT_CIRCUIT_AMPS,
                "voltage": DEFAULT_CIRCUIT_VOLTAGE,
                "is_main": False,
            }
        )
        return store.list_circuits()

    groups: dict[float, list[dict[str, Any]]] = {}
    for row in rows:
        voltage = float(row["voltage"]) if row.get("voltage") else DEFAULT_CIRCUIT_VOLTAGE
        groups.setdefault(voltage, []).append(row)

    for voltage, group in groups.items():
        circuit = store.add_circuit(
            {
                "name": "Default circuit" if len(groups) == 1 else f"Default circuit {voltage:g} V",
                "amps": DEFAULT_CIRCUIT_AMPS,
                "voltage": voltage,
                "is_main": False,
            }
        )
        for row in group:
            store.update_appliance(row["id"], {"circuit_id": circuit["id"]})
    return store.list_circuits()


def _apply_circuit(store, appliance: dict[str, Any]) -> dict[str, Any]:
    """Check an appliance's circuit and fill its voltage from the circuit when missing.

    Raises:
        StoreError: the circuit id does not exist in this household.
        ValueError:  the main switch was chosen as a home for an appliance, or the stated
                     voltage does not match the circuit's voltage.
    """

    circuit_id = appliance.get("circuit_id")
    if circuit_id is None:
        return appliance
    circuit = store.get_circuit(int(circuit_id))
    if circuit is None:
        raise StoreError(f"circuit {circuit_id} not found")
    if circuit.get("is_main"):
        raise ValueError(
            f"circuit {circuit['name']!r} is the main switch and cannot hold appliances; "
            "assign this appliance to one of its circuits"
        )
    circuit_voltage = float(circuit["voltage"])
    stated = appliance.get("voltage")
    if stated is None:
        appliance["voltage"] = circuit_voltage
    elif abs(float(stated) - circuit_voltage) > 0.01:
        raise ValueError(
            f"appliance voltage {float(stated):g} V does not match circuit "
            f"{circuit['name']!r} ({circuit_voltage:g} V)"
        )
    return appliance


def _saved_list(store: ApplianceStore) -> SavedApplianceList:
    rows = store.list_appliances()
    appliances = [SavedAppliance.from_row(row) for row in rows]
    total = 0.0
    if rows:
        total = float(
            calculate_consumption([to_api_appliance(row) for row in rows])["total_monthly_kwh"]
        )
    return SavedApplianceList(
        count=len(appliances), total_monthly_kwh=round(total, 3), appliances=appliances
    )


@app.get(
    "/household/appliances",
    response_model=SavedApplianceList,
    tags=["household"],
    summary="取得已儲存的家電清單",
)
async def list_saved_appliances(request: Request) -> SavedApplianceList:
    """The persisted household. Calculation endpoints stay stateless; this is the store."""

    return _saved_list(_store(request))


@app.post(
    "/household/appliances",
    response_model=SavedAppliance,
    status_code=201,
    tags=["household"],
    summary="新增一台家電到已儲存清單",
    responses=CALCULATION_ERROR_RESPONSES,
)
async def add_saved_appliance(
    request: Request, payload: ApplianceCreateRequest
) -> SavedAppliance:
    # Validate with the same domain rules the calculators use before persisting, so an
    # impossible appliance can never reach the database.
    appliance = payload.appliance.model_dump()
    store = _store(request)
    _apply_circuit(store, appliance)
    calculate_consumption([appliance])
    row = store.add_appliance(appliance)
    return SavedAppliance.from_row(row)


@app.put(
    "/household/appliances/{appliance_id}",
    response_model=SavedAppliance,
    tags=["household"],
    summary="修改已儲存家電的欄位",
    responses=CALCULATION_ERROR_RESPONSES,
)
async def update_saved_appliance(
    request: Request, appliance_id: int, payload: ApplianceUpdateRequest
) -> SavedAppliance:
    changes = payload.model_dump(exclude_none=True)
    store = _store(request)
    existing = store.get_appliance(appliance_id)
    if existing is None:
        raise StoreError(f"appliance {appliance_id} not found")
    merged = {**existing, **changes}
    _apply_circuit(store, merged)
    if merged.get("voltage") != existing.get("voltage"):
        changes["voltage"] = merged.get("voltage")
    # Validate the merged record with the domain rules before writing anything.
    calculate_consumption([to_api_appliance(merged)])
    row = store.update_appliance(appliance_id, changes)
    if row is None:
        raise StoreError(f"appliance {appliance_id} not found")
    return SavedAppliance.from_row(row)


@app.delete(
    "/household/appliances/{appliance_id}",
    tags=["household"],
    summary="刪除已儲存的家電",
    responses=CALCULATION_ERROR_RESPONSES,
)
async def delete_saved_appliance(request: Request, appliance_id: int) -> dict[str, Any]:
    if not _store(request).delete_appliance(appliance_id):
        raise StoreError(f"appliance {appliance_id} not found")
    return {"deleted": True, "appliance_id": appliance_id}


@app.put(
    "/household/appliances",
    response_model=SavedApplianceList,
    tags=["household"],
    summary="整批覆蓋已儲存的家電（前端「儲存全部」）",
    responses=CALCULATION_ERROR_RESPONSES,
)
async def replace_saved_appliances(
    request: Request, payload: HouseholdReplaceRequest
) -> SavedApplianceList:
    appliances = [item.model_dump() for item in payload.appliances]
    store = _store(request)
    for appliance in appliances:
        _apply_circuit(store, appliance)
    if appliances:
        calculate_consumption(appliances)
    store.replace_appliances(appliances)
    return _saved_list(store)




# --- circuits ----------------------------------------------------------------


@app.get(
    "/household/circuits",
    response_model=CircuitList,
    tags=["household"],
    summary="取得這戶的電路（第一次使用會自動建立預設電路）",
)
async def list_household_circuits(request: Request) -> CircuitList:
    circuits = _ensure_circuits(_store(request))
    return CircuitList(count=len(circuits), circuits=[CircuitOut.from_row(row) for row in circuits])


@app.post(
    "/household/circuits",
    response_model=CircuitOut,
    status_code=201,
    tags=["household"],
    summary="新增一條電路（名稱、安培、電壓；可設為全戶總開關）",
    responses=CALCULATION_ERROR_RESPONSES,
)
async def add_household_circuit(request: Request, payload: CircuitIn) -> CircuitOut:
    row = _store(request).add_circuit(payload.model_dump())
    return CircuitOut.from_row(row)


@app.put(
    "/household/circuits/{circuit_id}",
    response_model=CircuitOut,
    tags=["household"],
    summary="修改一條電路（安培可改；有家電時不可改電壓、不可改為總開關）",
    responses=CALCULATION_ERROR_RESPONSES,
)
async def update_household_circuit(
    request: Request, circuit_id: int, payload: CircuitUpdateRequest
) -> CircuitOut:
    store = _store(request)
    existing = store.get_circuit(circuit_id)
    if existing is None:
        raise StoreError(f"circuit {circuit_id} not found")
    changes = payload.model_dump(exclude_none=True)

    assigned = [
        row for row in store.list_appliances()
        if int(row.get("circuit_id") or 0) == circuit_id
    ]
    if (
        "voltage" in changes
        and assigned
        and abs(float(changes["voltage"]) - float(existing["voltage"])) > 0.01
    ):
        raise ValueError(
            f"cannot change the voltage of {existing['name']!r} while "
            f"{len(assigned)} appliance(s) are on it; move them first"
        )
    if changes.get("is_main") and assigned:
        raise ValueError(
            f"cannot make {existing['name']!r} the main switch while "
            f"{len(assigned)} appliance(s) are on it; move them first"
        )

    row = store.update_circuit(circuit_id, changes)
    if row is None:
        raise StoreError(f"circuit {circuit_id} not found")
    return CircuitOut.from_row(row)


@app.delete(
    "/household/circuits/{circuit_id}",
    tags=["household"],
    summary="刪除一條電路（還有家電在這條電路上時會拒絕）",
    responses=CALCULATION_ERROR_RESPONSES,
)
async def delete_household_circuit(request: Request, circuit_id: int) -> dict[str, Any]:
    store = _store(request)
    existing = store.get_circuit(circuit_id)
    if existing is None:
        raise StoreError(f"circuit {circuit_id} not found")
    assigned = [
        row for row in store.list_appliances()
        if int(row.get("circuit_id") or 0) == circuit_id
    ]
    if assigned:
        raise ValueError(
            f"circuit {existing['name']!r} still has {len(assigned)} appliance(s); "
            "move them to another circuit first"
        )
    if not store.delete_circuit(circuit_id):
        raise StoreError(f"circuit {circuit_id} not found")
    return {"deleted": True, "circuit_id": circuit_id}


@app.post(
    "/calculate/loads",
    response_model=MultiLoadResponse,
    tags=["calculations"],
    summary="每條電路各自的負載檢查＋全屋總瓦數（總開關可選填）",
    responses=CALCULATION_ERROR_RESPONSES,
)
async def calculate_circuit_loads_endpoint(payload: MultiLoadRequest) -> MultiLoadResponse:
    result = estimate_circuit_loads(
        [circuit.model_dump() for circuit in payload.circuits],
        [appliance.model_dump() for appliance in payload.appliances],
        safety_margin=payload.safety_margin,
        phases=payload.phases,
    )
    return MultiLoadResponse(**result)


@app.post(
    "/household/dashboard",
    response_model=DashboardResponse,
    tags=["household"],
    summary="一次取得儀表板所需的全部計算（用電量、電費、負載、建議）",
    responses=CALCULATION_ERROR_RESPONSES,
)
async def household_dashboard(request: Request, payload: DashboardRequest) -> DashboardResponse:
    """One round trip for the whole dashboard.

    Replaces the frontend's client-side arithmetic: every number here comes from the
    tested calculators, so the UI never re-implements a formula or hard-codes a tariff.
    """

    if payload.appliances is not None:
        appliances = [item.model_dump() for item in payload.appliances]
        source = "request"
    else:
        rows = _store(request).list_appliances()
        appliances = [to_api_appliance(row) for row in rows]
        source = "saved"

    rows = [
        {
            "id": int(item.get("appliance_id") or index + 1),
            "name": item["name"],
            "category": item.get("category"),
            "power_watts": item["power_watts"],
            "hours_per_day": item["hours_per_day"],
            "days_per_month": item.get("days_per_month", 30),
            "quantity": item.get("quantity", 1),
            "voltage": item.get("voltage"),
            "power_factor": item.get("power_factor"),
        }
        for index, item in enumerate(appliances)
    ]

    tariff_options = {
        "plan_id": payload.plan_id,
        "month": payload.month,
        "season": payload.season,
        "billing_period": payload.billing_period,
        "billing_months": payload.billing_months,
        "peak_share": payload.peak_share,
    }

    # Exceptions belong to a date, so scope them to the month being reported.
    consumption = calculate_consumption(
        appliances, month=payload.month, year=getattr(payload, "year", None)
    )
    # Even an empty household must render: bill 0 kWh and show the applicable rate.
    bill = calculate_bill(float(consumption["total_monthly_kwh"]), **tariff_options)

    load = None
    if appliances:
        load = estimate_load(
            appliances,
            voltage=payload.voltage,
            load_limit_amps=payload.load_limit_amps,
            safety_margin=payload.safety_margin,
            phases=payload.phases,
            breaker_amps=payload.breaker_amps,
            circuit_label=payload.circuit_label,
        )

    recommendations = None
    if payload.include_recommendations and appliances:
        recommendations = generate_recommendations(
            appliances,
            month=payload.month,
            plan_id=payload.plan_id,
            top_n=payload.top_n,
            max_recommendations=payload.max_recommendations,
        )

    summary = {
        "total_monthly_kwh": consumption["total_monthly_kwh"],
        "total_daily_kwh": consumption["total_daily_kwh"],
        "estimated_monthly_cost_twd": bill["total_amount"],
        "effective_rate_per_kwh": bill["effective_rate_per_kwh"],
        "season_label_zh": bill["season_label_zh"],
        "season_label_en": bill["season_label_en"],
        "estimated_total_current_amps": load["estimated_total_current_amps"] if load else None,
        "load_verdict": load["verdict"] if load else None,
        "load_severity": load["severity"] if load else None,
        "highest_consumption_appliance": consumption["highest_consumption_appliance"],
        "potential_monthly_saving_kwh": (
            recommendations["total_potential_monthly_saving_kwh"] if recommendations else None
        ),
        "potential_monthly_saving_twd": (
            recommendations["total_potential_monthly_saving_twd"] if recommendations else None
        ),
        "currency": "TWD",
    }

    return DashboardResponse(
        source=source,
        appliance_count=len(appliances),
        appliances=[SavedAppliance(**row) for row in rows],
        consumption=ConsumptionResponse(**consumption),
        bill=CostResponse(**bill),
        load=LoadResponse(**load) if load else None,
        recommendations=RecommendationResponse(**recommendations) if recommendations else None,
        summary=summary,
    )


# --- Reference endpoints -----------------------------------------------------


@app.get(
    "/appliances/presets",
    response_model=PresetsResponse,
    tags=["reference"],
    summary="前端「家電庫」用的預設值（功率、電壓、迴路上限、參考費率）",
)
async def get_appliance_presets() -> PresetsResponse:
    """Replaces the hard-coded appliance list, 1650 W ceiling and 3.5 TWD rate."""

    return PresetsResponse(**catalog_presets())


@app.get(
    "/tariffs",
    response_model=TariffListResponse,
    tags=["reference"],
    summary="取得可用的電價方案與級距資料",
)
async def get_tariffs() -> TariffListResponse:
    """Lets the frontend build the tariff selector and show the official tier table."""

    data = load_tariffs()
    return TariffListResponse(
        schema_version=data.get("schema_version", "unknown"),
        updated_at=data.get("updated_at"),
        default_plan_id=data["default_plan_id"],
        notes=data.get("notes", []),
        plans=list_plans(),
    )


@app.get(
    "/appliances",
    tags=["reference"],
    summary="取得家用電器參考資料（典型功率、電壓與使用時數）",
)
async def get_appliances() -> dict[str, Any]:
    """Reference values Member A can use as form defaults, and Member B can mirror."""

    return catalog_summary()


@app.get("/health", response_model=HealthResponse, tags=["reference"], summary="健康檢查")
async def health(request: Request) -> HealthResponse:
    data = load_tariffs()
    # The catalogue size is a constant of the data file, so read it directly instead of
    # building the whole summary payload just to count it.
    catalogue = load_appliance_catalog()
    return HealthResponse(
        status="ok",
        service="VoltSpace Calculation API",
        version=__version__,
        tariff_schema_version=data.get("schema_version", "unknown"),
        tariff_default_plan=data["default_plan_id"],
        appliance_catalog_count=len(catalogue["appliances"]),
        storage=storage_describe(request.app.state.store),
    )


@app.get("/api", include_in_schema=False)
async def api_index() -> dict[str, Any]:
    """Machine-readable index of the endpoints (the UI itself is served at ``/``)."""

    return {
        "service": "VoltSpace Calculation API",
        "version": __version__,
        "docs": "/docs",
        "ui": "/",
        "endpoints": [
            "POST /calculate/consumption",
            "POST /calculate/cost",
            "POST /calculate/load",
            "POST /calculate/loads",
            "POST /recommendations",
            "POST /simulate",
            "GET  /tariffs",
            "GET  /appliances",
            "GET  /appliances/presets",
            "GET  /household/appliances",
            "POST /household/appliances",
            "PUT  /household/appliances/{id}",
            "DELETE /household/appliances/{id}",
            "PUT  /household/appliances",
            "POST /household/dashboard",
            "GET  /household/circuits",
            "POST /household/circuits",
            "PUT  /household/circuits/{id}",
            "DELETE /household/circuits/{id}",
            "GET  /health",
        ],
    }


# --- The web UI --------------------------------------------------------------
# Mounted last so it never shadows an API route. ``/`` serves index.html; the assets live
# under ``/app`` so they cannot collide with API paths.

# The frontend has no build step, so filenames never change and there is no content hash
# to bust a cache. Without an explicit header a browser applies *heuristic* freshness from
# Last-Modified and keeps serving an old app.js/index.html - which looks exactly like "my
# change did not appear". Say no-cache so every load revalidates (cheap: a 304 with ETag).
NO_CACHE = {"Cache-Control": "no-cache, must-revalidate"}

# Files whose modification time versions the asset URLs. Any edit changes the query
# string, so a browser cannot pair new HTML with an old cached app.js - which is exactly
# how the language button appeared without working.
VERSIONED_ASSETS = ("index.html", "app.js", "app.css")


def asset_version() -> str:
    latest = 0
    for name in VERSIONED_ASSETS:
        try:
            latest = max(latest, int((WEB_DIR / name).stat().st_mtime_ns))
        except OSError:
            continue
    return str(latest)


class NoCacheStaticFiles(StaticFiles):
    """StaticFiles that always revalidates, for an unbuilt frontend."""

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers.update(NO_CACHE)
        return response


if WEB_DIR.is_dir():
    app.mount("/app", NoCacheStaticFiles(directory=WEB_DIR), name="app-assets")

    @app.get("/", include_in_schema=False)
    async def ui_index() -> HTMLResponse:
        # Rendered rather than served as a file, so __ASSET_VERSION__ can be filled in.
        html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
        return HTMLResponse(
            html.replace("__ASSET_VERSION__", asset_version()), headers=NO_CACHE
        )
