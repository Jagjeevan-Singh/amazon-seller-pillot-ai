"""Listing facts, guarded local drafting, versioning and offline SP-API proposals."""
import io
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from sellerpilot import schema as db
from sellerpilot.config import Mode, Settings
from sellerpilot.db import open_engine
from sellerpilot.domain.listing import Facts, Limits, Plan, audit, draft
from sellerpilot.import_repository import locked_account
from sellerpilot.keyword_provider import listing_text
from sellerpilot.listing_provider import MARKETPLACE_ID, local_plan, safe_schema, schema_report
from local_application import create_app

ROOT = "/api/v1/listings"
HEADERS = {"X-SellerPilot-Listings": "1"}
FACTS = Facts(brand="Bold & Brew", product_name="Instant Coffee", composition="Arabica coffee",
              ingredients="Soluble Arabica coffee", net_weight="100 g", evidence="Synthetic test label v1",
              product_type="COFFEE", keywords=["kaapi", "arabica coffee", "organic coffee"])


def test_template_preserves_fact_literals_and_excludes_unverified_keywords():
    copy = draft(FACTS, Limits(), Plan(style="composition_first", keywords=["organic coffee", "kaapi"]))
    assert "100 g" in copy.title
    assert "Ingredients: Soluble Arabica coffee" in copy.bullets
    assert "kaapi" in copy.search_terms and "organic" not in str(copy)
    assert FACTS.ingredients in copy.faq and FACTS.composition in copy.a_plus and copy.creative
    assert audit(copy, FACTS, Limits())["blocking"] is False


def test_audit_catches_claims_quantities_missing_attributes_and_utf8():
    copy = draft(FACTS, Limits(), Plan())
    changed = copy.model_copy(update={"title": "Organic Robusta coffee 250 g", "bullets": ["Ingredients: Coconut"],
                                      "search_terms": "é" * 11, "creative": "doctor recommended"})
    report = audit(changed, FACTS, Limits(search_bytes=20))
    assert report["blocking"]
    messages = " ".join(finding["message"] for finding in report["findings"])
    for expected in ("doctor recommended", "robusta", "weight", "ingredient statement", "UTF-8"):
        assert expected in messages
    assert audit(copy, Facts(), Limits())["blocking"]


def test_local_ollama_uses_structured_output_rejects_remote_and_falls_back(monkeypatch):
    calls = []
    model = "local:test"

    class Opener:
        def open(self, request, timeout):
            calls.append(request)
            if isinstance(request, str):
                return io.BytesIO(json.dumps({"models": [{"name": model, "size": 123}]}).encode())
            assert request.full_url.endswith("/api/chat")
            body = json.loads(request.data)
            assert body["format"]["additionalProperties"] is False
            assert not body["stream"] and "tools" not in body
            assert FACTS.evidence not in body["messages"][1]["content"]
            return io.BytesIO(json.dumps({"message": {"content": json.dumps(reply)}}).encode())

    monkeypatch.setattr("sellerpilot.listing_provider.build_opener", lambda *args: Opener())
    cfg = Settings(ollama_model=model, enable_listing_ai=True)
    reply = {"style": "pack_first", "keywords": ["kaapi"]}
    assert local_plan(cfg, FACTS).style == "pack_first"
    reply["keywords"] = ["unverified claim"]
    assert local_plan(cfg, FACTS) is None
    reply["keywords"] = []
    reply["ingredients"] = "Coconut"
    assert local_plan(cfg, FACTS) is None
    before = len(calls)
    assert local_plan(cfg.model_copy(update={"ollama_model": "foo:cloud"}), FACTS) is None
    assert len(calls) == before


def test_definition_offline_dialect_and_utf8():
    definition = {"product_type": "COFFEE", "locale": "en_IN", "schema": {
        "type": "object", "$defs": {"name": {"type": "string", "maxUtf8ByteLength": 4}},
        "properties": {"name": {"$ref": "#/$defs/name"}}, "required": ["name"],
    }}
    safe_schema(definition["schema"])
    assert schema_report(definition, FACTS, {"name": "éé"})["state"] == "checked"
    assert schema_report(definition, FACTS, {"name": "ééé"})["state"] == "failed"
    assert schema_report(definition, FACTS, {})["state"] == "failed"
    assert schema_report(definition, FACTS.model_copy(update={"locale": "en_US"}), {})["state"] == "unavailable"
    with pytest.raises(ValueError, match="local"):
        safe_schema({"type": "object", "$ref": "https://example.invalid/schema"})
    definition["schema"]["properties"]["packs"] = {
        "type": "array", "selectors": ["market"], "maxUniqueItems": 1, "editable": False,
    }
    good = {"name": "ok", "packs": [{"market": "IN"}, {"market": "US"}]}
    assert schema_report(definition, FACTS, good)["state"] == "checked"
    assert schema_report(definition, FACTS, good, ["packs"])["state"] == "failed"
    assert schema_report(definition, FACTS, {**good, "packs": [*good["packs"], {"market": "IN"}]})["state"] == "failed"


@pytest.fixture
def listing(tmp_path):
    url = f"sqlite:///{(tmp_path / 'listing.db').as_posix()}"
    engine = open_engine(url)
    db.metadata.create_all(engine)
    with Session(engine) as session, session.begin():
        demo = locked_account(session, Mode.DEMO)
        demo_sku = session.scalar(db.skus.insert().values(account_id=demo, sku="BB-DEMO").returning(db.skus.c.id))
    with TestClient(create_app(Settings(database_url=url, mode=Mode.MANUAL, enable_listing_ai=False))) as client:
        create = client.post(ROOT + "/products", json={"sku": "OWNER-1", "asin": "B010ABC123"}, headers=HEADERS)
        assert create.status_code == 200, create.text
        item = create.json()
        yield client, ROOT + "/" + str(item["id"]), engine, demo_sku
    engine.dispose()


