markdown
# Credit Scoring Decision Engine — POC (NBP personal loan, Pakistan)

Build a production-shaped POC. Real runnable code, Python 3.11+, FastAPI,
pydantic v2, type hints, Docker. I'm an AI/ML engineer — no pseudocode.

## CORE RULE
Decision logic is DETERMINISTIC. AI is used ONLY for:
 1. eCIB PDF → structured JSON (local LLM)
 2. PD prediction (scoring)
 3. Credit memo text (local LLM, advisory only)

Policy rules, DBR and regulatory caps encode State Bank of Pakistan
regulations — they must be config-driven and auditable. NO ML there.

## NO TRAINING IN THIS POC
 - TabPFN is pre-trained; `fit()` only loads context into memory.
 - The scorecard is an EXPERT scorecard — points hand-written in YAML,
   not derived from data (standard practice for a new product).
Do not create any training script. Note statistical scorecard development
(WOE/IV/logistic) as Phase 2 in the README only.

## NO DATA GENERATION INSIDE THE SERVICE
All synthetic data generators are standalone scripts in `tools/`.

---

## PIPELINE

APPLICATION
├─ DATA COLLECTION app form | NADRA (mock) | eCIB PDF→AI | core banking (mock)
├─ VERIFICATION income cross-check + extraction confidence → HUMAN_REVIEW
├─ POLICY RULES config-driven; FAIL → DECLINE (no score produced)
├─ SCORECARD AI — champion + shadow, only champion decides
├─ LIMIT/DBR/R-8 config-driven caps → max eligible amount
└─ DECISION amount + reason codes + audit log + credit memo (AI)


## STRUCTURE

app/
  main.py config.py
  schemas/ application.py ecib.py core_banking.py decision.py
  services/ nadra_mock.py core_banking_mock.py llm_client.py
               ecib_extractor.py credit_memo.py
  engine/ verification.py policy_rules.py regulatory_caps.py
               limit_calc.py decision.py
  scoring/ base.py tabpfn_engine.py scorecard_engine.py registry.py
  features/ builder.py # single source of FEATURE_ORDER
  audit/ logger.py
config/ policy_rules.yaml regulatory.yaml scorecard.yaml
               score_bands.yaml settings.yaml
tools/ gen_applicants.py gen_ecib_pdfs.py evaluate.py
ui/ single-page demo (vanilla JS + Tailwind CDN, no build step)
n8n/workflow.json tests/ docker-compose.yml Dockerfile README.md


---

## 1. `tools/gen_applicants.py`

Synthetic Pakistani govt-salaried applicants.
**Must contain real learnable signal, not noise** — else Gini ≈ 0.5 and the
whole demo is worthless.

Features: age, age_at_maturity, job_length_years, employer_type
(federal/provincial/autonomous/semi_govt), employment_type
(permanent/contractual), designation_grade (BPS 1-20), net_monthly_income
(35k-400k, correlated with grade), dependents, residence_status,
account_vintage_years, salary_credits_12m, salary_variance_pct,
avg_balance_6m, bounced_cheques_12m, min_balance_breaches_12m,
existing_installments, existing_dbr, ecib_active_facilities,
ecib_total_outstanding, ecib_clean_exposure, ecib_max_dpd_12m,
ecib_dpd30/60/90_count, ecib_writeoffs, ecib_enquiries_6m,
no_hit (~35% — Pakistan reality), requested_amount, requested_tenure_months.

Target `default_flag` = 90+ DPD within 12 months. Build via a latent logit
with these effects (strongest first): max_dpd_12m↑, bounced_cheques↑,
existing_dbr↑, job_length↓, account_vintage↓, contractual↑,
salary_variance↑, age mild U-shape. Add noise, sigmoid, sample the label.
Calibrate intercept to ~2.5% default rate (salary-assignment lending).

Also emit `approved` flag (simulate a historical policy declining the
worst) and `disbursement_date` spread over 36 months (out-of-time splits).

python tools/gen_applicants.py --n 60000 --default-rate 0.025
--out data/applicants.parquet --seed 42

Print row count, default rate, and **bad rate by decile of each major
feature** to prove signal exists.

## 2. `tools/gen_ecib_pdfs.py`
reportlab PDFs of eCIB Credit Information Reports from applicant rows:
header (name, CNIC, report date), OUTSTANDING FACILITIES table
(institution, type, limit, outstanding, status), 12-month DPD grid per
facility, WRITE-OFFS / RESCHEDULED / ENQUIRIES lines.
Make **3 layout variants** plus realistic messiness (wrapped rows, extra
whitespace, a missing optional section). Write a ground-truth JSON beside
each PDF so extraction accuracy is measurable.

