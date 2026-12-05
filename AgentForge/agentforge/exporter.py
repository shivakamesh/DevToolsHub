"""Turns an agent configuration into a downloadable, ready-to-run package."""
from __future__ import annotations

import copy
import datetime as _dt
import io
import json
import re
import zipfile
from pathlib import Path

from agentforge.runtime import agent as runtime

RUNTIME_DIR = Path(__file__).resolve().parent / "runtime"
SCHEMA = "agentforge/v1"
BROWSER_TOOLS = ("datetime", "calculator")
COPILOT_TOOLS = (
	"codebase", "search", "usages", "problems", "changes", "editFiles", "runCommands",
	"runTasks", "terminalLastCommand", "fetch", "githubRepo", "testFailure", "findTestFiles",
)
PROVIDERS = (
	"ollama", "lmstudio", "openai", "azure_openai", "anthropic", "gemini", "groq", "openrouter", "openai_compatible",
)

DEFAULT_CONFIG = {
	"schema": SCHEMA,
	"name": "My Agent",
	"description": "",
	"avatar": "🤖",
	"category": "custom",
	"theme_color": "#6d5efc",
	"greeting": "",
	"starters": [],
	"persona": {
		"role": "",
		"goal": "",
		"audience": "",
		"tone": [],
		"expertise": "",
		"style": {"length": "balanced", "format": "markdown", "language": "auto", "emoji": False},
	},
	"instructions": {"custom": "", "rules_do": [], "rules_dont": []},
	"knowledge": [],
	"examples": [],
	"model": {
		"provider": "ollama",
		"model": "llama3.2",
		"base_url": "",
		"api_key_env": "",
		"api_version": "",
		"temperature": 0.7,
		"top_p": 0.9,
		"max_tokens": 1024,
		"context_window": 8192,
	},
	"memory": {"enabled": True, "max_turns": 10, "save_transcripts": False},
	"tools": {"builtin": ["datetime", "calculator"], "copilot": []},
	"safety": {
		"ask_clarifying": False,
		"admit_uncertainty": True,
		"cite_sources": False,
		"pii_protection": True,
		"stay_on_topic": False,
		"refuse_topics": [],
	},
	"exports": {"python": True, "html": True, "ollama": True, "copilot": True, "docker": False},
}


class ConfigError(ValueError):
	pass


def slugify(name: str) -> str:
	slug = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
	return slug[:60] or "my-agent"


def _merge(defaults, value):
	if isinstance(defaults, dict):
		value = value if isinstance(value, dict) else {}
		merged = {k: _merge(v, value.get(k)) for k, v in defaults.items()}
		for k, v in value.items():
			if k not in merged:
				merged[k] = v
		return merged
	if value is None:
		return copy.deepcopy(defaults)
	if isinstance(defaults, bool):
		return bool(value)
	if isinstance(defaults, (int, float)):
		try:
			return type(defaults)(value)
		except (TypeError, ValueError):
			return defaults
	if isinstance(defaults, str):
		return str(value)
	if isinstance(defaults, list):
		return value if isinstance(value, list) else copy.deepcopy(defaults)
	return value


def _str_list(items):
	return [str(i).strip() for i in items if isinstance(i, (str, int, float)) and str(i).strip()]


