from dataclasses import dataclass

from sellerpilot.config import Mode
from sellerpilot.domain.profit import ProfitSignal


@dataclass(frozen=True)
class BidProposal:
    current_paise: int
    proposed_paise: int
    operator_approved: bool


@dataclass(frozen=True)
class BidPolicy:
    minimum_paise: int
    maximum_paise: int
    max_change_percent: int


def bid_violations(proposal: BidProposal, policy: BidPolicy, mode: Mode,
                   profit: ProfitSignal | None = None) -> tuple[str, ...]:
    if not 0 < policy.minimum_paise <= policy.maximum_paise or not 0 <= policy.max_change_percent <= 100:
        raise ValueError("Invalid bid policy")
    checks = (
        (mode is not Mode.DEMO, "execution_disabled"),
        (not proposal.operator_approved, "operator_approval_required"),
        (proposal.current_paise <= 0, "invalid_current_bid"),
        (not policy.minimum_paise <= proposal.proposed_paise <= policy.maximum_paise, "bid_outside_limits"),
        (
            abs(proposal.proposed_paise - proposal.current_paise) * 100
            > proposal.current_paise * policy.max_change_percent,
            "change_exceeds_limit",
        ),
    )
    violations = [reason for failed, reason in checks if failed]
    if profit is not None:
        if profit.mode is not None and profit.mode is not mode:
            violations.append("profit_signal_mode_mismatch")
        elif not profit.eligible or profit.maximum_cpc_paise is None:
            violations.append("profit_ceiling_unavailable")
        elif proposal.proposed_paise > profit.maximum_cpc_paise:
            violations.append("bid_exceeds_profit_ceiling")
    return tuple(violations)
