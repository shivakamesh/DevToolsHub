"""Shared test helpers: a fake LLM provider that speaks Ollama, OpenAI, Anthropic and Gemini APIs."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def _last_user_text(messages):
	for m in reversed(messages):
		if m["role"] == "user":
			return m["content"]
	return ""


def fake_reply(last_user: str) -> str:
	"""Ask for the calculator tool once, then answer using its result."""
	if last_user.startswith("<tool_result"):
		return "The tool said: " + last_user.split("\n")[1]
	if "calculate" in last_user.lower():
		return '<tool_call>{"name": "calculator", "arguments": {"expression": "6*7"}}</tool_call>'
	return f"echo: {last_user}"


class FakeProvider:
	def __init__(self):
		self.requests = []
		outer = self

		class Handler(BaseHTTPRequestHandler):
			def log_message(self, *args):
				pass

			def do_GET(self):
				if self.path == "/api/tags":
					return self._json({"models": [{"name": "llama3.2"}, {"name": "mistral"}]})
				if self.path == "/v1/models":
					return self._json({"data": [{"id": "model-a"}]})
				self.send_error(404)

			def do_POST(self):
				body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
				outer.requests.append({"path": self.path, "headers": dict(self.headers), "body": body})
				if self.path == "/api/chat":
					return self._json({"message": {"role": "assistant", "content": fake_reply(_last_user_text(body["messages"]))}})
				if self.path.endswith("/chat/completions") or "/chat/completions?" in self.path:
					return self._json({"choices": [{"message": {"content": fake_reply(_last_user_text(body["messages"]))}}]})
				if self.path == "/v1/messages":
					return self._json({"content": [{"type": "text", "text": fake_reply(_last_user_text(body["messages"]))}]})
				if ":generateContent" in self.path:
					last = [c for c in body["contents"] if c["role"] == "user"][-1]["parts"][0]["text"]
					return self._json({"candidates": [{"content": {"parts": [{"text": fake_reply(last)}]}}]})
				if self.path == "/fail":
					return self._json({"error": "boom"}, 500)
				self.send_error(404)

			def _json(self, data, status=200):
				raw = json.dumps(data).encode()
				self.send_response(status)
				self.send_header("Content-Type", "application/json")
				self.send_header("Content-Length", str(len(raw)))
				self.end_headers()
				self.wfile.write(raw)

		self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
		self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
		threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

	def close(self):
		self.httpd.shutdown()
		self.httpd.server_close()
