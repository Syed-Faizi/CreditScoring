"""Render eCIB-style PDFs (3 layouts) with a ground-truth JSON beside each.

python tools/gen_ecib_pdfs.py --n 30 --out data/ecib
"""
from __future__ import annotations

import argparse
import sys
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.schemas.ecib import ECIBReport, Facility  # noqa: E402

BANKS = ["Habib Bank Limited", "United Bank Limited", "MCB Bank Limited", "Meezan Bank Limited",
         "Allied Bank Limited", "Bank Alfalah Limited", "National Bank of Pakistan"]
CLEAN, SECURED = ["personal_loan", "credit_card"], ["auto_finance", "mortgage", "gold_loan"]
LABEL = {"personal_loan": "Personal Loan", "credit_card": "Credit Card", "auto_finance": "Auto Finance",
         "mortgage": "House Mortgage", "gold_loan": "Gold Loan", "lien_backed": "Lien Backed"}
STY = getSampleStyleSheet()
SMALL = STY["BodyText"].clone("small", fontSize=8, leading=9)
LAYOUTS = ("A", "B", "C")


def build_report(row: pd.Series, rng: np.random.Generator, layout: str) -> ECIBReport:
    base = dict(name=row["name"], cnic=row["cnic"],
                report_date=date.today() - timedelta(days=int(rng.integers(1, 40))))
    if row["no_hit"]:
        return ECIBReport(**base, no_hit=True, writeoffs=0, rescheduled=0,
                          enquiries_6m=None if layout == "C" else 0)  # C prints no enquiries
    count = max(1, int(row["ecib_active_facilities"]))
    clean_share = row["ecib_clean_exposure"] / max(row["ecib_total_outstanding"], 1)
    weights = rng.dirichlet(np.ones(count) * 4)
    total = max(row["ecib_total_outstanding"], 20_000)
    worst, repeats = int(row["ecib_max_dpd_12m"]), int(row["ecib_dpd30_count"])
    facilities = []
    for i in range(count):
        kind = str(rng.choice(CLEAN if (i + .5) / count <= clean_share else SECURED))
        out = float(round(total * weights[i], -2))
        grid = [0] * 12
        if i == 0 and worst:
            peak = int(rng.integers(3, 12))
            grid[peak] = worst
            for k in range(1, min(repeats, peak + 1)):
                grid[peak - k] = max(30, worst - 30 * k)
        facilities.append(Facility(
            institution=str(rng.choice(BANKS)), facility_type=kind, outstanding=out,
            limit=float(np.ceil(out * rng.uniform(1.1, 2.2) / 1000) * 1000),
            # Layout C has no installment column.
            monthly_installment=None if layout == "C" else float(round(out * rng.uniform(.04, .07), -2)),
            status="default" if grid[-1] >= 90 else "active", dpd_12m=grid))
    return ECIBReport(
        **base, facilities=facilities, writeoffs=int(row["ecib_writeoffs"]),
        rescheduled=int(rng.random() < .08),
        # Layout C omits the enquiries section.
        enquiries_6m=None if layout == "C" else int(row["ecib_enquiries_6m"]))


def money(x: float | None, layout: str) -> str:
    if x is None:
        return "-"
    return {"A": f"{x:,.0f}", "B": f"Rs. {x:,.0f}/-", "C": f"PKR  {x:,.0f}"}[layout]


def grid_table(data: list[list], widths: list[float] | None = None) -> Table:
    t = Table(data, colWidths=widths, hAlign="LEFT")
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), .4, colors.grey), ("FONTSIZE", (0, 0), (-1, -1), 8),
                           ("BACKGROUND", (0, 0), (-1, 0), colors.whitesmoke), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    return t


