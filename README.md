# CodePilot AI — AI-Powered Autonomous Software Development Agent

CodePilot AI is a full-stack autonomous software engineering workspace that plans, writes, executes, debugs, and tests Python applications inside isolated Docker containers. Given a natural-language prompt, a LangGraph-orchestrated multi-agent pipeline powered by Google Gemini generates runnable code, installs dependencies safely, verifies behavior with `pytest`, recovers from failures in a bounded debug loop, and hosts long-running web applications (such as Flask apps) in a Live Preview panel.

---

## Table of Contents

- [Project Overview & Problem Statement](#project-overview--problem-statement)
- [Key Features](#key-features)
- [How CodePilot AI Works](#how-codepilot-ai-works)
- [Multi-Agent Architecture](#multi-agent-architecture)
- [Architecture Diagram](#architecture-diagram)
- [Technology Stack](#technology-stack)
- [Project Folder Structure](#project-folder-structure)
- [Installation & Setup (Windows)](#installation--setup-windows)
- [Environment Variables Configuration](#environment-variables-configuration)
- [Database Setup & Migrations](#database-setup--migrations)
- [Running the Backend & Frontend](#running-the-backend--frontend)
- [How to Use the Application](#how-to-use-the-application)
- [Docker Execution & Sandbox Security](#docker-execution--sandbox-security)
- [API Overview](#api-overview)
- [Testing Instructions](#testing-instructions)
- [Screenshots](#screenshots)
- [Future Improvements](#future-improvements)
- [Author](#author)

---

## Project Overview & Problem Statement

### The Problem

Building software with standalone LLM chat interfaces typically breaks down across several practical gaps:
1. **Unverified code generation**: Snippets are generated without executing them or verifying them against automated tests.
2. **Unsafe host execution**: Running AI-generated code and `pip install` commands directly on a developer's host machine exposes the filesystem, environment variables, and network.
3. **Broken iteration loops**: When generated code fails with a `ModuleNotFoundError`, CLI argument mismatch, or failing test, developers have to copy-paste stack traces back into chat manually.
4. **Short-lived vs. long-running workloads**: Scripts and CLI tools exit after completion, whereas web frameworks like Flask run continuously and require startup readiness probing, port mapping, and start/stop lifecycle management rather than a fixed script timeout.

### The CodePilot AI Solution

CodePilot AI integrates an **autonomous multi-agent backend**, **isolated per-project Docker sandboxes**, **MySQL persistence**, and a **Monaco-based web IDE** into one cohesive system:
- Generates structured implementation plans, source files, and `pytest` suites using Google Gemini (`google-genai`) and LangGraph.
- Executes code, installs `requirements.txt` dependencies, and runs tests inside non-root, read-only, resource-limited Docker containers (`codepilot-sandbox-python:3.11`).
- Automatically diagnoses failures (missing packages, runtime exceptions, CLI usage errors, failing assertions, misconfigured web server mode) and routes them through a bounded Debugger loop (up to 3 iterations).
- Supports `script`, `cli`, `module`, and long-running `web` execution modes with live HTTP preview and container lifecycle controls.

---

## Key Features

- **Autonomous Multi-Agent Pipeline (LangGraph + Gemini)**: Structured `Planner -> Developer -> Execute App -> Tester -> Debugger -> Finalize` state graph with Pydantic-validated JSON outputs and per-agent token usage tracking.
- **Hardened Docker Execution Sandbox**: Ephemeral containers with `--network=none`, `--read-only`, `--cap-drop=ALL`, `--security-opt=no-new-privileges:true`, `--user=10001:10001`, CPU/memory/PID caps, and single-project bind mounts.
- **Controlled Dependency Installation & Caching**: Reads `requirements.txt`, validates against unsafe pip options, installs packages into a project-scoped `.codepilot_deps` directory inside a temporary bridged container, and caches by SHA-256 signature.
- **Long-Running Web Application Support (`web` Mode)**: Runs Flask and HTTP web apps in detached Docker containers mapped only to `127.0.0.1`, polls HTTP readiness up to a configurable startup timeout, captures startup/runtime logs, and provides **Start**, **Stop**, **Restart**, and **Live Preview** controls.
- **Incremental Project Editing**: Preserves existing workspace files, persisted entrypoints (`app.py`, `main.py`, `server.py`), execution modes, and dependencies across follow-up agent runs.
- **Interactive Web IDE**:
  - Multi-tab **Monaco Editor** with dirty-buffer protection (agent disk updates never silently overwrite unsaved edits).
  - Hierarchical **File Explorer** with file search, creation, and deletion.
  - **Terminal**, **Test Results** (parsed JUnit XML case breakdown), **Execution History**, and **Agent Activity** timeline with real-time progress and cancellation.
- **Reliability & Safety Guarantees**:
  - Transactional file staging (`StagedFileBatch`) with automatic rollback and DB-to-workspace reconciliation.
  - Per-project concurrency lock enforcing a single active agent run per project.
  - Startup reconciliation marking orphaned active runs as `failed` after unexpected backend restarts.

---

## How CodePilot AI Works

1. **Project Creation & Workspace Isolation**: Creating a project registers metadata in MySQL and initializes an isolated workspace folder under `workspaces/<project_id>/`.
2. **Submitting a Prompt (`Build & Run`)**: `AgentRunManager` acquires a per-project lock, creates an `AgentRun` record, seeds initial execution configuration from workspace files and prior run plans, and launches the LangGraph workflow in a background `asyncio.Task`.
3. **Planning & Task Decomposition**: The **Planner** agent generates an architectural summary, an execution configuration (`entrypoint`, `runtime`, `mode`, `args`), and ordered `RunTask` items saved to MySQL.
4. **Code Generation & Atomic Commit**: The **Developer** agent produces complete file specs (including `requirements.txt` if third-party packages are needed). Files are staged, written atomically, and recorded as versioned `ProjectFile` snapshots.
5. **Sandbox Execution**:
   - If `requirements.txt` changed or hasn't been cached, `pip install` runs inside an isolated dependency container targeting `/workspace/.codepilot_deps`.
   - For `script`, `cli`, and `module` modes, the app runs in an ephemeral `--network=none` container with a bounded timeout (default 15s).
   - For `web` mode, `WebServerManager` starts a detached container with a loopback port (`127.0.0.1:0:<port>`) and polls `GET /` for HTTP readiness up to the startup timeout, keeping the server alive once ready.
6. **Automated Testing**: The **Tester** agent generates `pytest` unit tests under `tests/`. The test runner executes `pytest` with JUnit XML reporting inside a `--network=none` container and stores structured `TestResult` counts and individual test cases in MySQL.
7. **Self-Healing Debug Loop**: If app execution, dependency installation, or `pytest` fails, diagnostic context (command, exit code, stdout, stderr, failure classification, workspace files) is passed to the **Debugger** agent. It patches source files, `requirements.txt`, or execution config and re-runs verification (capped at `HARD_MAX_DEBUG_ITERATIONS = 3`).
8. **Finalization & Manual Interaction**: Once app execution and `pytest` pass (or retries are exhausted), `finalize_terminal_run` records the terminal status (`completed` or `completed_with_failures`). Users can further edit files in Monaco, run files with custom arguments/stdin/env vars, run `pytest`, or interact with running Flask apps in the Live Preview panel.

---

## Multi-Agent Architecture

All agents use Gemini's structured JSON output mode (`response_schema`) defined in `backend/app/schemas/agent_outputs.py` and run within `AgentWorkflowState` (`backend/app/agents/state.py`).

| Agent | Schema Output | Responsibilities |
| :--- | :--- | :--- |
| **Planner** | `PlannerOutput` | Analyzes the user prompt, existing workspace files, and persisted execution config; breaks work into ordered `RunTask` items; selects `entrypoint` and `execution` (`mode`: `web`, `cli`, `script`, or `module`, plus smoke-test `args`). |
| **Developer** | `DeveloperOutput` | Generates or incrementally updates Python 3.11 source files and `requirements.txt`; preserves existing files, entrypoints, and dependencies during incremental edits; ensures web apps bind `0.0.0.0` without reloader/blocking `input()`. |
| **Tester** | `TesterOutput` | Generates deterministic `pytest` unit tests under `tests/` (using in-process test clients such as Flask `test_client()` rather than binding live sockets) covering normal and edge-case behavior. |
| **Debugger** | `DebuggerOutput` | Inspects structured failure diagnosis (`missing_dependency`, `dependency_install_error`, `missing_cli_args`, `web_server_in_script_mode`, `web_startup_timeout`, `runtime_error`, or failing `pytest` cases); updates source files, `requirements.txt`, or `execution` config while preserving valid entrypoints. |

### Workflow Routing Rules

- `START -> planner -> developer -> execute_app`
- After `execute_app`:
  - Passes -> `generate_tests` (first time) or `execute_tests` (if tests already exist)
  - Fails & `debug_iteration < max_debug_iterations` -> `debugger`
  - Fails & retries exhausted (unless CLI printed usage with empty args) -> `finalize`
- `generate_tests -> execute_tests`
- After `execute_tests`:
  - All tests pass (`total_tests > 0`, `failed == 0`, `errors == 0`, not timed out) -> `finalize` (`completed`)
  - Fails & `debug_iteration < max_debug_iterations` -> `debugger`
  - Fails & retries exhausted -> `finalize` (`completed_with_failures`)
- `debugger -> execute_app` (re-validates app execution and then re-runs `execute_tests`)

---

## Architecture Diagram

### System & Sandbox Architecture

```mermaid
flowchart TD
    User["Developer Browser (React + Monaco UI)"] -->|"REST API /api/v1"| API["FastAPI Backend (Uvicorn)"]
    User -->|"Live Preview iframe (127.0.0.1:ephemeral_port)"| WebBox["Managed Web Container (Flask / HTTP)"]

    API --> RunMgr["AgentRunManager (Per-Project Lock)"]
    API --> ExecSvc["ExecutionService"]
    API --> FileMgr["WorkspaceManager (Path & Symlink Guard)"]

    RunMgr --> Graph["LangGraph StateGraph (Planner / Developer / Tester / Debugger)"]
    Graph -->|"Structured JSON"| Gemini["Google Gemini API (google-genai)"]
    Graph --> ExecSvc

    API --> DB[("MySQL 8.0 (SQLAlchemy Async + Alembic)")]
    ExecSvc --> DB
    RunMgr --> DB

    ExecSvc --> Sandbox["DockerSandboxExecutor"]
    ExecSvc --> WebMgr["WebServerManager (Readiness Probe)"]

    Sandbox -->|"--network=bridge (pip install)"| DepsBox["Dependency Container (.codepilot_deps)"]
    Sandbox -->|"--network=none (ephemeral)"| RunBox["Script / CLI / Pytest Container"]
    WebMgr -->|"--network=bridge + 127.0.0.1:0:5000"| WebBox

    FileMgr <-->|"Bind Mount /workspace"| WS[("Project Workspaces (./workspaces/project_id)")]
    DepsBox <--> WS
    RunBox <--> WS
    WebBox <--> WS
```

### Multi-Agent StateGraph Workflow

```mermaid
flowchart LR
    S(["START"]) --> P["planner"]
    P --> D["developer"]
    D --> EA["execute_app"]

    EA -->|"Pass (no tests yet)"| GT["generate_tests"]
    EA -->|"Pass (tests exist)"| ET["execute_tests"]
    EA -->|"Fail and retries left"| DBG["debugger"]
    EA -->|"Fail and retries exhausted"| FIN["finalize"]

    GT --> ET
    ET -->|"All tests pass"| FIN
    ET -->|"Fail and retries left"| DBG
    ET -->|"Fail and retries exhausted"| FIN

    DBG --> EA
    FIN --> E(["END"])
```

---

## Technology Stack

| Layer | Technologies |
| :--- | :--- |
| **Frontend** | React 18 (`^18.3.1`), TypeScript (`^5.6.3`), Vite (`^6.0.0`), Tailwind CSS v4 (`@tailwindcss/vite`), Monaco Editor (`@monaco-editor/react`, `monaco-editor`) |
| **Backend API** | Python 3.11+, FastAPI (`>=0.115.0`), Uvicorn (`uvicorn[standard]`), Pydantic Settings (`>=2.6.0`) |
| **AI & Orchestration** | LangGraph (`>=1.0.0`), Google GenAI SDK (`google-genai>=1.0.0`, default `gemini-2.5-flash`) |
| **Database & ORM** | MySQL 8.0 (`mysql:8.0`), SQLAlchemy 2.0 Async (`sqlalchemy[asyncio]`), `aiomysql`, `cryptography`, Alembic (`>=1.14.0`) |
| **Container Sandbox** | Docker Engine / Docker Desktop, Docker Compose, custom `python:3.11-slim` sandbox image (`codepilot-sandbox-python:3.11`) with `pytest` |
| **Testing** | Backend: `pytest`, `pytest-asyncio`, `httpx`, `aiosqlite`; Frontend: `vitest`, `@testing-library/react`, `@testing-library/jest-dom`, `jsdom` |

---

## Project Folder Structure

```text
CodePilot-AI/
├── .env.example                           # Environment variable template
├── .gitignore
├── docker-compose.yml                     # MySQL 8.0 & sandbox-python image build config
├── backend/
│   ├── alembic.ini                        # Alembic configuration
│   ├── pyproject.toml                     # Python package, dependencies, and pytest config
│   ├── alembic/
│   │   ├── env.py                         # Async Alembic migration runner
│   │   └── versions/
│   │       ├── 0001_initial_schema.py     # projects, agent_runs, run_tasks, project_files, execution_logs, test_results
│   │       └── 0002_phase2_execution_history.py
│   ├── docker/
│   │   └── python-sandbox.Dockerfile      # Python 3.11-slim non-root (10001:10001) + pytest image
│   ├── app/
│   │   ├── main.py                        # FastAPI app factory, CORS, lifespan startup/shutdown
│   │   ├── core/
│   │   │   ├── config.py                  # Pydantic Settings & validation
│   │   │   └── runtime.py                 # Enabled runtime registry (python-3.11)
│   │   ├── agents/
│   │   │   ├── graph.py                   # LangGraph StateGraph definition
│   │   │   ├── nodes.py                   # Planner, Developer, Execute, Tester, Debugger, Finalize nodes
│   │   │   ├── prompts.py                 # System instructions and prompt builders
│   │   │   └── state.py                   # AgentWorkflowState and token accounting
│   │   ├── api/
│   │   │   ├── dependencies.py            # FastAPI dependency injection providers
│   │   │   └── v1/
│   │   │       ├── router.py              # /api/v1 router registration
│   │   │       ├── health.py              # GET /health
│   │   │       ├── projects.py            # Project CRUD endpoints
│   │   │       ├── files.py               # Workspace file CRUD endpoints
│   │   │       ├── executions.py          # Sandbox execution & history endpoints
│   │   │       ├── web.py                 # Managed web server start/stop/restart/status/logs
│   │   │       └── runs.py                # Agent run creation, polling, cancel, tasks/files/tests
│   │   ├── db/
│   │   │   ├── base.py                    # SQLAlchemy declarative Base & dialect types
│   │   │   ├── session.py                 # Async engine, sessionmaker, connectivity check
│   │   │   ├── models/                    # ORM models (Project, AgentRun, RunTask, ProjectFile, ExecutionLog, TestResult)
│   │   │   └── repositories/              # Async data-access repositories
│   │   ├── schemas/                       # Pydantic request/response & LLM structured schemas
│   │   └── services/
│   │       ├── agent_run_service.py       # AgentRunManager & AgentRunService
│   │       ├── execution_service.py       # ExecutionService (runs, deps, web server coordination)
│   │       ├── project_service.py         # Project lifecycle & workspace cleanup
│   │       ├── pytest_parser.py           # Structured JUnit/stdout pytest parser
│   │       ├── sandbox_executor.py        # Hardened Docker CLI runner & command builder
│   │       ├── web_server_manager.py      # Detached web container lifecycle & HTTP readiness probe
│   │       ├── workspace_manager.py       # Path-safe workspace I/O & atomic batch staging
│   │       └── llm/
│   │           └── gemini_client.py       # Async Gemini client with retries & schema validation
│   └── tests/                             # Automated backend pytest suite (78 tests)
├── frontend/
│   ├── index.html
│   ├── package.json
│   ├── tsconfig.json
│   ├── vite.config.ts                     # Vite dev server (5173) + /api proxy to 8000
│   ├── vitest.config.ts
│   └── src/
│       ├── App.tsx                        # Top-level layout & modal orchestration
│       ├── main.tsx
│       ├── monacoSetup.ts                 # Local Monaco worker setup
│       ├── types/api.ts                   # TypeScript API contracts
│       ├── hooks/useProjectWorkspace.ts   # Workspace, editor, polling, sandbox & web server state
│       ├── services/                      # Typed fetch clients (apiClient, project, file, execution, run, health)
│       ├── utils/runUtils.ts              # Stage derivation, progress calculation, HTML preview assembly
│       ├── components/
│       │   ├── layout/Header.tsx
│       │   ├── projects/                  # CreateProjectModal, EditProjectModal, ProjectSidebar, ProjectsManagerModal
│       │   └── workspace/                 # CodeEditorPanel, ExplorerTree, LivePreviewPanel, TerminalPanel, TestResultsPanel, AgentActivityPanel, RunHistoryPanel, RunConfigPopover, AgentPromptPopover, etc.
│       └── tests/                         # Vitest + Testing Library test suites (15 tests)
└── workspaces/                            # Runtime directory for per-project generated code (gitignored)
```

---

## Installation & Setup (Windows)

### Prerequisites

- **Windows 10/11** with **PowerShell**
- **Python 3.11+** (`python --version`)
- **Node.js 20+** and **npm** (`node --version`, `npm --version`)
- **Docker Desktop for Windows** (running, Linux containers enabled)
- **Google Gemini API Key** (from Google AI Studio)

### 1. Clone the Repository

```powershell
git clone <your-repository-url>
cd CodePilot-AI
```

### 2. Configure Environment Variables

Copy `.env.example` to `.env` in the repository root and fill in your credentials (see [Environment Variables Configuration](#environment-variables-configuration)):

```powershell
Copy-Item .env.example .env
```

### 3. Build the Docker Sandbox Image & Start MySQL

From the repository root:

```powershell
# Start MySQL 8.0 container
docker compose up -d mysql

# Build the hardened Python 3.11 sandbox image
docker compose --profile sandbox build sandbox-python
```

Verify the image and database container:

```powershell
docker images codepilot-sandbox-python:3.11
docker compose ps
```

### 4. Set Up the Python Backend

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e ".[dev]"
cd ..
```

### 5. Set Up the React Frontend

```powershell
cd frontend
npm install
cd ..
```

---

## Environment Variables Configuration

Settings are loaded from `../.env` or `.env` via `pydantic-settings` (`backend/app/core/config.py`). **Never commit your `.env` file.**

| Variable | Default / Example | Description |
| :--- | :--- | :--- |
| `APP_NAME` | `CodePilot AI` | FastAPI application title |
| `APP_ENV` | `development` | Runtime environment label |
| `APP_VERSION` | `0.1.0` | API version string |
| `API_V1_PREFIX` | `/api/v1` | Base prefix for REST endpoints |
| `CORS_ORIGINS` | `http://localhost:5173` | Comma-separated or JSON list of allowed browser origins |
| `MYSQL_HOST` | `127.0.0.1` | MySQL host |
| `MYSQL_PORT` | `3306` *(use `3307` for Docker Compose MySQL)* | MySQL port (`docker-compose.yml` exposes `3307:3306` by default) |
| `MYSQL_USER` | `codepilot` | MySQL application user |
| `MYSQL_PASSWORD` | `your_mysql_password` | MySQL password (placeholder — set your own) |
| `MYSQL_ROOT_PASSWORD` | `your_mysql_root_password` | MySQL root password for Docker Compose |
| `MYSQL_DATABASE` | `codepilot` | MySQL database name |
| `DATABASE_URL` | *(optional override)* | Optional full async SQLAlchemy DSN (overrides `MYSQL_*` fields) |
| `DEFAULT_RUNTIME` | `python-3.11` | Default project runtime profile |
| `MAX_DEBUG_ITERATIONS` | `3` | Maximum automatic debugger retries (hard-capped at `3`) |
| `GEMINI_API_KEY` | `your_gemini_api_key_here` | Google Gemini API key (required to start agent runs) |
| `GEMINI_MODEL` | `gemini-2.5-flash` | Gemini model ID used for structured generation |
| `GEMINI_TEMPERATURE` | `0.2` | Sampling temperature (`0.0` – `2.0`) |
| `GEMINI_MAX_RETRIES` | `2` | Retries on transient `429` / `5xx` Gemini errors |
| `WORKSPACE_ROOT` | `./workspaces` | Host directory where project workspaces are stored |
| `WORKSPACE_MAX_FILE_BYTES` | `1048576` | Max file size allowed in workspace CRUD (1 MB) |
| `SANDBOX_PYTHON_IMAGE` | `codepilot-sandbox-python:3.11` | Docker image used for sandbox execution |
| `SANDBOX_DEFAULT_TIMEOUT_SECONDS` | `15` | Default execution timeout for `script`, `cli`, `module`, and `pytest` |
| `SANDBOX_MAX_TIMEOUT_SECONDS` | `60` | Maximum allowed execution timeout |
| `SANDBOX_CPU_LIMIT` | `1.0` | CPU quota per sandbox container |
| `SANDBOX_MEMORY_LIMIT_MB` | `256` | Memory + swap limit for app/test containers (MB) |
| `SANDBOX_PIDS_LIMIT` | `64` | Max processes/threads per container |
| `SANDBOX_TMPFS_SIZE_MB` | `64` | Writable `/tmp` tmpfs size (MB) |
| `SANDBOX_MAX_OUTPUT_BYTES` | `262144` | Bounded stdout/stderr capture size per stream (256 KB) |
| `SANDBOX_USER` | `10001:10001` | Non-root UID:GID inside sandbox containers |
| `SANDBOX_WEB_PORT` | `5000` | Default internal container port for `web` mode |
| `SANDBOX_WEB_STARTUP_TIMEOUT_SECONDS` | `15` | Startup HTTP readiness timeout for `web` mode |
| `VITE_API_BASE_URL` | `http://127.0.0.1:8000/api/v1` | Backend API URL used by the frontend (defaults to `/api/v1` via Vite proxy if unset) |

> **Important Note on `MYSQL_PORT`**: `docker-compose.yml` maps `${MYSQL_PORT:-3307}:3306` on the host so it does not collide with any local MySQL installation on port `3306`. When using the Docker Compose MySQL container, set `MYSQL_PORT=3307` in your `.env`.

---

## Database Setup & Migrations

CodePilot AI uses **Alembic** with async SQLAlchemy (`aiomysql`) to manage 6 core tables:
- `projects` — Project metadata and selected runtime (`python-3.11`)
- `agent_runs` — Run lifecycle state, plan JSON, debug counts, error summaries, and token usage
- `run_tasks` — Ordered implementation tasks created by the Planner agent
- `project_files` — Versioned file snapshots attributed to `developer`, `debugger`, `tester`, or `user`
- `execution_logs` — Command, exit code, stdout, stderr, timeout flag, and duration for every sandbox run
- `test_results` — Parsed `pytest` counts and per-test case details linked to an `ExecutionLog`

With the MySQL container healthy and `.env` configured, run migrations from the `backend/` directory:

```powershell
cd backend
.\.venv\Scripts\alembic.exe upgrade head
```

---

## Running the Backend & Frontend

### 1. Start the Backend API Server

From the `backend/` directory (keep `--workers 1` / default single worker, as `AgentRunManager` and `WebServerManager` maintain in-process per-project locks and container state):

```powershell
cd backend
.\.venv\Scripts\uvicorn.exe app.main:app --reload --port 8000
```

Verify API health at `http://127.0.0.1:8000/api/v1/health` (or interactive OpenAPI docs at `http://127.0.0.1:8000/docs`).

### 2. Start the Frontend Development Server

In a second PowerShell terminal, from the `frontend/` directory:

```powershell
cd frontend
npm run dev
```

Open `http://localhost:5173` in your browser. Vite proxies `/api` requests to `http://127.0.0.1:8000`.

---

## How to Use the Application

1. **Create a Project**: Click **Create First Project** (or **Projects** in the top navigation), enter a project name and optional description, and select the `python-3.11` runtime.
2. **Generate an App with `Build & Run`**:
   - Click **Build & Run** in the editor toolbar, enter a prompt (for example, *"Build a Student Management System web app using Flask"* or *"Build a CLI calculator with argparse"*), choose max debug iterations (`1`–`3`), and start the run.
   - Track real-time progress across **Planning -> Coding -> Testing -> Debugging** in the **Agent Activity** panel.
3. **Inspect & Edit Code**:
   - Browse generated files in the **Explorer** tree and edit them in the multi-tab **Monaco Editor** (`Ctrl+S` / `Cmd+S` to save).
4. **Run Code & Configure Execution (`Run File`)**:
   - Open the dropdown next to **Run File** to configure **Program Arguments**, **Standard Input**, **Environment Variables**, and **Execution Mode**:
     - `script`: Runs `python3 -u <file>` once with a 15s default timeout.
     - `cli`: Runs `python3 -u <file> <args...>` once.
     - `module`: Runs `python3 -m <module> <args...>`.
     - `web`: Starts a long-running web server (e.g., Flask) in a detached container, waits for HTTP readiness, and exposes a live preview URL.
5. **Run Tests (`Run Tests`)**: Executes `pytest` inside an isolated `--network=none` container and displays pass/fail breakdowns in the **Test Results** tab.
6. **Use Live Preview & Server Controls**:
   - For `web` projects, use **Start**, **Stop**, and **Restart** in the **Preview** or editor toolbar.
   - Once **Running**, the **Live Preview** panel renders the live Flask/HTTP application inside an `<iframe>` and provides a clickable `http://127.0.0.1:<port>` link to open in a new tab.
   - Any startup tracebacks or runtime logs appear in the **Terminal** tab.

---

## Docker Execution & Sandbox Security

All user and AI-generated code runs inside Docker containers built from `backend/docker/python-sandbox.Dockerfile` (`python:3.11-slim` with `pytest` pre-installed).

| Security / Isolation Control | Short-Lived (`script`, `cli`, `module`, `pytest`) | Dependency Install (`pip install`) | Web Mode (`web`) |
| :--- | :--- | :--- | :--- |
| **Network** | `--network=none` | `--network=bridge` | `--network=bridge` with `-p 127.0.0.1:0:<port>` (loopback only) |
| **User** | `--user=10001:10001` (non-root) | `--user=10001:10001` | `--user=10001:10001` |
| **Root Filesystem** | `--read-only` | `--read-only` | `--read-only` |
| **Temporary Storage** | `--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=64m` | `--tmpfs=/tmp:...,size=256m` | `--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=64m` |
| **Capabilities & Privs** | `--cap-drop=ALL`, `--security-opt=no-new-privileges:true` | `--cap-drop=ALL`, `--security-opt=no-new-privileges:true` | `--cap-drop=ALL`, `--security-opt=no-new-privileges:true` |
| **Resource Caps** | `--cpus=1.0`, `--memory=256m`, `--pids-limit=64` | `--cpus=1.0`, `--memory=512m`, `--pids-limit=64` | `--cpus=1.0`, `--memory=256m`, `--pids-limit=64` |
| **Filesystem Mount** | Single project workspace bind mount (`/workspace`) | Single project workspace bind mount (`/workspace`) | Single project workspace bind mount (`/workspace`) |
| **Timeout Policy** | Fixed lifetime timeout (default 15s, max 60s) | Install timeout (default 120s) | Startup HTTP readiness timeout only (default 15s); stays running until stopped |

Additional defense-in-depth protections implemented in the backend:
- **Command Guards**: `_assert_safe_docker_command`, `_assert_safe_deps_docker_command`, and `_assert_safe_web_docker_command` reject `--privileged`, Docker socket mounts (`docker.sock`, `docker_engine`), `--network=host`, and unexpected `-v`/`--volume` flags.
- **Path & Env Validation**: `WorkspaceManager` blocks path traversal (`..`), absolute paths, control characters, `.git`, `.codepilot_deps`, and symlinks. `validate_env_vars_dict` blocks overriding reserved keys (`PATH`, `HOME`, `PYTHONPATH`, `LD_PRELOAD`, `GEMINI_API_KEY`, `DATABASE_URL`, `MYSQL_PASSWORD`).
- **Requirements Validation**: Rejects unsafe `pip` flags in `requirements.txt` (`-t`, `--target`, `--prefix`, `--root`, `--user`, `-e /`, `file://`).

---

## API Overview

All endpoints are served under `/api/v1`:

| Category | Method & Endpoint | Description |
| :--- | :--- | :--- |
| **Health** | `GET /health` | API readiness, MySQL connectivity, and supported runtimes |
| **Projects** | `POST /projects`, `GET /projects`, `GET /projects/{id}`, `PATCH /projects/{id}`, `DELETE /projects/{id}` | Manage projects (deleting stops active web server and deletes workspace) |
| **Files** | `GET /projects/{id}/files`, `POST /projects/{id}/files`, `GET/PUT/PATCH/DELETE /projects/{id}/files/content` | CRUD operations on files inside a project's workspace |
| **Executions** | `POST /projects/{id}/executions`, `GET /projects/{id}/executions`, `GET /projects/{id}/executions/{exec_id}` | Execute code (`script`, `cli`, `module`, `web`) or `pytest` and query persisted logs |
| **Web Preview** | `POST /projects/{id}/web/start`, `POST /projects/{id}/web/stop`, `POST /projects/{id}/web/restart`, `GET /projects/{id}/web/status`, `GET /projects/{id}/web/logs` | Manage long-running web server containers, preview URLs, and logs |
| **Agent Runs** | `POST /projects/{id}/runs`, `GET /projects/{id}/runs`, `GET /projects/{id}/runs/{run_id}`, `POST /projects/{id}/runs/{run_id}/cancel` | Start, inspect, list, and cancel autonomous LangGraph runs |
| **Run Observability** | `GET /projects/{id}/runs/{run_id}/tasks`, `/files`, `/tests` | Inspect ordered tasks, versioned file snapshots, and parsed `pytest` results |

---

## Testing Instructions

All automated tests use deterministic mocks/fakes for Gemini and Docker subprocesses plus SQLite in-memory/temp databases, so they run fast without requiring external API keys or a live MySQL instance.

### Backend Tests (`pytest`)

From the `backend/` directory:

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest tests -v
```

Test coverage across `backend/tests/` (78 tests total):
- `test_health.py` — Health check & DB unreachable degradation
- `test_projects.py` — Project CRUD, validation, pagination
- `test_files_api.py` & `test_workspace_manager.py` — File CRUD, path traversal, symlink rejection, size/UTF-8 limits
- `test_migrations.py` — Alembic SQLite upgrade/downgrade & offline MySQL DDL generation
- `test_gemini_client.py` — API key handling, structured parsing, retry/rate-limit handling
- `test_pytest_parser.py` — Structured JUnit marker parsing & zero-test detection
- `test_sandbox_executor.py` & `test_executions_api.py` — Security flags, CLI/module modes, stdin/env vars, dependency caching, timeouts, API persistence
- `test_web_server.py` — Web server startup, HTTP readiness polling, Stop/Restart, project separation, crash/timeout error capture, `/web/*` APIs, unchanged CLI/pytest behavior
- `test_agent_workflow.py`, `test_incremental_entrypoint_workflow.py`, & `test_runs_api.py` — LangGraph routing, bounded debug retries, atomic file rollback, incremental entrypoint preservation (`app.py`, `main.py`, `server.py`), concurrency locks, and cancellation cleanup

### Frontend Tests & Production Build (`vitest` & `vite`)

From the `frontend/` directory:

```powershell
cd frontend

# Run Vitest unit & component tests (15 tests across 3 files)
npm test -- --run

# Run TypeScript type checking
npm run typecheck

# Build production bundle
npm run build
```

---

## Screenshots

> Add screenshots captured from your local running instance under `docs/screenshots/` and update the image paths below.

| View | Preview |
| :--- | :--- |
| **Workspace Overview (Explorer, Monaco Editor, Agent Activity)** | `![Workspace Overview](docs/screenshots/workspace-overview.png)` |
| **Live Web Application Preview (Flask App Running in Docker)** | `![Live Web Preview](docs/screenshots/live-preview.png)` |
| **Terminal & Pytest Results Drawer** | `![Test Results](docs/screenshots/test-results.png)` |

---

## Future Improvements

- **Additional Language Runtimes**: Extend `RUNTIME_REGISTRY` (`backend/app/core/runtime.py`) and Docker sandbox images to support Node.js/TypeScript, Java, and C++ alongside Python 3.11.
- **Real-Time Log Streaming**: Stream stdout/stderr over WebSockets or Server-Sent Events (SSE) during long dependency installs and active runs instead of polling.
- **Multi-Worker State Coordination**: Externalize `AgentRunManager` locks and `WebServerManager` container state (e.g., via Redis) to support multi-worker Uvicorn deployments.
- **Authentication & Multi-User Support**: Add user accounts and per-user project authorization for hosted multi-tenant deployments.

---

## Author

Developed by **Harika** as an end-to-end autonomous AI software engineering platform.

- GitHub: `https://github.com/<your-username>`
- LinkedIn: `https://www.linkedin.com/in/<your-profile>`
