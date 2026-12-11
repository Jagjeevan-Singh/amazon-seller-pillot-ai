"""Data-backed local alert candidates and conservative optional delivery."""
from dataclasses import dataclass
from datetime import timedelta
from email.message import EmailMessage
from hashlib import sha256
import json
import re
import smtplib
import ssl
from urllib.request import ProxyHandler, Request, build_opener

import sqlalchemy as sa

from sellerpilot import schema as db
from sellerpilot.assistant_tools import ReadTools
from sellerpilot.dashboard import demo_business
from sellerpilot.domain.metrics import ratio, summarize
from sellerpilot.local_embeddings import NoRedirect
from sellerpilot.operations_repository import inventory


@dataclass(frozen=True)
class Candidate:
    kind: str
    subject: str
    marker: str
    title: str
    detail: str
    path: str

    @property
    def fingerprint(self):
        return sha256(json.dumps([self.kind, self.subject, self.marker]).encode()).hexdigest()


def candidates(session, account, readers: ReadTools, settings):
    today = readers.today
    mature_end = today - timedelta(days=readers.delay + 1)
    end = today - timedelta(days=1)
    first = end - timedelta(days=6)
    earlier_end = first - timedelta(days=1)
    earlier = earlier_end - timedelta(days=6)
    day_token = today.isoformat()
    output = []

    def emit(kind, subject, marker, title, detail, path):
        if kind in settings.enabled:
            output.append(Candidate(kind, str(subject), str(marker), title, detail, path))

    def fact_window(start, final):
        rows = readers.facts(start, final)
        return rows if len({r.day for r in rows}) == (final - start).days + 1 else []

    recent, previous = fact_window(first, end), fact_window(earlier, earlier_end)
    now, prior = summarize(recent), summarize(previous)
    if now.spend is not None and prior.spend is not None and prior.spend > 0:
        change = ratio(now.spend - prior.spend, prior.spend, 100)
        if change >= settings.spend_change_pct:
            emit("abnormal_spend", "account", end, "Reported advertising spend increased",
                 f"{change}% above the prior complete seven-day period.", "/campaigns")

    mature_start = mature_end - timedelta(days=6)
    earlier_mature = mature_start - timedelta(days=7)
    now_acos = summarize(fact_window(mature_start, mature_end)).acos_pct
    old_acos = summarize(fact_window(earlier_mature, mature_start - timedelta(days=1))).acos_pct
    if now_acos is not None and old_acos is not None and now_acos - old_acos >= settings.acos_increase_points:
        emit("increasing_acos", "account", mature_end, "Mature advertising ACoS increased",
             f"ACoS moved from {old_acos}% to {now_acos}% across complete mature periods.", "/campaigns")

    def business(start, final, rows):
        if readers.manual:
            return readers.repository.business(start, final, rows)
        return demo_business(rows) if rows else None

    current_sales, prior_sales = business(first, end, recent), business(earlier, earlier_end, previous)
    if current_sales and prior_sales and current_sales.total_sales is not None and prior_sales.total_sales:
        drop = ratio(prior_sales.total_sales - current_sales.total_sales, prior_sales.total_sales, 100)
        if drop >= settings.sales_drop_pct:
            emit("sales_decline", "account", end, "Reported account sales declined",
                 f"Business sales were {drop}% lower than the prior complete seven-day period.", "/")

    if "negative_profit" in settings.enabled:
        for item in readers.profit_report(end - timedelta(days=27), end).products:
            value = item.metrics.contribution_after_ads
            if value is not None and value < 0:
                emit("negative_profit", item.sku, end, f"{item.sku} · negative contribution",
                     f"Contribution after ads was INR {value} in the selected 28 completed days.", "/profit")

    if "low_inventory" in settings.enabled:
        for item in inventory(session, account, today, include_history=False):
            stock = item["stock"]
            if stock and item["fresh"] and item["inventory_risk"] in {"critical", "out_of_stock", "recovering"}:
                emit("low_inventory", item["sku"], stock["day"], f"{item['sku']} · inventory needs review",
                     f"Latest fulfillable stock {stock['available']}. Signal: {item['inventory_risk'].replace('_', ' ')}.", "/inventory")

    for table, stamp, key, statuses, route in (
        (db.execution_records, "created_at", "state", ("failed", "error", "expired"), "/autopilot"),
        (db.daypart_jobs, "recorded_at", "status", ("missed",), "/dayparting"),
        (db.report_runs, "slot", "status", ("failed", "missed"), "/reports"),
    ):
        c = table.c
        since = today - timedelta(days=7)
        q = sa.select(c.id, c[key]).where(c.account_id == account, c[key].in_(statuses), sa.func.date(c[stamp]) >= since)
        for identifier, state in session.execute(q.order_by(c.id.desc()).limit(30)):
            emit("job_failure", f"{table.name}:{identifier}", state, f"Local job {state}", "Review the durable job record.", route)

    c = db.external_api_connections.c
    q = sa.select(c.provider, c.state, c.id).where(c.account_id == account,
        sa.func.lower(c.state).in_(("failed", "expired", "revoked", "error", "unauthorized")))
    for provider, state, identifier in session.execute(q.limit(30)):
        emit("authorization", provider, f"{identifier}:{state}", "Amazon API authorization needs review",
             f"{provider} is recorded as {state}.", "/integrations")

    jobs = db.import_jobs.c
    for source, kinds in (("Advertising", ("ad_campaigns", "sb_campaigns", "sd_campaigns")),
                          ("Business sales", ("business", "sales_traffic"))):
        latest = session.scalar(sa.select(sa.func.max(jobs.coverage_end)).where(
            jobs.account_id == account, jobs.status == "committed", jobs.kind.in_(kinds)))
        if latest is None or (today - latest).days > settings.stale_days:
            marker = f"{latest}:{day_token}" if latest else "no-source"
            message = f"Newest reported date {latest}." if latest else "No committed report covers this source."
            emit("stale_data", source, marker, f"{source} coverage needs review", message, "/imports")

    if "unusual_campaign" in settings.enabled:
        grouped = {}
        for name, rows in (("recent", recent), ("prior", previous)):
            index = {}
            for row in rows:
                index.setdefault(row.campaign_id, []).append(row)
            grouped[name] = index
        for identifier, rows in grouped["recent"].items():
            earlier_rows = grouped["prior"].get(identifier, [])
            if len({item.day for item in rows}) != 7 or len({item.day for item in earlier_rows}) != 7:
                continue
            m, n = summarize(rows), summarize(earlier_rows)
            if m.cpc is not None and n.cpc and (m.clicks or 0) >= 30 and (n.clicks or 0) >= 30:
                change = ratio(m.cpc - n.cpc, n.cpc, 100)
                if change >= settings.campaign_cpc_rise_pct:
                    emit("unusual_campaign", identifier, end, f"{rows[-1].campaign_name} · unusual CPC increase",
                         f"CPC rose {change}% versus the prior seven-day period with at least 30 clicks in each.", "/campaigns")
    return output


