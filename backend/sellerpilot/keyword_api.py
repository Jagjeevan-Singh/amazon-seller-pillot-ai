"""Local research, keyword collections and auditable harvesting handoffs."""
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Annotated, Literal

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from sellerpilot import schema as db
from sellerpilot.autopilot import audited
from sellerpilot.config import Mode
from sellerpilot.domain.keywords import analyze, evidence, long_tail, tokens
from sellerpilot.domain.negation import contains, normalized
from sellerpilot.import_repository import find_account, locked_account
from sellerpilot.keyword_provider import SOURCES, ad_metrics, ads, catalog, economics, listing_text, profit_signals, reported, sources, targeting
from sellerpilot.local_embeddings import embeddings
from sellerpilot.planning_api import autopilot_state, date_today, ensure_open

STATE = "keyword-intelligence"


class Research(BaseModel):
    sku_id: int | None = Field(default=None, gt=0)
    start: date
    end: date
    use_embeddings: bool = False


class ProductContext(BaseModel):
    description: str = Field(default="", max_length=2000)
    listing: str = Field(default="", max_length=6000)
    attributes: list[str] = Field(default_factory=list, max_length=10)
    brands: list[str] = Field(default_factory=list, max_length=20)

    @field_validator("attributes", "brands")
    @classmethod
    def tidy(cls, items):
        if any(not normalized(item) or len(item) > 60 for item in items):
            raise ValueError("Keep each attribute or brand to 60 characters")
        return sorted({normalized(item) for item in items})


class Competitor(BaseModel):
    asin: str = Field(pattern=r"^[A-Z0-9]{10}$")
    title: str = Field(default="", max_length=300)
    brand: str = Field(default="", max_length=100)
    note: str = Field(default="", max_length=500)


class Bulk(BaseModel):
    action: Literal["favorite", "unfavorite", "tag", "list", "assign", "remove", "approve", "revoke"]
    terms: list[str] = Field(min_length=1, max_length=100)
    value: str = Field(default="", max_length=60)
    campaign: int | None = Field(default=None, gt=0)
    scope: Research | None = None

    @field_validator("terms")
    @classmethod
    def valid_terms(cls, values):
        if any(len(x) > 180 or not normalized(x) for x in values):
            raise ValueError("Each term must be nonempty and at most 180 characters")
        return list(dict.fromkeys(normalized(x) for x in values))


def saved(session, account):
    t = db.automation_policies.c
    row = session.execute(sa.select(t.id, t.configuration).where(t.account_id == account, t.policy_key == STATE)).one_or_none()
    state = {"items": {}, "products": {}, "competitors": {}}
    if row:
        state.update(row.configuration)
    return row, state


def persist(session, account, stored, data, event, size):
    table = db.automation_policies
    if stored:
        session.execute(table.update().where(table.c.id == stored.id, table.c.account_id == account).values(configuration=data))
    else:
        session.execute(table.insert().values(account_id=account, policy_key=STATE, status="ready", configuration=data))
    audited(session, account, "keyword_" + event, {"count": size})


def validate_scope(scope):
    today = date_today()
    if not today - timedelta(days=730) <= scope.start <= scope.end <= today or (scope.end - scope.start).days > 89:
        raise HTTPException(422, "Select up to 90 inclusive IST days through today, within the past two years.")
    return today


