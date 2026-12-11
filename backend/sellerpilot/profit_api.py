"""Local Profit Intelligence reporting, scenario and export endpoints."""

import csv
import io
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Path, Request
from fastapi.responses import Response
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from pydantic import BaseModel

from sellerpilot.config import CURRENCY, IST, Mode
from sellerpilot.domain.metrics import complete_total, tacos
from sellerpilot.domain.profit import CostProfile, Observation, ProfitResult, ProfitSignal, calculate, display, divide
from sellerpilot.profit_repository import ProfitRepository
from sellerpilot.profit_scenario import Scenario, simulate

MAX_RANGE = 90
ROLLUP_FIELDS = (
    "gross_revenue", "net_sales", "ads_spend", "ad_attributed_sales", "incremental_sales_estimate",
    "contribution_before_ads", "contribution_after_ads", "operating_profit", "refund_amount", "return_impact",
)


class Window(BaseModel):
    start: date
    end: date
    settlements_reconciled: bool = False


class ProfileWrite(BaseModel):
    model_config = {"extra": "forbid"}

    effective_from: date
    profile: CostProfile


class Row(BaseModel):
    sku_id: int
    sku: str
    asin: str | None
    name: str
    profile: CostProfile
    profile_id: int | None
    effective_from: date | None
    profile_changed: bool
    observation: Observation
    metrics: ProfitResult


class AsinRow(BaseModel):
    asin: str
    skus: list[str]
    metrics: dict[str, Decimal | None]


class Report(Window):
    mode: Mode
    currency: str = CURRENCY
    attribution_days: int
    products: list[Row]
    asins: list[AsinRow]


class ScenarioResponse(BaseModel):
    observation: Observation
    metrics: ProfitResult
    estimated_incremental_orders: Decimal
    estimated_total_orders: Decimal


def validate_day(day):
    if not date(2000, 1, 1) <= day <= datetime.now(IST).date():
        raise HTTPException(422, "Choose a valid date no later than today in India")


def period(start: date, end: date, settlements_reconciled: bool = False):
    validate_day(start)
    validate_day(end)
    if not 0 <= (end - start).days < MAX_RANGE:
        raise HTTPException(422, "Choose an inclusive reporting range of at most 90 days")
    return Window(start=start, end=end, settlements_reconciled=settlements_reconciled)


def asin_rollups(rows):
    groups = defaultdict(list)
    for row in rows:
        if row.asin:
            groups[row.asin].append(row)
    for asin, variants in sorted(groups.items()):
        if len(variants) == 1:
            values = variants[0].metrics.model_dump(exclude={"signal", "costs", "warnings"})
        else:
            values = {
                field: complete_total(getattr(row.metrics, field) for row in variants) for field in ROLLUP_FIELDS
            }
            net, ads = values["net_sales"], values["ads_spend"]
            values["tacos_pct"] = tacos(ads, net) if net is not None and net > 0 else None
            # Order counts can overlap across SKUs in the same purchase.
            values["profit_per_order"] = None
        yield AsinRow(asin=asin, skus=[row.sku for row in variants], metrics=values)


def build_report(repo, settings, window):
    rows = []
    for meta, profile, version, effective, changed, observation, template in repo.products(
        window.start, window.end, window.settlements_reconciled
    ):
        usable = profile.model_copy(update={"costs": {}, "incrementality_pct": None}) if changed else profile
        metrics = calculate(observation, usable, estimated_source="demo_fixture" if template else "entered_estimate")
        if changed:
            metrics.warnings.insert(0, "The cost profile changes inside this period. Select dates covered by one profile.")
            metrics.signal = ProfitSignal(reason="Cost profile changes inside the reporting period")
        metrics.signal = metrics.signal.model_copy(update={
            "mode": settings.mode, "sku_id": meta["sku_id"], "start": window.start, "end": window.end,
            "attribution_days": settings.attribution_days,
        })
        rows.append(Row(
            **meta, profile=profile, profile_id=version, effective_from=effective, profile_changed=changed,
            observation=observation, metrics=metrics,
        ))
    return Report(**window.model_dump(), mode=settings.mode, attribution_days=settings.attribution_days,
                  products=rows, asins=list(asin_rollups(rows)))


EXPORT_FIELDS = tuple(key for key in ProfitResult.model_fields if key not in {"costs", "warnings", "signal"})


