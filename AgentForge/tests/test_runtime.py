import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agentforge.runtime import agent as runtime  # noqa: E402
from tests.helpers import FakeProvider  # noqa: E402


def make_cfg(provider="ollama", base_url="", **model):
	return {
		"name": "Tester",
		"description": "Test agent.",
		"persona": {"role": "a test bot", "goal": "Pass tests", "tone": ["Friendly"], "style": {"length": "brief", "format": "plain", "language": "German", "emoji": False}},
		"instructions": {"custom": "Be precise.", "rules_do": ["Say hi"], "rules_dont": ["Lie"]},
		"knowledge": [{"title": "Facts", "content": "The sky is blue."}],
		"examples": [{"user": "Q1", "assistant": "A1"}],
		"safety": {"pii_protection": True, "refuse_topics": ["politics"]},
		"tools": {"builtin": ["calculator", "datetime"]},
		"memory": {"enabled": True, "max_turns": 2},
		"model": {"provider": provider, "model": "m", "base_url": base_url, **model},
	}


class PromptTests(unittest.TestCase):
	def test_prompt_contains_all_sections(self):
		prompt = runtime.build_system_prompt(make_cfg())
		for expected in ("You are Tester, a test bot.", "Pass tests", "Tone: Friendly.", "Always reply in German.",
						 "Do not use emojis.", "Be precise.", "## Always\n- Say hi", "## Never\n- Lie",
						 "politics", "sensitive personal data", "### Facts\nThe sky is blue."):
			self.assertIn(expected, prompt)

	def test_base_messages_include_examples_and_tools(self):
		msgs = runtime.base_messages(make_cfg(), ["calculator"])
		self.assertIn("## Tools", msgs[0]["content"])
		self.assertEqual(msgs[1:], [{"role": "user", "content": "Q1"}, {"role": "assistant", "content": "A1"}])

	def test_knowledge_is_truncated(self):
		cfg = make_cfg()
		cfg["knowledge"] = [{"title": "Big", "content": "x" * (runtime.MAX_KNOWLEDGE_CHARS + 100)}]
		self.assertIn("[...truncated]", runtime.build_system_prompt(cfg))


class ToolTests(unittest.TestCase):
	def test_calculator(self):
		self.assertEqual(runtime.tool_calculator({"expression": "2^10 + 1"}, {}), "2**10 + 1 = 1025")
		for bad in ("__import__('os')", "a+1", "9**99999", ""):
			with self.assertRaises(Exception):
				runtime.tool_calculator({"expression": bad}, {})

	def test_parse_tool_call(self):
		self.assertEqual(runtime.parse_tool_call('<tool_call>{"name": "datetime", "arguments": {}}</tool_call>'), {"name": "datetime", "arguments": {}})
		self.assertIsNone(runtime.parse_tool_call("plain answer"))
		self.assertIsNone(runtime.parse_tool_call("<tool_call>{not json}</tool_call>"))

	def test_file_tools_are_sandboxed(self):
		with tempfile.TemporaryDirectory() as tmp:
			ctx = {"workspace": tmp}
			Path(tmp, "a.txt").write_text("hello", encoding="utf-8")
			self.assertEqual(runtime.tool_read_file({"path": "a.txt"}, ctx), "hello")
			self.assertIn("a.txt", runtime.tool_list_files({}, ctx))
			runtime.tool_write_note({"text": "remember"}, ctx)
			self.assertIn("remember", Path(tmp, "notes.md").read_text(encoding="utf-8"))
			for escape in ("../secret.txt", "C:/Windows/win.ini", "/etc/passwd"):
				with self.assertRaises(ValueError):
					runtime.tool_read_file({"path": escape}, ctx)

	def test_disabled_tool_is_refused(self):
		self.assertIn("not available", runtime.run_tool({"name": "fetch_url", "arguments": {}}, ["calculator"], {}))


class ProviderTests(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		cls.fake = FakeProvider()

	@classmethod
	def tearDownClass(cls):
		cls.fake.close()

	def test_all_providers_round_trip_with_tool_call(self):
		cases = [
			("ollama", self.fake.url, None, {}),
			("openai_compatible", self.fake.url + "/v1", None, {}),
			("openai", self.fake.url + "/v1", "sk-test", {}),
			("azure_openai", self.fake.url, "az-key", {"api_version": "2024-10-21"}),
			("anthropic", self.fake.url, "ant-key", {}),
			("gemini", self.fake.url, "gem-key", {}),
		]
		for provider, base, key, extra in cases:
			with self.subTest(provider=provider):
				cfg = make_cfg(provider, base, **extra)
				reply, events = runtime.run_turn(cfg, [], "please calculate", api_key=key)
				self.assertEqual(reply, "The tool said: 6*7 = 42")
				self.assertEqual(events[0]["tool"], "calculator")
				headers = {k.lower(): v for k, v in self.fake.requests[-1]["headers"].items()}
				if provider == "openai":
					self.assertEqual(headers["authorization"], "Bearer sk-test")
				if provider == "azure_openai":
					self.assertEqual(headers["api-key"], "az-key")
					self.assertIn("/openai/deployments/m/chat/completions?api-version=2024-10-21", self.fake.requests[-1]["path"])
				if provider == "anthropic":
					self.assertEqual(headers["x-api-key"], "ant-key")
					self.assertIn("You are Tester", self.fake.requests[-1]["body"]["system"])
				if provider == "gemini":
					self.assertEqual(headers["x-goog-api-key"], "gem-key")
					self.assertIn("You are Tester", self.fake.requests[-1]["body"]["systemInstruction"]["parts"][0]["text"])

	def test_memory_is_trimmed(self):
		agent = runtime.Agent(make_cfg("ollama", self.fake.url))
		for i in range(4):
			self.assertEqual(agent.ask(f"msg {i}"), f"echo: msg {i}")
		sent = self.fake.requests[-1]["body"]["messages"]
		# system + 1 example pair + last 2 turns (4 messages) + new user message
		self.assertEqual(len(sent), 1 + 2 + 4 + 1)
		self.assertEqual(sent[-1]["content"], "msg 3")
		self.assertEqual(sent[-1 - 4]["content"], "msg 1")

	def test_missing_key_and_unreachable_errors(self):
		with self.assertRaises(runtime.LLMError):
			runtime.chat_completion({"provider": "openai", "model": "x"}, [], None)
		with self.assertRaises(runtime.LLMError):
			runtime.chat_completion({"provider": "ollama", "model": "x", "base_url": "http://127.0.0.1:1"}, [{"role": "user", "content": "hi"}])

	def test_cli_once(self):
		with tempfile.TemporaryDirectory() as tmp:
			cfg_path = Path(tmp, "agent.json")
			cfg_path.write_text(json.dumps(make_cfg("ollama", self.fake.url)), encoding="utf-8")
			out = subprocess.run(
				[sys.executable, str(ROOT / "agentforge" / "runtime" / "agent.py"), "--config", str(cfg_path),
				 "--workspace", str(Path(tmp, "ws")), "--once", "hello there"],
				capture_output=True, text=True, timeout=60, encoding="utf-8",
			)
			self.assertEqual(out.returncode, 0, out.stderr)
			self.assertIn("echo: hello there", out.stdout)


if __name__ == "__main__":
	unittest.main()
