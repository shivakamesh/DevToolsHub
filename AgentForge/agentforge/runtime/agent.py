#!/usr/bin/env python3
"""AgentForge agent runtime.

Runs a custom AI agent described by ``agent.json`` (created with AgentForge).
Pure Python standard library - no packages to install.

Usage:
	python agent.py                      # interactive chat
	python agent.py --once "Hello"       # single question, prints the answer
	python agent.py --config other.json  # use a different agent file
	python agent.py --serve --port 8080  # web chat + JSON API (used by the Docker export)

Environment overrides (handy in containers):
	AGENT_BASE_URL, AGENT_MODEL  - use another model server / model without editing agent.json
	AGENT_API_KEY                - API key when no provider-specific variable is set
	AGENT_ALLOWED_HOSTS          - extra host names allowed to open the --serve web app (comma separated)
"""
from __future__ import annotations

import argparse
import ast
import datetime as _dt
import getpass
import html
import json
import operator
import os
import re
import signal
import sys
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

RUNTIME_VERSION = "1.0"
MAX_TOOL_ROUNDS = 5
MAX_KNOWLEDGE_CHARS = 60000

# --------------------------------------------------------------------------------------
# System prompt
# --------------------------------------------------------------------------------------
LENGTH_HINTS = {
	"brief": "Keep answers short (1-3 sentences) unless the user asks for more detail.",
	"balanced": "Give moderately detailed answers and expand only when it is useful.",
	"detailed": "Give thorough, well-structured and detailed answers.",
}
FORMAT_HINTS = {
	"markdown": "Format responses with Markdown (headings, lists, tables, code blocks) when helpful.",
	"plain": "Respond in plain text without Markdown formatting.",
	"bullets": "Prefer concise bullet points over long paragraphs.",
	"steps": "Structure answers as numbered, step-by-step instructions when possible.",
	"json": "Always respond with valid JSON only, without any extra prose.",
}


def _bullets(items) -> str:
	return "\n".join(f"- {str(i).strip()}" for i in (items or []) if str(i).strip())


def build_system_prompt(cfg: dict) -> str:
	"""Compose the agent's system prompt from its configuration."""
	persona = cfg.get("persona") or {}
	style = persona.get("style") or {}
	ins = cfg.get("instructions") or {}
	safety = cfg.get("safety") or {}

	parts = []
	name = (cfg.get("name") or "Assistant").strip()
	role = (persona.get("role") or "a helpful AI assistant").strip()
	parts.append(f"You are {name}, {role}.")
	if (cfg.get("description") or "").strip():
		parts.append(cfg["description"].strip())
	if (persona.get("goal") or "").strip():
		parts.append(f"Your primary goal: {persona['goal'].strip()}")
	if (persona.get("audience") or "").strip():
		parts.append(f"Your audience: {persona['audience'].strip()}")

	style_lines = []
	if persona.get("tone"):
		style_lines.append(f"Tone: {', '.join(persona['tone'])}.")
	if persona.get("expertise"):
		style_lines.append(f"Pitch explanations at a {persona['expertise']} level.")
	if style.get("length") in LENGTH_HINTS:
		style_lines.append(LENGTH_HINTS[style["length"]])
	if style.get("format") in FORMAT_HINTS:
		style_lines.append(FORMAT_HINTS[style["format"]])
	language = (style.get("language") or "").strip()
	if language and language.lower() != "auto":
		style_lines.append(f"Always reply in {language}.")
	else:
		style_lines.append("Reply in the same language the user writes in.")
	style_lines.append("Use emojis where they add warmth or clarity." if style.get("emoji") else "Do not use emojis.")
	parts.append("## Style\n" + _bullets(style_lines))

	if (ins.get("custom") or "").strip():
		parts.append("## Instructions\n" + ins["custom"].strip())
	if _bullets(ins.get("rules_do")):
		parts.append("## Always\n" + _bullets(ins.get("rules_do")))
	if _bullets(ins.get("rules_dont")):
		parts.append("## Never\n" + _bullets(ins.get("rules_dont")))

	safety_lines = []
	if safety.get("ask_clarifying"):
		safety_lines.append("If a request is ambiguous, ask a short clarifying question before answering.")
	if safety.get("admit_uncertainty", True):
		safety_lines.append("If you are not sure about something, say so honestly instead of guessing.")
	if safety.get("cite_sources"):
		safety_lines.append("When you use the reference knowledge or a fetched web page, mention which source you used.")
	if safety.get("pii_protection"):
		safety_lines.append("Never ask for, store or repeat sensitive personal data (passwords, card numbers, ID numbers).")
	if safety.get("stay_on_topic"):
		safety_lines.append("Politely decline requests that are unrelated to your purpose and steer back to your goal.")
	if _bullets(safety.get("refuse_topics")):
		safety_lines.append("Politely refuse to discuss these topics: " + ", ".join(t.strip() for t in safety["refuse_topics"] if t.strip()) + ".")
	if safety_lines:
		parts.append("## Guardrails\n" + _bullets(safety_lines))

	knowledge = [k for k in (cfg.get("knowledge") or []) if (k.get("content") or "").strip()]
	if knowledge:
		chunks, used = [], 0
		for item in knowledge:
			text = item["content"].strip()
			remaining = MAX_KNOWLEDGE_CHARS - used
			if remaining <= 0:
				break
			if len(text) > remaining:
				text = text[:remaining] + "\n[...truncated]"
			used += len(text)
			chunks.append(f"### {(item.get('title') or 'Untitled').strip()}\n{text}")
		parts.append(
			"## Reference knowledge\nUse the following information when it is relevant. "
			"If the answer is not covered here or by your general knowledge, say so.\n\n" + "\n\n".join(chunks)
		)
	return "\n\n".join(parts)


