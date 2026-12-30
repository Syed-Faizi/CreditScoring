"""Make synthetic applicant documents that look like phone scans.

python tools/gen_documents.py --extra 8 --out data/samples

Writes the demo scenarios plus --extra random applicants. Each folder holds the
documents and truth.json, so tools/eval_documents.py can measure accuracy.
Every page is marked SPECIMEN and does not copy any real card or letterhead.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.schemas.ecib import ECIBReport, Facility  # noqa: E402
from tools.gen_applicants import FIRST, LAST  # noqa: E402
from tools.gen_ecib_pdfs import render  # noqa: E402

EMPLOYERS = {"federal": ("Ministry of Planning", "Federal Government"),
             "provincial": ("School Education Department", "Provincial Government"),
             "autonomous": ("National Highway Authority", "Autonomous Body"),
             "semi_govt": ("Regional Water Company", "Semi-Government Organisation")}
RESIDENCE = {"owned": "Owned", "family": "Living with family", "govt_provided": "Government provided", "rented": "Rented"}


def font(size: int, bold: bool = False) -> ImageFont.ImageFont:
    for name in (("arialbd.ttf", "DejaVuSans-Bold.ttf") if bold else ("arial.ttf", "DejaVuSans.ttf")):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def page(title: str, rows: list[tuple[str, str]], size: tuple[int, int], intro: str = "", footer: str = "") -> Image.Image:
    img = Image.new("RGB", size, "white")
    d = ImageDraw.Draw(img)
    d.text((60, 30), "SPECIMEN - SYNTHETIC DATA, NOT A REAL DOCUMENT", font=font(22), fill="#777777")
    d.text((60, 75), title, font=font(40, bold=True), fill="black")
    y = 150
    for line in filter(None, intro.split("\n")):
        d.text((60, y), line, font=font(28), fill="black")
        y += 42
    y += 15 if intro else 0
    for label, value in rows:
        d.text((60, y), label, font=font(28), fill="#333333")
        d.text((size[0] // 2 - 40, y), value, font=font(30, bold=True), fill="black")
        y += 56
    d.text((60, y + 20), footer, font=font(24), fill="black")
    return img


def scan(img: Image.Image, rng: np.random.Generator, wear: float) -> Image.Image:
    """Tilt, blur, uneven light and sensor noise. wear 0 = clean, 1 = poor photo."""
    img = img.rotate(float(rng.uniform(-1.2, 1.2)) * wear, resample=Image.Resampling.BICUBIC, fillcolor="#eeeeee")
    img = img.filter(ImageFilter.GaussianBlur(0.9 * wear))
    a = np.asarray(img, dtype=float)
    light = np.linspace(1 - .18 * wear, 1, a.shape[1])[None, :, None]
    return Image.fromarray(np.clip(a * light + rng.normal(0, 11 * wear, a.shape), 0, 255).astype("uint8"))


def write_set(folder: Path, p: dict[str, Any], facilities: list[Facility], rng: np.random.Generator,
              wear: float, slip_cnic: str | None = None) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    today = date.today()
    month = (today.replace(day=1) - timedelta(days=1)).replace(day=1)
    organisation, category = EMPLOYERS[p["employer_type"]]
    gross = round(p["net_monthly_income"] * 1.14)

    def dmy(iso: str, style: str = "%d.%m.%Y") -> str:
        return date.fromisoformat(iso).strftime(style)
    pages = {
        "cnic": page("IDENTITY CARD", [
            ("Name", p["name"]), ("Father Name", p["father_name"]), ("Identity Number", p["cnic"]),
            ("Date of Birth", dmy(p["date_of_birth"])), ("Date of Issue", f"01.02.{today.year - 2}"),
            ("Date of Expiry", dmy(p["cnic_expiry"]))], (1100, 640)),
        "salary_slip": page("SALARY SLIP", [
            ("Employee Name", p["name"]), ("CNIC", slip_cnic or p["cnic"]), ("Department", organisation),
            ("Pay Scale", f"BPS-{p['designation_grade']}"), ("Month", month.strftime("%B %Y")),
            ("Basic Pay", f"Rs. {round(gross * .62):,}"), ("Allowances", f"Rs. {gross - round(gross * .62):,}"),
            ("Gross Pay", f"Rs. {gross:,}"), ("Income Tax and GP Fund", f"Rs. {gross - p['net_monthly_income']:,}"),
            ("Net Pay", f"Rs. {p['net_monthly_income']:,}")], (1200, 900)),
        "employment_certificate": page("EMPLOYMENT CERTIFICATE", [
            ("Name", p["name"]), ("CNIC", p["cnic"]), ("Organisation", organisation), ("Category", category),
            ("Date of Joining", dmy(p["job_start_date"], "%d %B %Y")),
            ("Nature of Appointment", {"permanent": "Regular / Permanent", "contractual": "Contract"}[p["employment_type"]]),
            ("Present Grade", f"BPS-{p['designation_grade']}")], (1200, 900),
            intro="To whom it may concern\nThis is to certify that the following person is employed with us:",
            footer="Issued on request of the employee. Head of Administration"),
        "application_form": page("PERSONAL LOAN APPLICATION FORM", [
            ("Applicant Name", p["name"]), ("CNIC", p["cnic"]), ("Product", "Advance Salary"),
            ("Loan Amount Required", f"PKR {p['requested_amount']:,}"),
            ("Repayment Period", f"{p['requested_tenure_months']} months"), ("Number of Dependents", str(p["dependents"])),
            ("Residence", RESIDENCE[p["residence_status"]])], (1200, 850), footer="Signature: (signed)")}
    for name, img in pages.items():
        scan(img, rng, wear).save(folder / f"{name}.jpg", quality=82)
    report = ECIBReport(name=p["name"], cnic=p["cnic"], report_date=today - timedelta(days=7), facilities=facilities,
                        no_hit=not facilities, writeoffs=0, rescheduled=0, enquiries_6m=1)
    render(report, "A", folder / "ecib.pdf")
    (folder / "truth.json").write_text(json.dumps(
        {"application": {k: v for k, v in p.items() if k != "father_name"}, "ecib": report.model_dump(mode="json")},
        indent=2), encoding="utf-8")


def person(rng: np.random.Generator, serial: int, **fixed: Any) -> dict[str, Any]:
    age = float(rng.uniform(28, 50))
    born = date.today() - timedelta(days=round(age * 365.25))
    joined = born + timedelta(days=round(float(rng.uniform(21, age - 2)) * 365.25))
    return {"name": f"{rng.choice(FIRST)} {rng.choice(LAST)}", "father_name": f"{rng.choice(FIRST[:8])} {rng.choice(LAST)}",
            "cnic": f"00000-{serial:07d}-{serial % 10}", "date_of_birth": born.isoformat(), "job_start_date": joined.isoformat(),
            "cnic_expiry": date(date.today().year + int(rng.integers(5, 9)), int(rng.integers(1, 13)), 15).isoformat(),
            "employer_type": str(rng.choice(list(EMPLOYERS))), "employment_type": str(rng.choice(["permanent", "contractual"], p=[.8, .2])),
            "designation_grade": int(rng.integers(5, 20)), "net_monthly_income": int(rng.integers(450, 3000)) * 100,
            "dependents": int(rng.integers(0, 7)), "residence_status": str(rng.choice(list(RESIDENCE))),
            "requested_amount": int(rng.integers(4, 40)) * 50_000, "requested_tenure_months": int(rng.choice([12, 24, 36, 48])), **fixed}


def loan(bank: str, kind: str, limit: float, outstanding: float, installment: float) -> Facility:
    return Facility(institution=bank, facility_type=kind, limit=limit, outstanding=outstanding,
                    monthly_installment=installment, status="active", dpd_12m=[0] * 12)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=Path("data/samples"))
    ap.add_argument("--extra", type=int, default=8)
    ap.add_argument("--seed", type=int, default=42)
    a = ap.parse_args()
    rng = np.random.default_rng(a.seed)

    def years_ago(y: float) -> str:
        return (date.today() - timedelta(days=round(y * 365.25))).isoformat()
    common = {"employer_type": "federal", "employment_type": "permanent", "dependents": 2, "residence_status": "owned",
              "requested_tenure_months": 48}
    clean = dict(common, name="Ayesha Khan", date_of_birth=years_ago(41), job_start_date=years_ago(14), designation_grade=17,
                 net_monthly_income=180_000, requested_amount=1_000_000)
    card = [loan("Habib Bank Limited", "credit_card", 200_000, 40_000, 2_000)]
    scenarios = {
        "clean": ("Clean approval", person(rng, 1, **clean), card, None),
        "dbr": ("DBR counter-offer", person(rng, 2, **common, name="Bilal Hussain", date_of_birth=years_ago(38), job_start_date=years_ago(11),
                designation_grade=14, net_monthly_income=110_000, requested_amount=1_500_000),
                [loan("Meezan Bank Limited", "auto_finance", 900_000, 350_000, 14_000)], None),
        "r8": ("R-8 breach", person(rng, 3, **common, name="Kamran Malik", date_of_birth=years_ago(45), job_start_date=years_ago(18),
               designation_grade=20, net_monthly_income=380_000, requested_amount=1_000_000),
               [loan("MCB Bank Limited", "personal_loan", 3_000_000, 2_980_000, 70_000)], None),
        "mismatch": ("Mismatched documents", person(rng, 4, **clean), card, "00000-0000009-9")}
    for key, (_, p, facilities, slip_cnic) in scenarios.items():
        write_set(a.out / key, p, facilities, rng, wear=.5, slip_cnic=slip_cnic)
    for i in range(a.extra):
        p = person(rng, 100 + i)
        out = int(rng.integers(5, 60)) * 10_000
        facilities = [loan("Allied Bank Limited", "personal_loan", out * 2, out, out // 20)] if rng.random() < .7 else []
        write_set(a.out / f"random_{i:02d}", p, facilities, rng, wear=float(rng.uniform(.3, 1)))
    (a.out / "index.json").write_text(json.dumps([
        {"key": k, "title": v[0], "files": {d: f"{d}.jpg" for d in ("cnic", "salary_slip", "employment_certificate", "application_form")}
         | {"ecib": "ecib.pdf"}} for k, v in scenarios.items()], indent=2), encoding="utf-8")
    print(f"wrote {len(scenarios)} scenarios and {a.extra} random applicants to {a.out}")


if __name__ == "__main__":
    main()
