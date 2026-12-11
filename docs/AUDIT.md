# SanoX — interface audit (December 2026)

How each part of the target journey stood before this pass, and what was done. "Verified" means checked in the running
app (browser, phone-sized screen) or by an automated test, never only read in the code.

Legend: **Done** already complete · **Added** built in this pass · **Partial** works with a stated limit · **Not built**

## Patient

| Feature | Before | Now | How it was verified |
|---|---|---|---|
| One clinic QR / link, no identity in it | Done | Done | browser |
| Sign-up: name, sex, birth date, phone, one question per screen, then straight into the medical file | Done | Done; sign-in by phone number only (no code), rate-limited | browser (phone size), `test_phone_number_signs_in_and_unknown_numbers_are_rate_limited` |
| Design system (one font, type scale, tokens, components) across both apps | Done | `docs/DESIGN.md`; IBM Plex Sans Arabic in both apps | browser, phone and desktop sizes |
| Sign-in: remembered phone → code only; other phone → phone + code; rate limit | Done | Done | tests |
| Health profile, one question per screen, tap answers, "other", skip, review, edit one answer | Done (12 steps) | Added previous diagnoses, vaccinations, alcohol, pregnancies, births, delivery mode, miscarriages, contraception (19 steps for women, 12 for men) | tests (schema-valid output) + browser |
| Profile questions come from the record schema's `patient` blocks | Done | Done | `profile_form.py` maps each step to a schema block |
| Home: who is my doctor / what to do / where my visit stands | Partial (doctor list only) | Added today's visit card (doctor, specialty, status, doctor's review, continue or see answers) | browser |
| Consultation history | Not built | Added list + read-only detail with the patient's own answers | tests + browser |
| Interview: tap answers, write own, don't know, refuse, skip, correct last answer | Done | Done | tests + browser |
| Leave and resume | Done (same day, same doctor) | Done, and the home screen now offers "continue where you stopped" | browser |
| Completion: waiting room with doctor and queue position | Done | Done, plus a link back home | browser |
| Statuses not started / in progress / completed / incomplete / escalated / abandoned | Partial (only inside the visit) | Shown on home and history; doctor's review (unread / read / validated) shown on a separate line | tests + browser |
| Escalation wording | Done (calm, call 14 / reception) | Done | — |

## Doctor

| Feature | Before | Now | How it was verified |
|---|---|---|---|
| Individual accounts, sessions, logout | Done | Done | tests |
| Server-side access: only assigned patients, others get 404 | Done | Done | tests + API check (other doctor → 404) |
| Home: waiting room, call next | Done | Done | — |
| Home counts (patients, unread, to sign, escalated, incomplete) from real data | Not built | Added, each count opens the matching list | browser |
| Consultation list: search | Done | Done, also by patient name and patient number | tests |
| Filters | Partial (all / unread / to sign) | Added signed, escalated, incomplete, interrupted: interview end and doctor review kept as separate filters | tests |
| My patients list + patient file (declared profile, all consultations with this doctor) | API only | Added both screens | browser |
| Brief: patient name, age, date of birth, patient number | Done | Done | browser (by the user) |
| Brief per specialty (sections ranked by specialty, from `report_generator.py`) | Done | Done | tests |
| Edit, autosave, undo, sign, reopen, versions, PDF | Done | Done | tests |
| AI text vs patient words vs doctor edits | Done ("synthèse à vérifier", "motif corrigé par vous", original kept) | Done | — |
| Original answers panel (verbatim, refused / skipped, waiting-room messages, audited) | Done | Done | API check |
| Missing / unanswered questions | Done ("Couverture de l'entretien") | Done | — |
| Interview completed ≠ brief validated | Done | Done, also on the patient side | tests |

## Shared

| Feature | Status |
|---|---|
| One API, one JSON store, two separate web apps | Done |
| A finished consultation keeps the profile as it was that day (`records/<id>.json`) | Done |
| Patient sees the doctor's progress (read / validated) live from the same data | Added, tested |
| Engine guard: time limits, retries, schema checks, verbatim answers, failure logs | Done |

## Limits that remain

- The doctor's screens were checked in the browser with a test account, "Dr Test Gastro" (gastro-enterology),
  added to `server/var/demo_accounts.json`; the test visit WI-0110 was reassigned to him.
- A brief counts as read only when the doctor presses "Marquer comme lu" (opening it is not enough), so the patient's
  "the doctor read it" appears at that moment.
- The patient's history shows consultations started from an account. Older consultations made through the former
  per-patient QR codes have no account and do not appear.
- "Continue" works for today's unfinished visit with the same doctor. A visit left unfinished on another day is
  shown as not finished and cannot be resumed.
- No notifications (SMS, push). The patient sees the doctor's progress when they open the app.
- No appointment booking, no voice recording or transcription (Phase 2, not started).
- Allergy reactions and medicine doses are not asked in the profile (optional in the schema).
- No frontend unit tests: the web apps are checked with TypeScript and in the browser; the API has 100 tests.

## Screenshots

`docs/screenshots/`: sign-up, a profile question, home before and after a visit, interview, resume, waiting room,
visit detail; doctor home with counts, patients list, patient file, brief header. All with the made-up test patient
"Nadia Essai".