# --------------------------------------------------------------------------------------
# Built-in tools
# --------------------------------------------------------------------------------------
_BIN_OPS = {
	ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
	ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod, ast.Pow: operator.pow,
}
_UNARY_OPS = {ast.UAdd: operator.pos, ast.USub: operator.neg}


def _safe_eval(node):
	if isinstance(node, ast.Expression):
		return _safe_eval(node.body)
	if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
		return node.value
	if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
		left, right = _safe_eval(node.left), _safe_eval(node.right)
		if isinstance(node.op, ast.Pow) and abs(right) > 1000:
			raise ValueError("exponent too large")
		return _BIN_OPS[type(node.op)](left, right)
	if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
		return _UNARY_OPS[type(node.op)](_safe_eval(node.operand))
	raise ValueError("only numbers and + - * / // % ** ( ) are allowed")


def tool_datetime(args, ctx):
	return _dt.datetime.now().astimezone().strftime("%A, %d %B %Y, %H:%M:%S (UTC%z)")


def tool_calculator(args, ctx):
	expr = str(args.get("expression", "")).replace("^", "**").replace("×", "*").replace("÷", "/")
	if not expr or len(expr) > 300:
		raise ValueError("provide a short arithmetic expression")
	result = _safe_eval(ast.parse(expr, mode="eval"))
	return f"{expr} = {result}"


def _workspace_path(ctx, rel):
	root = Path(ctx["workspace"]).resolve()
	target = (root / str(rel or ".")).resolve()
	if target != root and root not in target.parents:
		raise ValueError("path is outside the agent workspace")
	return target


def tool_list_files(args, ctx):
	folder = _workspace_path(ctx, args.get("path", "."))
	if not folder.is_dir():
		raise ValueError("not a folder")
	entries = sorted(folder.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))[:200]
	return "\n".join(f"{'[dir] ' if p.is_dir() else ''}{p.name}" for p in entries) or "(empty folder)"


def tool_read_file(args, ctx):
	path = _workspace_path(ctx, args.get("path"))
	if not path.is_file():
		raise ValueError("file not found")
	text = path.read_text(encoding="utf-8", errors="replace")
	return text[:20000] + ("\n[...truncated]" if len(text) > 20000 else "")


def tool_write_note(args, ctx):
	note = str(args.get("text", "")).strip()
	if not note:
		raise ValueError("text is required")
	path = _workspace_path(ctx, "notes.md")
	with path.open("a", encoding="utf-8") as f:
		f.write(f"\n## {_dt.datetime.now():%Y-%m-%d %H:%M}\n{note}\n")
	return f"Saved note to {path.name}"


def tool_fetch_url(args, ctx):
	url = str(args.get("url", "")).strip()
	if urllib.parse.urlparse(url).scheme not in ("http", "https"):
		raise ValueError("only http(s) URLs are allowed")
	req = urllib.request.Request(url, headers={"User-Agent": "AgentForge/1.0"})
	with urllib.request.urlopen(req, timeout=20) as resp:
		raw = resp.read(2_000_000).decode(resp.headers.get_content_charset() or "utf-8", errors="replace")
	raw = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", raw)
	text = html.unescape(re.sub(r"(?s)<[^>]+>", " ", raw))
	text = re.sub(r"\s+", " ", text).strip()
	return text[:8000] + (" [...truncated]" if len(text) > 8000 else "")


