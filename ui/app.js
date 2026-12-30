"use strict";
const $ = (id) => document.getElementById(id);
const all = (sel, root = document) => [...root.querySelectorAll(sel)];
const pkr = (n) => n == null ? "-" : "PKR " + Math.round(n).toLocaleString("en-US");
const pct = (x, d = 2) => x == null ? "-" : (100 * x).toFixed(d) + "%";
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const ACRONYMS = { dbr: "DBR", ecib: "eCIB", cnic: "CNIC", r8: "R-8", pd: "PD", nbp: "NBP", dpd: "DPD", pep: "PEP", llm: "LLM" };
/** SOME_CODE:field_name -> "Some code: field name" */
function words(code) {
  const text = String(code).replaceAll("_", " ").replace(":", ": ").toLowerCase()
    .replace(/[a-z0-9]+/g, (w) => ACRONYMS[w] ?? w);
  return esc(text.charAt(0).toUpperCase() + text.slice(1)).replace(/^ECIB/, "eCIB");
}

const DOCS = [["cnic", "CNIC", "Front, and back if you have it"], ["salary_slip", "Salary slip", "Latest month"],
  ["employment_certificate", "Employment certificate", "From the employer"], ["application_form", "Application form", "Filled in and signed"],
  ["ecib", "eCIB report", "Credit bureau report"]];
const GROUPS = [
  ["Applicant", [["name", "Name", "text"], ["cnic", "CNIC", "text"], ["date_of_birth", "Date of birth", "date"], ["cnic_expiry", "CNIC expiry", "date"],
    ["dependents", "Dependents", "number"], ["residence_status", "Residence", ["owned", "family", "govt_provided", "rented"]]]],
  ["Employment", [["net_monthly_income", "Net monthly income, PKR", "number"], ["designation_grade", "Grade (BPS)", "number"], ["job_start_date", "Service start", "date"],
    ["employment_type", "Employment type", ["permanent", "contractual", "daily_wage"]],
    ["employer_type", "Employer type", ["federal", "provincial", "autonomous", "semi_govt"]]]],
  ["Loan", [["requested_amount", "Amount, PKR", "number"], ["requested_tenure_months", "Tenure, months", "number"]]]];
const FIELDS = GROUPS.flatMap(([, fields]) => fields);

let chosen = {};       // document key -> File[]
let previews = {};     // document key -> object URL of its first file
let documents = null;  // last result from /documents/extract
let decided = false;

/* ---------- navigation ---------- */
function goTo(step) {
  for (const n of [1, 2, 3]) $("step-" + n).classList.toggle("hidden", n !== step);
  const reached = decided ? 3 : documents ? 2 : 1;
  for (const b of all(".step")) {
    const n = Number(b.dataset.step);
    b.dataset.state = n === step ? "current" : n <= reached ? "done" : "todo";
    b.disabled = n > reached;
    n === step ? b.setAttribute("aria-current", "step") : b.removeAttribute("aria-current");
  }
  showError("");
  window.scrollTo(0, 0);
}
function showError(message) {
  $("error").textContent = message;
  $("error").classList.toggle("hidden", !message);
}
for (const b of all(".step")) b.onclick = () => goTo(Number(b.dataset.step));
for (const t of all("[data-view]")) t.onclick = () => {
  for (const x of all("[data-view]")) {
    x === t ? x.setAttribute("aria-current", "page") : x.removeAttribute("aria-current");
    $("view-" + x.dataset.view).classList.toggle("hidden", x !== t);
  }
};
$("restart").onclick = () => {
  for (const [k] of DOCS) choose(k, []);
  markSample(null);
  goTo(1);
};

async function api(path, options) {
  const r = await fetch(path, options);
  const body = await r.json().catch(() => ({}));
  if (!r.ok) {
    const d = body.detail;
    throw new Error(Array.isArray(d) ? d.map((e) => `${e.loc.slice(1).join(".")}: ${e.msg}`).join("; ") : d || `The server answered with error ${r.status}.`);
  }
  return body;
}
const post = (path, data) => api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) });

