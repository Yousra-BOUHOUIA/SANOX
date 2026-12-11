# SanoX — patient application (development build)

> **Now served by the single SanoX API.** The backend code in this folder is mounted by `server/sanox_server` on port 8000, on the shared JSON storage. Run instructions, storage layout and access rules: [server/README.md](../server/README.md). The per-patient QR codes and the reception desk described further down were replaced by one clinic QR, patient accounts and a profile the patient fills in once (see "The patient's path" there).

The patient scans a QR code at the clinic and does the pre-consultation interview on their phone: welcome, consent,
identity, then a short conversation. **Every screen is in Darija (Arabic script, right-to-left).** The patient can
answer however they write: Darija in Arabic script, Arabizi, French or Arabic. Answers are never translated. The
interview is saved as a record that follows `schemas/patient_record_schema.json` (1.0.0), ready for the doctor portal.

> **Development only.** The questions come from a development adapter that runs on synthetic data. Do not use this build
> with real patients. `configs/clinical_interview_config.json` is still `provisional`, and clinical review is required
> before any real use.

```
patient_app/
  backend/   FastAPI + SQLite  (port 8200)
  web/       Next.js 16, mobile-first (port 3200)
```

## Install and run

Requirements: Python 3.11+ and Node 20+.

```powershell
pip install -r patient_app/backend/requirements.txt
```

```powershell
npm --prefix patient_app/web install
```

Configure the backend: copy `patient_app/backend/.env.example` to `.env` in the same folder and set at least the
following. Real environment variables take precedence over `.env`, and `.env` is gitignored.

| Variable | Default | Meaning |
|---|---|---|
| `SANOX_INTERVIEW_ENGINE` | `pipeline` | `dev` = development adapter (synthetic). `pipeline` = final engine, **not connected yet** (answers 503). |
| `SANOX_STAFF_KEY` | empty | Turns on the staff endpoints and the `/accueil` page. Empty = they answer 404. |
| `SANOX_PUBLIC_URL` | `http://localhost:3200` | Used to build the QR links. |
| `SANOX_QR_TTL_MIN` | 240 | A QR code must be scanned within this time. |
| `SANOX_ABANDON_MIN` | 30 | Idle time after which an interview is closed as `abandoned`. |
| `SANOX_SESSION_TTL_MIN` | 480 | Lifetime of the phone's session cookie. |
| `SANOX_SECURE_COOKIES` | 0 | Set to 1 behind HTTPS. |
| `SANOX_PATIENT_DATA` | `backend/var` | Folder of the SQLite database. |
| `SANOX_CLINIC_SHEET` | empty | JSON file with the clinic's practical answers (payment, hours, documents). Empty = every waiting-room message goes to the doctor. Example: `backend/clinic_sheet.example.json`. |
| `SANOX_MINUTES_PER_PATIENT` | `10-20` | Wait estimate per patient ahead, in minutes (min-max). |
| `SANOX_PATIENT_API_URL` (web) | `http://127.0.0.1:8200` | Where the web app forwards `/api`. |

Start both servers from the SANOX root (they are also in `.claude/launch.json` as `patient-api` and `patient-web`):

```powershell
python -m uvicorn sanox_patient.app:app --app-dir patient_app/backend --host 127.0.0.1 --port 8200
```

```powershell
npm --prefix patient_app/web run dev
```

### Development QR codes

There are two ways to create a test consultation:

- **Reception desk:** open `http://localhost:3200/accueil` and enter the `SANOX_STAFF_KEY` as the access code. The key stays in the
  tab's memory and is never stored. Pick the consultation and *Patient connu* (synthetic profile) or
  *Nouveau patient* (identity form), then *Générer le code*. *Montrer au patient* turns the screen into a full-page code
  for the patient; *Ouvrir ici* opens the patient side on the same computer. The list on the left follows the day and
  *Appeler* calls a waiting patient in; a patient flagged by SanoX stays at the top until *Pris en charge*.
- **Command line:** from `patient_app/backend`, run the command below. It prints the link. Add `--no-profile` to test
  the identity form.

  ```powershell
  python -m sanox_patient.new_session --category cardiology
  ```

To test on a real phone on the same Wi-Fi, set `SANOX_PUBLIC_URL=http://<PC IP>:3200` and start Next with
`-H 0.0.0.0`.

The *synthetic profile* is a patient record taken from `data/train.json`. Only the profiles that pass the patient
schema are used: 488 of 940 do; the others fail the schema in the dataset itself. No other dataset is read: not the
test or validation sets, and nothing in the forbidden folders.

### Look and text

