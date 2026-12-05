import io
import json
import sys
import threading
import unittest
import urllib.error
import urllib.request
import zipfile
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import server  # noqa: E402
from agentforge import exporter  # noqa: E402
from tests.helpers import FakeProvider  # noqa: E402


class ExporterTests(unittest.TestCase):
	def test_normalize_applies_defaults_and_strips_secrets(self):
		cfg = exporter.normalize_config({"name": "  My Helper ", "model": {"provider": "openai", "model": "gpt-4o-mini", "api_key": "sk-secret", "temperature": "9"}})
		self.assertEqual(cfg["name"], "My Helper")
		self.assertEqual(cfg["slug"], "my-helper")
		self.assertNotIn("api_key", cfg["model"])
		self.assertEqual(cfg["model"]["temperature"], 2.0)
		self.assertEqual(cfg["memory"]["max_turns"], 10)

	def test_validation_errors(self):
		for bad in ({"name": ""}, {"name": "x", "model": {"model": ""}}, {"name": "x", "model": {"provider": "nope"}},
					{"name": "x", "model": {"provider": "azure_openai", "model": "dep"}},
					{"name": "x", "exports": {"python": False, "html": False, "ollama": False, "copilot": False}}):
			with self.subTest(bad=bad), self.assertRaises(exporter.ConfigError):
				exporter.normalize_config(bad)

	def test_package_contents(self):
		cfg = {
			"name": "Mail Bot", "description": "Writes 'great' emails", "examples": [{"user": "u", "assistant": 'a """ b'}],
			"greeting": "</script><script>alert(1)</script>", "tools": {"builtin": ["datetime", "read_file"], "copilot": ["search", "bogus"]},
			"model": {"api_key": "should-not-leak"},
		}
		files = exporter.build_files(cfg)
		self.assertEqual(set(files), {"agent.json", "README.md", "agent.py", "run.bat", "run.sh", "workspace/README.txt", "chat.html", "Modelfile", "mail-bot.agent.md"})
		self.assertNotIn("should-not-leak", "".join(files.values()))

		modelfile = files["Modelfile"]
		self.assertIn("FROM llama3.2", modelfile)
		self.assertIn('MESSAGE assistant """a " " " b"""', modelfile)

		agent_md = files["mail-bot.agent.md"]
		self.assertTrue(agent_md.startswith("---\nname: 'Mail Bot'\ndescription: 'Writes ''great'' emails'\ntools: ['search']\n---"))

		html = files["chat.html"]
		self.assertNotIn("__AGENT_CONFIG__", html)
		self.assertNotIn("</script><script>alert(1)", html)
		embedded = json.loads(html.split("const AGENT = ", 1)[1].split("const STORE", 1)[0].rstrip().rstrip(";"))
		self.assertEqual(embedded["tools"], ["datetime"])
		self.assertEqual(embedded["greeting"], "</script><script>alert(1)</script>")
		self.assertEqual(embedded["base_messages"][0]["role"], "system")

	def test_export_selection(self):
		files = exporter.build_files({"name": "A", "exports": {"python": False, "html": True, "ollama": False, "copilot": False}})
		self.assertEqual(set(files), {"agent.json", "README.md", "chat.html"})

	def test_docker_export(self):
		only_docker = {"python": False, "html": False, "ollama": False, "copilot": False, "docker": True}
		files = exporter.build_files({"name": "Box Bot", "model": {"provider": "ollama", "model": "llama3.2"}, "exports": only_docker})
		self.assertEqual(set(files), {
			"agent.json", "README.md", "agent.py", "workspace/README.txt", "Dockerfile", "docker-compose.yml", ".dockerignore",
		})
		self.assertIn('CMD ["python", "agent.py", "--serve", "--host", "0.0.0.0", "--port", "8080"]', files["Dockerfile"])
		self.assertIn("USER agent", files["Dockerfile"])
		compose = files["docker-compose.yml"]
		self.assertIn("image: box-bot:latest", compose)
		self.assertIn('AGENT_BASE_URL: "http://host.docker.internal:11434"', compose)
		self.assertIn('"127.0.0.1:8080:8080"', compose)
		self.assertIn("Option E - Docker", files["README.md"])
		self.assertIn("--serve", files["agent.py"])

		cloud = exporter.build_files({
			"name": "Cloud", "model": {"provider": "openai", "model": "gpt-4o-mini", "api_key_env": "OPENAI_API_KEY", "api_key": "sk-secret"},
			"exports": only_docker,
		})
		compose = cloud["docker-compose.yml"]
		self.assertIn("OPENAI_API_KEY: ${OPENAI_API_KEY:-}", compose)
		self.assertNotIn("AGENT_BASE_URL", compose)
		self.assertFalse(any("sk-secret" in text for text in cloud.values()))

		custom = exporter.build_files({
			"name": "Custom", "exports": only_docker,
			"model": {"provider": "openai_compatible", "model": "m", "base_url": "http://127.0.0.1:5000/v1", "api_key_env": "bad name\nx: y"},
		})["docker-compose.yml"]
		self.assertIn('AGENT_BASE_URL: "http://host.docker.internal:5000/v1"', custom)
		self.assertIn("AGENT_API_KEY: ${AGENT_API_KEY:-}", custom)
		self.assertNotIn("x: y", custom)

		# Docker is opt-in and the terminal app keeps its scripts
		self.assertNotIn("Dockerfile", exporter.build_files({"name": "Default"}))

	def test_zip(self):
		name, blob = exporter.build_zip({"name": "Zip Agent"})
		self.assertEqual(name, "zip-agent.zip")
		with zipfile.ZipFile(io.BytesIO(blob)) as zf:
			self.assertIsNone(zf.testzip())
			self.assertIn("zip-agent/agent.py", zf.namelist())
			self.assertEqual(json.loads(zf.read("zip-agent/agent.json"))["name"], "Zip Agent")


