"""Inventory, pricing and competitor intelligence over authorized local observations."""
from datetime import datetime, timedelta
from decimal import Decimal
from hashlib import sha256
import json
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import Field
from sqlalchemy.orm import Session

from sellerpilot import operations_repository as repo
from sellerpilot.autopilot import audited
from sellerpilot.config import IST, Mode
from sellerpilot.domain.operations import PriceScenario, SettingsModel, StockPolicy, price_evaluation
from sellerpilot.domain.profit import calculate
from sellerpilot.import_repository import find_account, locked_account
from sellerpilot.listing_repository import product
from sellerpilot.profit_repository import ProfitRepository


class Watch(SettingsModel):
    asin: str = Field(pattern=r"^[A-Z0-9]{10}$")
    label: str = Field(default="", max_length=80)
    enabled: bool = True


class PreviewInput(PriceScenario):
    comparison_asin: str | None = Field(default=None, pattern=r"^[A-Z0-9]{10}$")


class ApprovePrice(SettingsModel):
    scenario: PreviewInput
    token: str = Field(pattern=r"^[a-f0-9]{64}$")
    approved: bool = False


def finance_rows(engine, cfg, today, prior=False):
    end = today - timedelta(days=29 if prior else 1)
    start = end - timedelta(days=27)
    return list(ProfitRepository(engine, cfg).products(start, end, False))


def decimal_response(value):
    return JSONResponse(jsonable_encoder(value, custom_encoder={Decimal: str}))


def pricing_cards(rows, quotes):
    products = []
    for meta, profile, _, _, changed, observation, demo in rows:
        economics = calculate(observation, profile, estimated_source="demo_fixture" if demo else "entered_estimate")
        prices = quotes[meta["sku_id"]]
        actual = next((row for row in prices if row["offer_type"] == "item"), None)
        products.append({
            **meta, "current_price": actual, "sales_units": observation.units, "sales": observation.revenue,
            "margin_pct": economics.return_adjusted_margin_pct, "target_margin": profile.target_margin_pct,
            "profile_changed": changed, "price_history": prices,
        })
    return products


def price_preview(scenario, row, quotes, watch, today):
    meta, profile, profile_id, _, changed, observation, _ = row
    current_history = repo.comparable(quotes[meta["sku_id"]], "item", scenario.price_basis)
    current = current_history[0] if current_history else None
    market = repo.comparable(quotes[scenario.comparison_asin], "item", scenario.price_basis) if scenario.comparison_asin in watch else []
    calculation = price_evaluation(scenario, observation, profile)
    if changed:
        calculation = {**calculation, "qualified": False, "minimum_price": None,
                       "reason": "The cost profile changed within the observed 28-day period. Wait for a consistent period."}
    fresh = current is not None and (today - current["day"]).days <= 7
    allowed = bool(calculation["qualified"] and fresh and current["price"] != scenario.price)
    report = {**calculation, "current": current, "comparison": market[0] if market else None,
              "price_basis": scenario.price_basis, "can_approve": allowed,
              "review_note": "Ready for local approval." if allowed else
              "Approval requires a changed price above the floor and an item quote on the same tax basis within seven days."}
    # Bind approval to the scenario and the exact economics, observed quote and comparison it was reviewed against.
    evidence = [today.isoformat(), meta["sku_id"], profile_id, profile.model_dump(mode="json"),
                observation.model_dump(mode="json"), scenario.model_dump(mode="json"), report]
    token = sha256(json.dumps(evidence, default=str, sort_keys=True).encode()).hexdigest()
    return {**report, "token": token}


