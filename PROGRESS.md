# Progress

Last updated: 2026-12-30. Tests: 130 passing.

## Current state

- All 13 steps are done. The LLM provider is Cloudflare; its key is in `.env` and works.
- Run: `conda activate credit_score_env`, then `uvicorn app.main:app --port 8000`, then open http://localhost:8000.
- The user is testing by uploading the sample documents and plans to try realistic synthetic ones next.
- The user writes in Roman Urdu; reply the same way. Code and project files stay in English.

## Build steps

| # | Step | Status | Notes |
|---|---|---|---|
| 1 | Skeleton, configs, schemas, feature builder | DONE | |
| 2 | `gen_applicants.py`, verify signal | DONE | Bad rate rises from 1.6% (no DPD) to 63% (90+ DPD) |
| 3 | Policy, DBR, R-8, limit calc, tests | DONE | |
| 4 | Scoring interface, expert scorecard | DONE | Held-out Gini 0.64; overstates PD about twofold |
| 5 | TabPFN, registry, champion/shadow | DONE | Held-out Gini 0.48 at 1,000 rows |
| 6 | eCIB PDFs, LLM client, eCIB extractor | DONE | Cloudflare: 30 of 30 PDFs fully correct. LM Studio qwen: 29 of 30 |
| 7 | Credit memo, audit log | DONE | Memo checked with the real LLM on 4 outcomes |
| 8 | FastAPI end to end | DONE | |
| 9 | Demo UI | DONE | Redesigned 2026-12-29: three steps (upload, check details beside the document image, decision) plus a cut-off simulator tab. Checked in Chrome with real OCR and TabPFN and the stub LLM: 4 scenarios, an edited field, a partial upload, mobile width. |
| 10 | n8n workflow | DONE | Run in an isolated n8n: approval, review, missing file |
| 11 | `evaluate.py`, README | DONE | Gini levels off near 5,000 context rows |
| 12 | Document upload with OCR (added by the user) | DONE | Cloudflare: 11 of 11 applicants fully correct. Full UI flow run on 4 scenarios |
| 13 | Core banking gate, replaceable modules (asked by the user) | DONE | Checked in Chrome with the stub LLM, and 3 decisions through the API with Cloudflare. n8n not rerun |

## Files

- **`app/`**: `main.py`, `config.py`, `pipeline.py` (stage order), `logging_setup.py`
  - `api/routes.py`
  - `audit/logger.py`
  - `core_banking/`: `source.py` (mock lookup), `checks.py`, `rules.yaml`, `schemas.py`
  - `policy/`: `policy_rules.yaml`, `regulatory.yaml`, `rules_engine.py`, `regulatory_caps.py`, `limit_calc.py`
  - `engine/`: `verification.py`, `decision.py`, `simulation.py`
  - `features/builder.py`
  - `schemas/`: `application.py`, `nadra.py`, `decision.py`, `documents.py`, `ecib.py`
  - `scoring/`: `base.py`, `scorecard_engine.py`, `tabpfn_engine.py`, `registry.py`
  - `services/`: `ocr.py`, `document_extractor.py`, `ecib_extractor.py`, `llm_client.py`, `credit_memo.py`, `nadra_mock.py`
- **`config/`**: `settings.yaml`, `scorecard.yaml`, `score_bands.yaml`, `documents.yaml`
- **`tools/`**: `gen_applicants.py`, `gen_ecib_pdfs.py`, `gen_documents.py`, `score_portfolio.py`, `evaluate.py`, `eval_documents.py`, `stub_llm.py`
- **`ui/`**: `index.html` (layout, styles), `app.js` (steps, rendering; reason-code wording is in `REASONS`)
- **`n8n/workflow.json`**
- **`tests/`**: `conftest.py` and `test_*.py` for API, core banking, decision, documents, feature order, limit calc, LLM fallback, LLM providers, policy rules, registry, regulatory caps, scorecard
- **Root**: `README.md` (plain-language explanation first, technical reference after), `CLAUDE.md`, `PROGRESS.md`, `BUILD_PROMPT.md`, `requirements.txt`, `pytest.ini`, `.env.example`, `.gitignore`
- **`data/`** (generated, not in git): applicants, context, scored portfolio, `ecib/`, `samples/`, `eval/`

## Key decisions