class ServerTests(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		cls.fake = FakeProvider()
		cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
		cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}"
		threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

	@classmethod
	def tearDownClass(cls):
		cls.httpd.shutdown()
		cls.httpd.server_close()
		cls.fake.close()

	def request(self, path, body=None, headers=None):
		data = json.dumps(body).encode() if body is not None else None
		req = urllib.request.Request(self.base + path, data=data, headers={"Content-Type": "application/json", **(headers or {})})
		try:
			with urllib.request.urlopen(req, timeout=30) as r:
				return r.status, r.headers, r.read()
		except urllib.error.HTTPError as e:
			return e.code, e.headers, e.read()

	def test_static_and_meta(self):
		status, _, body = self.request("/")
		self.assertEqual(status, 200)
		self.assertIn(b"AgentForge", body)
		for asset in ("/js/app.js", "/js/templates.js", "/css/styles.css"):
			self.assertEqual(self.request(asset)[0], 200)
		status, _, body = self.request("/api/meta")
		meta = json.loads(body)
		self.assertIn("calculator", meta["tools"])
		self.assertEqual(json.loads(self.request("/api/health")[2])["billing"], "disabled")

	def test_prompt_preview(self):
		status, _, body = self.request("/api/prompt", {"config": {"name": "Zed", "persona": {"role": "a pirate"}}})
		self.assertEqual(status, 200)
		self.assertIn("You are Zed, a pirate.", json.loads(body)["prompt"])

	def test_export(self):
		status, headers, body = self.request("/api/export", {"config": {"name": "Exported"}})
		self.assertEqual(status, 200)
		self.assertEqual(headers["Content-Type"], "application/zip")
		self.assertIn('filename="exported.zip"', headers["Content-Disposition"])
		self.assertIn("exported/chat.html", zipfile.ZipFile(io.BytesIO(body)).namelist())
		status, _, body = self.request("/api/export", {"config": {"name": ""}})
		self.assertEqual(status, 400)
		self.assertIn("name is required", json.loads(body)["error"])

	def test_chat_with_tools(self):
		cfg = {"name": "Calc", "tools": {"builtin": ["calculator", "read_file"]}, "model": {"provider": "ollama", "model": "llama3.2", "base_url": self.fake.url}}
		status, _, body = self.request("/api/chat", {"config": cfg, "history": [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hey"}], "message": "calculate please"})
		self.assertEqual(status, 200, body)
		data = json.loads(body)
		self.assertEqual(data["reply"], "The tool said: 6*7 = 42")
		system = self.fake.requests[-1]["body"]["messages"][0]["content"]
		self.assertIn("calculator", system)
		self.assertNotIn("read_file", system)  # file tools are disabled in the playground

	def test_chat_provider_error(self):
		cfg = {"name": "x", "model": {"provider": "ollama", "model": "m", "base_url": "http://127.0.0.1:1"}}
		status, _, body = self.request("/api/chat", {"config": cfg, "message": "hi"})
		self.assertEqual(status, 502)
		self.assertIn("Cannot reach", json.loads(body)["error"])

	def test_model_discovery(self):
		status, _, body = self.request("/api/models", {"provider": "ollama", "base_url": self.fake.url})
		self.assertEqual(json.loads(body)["models"], ["llama3.2", "mistral"])
		status, _, body = self.request("/api/models", {"provider": "lmstudio", "base_url": self.fake.url + "/v1"})
		self.assertEqual(json.loads(body)["models"], ["model-a"])

	def test_cross_origin_rejected(self):
		status, _, _ = self.request("/api/prompt", {"config": {}}, {"Origin": "http://evil.example"})
		self.assertEqual(status, 403)

	def test_help_videos(self):
		videos = sorted((server.WEB_DIR / "videos").glob("*.webm"))
		self.assertGreaterEqual(len(videos), 3)
		catalogue = (server.WEB_DIR / "js" / "videos.js").read_text(encoding="utf-8")
		for v in videos:
			self.assertIn(f"videos/{v.name}", catalogue)
		video, size = videos[0], videos[0].stat().st_size
		path = f"/videos/{video.name}"

		status, headers, body = self.request(path)
		self.assertEqual(status, 200)
		self.assertEqual(headers["Content-Type"], "video/webm")
		self.assertEqual(headers["Accept-Ranges"], "bytes")
		self.assertEqual(len(body), size)
		self.assertEqual(body[:4], b"\x1a\x45\xdf\xa3")  # EBML/WebM magic

		status, headers, body = self.request(path, headers={"Range": "bytes=10-19"})
		self.assertEqual(status, 206)
		self.assertEqual(headers["Content-Range"], f"bytes 10-19/{size}")
		self.assertEqual(body, video.read_bytes()[10:20])

		status, headers, body = self.request(path, headers={"Range": "bytes=-5"})
		self.assertEqual((status, body), (206, video.read_bytes()[-5:]))
		status, headers, body = self.request(path, headers={"Range": f"bytes={size - 3}-"})
		self.assertEqual((status, len(body)), (206, 3))

		for bad in (f"bytes={size}-", "bytes=", "bytes=9-2", "items=0-1"):
			status, headers, _ = self.request(path, headers={"Range": bad})
			self.assertEqual(status, 416, bad)
			self.assertEqual(headers["Content-Range"], f"bytes */{size}")

		for bad in ("/videos/missing.webm", "/videos/..%2f..%2fserver.py", "/videos/%2e%2e/index.html", "/videos/"):
			self.assertEqual(self.request(bad)[0], 404, bad)

		status, _, body = self.request("/")
		self.assertIn(b"js/videos.js", body)
		self.assertIn(b'id="videoModal"', body)


if __name__ == "__main__":
	unittest.main()