def alerts(inventory, cards, previous, competitors, today):
    watch = []
    for item in inventory:
        stock = item["stock"]
        if not stock or not item["fresh"]:
            continue
        risk = item["inventory_risk"]
        sku = item["sku"]
        if risk in {"out_of_stock", "critical", "recovering", "reorder", "excess"}:
            labels = {"out_of_stock": "Unavailable for sale", "critical": "Critical stock cover",
                      "recovering": "Recent stock interruption", "reorder": "Review replenishment",
                      "excess": "Review controlled clearance"}
            watch.append({"id": f"stock:{sku}:{stock['day']}:{risk}", "title": f"{sku} · {labels[risk]}",
                          "detail": f"{stock['available']} fulfillable units", "path": "/inventory"})
        previous_stock = [row for row in item["history"] if row["day"] < stock["day"]
                          and row.get("location") == stock["location"] and row.get("available") is not None]
        if previous_stock and stock["available"] is not None:
            prior = previous_stock[-1]["available"]
            if abs(stock["available"] - prior) >= max(5, prior * .20):
                watch.append({"id": f"stock-change:{sku}:{stock['day']}", "title": f"{sku} · Material stock change",
                              "detail": f"{prior} → {stock['available']} fulfillable units", "path": "/inventory"})
    for item in cards:
        margin, prior, goal = item["margin_pct"], previous.get(item["sku_id"]), item["target_margin"]
        if margin is not None and prior is not None and prior - margin >= 5:
            watch.append({"id": f"margin-drop:{item['sku_id']}:{today}", "title": f"{item['sku']} · Contribution margin fell",
                          "detail": f"{prior}% → {margin}% after ads across two 28-day periods", "path": "/pricing"})
        if margin is not None and (margin < 0 or (goal is not None and margin < goal)):
            watch.append({"id": f"pricing:{item['sku_id']}:{today}", "title": f"{item['sku']} · Review price against your margin floor",
                          "detail": f"Observed contribution margin after ads {margin}%", "path": "/pricing"})
        price = item["current_price"]
        if price and (today - price["day"]).days <= 7 and item["pricing_opportunity"]:
            watch.append({"id": f"quote-floor:{item['sku_id']}:{today}", "title": f"{item['sku']} · Observed price is below scenario floor",
                          "detail": "Review the current offer against the fixed-volume contribution scenario.", "path": "/pricing"})
    for item in competitors:
        rows = item["price_history"]
        if not rows or (today - rows[0]["day"]).days > 7 or rows[0]["tax_basis"] == "unknown":
            continue
        latest = rows[0]
        relevant = [row for row in repo.comparable(rows, latest["offer_type"], latest["tax_basis"])
                    if row["day"] < latest["day"]]
        if relevant and abs(latest["price"] - relevant[0]["price"]) / relevant[0]["price"] >= Decimal(".05"):
            watch.append({"id": f"market:{item['asin']}:{latest['day']}", "title": f"{item['asin']} · Material observed price change",
                          "detail": f"₹{relevant[0]['price']} → ₹{latest['price']} ({latest['offer_type']} price)",
                          "path": "/competitors"})
    return watch[:40]


