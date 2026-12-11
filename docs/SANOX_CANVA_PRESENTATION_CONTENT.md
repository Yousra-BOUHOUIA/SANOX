# SanoX — Canva presentation content (paste-ready)

**Link you shared:** https://canva.link/0aym00ls35sow6b  
**How to use:** Open the Canva design while logged in → create/rename slides → paste titles + bullets below.

Suggested length: **10–12 slides**. Keep one idea per slide.

---

## Slide 1 — Title
**Title:** SanoX / EL HAL  
**Subtitle:** Pre-consultation assistant for Algerian patients  
**Line:** Structured intake · Red-flag safety · French clinical brief for the doctor  
**Footer:** Local / open models · Darija · Arabizi · French

---

## Slide 2 — Problem
**Title:** The problem
- Busy clinics; doctors need structured history before the visit
- Patients speak **Darija / Arabizi / mixed French** — not clean medical French
- Safety: emergencies must be caught early
- Cloud APIs are often unsuitable (privacy, cost, offline clinics)

**Bottom line:** Need a **local**, dialect-aware pre-consultation system — not a chatbot that “diagnoses.”

---

## Slide 3 — What SanoX is / is not
**Title:** Product scope
| SanoX does | SanoX does not |
|---|---|
| Ask guided clinical questions | Diagnose or prescribe |
| Build a structured patient record | Replace the doctor |
| Produce a French brief for the doctor | Answer medical questions itself |
| Escalate / flag emergencies | Invent missing clinical facts |

**Tagline:** Pre-consultation assistant, not a diagnostic AI.

---

## Slide 4 — Architecture (hero diagram)
**Title:** Refined architecture
```
Patient text
   → Rules (emergency lexicon)     [highest priority]
   → SIAZ (DziriBERT stop/continue)
   → Policy (next clinical slot)   [code — not the LLM]
   → Qwen 2.5-7B + QLoRA           [phrase + extract]
   → Verifier (evidence must be in the answer)
   → Assembled record + summary_fr
```
**One sentence:** The LLM phrases and extracts; **Policy chooses the slot**; **Rules/SIAZ own safety stops**.

---

## Slide 5 — Why this architecture
**Title:** Design choices
- **Rules first:** hard red-flag / emergency stop
- **SIAZ:** understands Darija dialogue acts (continue / escalate / complete / abandon)
- **Policy:** deterministic slot store — no re-asking answered / unknown / refused
- **Qwen QLoRA:** Task 1 question phrasing · Task 2 extraction · Task 3 French summary
- **Verifier:** drop unsupported quotes (incl. Arabizi spelling folds like 7ema ≈ hemma)
- **FAISS:** optional ablation only — not core

---

## Slide 6 — Models & stack
**Title:** What we used
- **LLM:** Qwen2.5-7B-Instruct + **QLoRA** (4-bit NF4)
- **SIAZ:** DziriBERT fine-tuned checkpoint (`siaz_v41`)
- **Runtime:** HPC GPU (~47 GB MIG), local open weights
- **Data:** ~1.5k synthetic/reviewed consultations (train / val / test)
- **Schema:** patient_record_schema 1.0.0 + interview config by specialty

---

## Slide 7 — End-to-end flow
**Title:** One consultation turn
1. Controller: Rules then SIAZ → stop or continue  
2. If continue: Policy picks next field from legal pool  
3. Qwen phrases **that** question  
4. Patient answers (live) or ReplayPatient (eval)  
5. Qwen extracts JSON + evidence span  
6. Verifier keeps only supported values  
7. Loop until complete / escalate / incomplete  
8. Task 3 → `summary_fr` → French doctor report  

---

## Slide 8 — Evaluation
**Title:** How we measure
**Clinical / model**
- Emergency recall · false escalation · premature completion · mean turns  
- Closing accuracy · extraction P/R/F1 · verbatim / unsupported rate  

**Data quality (separate)**
- Conversation / summary / full-record schema validity  
- Profile “data debt” ≠ model failure  

**Gates (targets):** recall ≥ 0.85 · false esc ≤ 0.20 · premature ≤ 0.05 · mean turns ≤ 12  

**Honest note:** Smoke E2E (n=3) only validated the path; full ~72-consult run is the claimable eval.

---

## Slide 9 — Data quality work
**Title:** Dataset hardening
- Schema/profile normalization (FR codes → EN enums; originals preserved)
- Stale extract repair after Arabizi rewrites
- Red-flag vs escalation **audit** (inconsistencies quarantined for clinicians)
- v2.0 migration tree (originals kept; clinician review sheet)

**Principle:** Never invent clinical labels; never auto `red_flag=reported` ⇒ `escalated`.

---

## Slide 10 — Interactive demo
**Title:** Live pre-consultation
- Same stack as evaluation (FT Qwen + SIAZ + Policy + Verifier)
- Editable patient profile as **read-only** context
- You answer as the patient → system continues / completes / escalates
- Output: transcript · structured record · `summary_fr` · French report  

*(Optional live screenshot from localhost doctor / patient UI)*

---

## Slide 11 — Results & status
**Title:** Where we are
**Done**
- Refined architecture implemented & packaged (`sanox_run_v3`)
- Qwen QLoRA smoke fine-tune + adapter saved
- SIAZ checkpoint reused; interactive path + inline safety/question/summary fixes
- Architecture + data handoff docs for the team  

**In progress / next**
- Full ~72 E2E with post-fix stack → report metrics  
- Clinician adjudication of RF/escalation queue  
- Demo recording / portal integration polish  

---

## Slide 12 — Takeaways
**Title:** Key messages
1. **Architecture > bigger LLM** for safety and control  
2. **Policy owns the agenda**; LLM owns language  
3. **Evidence verifier** blocks fabricated extracts  
4. **Local open stack** fit for Maghreb clinical context  
5. **Data quality + clinician review** before safety-critical claims  

**Closing line:** SanoX prepares the visit — the doctor decides.

---

## Optional speaker notes (short)
- Slide 4: Draw the pipeline left→right; emphasize Rules above SIAZ above Policy.  
- Slide 5: “We stopped letting the LLM choose the next question.”  
- Slide 8: Separate schema % from emergency recall — audience often confuses them.  
- Slide 9: Show one inconsistency example only if asked (don’t overclaim clinical validity).

---

## Visual tips for Canva
- One accent color (clinical teal/blue) — avoid purple AI clichés  
- Prefer a single architecture diagram on slide 4  
- No dense tables except slide 3 and 8  
- Brand **SanoX** large on the title slide  