/* ---------- step 1: upload ---------- */
function renderSlots() {
  $("slots").innerHTML = DOCS.map(([k, label, hint]) => `<label class="slot" data-slot="${k}">
    <input type="file" class="sr-only" data-doc="${k}" accept="application/pdf,image/jpeg,image/png" ${k === "cnic" ? "multiple" : ""}>
    <span class="h-32 bg-stone-50 grid place-items-center overflow-hidden text-sm text-stone-500" data-thumb="${k}"></span>
    <span class="p-3 border-t border-stone-200"><span class="block text-sm font-semibold text-stone-900">${label}</span>
      <span class="block text-xs text-stone-500 truncate" data-name="${k}">${hint}</span></span></label>`).join("");
  for (const slot of all(".slot")) {
    const key = slot.dataset.slot, input = slot.querySelector("input");
    input.onchange = () => { if (input.files.length) { markSample(null); choose(key, [...input.files]); } };
    slot.ondragover = (e) => { e.preventDefault(); slot.classList.add("over"); };
    slot.ondragleave = () => slot.classList.remove("over");
    slot.ondrop = (e) => {
      e.preventDefault();
      slot.classList.remove("over");
      const files = [...e.dataTransfer.files];
      if (files.length) { markSample(null); choose(key, key === "cnic" ? files : files.slice(0, 1)); }
    };
  }
  for (const [k] of DOCS) choose(k, []);
}
function choose(key, files) {
  if (previews[key]) URL.revokeObjectURL(previews[key]);
  delete previews[key];
  delete chosen[key];
  if (files.length) { chosen[key] = files; previews[key] = URL.createObjectURL(files[0]); }
  const image = files[0]?.type.startsWith("image/");
  document.querySelector(`[data-thumb="${key}"]`).innerHTML = !files.length ? "Choose or drop a file"
    : image ? `<img src="${previews[key]}" alt="" class="h-32 w-full object-cover object-top">` : `<span class="font-semibold text-stone-700">PDF</span>`;
  document.querySelector(`[data-name="${key}"]`).textContent = files.length ? files.map((f) => f.name).join(", ") : DOCS.find(([k]) => k === key)[2];
  document.querySelector(`[data-slot="${key}"]`).classList.toggle("filled", files.length > 0);
  document.querySelector(`input[data-doc="${key}"]`).value = "";
  documents = null;  // earlier results must not linger next to new files
  decided = false;
  const count = Object.keys(chosen).length;
  $("read").disabled = count === 0;
  $("progress").textContent = count === 0 ? "Add PDF, JPG or PNG files, up to 10 MB each."
    : count < DOCS.length ? `${count} of ${DOCS.length} added. A missing document sends the application to human review.` : "All documents added.";
  goTo(1);
}
function markSample(button) {
  for (const x of $("presets").children) x.setAttribute("aria-pressed", x === button), ["ring-2", "ring-emerald-700"].forEach((c) => x.classList.toggle(c, x === button));
}
async function loadSamples() {
  const r = await fetch("/samples/index.json");
  if (!r.ok) { $("presets").textContent = "none yet. Run python tools/gen_documents.py"; return; }
  for (const s of await r.json()) {
    const b = Object.assign(document.createElement("button"), { type: "button", className: "btn", textContent: s.title });
    b.onclick = async () => {
      const buttons = [...$("presets").children];
      buttons.forEach((x) => { x.disabled = true; });
      try {
        const loaded = await Promise.all(Object.entries(s.files).map(async ([k, name]) => {
          const res = await fetch(`/samples/${s.key}/${name}`);
          if (!res.ok) throw new Error(`Sample file ${name} is missing. Run python tools/gen_documents.py again.`);
          const blob = await res.blob();
          return [k, new File([blob], name, { type: blob.type })];
        }));
        for (const [k, file] of loaded) choose(k, [file]);  // all at once, never a mixed set
        markSample(b);
      } catch (err) { showError(err.message); }
      buttons.forEach((x) => { x.disabled = false; });
    };
    $("presets").append(b);
  }
}
$("read").onclick = async () => {
  const data = new FormData();
  for (const [k, files] of Object.entries(chosen)) for (const f of files) data.append(k, f);
  const locked = [$("read"), $("restart"), ...$("presets").children, ...all("#slots input")];
  locked.forEach((x) => { x.disabled = true; });
  showError("");
  const started = Date.now();
  const tick = () => { $("progress").textContent = `Reading the documents, usually 5 to 30 seconds. ${Math.round((Date.now() - started) / 1000)} s so far.`; };
  tick();
  const timer = setInterval(tick, 1000);
  let failure = "";
  try {
    documents = await api("/api/v1/documents/extract", { method: "POST", body: data });
    decided = false;
  } catch (err) { failure = err.message; }
  clearInterval(timer);
  locked.forEach((x) => { x.disabled = false; });
  $("progress").textContent = failure ? "The documents were not read." : `Read in ${Math.round((Date.now() - started) / 1000)} s.`;
  if (failure) return showError(failure);
  renderFlags(); renderForm(); renderDocTabs();
  goTo(2);
};

