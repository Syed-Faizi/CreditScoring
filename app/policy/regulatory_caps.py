"""R-8 exposure and DBR caps. Every number comes from regulatory.yaml."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from app.core_banking import CoreBankingProfile
from app.policy.limit_calc import emi, present_value
from app.schemas.decision import DBRInfo, R8Info
from app.schemas.ecib import ECIBReport, Facility, FacilityStatus


def is_own_institution(name: str, aliases: list[str]) -> bool:
    text = re.sub(r"[^a-z0-9 ]+", " ", name.lower())
    text = re.sub(r"\s+", " ", text).strip()
    return any(re.search(rf"\b{re.escape(a.lower())}\b", text) for a in aliases)


def other_bank_facilities(report: ECIBReport | None, reg: dict[str, Any]) -> list[Facility]:
    """Open eCIB facilities, excluding NBP's own (core banking covers those)."""
    if report is None:
        return []
    return [f for f in report.facilities
            if f.status != FacilityStatus.CLOSED
            and not is_own_institution(f.institution, reg["own_institution_aliases"])]


def facility_installment(f: Facility, reg: dict[str, Any]) -> tuple[float, bool]:
    """Return (monthly installment, whether it was estimated)."""
    if f.facility_type.value == "credit_card":
        return f.outstanding * reg["dbr"]["credit_card_min_payment_pct"] / 100, False
    if f.monthly_installment is not None:
        return f.monthly_installment, False
    return f.outstanding * reg["dbr"]["missing_installment_pct"] / 100, f.outstanding > 0


@dataclass(frozen=True)
class Installments:
    nbp: float
    other: float
    estimated: bool

    @property
    def total(self) -> float:
        return self.nbp + self.other


def existing_installments(core: CoreBankingProfile, report: ECIBReport | None,
                          reg: dict[str, Any]) -> Installments:
    pairs = [facility_installment(f, reg) for f in other_bank_facilities(report, reg)]
    return Installments(nbp=sum(loan.monthly_installment for loan in core.loans),
                        other=sum(p[0] for p in pairs),
                        estimated=any(p[1] for p in pairs))


def _exposure(ftype: str, limit: float, outstanding: float, r8: dict[str, Any]) -> float:
    if ftype == "credit_card" and r8["card_exposure_basis"] == "limit":
        return max(limit, outstanding)
    return outstanding


def compute_r8(core: CoreBankingProfile, report: ECIBReport | None, requested: float,
               segment: str, reg: dict[str, Any]) -> R8Info:
    r8 = reg["r8_clean_limits"]
    items = [(x.facility_type.value, x.limit, x.outstanding)
             for x in [*core.loans, *other_bank_facilities(report, reg)]]
    clean = sum(_exposure(t, lim, out, r8) for t, lim, out in items
                if t not in r8["secured_types_excluded"])
    total = sum(_exposure(t, lim, out, r8) for t, lim, out in items
                if t not in r8["total_types_excluded"])
    cap = r8["prime_customer"] if segment == "prime_customer" else r8["standard"]
    headroom = max(0.0, min(cap - clean, r8["clean_plus_secured"] - total))
    return R8Info(existing_clean=clean, existing_total=total, headroom=headroom, cap=cap,
                  total_cap=r8["clean_plus_secured"], breach=requested > headroom)


def dbr_max_amount(income: float, installments: float, tenure: int, rate_pct: float,
                   cap_pct: float) -> float:
    """Largest loan whose EMI keeps total installments within the DBR cap."""
    return present_value(income * cap_pct / 100 - installments, rate_pct, tenure)


def compute_dbr(income: float, inst: Installments, amount: float, tenure: int,
                rate_pct: float, cap_pct: float) -> DBRInfo:
    new = emi(amount, rate_pct, tenure)
    return DBRInfo(existing_pct=round(100 * inst.total / income, 2),
                   resulting_pct=round(100 * (inst.total + new) / income, 2),
                   cap_pct=cap_pct, nbp_installments=round(inst.nbp, 2),
                   other_bank_installments=round(inst.other, 2),
                   estimated_installments=inst.estimated)
