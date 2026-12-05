# 🧩 AgentForge — build your own AI agent without code

AgentForge is a local web app for creating custom AI agents through a step-by-step wizard, without writing any code.
You can test the agent in a built-in playground, then **download it as a ready-to-use package** for everyday use.

**It's free and has no billing:** no accounts, plans or payments. It defaults to free local models (Ollama / LM Studio).
If you pick a cloud model, you use your own API key, and that provider bills you directly.

## Quick start

Requirements: **Python 3.8+**. There are no packages to install.

```
python server.py
```
(or double-click `start.bat` on Windows / run `sh start.sh` on macOS/Linux)

Your browser opens at **http://127.0.0.1:8765**.

For a fully free, offline model, install [Ollama](https://ollama.com) and run `ollama pull llama3.2`.

### Hosted version (no install)

AgentForge is also live at **https://www.itsalldevtools.com/ai-agent-builder**. There, it runs entirely in your browser: `web/js/local-api.js` replaces the Python API, and the downloaded package is identical. The app detects which mode to use by itself, so `python server.py` still uses the Python backend.

The hosted playground calls your model directly from the browser, so local model servers must allow the website:

- **Ollama:** set the environment variable `OLLAMA_ORIGINS=https://www.itsalldevtools.com` (or `*`), then restart Ollama.
- **LM Studio:** turn on *Enable CORS* in the server settings.
- Some cloud providers block browser calls. If yours does, download the agent and run it locally, or use `python server.py`.

## What you can configure

| Step | Options |
|---|---|
| 🚀 Start | 21 templates: Blank, Customer Support, Email Assistant, Code Reviewer, Writing Coach, Data Analyst, Tutor, Meeting Summarizer, Research Assistant, Translator, Productivity Coach, Social Media Manager, Interview & Career Coach, IT Helpdesk, Technical Writer, Shell & DevOps Helper, Travel Planner, Recipe & Meal Planner, Budget Helper, Contract Explainer, Brainstorm Partner |
| 🪪 Identity | Name, category, description, avatar, theme colour, greeting |
| 🎭 Persona & Style | Role, goal, audience, tone (multi-select and custom), expertise level, reply length, format (Markdown, plain, bullets, steps, JSON), reply language, emojis |
| 📋 Instructions | Free-text instructions, "Always" rules, "Never" rules |
| 📚 Knowledge | Paste text or upload .txt/.md/.csv/.json/.html/.xml/.log files (up to 60k characters are embedded) |
| 💬 Examples | Few-shot example conversations and conversation starters |
| 🧠 Model | Ollama, LM Studio, Google Gemini, Groq, OpenRouter, OpenAI, Azure OpenAI, Anthropic, or any OpenAI-compatible server. Includes model auto-detection, temperature, top-p, max tokens and context window |
| 🛠️ Tools & Memory | Built-in tools (date/time, calculator, list/read files, write notes, fetch web page), conversation memory length, auto-saved transcripts, and GitHub Copilot tool selection |
| 🛡️ Guardrails | Admit uncertainty, ask clarifying questions, cite sources, protect personal data, stay on topic, and a list of topics to refuse |
| 📦 Test & Download | Playground chat, choice of export formats (terminal app, browser chat, Ollama Modelfile, Copilot agent, Docker container), zip download, agent.json download, save to "My Agents" |

Drafts are saved automatically in your browser. **My Agents** lets you edit, duplicate, download or delete saved agents.
Use **Import** to load an `agent.json` file back in.

## The downloaded package

```
my-agent/
├── agent.json          full definition (re-importable)
├── README.md           setup + usage instructions for this agent
├── agent.py            terminal chat runtime (Python stdlib only, supports all tools)
├── run.bat / run.sh    one-click launchers
├── workspace/          folder that the file tools are allowed to access
├── chat.html           standalone browser chat (double-click to open)
├── Modelfile           `ollama create my-agent -f Modelfile` → `ollama run my-agent`
├── my-agent.agent.md   GitHub Copilot custom agent (copy to .github/agents/)
└── Dockerfile, docker-compose.yml, .dockerignore   Docker container (optional, off by default)
```

API keys are **never** written into the package. The terminal app reads the key from the environment variable you
configured (or asks for it). The browser chat stores the key only in that browser's local storage.

### Docker export

Tick **🐳 Docker container** on the last step. Then, in the unzipped folder:

```
docker compose up --build
```

Open **http://localhost:8080** to chat with the agent in your browser. Stop it with `docker compose down`.

- The container runs `python agent.py --serve`, a small stdlib web server with a chat page, `GET /api/health`, and
  `POST /api/chat` (`{"message": "...", "history": [...]}` → `{"reply": "...", "tool_events": [...]}`).
  You can run the same mode without Docker: `python agent.py --serve --port 8080`.
- Local model servers on your computer (Ollama, LM Studio, `localhost` URLs) are reached through
  `host.docker.internal`; `docker-compose.yml` sets `AGENT_BASE_URL` for you.
- Cloud API keys are passed in at run time from your shell or a `.env` file next to `docker-compose.yml`. They are
  never baked into the image.
- The port is published on `127.0.0.1` only. To open the agent from other machines, publish `8080:8080` and add the
  server name to `AGENT_ALLOWED_HOSTS`.
- Runtime environment overrides: `AGENT_BASE_URL`, `AGENT_MODEL`, `AGENT_API_KEY`, `AGENT_ALLOWED_HOSTS`.

## Help & videos

Open the **🎬 Help & Videos** tab, or use **▶ Watch the walkthrough** on the Start step. Every wizard step also has a
**🎬 Watch how** button that plays the matching clip, plus related YouTube tutorials.

* **Sample walkthrough videos** (in `web/videos/`, played offline): screen recordings of this app.
  1. *Build your first agent* (0:40): template, identity, persona, instructions
  2. *Knowledge, model, tools & guardrails* (0:51)
  3. *Test, download & use every day* (0:40): playground, download, My Agents, opening `chat.html`

  The AI replies in the recordings are simulated, so the clips can be made without a model.
* **YouTube tutorials**: 19 hand-picked third-party videos in 5 groups: AI agents basics, Ollama / LM Studio,
  free API keys (Gemini, Groq, OpenRouter), prompt writing, and GitHub Copilot custom agents. There are also
  quick-search links. The videos play in YouTube's privacy-enhanced player (`youtube-nocookie.com`) only when
  clicked, and need internet access. Edit the list in `web/js/videos.js`.

To re-record the sample videos after changing the UI (dev only; needs Playwright and Chrome):

```
pip install playwright
python -m playwright install ffmpeg
python tools/record_demos.py            # all videos, or name some, e.g. 01-build-your-first-agent
```

## Project layout

```
server.py                     local web server + JSON API (stdlib)
agentforge/exporter.py        validation + package generator
agentforge/runtime/agent.py   agent runtime (shared by the playground and the exported package)
agentforge/runtime/chat.html  standalone chat template
web/                          front-end (vanilla HTML/CSS/JS, no build step)
web/js/local-api.js           in-browser port of the API, used by the hosted version (keep in sync with exporter.py / agent.py)
web/js/videos.js              help video + YouTube link catalogue
web/videos/                   sample walkthrough recordings (.webm)
tools/record_demos.py         re-records the walkthrough videos (dev only)
tests/                        unit + API tests with a fake LLM provider
```

## Running the tests

```
python -m unittest discover -s tests -t .
```

## Security notes
- The server listens on `127.0.0.1` only and rejects cross-origin API calls.
- The exported `--serve` mode (Docker) rejects cross-origin requests and unknown `Host` headers (DNS-rebinding
  protection), limits request sizes, and runs as a non-root user in the container.
- In the playground, file tools are disabled. In the exported app, file tools can only access the `workspace/` folder.
- The calculator uses a safe arithmetic parser (no `eval`).