/* ---------- step 2: check ---------- */
function renderFlags() {
  const unreadable = documents.documents.flatMap((d) => d.issues.filter((i) => i.startsWith("LLM unavailable")).slice(0, 1));
  const items = [...documents.flags.map(words), ...new Set(unreadable.map(esc))];
  if (documents.ecib?.needs_review) items.push("The eCIB report could not be read with confidence");
  $("doc-flags").innerHTML = items.length ? `<div class="mb-4 rounded-md border border-amber-300 bg-amber-50 text-amber-900 text-sm px-4 py-3">
    <p class="font-semibold">This application will go to human review</p><ul class="list-disc pl-5 mt-1">${items.map((x) => `<li>${x}</li>`).join("")}</ul></div>` : "";
}
function renderForm() {
  $("form").innerHTML = GROUPS.map(([title, fields]) => `<fieldset class="card"><legend class="float-left w-full font-semibold text-stone-900 mb-3">${title}</legend>
    <div class="clear-both grid grid-cols-2 gap-x-4 gap-y-3">${fields.map(([k, label, type]) => {
      const f = documents.application[k];
      const input = Array.isArray(type)
        ? `<select id="f-${k}" name="${k}" required><option value=""></option>${type.map((o) => `<option value="${o}" ${f?.value === o ? "selected" : ""}>${words(o)}</option>`).join("")}</select>`
        : `<input id="f-${k}" name="${k}" type="${type}" value="${esc(f?.value ?? "")}" ${k === "cnic_expiry" ? "" : "required"}>`;
      return `<div class="field ${f ? "" : "missing"}" data-field="${k}"><label for="f-${k}">${label}</label>${input}<p></p></div>`;
    }).join("")}</div>
    ${title === "Loan" ? `<p class="text-xs text-stone-500 mt-3">You can change the amount and tenure freely.</p>` : ""}</fieldset>`).join("")
    + `<div><button id="submit" class="btn-main">Get credit score</button></div>`;
  for (const box of all(".field")) {
    const input = box.querySelector("input, select");
    note(box);
    input.oninput = () => note(box);
    input.onfocus = () => { const d = sourceOf(box.dataset.field); if (d) showDocument(d.document); };
  }
  $("form").onsubmit = submit;
}
const sourceOf = (field) => documents.documents.find((d) => d.title === documents.application[field]?.source);
function note(box) {
  const f = documents.application[box.dataset.field], value = box.querySelector("input, select").value;
  const changed = f && String(f.value) !== value;
  box.classList.toggle("changed", Boolean(changed && f.evidence));
  box.querySelector("p").textContent = !f ? "Not found in the documents. Needs human review."
    : changed && f.evidence ? `Document says ${f.value}. Needs human review.` : `From ${DOCS.find(([k]) => k === sourceOf(box.dataset.field)?.document)?.[1] ?? f.source}`;
}
function renderDocTabs() {
  $("doc-tabs").innerHTML = documents.documents.map((d) => `<button type="button" class="tab" role="tab" data-tab="${d.document}">${DOCS.find(([k]) => k === d.document)[1]}</button>`).join("");
  for (const t of all("[data-tab]")) t.onclick = () => showDocument(t.dataset.tab);
  showDocument(documents.documents[0].document);
}
function showDocument(key) {
  const tab = document.querySelector(`[data-tab="${key}"]`);
  if (tab.getAttribute("aria-selected") === "true") return;
  for (const t of all("[data-tab]")) t.setAttribute("aria-selected", t === tab);
  const d = documents.documents.find((x) => x.document === key), isImage = chosen[key][0].type.startsWith("image/");
  const how = d.ocr_method === "text_layer" ? "Digital PDF, no OCR needed" : d.ocr_method ? `Read with Tesseract OCR, confidence ${Math.round(d.ocr_confidence)}%` : "Could not be read";
  const data = key === "ecib" ? documents.ecib?.report : d.fields;
  $("doc-view").innerHTML = `${isImage ? `<img src="${previews[key]}" alt="Uploaded ${esc(d.title.toLowerCase())}" class="w-full rounded border border-stone-200">`
      : `<iframe src="${previews[key]}" title="Uploaded ${esc(d.title.toLowerCase())}" class="w-full h-96 rounded border border-stone-200"></iframe>`}
    <p class="text-xs text-stone-600 mt-2">${how}${key === "ecib" && documents.ecib ? `. Extraction confidence ${pct(documents.ecib.confidence, 0)}` : ""}</p>
    ${d.issues.length ? `<ul class="text-xs text-amber-800 mt-1">${d.issues.map((i) => `<li>${words(i)}</li>`).join("")}</ul>` : ""}
    <details class="mt-3 text-sm"><summary class="cursor-pointer">Text read from the document</summary><pre class="mt-2">${esc(d.text || "(no text)")}</pre></details>
    <details class="mt-2 text-sm"><summary class="cursor-pointer">Extracted data (JSON)</summary><pre class="mt-2">${esc(JSON.stringify(data, null, 2))}</pre></details>
    ${key !== "ecib" && documents.prompt ? `<details class="mt-2 text-sm"><summary class="cursor-pointer">Prompt sent to the LLM</summary><pre class="mt-2">${esc(documents.prompt)}</pre></details>` : ""}`;
}
async function submit(event) {
  event.preventDefault();
  const button = $("submit");
  showError("");
  button.disabled = true;
  button.textContent = "Scoring...";
  const body = Object.fromEntries(new FormData($("form")));
  for (const [k, , t] of FIELDS) if (t === "number") body[k] = Number(body[k]);
  if (!body.cnic_expiry) delete body.cnic_expiry;
  body.document_set_id = documents.document_set_id;
  if (documents.ecib) body.ecib_extraction_id = documents.ecib.extraction_id;
  try {
    const d = await post("/api/v1/applications", body);
    const record = await api("/api/v1/applications/" + d.application_id);
    await showCreditScore(d); showDecision(d); showLimits(d); showScore(d); showMemo(d); showAudit(record);
    decided = true;
    goTo(3);
  } catch (err) { showError(err.message); window.scrollTo(0, 0); }
  button.disabled = false;
  button.textContent = "Get credit score";
}

