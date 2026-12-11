# SanoX — one backend, two applications

```
 patient's phone                         doctor's computer
 patient_app/web  (Next.js, :3200)        doctor_portal/web  (Next.js, :3100)
          \                                  /
           \  /api/*  (each app proxies)    /
            ------->  SanoX API  (:8000)  <--
                      server/sanox_server   one FastAPI process
                      server/sanox_core     storage, accounts, access rules
                      server/var/data/      JSON files (the only storage)
```

The two web apps are separate programs with separate interfaces. Neither reads files: everything goes through the
API, which checks who is asking on every request.

SanoX prepares a consultation. It does not diagnose, does not treat, and is not cleared for real patients. All
data used here is synthetic.

## Run it (development)

Python 3.12 and Node 20+. From the repository root, in three terminals:

```powershell
pip install -r server/requirements.txt
```

```powershell
Copy-Item server/.env.example server/.env
```

```powershell
cd server; python -m sanox_server.seed; cd ..
```

It creates a reception account, 14 doctors (two cardiologists and two general practitioners, so that "same
specialty, different doctor" can be tried) and synthetic waiting rooms from `data/train.json` and
`data/validation.json`. The generated passwords are written to `server/var/demo_accounts.json` only (git-ignored).

```powershell
python -m uvicorn sanox_server.app:app --app-dir server --host 127.0.0.1 --port 8000
```

```powershell
npm --prefix patient_app/web run dev
```

```powershell
npm --prefix doctor_portal/web run dev
```

- Patient: <http://localhost:3200> (what the clinic QR opens). The poster to print is <http://localhost:3200/affiche>.
- Doctor: <http://localhost:3100>, with a doctor account from `demo_accounts.json`.
- Health: <http://127.0.0.1:8000/api/health> · API reference: <http://127.0.0.1:8000/api/docs>.

Start again from an empty data folder: `python -m sanox_server.seed --reset` (asks for confirmation, and refuses
to delete a folder that is not a SanoX data folder).

## The patient's path

1. **One QR code** on the waiting-room wall opens `/`. It identifies nobody.
2. **First visit**: the patient creates their medical file, one question per screen: name, sex, date of birth and
   phone number (`/inscription`), then straight on into the medical
   profile, one question per screen (`/dossier`): chronic diseases, daily medicines, allergies, surgeries,
   hospital stays, specialist follow-up, family history, tobacco, activity and, for women, cycle and pregnancy.
   The patient taps the usual answers (Darija, with the French medical term underneath) or writes another one.
3. **Next visits**: the phone remembers the patient (HttpOnly cookie): one tap to continue. On another phone: the
   phone number alone. The profile is reviewed in one screen ("كلش صحيح" or "بدّل").
4. **Today's doctor** (`/visite`): the patient picks the doctor they came to see. Their usual doctor is listed first.
5. **Consent, then the interview** (`/consultation`): SanoX asks; each question comes with suggested answers to
   tap, plus "write my own", "I don't know", "I'd rather not say" and "skip". The phone never decides the next
   question or when to stop: the server does.
6. **Home and history** (`/visite`, `/mes-visites/{id}`): today's visit with its status and the next step
   (continue, or see my answers), then past visits. The doctor's progress (read, validated) is shown on its own
   line: a finished interview is not a validated brief.
7. **Waiting room**: queue position for *that* doctor, the doctor's name, and a channel to add something.

What the doctor receives is the schema record: the patient's profile (`patient`), the interview
(`conversation`, with every answer verbatim) and, when one passed the checks, the French summary (`summary_fr`).

## Who sees what

| Rule | Where it is enforced |
|---|---|
| A consultation is assigned to one doctor when it starts: the one the patient chose; otherwise their usual doctor of that specialty; otherwise the least loaded doctor of the specialty; otherwise *unassigned* (`SANOX_ASSIGNMENT=manual` turns the automatic steps off) | `sanox_core/care.py` `choose_doctor`, `assign` |
| Assigning adds the doctor ↔ patient link (the doctor's "patients") | `care.link` |
| A doctor reads a consultation only if it is assigned to them, a patient only if linked to them; anything else is answered **404**, like an unknown id | every route in `doctor_portal/backend/sanox_doctor/api.py` (`own`, `doctor_can_read_patient`) |
| Reception can reassign; the history is kept and audited | `POST /api/staff/sessions/{id}/assign` |
| Reception sees where a patient is, never what they said | `GET /api/staff/sessions/{id}` |
| Roles are separate: a doctor session does not open reception routes and the reverse | cookies `sanox_doctor`, `sanox_staff`, `sanox_account` (patient), `sanox_patient` (one consultation) |

## Storage (JSON only)

Everything is under `SANOX_DATA_DIR` (default `server/var/data`):

| File | Holds |
|---|---|
| `meta.json` | storage version |
| `users.json` | doctor and reception accounts (PBKDF2 password hashes) |
| `auth_sessions.json` | staff sessions, by SHA-256 of the token |
| `patient_accounts.json` | patient sign-in: hashed phone, hashed code, remembered phones (hashed), profile-form answers |
| `patient_sessions.json` | patient sessions, by SHA-256 of the token |
| `patients.json` | the schema `patient` object of each patient |
| `care_team.json` | doctor ↔ patient links |
| `consultations.json` | each consultation's state, queue position, ticket, record id |
| `assignments.json` | consultation → doctor, status, history |
| `interviews/<consultation>.json` | the live interview: exchanges and waiting-room messages |
| `records/<record_id>.json` | the finished schema record, unchanged by the doctor |
| `reviews/<record_id>.json` | the doctor's edits and signed versions |
| `preferences.json`, `counters.json` | doctor preferences, id counters |
| `audit.jsonl` | who did what to which id (no names, no answers, no clinical text) |
| `backups/<time>/` | copies made by `JsonStore.backup()` (the seed makes one) |

Patient and interview stay separate as in the schema: the record links them by `meta.record_id` and
`patient.patient_id`; there is no `patient_id` in the interview part.

How the files are kept safe (`sanox_core/jsonstore.py`):

- every change goes through a transaction holding a thread lock and a lock file shared by all processes;
- writes go to a temporary file, are flushed to disk, then renamed over the old file (atomic);
- a `.generation` marker tells other processes to drop their read cache;
- each file type is validated before it is written (`users.json`, `consultations.json`, `records/`), and
  identifiers used in file names are checked so a path cannot leave the data folder;
- a file that cannot be read is replaced by its newest readable backup (the damaged copy is kept next to it); with
  no readable backup the API answers 503 rather than starting from an empty file;
- a failed transaction writes nothing.

Limit: a transaction that changes several files writes them one after another; a crash in between can leave the
first ones written. Files are written in an order where that is harmless (record before the index pointing to it).
Moving to a database means reimplementing `jsonstore.py` and the small repository classes
(`sanox_patient/store.py`, `sanox_doctor/store.py`, `sanox_core/care.py`); the services do not change.

## API

Interactive reference: `/api/docs`. Main routes:

| Who | Route |
|---|---|
| anyone | `GET /api/health`, `GET /api/clinic` |
| patient account | `POST /api/account/register`, `POST /api/account/login`, `GET /api/account/remembered`, `GET /api/account`, `PUT /api/account/profile/{step}`, `POST /api/account/visit`, `GET /api/account/consultations`, `GET /api/account/consultations/{id}`, `POST /api/account/logout` |
| patient, in a consultation | `GET /api/session`, `POST /api/session/consent`, `POST /api/interview/answer`, `/revise`, `/retry`, `/stop`, `POST /api/messages` |
| doctor | `POST /api/auth/login`, `/logout`, `GET /api/me`, `GET /api/queue`, `POST /api/queue/call-next`, `GET /api/consultations`, `GET /api/patients`, `GET /api/patients/{id}`, `GET /api/reports/{id}`, `GET /api/reports/{id}/interview`, review, sign, reopen, versions, PDF |
| reception | `POST /api/staff/login`, `GET /api/staff/sessions`, `POST /api/staff/sessions/{id}/assign`, `.../called`, `GET /api/staff/doctors`, `GET /api/staff/patients` |
| another system | `POST /api/records` with `X-Sanox-Ingest-Key` |

Errors are JSON, `{"detail": {"code", "message"}}` on the patient side and `{"detail": "..."}` on the doctor
side, with 401 (not signed in), 403 (wrong role), 404 (absent or not yours), 409 (conflict), 422 (invalid),
423 (signed), 429 (too many attempts), 503 (engine or storage unavailable).

## The model side

The interview engine contract is `patient_app/backend/sanox_patient/engine.py`: `next_step` (next question or
closing), `read_answer` (structured answer, the patient's text kept verbatim), `close`, `summarize`, `progress`,
`route_message` (waiting-room messages). Two implementations:

- `dev`: the rules of `configs/` through `src/system1_router.py`. Deterministic, no model, for synthetic use only.
- `pipeline`: the place for the future SIAZ / Gemma wiring. Today every call raises `EngineUnavailable`: the
  patient sees "try again", answers stay saved, nothing is invented, nothing is marked completed.

The French summary and the queue headline go through `doctor_portal/backend/sanox_doctor/gemma.py` (Ollama).
Without it, or when its output fails the checks, the brief shows "synthèse en attente".

### The guard every engine runs behind

The server never calls an engine directly: `sanox_patient/providers.py` wraps it in `GuardedEngine`.

| Engine call | What it must return | Checked by the guard |
|---|---|---|
| `next_step` — next question, or stop | `{"question": …}` or `{"closing": …}`, never both | schema `question` / `closing` |
| `read_answer` — extraction | schema `answer` | schema, and `answer.text` must be exactly what the patient wrote |
| `close` — the patient stopped or left | schema `closing` of the type asked | schema, same type |
| `summarize` — French summary | schema `summary_fr` | schema (then the doctor side checks it again before showing it) |
| `progress` | `{answered, planned}` | integers |
| `route_message` — waiting-room message | `practical` (with a topic the clinic offers) or `for_doctor` | kind and topic |

Triage and escalation are part of `next_step`: an escalation is a `closing` of type `escalated` with its reason.

- Time limit per call: `SANOX_ENGINE_TIMEOUT` seconds (summaries get three times as long).
- Retries: `SANOX_ENGINE_RETRIES`, only after a time-out or a connection error. Output that fails a check is
  never retried and never repaired.
- Every failure is one JSON log line (`"logger": "sanox.engine"`) with the call, engine, attempt, duration and
  reason, never the patient's words.
- Every failure reaches the service as `EngineUnavailable`: "try again" for the patient, answers kept, the
  consultation never marked completed. There is no canned fallback content.

**Connecting SIAZ / Gemma later:** implement the six methods of `InterviewEngine` in `pipeline_engine.py`
(model clients, prompts, parsing), set `SANOX_INTERVIEW_ENGINE=pipeline`, and keep the guard as it is. The tests in
`server/tests/test_engine_guard.py` show what an engine must pass.

Suggested answers (`sanox_patient/choices.py`) are shortcuts only: the tapped label becomes the answer text and is
read exactly like a typed answer.

## Tests

```powershell
python -m pytest server/tests -q
```

```powershell
cd patient_app/backend; python -m pytest -q; cd ../..
```

```powershell
cd doctor_portal/backend; python -m pytest -q; cd ../..
```

`server/tests` runs the real API: sign-in, wrong password, logout, expired session, rate limits, roles, the full
"patient → right doctor → other doctors denied" scenario, returning patients, reassignment, unassigned specialty,
engine unavailable, storage recovery, validation, rollback and concurrent writers; `test_engine_guard.py` covers
time limits, retries, malformed outputs, the verbatim answer rule and log content.

## Known limits

- Sign-in is by phone number alone. Anyone who knows a patient's number can open that patient's profile and visits.
  Unknown numbers are rate-limited per caller (5 per 15 minutes), but the real protection, a one-time code by SMS,
  is not built. Not for real patient data as is.
- No HTTPS in development: set `SANOX_SECURE_COOKIES=1` behind TLS.
- JSON files suit one clinic and a modest volume; there is no full-text index.
- The reception API exists but has no screen any more; the doctor calls patients in from their queue.
- Not deployed for real patients; no claim of regulatory compliance.