- **Screens:** the conversation is in Darija only; the French/Darija switch was removed. The specialty in the header
  is the French label from the config (*Cardiologie*, *Neurologie*…), as in the SanoX app. The `/accueil` reception
  page is for staff and stays in French.
- **Brand:** the SanoX wordmark in the header, and the swan mark (`web/public/brand/swan.png`, cut from the SanoX
  icon) on the welcome screen and on the loading screen, where it fades in and out gently.
- **Fonts:** SanoX's own voice (titles and questions) is set in Noto Naskh Arabic, like a note written by the clinic.
  The interface and the patient's answers use Noto Sans Arabic, which also covers Latin, so Arabizi and French
  answers keep the same rhythm.
- **Layout:** white page; a 24 px margin everywhere; content from the top and actions at the bottom; hairline
  dividers instead of cards. The interview and the waiting room are a chat: SanoX speaks in white bubbles with its swan
  avatar on the reading side, the patient's own words are indigo bubbles on the other side, on a softly tinted
  background. The message box is one rounded field with the send button inside it; new messages settle in with a
  short 180 ms movement (off when the phone asks for reduced motion).
- **Emergency:** a slim red line with a phone icon sits under the message box during the interview and in the waiting
  room: "استعجال؟ ما تستعملش SanoX، عيّط لـ 14". 14 is the Protection civile. The welcome screen and the urgent
  closing offer both ways and the patient chooses: call 14 (a `tel:14` link) or go to reception.
- **No test banner on screen:** the patient screens do not say "development build". The API still reports it
  (`GET /api/health` → `development: true`), and this README is the warning.
- **Sizes:** body text 15 px with an Arabic line height of 1.8; titles 26 px Naskh; the answer box stays at 16 px so
  iPhones do not zoom when it is tapped; touch targets stay 44–48 px.

## How it works

### Session lifecycle

```
QR created ──scan──▶ welcome ──▶ consent ──accept──▶ identity ──▶ interview ──▶ closed
   │                              │decline             │not me           │        completed | escalated
   ▼ not scanned in 4 h           ▼                    ▼                 │        incomplete | abandoned
 qr_expired                    declined           wrong_patient          ▼ idle, no answer yet
                                                                       expired
```

- **QR token:** 32 random bytes, stored only as a SHA-256 hash. It can be used once. Scanning it again on the same
  phone resumes the session; on another phone it gives `qr_used`.
- **Phone session:** an HttpOnly, SameSite=Lax cookie (`<session id>.<secret>`), with the secret stored hashed.
  Nothing sensitive is kept in `localStorage`. Refreshing or reopening the page returns to the exact same point.
- **Closing:** the closing type is never collapsed into another one:
  - `completed` and `escalated` are decided by the engine;
  - `incomplete` is used when the patient presses *Arrêter* (`patient_discontinued`), refuses twice
    (`patient_refused`), or reaches the turn limit (`time_limit`);
  - `abandoned` is set by the server after `SANOX_ABANDON_MIN` of inactivity.
  - Closing the page **never** completes an interview.
- **Answers:** saved verbatim, in whatever script the patient used. The status is one of answered, `refused` (*Je
  préfère ne pas répondre*) or `skipped` (*Passer*). *Je ne sais pas* is an answer, read as `unknown`. Only the latest
  answer can be corrected. Each message carries a `client_msg_id`, so a resend after a lost connection is recorded once.
- **The frontend decides nothing clinical:** the next question and when to stop always come from the server. The phone
  receives only display text: no field names, no extracted values, no summary.

### Backend modules (`backend/sanox_patient/`)

| File | Role |
|---|---|
| `engine.py` | `InterviewEngine` contract (`next_step`, `read_answer`, `close`, `summarize`, `progress`) and `make_engine`. |
| `dev_engine.py` | **Development adapter.** Uses the project's `ClinicalSystem1Router` (warning-sign lexicon, priority fields, dialogue state) and fixed question templates. Not a clinical model. |
| `pipeline_engine.py` | Placeholder for the final engine. Every call raises `EngineUnavailable`. The docstring maps each method to the existing code (`ConversationController`, Gemma tasks 1–3, `build_schema_valid_closing`). |
| `service.py` | State machine, QR and cookie checks, idempotency, expiry and abandonment (`sweep`), building and validating the record. |
| `records.py` | Schema loading, profile validation and completion, synthetic profiles, conversation language, `build_record`. |
| `store.py` | SQLite (WAL): `sessions`, `exchanges`, `record_ids`. |
| `api.py` | HTTP routes. Errors are returned as `{"detail": {"code", "message"}}`. |

### API

Patient side (cookie):