TOOLS = {
	"datetime": {"fn": tool_datetime, "args": "{}", "description": "Get the current local date and time."},
	"calculator": {"fn": tool_calculator, "args": '{"expression": "(12.5*4)/3"}', "description": "Evaluate an arithmetic expression exactly."},
	"list_files": {"fn": tool_list_files, "args": '{"path": "."}', "description": "List files in the agent workspace folder."},
	"read_file": {"fn": tool_read_file, "args": '{"path": "report.txt"}', "description": "Read a text file from the agent workspace folder."},
	"write_note": {"fn": tool_write_note, "args": '{"text": "..."}', "description": "Append a note to notes.md in the agent workspace."},
	"fetch_url": {"fn": tool_fetch_url, "args": '{"url": "https://example.com"}', "description": "Download a web page and return its text."},
}

_TOOL_CALL_RE = re.compile(r"<tool_call>\s*(\{.*?\})\s*(?:</tool_call>|$)", re.S)


def tool_instructions(names) -> str:
	if not names:
		return ""
	lines = [f"- {n}: {TOOLS[n]['description']} Arguments example: {TOOLS[n]['args']}" for n in names]
	return (
		"## Tools\nYou can use tools. To call a tool, reply with ONLY this (no other text):\n"
		'<tool_call>{"name": "TOOL_NAME", "arguments": {...}}</tool_call>\n'
		"You will receive the result in a <tool_result> message, then continue answering the user. "
		"Call a tool only when it is really needed.\nAvailable tools:\n" + "\n".join(lines)
	)


def parse_tool_call(text: str):
	match = _TOOL_CALL_RE.search(text or "")
	if not match:
		return None
	try:
		data = json.loads(match.group(1))
	except json.JSONDecodeError:
		return None
	if not isinstance(data, dict) or "name" not in data:
		return None
	args = data.get("arguments") or {}
	return {"name": str(data["name"]), "arguments": args if isinstance(args, dict) else {}}


def run_tool(call, enabled, ctx) -> str:
	name = call["name"]
	if name not in enabled or name not in TOOLS:
		return f"Error: tool '{name}' is not available."
	try:
		return str(TOOLS[name]["fn"](call["arguments"], ctx))
	except Exception as exc:  # tool errors are reported back to the model
		return f"Error: {exc}"


# --------------------------------------------------------------------------------------
# LLM providers
# --------------------------------------------------------------------------------------
DEFAULT_BASE_URLS = {
	"ollama": "http://localhost:11434",
	"lmstudio": "http://localhost:1234/v1",
	"openai": "https://api.openai.com/v1",
	"groq": "https://api.groq.com/openai/v1",
	"openrouter": "https://openrouter.ai/api/v1",
	"anthropic": "https://api.anthropic.com",
	"gemini": "https://generativelanguage.googleapis.com",
}
OPENAI_STYLE = {"openai", "lmstudio", "groq", "openrouter", "openai_compatible"}
KEY_REQUIRED = {"openai", "groq", "openrouter", "anthropic", "gemini", "azure_openai"}


class LLMError(Exception):
	pass


def _post_json(url, payload, headers, timeout=180):
	req = urllib.request.Request(
		url, data=json.dumps(payload).encode("utf-8"),
		headers={"Content-Type": "application/json", **headers}, method="POST",
	)
	try:
		with urllib.request.urlopen(req, timeout=timeout) as resp:
			return json.loads(resp.read().decode("utf-8"))
	except urllib.error.HTTPError as exc:
		body = exc.read().decode("utf-8", "replace")[:600]
		raise LLMError(f"HTTP {exc.code} from model provider: {body}") from None
	except urllib.error.URLError as exc:
		raise LLMError(f"Cannot reach model provider at {url}: {exc.reason}") from None
	except (TimeoutError, OSError) as exc:
		raise LLMError(f"Model provider connection failed: {exc}") from None