Requested by the user:
- No Docker for now (the spec asked for a Dockerfile and docker-compose).
- Python 3.12 in the conda env `credit_score_env`.
- Applicants upload documents instead of typing. OCR text goes to the LLM in sections such as `**** CNIC ****`.
- Flow: documents, OCR, LLM fields, core banking, policy, PD score, decision. Core banking and policy each have one folder.
- Core banking stops the application: no NBP salary account is a decline; a salary mismatch, no record or no answer is a
  review. If the CNIC itself is in doubt, a missing account is a review too.
- The credit score is the main point of the project (2026-12-30): it leads the result page and the README. Applications
  stopped by core banking, an untrusted eCIB report or a policy decline have no score, and the page says why.

Defaults proposed in the plan and not objected to:
- TabPFN **v2**, because later versions have different licence terms and need a token.
- 1,000 context rows, for a startup of about 20 s on CPU.
- SBP figures marked `verified: false`.

Made during the build:
- TabPFN uses cached fit mode: about 0.5 s per decision instead of 17 s.
- TabPFN context holds approved loans only. Values outside its range go to review.
- Scorecard `base_points` is 520, not the 480 in the spec, because 480 overstated PD further.
- No bureau history gives null features and neutral points. NBP facilities in eCIB are dropped to avoid double counting.
- If R-8 or DBR leaves less than the minimum loan, the case is declined rather than reviewed.
- Tesseract for OCR, because it was already installed.
- The eCIB report has its own LLM prompt because of its nested tables.
- LLM providers are plug-in blocks (`llm.provider` in `settings.yaml`). Cloudflare is active for testing, LM Studio later.
- No CNIC check on what goes to Cloudflare: removed at the user's request, because test data will look real.
- `json_schema: false` for Cloudflare: its schema mode returned null for names and CNICs that were in the text.
- Edited or hand-typed values send the case to review, except loan amount and tenure.

## Test samples

`data/samples/<folder>/` holds one applicant each: four JPGs and `ecib.pdf` to upload, plus `truth.json` with the right
answers (not for upload). Rebuild with `python tools/gen_documents.py --extra 8`; this overwrites the folder.

| Folder | Expected decision |
|---|---|
| `clean` | Approved, 1,000,000 |
| `dbr` | 1,500,000 requested, 850,000 approved (DBR cap) |
| `r8` | Declined on R-8, secured products suggested |
| `mismatch` | Human review: the salary slip has another CNIC |
| `random_00` to `random_07` | Extraction checked, decisions not checked |

`data/ecib/` has 30 more eCIB PDFs with matching JSON answers.

## Known issues and findings

- The NADRA mock returns no date of birth, so `DOB_MISMATCH` cannot fire until a real lookup is connected.

- If documents disagree, a policy rule or band E can still decline the case. This breaks the rule that doubtful data never
  causes a decline. A fix was offered to the user, who has not answered yet.

- The core banking mock always finds a salary account, so that decline only appears when `core_banking` is sent in the API
  request. Editing the salary by more than 15% shows the review stop in the UI.
- TabPFN gave a PD of 0.58% to someone with 90+ days past due, because its context has approved loans only. The
  out-of-range check caught it, but it looks at one feature at a time.
- The scorecard's good Gini is not evidence: its points follow the same logic as the data generator.
- LM Studio at `100.88.82.64:1234` worked at first, then stopped answering chat requests on 2026-12-29.
- Cloudflare's free plan allows 10,000 neurons a day. Past that, calls fail and cases go to human review.
- On this machine, start n8n through `node.exe`: its `.cmd` launcher breaks on the space in the user folder name.
- Nothing detects forged documents. Tesseract does not read handwriting reliably.

## Conventions

- Bands are set on PD, so all engines share one scale.
- Scorecard bins: the bin with the highest `min` that the value reaches wins.
- Every config has a version. Decisions store the version plus a content hash.
- Reason codes are `UPPER_SNAKE_CASE`, with `:detail` where a field is named.

## TODO

- [ ] Compliance to verify `app/policy/regulatory.yaml`, including the assumptions marked in it
- [ ] Legal to confirm the TabPFN v2 licence before any production use
- [ ] Test OCR on real CNICs (Urdu text, glare) and consider Tesseract's `urd` data
- [ ] Decide whether to raise `tabpfn.context_rows` to 5,000 (better Gini, startup of several minutes on CPU)
- [ ] Rerun both extraction checks when switching back to LM Studio
- [ ] Before production: authentication, and real NADRA and core banking lookups (`app/core_banking/source.py`) instead of trusting the caller

## NEXT STEP

All steps are done. Suggested next: try realistic documents (photos, Urdu text, different salary slip layouts), because
every accuracy figure so far comes from clean generated samples. Then work through the TODO list.
