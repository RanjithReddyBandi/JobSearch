# Job Search Studio

A local React + FastAPI interface for running the existing `JobSearch_Agent`
pipeline. The API imports and executes its seven wrapper nodes in process; it
does not create a database or call a cloud-hosted application service.

## Requirements

- Python 3.10+
- Node.js 18+ and npm
- The parent project files `JobSearch_Agent/` and `requirements.txt`

## Install

From `JobSearch_Web/backend`:

```powershell
python -m venv jobsearch
.\jobsearch\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Install the frontend dependencies from `JobSearch_Web/frontend`:

```powershell
npm install
```

The backend requirements include the existing root pipeline requirements. Add
only the credentials required by whichever registered job sources or models
you intend to use to your local environment; never put credentials in this
project's source files.

## Run locally

Start the API from `JobSearch_Web/backend`:

```powershell
python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000
```

For step-by-step pipeline diagnostics, start the API with debug logging:

```powershell
python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000 --log-level debug
```

The backend logs run IDs, step names, durations, job counts, and sanitized
failure locations. It intentionally does not log search inputs, exception
messages, credentials, or full local paths. The browser's developer console
shows run start/completion and request failure type; the UI also displays
actionable API errors.

In another terminal, start the UI from `JobSearch_Web/frontend`:

```powershell
npm run dev
```

Open the localhost URL printed by Vite (normally `http://localhost:5173`).
The UI proxies `/api` requests to the local API at `127.0.0.1:8000`. The API
anchors the existing exporter's relative `output/` directory to
`JobSearch_Web/output/`; exports remain on this machine.

## Validate

From `JobSearch_Web/backend`:

```powershell
python -m pytest
```

From `JobSearch_Web/frontend`:

```powershell
npm run build
```
