from dataclasses import replace
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
import sqlalchemy as sa
from sqlalchemy.orm import Session

from sellerpilot import schema
from sellerpilot.amc_api import create_amc_router
from sellerpilot.autopilot import State, persist, storage
from sellerpilot.config import Mode, Settings
from sellerpilot.db import open_engine
from sellerpilot.domain.amc import MAX_ROWS, REPORTS, QueryRejected, VerifiedAmcAccess, demo_query, registry
from sellerpilot.import_repository import locked_account

BASE = "/api/v1/amc"
HEADER = {"X-SellerPilot-Amc": "1"}


@pytest.fixture
def workspace(tmp_path):
    engine = open_engine(f"sqlite:///{(tmp_path / 'amc.db').as_posix()}")
    schema.metadata.create_all(engine)

    def client(mode=Mode.DEMO, enabled=True):
        settings = Settings(database_url=str(engine.url), mode=mode, enable_amc=enabled)
        app = FastAPI()
        app.include_router(create_amc_router(engine, settings))
        return TestClient(app)

    yield engine, client
    engine.dispose()


@pytest.mark.parametrize("sql", [
    "SELECT * FROM sqlite_master",
    "SELECT * FROM sales_orders",
    "SELECT load_extension('binary')",
    "SELECT * FROM pragma_database_list",
    "SELECT 1; DROP TABLE demo_funnel",
    "WITH sample AS (SELECT 1) DELETE FROM demo_funnel",
    "WITH RECURSIVE c(n) AS (SELECT 1 UNION ALL SELECT n+1 FROM c) SELECT MAX(n) FROM c",
    "ATTACH DATABASE 'other.db' AS other",
    "SELECT x'aa' AS binary",
    "SELECT 1e999",
    "EXPLAIN SELECT * FROM demo_funnel",
])
def test_demo_sql_rejects_unsafe_or_unusable_operations(sql):
    with pytest.raises(QueryRejected):
        demo_query(sql)


def test_demo_sql_returns_aggregates_and_truncates():
    result = demo_query("WITH staged AS (SELECT cohort_count FROM demo_funnel) SELECT COUNT(*) AS stages FROM staged")
    assert result["columns"] == ["stages"] and result["rows"] == [(4,)]
    many = demo_query("SELECT a.stage FROM demo_funnel a, demo_funnel b, demo_funnel c, demo_funnel d")
    assert many["truncated"] and len(many["rows"]) == MAX_ROWS
    assert demo_query("SELECT stage FROM demo_funnel WHERE 1 = 0")["rows"] == []
    costly = "SELECT COUNT(*) FROM " + ", ".join(f"demo_funnel t{i}" for i in range(13))
    with pytest.raises(QueryRejected, match="bounded"):
        demo_query(costly)


def test_registry_requires_matching_instance_account_and_operation_grants():
    grant = VerifiedAmcAccess(4, "example", frozenset({"query", "activation"}), frozenset({"query", "overlap"}), True)
    params = {"enabled": True, "account": 4, "instance": "example", "grant": grant}
    assert registry(Mode.PRODUCTION, **params)["query"]["state"] == "authorized"
    assert registry(Mode.PRODUCTION, **params)["activation"]["state"] == "unavailable"
    assert registry(Mode.PRODUCTION, **params)["overlap"]["state"] == "unavailable"
    for mode, changes in [(Mode.SANDBOX, {}), (Mode.PRODUCTION, {"account": 3}), (Mode.PRODUCTION, {"instance": "other"})]:
        assert registry(mode, **(params | changes))["query"]["state"] == "unavailable"
    assert registry(Mode.DEMO, enabled=False)["query"]["state"] == "disabled"
    activated = replace(grant, authorized=frozenset({"activation"}))
    assert registry(Mode.PRODUCTION, **(params | {"grant": activated}))["activation"]["state"] == "unavailable"
    activated = replace(activated, authorized_destinations=frozenset({"an-official-destination-reference"}))
    assert registry(Mode.PRODUCTION, **(params | {"grant": activated}))["activation"]["state"] == "authorized"