def write(client, path, action, revision, method="POST", **fields):
    return client.request(method, path + "/" + action, json={"revision": revision, **fields}, headers=HEADERS)


def test_scoped_registration_import_and_source_lineage(listing):
    client, path, engine, demo_sku = listing
    assert client.get(ROOT + "?q=B010").json()["products"][0]["sku"] == "OWNER-1"
    assert not client.get(ROOT + "?q=BB-DEMO").json()["products"]
    assert client.get(ROOT + f"/{demo_sku}").status_code == 404
    assert client.post(path + "/import", json={"revision": 0, "document": "{}"}).status_code == 403
    assert client.post(path + "/import", json={"revision": 0, "document": "{}"},
                       headers={**HEADERS, "Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert write(client, path, "import", 0, document='{"sku":"wrong","title":"Coffee"}').status_code == 422
    original = ' \n{"sku":"OWNER-1","title":"Existing copy","bullets":["First bullet"]}\n'
    response = write(client, path, "import", 0, document=original)
    assert response.status_code == 200, response.text
    assert client.get(path + "/versions/1/source").text == original
    assert write(client, path, "import", 1, document=original).json()["status"] == "unchanged"
    with Session(engine) as session:
        account = locked_account(session, Mode.MANUAL)
        sku_id = int(path.split("/")[-1])
        assert listing_text(session, account, sku_id)[0] == "Existing copy First bullet"


def test_version_conflict_approval_repeat_restoration_and_no_external_call(listing):
    client, path, _, _ = listing
    assert write(client, path, "generate", 0).status_code == 422
    res = write(client, path, "settings", 0, "PUT", facts=FACTS.model_dump(), limits=Limits().model_dump())
    assert res.status_code == 200, res.text
    assert write(client, path, "generate", 0).status_code == 409
    generated = write(client, path, "generate", 1).json()
    assert "template" in generated["source"]
    assert write(client, path, "draft", 1, "PUT", content=generated["proposed"]).status_code == 200
    assert write(client, path, "approve", 2, version=2).status_code == 422
    assert write(client, path, "approve", 2, version=2, confirmed_facts=True).status_code == 200
    assert write(client, path, "approve", 2, version=2, confirmed_facts=True).json()["version"] == 3
    state = client.get(path).json()
    assert state["current_version"] is None and state["proposal"]["sp_api_status"] == "unconnected"
    assert state["proposal"]["request_preview"] is None
    assert write(client, path, "settings", 3, "PUT", facts=FACTS.model_dump(),
                 limits=Limits(title=160).model_dump()).status_code == 200
    assert client.get(path).json()["proposal"]["status"] == "stale_local_proposal"
    assert write(client, path, "restore/2", 4).status_code == 200
    assert client.get(path).json()["history"][0]["kind"] == "restored"
    assert client.get(path).json()["proposal"] is None


def test_enforced_definition_blocks_then_produces_scoped_patch_preview(listing):
    client, path, _, _ = listing
    write(client, path, "settings", 0, "PUT", facts=FACTS.model_dump(), limits=Limits().model_dump())
    old = {"value": "Baseline Coffee", "marketplace_id": MARKETPLACE_ID, "language_tag": "en_IN"}
    other = {"value": "Other locale", "marketplace_id": MARKETPLACE_ID, "language_tag": "en_US"}
    original = {"sku": "OWNER-1", "summaries": [{"marketplaceId": MARKETPLACE_ID, "asin": "B010ABC123"}],
                "attributes": {"item_name": [old, other], "brand": [{"value": "Bold & Brew"}]}}
    result = write(client, path, "import", 1, document=json.dumps(original))
    assert result.status_code == 200, result.text
    bundle = {"productType": "COFFEE", "marketplaceIds": [MARKETPLACE_ID], "locale": "en_IN",
              "requirementsEnforced": "ENFORCED", "schema": {"type": "object", "required": ["brand", "item_name"],
              "properties": {"item_name": {"type": "array", "items": {"type": "object",
                  "properties": {"value": {"type": "string", "maxLength": 15}}}}}}}
    assert write(client, path, "definition", 2, document=json.dumps(bundle)).status_code == 200
    copy = draft(FACTS, Limits(), Plan()).model_dump()
    assert write(client, path, "draft", 3, "PUT", content=copy).status_code == 200
    assert write(client, path, "approve", 4, version=4, confirmed_facts=True).status_code == 422
    bundle["schema"]["properties"]["item_name"]["items"]["properties"]["value"]["maxLength"] = 100
    assert write(client, path, "definition", 4, document=json.dumps(bundle)).status_code == 200
    assert write(client, path, "approve", 5, version=4, confirmed_facts=True).status_code == 200
    state = client.get(path).json()
    assert state["current"]["title"] == old["value"]
    preview = state["proposal"]["request_preview"]
    title_patch = next(row for row in preview["patches"] if row["path"] == "/attributes/item_name")
    assert other in title_patch["value"] and old not in title_patch["value"]
    assert not any(row["path"] == "/attributes/brand" for row in preview["patches"])
