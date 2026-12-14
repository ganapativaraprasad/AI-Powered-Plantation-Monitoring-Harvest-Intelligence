# Plantation Intelligence

React workspace for assigned survey areas, Gemini fruit assessment and Supervisor-to-Manager harvest decisions. FastAPI stores workflow records in MongoDB and original images in GridFS.

## Start on Windows

```powershell
Set-Location -LiteralPath 'C:\Users\prasa\OneDrive\Desktop\projects\Palm tree'
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
if (-not (Test-Path backend/.env)) {
    Copy-Item backend/.env.example backend/.env
    .\.venv\Scripts\python.exe -c "from pathlib import Path; import secrets; p=Path('backend/.env'); s=p.read_text(encoding='utf-8'); p.write_text(s.replace('JWT_SECRET_KEY=','JWT_SECRET_KEY='+secrets.token_urlsafe(48),1),encoding='utf-8')"
}
docker compose up -d mongodb
.\.venv\Scripts\python.exe -m backend.app.seed
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

Skip the Docker command if MongoDB is already running on loopback. On a fresh checkout, first create a Python virtual environment with `python -m venv .venv`. Preserve the existing root Gemini environment file. The seed prompts for different passwords for `supervisor@plantation.local` and `manager@plantation.local`. Rerunning the seed rotates those passwords and revokes their sessions.

In a second PowerShell window:

```powershell
Set-Location -LiteralPath 'C:\Users\prasa\OneDrive\Desktop\projects\Palm tree\frontend'
npm.cmd ci
npm.cmd run dev
```

Open [Plantation Intelligence](http://127.0.0.1:5173/) or [OpenAPI](http://127.0.0.1:8000/docs). Use the same hostname on both ends for refresh cookies.

## Standalone fruit workbench

From the project root, run `.\.venv\Scripts\python.exe -m streamlit run app.py --server.address 127.0.0.1`. The [Fruit Intelligence guide](docs/FRUIT_WORKBENCH.md) covers model configuration, dataset imports, reference permissions, metrics and CSV exports.

## Handoff

- [Screen checklist](docs/SCREEN_IMPLEMENTATION_CHECKLIST.md)
- [Architecture](docs/APPLICATION_ARCHITECTURE.md)
- [API documentation](docs/API_DOCUMENTATION.md)
- [Tree-count integration](docs/TREE_COUNT_INTEGRATION_GUIDE.md)
- [Implementation status and verification](docs/APPLICATION_STATUS.md)
