# Plantation Intelligence

React workspace for assigned survey areas, Gemini fruit assessment and Supervisor-to-Manager harvest decisions. FastAPI stores workflow records in MongoDB and original images in GridFS.

## Run locally on Windows

Use one PowerShell window for the API and a second for the frontend. Start both windows in the repository root. Keep them open while using the app and press `Ctrl+C` in each window to stop its server.

**Backend terminal**

```powershell
Set-Location backend
..\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --app-dir .. --host 127.0.0.1 --port 8000
```

**Frontend terminal**

```powershell
Set-Location frontend
npm.cmd run dev
```

If Node.js 22 is installed in `.venv/node22` for this workspace, use `& ..\.venv\node22\node_modules\node\bin\node.exe .\node_modules\vite\bin\vite.js` from `frontend/`.

Open [Plantation Intelligence](http://127.0.0.1:5173/) or [OpenAPI](http://127.0.0.1:8000/docs). Use the same hostname for the frontend and API so that session refresh cookies work.

## First-time setup

Install Python 3.11 or later and Node.js 22. From the repository root, create the virtual environment, install the Python dependencies, and configure the API:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
if (-not (Test-Path backend/.env)) {
    Copy-Item backend/.env.example backend/.env
    .\.venv\Scripts\python.exe -c "from pathlib import Path; import secrets; p=Path('backend/.env'); s=p.read_text(encoding='utf-8'); p.write_text(s.replace('JWT_SECRET_KEY=','JWT_SECRET_KEY='+secrets.token_urlsafe(48),1),encoding='utf-8')"
}
npm.cmd --prefix frontend ci
```

If no local MongoDB service is running, start MongoDB with `docker compose --project-directory . -f backend/compose.yaml up -d mongodb` from the repository root. With MongoDB running, create the demo accounts and survey records:

```powershell
.\.venv\Scripts\python.exe -m backend.app.seed
```

For local development, sign in as `supervisor` or `manager` with password `12345`. You can also use `supervisor@plantation.local` or `manager@plantation.local`. Add `--custom-passwords` to the seed command to choose different passwords. Rerunning the seed resets the demo passwords and signs out the demo accounts. Set `GEMINI_API_KEY` in `backend/.env` or the terminal environment for live image analysis.

## Standalone fruit workbench

From the project root, run `.\.venv\Scripts\python.exe -m streamlit run backend/fruit_engine/app.py --server.address 127.0.0.1`. The [Fruit Intelligence guide](docs/FRUIT_WORKBENCH.md) covers model configuration, dataset imports, reference permissions, metrics and CSV exports.

## Handoff

- [Screen checklist](docs/SCREEN_IMPLEMENTATION_CHECKLIST.md)
- [Farmer management and migration](docs/FARMER_MANAGEMENT.md)
- [Architecture](docs/APPLICATION_ARCHITECTURE.md)
- [API documentation](docs/API_DOCUMENTATION.md)
- [Tree-count integration](docs/TREE_COUNT_INTEGRATION_GUIDE.md)
- [Implementation status and verification](docs/APPLICATION_STATUS.md)
