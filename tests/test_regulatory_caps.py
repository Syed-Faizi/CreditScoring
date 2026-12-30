import pytest

from app.policy.limit_calc import emi
from app.policy.regulatory_caps import (
    Installments, compute_dbr, compute_r8, dbr_max_amount, existing_installments, is_own_institution,
)
from app.core_banking import NBPLoan
from app.schemas.ecib import ECIBReport


@pytest.fixture
def reg(cfg):
    return cfg.regulatory


@pytest.mark.parametrize("secured", ["auto_finance", "mortgage", "gold_loan", "lien_backed"])
def test_r8_excludes_secured_from_clean(core, facility, reg, secured):
    report = ECIBReport(facilities=[facility("personal_loan", 400_000), facility(secured, 2_000_000)])
    assert compute_r8(core, report, 500_000, "standard", reg).existing_clean == 400_000


def test_r8_headroom_and_breach(core, facility, reg):
    report = ECIBReport(facilities=[facility("personal_loan", 2_800_000)])
    r8 = compute_r8(core, report, 500_000, "standard", reg)
    assert (r8.headroom, r8.breach) == (200_000, True)
    assert not compute_r8(core, report, 200_000, "standard", reg).breach  # exactly at the cap


def test_r8_prime_cap(core, facility, reg):
    report = ECIBReport(facilities=[facility("personal_loan", 2_800_000)])
    assert compute_r8(core, report, 1, "prime_customer", reg).headroom == 2_200_000


def test_r8_total_cap_counts_gold_not_mortgage(core, facility, reg):
    report = ECIBReport(facilities=[facility("gold_loan", 6_500_000), facility("mortgage", 9_000_000)])
    assert compute_r8(core, report, 1, "standard", reg).headroom == 500_000


def test_card_exposure_uses_limit(core, facility, reg):
    report = ECIBReport(facilities=[facility("credit_card", 10_000, limit=300_000)])
    assert compute_r8(core, report, 1, "standard", reg).existing_clean == 300_000


def test_nbp_facility_is_not_double_counted(core, facility, reg):
    core.loans = [NBPLoan(facility_type="personal_loan", outstanding=300_000, limit=500_000, monthly_installment=12_000)]
    report = ECIBReport(facilities=[
        facility("personal_loan", 310_000, institution="NATIONAL BANK OF PAKISTAN", monthly_installment=11_000),
        facility("personal_loan", 100_000, monthly_installment=6_000)])
    inst = existing_installments(core, report, reg)
    assert (inst.nbp, inst.other) == (12_000, 6_000)
    assert compute_r8(core, report, 1, "standard", reg).existing_clean == 400_000


def test_institution_matching(reg):
    aliases = reg["own_institution_aliases"]
    assert is_own_institution("National  Bank of\nPakistan Ltd.", aliases)
    assert not is_own_institution("Habib Bank Limited", aliases)


def test_card_minimum_and_missing_installment(core, facility, reg):
    report = ECIBReport(facilities=[facility("credit_card", 100_000, monthly_installment=None)])
    assert existing_installments(core, report, reg) == Installments(0, 5_000, False)
    report = ECIBReport(facilities=[facility("auto_finance", 200_000, monthly_installment=None)])
    assert existing_installments(core, report, reg) == Installments(0, 10_000, True)


def test_closed_facilities_ignored(core, facility, reg):
    report = ECIBReport(facilities=[facility(status="closed")])
    assert existing_installments(core, report, reg).total == 0


def test_dbr_max_lands_exactly_on_cap():
    amount = dbr_max_amount(100_000, 15_000, 48, 25.5, 40)
    assert emi(amount, 25.5, 48) == pytest.approx(25_000)
    assert compute_dbr(100_000, Installments(15_000, 0, False), amount, 48, 25.5, 40).resulting_pct == 40
    assert dbr_max_amount(100_000, 45_000, 48, 25.5, 40) == 0
