# ForgeAgent

ForgeAgent is a local multi-model coding-agent platform built with FastAPI,
React, Vite, Ollama, SQLite, and Docker. It turns a natural-language request
into generated project files, creates tests, attempts to repair failures,
and verifies Python projects in an isolated Docker container.

The application also provides project history, editing and rollback,
documentation generation, quality/readiness checks, model experiments,
analytics, and CSV/JSON exports.

## Features

- Multi-model candidate generation and model routing
- Requirements analysis and implementation planning
- Python test generation and test repair
- Static validation and Docker-isolated pytest execution
- Web smoke validation for supported frontend projects
- SQLite-backed project history and version snapshots
- Project editing, chat, rollback, and file download
- Quality reports, system readiness, analytics, and research exports
- An execution mode for instant, quick, balanced, full, or custom model runs

## Architecture

```text
React/Vite UI
      |
      v
FastAPI API + SQLite
      |
      v
Coding-agent orchestrator
      |
      +--> Planner, coder, debugger, tester, and test-repair agents
      +--> Ollama-hosted language models
      +--> Docker Python executor
```

The backend stores project jobs in `backend/data/coding_agent.db` and generated
project directories under `generated/`. The API is available at
`http://127.0.0.1:8000`, with interactive Swagger documentation at
`/docs`.

## Prerequisites

- Windows 10/11
- Python 3.12 recommended
- Node.js 20 or a newer Node.js LTS release
- npm
- [Ollama](https://ollama.com/)
- Docker Desktop, running with Linux containers

The Docker executor is required for live Python test verification. Ollama is
required for generation.

## Installation

Open PowerShell in the project root:

`C:\Users\chiru\OneDrive\Desktop\minor\multi-model-coding-agent`

### 1. Create a Python environment

```powershell
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

If PowerShell blocks virtual-environment activation, either use Command Prompt
(`.venv\Scripts\activate.bat`) or allow the activation script for the current
PowerShell session:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
```

### 2. Configure Ollama

Copy the example environment file if needed:

```powershell
Copy-Item .env.example .env
```

The default values are:

```dotenv
OLLAMA_BASE_URL=http://localhost:11434
OLLAMA_MODEL=qwen2.5-coder:1.5b
```

Start Ollama and pull at least the default model:

```powershell
ollama serve
ollama pull qwen2.5-coder:1.5b
```

To use all registered models and custom model selection, pull:

```powershell
ollama pull qwen2.5-coder:3b
ollama pull deepseek-coder:1.3b
ollama pull granite-code:3b-instruct
ollama pull starcoder2:3b
ollama pull llama3.2:3b
ollama pull gemma3:1b
ollama pull phi4-mini
```

You can verify available models with:

```powershell
ollama list
```

### 3. Build the Docker executor

```powershell
docker build -f docker/executor.Dockerfile -t coding-agent-python-executor:1.0 .
docker run --rm coding-agent-python-executor:1.0 --version
```

### 4. Install frontend dependencies

```powershell
Set-Location frontend
npm install
Set-Location ..
```

## Running the Application

Use separate PowerShell terminals.

### Terminal 1: Ollama

```powershell
ollama serve
```

### Terminal 2: FastAPI backend

```powershell
.venv\Scripts\Activate.ps1
python -m uvicorn backend.app:app --host 127.0.0.1 --port 8000
```

Use `--reload` only during backend development. It is not recommended for a
demo run because it can restart live generation jobs unexpectedly.

### Terminal 3: React frontend

```powershell
Set-Location frontend
npm run dev -- --host 127.0.0.1
```

Open the URL printed by Vite, normally:

- UI: `http://127.0.0.1:5173`
- API health: `http://127.0.0.1:8000/api/health`
- API documentation: `http://127.0.0.1:8000/docs`

## Command-Line Demo

The small CLI entry point asks the default Ollama model to generate an
`is_prime` function:

```powershell
python main.py
```

## Tests

The repository test suite is limited to `tests/` by `pytest.ini`.

```powershell
python -m compileall -q orchestrator.py ollama_client.py agents models execution validation backend
python -m pytest -q

Set-Location frontend
npm run build
npm run lint
Set-Location ..
```

You can run the backend test suite through Docker with the normal Docker
executor image after the project has been generated.

## Project Statuses

The UI and API distinguish the following outcomes:

- `Verified`: generated tests passed in the isolated Docker executor.
- `Verification failed`: project files were saved, but test generation,
  static validation, test repair, or Docker verification did not succeed.
- `Execution unsupported`: project files were saved, but no supported Python
  source runtime was found for the configured executor.
- `Generation failed` or `Interrupted`: no successful verified result is claimed.

Saved projects remain available for inspection, editing, export, and download
even when verification fails.

## Main API Areas

| Area | Example |
|---|---|
| Health and readiness | `/api/health`, `/api/system/readiness` |
| Available models | `/api/models` |
| Projects | `/api/projects` |
| Project chat/editing | `/api/projects/{job_id}/chat`, `/api/projects/{job_id}/edit` |
| Versions and rollback | `/api/projects/{job_id}/versions`, `/api/projects/{job_id}/rollback` |
| Quality and documentation | `/api/projects/{job_id}/quality`, `/api/projects/{job_id}/documentation` |
| Experiments | `/api/experiments` |
| Analytics | `/api/analytics/summary` |
| CSV/JSON exports | `/api/exports/projects.csv`, `/api/exports/research-data.json` |

## Data and Storage

- SQLite database: `backend/data/coding_agent.db`
- Generated projects: `generated/`
- Uploaded or edited project state: managed through the backend project services
- Historical experiment and model-performance artifacts: repository CSV/JSON files

The database and generated projects are local runtime state. Review them and
remove them deliberately before distributing a workspace snapshot.

## Safety

Generated application code is not executed directly on the host. Python
verification uses Docker with a read-only bind mount, no network, dropped Linux
capabilities, memory/CPU/PID limits, and a temporary `/tmp` filesystem.

The host still runs the ForgeAgent backend and should be treated as a local
development tool, not as an internet-facing production service.

## Troubleshooting

### Ollama is unavailable

Run `ollama serve`, verify `ollama list`, and open
`http://localhost:11434/api/tags`.

### Docker reports no running daemon

Start Docker Desktop and wait until its status is `Running`.

### The executor image is missing

Build it again:

```powershell
docker build -f docker/executor.Dockerfile -t coding-agent-python-executor:1.0 .
```

### Frontend cannot reach the backend

Confirm the backend is running on port `8000` and open
`http://127.0.0.1:8000/api/health`. Both `localhost` and `127.0.0.1` origins
are allowed for Vite development.