def render(r: ECIBReport, layout: str, path: Path) -> None:
    def h(t: str) -> Paragraph:
        return Paragraph(t, STY["Heading3"])

    def p(t: str) -> Paragraph:
        return Paragraph(t, STY["BodyText"])

    months = [(pd.Timestamp(r.report_date) - pd.DateOffset(months=11 - i)).strftime("%b%y") for i in range(12)]
    f = r.facilities
    el: list = [Paragraph("SYNTHETIC SAMPLE - NOT A REAL CREDIT REPORT", SMALL)]
    if layout == "A":
        el += [Paragraph("CREDIT INFORMATION REPORT (CONSUMER)", STY["Title"]), p(f"Name: {r.name}"),
               p(f"CNIC: {r.cnic}"), p(f"Report Date: {r.report_date:%d-%b-%Y}"), h("OUTSTANDING FACILITIES")]
        if f:
            el += [grid_table([["Institution", "Type", "Limit", "Outstanding", "Installment", "Status"]] +
                              [[x.institution, LABEL[x.facility_type.value], money(x.limit, "A"), money(x.outstanding, "A"),
                                money(x.monthly_installment, "A"), x.status.value.upper()] for x in f]),
                   h("PAYMENT HISTORY - DAYS PAST DUE, LAST 12 MONTHS"),
                   grid_table([["#"] + months] + [[str(i + 1)] + [str(d) for d in x.dpd_12m] for i, x in enumerate(f)])]
        el += [h("ADVERSE INFORMATION"), p(f"WRITE-OFFS: {r.writeoffs}"), p(f"RESCHEDULED: {r.rescheduled}"),
               p(f"ENQUIRIES (last 6 months): {r.enquiries_6m}")]
    elif layout == "B":
        el += [Paragraph("eCIB - Individual Borrower Report", STY["Title"]),
               p(f"Borrower: {r.name} &nbsp;&nbsp;&nbsp; NIC No. {r.cnic} &nbsp;&nbsp;&nbsp; Dated {r.report_date:%d/%m/%Y}"),
               p(f"Write-offs: {r.writeoffs or 'NIL'} | Rescheduled/Restructured: {r.rescheduled or 'NIL'} | "
                 f"Enquiries in 6 months: {r.enquiries_6m or 'NIL'}"), h("OUTSTANDING FACILITIES")]
        for i, x in enumerate(f, 1):
            el += [p(f"<b>Facility {i}: {x.institution}</b> ({LABEL[x.facility_type.value]}) - {x.status.value.title()}"),
                   p(f"Sanctioned limit {money(x.limit, 'B')}; balance outstanding {money(x.outstanding, 'B')}; "
                     f"monthly installment {money(x.monthly_installment, 'B')}"),
                   p("12-month DPD (oldest to latest): " + " / ".join(f"{d:03d}" for d in x.dpd_12m)), Spacer(1, 5)]
    else:
        el += [Paragraph("CONSUMER &nbsp; CREDIT &nbsp; BUREAU &nbsp; EXTRACT", STY["Title"]),
               p(f"NAME &nbsp;&nbsp;&nbsp;&nbsp;&nbsp; {r.name.upper()}"), p(f"C.N.I.C &nbsp;&nbsp;&nbsp; {r.cnic}"),
               p(f"REPORT &nbsp; DATE &nbsp;&nbsp; {r.report_date:%B %d, %Y}"), Spacer(1, 14), h("OUTSTANDING &nbsp; FACILITIES")]
        if f:  # narrow columns force wrapped rows
            el += [grid_table([["Institution", "Type", "Limit", "Outstanding", "Status"]] +
                              [[Paragraph(x.institution, SMALL), Paragraph(LABEL[x.facility_type.value], SMALL),
                                Paragraph(money(x.limit, "C"), SMALL), Paragraph(money(x.outstanding, "C"), SMALL),
                                x.status.value.capitalize()] for x in f], [62, 48, 80, 80, 60]), Spacer(1, 16)]
            for i, x in enumerate(f, 1):
                el += [p(f"DPD row {i} &nbsp;&nbsp; {'&nbsp;&nbsp; '.join(map(str, x.dpd_12m))}")]
        el += [Spacer(1, 10), p(f"WRITE-OFFS &nbsp;&nbsp;&nbsp; {r.writeoffs or 'none'}"),
               p(f"RESCHEDULED &nbsp;&nbsp; {r.rescheduled or 'none'}")]
    if r.no_hit:
        el += [p("NO CREDIT HISTORY FOUND FOR THIS CNIC.")]
    SimpleDocTemplate(str(path), pagesize=A4, title="Synthetic eCIB sample", topMargin=36).build(el)


def main() -> None:
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("--applicants", type=Path, default=Path("data/applicants.parquet"))
    a.add_argument("--n", type=int, default=30)
    a.add_argument("--out", type=Path, default=Path("data/ecib"))
    a.add_argument("--seed", type=int, default=42)
    args = a.parse_args()
    rng = np.random.default_rng(args.seed)
    df = pd.read_parquet(args.applicants)
    late = df[df["ecib_max_dpd_12m"] > 0]
    clean = df[(df["no_hit"] == 0) & (df["ecib_max_dpd_12m"] == 0) & (df["ecib_active_facilities"] > 0)]
    n_hit = max(1, args.n // 10)
    n_late = args.n // 3
    rows = pd.concat([df[df["no_hit"] == 1].sample(n_hit, random_state=args.seed),
                      late.sample(n_late, random_state=args.seed),
                      clean.sample(max(0, args.n - n_hit - n_late), random_state=args.seed)])
    args.out.mkdir(parents=True, exist_ok=True)
    for i, (_, row) in enumerate(rows.iterrows()):
        layout = LAYOUTS[i % 3]
        report = build_report(row, rng, layout)
        if layout == "C":
            report.name = report.name.upper()
        stem = args.out / f"{row['applicant_id']}_{layout}"
        render(report, layout, stem.with_suffix(".pdf"))
        stem.with_suffix(".json").write_text(report.model_dump_json(indent=2), encoding="utf-8")
    print(f"wrote {len(rows)} PDFs with ground truth to {args.out}")


if __name__ == "__main__":
    main()