def create_operations_router(engine, cfg):
    router = APIRouter(prefix="/api/v1/operations", tags=["operations"])

    def today():
        return datetime.now(IST).date()

    def available():
        if cfg.mode not in (Mode.DEMO, Mode.MANUAL):
            raise HTTPException(409, "The local operations workspace requires Demo or Manual mode.")

    def writable(x_sellerpilot_operations: Annotated[str | None, Header()] = None,
                 sec_fetch_site: Annotated[str | None, Header()] = None):
        available()
        if x_sellerpilot_operations != "1" or sec_fetch_site == "cross-site":
            raise HTTPException(403, "Use the local operations workspace.")

    def watch_set(session, account):
        return {key[len(repo.WATCH):] for key, value in repo.configurations(session, account, repo.WATCH) if value.get("enabled")}

    def row_for(sku_id, day):
        row = next((row for row in finance_rows(engine, cfg, day) if row[0]["sku_id"] == sku_id), None)
        if not row:
            raise HTTPException(404, "Select a SKU in this workspace.")
        return row

    def cards_with_floor(rows, quotes, day):
        cards = pricing_cards(rows, quotes)
        for row, card in zip(rows, cards):
            current = card["current_price"]
            card["reference_floor"] = None
            card["pricing_opportunity"] = False
            if (current and current["tax_basis"] in {"exclusive", "inclusive"} and current["price"] <= 1_000_000
                    and (card["target_margin"] is None or card["target_margin"] < 100)):
                comparison = PreviewInput(price=current["price"].quantize(Decimal(".01")),
                                          price_basis=current["tax_basis"],
                                          target_margin=card["target_margin"] or 0)
                result = price_preview(comparison, row, quotes, (), day)
                card["reference_floor"] = result["minimum_price"]
                card["pricing_opportunity"] = result["minimum_price"] is not None and current["price"] < result["minimum_price"]
        return cards

    @router.get("/inventory", dependencies=[Depends(available)])
    def inventory():
        with Session(engine) as session:
            return {"mode": cfg.mode, "as_of": today(), "products": repo.inventory(session, find_account(session, cfg.mode), today())}

    @router.put("/inventory/{sku_id}", dependencies=[Depends(writable)])
    def policy(sku_id: int, payload: StockPolicy):
        with Session(engine) as session, session.begin():
            account = locked_account(session, cfg.mode)
            if product(session, account, sku_id) is None:
                raise HTTPException(404, "Select a SKU in the current workspace.")
            repo.set_configuration(session, account, repo.STOCK + str(sku_id), payload.model_dump())
            audited(session, account, "stock_policy_saved", {"sku_id": sku_id})
            return {"status": "saved"}

    @router.get("/pricing", dependencies=[Depends(available)])
    def pricing():
        day = today()
        with Session(engine) as session:
            account = find_account(session, cfg.mode)
            quotes = repo.prices(session, account, day)
            market = repo.tracked(session, account, day, quotes)
            history = [value for _, value in repo.configurations(session, account, repo.PRICE)[:60]]
        return decimal_response({"mode": cfg.mode, "as_of": day, "products": cards_with_floor(finance_rows(engine, cfg, day), quotes, day),
                                 "competitors": market, "approvals": history})

    @router.post("/pricing/{sku_id}/preview", dependencies=[Depends(writable)])
    def preview(sku_id: int, payload: PreviewInput):
        day = today()
        with Session(engine) as session:
            account = find_account(session, cfg.mode)
            return decimal_response(price_preview(payload, row_for(sku_id, day), repo.prices(session, account, day),
                                                  watch_set(session, account), day))

    @router.post("/pricing/{sku_id}/approve", dependencies=[Depends(writable)])
    def approve(sku_id: int, payload: ApprovePrice):
        from sellerpilot.planning_api import autopilot_state, ensure_open

        if not payload.approved:
            raise HTTPException(422, "Explicit approval is required for the local proposal.")
        day = today()
        with Session(engine) as session, session.begin():
            account = locked_account(session, cfg.mode)
            ensure_open(autopilot_state(session, account))
            value = price_preview(payload.scenario, row_for(sku_id, day), repo.prices(session, account, day),
                                  watch_set(session, account), day)
            if value["token"] != payload.token:
                raise HTTPException(409, "The offer, costs or scenario changed. Generate a new preview.")
            if not value["can_approve"]:
                raise HTTPException(422, value["review_note"])
            key = repo.PRICE + payload.token
            existing = repo.configuration(session, account, key)
            if existing:
                return existing["configuration"]
            record = {"sku_id": sku_id, "status": "approved_local", "day": day.isoformat(),
                      "price": str(payload.scenario.price), "minimum_price": str(value["minimum_price"]),
                      "margin_pct": str(value["margin_pct"]), "price_basis": value["price_basis"],
                      "token": payload.token, "amazon": "unconnected"}
            repo.set_configuration(session, account, key, record)
            audited(session, account, "price_proposal_approved", {"sku_id": sku_id})
            return record

    @router.get("/competitors", dependencies=[Depends(available)])
    def competitors():
        day = today()
        with Session(engine) as session:
            account = find_account(session, cfg.mode)
            return decimal_response({"mode": cfg.mode, "as_of": day,
                                     "competitors": repo.tracked(session, account, day, repo.prices(session, account, day))})

    @router.put("/competitors", dependencies=[Depends(writable)])
    def track(payload: Watch):
        with Session(engine) as session, session.begin():
            account = locked_account(session, cfg.mode)
            key = repo.WATCH + payload.asin
            current = watch_set(session, account)
            if payload.enabled and payload.asin not in current and len(current) >= 50:
                raise HTTPException(422, "This workspace can monitor up to 50 ASINs.")
            repo.set_configuration(session, account, key, payload.model_dump())
            audited(session, account, "competitor_monitor_updated", {"enabled": payload.enabled})
            return {"status": "tracking" if payload.enabled else "stopped"}

    @router.get("/alerts", dependencies=[Depends(available)])
    def notices():
        day = today()
        with Session(engine) as session:
            account = find_account(session, cfg.mode)
            quotes = repo.prices(session, account, day)
            stock = repo.inventory(session, account, day)
            rivals = repo.tracked(session, account, day, quotes)
        cards = cards_with_floor(finance_rows(engine, cfg, day), quotes, day)
        previous = {meta["sku_id"]: calculate(observation, profile).return_adjusted_margin_pct
                    for meta, profile, _, _, changed, observation, _ in finance_rows(engine, cfg, day, prior=True) if not changed}
        return {"alerts": alerts(stock, cards, previous, rivals, day)}

    return router
