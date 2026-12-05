#!/usr/bin/env python3
"""AgentForge local web server - build custom AI agents without code.

Run:  python server.py            (then open http://127.0.0.1:8765)
	  python server.py --port 9000 --no-browser
Only the Python standard library is required. Free to use - there is no billing.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import threading
import urllib.parse
import urllib.request
import webbrowser
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from agentforge import __version__  # noqa: E402
from agentforge import exporter  # noqa: E402
from agentforge.runtime import agent as runtime  # noqa: E402

WEB_DIR = ROOT / "web"
MAX_BODY = 15 * 1024 * 1024
# Tools that may run on this server during playground tests (file tools stay in the exported runtime).
PLAYGROUND_TOOLS = {"datetime", "calculator", "fetch_url"}


def list_models(provider: str, base_url: str, api_key: str | None) -> list:
	base = (base_url or runtime.DEFAULT_BASE_URLS.get(provider, "")).rstrip("/")
	if not base:
		raise runtime.LLMError("No base URL configured.")
	headers = {"User-Agent": "AgentForge"}
	if provider == "ollama":
		url = f"{base}/api/tags"
	elif provider in runtime.OPENAI_STYLE:
		url = f"{base}/models"
		if api_key:
			headers["Authorization"] = f"Bearer {api_key}"
	elif provider == "gemini":
		url = f"{base}/v1beta/models"
		headers["x-goog-api-key"] = api_key or ""
	else:
		raise runtime.LLMError("Model discovery is not supported for this provider - type the model name.")
	try:
		with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=10) as resp:
			data = json.loads(resp.read().decode("utf-8"))
	except Exception as exc:  # noqa: BLE001 - surface any connection problem to the UI
		raise runtime.LLMError(f"Could not list models from {base}: {exc}") from None
	if provider == "ollama":
		return sorted(m["name"] for m in data.get("models", []))
	if provider == "gemini":
		return sorted(
			m["name"].split("/", 1)[-1] for m in data.get("models", [])
			if "generateContent" in m.get("supportedGenerationMethods", [])
		)
	return sorted(m["id"] for m in data.get("data", []))


class Handler(SimpleHTTPRequestHandler):
	server_version = f"AgentForge/{__version__}"
	extensions_map = {**SimpleHTTPRequestHandler.extensions_map, ".webm": "video/webm", ".mp4": "video/mp4", ".js": "text/javascript"}

	def __init__(self, *args, **kwargs):
		super().__init__(*args, directory=str(WEB_DIR), **kwargs)

	def log_message(self, fmt, *args):
		if self.path.startswith("/api/"):
			sys.stderr.write(f"[api] {self.command} {self.path} -> {args[1] if len(args) > 1 else ''}\n")

	def end_headers(self):
		self.send_header("Cache-Control", "no-store")
		self.send_header("X-Content-Type-Options", "nosniff")
		super().end_headers()

	# ---- helpers ----
	def _send_json(self, payload, status=HTTPStatus.OK):
		body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
		self.send_response(status)
		self.send_header("Content-Type", "application/json; charset=utf-8")
		self.send_header("Content-Length", str(len(body)))
		self.end_headers()
		self.wfile.write(body)

	def _read_json(self):
		length = int(self.headers.get("Content-Length") or 0)
		if length > MAX_BODY:
			raise ValueError("Request is too large.")
		raw = self.rfile.read(length) if length else b"{}"
		data = json.loads(raw.decode("utf-8"))
		if not isinstance(data, dict):
			raise ValueError("Expected a JSON object.")
		return data

	def _same_origin(self) -> bool:
		origin = self.headers.get("Origin")
		if not origin:
			return True
		return urllib.parse.urlparse(origin).netloc == self.headers.get("Host")

	# ---- routes ----
	def do_GET(self):
		if self.path == "/api/health":
			return self._send_json({"ok": True, "version": __version__, "billing": "disabled"})
		if self.path == "/api/meta":
			return self._send_json({
				"version": __version__,
				"providers": list(exporter.PROVIDERS),
				"tools": {n: t["description"] for n, t in runtime.TOOLS.items()},
				"browser_tools": list(exporter.BROWSER_TOOLS),
				"playground_tools": sorted(PLAYGROUND_TOOLS),
				"copilot_tools": list(exporter.COPILOT_TOOLS),
				"defaults": exporter.DEFAULT_CONFIG,
			})
		if self.path.startswith("/videos/"):
			return self._serve_video()
		return super().do_GET()

	def _serve_video(self):
		"""Serve a video file with HTTP Range support so the browser can seek."""
		rel = urllib.parse.unquote(urllib.parse.urlparse(self.path).path).lstrip("/")
		video_root = (WEB_DIR / "videos").resolve()
		path = (WEB_DIR / rel).resolve()
		if video_root not in path.parents or not path.is_file():
			return self.send_error(HTTPStatus.NOT_FOUND)
		size = path.stat().st_size
		start, end, status = 0, size - 1, HTTPStatus.OK
		range_header = (self.headers.get("Range") or "").strip()
		if range_header:
			match = re.fullmatch(r"bytes=(\d*)-(\d*)", range_header)
			if match and match.group(1):
				start = int(match.group(1))
				end = min(int(match.group(2)), size - 1) if match.group(2) else size - 1
			elif match and match.group(2):
				start = max(0, size - int(match.group(2)))
			if not match or not (match.group(1) or match.group(2)) or start > end:
				self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
				self.send_header("Content-Range", f"bytes */{size}")
				self.send_header("Content-Length", "0")
				self.end_headers()
				return None
			status = HTTPStatus.PARTIAL_CONTENT
		self.send_response(status)
		self.send_header("Content-Type", self.guess_type(str(path)))
		self.send_header("Accept-Ranges", "bytes")
		self.send_header("Content-Length", str(end - start + 1))
		if status == HTTPStatus.PARTIAL_CONTENT:
			self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
		self.end_headers()
		try:
			with path.open("rb") as f:
				f.seek(start)
				remaining = end - start + 1
				while remaining > 0:
					chunk = f.read(min(256 * 1024, remaining))
					if not chunk:
						break
					self.wfile.write(chunk)
					remaining -= len(chunk)
		except (ConnectionResetError, BrokenPipeError, ConnectionAbortedError):
			pass  # the browser cancelled the request (normal while seeking)
		return None

	def do_POST(self):
		if not self._same_origin():
			return self._send_json({"error": "Cross-origin requests are not allowed."}, HTTPStatus.FORBIDDEN)
		try:
			data = self._read_json()
		except (ValueError, UnicodeDecodeError) as exc:
			return self._send_json({"error": f"Invalid request: {exc}"}, HTTPStatus.BAD_REQUEST)

		try:
			if self.path == "/api/prompt":
				return self._send_json({"prompt": exporter.compiled_prompt(data.get("config") or {})})

			if self.path == "/api/validate":
				exporter.normalize_config(data.get("config") or {})
				return self._send_json({"ok": True})

			if self.path == "/api/export":
				filename, blob = exporter.build_zip(data.get("config") or {})
				self.send_response(HTTPStatus.OK)
				self.send_header("Content-Type", "application/zip")
				self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
				self.send_header("Content-Length", str(len(blob)))
				self.end_headers()
				self.wfile.write(blob)
				return None

			if self.path == "/api/chat":
				cfg = exporter.normalize_config(data.get("config") or {})
				message = str(data.get("message") or "").strip()
				if not message:
					return self._send_json({"error": "Message is empty."}, HTTPStatus.BAD_REQUEST)
				history = [
					{"role": m["role"], "content": str(m["content"])}
					for m in (data.get("history") or [])
					if isinstance(m, dict) and m.get("role") in ("user", "assistant") and m.get("content")
				]
				reply, events = runtime.run_turn(
					cfg, history, message, api_key=(data.get("api_key") or None), allowed_tools=PLAYGROUND_TOOLS,
				)
				return self._send_json({"reply": reply, "tool_events": events})

			if self.path == "/api/models":
				models = list_models(str(data.get("provider") or "ollama"), str(data.get("base_url") or ""), data.get("api_key"))
				return self._send_json({"models": models})
		except exporter.ConfigError as exc:
			return self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
		except runtime.LLMError as exc:
			return self._send_json({"error": str(exc)}, HTTPStatus.BAD_GATEWAY)
		except Exception as exc:  # noqa: BLE001
			return self._send_json({"error": f"Unexpected error: {exc}"}, HTTPStatus.INTERNAL_SERVER_ERROR)

		return self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)


def main(argv=None):
	parser = argparse.ArgumentParser(description="AgentForge - no-code custom agent builder")
	parser.add_argument("--host", default="127.0.0.1")
	parser.add_argument("--port", type=int, default=8765)
	parser.add_argument("--no-browser", action="store_true")
	args = parser.parse_args(argv)

	httpd = ThreadingHTTPServer((args.host, args.port), Handler)
	url = f"http://{'127.0.0.1' if args.host in ('0.0.0.0', '') else args.host}:{args.port}"
	print(f"AgentForge {__version__} running at {url}  (free - no billing). Press Ctrl+C to stop.")
	if not args.no_browser:
		threading.Timer(0.8, lambda: webbrowser.open(url)).start()
	try:
		httpd.serve_forever()
	except KeyboardInterrupt:
		print("\nStopped.")
	finally:
		httpd.server_close()
	return 0


if __name__ == "__main__":
	sys.exit(main())
