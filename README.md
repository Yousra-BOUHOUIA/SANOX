# SanoX full stack (patient app + doctor portal + one API)

Start with server/README.md (architecture, API, storage, limits), then docs/AUDIT.md and docs/DESIGN.md.

## Run (3 terminals, from this folder)
    pip install -r server/requirements.txt
    cd server && python -m sanox_server.seed          # demo doctors and synthetic patients; writes server/var/demo_accounts.json
    python -m uvicorn sanox_server.app:app --app-dir server --port 8000
    cd patient_app/web && npm install && npm run dev -- -p 3200     # patient app
    cd doctor_portal/web && npm install && npm run dev -- -p 3100   # doctor portal

Copy server/.env.example and patient_app/backend/.env.example to .env and fill in your own values.

## Where the AI plugs in
patient_app/backend/sanox_patient/engine.py (contract), dev_engine.py (development engine running now),
pipeline_engine.py (stub for the real chatbot), providers.py (timeouts, retries, output checks),
doctor_portal/backend/sanox_doctor/gemma.py (French summary via Ollama: set SANOX_OLLAMA_URL).

Not included: node_modules, build folders, .env files, local databases and demo passwords, data/test.json.