def research(session, engine, cfg, account, scope, state):
    today = validate_scope(scope)
    products = catalog(session, account, cfg.mode is Mode.DEMO)
    product = next((p for p in products if p["id"] == scope.sku_id), None)
    if scope.sku_id is not None and product is None:
        raise HTTPException(404, "Choose a product in the current account.")
    ctx = state["products"].get(str(scope.sku_id), {})
    stored_listing, version = listing_text(session, account, product["id"]) if product else ("", None)
    listing = ctx.get("listing") or stored_listing
    listing_source = "User-provided listing" if ctx.get("listing") else "Local listing version"
    subject = " ".join([product.get("title") or "" if product else "", ctx.get("description", ""), listing,
                        " ".join(ctx.get("attributes", []))])
    if not subject.strip() and product and cfg.mode is Mode.DEMO:
        subject = "Bold & Brew instant coffee freeze dried roast"
    brands = ctx.get("brands", []) or (["bold brew", "bold and brew"] if cfg.mode is Mode.DEMO else [])
    reports = sources(session, account, scope.start, scope.end)
    observed = ads(session, account, scope.start, scope.end, cfg.attribution_days, scope.sku_id,
                   [p["id"] for p in products] if cfg.mode is Mode.DEMO else [])
    source_terms = defaultdict(lambda: defaultdict(list))
    catalog_performance = []
    for kind, rows in reports.items():
        for row in rows:
            if kind == "search_catalog_performance":
                if product and row.asin == product["asin"]:
                    catalog_performance.append(reported({"impressions": row.impressions, "clicks": row.clicks, "purchases": row.orders}, kind, [row]))
            if not row.term:
                continue
            if kind == "search_query_performance" and (not product or product["asin"] is None or row.asin != product["asin"]):
                continue
            if kind == "keyword_recommendations" and row.asin and (not product or row.asin != product["asin"]):
                continue
            source_terms[normalized(row.term)][kind].append(row)
    all_terms = set(observed) | set(source_terms)
    ordered = sorted(all_terms, key=lambda key: (-sum((r.clicks or 0) for _, r in observed.get(key, [])), key))
    selected = {key: None for key in ordered[:180]}
    generated = {idea: source for idea, source in long_tail(selected, subject, ctx.get("attributes", [])).items()
                 if idea not in all_terms}
    semantic = embeddings(cfg, [subject[:6000], *sorted([*selected, *generated])]) if scope.use_embeddings and subject and selected else None
    derived = analyze({**selected, **generated}, subject, brands, listing, semantic)
    signal, window = profit_signals(engine, cfg, today) if product and observed else ({}, None)
    cutoff = today - timedelta(days=cfg.attribution_days + 1)
    results = []
    for term in [*selected, *generated]:
        lookup = source_terms[term]
        metrics, mature, converted = ad_metrics(observed.get(term, []), cutoff)
        def latest(kind, attr):
            rows = lookup.get(kind, [])
            match = next((r for r in rows if getattr(r, attr) is not None), None)
            return reported(getattr(match, attr) if match else None, kind, [match] if match else [])
        volume = latest("search_query_performance", "query_volume")
        if volume["value"] is None:
            volume = latest("brand_analytics", "query_volume")
        matches = [r for r in lookup.get("brand_analytics", []) if r.asin]
        competition = len({r.asin for r in matches}) or None
        estimated, harvest = economics(metrics, mature, converted, signal.get(scope.sku_id), window)
        harvest = harvest and max(r.end_day for _, r in mature) >= cutoff - timedelta(days=29)
        values = derived[term]
        values["relevance"] = evidence(values["relevance"], "Local TF-IDF + Ollama" if semantic else "Local TF-IDF",
                                       scope.start, scope.end, "Heuristic")
        listing_day = date.fromisoformat(ctx["updated_on"]) if ctx.get("listing") and ctx.get("updated_on") else (
            version.date() if version else None)
        values["listing_coverage"] = evidence(values["listing_coverage"], listing_source, listing_day, listing_day, "Text match")
        sqp = lookup.get("search_query_performance", [])
        results.append({"term": term, **values, **metrics, "volume": volume, "profitability": estimated, "harvest_ready": harvest,
                        "suggested_bid": latest("keyword_recommendations", "suggested_bid"),
                        "frequency_rank": latest("brand_analytics", "query_rank"),
                        "competition": reported(competition, "brand_analytics", matches, "Observed associated ASINs · lower bound"),
                        "campaign_overlap": reported(len({r.campaign_id for _, r in observed[term]}) if term in observed else None,
                              "sp_search_terms", [r for _, r in observed.get(term, [])], "Observed owned campaigns"),
                        "query_performance": [reported({"impressions": r.impressions, "clicks": r.clicks, "purchases": r.orders},
                                                       "search_query_performance", [r]) for r in sqp[:6]],
                        "negative_review": bool(estimated["value"] and Decimal(estimated["value"]["upper"]) < 0
                                                and converted.orders == 0 and values["branded"] is False
                                                and values["relevance"]["value"] is not None and values["relevance"]["value"] < 20),
                        "harvest_jobs": sorted({r.job_id for _, r in mature}) if harvest else [],
                        "generated_from": generated.get(term)})
    return {"rows": results, "discovered_count": len(all_terms), "product": product, "catalog_performance": catalog_performance[:15],
            "listing_version": version, "covered_sources": sorted([SOURCES[k] for k in reports if reports[k]]
                                                                    + ([SOURCES["sp_search_terms"]] if observed else [])),
            "method": "TF-IDF + local Ollama" if semantic else "Local TF-IDF"}