def test_report_query_history_templates_and_idempotency(workspace):
    engine, client = workspace
    demo = client()
    for key in REPORTS:
        response = demo.get(BASE + "/reports/" + key)
        assert response.status_code == 200, response.text
        report = response.json()
        assert report["rows"] and report["source"] == "synthetic_aggregate"
        assert report["period"]["start"] < report["period"]["end"]
    assert demo.get(BASE + "/reports/unsupported").status_code == 422
    key = str(uuid4())
    sql = "SELECT stage, cohort_count FROM demo_funnel"
    body = {"sql": sql, "request_id": key}
    assert demo.post(BASE + "/queries", json=body).status_code == 403
    assert demo.post(BASE + "/queries", headers={**HEADER, "Sec-Fetch-Site": "cross-site"}, json=body).status_code == 403
    response = demo.post(BASE + "/queries", headers=HEADER, json=body)
    assert response.status_code == 200 and response.json()["state"] == "completed"
    assert demo.post(BASE + "/queries", headers=HEADER, json=body).json() == response.json()
    assert demo.post(BASE + "/queries", headers=HEADER, json={**body, "sql": "SELECT 2"}).status_code == 409
    bad = demo.post(BASE + "/queries", headers=HEADER, json={"sql": "SELECT * FROM sqlite_schema", "request_id": str(uuid4())})
    assert bad.json()["state"] == "failed" and "rows" not in bad.json()["payload"]
    history = demo.get(BASE).json()["history"]
    assert [item["state"] for item in history] == ["failed", "completed"]
    assert history[1]["payload"]["row_count"] == 4 and "rows" not in history[1]["payload"]
    assert demo.get(BASE + "/queries/" + key).json()["payload"]["rows"] == response.json()["payload"]["rows"]
    assert demo.get(BASE + "/queries/" + str(uuid4())).status_code == 404
    assert demo.post(BASE + "/templates", headers=HEADER, json={"name": "Unsafe", "sql": "SELECT load_extension('plugin')"}).status_code == 422
    saved = demo.post(BASE + "/templates", headers=HEADER, json={"name": "My funnel", "sql": sql}).json()
    assert len(demo.get(BASE).json()["templates"]) == 1
    archive = BASE + "/templates/" + saved["record_key"] + "/"
    assert demo.delete(archive + "0", headers=HEADER).status_code == 409
    assert demo.delete(archive + str(saved["revision"]), headers=HEADER).status_code == 200
    assert demo.get(BASE).json()["templates"] == []
    with Session(engine) as session:
        assert session.scalar(sa.select(sa.func.count()).select_from(schema.audit_history).where(
            schema.audit_history.c.event == "amc_demo_query")) == 2


@pytest.mark.parametrize("mode", [Mode.MANUAL, Mode.SANDBOX, Mode.PRODUCTION])
def test_metadata_never_enables_features_and_non_demo_scopes_are_isolated(workspace, mode):
    _, client = workspace
    disconnected = client(mode)
    demo = client()
    body = {"label": "Bold & Brew", "instance_reference": "owner-instance", "revision": 0}
    result = disconnected.put(BASE + "/connection", headers=HEADER, json=body)
    assert result.json() == {"revision": 1, "connected": False}
    assert disconnected.put(BASE + "/connection", headers=HEADER, json=body).status_code == 409
    assert disconnected.put(BASE + "/connection", headers=HEADER, json={**body, "token": "never-a-field"}).status_code == 422
    status = disconnected.get(BASE).json()
    assert status["connection"]["state"] == "disconnected" and status["connection"]["last_verified"] is None
    assert status["capabilities"]["query"]["state"] == "unavailable" and not status["history"]
    assert not status["schema"] and all(report["sql"] is None for report in status["reports"])
    assert demo.get(BASE).json()["connection"]["record"] is None
    assert disconnected.get(BASE + "/reports/funnel").status_code == 409
    assert disconnected.post(BASE + "/queries", headers=HEADER, json={"sql": "SELECT 1", "request_id": str(uuid4())}).status_code == 409
    assert disconnected.post(BASE + "/audiences", headers=HEADER, json={
        "name": "Audience", "segment": "repeat_buyers", "window": 28, "request_id": str(uuid4())}).status_code == 409
    assert disconnected.delete(BASE + "/connection/1", headers=HEADER).status_code == 200
    assert disconnected.get(BASE).json()["connection"]["record"] is None


def test_feature_flag_keeps_registry_available_and_blocks_actions(workspace):
    _, client = workspace
    disabled = client(enabled=False)
    status = disabled.get(BASE).json()
    assert all(item["state"] == "disabled" for item in status["capabilities"].values())
    assert disabled.get(BASE + "/reports/overlap").status_code == 409
    assert disabled.put(BASE + "/connection", headers=HEADER, json={"label": "Local", "revision": 0}).status_code == 409


def test_audience_suppression_approval_emergency_stop_and_replay(workspace):
    engine, client = workspace
    demo = client()

    def draft(segment, window):
        values = {"name": "Coffee", "segment": segment, "window": window, "request_id": str(uuid4())}
        return demo.post(BASE + "/audiences", headers=HEADER, json=values).json()

    def step(row, action, confirmed=True):
        return demo.post(BASE + "/audiences/" + row["record_key"] + "/" + action, headers=HEADER,
                         json={"revision": row["revision"], "approved": confirmed})

    sparse = draft("cross_product", 7)
    assert sparse["payload"]["suppressed"] and sparse["payload"]["estimated_size"] is None
    assert step(sparse, "approve").status_code == 409
    row = draft("repeat_buyers", 28)
    assert step(row, "simulate").status_code == 409
    assert step(row, "approve", False).status_code == 422
    approved = step(row, "approve").json()
    assert approved["state"] == "approved"
    with Session(engine) as session, session.begin():
        account = locked_account(session, Mode.DEMO)
        persist(session, account, storage(session, account), State(emergency_stop=True))
    assert demo.get(BASE).json()["automation_stopped"]
    assert step(approved, "simulate").status_code == 409
    with Session(engine) as session, session.begin():
        account = locked_account(session, Mode.DEMO)
        persist(session, account, storage(session, account), State())
    result = step(approved, "simulate").json()
    assert result["state"] == "simulated" and result["payload"]["destination"] == "Local simulation"
    assert step(approved, "simulate").json() == result
    with Session(engine) as session:
        assert session.scalar(sa.select(sa.func.count()).select_from(schema.audit_history).where(
            schema.audit_history.c.event == "amc_audience_simulated")) == 1
