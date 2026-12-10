    appliances: list[ApplianceIn] = Field(min_length=0, max_length=200)


class DashboardRequest(TariffOptions):
    """Everything the dashboard needs in a single request.

    ``appliances`` may be omitted, in which case the saved household is used. That lets
    the UI render an unsaved scratchpad *and* the persisted list with one code path.
    """

    model_config = ConfigDict(extra="forbid")

    appliances: list[ApplianceIn] | None = Field(
        default=None,
        max_length=200,
        description="Use these instead of the saved household (for live editing).",
    )
    load_limit_amps: float | None = Field(
        default=None, gt=0, le=1000, description="迴路／插座的上限（安培）。"
    )
    voltage: Voltage | None = Field(
        default=None,
        description="住處供電電壓，用於沒有標示電壓的家電（未提供則為 110V）。",
    )
    circuit_label: str | None = Field(
        default=None,
        max_length=120,
        description="目前選用的迴路名稱（由 UI 帶入），只用於回顯，不影響計算。",
    )
    breaker_amps: float | None = Field(default=None, gt=0, le=1000)
    safety_margin: float = Field(default=0.8, ge=0.1, le=1.0)
    phases: Literal[1, 3] = Field(default=1)
    include_recommendations: bool = Field(
        default=True, description="設為 false 可略過規則式建議，加快回應。"
    )
    top_n: int | None = Field(default=None, ge=1, le=50)
    max_recommendations: int = Field(default=8, ge=1, le=100)


class DashboardResponse(BaseModel):
    source: Literal["saved", "request"]
    appliance_count: int
    appliances: list[SavedAppliance]
    consumption: ConsumptionResponse
    bill: CostResponse
    load: LoadResponse | None = None
    recommendations: RecommendationResponse | None = None
    product_recommendations: list[dict[str, Any]] = Field(default_factory=list)
    summary: dict[str, Any] = Field(
        default_factory=dict,
        description="給 UI 直接顯示的關鍵數字（總度數、電費、電流、可節省量）。",
    )


class CatalogPresetOut(BaseModel):
    key: str
    name_zh: str
    name_en: str
    category: str
    power_watts: float
    power_range_watts: list[float]
    voltage: float
    hours_per_day: float
    days_per_month: int
    is_high_power: bool
    always_on: bool


class CircuitPresetOut(BaseModel):
    label_zh: str
    label_en: str
    amps: float
    voltage: float
    max_watts: float


class PresetsResponse(BaseModel):
    defaults: dict[str, Any]
    presets: list[CatalogPresetOut]
    circuits: list[CircuitPresetOut]
    default_circuit_amps: float
    default_voltage: float
    default_plan_id: str
    reference_rate_per_kwh: float
    reference_season: str


class ErrorResponse(BaseModel):
    """Shape of every 4xx/5xx body VoltSpace returns."""

    error: bool = True
    code: str
    message: str
    field: str | None = None
    details: Any | None = None
