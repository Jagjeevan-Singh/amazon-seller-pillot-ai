"""Transactional scheduling with an account lock and durable hourly reconciliation."""
import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import sqlalchemy as sa
from sqlalchemy.orm import Session

from sellerpilot import schema as db
from sellerpilot.autopilot import audited
from sellerpilot.config import IST, Mode
from sellerpilot.daypart_provider import Action, ImportedHours, LocalScheduleActions
from sellerpilot.domain.dayparting import NEUTRAL, RECOVERY_HOURS, UTC, Policy, current_slot, decision, evaluate, missed_slots
from sellerpilot.import_repository import find_account, locked_account
from sellerpilot.keyword_provider import profit_signals
from sellerpilot.planning_api import autopilot_state

log = logging.getLogger(__name__)
PREFIX = "daypart:"
policies = db.automation_policies
jobs = db.daypart_jobs


def aware(value):
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def campaign_rows(session, account):
    c = db.campaigns.c
    labels = db.daily_ad_metrics.c
    names = (sa.select(labels.campaign_name).where(labels.account_id == account, labels.campaign_id == c.id,
             labels.campaign_name.is_not(None)).order_by(labels.day.desc(), labels.id.desc()).limit(1).scalar_subquery())
    return session.execute(sa.select(c.id, c.ad_type, sa.func.coalesce(names, c.campaign_key).label("label"))
                           .where(c.account_id == account).order_by(c.ad_type, c.id)).all()


def policy_row(session, account, campaign):
    return session.execute(sa.select(policies).where(policies.c.account_id == account,
                           policies.c.policy_key == PREFIX + str(campaign))).one_or_none()


def block_reason(controls, campaign):
    if controls.emergency_stop or controls.paused:
        return "Global AutoPilot emergency stop or pause is engaged."
    configuration = controls.configuration
    if (campaign in configuration.eligible_campaigns
            and configuration.mode.value in {"approval_required", "restricted_automatic"}):
        return "AutoPilot owns changes for this campaign. Adjust its eligibility or execution mode."
    return None