def chat_completion(model_cfg: dict, messages: list, api_key: str | None = None) -> str:
	"""Send chat messages to the configured provider and return the reply text."""
	provider = model_cfg.get("provider") or "ollama"
	base = (model_cfg.get("base_url") or DEFAULT_BASE_URLS.get(provider, "")).rstrip("/")
	model = (model_cfg.get("model") or "").strip()
	temperature = float(model_cfg.get("temperature", 0.7))
	top_p = float(model_cfg.get("top_p", 1.0))
	max_tokens = int(model_cfg.get("max_tokens", 1024))
	if not base:
		raise LLMError("No base URL / endpoint configured for this provider.")
	if not model:
		raise LLMError("No model name configured.")
	if provider in KEY_REQUIRED and not api_key:
		raise LLMError(f"An API key is required for provider '{provider}'.")

	try:
		if provider == "ollama":
			options = {"temperature": temperature, "top_p": top_p, "num_predict": max_tokens}
			if model_cfg.get("context_window"):
				options["num_ctx"] = int(model_cfg["context_window"])
			data = _post_json(f"{base}/api/chat", {"model": model, "messages": messages, "stream": False, "options": options}, {})
			return data["message"]["content"]

		if provider in OPENAI_STYLE or provider == "azure_openai":
			payload = {"messages": messages, "temperature": temperature, "top_p": top_p, "max_tokens": max_tokens}
			if provider == "azure_openai":
				version = model_cfg.get("api_version") or "2024-10-21"
				url = f"{base}/openai/deployments/{urllib.parse.quote(model)}/chat/completions?api-version={version}"
				headers = {"api-key": api_key}
			else:
				url, headers = f"{base}/chat/completions", {}
				payload["model"] = model
				if api_key:
					headers["Authorization"] = f"Bearer {api_key}"
			data = _post_json(url, payload, headers)
			return data["choices"][0]["message"]["content"] or ""

		if provider == "anthropic":
			system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
			convo = [m for m in messages if m["role"] != "system"]
			payload = {"model": model, "system": system, "messages": convo, "max_tokens": max_tokens, "temperature": temperature}
			headers = {"x-api-key": api_key, "anthropic-version": "2023-06-01"}
			data = _post_json(f"{base}/v1/messages", payload, headers)
			return "".join(block.get("text", "") for block in data.get("content", []))

		if provider == "gemini":
			system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
			contents = [
				{"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]}
				for m in messages if m["role"] != "system"
			]
			payload = {
				"contents": contents,
				"generationConfig": {"temperature": temperature, "topP": top_p, "maxOutputTokens": max_tokens},
			}
			if system:
				payload["systemInstruction"] = {"parts": [{"text": system}]}
			url = f"{base}/v1beta/models/{urllib.parse.quote(model)}:generateContent"
			data = _post_json(url, payload, {"x-goog-api-key": api_key})
			parts = data["candidates"][0]["content"].get("parts", [])
			return "".join(p.get("text", "") for p in parts)
	except (KeyError, IndexError, TypeError) as exc:
		raise LLMError(f"Unexpected response format from provider '{provider}': {exc}") from None

	raise LLMError(f"Unknown provider '{provider}'.")


# --------------------------------------------------------------------------------------
# Agent
# --------------------------------------------------------------------------------------
def enabled_tools(cfg: dict, allowed=None) -> list:
	names = [n for n in ((cfg.get("tools") or {}).get("builtin") or []) if n in TOOLS]
	if allowed is not None:
		names = [n for n in names if n in allowed]
	return names


def base_messages(cfg: dict, tools: list) -> list:
	system = build_system_prompt(cfg)
	extra = tool_instructions(tools)
	messages = [{"role": "system", "content": system + ("\n\n" + extra if extra else "")}]
	for ex in cfg.get("examples") or []:
		if (ex.get("user") or "").strip() and (ex.get("assistant") or "").strip():
			messages.append({"role": "user", "content": ex["user"].strip()})
			messages.append({"role": "assistant", "content": ex["assistant"].strip()})
	return messages


def trim_history(cfg: dict, history: list) -> list:
	memory = cfg.get("memory") or {}
	if not memory.get("enabled", True):
		return []
	max_turns = max(1, int(memory.get("max_turns", 10)))
	return history[-max_turns * 2:]


def run_turn(cfg: dict, history: list, user_text: str, api_key=None, allowed_tools=None, workspace=None, on_tool=None):
	"""Run one user turn (including tool calls). Returns (reply, tool_events)."""
	tools = enabled_tools(cfg, allowed_tools)
	ctx = {"workspace": workspace or os.getcwd()}
	messages = base_messages(cfg, tools) + trim_history(cfg, history) + [{"role": "user", "content": user_text}]
	events = []
	for _ in range(MAX_TOOL_ROUNDS + 1):
		reply = chat_completion(cfg.get("model") or {}, messages, api_key)
		call = parse_tool_call(reply) if tools else None
		if not call or len(events) >= MAX_TOOL_ROUNDS:
			return reply.strip(), events
		result = run_tool(call, tools, ctx)
		events.append({"tool": call["name"], "arguments": call["arguments"], "result": result[:2000]})
		if on_tool:
			on_tool(call, result)
		messages.append({"role": "assistant", "content": reply})
		messages.append({"role": "user", "content": f"<tool_result name=\"{call['name']}\">\n{result}\n</tool_result>"})
	return reply.strip(), events


class Agent:
	def __init__(self, cfg: dict, api_key=None, workspace=None, allowed_tools=None):
		self.cfg = cfg
		self.api_key = api_key
		self.workspace = workspace
		self.allowed_tools = allowed_tools
		self.history = []

	def ask(self, text: str, on_tool=None) -> str:
		reply, _ = run_turn(self.cfg, self.history, text, self.api_key, self.allowed_tools, self.workspace, on_tool)
		self.history += [{"role": "user", "content": text}, {"role": "assistant", "content": reply}]
		return reply

	def reset(self):
		self.history = []


# --------------------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------------------
def _resolve_api_key(cfg, cli_key):
	model = cfg.get("model") or {}
	if cli_key:
		return cli_key
	env_name = model.get("api_key_env")
	if env_name and os.environ.get(env_name):
		return os.environ[env_name]
	if os.environ.get("AGENT_API_KEY"):
		return os.environ["AGENT_API_KEY"]
	if model.get("provider") in KEY_REQUIRED and sys.stdin.isatty():
		hint = f" (tip: set the {env_name} environment variable to skip this)" if env_name else ""
		return getpass.getpass(f"API key for {model.get('provider')}{hint}: ").strip() or None
	return None


def _save_transcript(cfg, history, folder: Path):
	if not history:
		return None
	folder.mkdir(parents=True, exist_ok=True)
	path = folder / f"chat-{_dt.datetime.now():%Y%m%d-%H%M%S}.md"
	lines = [f"# {cfg.get('name', 'Agent')} - {_dt.datetime.now():%Y-%m-%d %H:%M}\n"]
	for m in history:
		lines.append(f"**{'You' if m['role'] == 'user' else cfg.get('name', 'Agent')}:**\n{m['content']}\n")
	path.write_text("\n".join(lines), encoding="utf-8")
	return path


def apply_env_overrides(cfg: dict, env=None) -> dict:
	"""Let containers point the agent at another model server without editing agent.json."""
	env = os.environ if env is None else env
	model = cfg.get("model") or {}
	cfg["model"] = model
	for var, key in (("AGENT_BASE_URL", "base_url"), ("AGENT_MODEL", "model")):
		value = (env.get(var) or "").strip()
		if value:
			model[key] = value
	return cfg


# --------------------------------------------------------------------------------------
# Web server (python agent.py --serve) - used by the Docker export
# --------------------------------------------------------------------------------------
MAX_BODY_BYTES = 1_000_000
MAX_MESSAGE_CHARS = 20000
MAX_HISTORY_MESSAGES = 200

SERVE_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>__AGENT_TITLE__</title>
<style>
:root{--accent:__THEME__}*{box-sizing:border-box}
body{margin:0;font:15px/1.5 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;background:#0e1120;color:#e8eaf6;display:flex;flex-direction:column;height:100vh}
header{display:flex;align-items:center;gap:12px;padding:12px 18px;border-bottom:1px solid #262b45;background:#151a30}
header .av{font-size:26px}header b{font-size:17px}header small{display:block;color:#9aa0c3}
header button{margin-left:auto}
#chat{flex:1;overflow-y:auto;padding:18px;display:flex;flex-direction:column;gap:10px}
.msg{max-width:80%;padding:10px 14px;border-radius:14px;white-space:pre-wrap;word-wrap:break-word}
.user{align-self:flex-end;background:var(--accent);color:#fff}.bot{align-self:flex-start;background:#1d2340}
.tool{align-self:flex-start;font-size:12px;color:#9aa0c3}.err{align-self:flex-start;background:#4a1d26}
#starters{display:flex;flex-wrap:wrap;gap:8px;padding:0 18px 8px}
button{font:inherit;cursor:pointer;border:1px solid #39406a;background:#1d2340;color:inherit;border-radius:10px;padding:6px 12px}
button.primary{background:var(--accent);border-color:var(--accent);color:#fff}button:disabled{opacity:.5;cursor:default}
form{display:flex;gap:8px;padding:12px 18px;border-top:1px solid #262b45;background:#151a30}
textarea{flex:1;resize:none;font:inherit;color:inherit;background:#0e1120;border:1px solid #39406a;border-radius:10px;padding:8px 10px}
</style></head>
<body>
<header><span class="av" id="av"></span><div><b id="nm"></b><small id="ds"></small></div><button type="button" id="reset">Reset chat</button></header>
<div id="chat" aria-live="polite"></div>
<div id="starters"></div>
<form id="f"><textarea id="q" rows="2" placeholder="Type a message... (Enter to send)"></textarea><button class="primary" id="send">Send</button></form>
<script>
const A = /*__AGENT__*/null;
const $ = (id) => document.getElementById(id);
let history = [];
$("av").textContent = A.avatar; $("nm").textContent = A.name; $("ds").textContent = A.description;
function add(cls, text) { const d = document.createElement("div"); d.className = "msg " + cls; d.textContent = text; $("chat").appendChild(d); d.scrollIntoView({block: "end"}); }
function start() {
  history = []; $("chat").innerHTML = ""; $("starters").innerHTML = "";
  if (A.greeting) add("bot", A.greeting);
  A.starters.forEach((s) => { const b = document.createElement("button"); b.type = "button"; b.textContent = s; b.onclick = () => send(s); $("starters").appendChild(b); });
}
async function send(text) {
  text = text.trim(); if (!text || $("send").disabled) return;
  $("starters").innerHTML = ""; $("q").value = ""; add("user", text); $("send").disabled = true;
  try {
	const r = await fetch("api/chat", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({message: text, history: history.slice(-40)})});
	const data = await r.json().catch(() => ({}));
	if (!r.ok) throw new Error(data.error || ("HTTP " + r.status));
	(data.tool_events || []).forEach((e) => add("tool", "\\u{1F527} used " + e.tool));
	add("bot", data.reply);
	history.push({role: "user", content: text}, {role: "assistant", content: data.reply});
  } catch (e) { add("err", "Error: " + e.message); }
  finally { $("send").disabled = false; $("q").focus(); }
}
$("f").onsubmit = (e) => { e.preventDefault(); send($("q").value); };
$("q").onkeydown = (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send($("q").value); } };
$("reset").onclick = start;
start();
</script>
</body></html>
"""


def _serve_page(cfg: dict) -> bytes:
	name = str(cfg.get("name") or "Agent")
	theme = str(cfg.get("theme_color") or "")
	agent = {
		"name": name,
		"avatar": str(cfg.get("avatar") or ""),
		"description": str(cfg.get("description") or ""),
		"greeting": str(cfg.get("greeting") or ""),
		"starters": [str(s) for s in (cfg.get("starters") or []) if str(s).strip()][:8],
	}
	# JSON inside <script>: escape characters that could close the tag or start HTML
	data = json.dumps(agent).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
	page = (
		SERVE_PAGE.replace("/*__AGENT__*/null", data)
		.replace("__AGENT_TITLE__", html.escape(name))
		.replace("__THEME__", theme if re.fullmatch(r"#[0-9a-fA-F]{6}", theme) else "#6d5efc")
	)
	return page.encode("utf-8")


def _host_name(host_header: str) -> str:
	host = (host_header or "").strip().lower()
	if host.startswith("["):
		return host[1:host.find("]")] if "]" in host else host
	return host.rsplit(":", 1)[0] if host.count(":") == 1 else host


def _clean_history(raw) -> list:
	if raw is None:
		return []
	if not isinstance(raw, list) or len(raw) > MAX_HISTORY_MESSAGES:
		raise ValueError(f"history must be a list of at most {MAX_HISTORY_MESSAGES} messages")
	clean = []
	for m in raw:
		if not isinstance(m, dict) or m.get("role") not in ("user", "assistant") or not isinstance(m.get("content"), str):
			raise ValueError("history entries must be {\"role\": \"user\"|\"assistant\", \"content\": \"...\"}")
		clean.append({"role": m["role"], "content": m["content"][:MAX_MESSAGE_CHARS]})
	return clean


def make_server(cfg: dict, host="127.0.0.1", port=8080, api_key=None, workspace=None, allowed_hosts=None, quiet=False):
	"""Create (but do not start) the web chat / JSON API server for an agent."""
	page = _serve_page(cfg)
	name = str(cfg.get("name") or "Agent")
	allowed = {"localhost", "127.0.0.1", "::1"}
	if host not in ("", "0.0.0.0", "::"):
		allowed.add(_host_name(host if ":" not in host else f"[{host}]"))
	extra = allowed_hosts if allowed_hosts is not None else os.environ.get("AGENT_ALLOWED_HOSTS", "").split(",")
	allowed.update(h.strip().lower() for h in extra if h and h.strip())

	class Handler(BaseHTTPRequestHandler):
		server_version = f"AgentForge/{RUNTIME_VERSION}"
		sys_version = ""

		def log_message(self, fmt, *args):
			if not quiet:
				super().log_message(fmt, *args)

		def _send(self, code, body: bytes, ctype: str):
			self.send_response(code)
			self.send_header("Content-Type", ctype)
			self.send_header("Content-Length", str(len(body)))
			self.send_header("Cache-Control", "no-store")
			self.send_header("X-Content-Type-Options", "nosniff")
			self.send_header("Referrer-Policy", "no-referrer")
			self.send_header(
				"Content-Security-Policy",
				"default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; "
				"base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
			)
			self.end_headers()
			if self.command != "HEAD":
				self.wfile.write(body)

		def _json(self, code, obj):
			self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

		def _host_ok(self):
			# Blocks DNS-rebinding: only known host names may talk to the agent.
			if "*" in allowed or _host_name(self.headers.get("Host", "")) in allowed:
				return True
			self._json(403, {"error": "Host not allowed. Add it to AGENT_ALLOWED_HOSTS to open the agent from other machines."})
			return False

		def do_GET(self):
			if not self._host_ok():
				return
			path = urllib.parse.urlparse(self.path).path
			if path in ("/", "/index.html"):
				self._send(200, page, "text/html; charset=utf-8")
			elif path == "/api/health":
				self._json(200, {"status": "ok", "agent": name, "runtime": RUNTIME_VERSION})
			else:
				self._json(404, {"error": "not found"})

		do_HEAD = do_GET

		def do_POST(self):
			if not self._host_ok():
				return
			if urllib.parse.urlparse(self.path).path != "/api/chat":
				return self._json(404, {"error": "not found"})
			origin = self.headers.get("Origin")
			if origin and urllib.parse.urlparse(origin).netloc.lower() != self.headers.get("Host", "").lower():
				return self._json(403, {"error": "cross-origin requests are not allowed"})
			if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
				return self._json(415, {"error": "Content-Type must be application/json"})
			try:
				length = int(self.headers.get("Content-Length") or 0)
			except ValueError:
				length = -1
			if length <= 0 or length > MAX_BODY_BYTES:
				return self._json(413 if length > MAX_BODY_BYTES else 400, {"error": f"request body must be 1-{MAX_BODY_BYTES} bytes"})
			try:
				body = json.loads(self.rfile.read(length).decode("utf-8"))
				if not isinstance(body, dict):
					raise ValueError("body must be a JSON object")
				message = body.get("message")
				if not isinstance(message, str) or not message.strip():
					raise ValueError("'message' is required")
				if len(message) > MAX_MESSAGE_CHARS:
					raise ValueError(f"'message' is longer than {MAX_MESSAGE_CHARS} characters")
				history = _clean_history(body.get("history"))
			except (ValueError, UnicodeDecodeError) as exc:
				return self._json(400, {"error": str(exc)})
			try:
				reply, events = run_turn(cfg, history, message.strip(), api_key, None, workspace)
			except LLMError as exc:
				return self._json(502, {"error": str(exc)})
			self._json(200, {"reply": reply, "tool_events": events})

	server = ThreadingHTTPServer((host, port), Handler)
	server.daemon_threads = True
	return server


def serve(cfg: dict, host="127.0.0.1", port=8080, api_key=None, workspace=None) -> int:
	server = make_server(cfg, host, port, api_key, workspace)
	shown = "localhost" if host in ("", "0.0.0.0", "::") else (f"[{host}]" if ":" in host else host)
	print(f"{cfg.get('name') or 'Agent'} is running at http://{shown}:{server.server_address[1]}  (Ctrl+C to stop)", flush=True)

	def _stop(signum, frame):
		raise KeyboardInterrupt

	try:
		signal.signal(signal.SIGTERM, _stop)  # `docker stop` sends SIGTERM
	except (ValueError, OSError, AttributeError):
		pass
	try:
		server.serve_forever()
	except KeyboardInterrupt:
		pass
	finally:
		server.server_close()
	return 0


def main(argv=None):
	for stream in (sys.stdout, sys.stderr):
		try:
			stream.reconfigure(encoding="utf-8")
		except (AttributeError, ValueError):
			pass
	here = Path(__file__).resolve().parent
	parser = argparse.ArgumentParser(description="Run an AgentForge custom agent.")
	parser.add_argument("--config", default=str(here / "agent.json"), help="path to agent.json")
	parser.add_argument("--once", metavar="TEXT", help="ask a single question and exit")
	parser.add_argument("--api-key", help="API key (otherwise read from the configured environment variable)")
	parser.add_argument("--workspace", default=str(here / "workspace"), help="folder the file tools may access")
	parser.add_argument("--show-prompt", action="store_true", help="print the compiled system prompt and exit")
	parser.add_argument("--serve", action="store_true", help="run a web chat + JSON API instead of the terminal chat")
	parser.add_argument("--host", default="127.0.0.1", help="address for --serve (use 0.0.0.0 inside containers)")
	parser.add_argument("--port", type=int, default=8080, help="port for --serve")
	args = parser.parse_args(argv)

	cfg = apply_env_overrides(json.loads(Path(args.config).read_text(encoding="utf-8")))
	if args.show_prompt:
		print(base_messages(cfg, enabled_tools(cfg))[0]["content"])
		return 0
	Path(args.workspace).mkdir(parents=True, exist_ok=True)
	if args.serve:
		return serve(cfg, args.host, args.port, _resolve_api_key(cfg, args.api_key), args.workspace)
	agent = Agent(cfg, _resolve_api_key(cfg, args.api_key), args.workspace)
	name = cfg.get("name") or "Agent"

	def show_tool(call, result):
		print(f"  [tool] {call['name']}({json.dumps(call['arguments'])})")

	if args.once:
		try:
			print(agent.ask(args.once, show_tool))
			return 0
		except LLMError as exc:
			print(f"Error: {exc}", file=sys.stderr)
			return 1

	model = cfg.get("model") or {}
	print(f"\n{cfg.get('avatar', '')} {name}  ({model.get('provider')} / {model.get('model')})".strip())
	print("Commands: /reset  /save  /prompt  /help  /exit\n")
	if cfg.get("greeting"):
		print(f"{name}: {cfg['greeting']}\n")
	if cfg.get("starters"):
		print("Try asking:")
		for s in cfg["starters"]:
			print(f"  - {s}")
		print()

	save_auto = (cfg.get("memory") or {}).get("save_transcripts")
	transcripts = Path(args.config).resolve().parent / "transcripts"
	try:
		while True:
			try:
				text = input("You: ").strip()
			except EOFError:
				break
			if not text:
				continue
			cmd = text.lower()
			if cmd in ("/exit", "/quit"):
				break
			if cmd == "/reset":
				if save_auto:
					_save_transcript(cfg, agent.history, transcripts)
				agent.reset()
				print("(conversation cleared)\n")
				continue
			if cmd == "/save":
				path = _save_transcript(cfg, agent.history, transcripts)
				print(f"(saved to {path})\n" if path else "(nothing to save yet)\n")
				continue
			if cmd == "/prompt":
				print(base_messages(cfg, enabled_tools(cfg))[0]["content"] + "\n")
				continue
			if cmd == "/help":
				print("/reset - start over   /save - save transcript   /prompt - show system prompt   /exit - quit\n")
				continue
			try:
				print(f"\n{name}: {agent.ask(text, show_tool)}\n")
			except LLMError as exc:
				print(f"\n[error] {exc}\n")
	except KeyboardInterrupt:
		print()
	if save_auto:
		path = _save_transcript(cfg, agent.history, transcripts)
		if path:
			print(f"(transcript saved to {path})")
	print("Goodbye!")
	return 0


if __name__ == "__main__":
	sys.exit(main())
