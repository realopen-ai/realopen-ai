# RealOpen-AI

A self-hosted AI workspace for local chat, voice conversations, coding, and document creation.

RealOpen-AI runs language models through Ollama on your machine, with a FastAPI backend and a React interface. It includes a tool-using general assistant, a dedicated coder agent, persistent memory, document retrieval, and reusable skills. Hardware profiles select separate models for chat, coding, voice, vision, and embeddings.

## Features

- **Chat and agent tools:** streaming Markdown, reasoning and tool-call details, image input, web search and page fetching, Python execution, and conversation search.
- **Persistent conversations:** incremental response saving, user interruption badges, and text-stream reconnection after a page reload. Navigating within the app does not abort text generation or an active voice call.
- **Voice calls:** speech recognition → the agent loop → streamed speech synthesis, with microphone mute, barge-in, voice selection, playback speed, and built-in or custom personas. The call interface supports a minimized floating overlay.
- **Coding workspaces:** a dedicated coder can automatically create a Docker sandbox for a conversation. Browse files, inspect highlighted code and diffs, watch command output, use an independent interactive shell, and preview running applications.
- **Brain:** manage memories, browse history, configure tools, create or import local skills, and connect services over MCP, with a key or by signing in through the browser, and a permission for each of their tools. Skills can be global or assigned to general, coder, or voice roles; routing exposes short metadata and loads instructions and resources on demand.
- **Learn:** Markdown study notes and flashcards backed by PostgreSQL. Create, search, pin and edit notes, generate grounded notes from chat or retrieved document excerpts, review focused AI rewrite proposals, and convert notes or selected sections into flashcards. Study decks with persistent SM-2-based spaced repetition, daily reviews, local TTS and keyboard shortcuts. Notes and decks preserve source links; chat artifacts open Learn or a focused right-panel study session.
- **Documents and assets:** upload documents for retrieval-augmented answers, manage templates and generated files, and generate spreadsheets, presentations, PDF reports, and Word documents. Image generation is an optional hardware-dependent module.
- **Personalization:** model and tool settings, theme accents, English/French/Arabic interfaces with RTL support, and completion notifications with configurable sound and browser notifications.

Local inference does not require a paid cloud LLM API. **Local-first does not mean every feature is offline:** initial setup downloads images, packages, and model weights; web search, page fetching, dependency installation, optional remote access, and explicitly configured external providers use the network. Once the necessary models are cached, local chat and voice can run without those online features.

## Quick start

The simplest way on every system. It needs no Docker, installs what is missing and may ask for your password. The first start downloads several gigabytes and takes a while; you then choose models that fit your computer in the browser.

**Windows 10/11:** open PowerShell as administrator, run `wsl --install -d Ubuntu`, and restart if Windows asks for it. Open **Ubuntu** from the Start menu and follow the Linux steps there. Keep the project in Ubuntu's home folder, not under `/mnt/c`. For an NVIDIA graphics card, install the normal Windows driver, nothing inside Ubuntu.

WSL uses only half of the computer's memory unless told otherwise, and the app suggests models for what it sees. With 16 GB or more, you can give it more: put these lines in the file `.wslconfig` in your Windows user folder (`C:\Users\<you>`), then run `wsl --shutdown` in PowerShell and open Ubuntu again.

```ini
[wsl2]
memory=12GB
```

**Linux (Ubuntu or Debian) and macOS:**

```sh
cd ~
git clone https://github.com/realopen-ai/realopen-ai.git
cd realopen-ai
bash scripts/start-native.sh
```

If `git` is missing on Linux, run `sudo apt update && sudo apt install -y git` first. On other Linux distributions, the launcher lists what you need to install yourself.

When it says **RealOpen-AI ready**, open **http://127.0.0.1:8000**. Keep the terminal open while you use the app and press Ctrl+C to stop it. To start it again, run the last two commands. To update, run `git pull` before them.

AMD and Intel graphics cards are treated as CPU-only when choosing models.