/* ---------- step 3: decision ---------- */
const OUTCOMES = {
  APPROVED: ["Approved", "bg-emerald-900"], APPROVED_WITH_MODIFICATION: ["Approved for a lower amount", "bg-emerald-900"],
  DECLINED: ["Declined", "bg-red-900"], HUMAN_REVIEW: ["Needs human review", "bg-amber-900"] };
const REASONS = {
  DBR_CAP: "Installments would pass the debt burden limit", R8_HEADROOM: "Unsecured borrowing would pass the R-8 limit", PRODUCT_CAP: "Above the product maximum",
  SCORE_BAND: "Reduced for the risk band", ROUNDING: "Rounded down to the nearest step", NO_ELIGIBLE_AMOUNT: "Nothing can be lent within the limits",
  SCORE_BELOW_CUTOFF: "Risk is above the approval cut-off", INCOME_MISMATCH: "Stated income does not match salary credits",
  NO_NBP_SALARY_ACCOUNT: "No salary account at NBP", INCOME_UNVERIFIED: "No salary credits found in the NBP account",
  CORE_BANKING_NO_RECORD: "NBP has no record of this customer", CORE_BANKING_UNAVAILABLE: "The core banking system did not answer",
  ECIB_CNIC_MISMATCH: "The eCIB report is for another CNIC", ECIB_MISSING: "No eCIB report", OUT_OF_RANGE: "Unlike anyone the model has seen",
  SCORING_UNAVAILABLE: "The risk model was not available", LOW_EXTRACTION_CONFIDENCE: "The eCIB report could not be read with confidence" };
