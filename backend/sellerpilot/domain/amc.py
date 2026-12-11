"""AMC capability model and the local, aggregate-only demonstration database."""
from dataclasses import dataclass
from datetime import date, timedelta
from math import isfinite
import re
import sqlite3
from time import monotonic

REPORTS = {
    "funnel": ("Conversion funnel", "Stage counts from a nested synthetic cohort. Rates use the first stage as the denominator.",
               "SELECT stage, cohort_count FROM demo_funnel ORDER BY stage_order"),
    "overlap": ("Audience overlap", "Pairwise intersections and union sizes. Pairs can share members, so do not sum across rows.",
                "SELECT audience_a, audience_b, cohort_a, cohort_b, intersection_count, "
                "ROUND(100.0 * intersection_count / (cohort_a + cohort_b - intersection_count), 1) AS overlap_pct FROM demo_overlap"),
    "journey": ("Cross-ASIN journey", "Aggregated first and later product paths. These paths do not establish attribution or causality.",
             "SELECT first_asin_alias, later_asin_alias, cohort_count FROM demo_cross_product ORDER BY cohort_count DESC"),
    "repeat": ("Repeat purchase", "Synthetic purchase cohorts with a full 28-day observation window. Rates use initial buyers.",
               "SELECT product, first_buyers, repeat_buyers, ROUND(100.0 * repeat_buyers / first_buyers, 1) AS repeat_pct "
               "FROM demo_repeat_purchase"),
    "time": ("Time to conversion", "Synthetic converters grouped by elapsed time from the first observed exposure.",
             "SELECT elapsed, converters FROM demo_conversion_lag ORDER BY bucket_order"),
}
CAPABILITIES = ("query", "templates", "history", *REPORTS, "audience_builder", "activation")
DATA_VIEWS = {
    "demo_funnel": ("stage_order INTEGER, stage TEXT, cohort_count INTEGER", (
        (1, "Reached", 48600), (2, "Engaged", 12150), (3, "Product detail viewed", 6760), (4, "Purchased", 1930))),
    "demo_overlap": ("audience_a TEXT, audience_b TEXT, cohort_a INTEGER, cohort_b INTEGER, intersection_count INTEGER", (
        ("Discovery", "Brand search", 32300, 10200, 5280), ("Discovery", "Product viewers", 32300, 6760, 4320),
        ("Brand search", "Product viewers", 10200, 6760, 2960))),
    "demo_cross_product": ("first_asin_alias TEXT, later_asin_alias TEXT, cohort_count INTEGER", (
        ("Demo Classic 100 g", "Demo Dark Roast 100 g", 410), ("Demo Dark Roast 100 g", "Demo Classic 100 g", 305),
        ("Demo Vanilla 100 g", "Demo Classic 100 g", 218), ("Demo Classic 100 g", "Demo Vanilla 100 g", 174))),
    "demo_repeat_purchase": ("product TEXT, first_buyers INTEGER, repeat_buyers INTEGER", (
        ("Classic 100 g", 768, 246), ("Dark Roast 100 g", 540, 159), ("Vanilla 100 g", 352, 103))),
    "demo_conversion_lag": ("bucket_order INTEGER, elapsed TEXT, converters INTEGER", (
        (1, "Less than 1 day", 435), (2, "1–3 days", 671), (3, "4–7 days", 514), (4, "8–14 days", 310))),
}
SEGMENTS = {
    "viewed_no_purchase": ("Product viewers without a purchase", {7: 1340, 14: 2720, 28: 4830}),
    "repeat_buyers": ("Repeat buyers", {7: 164, 14: 296, 28: 508}),
    "cross_product": ("Cross-product shoppers", {7: 37, 14: 218, 28: 410}),
}
DEMO_AUDIENCE_FLOOR = 100
MAX_ROWS = 150
MAX_RESULT_BYTES = 256_000
SAFE_FUNCTIONS = frozenset(("abs", "avg", "coalesce", "count", "ifnull", "like", "lower", "max", "min", "nullif",
                            "round", "sum", "total", "upper"))


class QueryRejected(ValueError):
    pass


