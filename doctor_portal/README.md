# SanoX · espace médecin

> **Now served by the single SanoX API.** The backend code in this folder is mounted by `server/sanox_server` on port 8000, on the shared JSON storage. Run instructions, storage layout and access rules: [server/README.md](../server/README.md).

The doctor side of SanoX: a queue of patients who finished their interview, the pre-consultation brief for each one
(read, correct, reorder, check abbreviations, sign), the history of consultations and the doctor's preferences.

```
doctor_portal/
  backend/            FastAPI + SQLite (Python 3.12)
    sanox_doctor/
      api.py          HTTP API (auth, queue, reports, review, sign, intake)
      gemma.py        summary_fr (Gemma Task 3) and the one-line reason, both checked before they are kept
      prompts.py      the one-line reason prompt (Task 1-3 prompts are reused from src/ and SANOX_notebooks/)
      reports.py      glue between stored records, report_generator and the doctor's review
      store.py        SQLite tables: doctors, sessions, consultations, reviews, review_versions, preferences
      auth.py         PBKDF2 password hashes, HttpOnly session cookie
      seed.py         demo accounts and waiting room from data/train.json + data/validation.json
    tests/            pytest: report builder, Gemma checks (stub model), full API flow
  web/                Next.js 16 + Tailwind 4, SanoX tokens and Readex Pro
```

The report itself is built by `report_generator.py` at the project root (`build_report` gives the JSON the interface
shows, `render_clinical_report` the Markdown export with `report_template_fr.md.j2`). Schemas, config,
`abbreviations.json` and the patient-side code are not modified.

## Run it

Backend (port 8100):

```powershell
cd doctor_portal/backend
pip install -r requirements.txt
python -m sanox_doctor.seed --reset
python -m uvicorn sanox_doctor.app:app --port 8100
```

The seed writes one demo account per specialty, with generated passwords, to
`doctor_portal/backend/var/demo_accounts.json`. Pulmonology and orthopedics have no interviews in train/validation,
so their queues are empty.

Web (port 3100, forwards `/api` to the backend):

```powershell
cd doctor_portal/web
npm install
npm run dev
```

Open http://localhost:3100 and sign in with an account from `demo_accounts.json`.

## Connecting Gemma and the patient side

| Variable | Use |
|---|---|
| `SANOX_OLLAMA_URL` | e.g. `http://127.0.0.1:11434`. Without it nothing is generated: briefs whose record has no valid `summary_fr` show the patient's own words and say the French summary is pending. |
| `SANOX_GEMMA_MODEL` | Ollama tag, default `gemma4:31b` |
| `SANOX_INGEST_KEY` | shared secret for `POST /api/records` |
| `SANOX_API_URL` | (web) where the backend runs, default `http://127.0.0.1:8100` |
| `SANOX_SECURE_COOKIES=1` | send the session cookie only over HTTPS (production) |

When an interview ends, the patient side posts the finished record (schema 1.0.0) to `POST /api/records` with the
header `X-Sanox-Ingest-Key`. If `summary_fr` is missing or invalid, the backend asks Gemma for it with the project's
Task 3 prompt, keeps it only if it passes the schema, the specialty's field list, the "no Arabic script in French"
rule and the check that every quoted answer really appears in the interview. Then it asks Gemma for the one-line
reason; a line containing a number that is not in the summary is rejected and a line composed from the summary is
used instead. The record is then queued for the doctors of its specialty.

## Tests

```powershell
cd doctor_portal/backend
python -m pytest tests -q
cd ../web
npx tsc --noEmit
npm run build
```

## PDF export

"Exporter en PDF" builds the brief with LaTeX (`backend/sanox_doctor/latex/brief.tex.j2`, black and white).
It needs a LaTeX engine: [Tectonic](https://tectonic-typesetting.github.io) (recommended, downloads the packages it
needs on first use), or xelatex / lualatex / pdflatex. Set `SANOX_LATEX` to the engine's path if it is not on `PATH`.
Without an engine, the button says so instead of producing a file.