def normalize_config(raw: dict, validate: bool = True) -> dict:
	"""Apply defaults, clean values, strip secrets and (optionally) validate. Raises ConfigError."""
	if not isinstance(raw, dict):
		raise ConfigError("Agent configuration must be a JSON object.")
	cfg = _merge(DEFAULT_CONFIG, raw)
	cfg["schema"] = SCHEMA
	cfg["name"] = cfg["name"].strip()[:80]
	cfg["slug"] = slugify(cfg["name"])

	cfg["starters"] = _str_list(cfg["starters"])[:8]
	cfg["persona"]["tone"] = _str_list(cfg["persona"]["tone"])
	for key in ("rules_do", "rules_dont"):
		cfg["instructions"][key] = _str_list(cfg["instructions"][key])
	cfg["safety"]["refuse_topics"] = _str_list(cfg["safety"]["refuse_topics"])
	cfg["knowledge"] = [
		{"title": str(k.get("title") or "Untitled").strip(), "content": str(k.get("content") or "")}
		for k in cfg["knowledge"] if isinstance(k, dict) and str(k.get("content") or "").strip()
	]
	cfg["examples"] = [
		{"user": str(e.get("user") or "").strip(), "assistant": str(e.get("assistant") or "").strip()}
		for e in cfg["examples"]
		if isinstance(e, dict) and str(e.get("user") or "").strip() and str(e.get("assistant") or "").strip()
	]
	cfg["tools"]["builtin"] = [t for t in _str_list(cfg["tools"]["builtin"]) if t in runtime.TOOLS]
	cfg["tools"]["copilot"] = [t for t in _str_list(cfg["tools"]["copilot"]) if t in COPILOT_TOOLS]

	model = cfg["model"]
	model.pop("api_key", None)  # secrets never leave the user's machine inside a package
	model["model"] = model["model"].strip()
	model["base_url"] = model["base_url"].strip()
	model["temperature"] = min(2.0, max(0.0, float(model["temperature"])))
	model["top_p"] = min(1.0, max(0.0, float(model["top_p"])))
	model["max_tokens"] = min(200000, max(16, int(model["max_tokens"])))
	model["context_window"] = min(1000000, max(512, int(model["context_window"])))
	cfg["memory"]["max_turns"] = min(100, max(1, int(cfg["memory"]["max_turns"])))
	if not re.fullmatch(r"#[0-9a-fA-F]{6}", cfg["theme_color"]):
		cfg["theme_color"] = DEFAULT_CONFIG["theme_color"]

	errors = []
	if not cfg["name"]:
		errors.append("Agent name is required.")
	if model["provider"] not in PROVIDERS:
		errors.append(f"Unknown model provider '{model['provider']}'.")
	if not model["model"]:
		errors.append("Model name is required.")
	if model["provider"] in ("azure_openai", "openai_compatible") and not model["base_url"]:
		errors.append("An endpoint / base URL is required for this provider.")
	if not any(cfg["exports"].values()):
		errors.append("Select at least one export format.")
	if errors and validate:
		raise ConfigError(" ".join(errors))
	return cfg


# --------------------------------------------------------------------------------------
# File generators
# --------------------------------------------------------------------------------------
def _modelfile(cfg: dict) -> str:
	model = cfg["model"]
	base = model["model"] if model["provider"] == "ollama" else "llama3.2"
	quote = lambda s: s.replace('"""', '" " "')
	lines = [
		f"# Ollama Modelfile for '{cfg['name']}' - generated by AgentForge",
		f"# Create:  ollama create {cfg['slug']} -f Modelfile",
		f"# Use:     ollama run {cfg['slug']}",
	]
	if model["provider"] != "ollama":
		lines.append(f"# Note: this agent was designed for {model['provider']} / {model['model']}; llama3.2 is used as a local base model.")
	lines += [
		f"FROM {base}",
		f"PARAMETER temperature {model['temperature']}",
		f"PARAMETER top_p {model['top_p']}",
		f"PARAMETER num_ctx {model['context_window']}",
		f"PARAMETER num_predict {model['max_tokens']}",
		f'SYSTEM """{quote(runtime.build_system_prompt(cfg))}"""',
	]
	for ex in cfg["examples"]:
		lines.append(f'MESSAGE user """{quote(ex["user"])}"""')
		lines.append(f'MESSAGE assistant """{quote(ex["assistant"])}"""')
	return "\n".join(lines) + "\n"


def _copilot_agent(cfg: dict) -> str:
	def yaml_str(s):
		return "'" + s.replace("'", "''").replace("\n", " ") + "'"

	front = ["---", f"name: {yaml_str(cfg['name'])}", f"description: {yaml_str(cfg['description'] or cfg['name'])}"]
	if cfg["tools"]["copilot"]:
		front.append("tools: [" + ", ".join(yaml_str(t) for t in cfg["tools"]["copilot"]) + "]")
	front.append("---")
	body = runtime.build_system_prompt(cfg)
	if cfg["examples"]:
		body += "\n\n## Examples\n" + "\n\n".join(
			f"User: {e['user']}\nAssistant: {e['assistant']}" for e in cfg["examples"]
		)
	return "\n".join(front) + "\n\n" + body + "\n"