class DaypartService:
    def __init__(self, engine, settings, reader=None, actions=None):
        self.engine = engine
        self.settings = settings
        self.reader = reader or ImportedHours()
        self.actions = actions or LocalScheduleActions(settings.mode)

    def evidence(self, session, account, campaign, policy, now, signals=None):
        end = now.astimezone(IST).date()
        records = self.reader.load(session, account, campaign, end - timedelta(days=policy.lookback - 1),
                                   end, self.settings.attribution_days)
        # Ignore the open hour and impossible future observations.
        hours = [item for item in records if item.start + timedelta(hours=1) <= now]
        target_cpa = None
        if hours:
            p, g = db.advertised_products.c, db.ad_groups.c
            groups = db.ad_groups.outerjoin(db.advertised_products, sa.and_(
                p.account_id == g.account_id, p.ad_group_id == g.id))
            skus = set(session.scalars(sa.select(p.sku_id).select_from(groups)
                                      .where(g.account_id == account, g.campaign_id == campaign)))
            if len(skus) == 1 and None not in skus:
                if signals is None:
                    signals, _ = profit_signals(self.engine, self.settings, end)
                target_cpa = signals.get(next(iter(skus)))
        report, recommendations = evaluate(hours, policy, now, self.settings.attribution_days, target_cpa)
        return hours, report, recommendations

    def tick(self, now=None):
        if self.settings.mode not in {Mode.DEMO, Mode.MANUAL}:
            return 0
        now = aware(now or datetime.now(UTC)).astimezone(UTC)
        with Session(self.engine) as read:
            account = find_account(read, self.settings.mode)
            if account is None:
                return 0
            active = read.scalar(sa.select(policies.c.id).where(policies.c.account_id == account,
                 policies.c.policy_key.like(PREFIX + "%"), policies.c.status == "enabled").limit(1))
        if not active:
            return 0

        with Session(self.engine) as session, session.begin():
            account = locked_account(session, self.settings.mode)
            controls = autopilot_state(session, account)
            session.execute(jobs.update().where(jobs.c.account_id == account, jobs.c.status == "pending",
                            jobs.c.expires <= now).values(status="expired", reason="The local review window ended."))
            rows = session.execute(sa.select(policies).where(policies.c.account_id == account,
                 policies.c.policy_key.like(PREFIX + "%"), policies.c.status == "enabled").order_by(policies.c.id)).all()
            committed = set(session.scalars(sa.select(db.import_jobs.c.id).where(
                db.import_jobs.c.account_id == account, db.import_jobs.c.status == "committed")))
            created = sum(self.reconcile(session, account, stored, controls, committed, now) for stored in rows)
        return created

    def reconcile(self, session, account, stored, controls, committed, now):
        config = dict(stored.configuration)
        policy = Policy.model_validate(config["policy"])
        revision = config["revision"]
        campaign = config["campaign"]
        zone = ZoneInfo(policy.timezone)
        target = current_slot(now, zone)
        if target is None or now >= target + timedelta(hours=1):
            return 0
        blocker = block_reason(controls, campaign)
        pending = session.execute(sa.select(jobs).where(jobs.c.account_id == account,
                        jobs.c.campaign_id == campaign, jobs.c.status == "pending")).all()
        for job in pending:
            removed = not set(job.import_jobs) <= committed
            if blocker or removed:
                session.execute(jobs.update().where(jobs.c.id == job.id).values(
                    status="blocked", reason=blocker or "Supporting hourly imports were rolled back."))
        exists = session.scalar(sa.select(jobs.c.id).where(jobs.c.account_id == account, jobs.c.campaign_id == campaign,
                                                         jobs.c.slot == target, jobs.c.revision == revision))
        # A neutral slot also receives a cursor, so duplicate ticks do no analysis.
        cursor = datetime.fromisoformat(config["cursor"]) if config.get("cursor") else None
        if (cursor and target < cursor) or exists or cursor == target:
            return 0
        if not session.scalar(sa.select(db.campaigns.c.id).where(db.campaigns.c.account_id == account,
                     db.campaigns.c.id == campaign, db.campaigns.c.ad_type == "SP")):
            return 0
        latest = session.execute(sa.select(jobs.c.multiplier, jobs.c.status).where(jobs.c.account_id == account,
                    jobs.c.campaign_id == campaign).order_by(jobs.c.id.desc()).limit(1)).one_or_none()
        recommended, report = {}, None
        if policy.kind == "recommended" and blocker is None:
            _, report, recommended = self.evidence(session, account, campaign, policy, now)
        def record(slot, status, multiplier, reason, sources=()):
            session.execute(jobs.insert().values(account_id=account, campaign_id=campaign, policy_id=stored.id,
                         revision=revision, slot=slot, expires=slot + timedelta(hours=1), status=status,
                         multiplier=multiplier, reason=reason, recorded_at=now, import_jobs=list(sources)))

        created = 0
        for slot in missed_slots(cursor, target, zone):
            multiplier, reason = decision(policy, slot, {})
            # Historical recommendation decisions cannot be reconstructed from today's evidence.
            if multiplier != NEUTRAL:
                record(slot, "missed", multiplier, "Elapsed while offline or delayed. " + reason)
                created += 1
        if cursor and target - cursor > timedelta(hours=RECOVERY_HOURS):
            audited(session, account, "daypart_recovery_truncated", {"campaign_id": campaign})

        multiplier, reason = decision(policy, target, recommended)
        baseline = latest and latest.status in {"simulated", "pending", "expired"} and latest.multiplier != NEUTRAL
        recommendation_block = policy.kind == "recommended" and reason == "hourly evidence" and (
            report is None or not report["fresh"] or report["target_cpa"] is None)
        if blocker or recommendation_block:
            record(target, "blocked", multiplier, blocker or "Fresh hourly data and matched product profitability are required.")
            created += 1
        elif multiplier != NEUTRAL or baseline:
            imports = []
            if reason == "hourly evidence" and report:
                local = target.astimezone(zone)
                imports = next((cell["import_jobs"] for cell in report["cells"] if
                       (cell["weekday"], cell["hour"]) == (local.weekday(), local.hour)), [])
            action = Action(campaign, target, target + timedelta(hours=1), multiplier, f"{account}:{campaign}:{revision}:{target.isoformat()}")
            result = self.actions.stage(action)
            expected = "simulated" if self.settings.mode is Mode.DEMO else "pending"
            if result != expected:
                raise ValueError("Schedule provider returned an unsupported local result")
            record(target, result, multiplier, reason, imports)
            created += 1

        config["cursor"] = target.isoformat()
        session.execute(policies.update().where(policies.c.account_id == account, policies.c.id == stored.id)
                        .values(configuration=config))
        return created


def background_tick(service):
    try:
        service.tick()
    except Exception as error:
        # Transaction rollback leaves the slot eligible for a subsequent poll.
        log.error("Daypart scheduler tick failed (%s)", type(error).__name__)