---

## 3. FEATURE BUILDER
`app/features/builder.py` exposes one ordered `FEATURE_ORDER: list[str]`.
Everything imports it. Column-order mismatch silently produces wrong
predictions — add a test asserting order and length are stable.

## 4. SCORING — pluggable

`base.py`: `ScoringEngine` ABC with `load()` and `score(features) ->
ScoreResult`. ScoreResult: score, pd, band, reason_codes, engine_name,
engine_version, feature_contributions, approximate: bool.

`tabpfn_engine.py` — `pip install tabpfn`.
 - `load()`: read context parquet → X/y via FEATURE_ORDER →
   `TabPFNClassifier().fit(X_ctx, y_ctx)`. Context stays in memory.
 - If context exceeds TabPFN's row limit, stratified-subsample and log it.
 - Reason codes: cheap SHAP-style approximation, flagged `approximate=True`.
 - Out-of-range guard: feature outside context min/max → `OUT_OF_RANGE`
   flag → human review.

`scorecard_engine.py` — reads `config/scorecard.yaml` (EXPERT, not trained):
```yaml
scorecard_id: personal_loan_expert_v1
type: expert
base_points: 480
factor: 28.85      # PDO 20
offset: 487.1      # base 600 @ 50:1 odds
variables:
  ecib_max_dpd_12m:
    - {eq: 0,            points: 45,  reason: CLEAN_HISTORY}
    - {min: 1, max: 30,  points: 5,   reason: MINOR_DELINQ}
    - {min: 31, max: 60, points: -30, reason: DPD_30_60}
    - {min: 61, max: null, points: -70, reason: DPD_60_PLUS}
  job_length_years:
    - {min: 1, max: 2,   points: -10, reason: SHORT_TENURE}
    - {min: 2, max: 5,   points: 8}
    - {min: 5, max: 10,  points: 25}
    - {min: 10, max: null, points: 35}
```
Generate a complete starter YAML for all features, with the same
directional logic as the data generator. Score = bin lookup + sum, then
`odds = exp((score-offset)/factor)`, `pd = 1/(1+odds)`.
Reason codes are EXACT point impacts.

`registry.py` — from `settings.yaml`:
```yaml
scoring:
  champion: tabpfn
  shadows: [scorecard]
```
All engines run; only champion feeds the decision. Shadows go to the audit
log and to `shadow_scores` in the response so the UI can compare.

## 5. REGULATORY — `config/regulatory.yaml`, no hardcoded numbers
```yaml
dbr: {max_pct: 40, credit_card_min_payment_pct: 5}
r8_clean_limits:
  standard: 3000000           # card + personal loans, ALL banks/DFIs
  prime_customer: 5000000
  clean_plus_secured: 7000000
  secured_types_excluded: [auto_finance, mortgage, gold_loan, lien_backed]
products:
  advance_salary:
    max_amount: 3000000
    max_tenure_months: 48
    rate_pct: 25.5
    max_age_at_maturity_years: 59.5
    min_job_length_years: 1
    requires_nbp_salary_account: true
```
`regulatory_caps.py`:
 - **R-8**: existing CLEAN exposure (exclude secured types) + requested vs
   cap → headroom + breach flag.
 - **DBR**: NBP's own installments (core banking — authoritative, current)
   + other banks' (eCIB, de-duplicated against NBP) + new EMI.
 - **Max eligible**: `max_installment = income*cap - existing`, then
   present-value over tenure at product rate. Proper EMI/PV in
   `limit_calc.py` with unit tests.

Offer = `min(requested, dbr_max, r8_headroom, product_cap) * band_multiplier`,
floored to nearest 50,000. Always report the binding constraint.

