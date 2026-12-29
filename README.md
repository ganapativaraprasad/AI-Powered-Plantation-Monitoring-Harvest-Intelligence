# Plantation Intelligence

Plantation Intelligence is a React workspace for farm surveys, Gemini fruit assessment, tree counts, and harvest decisions. The FastAPI backend stores workflow records in MongoDB and original images in GridFS.

## Local setup on Windows

Use PowerShell from the repository root, the folder containing this README. The local setup has been verified with Python 3.12, Node.js 22, and MongoDB 8. If you've already installed the dependencies, configured the backend, and seeded the database, go to [Start the servers](#start-the-servers).

### 1. Install dependencies

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
npm.cmd --prefix frontend ci
```

Run `python --version` and `node --version` to check the executables on your `PATH`. If your existing `.venv` was created with `uv` and has no `pip`, install the Python packages with `uv pip install --python .venv\Scripts\python.exe -r backend/requirements.txt`.

### 2. Configure the backend

```powershell
if (-not (Test-Path -LiteralPath 'backend/.env')) {
    Copy-Item -LiteralPath 'backend/.env.example' -Destination 'backend/.env'
    .\.venv\Scripts\python.exe -c "from pathlib import Path; import secrets; p=Path('backend/.env'); s=p.read_text(encoding='utf-8'); p.write_text(s.replace('JWT_SECRET_KEY=', 'JWT_SECRET_KEY='+secrets.token_urlsafe(48), 1), encoding='utf-8')"
}
```

The command creates `backend/.env` and generates a session-signing secret on the first setup. If that file already exists, confirm that `JWT_SECRET_KEY` contains a random value of at least 32 characters. See [Local settings](#local-settings) for MongoDB and Gemini options.

### 3. Start MongoDB and seed the demo data

The API expects MongoDB on `127.0.0.1:27017` by default. Use your existing local service if it is running. If you've installed MongoDB as a Windows service and it's stopped, run `Start-Service MongoDB` in an administrator PowerShell window. With a working Docker Compose installation, you can also start MongoDB from the repository root:

```powershell
docker compose --project-directory . -f backend/compose.yaml up -d mongodb
```

Once MongoDB is running, create the demo accounts and sample surveys from the repository root:

```powershell
.\.venv\Scripts\python.exe -m backend.app.seed
```

This loads three assigned areas, four sample surveys, three fictional farmers, four mapped demo farms, and demo fruit and tree-count results. Rerunning the seed resets the demo passwords and signs out the demo accounts. To start with only the current seed, run the seed command with `--fresh-demo`, then set `MONGODB_DATABASE` in `backend/.env` to the new database name printed by the command. Restart FastAPI. Your prior database remains available. Add `--custom-passwords` to choose separate Supervisor and Manager demo passwords. Use `--farmer-logins` to set up just the demo farmers, farms, and farmer logins.

## Start the servers

Open two PowerShell windows in the repository root. Keep both open while using the app.

### Terminal 1 · FastAPI backend

```powershell
Set-Location backend
& ..\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --app-dir .. --host 127.0.0.1 --port 8000
```

The backend is ready when Uvicorn prints `Application startup complete` and is listening on port `8000`. Open the [API documentation](http://127.0.0.1:8000/docs) or the [health check](http://127.0.0.1:8000/api/v1/health). A healthy response is `{"status":"ok"}` and confirms the API can reach MongoDB.

### Terminal 2 · React frontend

```powershell
Set-Location frontend
npm.cmd run dev
```

If Node.js 22 was installed inside `.venv/node22` for this workspace, run this command from `frontend/`:

```powershell
& ..\.venv\node22\node_modules\node\bin\node.exe .\node_modules\vite\bin\vite.js
```

Open [Plantation Intelligence](http://127.0.0.1:5173/). Use `127.0.0.1` for both the frontend and API so that session refresh cookies work. To stop a server, press `Ctrl+C` in its terminal.

## Demo login credentials

For the administration workspace, create the demo administrator once from the repository root:

```powershell
.\.venv\Scripts\python.exe -m backend.app.seed --admin-only
```

Sign in as `admin` (or `admin@plantation.local`) with the demo password `12345`. This command is development-only, creates the account if absent, and does not reset existing demo records or passwords. Administrators can create manager and supervisor accounts. Managers can create supervisors assigned to them and allocate their own registered farms. Farm reassignment preserves historical survey ownership and requires outstanding surveys to be resolved first.

Use these accounts in local development after running the seed command.

| Role | Username | Email | Password |
| --- | --- | --- | --- |
| Supervisor | `supervisor` | `supervisor@plantation.local` | `12345` |
| Manager | `manager` | `manager@plantation.local` | `12345` |
| Farmer (Lakshmi) | `farmer` | `farmer1@example.invalid` | `12345` |
| Farmer (Ravi) | `farmer2` | `farmer2@example.invalid` | `12345` |
| Farmer (Meera) | `farmer3` | `farmer3@example.invalid` | `12345` |

Enter the username or email in the sign-in form. Farmers can also use their Farmer ID. To upload as a Supervisor, open **Upload Images**, select the farmer, select one of their farms, then choose **Continue to upload**. Register the farmer and farm under **Farmers** first if needed. Uploaded images appear in the farm’s **Images** tab. The Manager can review submissions and make harvest decisions. For a newly registered farmer, generate an activation link from the farmer's profile so they can choose a username and password. See the [Farmer management guide](docs/FARMER_MANAGEMENT.md).

## Local settings

| Setting | Where to set it | Purpose |
| --- | --- | --- |
| `APP_ENV` | `backend/.env` | Use `development` for local HTTP sessions and demo seeding. |
| `MONGODB_URI` and `MONGODB_DATABASE` | `backend/.env` | Default to `mongodb://127.0.0.1:27017` and `plantation_intelligence`. The seed and API must use the same database. |
| `JWT_SECRET_KEY` | `backend/.env` | Required for API startup. The setup script generates it. |
| `GEMINI_API_KEY` | `backend/.env` | Required for live Gemini fruit analysis and Gemini tree counting. The demo surveys and saved results are available without a key. |
| `TREE_COUNT_PROVIDER` | `backend/.env` | Defaults to `gemini`. Set `mock` for deterministic demo counts or `disabled` to turn off tree counting. |
| `TREE_COUNT_LOCAL_DIR` | `backend/.env` | Path to the trusted `palm-detection` checkout. Enables the local model alongside Gemini when `TREE_COUNT_PROVIDER=gemini`. |
| `TREE_COUNT_LOCAL_PYTHON` | `backend/.env` | Optional path to the Python interpreter with the model dependencies installed. Defaults to `.venv-mps/bin/python` inside the model checkout. |
| `VITE_API_BASE_URL` | `frontend/.env` | Optional API override. Defaults to `http://127.0.0.1:8000/api/v1`. Copy `frontend/.env.example` to create the file. |
| `CORS_ORIGINS` | `backend/.env` | Allowed frontend origins. Update this if the frontend host or port changes. |