def create_keyword_router(engine, cfg):
    router = APIRouter(prefix="/api/v1/keyword-intelligence", tags=["Keyword intelligence"])
    local = cfg.mode in {Mode.DEMO, Mode.MANUAL}

    def available():
        if not local:
            raise HTTPException(403, "Keyword research requires local authorized reports in Demo or Manual mode.")

    def write(request: Request, marker: Annotated[str | None, Header(alias="X-SellerPilot-Keywords")] = None):
        available()
        if marker != "1" or request.headers.get("sec-fetch-site") == "cross-site":
            raise HTTPException(403, "Keyword workspace writes require the local header.")

    @router.get("", dependencies=[Depends(available)])
    def workspace():
        with Session(engine) as session:
            account = find_account(session, cfg.mode)
            _, state = saved(session, account)
            campaigns = session.execute(sa.select(db.campaigns.c.id, db.campaigns.c.campaign_key)
                .where(db.campaigns.c.account_id == account, db.campaigns.c.ad_type == "SP")).all()
            return {"mode": cfg.mode, "today": date_today(), "embedding_configured": bool(cfg.embedding_model),
                    "catalog": catalog(session, account, cfg.mode is Mode.DEMO),
                    "campaigns": [{"id": r.id, "label": r.campaign_key} for r in campaigns], **state}

    @router.post("/research", dependencies=[Depends(write)])
    def discover(scope: Research):
        with Session(engine) as session:
            account = find_account(session, cfg.mode)
            _, state = saved(session, account)
            return research(session, engine, cfg, account, scope, state)

    @router.put("/product/{sku_id}", dependencies=[Depends(write)])
    def save_product(sku_id: int, context: ProductContext):
        with Session(engine) as session, session.begin():
            account = locked_account(session, cfg.mode)
            if sku_id not in {p["id"] for p in catalog(session, account, cfg.mode is Mode.DEMO)}:
                raise HTTPException(404, "Product is outside this workspace.")
            stored, state = saved(session, account)
            state["products"][str(sku_id)] = {**context.model_dump(), "updated_on": date_today().isoformat()}
            persist(session, account, stored, state, "product_context", 1)
        return {"saved": True}

    @router.put("/competitor", dependencies=[Depends(write)])
    def save_competitor(body: Competitor):
        with Session(engine) as session, session.begin():
            account = locked_account(session, cfg.mode)
            stored, state = saved(session, account)
            if body.asin not in state["competitors"] and len(state["competitors"]) >= 200:
                raise HTTPException(422, "The tracked ASIN limit is 200.")
            state["competitors"][body.asin] = body.model_dump()
            persist(session, account, stored, state, "competitor", 1)
        return {"saved": True}

    @router.get("/reverse/{asin}", dependencies=[Depends(available)])
    def reverse(asin: str, start: date, end: date, sku_id: Annotated[int | None, Query(gt=0)] = None):
        import re
        if not re.fullmatch(r"[0-9A-Z]{10}", asin):
            raise HTTPException(422, "Enter a ten-character ASIN.")
        scope = Research(sku_id=sku_id, start=start, end=end)
        validate_scope(scope)
        with Session(engine) as session:
            account = find_account(session, cfg.mode)
            _, state = saved(session, account)
            product = next((p for p in catalog(session, account, cfg.mode is Mode.DEMO) if p["id"] == sku_id), None)
            if sku_id is not None and not product:
                raise HTTPException(404, "Product is outside the workspace.")
            reports = sources(session, account, start, end)
            profile = next((r for r in reports["research_catalog"] if r.asin == asin), None)
            associations = [r for r in reports["brand_analytics"] if r.asin == asin and r.term]
            ctx = state["products"].get(str(sku_id), {})
            stored, _ = listing_text(session, account, sku_id) if product else ("", None)
            listing = normalized(ctx.get("listing") or stored)
            reference = " ".join([listing, ctx.get("description", ""), (product["title"] or "") if product else ""])
            candidates = {normalized(r.term): r for r in reversed(associations)}
            tags = analyze(candidates, reference, [], listing)
            owned_sqp = {normalized(r.term) for r in reports["search_query_performance"] if product and product["asin"] is not None
                         and r.asin == product["asin"] and r.term}
            gaps = [r.term for term, r in candidates.items() if product and asin != product["asin"] and listing and
                    tags[term]["listing_coverage"] == "Missing" and (term in owned_sqp or (tags[term]["relevance"] or 0) >= 15)]
            related = tokens(reference) & tokens(" ".join([profile.title or "", profile.category or ""])) if profile else set()
            owned_targets = targeting(session, account, asin)
            review = (reported({"target_asin": asin, "shared_product_terms": ", ".join(sorted(related))},
                               "research_catalog", [profile], "Heuristic review · targeting eligibility unverified")
                      if product and asin != product["asin"] and profile and related and not owned_targets else None)
            return {"asin": asin, "catalog": reported({k: getattr(profile, k) for k in ("title", "brand", "category")}
                    if profile else None, "research_catalog", [profile] if profile else []),
                    "operator_note": state["competitors"].get(asin),
                    "associations": [{"term": r.term, "evidence": reported({"volume": r.query_volume, "frequency_rank": r.query_rank},
                                                      "brand_analytics", [r])} for r in candidates.values()][:180],
                    "own_targeting": owned_targets, "targeting_review": review, "listing_gaps": gaps[:60], "listing_compared": bool(listing),
                    "unavailable": ["Competitor sales", "Organic keyword rankings", "Private competitor advertising", "Unreported search volumes"]}

    @router.post("/bulk", dependencies=[Depends(write)])
    def bulk(body: Bulk):
        with Session(engine) as session, session.begin():
            account = locked_account(session, cfg.mode)
            stored, state = saved(session, account)
            items = state["items"]
            campaign = None
            if body.action in {"assign", "approve"} and body.campaign is not None:
                c = db.campaigns.c
                campaign = session.scalar(sa.select(c.id).where(c.id == body.campaign, c.account_id == account, c.ad_type == "SP"))
                if campaign is None:
                    raise HTTPException(404, "Choose a Sponsored Products campaign in the workspace.")
            if body.action == "assign" and campaign is None:
                raise HTTPException(422, "Choose a campaign for assignment.")
            if body.action in {"tag", "list"} and not body.value.strip():
                raise HTTPException(422, "Enter a tag or list name.")
            approved = {}
            if body.action == "approve":
                ensure_open(autopilot_state(session, account))
                if not body.scope or body.scope.sku_id is None:
                    raise HTTPException(422, "Select an owned SKU and run research before approving harvests.")
                if campaign is not None and cfg.mode is Mode.MANUAL:
                    p, g = db.advertised_products.c, db.ad_groups.c
                    matching = session.scalar(sa.select(p.id).join(db.ad_groups, sa.and_(p.ad_group_id == g.id,
                        p.account_id == g.account_id)).where(p.account_id == account, g.campaign_id == campaign,
                                                            p.sku_id == body.scope.sku_id).limit(1))
                    if matching is None:
                        raise HTTPException(422, "Import an advertised-product mapping for the selected campaign and SKU.")
                result = research(session, engine, cfg, account, body.scope.model_copy(update={"use_embeddings": False}), state)
                approved = {row["term"]: row["harvest_jobs"] for row in result["rows"] if row["harvest_ready"]}
                if not set(body.terms) <= approved.keys():
                    raise HTTPException(409, "Select terms with mature SKU-linked evidence and positive lower-bound profitability.")
            if body.action not in {"remove", "revoke"} and len(items.keys() | set(body.terms)) > 2000:
                raise HTTPException(422, "The local keyword collection limit is 2,000.")
            for term in body.terms:
                if body.action in {"remove", "revoke"} and term not in items:
                    continue
                item = items.setdefault(term, {"favorite": False, "tags": [], "lists": [], "campaign": None})
                if body.action in {"favorite", "unfavorite"}:
                    item["favorite"] = body.action == "favorite"
                elif body.action in {"tag", "list"}:
                    field = "tags" if body.action == "tag" else "lists"
                    item[field] = sorted(set(item[field]) | {body.value.strip()})[:25]
                elif body.action == "assign":
                    item["campaign"] = campaign
                elif body.action == "remove":
                    items.pop(term)
                elif body.action == "revoke":
                    item.pop("harvest", None)
                else:
                    item["harvest"] = {"sku_id": body.scope.sku_id, "campaign": campaign,
                                       "day": date_today().isoformat(), "jobs": approved[term]}
            persist(session, account, stored, state, body.action, len(body.terms))
        return {"updated": len(body.terms)}

    @router.get("/handoffs/{sku_id}", dependencies=[Depends(available)])
    def handoffs(sku_id: int):
        with Session(engine) as session:
            account = find_account(session, cfg.mode)
            _, state = saved(session, account)
            jobs = db.import_jobs.c
            committed = set(session.scalars(sa.select(jobs.id).where(jobs.account_id == account, jobs.status == "committed")))
            recent = (date_today() - timedelta(days=7)).isoformat()
            return [{"term": term, **item["harvest"]} for term, item in state["items"].items() if item.get("harvest")
                    and item["harvest"]["sku_id"] == sku_id and item["harvest"]["day"] >= recent
                    and item["harvest"]["jobs"] and set(item["harvest"]["jobs"]) <= committed][:40]

    return router