## 6. POLICY RULES — `config/policy_rules.yaml`
Each rule: id, description, field, operator, value, action
(DECLINE/REVIEW/WARN), reason_code. Cover: age at maturity, min job length,
NBP salary account, employment type, active default, write-offs,
rescheduled facility, PEP, CNIC validity vs tenure.
Evaluate ALL rules (don't short-circuit — memo lists every reason).
On FAIL the response contains NO score; scoring is never called.

## 7. LOCAL LLM — OpenAI-compatible, self-hosted
```yaml
llm:
  base_url: "http://100.88.82.64:1234/v1"   # env override LLM_BASE_URL
  model: null        # null → auto-detect from GET /models → data[0].id
  timeout: 120
  temperature: 0.1
```
`llm_client.py`: POST `/chat/completions`, `stream: false`, retry with
backoff + circuit breaker so a dead LLM degrades instead of hanging.

`ecib_extractor.py`: pdfplumber text → strict extraction prompt → enforce
schema with pydantic → on validation failure retry once with the error
appended. Compute `confidence` (required fields present, numbers parse,
outstanding ≤ limit, DPD grid length == 12). Below threshold →
HUMAN_REVIEW, never silently proceed. Add `--eval` mode scoring against
the ground-truth JSONs, reporting per-field accuracy.

`credit_memo.py`: decision object → one readable paragraph for the
approving officer. Prompt forbids inventing anything. Validate: every
number in the memo must exist in the decision object; on failure fall back
to a deterministic template. Mark `advisory_only: true`.

## 8. API

POST /api/v1/applications submit → full decision
GET /api/v1/applications/{id} decision + audit trail
POST /api/v1/ecib/extract PDF upload → structured JSON
POST /api/v1/simulate/cutoff cut-off simulation
GET /api/v1/config active config + model versions
GET /health includes LLM + model load status

Decision response includes: decision (APPROVED | APPROVED_WITH_MODIFICATION
| DECLINED | HUMAN_REVIEW), approved_amount, requested_amount, tenure,
rate, installment, binding_constraint, dbr {existing/resulting/cap},
r8 {existing_clean/headroom/cap}, score {engine, version, pd, band,
reason_codes, approximate}, shadow_scores[], policy_result, verification,
credit_memo + advisory_only, versions {policy, regulatory, champion,
context_data}, decided_at, application_id.

## 9. AUDIT LOG
Append-only SQLite (Postgres-ready). Every stage's input/output, all
config and model versions, per-stage timing, final decision. Any past
decision must be fully reconstructable.

## 10. DEMO UI — single page, served as static files by FastAPI
1. Applicant form, prefilled, with 3 preset scenarios: clean approve /
   DBR-capped counter-offer / R-8 breach → route to secured product
2. eCIB upload → extracted JSON beside raw PDF text + confidence
3. Decision panel: decision, amount, binding constraint, DBR before/after,
   score + PD, reason codes with point impacts
4. Champion vs shadow PD side by side with agreement indicator
5. Cut-off simulator: slider over cut-off → live approval rate, bad rate,
   expected loss, expected profit (server-side via /simulate/cutoff,
   configurable margin and LGD)
6. Credit memo, labelled advisory only
7. Audit trail: expandable per-stage timeline with timings

## 11. n8n `workflow.json`
webhook → eCIB extract → NADRA mock → core banking mock → decision API →
branch on outcome → (HUMAN_REVIEW → wait-for-approval node) → respond.
Orchestration ONLY — no business logic, no scoring, no rules in n8n nodes.

## 12. `tools/evaluate.py` (fast — no training)
Both engines on a held-out test set AND an out-of-time split (by
disbursement_date): AUC, Gini, KS; bad rate by band (rank ordering must be
monotonic); calibration curve; PSI context vs test, overall and per
feature; **learning curve** — Gini vs context size (500/1k/2k/5k/10k/20k)
for TabPFN, showing how much data the bank actually needs.
Output JSON + PNG to `data/eval/`.

## 13. QUALITY
pytest for: EMI/PV math, DBR, R-8 secured exclusion, every policy rule,
FEATURE_ORDER stability, offer assembly (min of all caps), scorecard point
summation. Structured JSON logging with a per-application correlation id.
docker-compose: api + n8n + data volume. `.env.example`.
README: setup, generate data, run, switch champion/shadow, and a short note
on WHY the policy and regulatory layers are deterministic.

## BUILD ORDER — make each step runnable before the next
1. Skeleton, configs, schemas, feature builder
2. `gen_applicants.py` → **verify signal** (bad rate by decile)
3. Deterministic engine: policy, DBR, R-8, limit calc + tests
4. Scoring: base interface, expert scorecard + `scorecard.yaml`
5. TabPFN engine + registry + champion/shadow wiring
6. `gen_ecib_pdfs.py` → LLM client → eCIB extractor
7. Credit memo + audit log
8. FastAPI endpoints wired end-to-end
9. Demo UI
10. n8n workflow
11. evaluate.py + README

Start with a plan: list the files you'll create and confirm the approach
before writing code.
