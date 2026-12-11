"""Account-bound catalog and append-only listing workspace records."""
from datetime import datetime, timezone
from hashlib import sha256
import json

import sqlalchemy as sa
from sqlalchemy import func

from sellerpilot import schema as db
from sellerpilot.domain.listing import Content, Facts, Limits
from sellerpilot.listing_provider import ATTRIBUTES, MARKETPLACE_ID

t = db.listing_versions.c
kind = t.attributes["kind"].as_string()


def products(session, account, query="", limit=100):
    s, a, p = db.skus.c, db.asins.c, db.products.c
    catalog = db.skus.outerjoin(db.asins, sa.and_(s.asin_id == a.id, s.account_id == a.account_id)).outerjoin(
        db.products, sa.and_(s.product_id == p.id, s.account_id == p.account_id))
    stmt = sa.select(s.id, s.sku, a.asin, p.title).select_from(catalog).where(s.account_id == account)
    if query:
        stmt = stmt.where(sa.or_(s.sku.icontains(query, autoescape=True), a.asin.icontains(query, autoescape=True)))
    stmt = stmt.order_by(s.sku).limit(limit)
    return [dict(row) for row in session.execute(stmt).mappings()]


def product(session, account, sku_id):
    s, a, p = db.skus.c, db.asins.c, db.products.c
    return session.execute(sa.select(s.id, s.sku, a.asin, p.title).select_from(db.skus)
        .outerjoin(db.asins, sa.and_(s.asin_id == a.id, s.account_id == a.account_id))
        .outerjoin(db.products, sa.and_(s.product_id == p.id, s.account_id == p.account_id))
        .where(s.account_id == account, s.id == sku_id)).mappings().one_or_none()


def scoped(session, account, sku_id):
    return sa.select(db.listing_versions).where(t.account_id == account, t.sku_id == sku_id)


def latest(session, account, sku_id, predicate=None):
    stmt = scoped(session, account, sku_id)
    if predicate is not None:
        stmt = stmt.where(predicate)
    return session.execute(stmt.order_by(t.version.desc()).limit(1)).mappings().one_or_none()


def by_version(session, account, sku_id, version):
    return session.execute(scoped(session, account, sku_id).where(t.version == version)).mappings().one_or_none()


def append(session, account, sku_id, version, event, *, content=None, **metadata):
    attrs = {"kind": event, **metadata}
    if content is not None:
        attrs["content"] = content.model_dump()
    session.execute(db.listing_versions.insert().values(
        account_id=account, sku_id=sku_id, version=version, title=content.title if content else None,
        attributes=attrs, created_at=datetime.now(timezone.utc)))
    return version


def versions(session, account, sku_id):
    # Read lightweight metadata only. Imported artifacts can be individually downloaded.
    stmt = sa.select(t.version, t.title, kind.label("kind"), t.created_at,
                     t.attributes["source"].as_string().label("source"),
                     t.attributes["parent"].as_integer().label("parent"),
                     t.attributes["digest"].as_string().label("digest")).where(
                       t.account_id == account, t.sku_id == sku_id).order_by(t.version.desc()).limit(60)
    return [{**row, "kind": row["kind"] or "existing"} for row in session.execute(stmt).mappings()]


def json_document(document, maximum=650_000):
    try:
        raw = document.encode("utf-8")
        if len(raw) > maximum:
            raise ValueError("JSON file is too large.")
        parsed = json.loads(document.lstrip("\ufeff"), parse_constant=lambda _: None)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError("Use a valid UTF-8 JSON document.") from exc
    if not isinstance(parsed, dict):
        raise ValueError("Use a JSON object.")
    return parsed, sha256(raw).hexdigest()


def content_from_attributes(attrs, locale):
    copy = {}
    for field, name in ATTRIBUTES.items():
        values = attrs.get(name, [])
        if not isinstance(values, list):
            continue
        matches = [item["value"] for item in values if isinstance(item, dict)
                   and item.get("marketplace_id") in (None, MARKETPLACE_ID)
                   and item.get("language_tag") in (None, locale) and isinstance(item.get("value"), str)]
        if matches:
            copy[field] = matches if field == "bullets" else matches[0]
    return Content.model_validate(copy)


def read_existing(document, item, facts):
    parsed, digest = json_document(document)
    if parsed.get("sku") is not None and parsed["sku"] != item["sku"]:
        raise ValueError("The imported listing SKU does not match the selected product.")
    if parsed.get("asin") is not None and parsed["asin"] != item["asin"]:
        raise ValueError("The imported ASIN does not match the selected product.")
    if "attributes" in parsed:
        if parsed.get("sku") != item["sku"]:
            raise ValueError("A Listings Items response must identify the selected seller SKU.")
        attrs = parsed["attributes"]
        if not isinstance(attrs, dict):
            raise ValueError("The Listings Items attributes must be an object.")
        summaries = parsed.get("summaries", [])
        if not isinstance(summaries, list):
            raise ValueError("Invalid Listings Items summaries.")
        if not any(isinstance(row, dict) and row.get("marketplaceId") == MARKETPLACE_ID
                   and (not item["asin"] or row.get("asin") == item["asin"]) for row in summaries):
            raise ValueError("Include the Amazon India Listings Items summary for this SKU and ASIN.")
        content = content_from_attributes(attrs, facts.locale)
    else:
        attrs = {}
        values = parsed["content"] if "content" in parsed else {
            key: value for key, value in parsed.items() if key not in {"sku", "asin"}}
        content = Content.model_validate(values)
    if not any((content.title, content.bullets, content.description)):
        raise ValueError("The source contains no listing copy for the selected locale and marketplace.")
    return content, attrs, digest


def workspace(session, account, sku_id):
    stored = latest(session, account, sku_id, kind == "settings")
    current = latest(session, account, sku_id, sa.or_(kind == "existing", kind.is_(None)))
    draft = latest(session, account, sku_id, kind.in_(("draft", "restored", "approved")))
    definition = latest(session, account, sku_id, kind == "definition")
    head = session.scalar(sa.select(func.max(t.version)).where(t.account_id == account, t.sku_id == sku_id)) or 0
    config = stored["attributes"] if stored else {}
    return (head, Facts.model_validate(config.get("facts", {})), Limits.model_validate(config.get("limits", {})),
            current, draft, definition["attributes"] if definition else None)


def row_content(row, locale=None):
    if row is None:
        return Content()
    attrs = row["attributes"]
    if locale and attrs.get("item_attributes"):
        return content_from_attributes(attrs["item_attributes"], locale)
    if "content" in attrs:
        return Content.model_validate(attrs["content"])
    values = content_from_attributes(attrs, "en_IN").model_dump()
    for key in ("bullets", "description", "search_terms"):
        if key in attrs:
            values[key] = attrs[key]
    if row["title"]:
        values["title"] = row["title"]
    return Content.model_validate(values)