def _chat_html(cfg: dict) -> str:
	tools = [t for t in cfg["tools"]["builtin"] if t in BROWSER_TOOLS]
	embedded = {
		"name": cfg["name"],
		"slug": cfg["slug"],
		"description": cfg["description"],
		"avatar": cfg["avatar"],
		"theme_color": cfg["theme_color"],
		"greeting": cfg["greeting"],
		"starters": cfg["starters"],
		"model": cfg["model"],
		"memory": cfg["memory"],
		"tools": tools,
		"base_messages": runtime.base_messages(cfg, tools),
	}
	data = json.dumps(embedded, ensure_ascii=False).replace("</", "<\\/").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
	template = (RUNTIME_DIR / "chat.html").read_text(encoding="utf-8")
	title = cfg["name"].replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
	return template.replace("/*__AGENT_CONFIG__*/null", data).replace("__AGENT_TITLE__", title)


PROVIDER_SETUP = {
	"ollama": "1. Install Ollama (free) from https://ollama.com\n2. Download the model: `ollama pull {model}`\n3. Ollama runs in the background at http://localhost:11434",
	"lmstudio": "1. Install LM Studio (free) from https://lmstudio.ai\n2. Download a model and load it, then start the local server (Developer tab).",
	"openai": "1. Create an API key at https://platform.openai.com/api-keys\n2. Set the environment variable `{env}` (or paste the key when asked).",
	"azure_openai": "1. Use your Azure OpenAI resource endpoint and deployment name `{model}`.\n2. Set the environment variable `{env}` to your Azure OpenAI key.",
	"anthropic": "1. Create an API key at https://console.anthropic.com\n2. Set the environment variable `{env}`.",
	"gemini": "1. Get a free API key at https://aistudio.google.com/apikey\n2. Set the environment variable `{env}`.",
	"groq": "1. Get a free API key at https://console.groq.com/keys\n2. Set the environment variable `{env}`.",
	"openrouter": "1. Get an API key at https://openrouter.ai/keys (free models are available)\n2. Set the environment variable `{env}`.",
	"openai_compatible": "1. Make sure your OpenAI-compatible server is running at the configured base URL.\n2. If it needs a key, set the environment variable `{env}`.",
}


_LOCAL_HOST_RE = re.compile(r"^(https?://)(localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\])(?=[:/]|$)", re.I)
_ENV_NAME_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def _docker_base_url(cfg: dict):
	"""Model URL as seen from inside a container, or None when it needs no change."""
	m = cfg["model"]
	base = m["base_url"] or runtime.DEFAULT_BASE_URLS.get(m["provider"], "")
	docker = _LOCAL_HOST_RE.sub(r"\1host.docker.internal", base)
	return docker if docker != base else None


def _docker_key_env(cfg: dict):
	"""Environment variable that carries the API key into the container (None for keyless local providers)."""
	m = cfg["model"]
	if m["provider"] in ("ollama", "lmstudio"):
		return None
	return m["api_key_env"] if _ENV_NAME_RE.fullmatch(m["api_key_env"]) else "AGENT_API_KEY"


def _yaml_str(value: str) -> str:
	return json.dumps(value, ensure_ascii=False).replace("$", "$$")


def _dockerfile(cfg: dict) -> str:
	return (
		f"# {cfg['slug']} - AI agent container built with AgentForge\n"
		"# Build and run:  docker compose up --build   (then open http://localhost:8080)\n"
		"FROM python:3.12-slim\n"
		"WORKDIR /app\n"
		"ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1\n"
		"COPY agent.json agent.py ./\n"
		"COPY workspace/ ./workspace/\n"
		"RUN useradd --create-home --uid 10001 agent && chown -R agent:agent /app\n"
		"USER agent\n"
		"EXPOSE 8080\n"
		"HEALTHCHECK --interval=30s --timeout=5s --start-period=5s "
		'CMD ["python", "-c", "import urllib.request; urllib.request.urlopen(\'http://127.0.0.1:8080/api/health\', timeout=4)"]\n'
		'CMD ["python", "agent.py", "--serve", "--host", "0.0.0.0", "--port", "8080"]\n'
	)


