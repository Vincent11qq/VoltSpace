                "message_zh": (
                    f"已選擇 {special_rule.get('name_zh', resolved_season)}。"
                    "累進／單一費率沿用指定季節；時間電價依特殊日離峰費率估算。"
                ),
                "message_en": (
                    f"{special_rule.get('name_en', resolved_season)} selected. "
                    "Tiered/flat plans use the mapped season; time-of-use uses the off-peak rate."
                ),
            }
        )

    if value <= 0:
        # Keep the response shape stable for the frontend: a zero-usage bill still
        # reports the rate that would have applied, with 0 kWh and 0 TWD.
        warnings.append(
            {
                "code": "no_consumption",
                "message_zh": "用電量為 0，因此電費為 0 元；以下級距僅供對照費率。",
                "message_en": "Consumption is 0, so the bill is 0 TWD; the tiers below only show the applicable rates.",
            }
        )
    else:
        warnings.append(
            {
                "code": "estimate_only",
                "message_zh": (
                    "此為依 VoltSpace 電價表計算的估算值。實際帳單還包含計費期間、"
                    "分攤方式，以及房東可能採用的轉售費率。"
                ),
                "message_en": (
                    "This is an estimate based on the VoltSpace tariff table. The real bill also "
                    "includes metering, proration and possibly a landlord's resale price."
                ),
            }
        )

    bill = BillBreakdown(
        plan_id=plan["id"],
        plan_name_en=plan.get("name_en"),
        plan_name_zh=plan.get("name_zh"),
        plan_type=str(plan_type),
        season=resolved_season,
        consumption_kwh=value,
        total_amount=total,
        effective_rate_per_kwh=(total / value) if value > 0 else 0.0,
        billing_months=months,
        is_estimate=bool(plan.get("is_estimate", False)),
        lines=lines,
        warnings=warnings,
    )
    return bill.as_dict()


def _plan_from(data: Mapping[str, Any], plan_id: str | None) -> dict[str, Any]:
    resolved = plan_id or data.get("default_plan_id")
    plans = data["plans"]
    if resolved not in plans:
        raise TariffError(
            f"unknown tariff plan '{resolved}'. Available: {', '.join(sorted(plans))}",
            code="unknown_plan",
        )
    return plans[resolved]


def compare_plans(
    consumption_kwh: float,
    *,
    month: int | None = None,
    billing_period: str = "monthly",
    peak_share: float = 0.5,
) -> dict[str, Any]:
    """Estimate the same consumption under every available plan, cheapest first."""

    data = load_tariffs()
    results = [
        calculate_bill(
            consumption_kwh,
            plan_id=plan_id,
            month=month,
            billing_period=billing_period,
            peak_share=peak_share,
        )
        for plan_id in data["plans"]
    ]
    results.sort(key=lambda item: item["total_amount"])
    return {
        "consumption_kwh": _round(float(consumption_kwh), 3),
        "cheapest_plan_id": results[0]["plan_id"] if results else None,
        "plans": results,
    }


def annual_seasonal_estimate(
    monthly_kwh: float,
    *,
    plan_id: str | None = None,
) -> dict[str, Any]:
    """Estimate a full year: 4 summer months + 8 non-summer months."""

    summer = calculate_bill(monthly_kwh, plan_id=plan_id, season=SUMMER, billing_period="monthly")
    non_summer = calculate_bill(
        monthly_kwh, plan_id=plan_id, season=NON_SUMMER, billing_period="monthly"
    )
    annual = summer["total_amount"] * 4 + non_summer["total_amount"] * 8
    return {
        "monthly_kwh": _round(float(monthly_kwh), 3),
        "summer_monthly_amount": summer["total_amount"],
        "non_summer_monthly_amount": non_summer["total_amount"],
        "annual_amount": _round(annual),
        "annual_amount_rounded": int(round(annual)),
        "average_monthly_amount": _round(annual / 12),
        "currency": "TWD",
        "summer_months": 4,
        "non_summer_months": 8,
    }
