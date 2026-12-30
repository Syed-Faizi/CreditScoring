# Credit scoring engine (POC)

The credit score is the main output; the loan decision is what it is used for. NBP personal loans, synthetic data. Full spec: `BUILD_PROMPT.md`. Status and next step: `PROGRESS.md`.
Usage: `README.md`.

## Permanent rules

1. **Decision logic is deterministic.** AI is used only for:
   - document extraction: the eCIB report, and the applicant's documents (added at the user's request on 2026-12-29)
   - PD scoring
   - the credit memo, which is advisory only
2. **Policy rules, DBR and R-8 are config-driven** (`app/policy/*.yaml`) and auditable. Never ML, never hardcoded numbers.
3. **No model training anywhere.** TabPFN is pre-trained; its `fit()` only loads context. The scorecard is expert points
   in YAML. WOE/IV/logistic is Phase 2 and belongs in the README only.
4. **Data generators stay in `tools/`.** The service never generates data.
5. **`FEATURE_ORDER` in `app/features/builder.py` is the single source of truth** for model features. Import it; never
   repeat the list. Changing it invalidates existing context data.

## Working rules

- Read `PROGRESS.md` before starting. **Update it at the end of every build step, and after any other
  change, decision or finding worth keeping.**
- No Docker. Use the conda env `credit_score_env` (Python 3.12).
- Run `python -m pytest -q` after changes. Tests must not need the network or the real LLM.
- Uncertain or untrusted data goes to `HUMAN_REVIEW`. It never passes silently and never causes a decline.
- Only the champion affects a decision. A failed champion means review, not a switch to the shadow.
- A score band may shrink an offer, never raise it above a cap.
- LLM providers are plug-in blocks in `config/settings.yaml`. Keys live only in `.env`; never log, commit or audit them.
- Real customer data must not go to an external provider.
- LLM output is untrusted: validate it against a schema and check that values exist in the source text.
- Core banking lives only in `app/core_banking/`, policy only in `app/policy/` (YAML included), so each can be swapped for
  the real system. Other code imports only what their `__init__.py` exports.
- Core banking is a gate: unless it passes, policy, scoring and limits do not run.
- The audit log is append-only. Do not add updates or deletes.
- Synthetic documents must be marked SPECIMEN and use CNICs starting with `00000`.
