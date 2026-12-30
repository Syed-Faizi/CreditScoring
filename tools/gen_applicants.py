"""Generate synthetic govt-salaried applicants with a learnable default signal.

python tools/gen_applicants.py --n 60000 --default-rate 0.025 \
    --out data/applicants.parquet --seed 42
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.features.builder import BUREAU_FEATURES, FEATURE_ORDER  # noqa: E402

FIRST = ["Ahmed", "Ali", "Bilal", "Hassan", "Imran", "Kamran", "Omar", "Usman",
         "Ayesha", "Fatima", "Hina", "Maryam", "Nadia", "Sana", "Zainab", "Rabia"]
LAST = ["Khan", "Malik", "Hussain", "Qureshi", "Butt", "Siddiqui", "Baloch",
        "Memon", "Chaudhry", "Awan", "Shah", "Abbasi"]
MAJOR = ["ecib_max_dpd_12m", "bounced_cheques_12m", "existing_dbr", "job_length_years",
         "account_vintage_years", "employment_type", "salary_variance_pct", "age"]
MONTHS = 36
OOT_MONTHS = 9


def generate(n: int, default_rate: float, seed: int) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    d: dict[str, np.ndarray] = {}

    d["age"] = np.clip(rng.normal(41, 9, n), 21, 59).round(1)
    d["requested_tenure_months"] = rng.choice([12, 24, 36, 48], n, p=[.12, .22, .26, .40])
    d["age_at_maturity"] = (d["age"] + d["requested_tenure_months"] / 12).round(1)
    # Service starts between 20 and the current age, skewed to early careers.
    d["job_length_years"] = ((d["age"] - 20) * rng.beta(2.0, 1.4, n)).clip(0.2).round(1)
    d["employer_type"] = rng.choice(
        ["federal", "provincial", "autonomous", "semi_govt"], n, p=[.28, .42, .17, .13])
    contractual = rng.random(n) < np.where(d["job_length_years"] < 4, 0.30, 0.07)
    d["employment_type"] = np.where(contractual, "contractual", "permanent")
    d["designation_grade"] = np.clip(
        rng.normal(9 + 0.22 * d["job_length_years"], 4.0), 1, 20).round().astype(int)
    income = 35_000 * np.exp(0.092 * (d["designation_grade"] - 1) + rng.normal(0, .18, n))
    d["net_monthly_income"] = np.clip(income, 35_000, 400_000).round(-2)
    d["dependents"] = np.clip(rng.poisson(3.2, n), 0, 10)
    d["residence_status"] = rng.choice(
        ["owned", "family", "govt_provided", "rented"], n, p=[.36, .30, .14, .20])
    d["account_vintage_years"] = (d["job_length_years"] * rng.beta(3, 1.3, n)).clip(.1).round(1)

    # One hidden discipline trait ties the behavioural features together.
    stress = rng.normal(0, 1, n)
    d["salary_credits_12m"] = np.clip(
        12 - rng.poisson(0.25 + 0.5 * contractual, n), 0, 12)
    d["salary_variance_pct"] = np.clip(
        rng.gamma(2.0, 2.2, n) * np.where(contractual, 1.7, 1.0) * np.exp(.15 * stress),
        0, 60).round(1)
    d["avg_balance_6m"] = (d["net_monthly_income"]
                           * np.exp(rng.normal(-.9, .7, n) - .25 * stress)).round(-2)
    d["bounced_cheques_12m"] = np.clip(rng.poisson(.22 * np.exp(.8 * stress)), 0, 10)
    d["min_balance_breaches_12m"] = np.clip(rng.poisson(.5 * np.exp(.6 * stress)), 0, 12)
    dbr = np.clip(rng.beta(1.3, 4.5, n) * 62 + 3 * stress, 0, 65)
    dbr = np.where(rng.random(n) < .30, 0, dbr)
    d["existing_installments"] = (dbr / 100 * d["net_monthly_income"]).round(-2)
    d["existing_dbr"] = (100 * d["existing_installments"] / d["net_monthly_income"]).round(1)

    # Bureau block
    no_hit = rng.random(n) < 0.35
    d["no_hit"] = no_hit.astype(int)
    fac = np.clip(rng.poisson(1.1, n) + (d["existing_installments"] > 0), 0, 7)
    outstanding = np.where(
        fac > 0, d["existing_installments"] * rng.uniform(8, 26, n) + 5_000 * fac, 0)
    d["ecib_active_facilities"] = fac
    d["ecib_total_outstanding"] = outstanding.round(-2)
    d["ecib_clean_exposure"] = (outstanding * rng.choice([1., .6, .2], n, p=[.6, .25, .15])).round(-2)
    has_dpd = (rng.random(n) < 1 / (1 + np.exp(2.1 - 0.85 * stress))) & (fac > 0)
    d["ecib_max_dpd_12m"] = np.where(has_dpd, np.clip(rng.exponential(28, n) + 1, 1, 180), 0).round()
    m = d["ecib_max_dpd_12m"]
    d["ecib_dpd30_count"] = np.where(m >= 30, 1 + rng.poisson(.8, n), 0)
    d["ecib_dpd60_count"] = np.where(m >= 60, 1 + rng.poisson(.4, n), 0)
    d["ecib_dpd90_count"] = np.where(m >= 90, 1 + rng.poisson(.2, n), 0)
    d["ecib_writeoffs"] = (rng.random(n) < np.where(m >= 90, .15, .004)).astype(int)
    d["ecib_enquiries_6m"] = np.clip(rng.poisson(.8 * np.exp(.3 * stress)), 0, 12)

    d["requested_amount"] = (np.clip(
        d["net_monthly_income"] * rng.uniform(3, 20, n), 50_000, 3_000_000) / 50_000).round() * 50_000

    # Latent logit. The bureau only shows delinquency when there is a file; a
    # no-hit applicant carries a small average penalty for the unknown.
    visible_dpd = np.where(no_hit, 0, m)
    age = d["age"]
    logit = (
        1.55 * np.minimum(visible_dpd, 120) / 30
        + 0.95 * np.minimum(d["bounced_cheques_12m"], 5)
        + 0.055 * d["existing_dbr"]
        - 0.55 * np.log1p(d["job_length_years"])
        - 0.35 * np.log1p(d["account_vintage_years"])
        + 0.70 * contractual
        + 0.045 * d["salary_variance_pct"]
        + 0.0032 * (age - 42) ** 2
        + 0.25 * no_hit
        + rng.normal(0, 0.55, n)
    )
    lo, hi = -30.0, 30.0
    for _ in range(80):  # calibrate the intercept to the requested default rate
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if (1 / (1 + np.exp(-(logit + mid)))).mean() < default_rate else (lo, mid)
    d["default_flag"] = (rng.random(n) < 1 / (1 + np.exp(-(logit + lo)))).astype(int)

    # Imperfect historical policy: declines most, not all, of the worst cases.
    knockout = ((visible_dpd > 60) | ((d["ecib_writeoffs"] > 0) & ~no_hit)
                | (d["existing_dbr"] > 40) | (d["bounced_cheques_12m"] >= 4)
                | (d["age_at_maturity"] > 59.5) | (d["job_length_years"] < 1))
    d["approved"] = (~(knockout & (rng.random(n) < .92))).astype(int)

    end = pd.Timestamp("2025-12-01")  # every loan has a full 12-month outcome window
    month = rng.integers(0, MONTHS, n)
    df = pd.DataFrame(d)
    df["disbursement_date"] = [end - pd.DateOffset(months=int(MONTHS - 1 - k)) for k in month]
    df["disbursement_date"] += pd.to_timedelta(rng.integers(0, 28, n), unit="D")
    df[BUREAU_FEATURES] = df[BUREAU_FEATURES].astype(float)
    df.loc[no_hit, BUREAU_FEATURES] = np.nan

    # context_pool / test share a period; oot is the latest OOT_MONTHS of loans.
    oot = month >= MONTHS - OOT_MONTHS
    df["split"] = np.where(oot, "oot", np.where(rng.random(n) < .7, "context_pool", "test"))

    df.insert(0, "applicant_id", [f"SYN{i:07d}" for i in range(n)])
    df.insert(1, "name", [f"{a} {b}" for a, b in zip(rng.choice(FIRST, n), rng.choice(LAST, n))])
    # Prefix 00000 is not a real CNIC district, so no CNIC can match a person.
    df.insert(2, "cnic", [f"00000-{i:07d}-{i % 10}" for i in range(n)])
    return df


def bad_rate_table(df: pd.DataFrame, feature: str) -> pd.DataFrame:
    s = df[feature]
    if s.dtype == object or not pd.api.types.is_numeric_dtype(s):
        key = s
    elif s.nunique() <= 12:
        key = s.clip(upper=4)  # small counts: 4 means 4 or more
    else:
        key = pd.qcut(s, 10, duplicates="drop")
        if key.cat.categories.size < 5:  # mostly zeros: bin the non-zero part
            key = pd.cut(s, [-1, 0, 15, 30, 60, 90, np.inf])
    g = df.groupby(key, observed=True, dropna=False)["default_flag"]
    return pd.DataFrame({"n": g.size(), "bad_rate_%": (100 * g.mean()).round(2)})


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--n", type=int, default=60_000)
    p.add_argument("--default-rate", type=float, default=0.025)
    p.add_argument("--out", type=Path, default=Path("data/applicants.parquet"))
    p.add_argument("--context-out", type=Path, default=Path("data/context.parquet"))
    p.add_argument("--seed", type=int, default=42)
    a = p.parse_args()

    df = generate(a.n, a.default_rate, a.seed)
    assert not set(FEATURE_ORDER) - set(df.columns)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(a.out, index=False)

    ok = df["approved"] == 1
    # A bank only observes outcomes for loans it granted.
    context = df[ok & (df["split"] == "context_pool")]
    a.context_out.parent.mkdir(parents=True, exist_ok=True)
    context.to_parquet(a.context_out, index=False)
    print(f"context pool: {len(context):,} approved loans -> {a.context_out}")
    print(f"rows={len(df):,}  default_rate={df.default_flag.mean():.4f}  "
          f"approved={ok.mean():.3f}  bad_rate_approved={df[ok].default_flag.mean():.4f}  "
          f"bad_rate_declined={df[~ok].default_flag.mean():.4f}  no_hit={df.no_hit.mean():.3f}")
    for f in MAJOR:
        print(f"\n--- {f}\n{bad_rate_table(df, f).to_string()}")


if __name__ == "__main__":
    main()
