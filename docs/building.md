# Building from source

```powershell
# Backend
python -m venv backend/.venv
backend/.venv/Scripts/pip install -r backend/requirements.txt
backend/.venv/Scripts/python -m playwright install chromium
# Real Chrome. Skip this and captchas cannot be answered: see signing-in.md.
backend/.venv/Scripts/python -m playwright install chrome
$env:DATA_DIR="./data"; backend/.venv/Scripts/python -m uvicorn app.main:app --app-dir backend --reload --port 8080

# Frontend, in a second terminal
cd frontend; npm install; npm run dev
```

To build the container image instead, replace the `image:` line in [`docker-compose.yml`](../docker-compose.yml) with
`build: .`.

The README's screenshots are generated, not taken: `python tools/shots.py` builds the frontend, seeds a throwaway
database, asks the stores what is actually free and photographs the running app. It never touches your data directory.
