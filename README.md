# Credit scoring engine (POC)

This project gives a loan applicant a **credit score**: a number that says how likely they are to repay. Higher is better.

It reads the applicant's documents and credit history, and an AI model estimates the chance of default. The result is a
score, a risk band from A to E, and the factors that influenced it. The score is then combined with bank rules to suggest
an outcome: approve, approve a smaller amount, decline, or send to a human officer.

The first use is NBP's advance salary loan in Pakistan. This is a proof of concept, and **all data in it is synthetic.**

- **To understand it**, read [How it works](#how-it-works). No technical knowledge is needed.
- **To run it**, go to [Try it](#try-it).
- **To change or maintain it**, go to [Technical reference](#technical-reference).

## How it works

The credit score is step 6. Steps 1 to 5 collect and check the data it needs. Steps 7 and 8 put it to use.

```
  1. UPLOAD          CNIC, salary slip, employment certificate,
        |            application form, eCIB report
        v
  2. READ            Software reads the text, AI picks out the fields,
        |            and the applicant checks them
        v
  3. CORE BANKING    Does the bank's own record support this?  -- no --> DECLINED or HUMAN REVIEW
        |
        v
  4. VERIFICATION    Is the eCIB report usable and really this person's?
        |
        v
  5. POLICY RULES    Is the applicant eligible?  -------------- no --> DECLINED
        |
        v
  6. CREDIT SCORE    AI estimates the chance of default
        |            and turns it into a score and a band
        |
        v
  7. LIMITS          How much may the bank lend?
        |
        v
  8. DECISION        APPROVED / SMALLER AMOUNT / DECLINED / HUMAN REVIEW
```

1. **Upload.** The applicant adds five documents as PDFs or photos.
2. **Read.** Text recognition (OCR) turns the pages into text. A language model (LLM) picks out fields such as name,
   salary and joining date. A value that does not appear in the document is thrown away, so the AI cannot invent one.
3. **Core banking.** The bank's own record must show an NBP salary account, with salary credits close to the salary
   claimed. If this step does not pass, nothing after it runs. The record is simulated for now.
4. **Verification.** This runs right after core banking and before the policy rules, because the score depends on this data.
   The eCIB report must be present, clearly read, for the same CNIC and at most 90 days old. The date of birth must match
   NADRA (also simulated, and it does not return a date of birth yet). A problem here, or one found while reading the
   documents, prevents an automatic approval.
5. **Policy rules.** Fixed bank rules, such as age, length of service and past defaults.
6. **Credit score.** An AI model estimates the probability that the applicant defaults within 12 months. That becomes the
   credit score and a band. An application stopped by an earlier step gets no score.
7. **Limits.** The offer is the smallest of four amounts: what was requested, what the applicant can afford (DBR), what
   the State Bank's unsecured lending limit leaves (R-8), and the product maximum. A higher risk can reduce it further.
8. **Decision.** The result comes with its reasons, a short written memo, and a full record of every step.

### What is AI and what is not

| Job | Done by |
|---|---|
| Reading fields from documents | AI (LLM) |
| Estimating the probability of default | AI (TabPFN) |
| Writing the credit memo | AI (LLM), for information only |
| Core banking checks, policy rules, limits and the final decision | Fixed rules, no AI |

The AI measures risk. Bank policy and State Bank limits always have the final say.

### How the credit score is made

TabPFN is an AI model that comes already trained to find patterns in tables. We do not train it. We show it 1,000 past
loans (synthetic for now) with 29 facts about each and whether it defaulted. It then estimates the probability of default
(PD) for a new applicant from the same 29 facts:

| Group | Facts used |
|---|---|
| Personal | Age now and at the end of the loan, dependents, type of residence |
| Job | Length of service, grade, type of employer, permanent or contract |
| Income and account | Salary and how steady it is, average balance, bounced cheques, age of the account |
| Existing debt | Monthly installments, and their share of income |
| Credit history | Late payments, write-offs, active loans, total and unsecured debt, recent enquiries |
| This loan | Amount and tenure |

The model does not see the applicant's name or CNIC. The PD is then converted to a score. A score of 600 means about 50
people repay for each one who defaults, and every 20 points more doubles that ratio.

| Band | Credit score (about) | Probability of default | Risk | Effect |
|---|---|---|---|---|
| A | 620 and above | up to 1% | Very low | Full amount |
| B | 593 to 619 | up to 2.5% | Low | Full amount |
| C | 572 to 592 | up to 5% | Moderate | Amount reduced to 80% |
| D | 550 to 571 | up to 10% | High | Human review |
| E | below 550 | above 10% | Very high | Declined |

This scale belongs to this project. It cannot be compared with scores from other systems, such as FICO.

A second, simpler model (a points scorecard) runs alongside for comparison. It never affects the decision.

### When each answer is given

**Approved:** every check passes, the band is A, B or C, and the full amount fits the limits.

**Approved for a smaller amount:** every check passes, but a limit or band C reduces the amount.

**Declined:** there is a clear reason.
- No NBP salary account
- Over 59.5 years old when the loan would end, or less than 1 year of service
- Daily wage employment, or a tenure above 48 months
- CNIC expired or not verified by NADRA
- A current default (90 or more days late) or a write-off on the eCIB report
- The limits leave less than the minimum loan of PKR 50,000
- Band E

**Human review:** something is uncertain, so a person should look.
- A document is missing, documents disagree, a field was not found, or a value read from a document was changed
- The salary differs from the bank's record by more than 15%, or core banking has no record or does not answer
- The eCIB report is missing, unclear, more than 90 days old, or for another CNIC
- The date of birth does not match NADRA
- The applicant is a politically exposed person, has a rescheduled loan, or has a CNIC that expires before the loan ends
- Band D, the AI model failed, or the applicant is unlike anyone the model has seen

### A worked example

Bilal earns about PKR 109,300 a month and pays PKR 14,000 a month on a car loan. He asks for PKR 1,500,000 over 48 months.

1. His documents agree, his salary matches the bank's record, and he passes every policy rule.
2. The model gives a PD of about 0.9%. That is a **credit score of 622, band A**.
3. Installments may take at most 40% of income, about PKR 43,700. After the car loan, about PKR 29,700 is left.
4. At 25.5% interest, that pays for a loan of about PKR 889,000, rounded down to PKR 850,000.
5. **Result: score 622, approved for PKR 850,000**, with an installment of PKR 28,421. The reason shown is the debt burden limit.

This is the "DBR counter-offer" sample in the demo.

### Terms

| Term | Meaning |
|---|---|
| CNIC | Pakistan's national identity card |
| NADRA | The authority that issues and verifies CNICs |
| eCIB | The State Bank's credit bureau report: a person's loans and repayment history at all banks |
| Core banking | The bank's own system of accounts, salaries and loans |
| DBR | Debt burden ratio: the share of monthly income that goes to loan installments. The limit here is 40% |
| R-8 | State Bank regulation that caps a person's total unsecured borrowing across all banks. Here PKR 3,000,000 |
| Credit score | The PD shown as points. Higher means lower risk |
| PD | Probability of default: the chance that the loan is not repaid |
| Default | A loan 90 or more days late |
| Unsecured (clean) loan | A loan with nothing pledged against it, such as a personal loan or credit card |

## Try it

This assumes the environment and data already exist. If not, do the [first-time setup](#first-time-setup).

```
conda activate credit_score_env
python -m uvicorn app.main:app --port 8000
```

Wait about 20 seconds, then open http://localhost:8000. Choose a sample, press **Read documents**, check the details and
press **Get credit score**.

| Sample | What it shows | Expected result |
|---|---|---|
| Clean approval | Nothing wrong | Approved, PKR 1,000,000 |
| DBR counter-offer | Installments would be too high | Approved for PKR 850,000 of 1,500,000 |
| R-8 breach | Too much unsecured debt already | Declined, with secured loans suggested |
| Mismatched documents | The salary slip has another person's CNIC | Human review |

To see the core banking step stop an application, choose "Clean approval" and change the salary to 300,000. To upload
files yourself, use any folder in `data/samples/`. The **Cut-off simulator** tab shows how a stricter or looser risk
limit would change approvals and losses.

# Technical reference

## First-time setup

```
conda activate credit_score_env          # Python 3.12; to recreate: conda create -n credit_score_env python=3.12
pip install -r requirements.txt

python tools/gen_applicants.py --n 60000 --default-rate 0.025 --out data/applicants.parquet --seed 42
python tools/gen_ecib_pdfs.py --n 30
python tools/gen_documents.py            # sample CNIC, salary slip etc. for the demo
python tools/score_portfolio.py          # about 1-2 min; feeds the cut-off simulator
uvicorn app.main:app --port 8000         # about 20 s to load TabPFN
```

Open http://localhost:8000 for the demo and http://localhost:8000/docs for the API.
Install [Tesseract](https://github.com/UB-Mannheim/tesseract/wiki) for OCR. It is found on PATH or in
`C:\Program Files\Tesseract-OCR`; otherwise set `ocr.tesseract_cmd` in `config/documents.yaml`.

The first run downloads the TabPFN v2 weights from Hugging Face.

Run the tests with `pytest`. They use a fake LLM and a fake TabPFN, so they need no network.

## Project layout

| Folder | Contents |
|---|---|
| `app/pipeline.py` | The order of the steps. Start here to follow the code |
| `app/services/` | OCR, document reading, LLM client, memo, NADRA mock |
| `app/core_banking/` | Core banking lookup (mock), checks and their values |
| `app/policy/` | Policy rules, DBR and R-8, and their values |
| `app/scoring/` | TabPFN and the scorecard |
| `app/engine/` | Verification, final decision, simulator |
| `app/features/` | The 29 model inputs |
| `app/audit/` | The append-only record of every decision |
| `config/` | Other settings: LLM, documents, risk bands, scorecard |
| `ui/` | The demo web page |
| `tools/` | Synthetic data generators and accuracy checks |
| `n8n/` | The same process as an n8n workflow |
| `tests/` | Automated tests |

## Documents

The applicant uploads a CNIC, salary slip, employment certificate, signed application form and eCIB report (PDF, JPG or
PNG). Nothing has to be typed.

1. Digital PDFs are read directly. Scans and photos go through Tesseract.
2. All text goes to the LLM in one prompt, with a section per document: `**** CNIC ****`, the fields to extract, the text.
   The eCIB report has its own prompt because it holds nested tables.
3. A value that is not printed in the document's text is dropped. Values that appear in several documents must agree.
4. The applicant checks the result. Loan amount and tenure can be changed. Any other change, a value typed by hand, a
   missing document or a conflict sends the case to human review. The server compares against its own stored reading.

To read another field or document, add it to `config/documents.yaml`; the prompt and validation follow from it. To use it
in a decision it must also exist in the application schema. To measure accuracy: `python tools/eval_documents.py`.

## LLM server

Set `llm.provider` in `config/settings.yaml` to `cloudflare`, `lmstudio` or `stub`, then restart. Nothing else changes.
To add another OpenAI-compatible server, copy a block under `llm.providers`.

Cloudflare needs `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_API_TOKEN` in `.env` (see `.env.example`). It is an outside
service: use it with synthetic documents only, never real customer data. The app does not enforce this.

If the server is down, the service still runs: PDF uploads go to human review and memos use a fixed template.

When it is up, measure extraction accuracy against the generated ground truth:

```
python -m app.services.ecib_extractor --eval data/ecib --out data/eval/extraction.json --workers 3
```

Watch `wrong_but_confident`: files with a wrong field that would still have skipped human review.

To work offline, run `python tools/stub_llm.py` and set the provider to `stub`. The stub reads the
ground-truth files, so any accuracy measured with it is meaningless.

## n8n

Import `n8n/workflow.json` and set the API address in the **Config** node. POST multipart form data to
`/webhook/loan-application` with the files `cnic`, `salary_slip`, `employment_certificate`, `application_form` and `ecib`.
If a file is missing or a field cannot be read, it answers 422. A `HUMAN_REVIEW` case pauses at
**Wait for officer** until someone POSTs to that execution's resume URL. The original caller stays connected while it
waits, so for real review times, respond first and notify later.

## Replacing core banking or policy

Each has its own folder, and the rest of the service imports only what its `__init__.py` exports.

- **`app/core_banking/`**: rewrite `fetch` in `source.py` to call the real system and return a `CoreBankingProfile`.
  Return `None` for an unknown customer and raise an exception if the system is down.
- **`app/policy/`**: edit the two YAML files for new values or rules. For another policy system, keep the exported
  functions with the same inputs and outputs. A rule on a new field also needs that field in `build_facts`.

## Changing behaviour

Files without a folder are in `config/`.

| To change | Edit |
|---|---|
| Champion and shadow | `scoring` in `settings.yaml`: swap `champion: tabpfn` and `shadows: [scorecard]` |
| TabPFN context size | `tabpfn.context_rows` in `settings.yaml` |
| Core banking checks | `app/core_banking/rules.yaml` |
| SBP caps, rate, product limits | `app/policy/regulatory.yaml` |
| Documents, fields and OCR | `documents.yaml` |
| Policy rules | `app/policy/policy_rules.yaml` |
| Scorecard points | `scorecard.yaml` |
| PD bands and offer multipliers | `score_bands.yaml` |

Restart after a change. Every decision stores its config version plus a content hash, so an unversioned edit still shows.

## Why policy and regulatory layers are deterministic

- They encode law and bank policy. A cap must hold every time, not with high probability.
- An auditor must be able to point to the rule, its value and its version for any decision.
- A regulation changes on a date. Editing a YAML value takes effect at once; a model would need new data that does not exist yet.
- A declined applicant is owed a specific reason, which a rule gives exactly.

The champion only picks a risk band. A band can shrink an offer or stop it, but never raise it above a cap.

## Finer points of the decision

- **Core banking is a gate.** No NBP salary account is a decline. A salary gap above 15%, no record, or no answer goes to
  review. Either way policy, scoring and limits do not run. If the CNIC is in doubt, nothing is declined at this step.
- **All policy rules run**, so every reason is reported. A policy decline is never scored.
- **Untrusted bureau data** (missing, low confidence, or another person's CNIC) goes to review and is not scored. It cannot cause a decline.
- **Income** is the lower of declared and credited salary.
- **NBP facilities listed in eCIB** are dropped, because core banking already reports them.
- **No bureau history** gives null features and neutral scorecard points, not credit for a clean history.
- **If the champion fails**, the case goes to review. A shadow never replaces it.
- **If R-8 or DBR leaves less than the minimum loan**, the case is declined, because no reviewer can exceed the cap.

## Audit log

SQLite at `data/audit.db`. Triggers block updates and deletes. It holds each stage's input, output and timing, the
decision, and the full content of every config used. To replay a TabPFN score you also need the context file: the log
stores its hash, so archive `data/context.parquet` whenever it changes. The database contains CNICs and the full text of
uploaded documents; the JSON logs mask CNICs. Uploaded files are not kept, only their SHA-256.

## Evaluation

```
python tools/evaluate.py           # Gini, KS, bands, calibration, PSI
python tools/evaluate.py --curve   # adds the TabPFN learning curve (slow on CPU)
```

Results go to `data/eval/`.

Measured on synthetic data with a 1,000-row TabPFN context (95% interval in brackets):

| Engine | Gini, held-out | Gini, out-of-time | KS, held-out | Mean PD vs actual | Bands rank correctly |
|---|---|---|---|---|---|
| Expert scorecard | 0.640 [0.57-0.70] | 0.667 [0.61-0.73] | 0.510 | 3.3% vs 1.6% | yes |
| TabPFN v2 | 0.480 [0.40-0.55] | 0.478 [0.42-0.54] | 0.366 | 1.4% vs 1.6% | yes |

- **The scorecard's lead is not evidence for real use.** Its points follow the same logic as the data generator, so it
  was given the answer. TabPFN had to infer it from about 17 defaults.
- The scorecard ranks well but overstates PD about twofold.
- PSI is near zero (0.001) because the generator does not simulate drift. Expect more on real data.

TabPFN by context size (held-out Gini; average of 3 samples up to 2,000 rows, one sample above):

| Context rows | 500 | 1,000 | 2,000 | 5,000 | 10,000 |
|---|---|---|---|---|---|
| Gini | 0.49 | 0.55 | 0.58 | 0.63 | 0.63 |

Single samples vary by about 0.1, so small differences mean little. More context also makes startup slower on CPU.

Document reading on generated samples (clean, printed, English):

| Test | Cloudflare `llama-3.3-70b` | LM Studio `qwen3-vl-8b` |
|---|---|---|
| CNIC, salary slip, certificate, form (11 applicants, 13 fields each) | all correct | not measured |
| eCIB report (30 PDFs) | 30 fully correct | 29 fully correct (one bank name wrong) |

One eCIB sample had a wrong expected answer. It was corrected and rechecked on Cloudflare; both columns count it as
correct. Real documents will be harder, so measure again on real samples.

## Before any real use

- **SBP figures are unverified.** `regulatory.yaml` has `verified: false`. Compliance must check every number against the
  current Prudential Regulations, including the assumptions marked in that file.
- **TabPFN has only seen approved loans.** The bank has no outcomes for people it declined, so PDs for clearly bad
  applicants can be far too low. The `OUT_OF_RANGE` check sends values it has not seen to review, but it looks at one
  feature at a time and will miss unusual combinations.
- **TabPFN reason codes are approximate.** They change one feature at a time. The scorecard's are exact.
- **TabPFN licence.** This uses v2. Later versions have different terms. Have legal confirm before production.
- **The API trusts its caller** for core banking and NADRA data, and has no authentication. Both are for the demo only.
- **OCR has only seen clean, printed, synthetic English pages.** Real CNICs carry Urdu, security patterns and glare.
  Install Tesseract's `urd` data and test on real samples. Tesseract does not read handwriting reliably.
- **Nothing here detects a forged document.** Checks cover consistency between documents, not authenticity.
- **The memo check covers figures, units, currency and the outcome**, not the rest of the wording.
- **A decline can still rest on doubtful document data.** If documents disagree, a policy rule or band E can decline the
  case instead of sending it to review.

## Phase 2

Statistical scorecard development on real NBP data: WOE binning, IV selection, logistic regression, reject inference
and calibration. This POC trains nothing: the scorecard is expert judgement and TabPFN is pre-trained.