@dataclass(frozen=True)
class VerifiedAmcAccess:
    """Provider-verified grants for exactly one seller account and AMC instance."""
    account_id: int
    instance: str
    supported: frozenset[str]
    authorized: frozenset[str]
    aggregate_only: bool
    authorized_destinations: frozenset[str] = frozenset()


def registry(mode, *, enabled, account=None, instance=None, grant=None):
    verified = (mode == "production" and instance and grant and grant.instance == instance
                and grant.account_id == account and grant.aggregate_only)
    result = {}
    for key in CAPABILITIES:
        if not enabled:
            state, reason = "disabled", "Amazon Marketing Cloud is disabled in local settings."
        elif mode == "demo":
            state, reason = "demo", "Synthetic aggregates and local simulation."
        elif (verified and key in grant.supported and key in grant.authorized
              and (key != "activation" or grant.authorized_destinations)):
            state, reason = "authorized", "Amazon verified this operation for the selected instance."
        else:
            state, reason = "unavailable", "An eligible Amazon Marketing Cloud instance and authorized connector are required."
        result[key] = {"state": state, "reason": reason}
    return result


def period(day: date):
    return {"start": (day - timedelta(days=28)).isoformat(), "end": (day - timedelta(days=1)).isoformat()}


def _authorize(operation, arg1, arg2, database, trigger):
    if operation == sqlite3.SQLITE_SELECT:
        return sqlite3.SQLITE_OK
    if operation == sqlite3.SQLITE_READ and arg1 in DATA_VIEWS and database in {"main", None}:
        return sqlite3.SQLITE_OK
    if operation == sqlite3.SQLITE_FUNCTION and (arg2 or "").lower() in SAFE_FUNCTIONS:
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def demo_query(sql):
    """Only an ephemeral database of pre-aggregated fixtures is exposed to SQL."""
    if len(sql) > 6000 or not re.match(r"\s*(select|with)\b", sql, re.IGNORECASE):
        raise QueryRejected("Start with SELECT or WITH and use up to 6,000 characters.")
    connection = sqlite3.connect(":memory:")
    try:
        for table, (schema, rows) in DATA_VIEWS.items():
            width = len(rows[0])
            connection.execute(f"CREATE TABLE {table} ({schema})")
            connection.executemany(f"INSERT INTO {table} VALUES ({','.join('?' * width)})", rows)
        connection.execute("PRAGMA query_only = ON")
        connection.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 128_000)
        connection.setlimit(sqlite3.SQLITE_LIMIT_COLUMN, 32)
        connection.setlimit(sqlite3.SQLITE_LIMIT_EXPR_DEPTH, 60)
        connection.setlimit(sqlite3.SQLITE_LIMIT_COMPOUND_SELECT, 12)
        connection.set_authorizer(_authorize)
        deadline = monotonic() + 0.3
        ticks = 0

        def limit():
            nonlocal ticks
            ticks += 1
            return int(ticks >= 160 or monotonic() >= deadline)

        connection.set_progress_handler(limit, 1_000)
        cursor = connection.execute(sql)
        if cursor.description is None:
            raise QueryRejected("Use a read-only SELECT over the listed Demo aggregate tables.")
        rows = cursor.fetchmany(MAX_ROWS + 1)
        if any(isinstance(value, bytes) or isinstance(value, float) and not isfinite(value)
               for row in rows for value in row):
            raise QueryRejected("Only text, finite numbers and NULL are supported in Demo results.")
        if sum(len(value.encode()) for row in rows for value in row if isinstance(value, str)) > MAX_RESULT_BYTES:
            raise QueryRejected("The result is too large. Select fewer columns or filter the source.")
        return {"columns": [item[0] for item in cursor.description], "rows": rows[:MAX_ROWS],
                "truncated": len(rows) > MAX_ROWS}
    except (sqlite3.Error, UnicodeError) as exc:
        raise QueryRejected("Use one bounded SELECT over the listed Demo aggregate tables and supported functions.") from exc
    finally:
        connection.close()


def audience_preview(segment, window):
    label, sizes = SEGMENTS[segment]
    count = sizes[window]
    return {"segment": segment, "label": label, "window": window,
            "estimated_size": count if count >= DEMO_AUDIENCE_FLOOR else None,
            "suppressed": count < DEMO_AUDIENCE_FLOOR}
