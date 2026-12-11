"""Local Listing Builder and Listing Audit workspace."""
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from pydantic import BaseModel, Field
import sqlalchemy as sa
from sqlalchemy.orm import Session

from sellerpilot import listing_repository as repo, schema as db
from sellerpilot.autopilot import audited
from sellerpilot.config import Mode
from sellerpilot.domain.listing import Content, Facts, Limits, Model, Plan, audit, draft
from sellerpilot.import_repository import find_account, locked_account
from sellerpilot.listing_provider import (
    MARKETPLACE_ID, ListingProposal, LocalListingProvider, item_attributes, local_plan, safe_schema, schema_report,
)


class Revision(Model):
    revision: int = Field(ge=0)


class SettingsInput(Revision):
    facts: Facts
    limits: Limits


class CopyInput(Revision):
    content: Content


class Generate(Revision):
    use_ai: bool = True


class Approve(Revision):
    version: int = Field(gt=0)
    confirmed_facts: bool = False


class Register(Model):
    sku: str = Field(min_length=1, max_length=80, pattern=r"^[^\r\n\t]+$")
    asin: str = Field(default="", pattern=r"^(?:[A-Z0-9]{10})?$")


class ImportInput(BaseModel):
    revision: int = Field(ge=0)
    document: str = Field(min_length=2, max_length=650_000)


def assess(content, facts, limits, existing, definition):
    attrs = existing["attributes"].get("item_attributes", {}) if existing else {}
    changes = item_attributes(content, facts, attrs)
    return audit(content, facts, limits), schema_report(definition, facts, {**attrs, **changes}, changes), changes