def export_rows(report, grain):
    # Both views have defined stable columns, including blank values for unavailable metrics.
    prefix = ("mode", "currency", "start", "end", "attribution_days", "grain", "sku", "asin")
    yield prefix + EXPORT_FIELDS + ("sales_source", "ads_source", "cost_sources", "warnings")
    window = (report.mode.value, report.currency, report.start.isoformat(), report.end.isoformat(), report.attribution_days, grain)
    if grain == "sku":
        for row in report.products:
            costs = "; ".join(f"{line.component.value}: {line.source}" for line in row.metrics.costs)
            yield window + (row.sku, row.asin) + tuple(getattr(row.metrics, field) for field in EXPORT_FIELDS) + (
                row.observation.sales_source, row.observation.ads_source, costs, " | ".join(row.metrics.warnings),
            )
    else:
        for row in report.asins:
            yield window + (", ".join(row.skus), row.asin) + tuple(row.metrics.get(field) for field in EXPORT_FIELDS) + (
                None, None, None, "Check SKU detail for source evidence and missing costs",
            )


def csv_value(value):
    if isinstance(value, str) and (value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n"))):
        return "'" + value
    return value


def export_response(report, grain, file_type):
    rows = export_rows(report, grain)
    if file_type == "csv":
        buffer = io.StringIO(newline="")
        writer = csv.writer(buffer)
        writer.writerows(tuple(csv_value(value) for value in row) for row in rows)
        content = buffer.getvalue().encode("utf-8-sig")
        mime = "text/csv"
    else:
        workbook = Workbook(write_only=True)
        sheet = workbook.create_sheet("Profit " + grain.upper())
        sheet.freeze_panes = "A2"
        for row in rows:
            cells = []
            for value in row:
                if isinstance(value, Decimal) and len(value.as_tuple().digits) > 15:
                    value = str(value)
                cell = WriteOnlyCell(sheet, value=value)
                if isinstance(value, str):
                    cell.data_type = "s"
                cells.append(cell)
            sheet.append(cells)
        buffer = io.BytesIO()
        workbook.save(buffer)
        content = buffer.getvalue()
        mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    filename = f"sellerpilot-profit-{grain}-{report.start.isoformat()}-{report.end.isoformat()}.{file_type}"
    return Response(content, media_type=mime, headers={"Content-Disposition": f'attachment; filename="{filename}"'})


def create_profit_router(engine, settings):
    repo = ProfitRepository(engine, settings)

    def available():
        if settings.mode not in {Mode.DEMO, Mode.MANUAL}:
            raise HTTPException(403, "Profit Intelligence is available for local Demo and Manual data")

    def local_write(request: Request, marker: Annotated[str | None, Header(alias="X-SellerPilot-Profit")] = None):
        if marker != "1" or request.headers.get("sec-fetch-site") == "cross-site":
            raise HTTPException(403, "Profit profile writes require a local workspace request")

    router = APIRouter(prefix="/api/v1/profit", tags=["Profit Intelligence"], dependencies=[Depends(available)])

    def get_product(sku_id, window):
        row = next((product for product in build_report(repo, settings, window).products if product.sku_id == sku_id), None)
        if row is None:
            raise HTTPException(404, "SKU not found in this account")
        return row

    @router.get("", response_model=Report)
    def report(window: Annotated[Window, Depends(period)]):
        return build_report(repo, settings, window)

    @router.get("/export")
    def export(window: Annotated[Window, Depends(period)], format: Literal["csv", "xlsx"] = "csv",
               grain: Literal["sku", "asin"] = "sku"):
        return export_response(build_report(repo, settings, window), grain, format)

    @router.post("/{sku_id}/profile", status_code=201, dependencies=[Depends(local_write)])
    def save(sku_id: Annotated[int, Path(gt=0)], body: ProfileWrite):
        validate_day(body.effective_from)
        identifier = repo.save(sku_id, body.effective_from, body.profile)
        if identifier is None:
            raise HTTPException(404, "SKU not found in this account")
        return {"id": identifier, "effective_from": body.effective_from}

    @router.post("/{sku_id}/simulate", response_model=ScenarioResponse)
    def scenario(sku_id: Annotated[int, Path(gt=0)], window: Annotated[Window, Depends(period)], body: Scenario):
        row = get_product(sku_id, window)
        if row.profile_changed:
            raise HTTPException(422, "Choose a baseline period covered by one cost profile")
        return simulate(row.profile, row.observation, body)

    @router.get("/{sku_id}/optimization", response_model=ProfitSignal)
    def optimization(sku_id: Annotated[int, Path(gt=0)], window: Annotated[Window, Depends(period)]):
        return get_product(sku_id, window).metrics.signal

    return router