Values set in the backend terminal environment take precedence over `backend/.env`. Restart the backend after changing its configuration and restart Vite after changing `frontend/.env`. Keep real API keys and the generated JWT secret in your local environment files.

### Local palm counting

On the machine that runs FastAPI, set `TREE_COUNT_LOCAL_DIR=~/palm-detection` in `backend/.env`. Use a checkout with the detector bundle under `output/refinement/` and `weights/bioclip-vit-b16.bin`. For mixed oil-palm and coconut images, install `weights/bioclip-mixed-crowns.pt` in a checkout that supports two-view species classification. The worker selects this checkpoint when present and uses `weights/bioclip-aerial-head.pt` otherwise. The optional `weights/bioclip-oil-palm-assist.json` and its referenced checkpoint apply to the aerial head. On Windows, set `TREE_COUNT_LOCAL_PYTHON` to the model environment's `Scripts/python.exe`.

After restarting FastAPI, choose **Local palm model** or **Gemini** under **Top View Images**. The local model counts palm crowns, with separate labels for oil palm, coconut, and uncertain species. Gemini can count additional tree and plant types, so the totals can cover different things. The selection also applies to tree retries and **Analyze both modules**. Fruit health uses Gemini and requires Gemini access.

The mixed-crown classifier checks two crop views per crown and uses tighter crops for nearby crowns. In dense canopy photos, possible missed crowns and weak detections near the frame edge are flagged for review. The annotation shows purple markers for crowns outside the automatic count and gray markers for counted crowns whose species is uncertain. Run tree counting again to generate updated labels and counts for earlier scans.

## Troubleshooting

| What you see | What to check |
| --- | --- |
| `Port 5173 is already in use` or `[WinError 10048]` on port `8000` | Open the frontend or API health link above to check whether the app is already running. To restart it, stop the server in its original terminal with `Ctrl+C` before starting a new copy. |
| API startup fails while connecting to MongoDB | Run `Test-NetConnection 127.0.0.1 -Port 27017`. Start the MongoDB service or Compose container and confirm `MONGODB_URI` points to it. |
| Demo sign-in fails | Check the API health link. Confirm that you seeded the database used by the API, open the frontend using `127.0.0.1`, and use the credentials from the table or any custom passwords you set. |
| Gemini model access fails | Check `GEMINI_API_KEY` and the account's model permissions. A key set in the backend terminal takes precedence over the key in `backend/.env`. Restart the API after updating it. |

## Standalone fruit workbench

From the project root, run `.\.venv\Scripts\python.exe -m streamlit run backend/fruit_engine/app.py --server.address 127.0.0.1`. The [Fruit Intelligence guide](docs/FRUIT_WORKBENCH.md) covers model configuration, dataset imports, reference permissions, metrics and CSV exports.

## Handoff

- [Screen checklist](docs/SCREEN_IMPLEMENTATION_CHECKLIST.md)
- [Farmer management and migration](docs/FARMER_MANAGEMENT.md)
- [Architecture](docs/APPLICATION_ARCHITECTURE.md)
- [API documentation](docs/API_DOCUMENTATION.md)
- [Tree-count integration](docs/TREE_COUNT_INTEGRATION_GUIDE.md)
- [Implementation status and verification](docs/APPLICATION_STATUS.md)