| Route | Body | Notes |
|---|---|---|
| `POST /api/entry` | `{token}` | Uses the QR code and sets the cookie. Errors: `qr_invalid` 404, `qr_used` 409, `qr_expired` 410. |
| `GET /api/session` | — | Patient-safe view (state, questions and answers so far, closing text). 401 `no_session`. |
| `POST /api/session/consent` | `{accept, version}` | 409 `consent_outdated` if the version changed. |
| `POST /api/session/identity` | `{confirm}` \| `{not_me}` \| `{full_name, sex, age, female_profile?}` | The form is validated against the schema's `patient` part. |
| `POST /api/interview/answer` | `{client_msg_id, text, action: answer\|refuse\|skip}` | Max 2000 characters. Duplicate messages are ignored. |
| `POST /api/interview/revise` | `{n, client_msg_id, text}` | Latest answer only, otherwise 409 `revise_not_allowed`. |
| `POST /api/interview/retry` | — | Asks the engine again after a 503 `interview_unavailable`. |
| `POST /api/interview/stop` | — | Closes as `incomplete` / `patient_discontinued`. |
| `POST /api/messages` | `{client_msg_id, text}` | Waiting room. Open after `completed`, `incomplete` or `abandoned`; 409 `messages_closed` after `escalated`. Duplicate messages are ignored. Returns the session view with `waiting` and `messages`. |

Staff side (`X-Sanox-Staff-Key` header). This is the interface the doctor portal or the clinic system will call:

| Route | Notes |
|---|---|
| `GET /api/staff/categories` | The 12 specialties and their French labels. |
| `POST /api/staff/sessions` | `{category, profile: "synthetic" \| <patient object> \| null, consent_reference?}`. Returns `{session_id, token, path, url, expires_at}`. |
| `GET /api/staff/sessions` | Today's arrivals in order: name and age from the record, specialty, state, closing type, `called_at`, number of questions for the doctor. Feeds the reception desk. |
| `GET /api/staff/sessions/{id}` | State, schema-valid `record`, `record_valid`, `record_errors`, `called_at`, and the waiting-room `messages`. |
| `POST /api/staff/sessions/{id}/called` | Marks the patient as called in; their phone shows "your turn" at the next refresh. |

### Waiting room

After the interview the phone shows the queue and lets the patient add something or ask a question. SanoX does not
answer medical questions: it only collects them for the doctor.

- **Queue:** patients of the same specialty who arrived earlier the same day and have not been called in yet (sessions
  that were declined, for the wrong patient or expired are not counted). The estimate is that number times
  `SANOX_MINUTES_PER_PATIENT`. Patients are seen in order of arrival. The phone refreshes every 20 seconds.
- **Messages:** the engine sorts each message with `route_message`:
  - a practical question (payment, hours, documents) with no medical word in it is answered with the clinic sheet's
    sentence, marked "حسب بطاقة العيادة". Without a sheet, nothing is answered;
  - anything else, including anything unclear, is marked "تبعث للطبيب" and gets a fixed reply saying the doctor will
    answer during the consultation;
  - a warning sign gets the urgent reply: call 14 or go to reception.
  - If the engine is down, the message is still kept and sent to the doctor.
- **Storage:** messages are stored in their own table, next to the record. The schema and the record are not changed.
- **History:** a button next to the message box opens the patient's interview answers.

## Connecting the real engine later

1. Implement the five methods of `PipelineInterviewEngine`. The docstring lists the existing functions to call. Keep
   `next_step` returning either `{"question": {...}}` or `{"closing": {...}}`, with the same shapes as the schema.
2. Set `SANOX_INTERVIEW_ENGINE=pipeline`, plus `SANOX_OLLAMA_URL`, `SANOX_GEMMA_MODEL` and `SANOX_SIAZ_DIR`.
3. Nothing changes in the web app or the API. While the engine is down, patients see "service temporarily
   unavailable" with a retry, and every answer they already gave is kept.

## Tests

```powershell
cd patient_app/backend; python -m pytest
```

Result on 2026-12-09: **29 passed**. The tests cover:

- **QR codes:** single use, resume on the same phone, invalid, expired.
- **Staff key:** required, and the staff routes are hidden when no key is set.
- **Consent:** declined, outdated version.
- **Identity:** wrong patient, form with the female profile required.
- **A full interview:** schema-valid record with verbatim answers and answered and skipped statuses.
- **Closings:** red flag → escalated; two refusals → incomplete; stop → incomplete; idle → abandoned; idle with no
  answers → expired with no record.
- **Answers and recovery:** duplicate message, mixed Arabic/Arabizi/French/emoji text kept verbatim, correction of
  the latest answer only, input validation, refresh, engine outage with retry, and the pipeline engine reported as
  unavailable.