GENERIC = "A local SellerPilot notification is available. Open SellerPilot AI on your workstation to review it."


def channel_ready(cfg, channel):
    if channel == "email":
        return all((cfg.report_email_host, cfg.report_email_from, cfg.report_email_to)) and (
            not cfg.report_email_user or bool(cfg.report_email_password.get_secret_value()))
    return bool(re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]{15,100}", cfg.report_telegram_token.get_secret_value()) and
                re.fullmatch(r"-?[0-9]{1,20}", cfg.report_telegram_chat))


def send_generic(cfg, channel):
    if channel == "email":
        message = EmailMessage()
        message["From"], message["To"], message["Subject"] = cfg.report_email_from, cfg.report_email_to, "SellerPilot local notification"
        message.set_content(GENERIC)
        with smtplib.SMTP_SSL(cfg.report_email_host, cfg.report_email_port, timeout=8, context=ssl.create_default_context()) as client:
            if cfg.report_email_user:
                client.login(cfg.report_email_user, cfg.report_email_password.get_secret_value())
            client.send_message(message)
    else:
        token = cfg.report_telegram_token.get_secret_value()
        request = Request(f"https://api.telegram.org/bot{token}/sendMessage", data=json.dumps(
            {"chat_id": cfg.report_telegram_chat, "text": GENERIC}).encode(), headers={"Content-Type": "application/json"})
        opener = build_opener(ProxyHandler({}), NoRedirect)
        with opener.open(request, timeout=8) as response:
            if json.loads(response.read(8192)).get("ok") is not True:
                raise OSError("Delivery was not acknowledged")