const stopped = (d) => d.core_banking.outcome !== "PASS";
const reason = (code) => REASONS[code] ?? words(code);
const stat = (label, value, dark) => `<div><p class="text-xs ${dark ? "text-white/80" : "text-stone-500"}">${label}</p><p class="font-semibold ${dark ? "" : "text-stone-900"}">${value}</p></div>`;

/** Why there is no score, in plain words. */
function notScored(d) {
  if (stopped(d)) return "The application stopped at the core banking check, which comes before scoring.";
  if (d.verification && !d.verification.data_reliable) return "The eCIB report is missing or could not be trusted, so a score would be misleading.";
  if (d.policy_result?.outcome === "DECLINE") return "A policy rule declined the application, and that check comes before scoring.";
  return "The scoring model was not available.";
}
let scale;  // band cut-offs on the points scale, from the server's config
async function loadScale() {
  const { score_bands: { bands }, scorecard: { offset, factor } } = (await api("/api/v1/config")).config;
  const cut = (p) => offset + factor * Math.log((1 - p) / p);
  const list = bands.map((b) => ({ ...b, from: b.max_pd < 1 ? cut(b.max_pd) : null })).reverse();  // worst first
  const cuts = list.map((b) => b.from).filter((x) => x != null);
  return { list, min: Math.floor((cuts[0] - 30) / 50) * 50, max: Math.ceil((cuts.at(-1) + 60) / 50) * 50 };
}
async function showCreditScore(d) {
  if (!d.score) {
    $("credit-score").innerHTML = `<h2>Credit score</h2><p class="text-2xl font-semibold text-stone-900">Not scored</p><p class="text-sm mt-1">${notScored(d)}</p>`;
    return;
  }
  scale ??= await loadScale();
  const { list, min, max } = scale, s = d.score, at = (x) => 100 * (Math.min(max, Math.max(min, x)) - min) / (max - min);
  const colours = ["bg-red-700", "bg-orange-500", "bg-amber-400", "bg-lime-500", "bg-emerald-600"];
  const segments = list.map((b, i) => {
    const from = at(b.from ?? min), to = at(list[i + 1]?.from ?? max);
    return `<div style="width:${to - from}%"><div class="h-3 ${colours[i] ?? "bg-stone-400"}"></div>
      <div class="text-xs mt-1.5 ${b.name === s.band ? "font-semibold text-stone-900" : "text-stone-600"}">${esc(b.name)}<span class="block">${b.from == null ? min : Math.round(b.from)}</span></div></div>`;
  }).join("");
  $("credit-score").innerHTML = `<div class="grid gap-6 md:grid-cols-[14rem_1fr] items-center">
    <div><h2>Credit score</h2><p class="text-6xl font-semibold text-stone-900 -mt-1">${Math.round(s.score)}</p>
      <p class="text-sm mt-2"><strong class="text-stone-900">Band ${esc(s.band)}</strong>, ${esc((list.find((b) => b.name === s.band)?.label ?? "").toLowerCase())}</p></div>
    <div><div class="relative pt-4"><div class="absolute top-0 -translate-x-1/2 text-stone-900 text-sm leading-none" style="left:${at(s.score)}%" aria-hidden="true">&#9660;</div>
      <div class="flex gap-0.5">${segments}</div></div>
      <p class="text-sm mt-3">Higher is better. This score means about a ${pct(s.pd)} chance of default within 12 months.</p></div></div>`;
}
function showDecision(d) {
  const [title, colour] = OUTCOMES[d.decision], amount = d.approved_amount ?? d.indicative_amount;
  $("decision").innerHTML = `<div class="rounded-lg ${colour} text-white p-6">
    <div class="flex flex-wrap justify-between gap-6"><div><h2 class="text-2xl font-semibold">${title}</h2>
      ${amount ? `<p class="text-4xl font-semibold mt-2">${pkr(amount)}</p>` : ""}
      ${d.approved_amount == null && amount ? `<p class="text-sm mt-1">Indicative only. This is what the limits would allow.</p>` : ""}</div>
    <div class="grid grid-cols-2 gap-x-10 gap-y-3 content-start text-sm">${stat("Requested", pkr(d.requested_amount), true)}${stat("Tenure", d.tenure + " months", true)}
      ${stat("Monthly installment", pkr(d.installment), true)}${stat("Rate", d.rate + "%", true)}</div></div>
    ${d.reason_codes.length ? `<ul class="mt-5 pt-4 border-t border-white/30 text-sm list-disc pl-5 grid gap-1">${d.reason_codes.map((c) => `<li>${reason(c)}</li>`).join("")}</ul>` : ""}
    ${stopped(d) ? `<p class="mt-3 text-sm">Stopped at the core banking check. Policy rules, credit score and limits were not run.</p>` : ""}
    ${d.suggested_products.length ? `<p class="mt-3 text-sm">A secured product may still be possible: ${d.suggested_products.map((x) => words(x).toLowerCase()).join(" or ")}.</p>` : ""}</div>`;
}
function showLimits(d) {
  if (stopped(d)) { $("limits").innerHTML = `<p class="text-sm">Not calculated. The application stopped at the core banking check.</p>`; return; }
  const names = { REQUESTED: "Requested", DBR_CAP: "Debt burden limit", R8_HEADROOM: "R-8 room left", PRODUCT_CAP: "Product maximum" };
  const top = Math.max(...Object.values(d.constraints), 1), amount = d.approved_amount ?? d.indicative_amount;
  const bars = Object.entries(d.constraints).map(([k, v]) => {
    const binding = k === d.binding_constraint;
    return `<div class="mb-3"><div class="flex justify-between text-sm ${binding ? "font-semibold text-stone-900" : ""}"><span>${names[k]}${binding && k !== "REQUESTED" ? " (sets the limit)" : ""}</span><span>${pkr(v)}</span></div>
      <div class="h-2 bg-stone-100 rounded-sm mt-1"><div class="h-2 rounded-sm ${binding ? "bg-emerald-800" : "bg-stone-400"}" style="width:${Math.max(0.5, 100 * v / top)}%"></div></div></div>`;
  }).join("");
  const { existing_pct: before, resulting_pct: after, cap_pct: cap } = d.dbr, scale = Math.max(cap * 1.5, before, after), at = (x) => 100 * x / scale;
  $("limits").innerHTML = `${bars}<h3 class="text-sm font-semibold text-stone-900 mt-6">Debt burden, share of income</h3>
    <div class="relative h-4 bg-stone-100 rounded-sm mt-2">
      <div class="absolute inset-y-0 left-0 bg-stone-500" style="width:${at(before)}%"></div>
      ${amount ? `<div class="absolute inset-y-0 bg-emerald-700" style="left:${at(before)}%;width:${at(after - before)}%"></div>` : ""}
      <div class="absolute -inset-y-1 w-0.5 bg-red-800" style="left:${at(cap)}%"></div></div>
    <div class="flex flex-wrap gap-x-5 gap-y-1 text-xs mt-2">
      <span><i class="inline-block w-2.5 h-2.5 bg-stone-500 mr-1"></i>Existing ${before}%</span>
      ${amount ? `<span><i class="inline-block w-2.5 h-2.5 bg-emerald-700 mr-1"></i>With this loan ${after}%</span>` : ""}
      <span><i class="inline-block w-0.5 h-2.5 bg-red-800 mr-1"></i>Limit ${cap}%</span></div>`;
}
function showScore(d) {
  if (!d.score) { $("score").innerHTML = `<p class="text-sm">${notScored(d)}</p>`; return; }
  const engines = [d.score, ...d.shadow_scores], s = d.score, top = Math.max(...s.reason_codes.map((r) => Math.abs(r.impact)), 0.01);
  const gap = Math.max(...engines.map((e) => Math.abs(e.band.charCodeAt(0) - s.band.charCodeAt(0))));
  $("score").innerHTML = `<div class="grid grid-cols-2 gap-4">${engines.map((e, i) => `<div><p class="text-xs text-stone-500">${i ? "Shadow, for comparison" : "Champion, used to decide"}</p>
      <p class="text-2xl font-semibold ${i ? "text-stone-500" : "text-stone-900"}">${Math.round(e.score)}</p><p class="text-sm">PD ${pct(e.pd)}, band ${esc(e.band)}, ${{ tabpfn: "TabPFN" }[e.engine_name] ?? words(e.engine_name)}</p></div>`).join("")}</div>
    <p class="text-xs text-stone-500 mt-2">PD is the chance of default within 12 months. ${engines.length < 2 ? "" : gap ? `<span class="text-amber-800">The models differ by ${gap} band${gap > 1 ? "s" : ""}.</span>` : "Both models give the same band."}</p>
    <h3 class="text-sm font-semibold text-stone-900 mt-5">What moved the score <span class="font-normal text-stone-500">${s.approximate ? "approximate" : "exact points"}</span></h3>
    <ul class="mt-2 text-sm">${s.reason_codes.map((r) => {
      const adverse = s.approximate ? r.impact > 0 : r.impact < 0, width = 50 * Math.abs(r.impact) / top;
      return `<li class="grid grid-cols-[1fr_6rem_5.5rem] items-center gap-3 py-1"><span>${s.approximate ? words(r.feature) : words(r.code)}</span>
        <span class="relative h-2.5 bg-stone-100"><span class="absolute inset-y-0 ${adverse ? "left-1/2 bg-red-700" : "right-1/2 bg-emerald-700"}" style="width:${width}%"></span></span>
        <span class="text-right ${adverse ? "text-red-800" : "text-emerald-800"}">${r.impact > 0 ? "+" : ""}${s.approximate ? r.impact.toFixed(2) + " pp" : r.impact + " pts"}</span></li>`;
    }).join("")}</ul><p class="text-xs text-stone-500 mt-2">Red raises risk, green lowers it.</p>`;
}
function showMemo(d) {
  $("memo").innerHTML = `<p>${esc(d.credit_memo)}</p><p class="text-xs text-stone-500 mt-2">${d.credit_memo_source === "llm" ? "Written by the LLM. Figures were checked against the decision." : "Standard template, because the LLM was unavailable or its text failed the figure check."}</p>`;
}
function showAudit(a) {
  $("audit").innerHTML = `<p class="text-xs text-stone-500 mb-2">Application ${esc(a.decision.application_id)}</p>` + a.audit_trail.map((e) =>
    `<details class="border-t border-stone-200 py-2.5"><summary class="cursor-pointer"><span class="inline-flex w-[calc(100%-1.5rem)] justify-between"><span>${words(e.stage)}</span><span class="text-stone-500">${e.duration_ms < 1 ? "under 1" : Math.round(e.duration_ms).toLocaleString("en-US")} ms</span></span></summary>
     <div class="grid md:grid-cols-2 gap-3 mt-2"><div class="min-w-0">Input<pre>${esc(JSON.stringify(e.input, null, 2))}</pre></div><div class="min-w-0">Output<pre>${esc(JSON.stringify(e.output, null, 2))}</pre></div></div></details>`).join("");
}