## Run directly on the host

Run `bash scripts/start-native.sh` on macOS/Linux; on Windows, run it inside WSL. Add `--dev` for hot reload. The launcher prepares dependencies, runs a private PostgreSQL/pgvector and Valkey instance, and serves the app without Docker. Coder sandboxes still use Docker.

On a Mac, `make desktop` puts the same version in a window of its own: open `desktop/dist/RealOpen-AI.app`, or move it to Applications first. Closing the window frees its memory and the app goes on; quitting stops everything. See [desktop/README.md](desktop/README.md).

Custom service URLs and explicit managed/external modes go in `.env.native`; see [.env.native.example](.env.native.example). All application storage stays under root `data/`. Existing Docker users must migrate named volumes before starting the new bind-mount setup. See [native startup and storage migration](scripts/README.md#native-application-startup) for commands, platform support and migration safeguards.

## Architecture

```mermaid
flowchart TB
    Browser["Browser · React / Vite / TypeScript"]
    Gateway["Vite proxy (development) / Nginx (production)"]

    subgraph Compose["Docker Compose"]
        API["FastAPI · general agent + coder agent"]
        DB["PostgreSQL + pgvector · messages, memory, documents, command history"]
        Cache["Valkey · Redis-compatible cache"]
        Search["SearxNG · web search"]
        subgraph Monitoring["Optional monitoring · make monitor"]
            Metrics["VictoriaMetrics · :8428"]
            Grafana["Grafana dashboards · :3000"]
            Exporter["Node Exporter · :9100"]
        end
    end

    subgraph Host["Native host services"]
        Ollama["Ollama · language, vision, embedding models"]
        Runtime["Host runtime · :8766"]
        Voice["ASR + TTS · platform-specific acceleration"]
        Sandbox["Docker sandboxes · persistent /workspace storage"]
    end

    Browser --> Gateway --> API
    API --> Ollama
    API --> DB
    API --> Cache
    API --> Search
    API --> Runtime
    Runtime --> Voice
    Runtime --> Sandbox
    Metrics -.->|"scrape /metrics"| API
    Metrics -.->|"scrape system metrics"| Exporter
    Grafana -->|"query metrics"| Metrics
    Browser -.->|"optional dashboards"| Grafana
```

### Responsibilities

| Component | Responsibility |
| --- | --- |
| Frontend | React, Vite, TypeScript, Tailwind, Zustand, React Router, Markdown/syntax highlighting, and xterm terminals |
| Backend | FastAPI, async SQLAlchemy, Alembic migrations, agent loops, tool orchestration, persistence, and streaming |
| Ollama | Native host inference; avoids placing model inference inside the application containers |
| Host runtime | Native speech processing and Docker sandbox management, reached by the backend through `host.docker.internal` |
| Sandbox containers | Isolated coding environments with Python, uv, Bun, Node.js, Git, SQLite, and project helpers |
| PostgreSQL + pgvector | Application records and vector retrieval |
| Valkey / SearxNG | Redis-compatible caching and self-hosted search aggregation |
| Optional monitoring | VictoriaMetrics, Grafana, and exporters |

Text responses use SSE. Voice and terminal sessions use WebSockets. The backend owns active text-generation tasks independently of the browser connection and persists response progress. Reconnection after a browser reload is supported while the backend process remains alive; this is not durable job recovery across a backend restart.

## Getting started

### Requirements

- Git, Make, and Docker with Docker Compose.
- Python **3.11+** and Poetry for the native host runtime and local backend tooling.
- Enough RAM/VRAM and disk space for your selected models, Docker images, and generated workspaces.
- Node.js **24** and npm if running frontend tests or developing outside Docker.

Use macOS, Linux, or Windows through **WSL2** with Docker Desktop integration. The shell scripts and Makefile assume a Unix-like shell. On Apple Silicon, the voice installer supports the native MLX path; other platforms use the available native speech runtime. Actual acceleration depends on the hardware and installed packages.

On Linux without Docker Desktop, install [Docker Engine](https://docs.docker.com/engine/install/) with its Compose plugin and allow your user to use it: `sudo usermod -aG docker $USER`, then log out and in again.

### First run

```sh
git clone https://github.com/realopen-ai/realopen-ai.git
cd realopen-ai

# Install host runtime dependencies, detect hardware, configure .env,
# install/start Ollama, and download models.
make setup

# Start the app in development mode.
make
```

Open **http://localhost:5173**. The web setup flow and settings expose model/dependency installation and configuration. Initial downloads and builds can take time.

`make` defaults to `make dev`, **not production**. Startup creates `.env` if needed, attempts to start Ollama and the host runtime, and builds the sandbox image if missing. Run `make setup` explicitly for first-time model setup.

For production:

```sh
make up
```

Open **http://localhost** (or the port configured with `NGINX_PORT`). Production serves the frontend through Nginx; development uses Vite's API/WebSocket proxy.

### Use it from your phone or another computer

The app opens only on the computer it runs on. To allow every device on your network, turn on **Settings → General → Open to my network**, or run `make network-on`; both show the address to open. `make network-off` closes it again, and `make network` tells the current state. The choice is kept as `APP_BIND` in `.env`.

There is no sign-in: everyone on that network can read your chats and files and use the app, so open it only on a network you trust. Browsers allow the microphone only on `localhost` or over HTTPS, so voice input does not work on other devices. If Docker Engine runs inside WSL without Docker Desktop, Windows also has to forward the port to WSL.

### Use it away from home

`make tunnel` opens the production version (`make up`) to the internet through [ngrok](https://ngrok.com). Put your ngrok token into `NGROK_AUTHTOKEN` in `.env` first. It asks you for a password, then prints the address and the user name. Whoever has these can use the whole app, so share them with nobody. `make tunnel-off` or `make down` closes it. Another tunnel or proxy that you start yourself asks for no password: point it to port 8081 of the `nginx` container, or give it a sign-in of its own.

### Web search providers

Setup recommends SearXNG, but you can choose any combination of providers or disable all for offline use. Change your choices later in **Brain → Tools → Web Search**. Preferences are saved in PostgreSQL; enabled providers search in parallel.

`make startup` prepares both bundled Docker images without starting their containers. After backend startup, the host runtime starts or stops SearXNG and Degoog according to the saved choices. Disabling Web Search stops both bundled services while preserving individual provider preferences. Runtime status appears in Brain → Tools; unavailable Docker or host runtime is retried automatically. Explicit custom/external URLs are queried when enabled but their containers are never managed.

The bundled interfaces are available only on localhost: **http://localhost:8080** for SearXNG and **http://localhost:4444** for Degoog. A fresh Degoog instance has no engines: unlock settings using the temporary password from `docker compose logs degoog`, then install web engines through its setup wizard. Engine configuration persists in `data/degoog/`. A ready container does not mean its upstream search engines are unblocked or configured.

For manual Docker-only operation, use `docker compose --profile search up -d searxng degoog`. While the backend is running, saved preferences take precedence over manual starts/stops. Bundled service restart policies are disabled so Docker cannot independently start a disabled provider. Google requires an API key and search engine ID; configure these in Brain → Tools. arXiv and Wikipedia use online APIs without local containers.

### Voice setup

Speech models are configured in the top-level `voice:` section of [profiles.yml](profiles.yml). The current defaults are **Qwen3-ASR 0.6B** and **Pocket TTS**, with English speech configuration.

```sh
make voice-install
```

Voice settings support catalog voices and WAV-based custom voice cloning. Cloning requires accepting the model's terms at [kyutai/pocket-tts](https://huggingface.co/kyutai/pocket-tts) and authenticating on the host:

```sh
uvx hf auth login
```

Restart the host runtime after changing authentication if necessary. Do not commit tokens. Browser microphone permission is required; use localhost or HTTPS. Interface language support does not imply equivalent ASR/TTS language support.

### Coding workspaces

Delegating a coding task creates a default sandbox when the conversation has none. You can also create and manage workspaces from **Workspace → Sandboxes**, including CPU, RAM, and storage settings.

The right panel provides:

- A resizable file tree, syntax-highlighted file view, and resizable terminal.
- **Terminal** for agent command history and output; **User shell** for your own interactive session.
- A separate **Preview** tab with an editable local address.

Project helpers use **6969** for backend servers and **6767** for frontend servers. The preview prioritizes the frontend when available. Host access uses the published/assigned port; check the preview address rather than assuming a fixed port is free when multiple workspaces are running.

Workspace files live on the host under `data/sandboxes/` and are mounted at `/workspace`. Workspaces created before the storage migration keep using their Docker volume until migrated. Stopping or recreating the compute container preserves the files; deleting a workspace removes its data. Agent command history is stored in PostgreSQL.

## Configuration

| File / setting | Purpose |
| --- | --- |
| [profiles.yml](profiles.yml) | Hardware profiles and role-specific models; shared ASR/TTS defaults |
| [modules.yml](modules.yml) | Required assistant module and optional image-generation model requirements |
| [.env.example](.env.example) → `.env` | Application switches, service URLs, hardware profile, and voice tuning |
| `HARDWARE_PROFILE` | Select the detected or manually chosen profile |
| `ENABLED_MODULES` | Enable supported optional modules |
| `VOICE_RUNTIME_URL` | Backend address of the native host runtime |
| Settings UI | Model overrides, tools, voice, personas, appearance, language, and notifications |

Available profile families:

| Hardware | Profiles |
| --- | --- |
| CPU-only | `cpu_small`, `cpu_medium` |
| NVIDIA | `nvidia_small`, `nvidia_medium`, `nvidia_large`, `nvidia_xlarge` |
| Apple Silicon | `apple_small`, `apple_medium`, `apple_large`, `apple_xlarge` |

Model roles include `default` (general chat), `default_coder`, `default_utility`, `role_voice`, `default_vision`, and `default_embedding`. See `profiles.yml` for the actual model IDs and sizes rather than a duplicated model table.

## Commands

| Command | Purpose |
| --- | --- |
| `make` / `make dev` | Development environment with hot reload |
| `make dev-d` | Development environment in the background |
| `make setup` | First-time hardware and model setup |
| `make up` | Production environment |
| `make network` / `make network-on` / `make network-off` | Show, open or close access from your network |
| `make tunnel` / `make tunnel-off` | Open the production version to the internet with a password / close it |
| `make down` / `make re` | Stop services and the host runtime / restart development |
| `make logs` / `make logs-backend` | Follow application logs |
| `make health` | Check service health |
| `make detect-hardware` | Update hardware detection |
| `make pull-models` / `make pull-module-models` | Download profile / optional module models |
| `make voice-install` / `make sandbox-build` | Install speech runtime/models / build sandbox image |
| `make shell-backend` / `make shell-db` | Open backend / database shells |
| `make backup` / `make restore FILE=…` | Save or bring back chats, documents and settings |
| `make migrate` / `make migration` | Apply / create Alembic migrations |
| `make monitor` / `make monitor-down` | Start / stop optional monitoring |
| `make validate-profiles` / `make validate-modules` | Validate model configuration |
| `make test-backend` / `make test-frontend` | Run each test suite |
| `make test` | Run both suites |
| `make benchmark` | Benchmark the agent against a local model |
| `make coverage` | Backend coverage report with an 80% minimum |

**Destructive:** `make clean` removes Compose containers, Compose-managed volumes, and locally built images. Files under `data/` are kept, but run `make backup` first.

## Development and tests

Install local test dependencies:

```sh
cd backend
poetry install --no-root --with dev
cd ../frontend
npm ci
cd ..

make test
make coverage
```

Do not activate an unrelated virtual environment before running Poetry: it may select that environment instead of the backend's.

Filter backend tests or override the coverage threshold:

```sh
make test-backend PYTEST_ARGS='tests/test_core_metrics.py'
make coverage COVERAGE_MIN=80
```

Additional checks:

```sh
cd backend
poetry run ruff check app tests
cd ../frontend
npm run format:check
npm run build
```

PDF rendering requires native WeasyPrint libraries in addition to Python dependencies. PDF-dependent tests skip when those libraries are unavailable locally; CI installs the Linux rendering libraries. Optional native rendering tools may also affect preview tests.

GitHub Actions checks frontend formatting/tests/build, backend lint/tests/coverage and migrations, configuration validation, Docker builds, and CodeQL analysis. Dependency updates are configured through Dependabot. Tests mock model/provider interactions and do not need a running Ollama instance. Documentation-only changes are excluded from the main CI workflow.

## Project layout

```text
realopen-ai/
├── backend/
│   ├── app/
│   │   ├── agent/          # General agent, coder loop, and tool adapters
│   │   ├── api/            # Chat, voice, skills, workspaces, settings, etc.
│   │   ├── prompts/        # Agent and specialized task instructions
│   │   ├── services/       # Retrieval, memory, generation, streams, persistence
│   │   ├── voice/          # ASR, TTS, VAD, echo cancellation, sessions
│   │   └── db/             # SQLAlchemy models and session management
│   ├── alembic/            # Database migrations
│   └── tests/
├── frontend/
│   ├── src/                # Routed UI, components, API clients, Zustand stores
│   └── tests/
├── scripts/
│   ├── host-runtime-server.py  # Native speech and sandbox API
│   ├── sandbox_runtime.py      # Docker workspace operations
│   ├── setup.sh
│   └── startup.sh
├── sandbox/                # Coding container image and project helpers
├── nginx/                  # Production gateway and streaming/WS proxy
├── monitoring/             # Search configuration and observability
├── data/                   # Host runtime cache, installed resources, local skills
├── .github/                # CI, CodeQL, and dependency updates
├── profiles.yml
├── modules.yml
└── Makefile
```

## Persistence and safety

The host `data/` directory holds PostgreSQL data, uploads, module state, caches, and shared runtime resources such as Hugging Face downloads, custom voices, and skills. Coding workspaces live under `data/sandboxes/`; workspaces that have not been migrated remain in their Docker volumes.

### Backups

```sh
make backup                                       # writes backups/realopen-<date>.tar.gz
make restore FILE=backups/realopen-<date>.tar.gz  # replaces what is there now
```

One file holds your chats, projects, memories, study material, settings, documents, created files, custom voices, skills and coding projects. A backup can be made while the app runs, and can be restored on another computer or in the other version (Docker or native). Copy it to another disk.

- **Left out:** API keys saved in the app, `.env`, downloaded models, caches, logs, and what the browser remembers, such as theme and language. Files in coding projects are saved as they are, including any keys written in them.
- **Private:** the file is not encrypted.
- **Restoring** first saves what is there now as `backups/before-restore-<date>.tar.gz`. If anything fails, your current data stays. On a new computer, start the app once before restoring; add your API keys and download models again afterwards.
- With both versions on one computer, start the one you mean, or run `python3 scripts/backup.py create --native` (or `--docker`).

The host runtime binds to loopback and has Docker-management capabilities. Keep it private. Sandbox containers are a separation boundary, not a guarantee that arbitrary code is safe. Review imported skills/scripts and generated code before running them.

By default only this computer can open the app, the database and the other services. Before exposing it remotely, review authentication, reverse-proxy access controls, TLS, service ports, and default database/Grafana credentials. Browser notifications require permission; background-tab delivery and sound also depend on browser and operating-system policies.

## License

[MIT](LICENSE). Third-party models, voice weights, and dependencies retain their own licenses and terms.