def _docker_compose(cfg: dict) -> str:
	base, key_env = _docker_base_url(cfg), _docker_key_env(cfg)
	env = []
	if base:
		env.append(
			"      # The container reaches the model server on your computer through host.docker.internal\n"
			f"      AGENT_BASE_URL: {_yaml_str(base)}\n"
		)
	if key_env:
		env.append(
			"      # Read from your shell or a .env file next to this file - never stored in the image\n"
			f"      {key_env}: ${{{key_env}:-}}\n"
		)
	env.append(
		"      # Host names allowed to open the agent - add your server name to use it from other machines\n"
		'      AGENT_ALLOWED_HOSTS: "localhost,127.0.0.1"\n'
	)
	ollama = ""
	if cfg["model"]["provider"] == "ollama":
		ollama = (
			"\n# Prefer running Ollama in Docker too? Uncomment the lines below, set AGENT_BASE_URL to\n"
			'# "http://ollama:11434" and pull your model with:  docker compose exec ollama ollama pull <model>\n'
			"#  ollama:\n#    image: ollama/ollama\n#    volumes:\n#      - ollama:/root/.ollama\n#volumes:\n#  ollama:\n"
		)
	return (
		f"# {cfg['slug']} - run with:  docker compose up --build\n"
		"# Then open http://localhost:8080 in your browser. Stop with:  docker compose down\n"
		"services:\n"
		"  agent:\n"
		"    build: .\n"
		f"    image: {cfg['slug']}:latest\n"
		"    ports:\n"
		'      - "127.0.0.1:8080:8080"   # use "8080:8080" to allow other machines\n'
		"    environment:\n"
		+ "".join(env)
		+ "    extra_hosts:\n"
		'      - "host.docker.internal:host-gateway"\n'
		"    volumes:\n"
		"      - ./workspace:/app/workspace\n"
		"    restart: unless-stopped\n"
		+ ollama
	)


DOCKERIGNORE = ".env\ntranscripts/\n__pycache__/\n*.pyc\n"


def _docker_readme(cfg: dict) -> str:
	base, key_env = _docker_base_url(cfg), _docker_key_env(cfg)
	lines = [
		"### Option E - Docker container (web chat + API)\nRequires Docker Desktop or Docker Engine with Compose.\n"
		"```\ndocker compose up --build\n```\n"
		"Then open http://localhost:8080 to chat in your browser. Stop it with `docker compose down`."
	]
	if base:
		lines.append(
			"- The container talks to the model server on your computer via `host.docker.internal` "
			"(see `AGENT_BASE_URL` in `docker-compose.yml`). On Linux, make sure that server listens on all "
			"interfaces (for Ollama: `OLLAMA_HOST=0.0.0.0`)."
		)
	if key_env:
		lines.append(
			f"- Set `{key_env}` in your shell or in a `.env` file next to `docker-compose.yml` before starting. "
			"The key is passed in at run time and never stored in the image."
		)
	lines.append(
		"- Files for the file tools go in `workspace/` (shared with the container). On Linux, run "
		"`chmod a+w workspace` if the agent cannot save notes."
	)
	lines.append('- API: `POST /api/chat` with `{"message": "...", "history": []}` returns `{"reply": "..."}`.')
	return "\n".join(lines)