/* ---------- simulator ---------- */
let simTimer, simCall = 0;
function simulate() {
  $("cut-label").textContent = Number($("cut").value).toFixed(1) + "%";
  clearTimeout(simTimer);
  simTimer = setTimeout(async () => {
    const call = ++simCall;
    try {
      const r = await post("/api/v1/simulate/cutoff", { cutoff_pd: $("cut").value / 100, lgd: $("lgd").value / 100, annual_margin_pct: Number($("margin").value) });
      if (call !== simCall) return;  // a newer request is in flight
      const big = (label, value) => `<div><p class="text-sm">${label}</p><p class="text-2xl font-semibold text-stone-900">${value}</p></div>`;
      const m = (n) => `PKR ${(n / 1e6).toFixed(1)} m`;
      $("sim").innerHTML = big("Approval rate", pct(r.approval_rate, 1)) + big("Bad rate of approved", pct(r.bad_rate)) + big("Expected loss", m(r.expected_loss)) + big("Expected profit", m(r.expected_profit));
    } catch (err) { $("sim").textContent = err.message; }
  }, 120);
}
for (const id of ["cut", "lgd", "margin"]) $(id).oninput = simulate;

async function health() {
  try {
    const h = await api("/health"), [name, engine] = Object.entries(h.engines).find(([, e]) => e.role === "champion");
    const llm = h.llm.reachable ? "online" : h.llm.reachable === null ? "set up" : h.llm.error || "offline";
    $("health").textContent = `Risk model: ${name} ${engine.loaded ? "ready" : "NOT loaded"}. LLM: ${h.llm.provider} ${llm}. Synthetic data only.`;
  } catch { $("health").textContent = "The service is not responding."; }
}
renderSlots(); loadSamples(); simulate(); health();