- **Screens:** the questions reach the phone in Arabic script, and the specialty in French.
- **Reception desk:** the day's list in order of arrival, called-in time, questions for the doctor, and only today.
- **Waiting room:** queue count and estimate, the queue moving up when a patient is called in; a practical question answered from the clinic sheet; a medical question
  sent to the doctor; no sheet → sent to the doctor; a warning sign → urgent reply; duplicate messages ignored;
  messages closed after an escalation.

**Browser check of the waiting room (2026-12-09, 375×812, dev engine).** Checked by hand:

- the welcome screen shows the swan, *Cardiologie* in the header, and the 14 link next to reception;
- during the interview, the patient's answers are indigo bubbles and the emergency line sits above the answer box;
- after *stop*, the waiting room shows "4 مرضى قبلك" and "من 40 حتى 80 دقيقة" (four earlier test sessions were
  waiting in cardiology that day);
- "Est-ce que je peux payer par carte ?" is answered with the sheet's payment sentence and its source;
- "nqder nchreb doliprane w ana nestanna ?" is marked as sent to the doctor and gets the fixed reply, with no
  medical answer;
- the history button opens the interview answers;
- in neurology, the answer "صدري يوجعني" leads to the urgent screen with the red "عيّط لـ 14 · الحماية المدنية"
  button and the reception option.

Not checked in the browser: the "your turn" card after `POST /api/staff/sessions/{id}/called` (the backend test covers
the call-in and the queue moving up), and a real phone call to 14.

**Earlier browser check (before the waiting room and the redesign).** Playwright is not installed, so this was
done by hand. Checked:

- **Cardiology with a synthetic profile:**
  - the QR link opens the welcome screen;
  - consent works, and "Est-ce bien vous ?" shows the first name and age only;
  - answers in Arabic script, Arabizi and French appear correctly in the conversation;
  - correcting the latest answer and the *refuse* chip both work;
  - after a refresh, the conversation comes back as it was;
  - with the network cut off, the answer stays on screen as "not sent" with a retry, and the retry records it once;
  - *Arrêter* with its confirmation shows the "stopped" screen.
  - Stored record: schema-valid, `incomplete/patient_discontinued`, 4 exchanges kept verbatim, one marked `refused`.
- **Gynecology with no profile:**
  - the identity form asks for cycle, menopause and pregnancy for a woman;
  - an answer mentioning *douleur thoracique* leads to the "Allez à l'accueil maintenant" screen.
  - Stored record: schema-valid, `escalated`.
- **QR and reception errors:** a QR code already used on another phone and an unknown QR code show the right
  messages; the `/accueil` page rejects a wrong key.

**Not checked in the browser:** drawing the QR code on `/accueil` with the right key. The staff endpoints were checked
with curl through the web proxy, and the `qrcode` library was checked separately (it produces an SVG). `next build`
was not run; `tsc --noEmit` passes.

## What works now and what is deferred

**Works now (with the development adapter):**

- the full patient flow from QR code to closing screen, in Darija, right-to-left;
- the waiting room: queue estimate, practical answers from the clinic sheet, questions passed to the doctor;
- single-use QR codes, recovery after a refresh or lost connection, idempotent sends, correction of the latest answer;
- the four closing types;
- schema-valid records stored in SQLite;
- the staff API and the development reception page.

**Deferred on purpose:**

- **Final AI engine:** Gemma, Qwen and SIAZ are not connected and no model weights are downloaded or configured. The
  `pipeline` engine answers 503 until this is done.
- **Doctor dashboard:** not built here. The doctor portal will read records through the staff API.
- **Real-patient deployment:**
  - HTTPS;
  - creating sessions from the real clinic system instead of `/accueil`;
  - real consent references;
  - data retention rules;
  - clinical review of the questions and the warning-sign lexicon.
- **Playwright end-to-end suite:** not installed. The check above was manual.

## Open points to decide

- **`meta.split`:** the schema requires `train | validation | test`. Live records are written with `test` so they can
  never go into training. A dedicated value would need a schema change, which was not made.
- **Patient and interview records:** the brief asked for separate patient and interview records, but the schema has a
  single record. The app follows the schema; the profile and the conversation are stored together.
- **`real_consented`:** this source needs a `consent_reference`, so it can only be set once the clinic provides real
  consent references.
- **Warning-sign lexicon:** the dev adapter uses the project's lexicon, which has gaps. For example, *douleur
  thoracique* and *صدري يوجعني* are caught, but *douleur dans la poitrine*, *je n'arrive pas à respirer*,
  *ma9edertch nettnefes* and *je me suis évanoui* are not. This must be reviewed before the final engine relies on it.