def _readme(cfg: dict) -> str:
	m, ex = cfg["model"], cfg["exports"]
	env = m["api_key_env"] or "API_KEY"
	setup = PROVIDER_SETUP.get(m["provider"], "").format(model=m["model"], env=env)
	sections = [
		f"# {cfg['avatar']} {cfg['name']}".strip(),
		cfg["description"] or "",
		f"Created with **AgentForge** on {_dt.date.today():%Y-%m-%d}. Model: `{m['provider']}` / `{m['model']}`.",
		"## 1. Set up the model\n" + setup,
	]
	how = ["## 2. Use your agent"]
	if ex.get("python"):
		how.append(
			"### Option A - Terminal chat (Python 3.8+, no packages needed)\n"
			"- Windows: double-click `run.bat`\n- macOS / Linux: `sh run.sh`\n"
			"- One-off question: `python agent.py --once \"your question\"`\n"
			"- Files used by file tools live in the `workspace/` folder. Chats can be saved with `/save`."
		)
	if ex.get("html"):
		how.append(
			"### Option B - Browser chat\nOpen `chat.html` in your browser. Use **Settings** to change the model "
			"or paste an API key (kept only in your browser).\n"
			"If Ollama refuses the connection, set the environment variable `OLLAMA_ORIGINS=*` and restart Ollama."
		)
	if ex.get("ollama"):
		how.append(
			f"### Option C - Your own Ollama model\n```\nollama create {cfg['slug']} -f Modelfile\nollama run {cfg['slug']}\n```\n"
			"The agent then appears in any Ollama app (Open WebUI, Msty, etc.) as a normal model."
		)
	if ex.get("copilot"):
		how.append(
			f"### Option D - GitHub Copilot custom agent\nCopy `{cfg['slug']}.agent.md` into your repository's "
			"`.github/agents/` folder. It will appear in the Copilot Chat agent picker in VS Code / Visual Studio."
		)
	if ex.get("docker"):
		how.append(_docker_readme(cfg))
	sections.append("\n\n".join(how))
	sections.append(
		"## Files\n| File | Purpose |\n|---|---|\n| `agent.json` | Full agent definition (edit or re-import into AgentForge) |\n"
		+ ("| `agent.py`, `run.bat`, `run.sh` | Terminal chat runtime |\n" if ex.get("python") else "")
		+ ("| `chat.html` | Standalone browser chat |\n" if ex.get("html") else "")
		+ ("| `Modelfile` | Ollama custom model |\n" if ex.get("ollama") else "")
		+ (f"| `{cfg['slug']}.agent.md` | GitHub Copilot custom agent |\n" if ex.get("copilot") else "")
		+ ("| `agent.py` | Agent runtime (used by the container) |\n" if ex.get("docker") and not ex.get("python") else "")
		+ ("| `Dockerfile`, `docker-compose.yml`, `.dockerignore` | Docker container (web chat + API on port 8080) |\n" if ex.get("docker") else "")
	)
	sections.append("## Privacy\nNo API keys are stored in this package. Your conversations go only to the model provider you configured.")
	return "\n\n".join(s for s in sections if s) + "\n"


RUN_BAT = (
	"@echo off\r\ncd /d \"%~dp0\"\r\n"
	"where python >nul 2>nul || (echo Python 3.8+ is required: https://www.python.org/downloads/ & pause & exit /b 1)\r\n"
	"python agent.py %*\r\npause\r\n"
)
RUN_SH = '#!/usr/bin/env sh\ncd "$(dirname "$0")"\nif command -v python3 >/dev/null 2>&1; then exec python3 agent.py "$@"; else exec python agent.py "$@"; fi\n'


def build_files(raw: dict) -> dict:
	"""Return {relative_path: text} for the agent package."""
	cfg = normalize_config(raw)
	cfg["created_with"] = "AgentForge"
	cfg["exported_at"] = _dt.datetime.now().astimezone().isoformat(timespec="seconds")
	ex = cfg["exports"]
	files = {
		"agent.json": json.dumps(cfg, indent=2, ensure_ascii=False) + "\n",
		"README.md": _readme(cfg),
	}
	if ex.get("python") or ex.get("docker"):
		files["agent.py"] = (RUNTIME_DIR / "agent.py").read_text(encoding="utf-8")
		files["workspace/README.txt"] = "Put files here that your agent's file tools (list_files / read_file) may access.\n"
	if ex.get("python"):
		files["run.bat"] = RUN_BAT
		files["run.sh"] = RUN_SH
	if ex.get("html"):
		files["chat.html"] = _chat_html(cfg)
	if ex.get("ollama"):
		files["Modelfile"] = _modelfile(cfg)
	if ex.get("copilot"):
		files[f"{cfg['slug']}.agent.md"] = _copilot_agent(cfg)
	if ex.get("docker"):
		files["Dockerfile"] = _dockerfile(cfg)
		files["docker-compose.yml"] = _docker_compose(cfg)
		files[".dockerignore"] = DOCKERIGNORE
	return files


def build_zip(raw: dict) -> tuple[str, bytes]:
	files = build_files(raw)
	slug = json.loads(files["agent.json"])["slug"]
	buf = io.BytesIO()
	with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
		for rel, text in files.items():
			info = zipfile.ZipInfo(f"{slug}/{rel}", date_time=_dt.datetime.now().timetuple()[:6])
			info.compress_type = zipfile.ZIP_DEFLATED
			info.external_attr = (0o755 if rel.endswith(".sh") or rel == "agent.py" else 0o644) << 16
			zf.writestr(info, text.encode("utf-8"))
	return f"{slug}.zip", buf.getvalue()


def compiled_prompt(raw: dict) -> str:
    cfg = normalize_config(raw if isinstance(raw, dict) else {}, validate=False)
    return runtime.base_messages(cfg, runtime.enabled_tools(cfg))[0]["content"]