def create_listing_router(engine, cfg, provider=None):
    router = APIRouter(prefix="/api/v1/listings", tags=["listings"])
    provider = provider if provider is not None else LocalListingProvider()

    def available():
        if cfg.mode not in (Mode.DEMO, Mode.MANUAL):
            raise HTTPException(409, "Use Demo or Manual mode for listing drafts. SP-API is unconnected.")

    def writable(x_sellerpilot_listings: Annotated[str | None, Header()] = None,
                 sec_fetch_site: Annotated[str | None, Header()] = None):
        available()
        if x_sellerpilot_listings != "1" or sec_fetch_site == "cross-site":
            raise HTTPException(403, "Use the local Listing Builder workspace.")

    def selected(session, account, sku_id):
        item = repo.product(session, account, sku_id)
        if item is None:
            raise HTTPException(404, "Select a SKU in the current workspace.")
        return item

    def check(revision, head):
        if revision != head:
            raise HTTPException(409, "This workspace changed. Reload the product before continuing.")

    def write(session, account, sku_id, head, event, **attrs):
        version = repo.append(session, account, sku_id, head + 1, event, **attrs)
        audited(session, account, "listing_" + event, {"sku_id": sku_id, "version": version})
        return {"revision": version, "version": version, "status": event}

    @router.get("")
    def catalog(q: Annotated[str, Query(max_length=80)] = ""):
        available()
        with Session(engine) as session:
            account = find_account(session, cfg.mode)
            return {"mode": cfg.mode, "marketplace_id": MARKETPLACE_ID,
                    "ollama_enabled": cfg.enable_listing_ai,
                    "sp_api": "unconnected", "products": repo.products(session, account, q)}

    @router.post("/products", dependencies=[Depends(writable)])
    def register(payload: Register):
        if cfg.mode is not Mode.MANUAL:
            raise HTTPException(409, "Demo uses the synthetic fixture catalog. Register owner SKUs in Manual mode.")
        with Session(engine) as session, session.begin():
            account = locked_account(session, cfg.mode)
            skus, asins = db.skus, db.asins
            already = session.scalar(sa.select(skus.c.id).where(skus.c.account_id == account, skus.c.sku == payload.sku))
            if already:
                item = selected(session, account, already)
                if payload.asin and payload.asin != item["asin"]:
                    raise HTTPException(409, "This SKU exists with a different or unrecorded ASIN.")
                return dict(item)
            asin_id = None
            if payload.asin:
                asin_id = session.scalar(sa.select(asins.c.id).where(asins.c.account_id == account, asins.c.asin == payload.asin))
                if asin_id is None:
                    asin_id = session.execute(asins.insert().values(account_id=account, asin=payload.asin)
                                              .returning(asins.c.id)).scalar_one()
            sku_id = session.execute(skus.insert().values(account_id=account, sku=payload.sku, asin_id=asin_id)
                                     .returning(skus.c.id)).scalar_one()
            audited(session, account, "listing_product_registered", {"sku_id": sku_id})
            return dict(selected(session, account, sku_id))

    @router.get("/{sku_id}")
    def get(sku_id: int):
        available()
        with Session(engine) as session:
            account = find_account(session, cfg.mode)
            item = selected(session, account, sku_id)
            head, facts, limits, current, saved, definition = repo.workspace(session, account, sku_id)
            existing, proposed = repo.row_content(current, facts.locale), repo.row_content(saved)
            findings, official, _ = assess(proposed, facts, limits, current, definition)
            original_attributes = current["attributes"].get("item_attributes", {}) if current else {}
            proposal = saved["attributes"].get("proposal") if saved else None
            if proposal and saved["version"] != head:
                proposal = {**proposal, "status": "stale_local_proposal", "request_preview": None}
            return {
                "product": dict(item), "revision": head, "facts": facts, "limits": limits, "facts_ready": facts.ready,
                "current": existing, "current_version": current["version"] if current else None,
                "current_audit": audit(existing, facts, limits) if current else None,
                "current_official": schema_report(definition, facts, original_attributes) if original_attributes else None,
                "proposed": proposed, "proposed_version": saved["version"] if saved else None,
                "proposal": proposal,
                "audit": findings, "official": official, "definition_version": definition["digest"] if definition else None,
                "history": repo.versions(session, account, sku_id),
            }

    @router.put("/{sku_id}/settings", dependencies=[Depends(writable)])
    def settings(sku_id: int, payload: SettingsInput):
        with Session(engine) as session, session.begin():
            account = locked_account(session, cfg.mode)
            selected(session, account, sku_id)
            head, facts, limits, *_ = repo.workspace(session, account, sku_id)
            check(payload.revision, head)
            if payload.facts == facts and payload.limits == limits:
                return {"revision": head, "status": "unchanged"}
            return write(session, account, sku_id, head, "settings", facts=payload.facts.model_dump(),
                         limits=payload.limits.model_dump(), source="Operator-confirmed product inputs and local limits")

    @router.post("/{sku_id}/import", dependencies=[Depends(writable)])
    def import_existing(sku_id: int, payload: ImportInput):
        with Session(engine) as session, session.begin():
            account = locked_account(session, cfg.mode)
            item = selected(session, account, sku_id)
            head, facts, _, current, _, _ = repo.workspace(session, account, sku_id)
            check(payload.revision, head)
            try:
                content, attrs, digest = repo.read_existing(payload.document, item, facts)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
            if current and current["attributes"].get("digest") == digest:
                return {"revision": head, "version": current["version"], "status": "unchanged"}
            return write(session, account, sku_id, head, "existing", content=content, item_attributes=attrs,
                         digest=digest, document=payload.document, source="Operator-provided listing import")

    @router.post("/{sku_id}/definition", dependencies=[Depends(writable)])
    def import_definition(sku_id: int, payload: ImportInput):
        with Session(engine) as session, session.begin():
            account = locked_account(session, cfg.mode)
            selected(session, account, sku_id)
            head, facts, _, _, _, previous = repo.workspace(session, account, sku_id)
            check(payload.revision, head)
            try:
                bundle, digest = repo.json_document(payload.document)
                if (not facts.product_type or bundle.get("productType") != facts.product_type
                        or bundle.get("marketplaceIds") != [MARKETPLACE_ID] or bundle.get("locale") != facts.locale):
                    raise ValueError("Definition must match the recorded product type, locale and Amazon India marketplace ID.")
                if bundle.get("requirementsEnforced") != "ENFORCED":
                    raise ValueError("Use a Product Type Definition with enforced requirements.")
                safe_schema(bundle.get("schema"))
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
            if previous and previous["digest"] == digest:
                return {"revision": head, "status": "unchanged"}
            return write(session, account, sku_id, head, "definition", digest=digest, document=payload.document,
                         product_type=facts.product_type, locale=facts.locale, schema=bundle["schema"],
                         source="Operator-supplied Product Type Definition")

    @router.post("/{sku_id}/generate", dependencies=[Depends(writable)])
    def generate(sku_id: int, payload: Generate):
        with Session(engine) as session:
            account = find_account(session, cfg.mode)
            selected(session, account, sku_id)
            head, facts, limits, current, _, definition = repo.workspace(session, account, sku_id)
            check(payload.revision, head)
        if not facts.ready:
            raise HTTPException(422, "Save verified brand, product name, composition, ingredients, weight and evidence first.")
        plan = local_plan(cfg, facts) if payload.use_ai else None
        content = draft(facts, limits, plan or Plan())
        findings, official, _ = assess(content, facts, limits, current, definition)
        return {"proposed": content, "audit": findings, "official": official,
                "source": "Local Ollama layout and keyword plan" if plan else "Deterministic verified-facts template"}

    @router.post("/{sku_id}/audit", dependencies=[Depends(writable)])
    def audit_copy(sku_id: int, payload: CopyInput):
        with Session(engine) as session:
            account = find_account(session, cfg.mode)
            selected(session, account, sku_id)
            head, facts, limits, current, _, definition = repo.workspace(session, account, sku_id)
            check(payload.revision, head)
        findings, official, _ = assess(payload.content, facts, limits, current, definition)
        return {"audit": findings, "official": official}

    @router.put("/{sku_id}/draft", dependencies=[Depends(writable)])
    def save_draft(sku_id: int, payload: CopyInput):
        with Session(engine) as session, session.begin():
            account = locked_account(session, cfg.mode)
            selected(session, account, sku_id)
            head, _, _, _, saved, _ = repo.workspace(session, account, sku_id)
            check(payload.revision, head)
            if saved and saved["attributes"]["kind"] in {"draft", "restored"} and payload.content == repo.row_content(saved):
                return {"revision": head, "version": saved["version"], "status": "unchanged"}
            return write(session, account, sku_id, head, "draft", content=payload.content,
                         parent=saved["version"] if saved else None, source="Saved in editor")

    @router.post("/{sku_id}/approve", dependencies=[Depends(writable)])
    def approve(sku_id: int, payload: Approve):
        from sellerpilot.planning_api import autopilot_state, ensure_open

        if not payload.confirmed_facts:
            raise HTTPException(422, "Explicitly confirm the copy against current evidence before approval.")
        with Session(engine) as session, session.begin():
            account = locked_account(session, cfg.mode)
            ensure_open(autopilot_state(session, account))
            item = selected(session, account, sku_id)
            head, facts, limits, current, saved, definition = repo.workspace(session, account, sku_id)
            if (saved and saved["attributes"]["kind"] == "approved" and head == saved["version"]
                    and saved["attributes"].get("parent") == payload.version and payload.revision == head - 1):
                return {"revision": head, "version": head, "status": "approved"}
            check(payload.revision, head)
            if not saved or saved["version"] != payload.version or saved["attributes"]["kind"] == "approved":
                raise HTTPException(409, "Save and review the latest draft before approval.")
            content = repo.row_content(saved)
            findings, official, changes = assess(content, facts, limits, current, definition)
            if findings["blocking"] or official["state"] == "failed":
                raise HTTPException(422, "Resolve blocking audit and Product Type Definition findings before approval.")
            if not changes:
                raise HTTPException(422, "Change at least one listing attribute before staging a proposal.")
            # Without an exact account baseline, approval still saves a copy proposal.
            state = official["state"] if current and current["attributes"].get("item_attributes") else "unavailable"
            proposal = provider.stage_proposal(ListingProposal(item["sku"], MARKETPLACE_ID, facts.product_type, changes, state))
            return write(session, account, sku_id, head, "approved", content=content, proposal=proposal, findings=findings,
                         official=official, facts=facts.model_dump(), parent=saved["version"],
                         baseline=current["version"] if current else None, source="Explicitly approved local proposal")

    @router.post("/{sku_id}/restore/{version}", dependencies=[Depends(writable)])
    def restore(sku_id: int, version: int, payload: Revision):
        with Session(engine) as session, session.begin():
            account = locked_account(session, cfg.mode)
            selected(session, account, sku_id)
            head, *_ = repo.workspace(session, account, sku_id)
            check(payload.revision, head)
            row = repo.by_version(session, account, sku_id, version)
            if row is None or row["attributes"].get("kind") in {"settings", "definition"}:
                raise HTTPException(404, "This version does not contain restorable copy.")
            return write(session, account, sku_id, head, "restored", content=repo.row_content(row),
                         parent=version, source="Restored as a new draft")

    @router.get("/{sku_id}/versions/{version}/source")
    def source(sku_id: int, version: int):
        available()
        with Session(engine) as session:
            account = find_account(session, cfg.mode)
            selected(session, account, sku_id)
            row = repo.by_version(session, account, sku_id, version)
            raw = row["attributes"].get("document") if row else None
            if raw is None:
                raise HTTPException(404, "No original JSON is attached to this version.")
            return Response(raw, media_type="application/json", headers={"Cache-Control": "no-store",
                "Content-Disposition": f'attachment; filename="listing-source-{version}.json"', "X-Content-Type-Options": "nosniff"})

    return router
