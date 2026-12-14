# FastAPI and MongoDB

Use the root README for startup. The workflow service is in `app/`. The moved Gemini engine is in `fruit_engine/` and is reused by FastAPI and Streamlit. Set `MONGODB_URI`, `MONGODB_DATABASE`, `JWT_SECRET_KEY` and exact `CORS_ORIGINS` in the ignored backend environment file. Use HTTPS and authenticated MongoDB when deploying outside this local development setup. Run one API process for the current worker.

```powershell
$env:RUN_MONGO_TESTS='1'
.\.venv\Scripts\python.exe -B -m unittest discover -s backend/tests -v
$env:PYTHONPATH=(Resolve-Path 'backend/fruit_engine').Path
.\.venv\Scripts\python.exe -B -m unittest discover -s backend/fruit_engine/tests
```

The MongoDB integration tests use isolated databases and a deterministic Gemini adapter. Run the browser smoke with Vite running, Edge installed, Playwright available and port 8000 free. Use `python -m backend.tests.browser_smoke --screenshot-dir PATH`.
