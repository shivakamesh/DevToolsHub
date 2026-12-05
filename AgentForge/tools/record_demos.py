"""Records the sample walkthrough videos shown on AgentForge's "How to use" page.

Developer-only tool (the app itself does not need it). Requirements:
	pip install playwright
	python -m playwright install ffmpeg          # video encoder used by Playwright
	Google Chrome installed (override with AF_BROWSER_CHANNEL=msedge, or AF_BROWSER_CHANNEL= for bundled Chromium)
Run:
	python tools/record_demos.py
Output:
	web/videos/01-build-your-first-agent.webm, 02-knowledge-model-tools.webm, 03-test-download-use.webm

AI replies are simulated during recording, so no model or API key is needed.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import threading
import time
import zipfile
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import server  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

OUT_DIR = ROOT / "web" / "videos"
SIZE = {"width": 1280, "height": 720}

OVERLAY_JS = r"""
(() => {
  const install = () => {
	if (document.getElementById('__demo_caption')) return;
	const style = document.createElement('style');
	style.textContent = `
	  #__demo_caption{position:fixed;left:50%;bottom:26px;transform:translateX(-50%);max-width:82%;background:rgba(10,12,24,.93);
		color:#fff;font:600 20px 'Segoe UI',sans-serif;padding:12px 24px;border-radius:12px;border:2px solid #6d5efc;
		box-shadow:0 8px 30px rgba(0,0,0,.55);z-index:99999;text-align:center;pointer-events:none}
	  #__demo_caption:empty{display:none}
	  #__demo_cursor{position:fixed;left:-60px;top:-60px;width:24px;height:24px;border-radius:50%;background:rgba(255,214,10,.45);
		border:2px solid #ffd60a;z-index:100000;pointer-events:none;transform:translate(-50%,-50%);transition:transform .12s}
	  #__demo_cursor.down{transform:translate(-50%,-50%) scale(.65);background:rgba(255,214,10,.9)}`;
	document.head.appendChild(style);
	const cap = Object.assign(document.createElement('div'), {id: '__demo_caption'});
	const cur = Object.assign(document.createElement('div'), {id: '__demo_cursor'});
	document.body.append(cap, cur);
	addEventListener('mousemove', (e) => { cur.style.left = e.clientX + 'px'; cur.style.top = e.clientY + 'px'; }, true);
	addEventListener('mousedown', () => cur.classList.add('down'), true);
	addEventListener('mouseup', () => cur.classList.remove('down'), true);
	window.__caption = (t) => { cap.textContent = t || ''; };
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', install); else install();
})();
"""

SUPPORT_REPLIES = [
	("15%", "15% of 240 is **36**. 😊 Anything else I can calculate for you?",
	 [{"tool": "calculator", "arguments": {"expression": "240*15/100"}, "result": "240*15/100 = 36.0"}]),
	("return", "No problem! You can return any item within **30 days** in its original condition.\n\n"
			   "1. Pack the item with its receipt\n2. Print the free return label from your account\n"
			   "3. Drop it at any post office\n\nWould you like me to start a return for you?", []),
	("", "I'd be happy to help! 😊 Orders ship within **2 business days**.\n\n"
		 "Could you share your order number so I can check the delivery status for you?", []),
]


def scripted_reply(message: str):
	for key, reply, events in SUPPORT_REPLIES:
		if key.lower() in message.lower():
			return reply, events
	return SUPPORT_REPLIES[-1][1], []


def mock_backend(page):
	def chat(route):
		message = json.loads(route.request.post_data)["message"]
		reply, events = scripted_reply(message)
		time.sleep(1.0)
		route.fulfill(status=200, content_type="application/json", body=json.dumps({"reply": reply, "tool_events": events}))

	def models(route):
		route.fulfill(status=200, content_type="application/json", body=json.dumps({"models": ["llama3.2", "mistral", "qwen2.5:7b"]}))

	def ollama(route):
		body = json.loads(route.request.post_data)
		last = [m for m in body["messages"] if m["role"] == "user"][-1]["content"]
		time.sleep(1.0)
		route.fulfill(status=200, content_type="application/json", headers={"Access-Control-Allow-Origin": "*"},
					  body=json.dumps({"message": {"role": "assistant", "content": scripted_reply(last)[0]}}))

	page.route("**/api/chat", lambda r: chat(r) if r.request.url.startswith(BASE) else ollama(r))
	page.route("**/api/models", models)


class Demo:
	def __init__(self, page):
		self.page = page

	def wait(self, seconds):
		self.page.wait_for_timeout(int(seconds * 1000))

	def caption(self, text, hold=0.0):
		self.page.evaluate("t => window.__caption && window.__caption(t)", text)
		if hold:
			self.wait(hold)

	def move(self, selector):
		loc = self.page.locator(selector).first
		loc.scroll_into_view_if_needed()
		box = loc.bounding_box()
		self.page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2, steps=22)
		self.wait(0.25)
		return loc

	def click(self, selector, pause=0.7):
		self.move(selector).click()
		self.wait(pause)

	def type(self, selector, text, clear=True, delay=45):
		loc = self.move(selector)
		loc.click()
		if clear:
			loc.fill("")
		loc.press_sequentially(text, delay=delay)
		self.wait(0.4)

	def slide(self, selector, value):
		self.move(selector)
		self.page.locator(selector).first.evaluate(
			"(el, v) => { el.value = v; el.dispatchEvent(new Event('input', {bubbles: true})); }", str(value))
		self.wait(0.6)


# ---------------------------------------------------------------------------------- scenarios
def demo_build(d: Demo, page, ctx):
	d.caption("Welcome to AgentForge – build your own AI agent without writing code", 3)
	d.caption("Step 1 · Start from a ready-made template (or choose Blank)", 0.5)
	d.move(".template:has-text('Customer Support')")
	d.move(".template:has-text('Patient Tutor')")
	d.click(".template:has-text('Email Assistant')", 1.2)
	d.caption("Step 2 · Give your agent a name, description and avatar", 0.5)
	d.type("[data-path=name]", "My Email Buddy")
	d.type("[data-path=description]", "Writes and polishes my work emails")
	d.click("#emojiRow button:nth-child(3)")
	d.caption("The preview on the right updates instantly", 2)
	d.caption("Step 3 · Choose who the agent is and how it should sound", 0.5)
	d.click(".step-link:has-text('Persona')", 1)
	d.click(".chip:has-text('Empathetic')")
	d.move("[data-path='persona.style.length']")
	page.select_option("[data-path='persona.style.length']", "brief")
	d.wait(0.6)
	d.click("label.toggle:has([data-path='persona.style.emoji']) span")
	d.caption("Step 4 · Write instructions and rules in plain English", 0.5)
	d.click(".step-link:has-text('Instructions')", 1)
	d.click("[data-list='instructions.rules_do'] button:has-text('Add')", 0.3)
	page.keyboard.type("Sign every email as 'Best regards, Priya'", delay=40)
	d.wait(0.6)
	d.click("[data-list='instructions.rules_dont'] button:has-text('Add')", 0.3)
	page.keyboard.type("Never share internal project names", delay=40)
	d.wait(0.8)
	d.move("#pvPrompt")
	d.caption("AgentForge turns your choices into the agent's instructions automatically →", 3)
	d.caption("Next video: add knowledge, choose a free model and switch on tools", 3)


def demo_knowledge(d: Demo, page, ctx):
	page.click(".template:has-text('Customer Support')")
	d.caption("Step 5 · Give your agent knowledge – paste text or upload files", 0.5)
	d.click(".step-link:has-text('Knowledge')", 1)
	d.click("#btnAddKnowledge", 0.5)
	d.type("#knowledgeList .card:last-child input", "Shipping policy", clear=False)
	d.type("#knowledgeList .card:last-child textarea",
		   "Free shipping on orders above Rs. 999.\nExpress delivery (1 day) costs Rs. 99.", clear=False, delay=25)
	d.move("label.btn:has(#knowledgeFiles)")
	d.caption("You can also upload .txt, .md, .csv or .json files – the meter shows how much is used", 3)
	d.caption("Step 6 · Show example answers and suggest starter questions", 0.5)
	d.click(".step-link:has-text('Examples')", 1)
	d.click("#btnAddExample", 0.5)
	d.type("#exampleList .card:last-child textarea >> nth=0", "Do you ship to Pune?", clear=False)
	d.type("#exampleList .card:last-child textarea >> nth=1",
		   "Yes! 🚚 We deliver across India, usually within 3–5 days.", clear=False, delay=30)
	d.caption("Step 7 · Choose the AI model – Ollama and LM Studio are free and run on your PC", 0.5)
	d.click(".step-link:has-text('Model')", 1)
	d.move(".provider:has-text('Google Gemini')")
	d.move(".provider:has-text('Groq')")
	d.click(".provider:has-text('Ollama')", 0.6)
	d.caption("Click Detect to list the models installed on your computer", 0.5)
	d.click("#btnDetectModels", 2)
	d.caption("Lower creativity gives more precise, consistent answers", 0.5)
	d.slide("[data-path='model.temperature']", 0.3)
	d.wait(1)
	d.caption("Step 8 · Switch on tools and choose how much the agent remembers", 0.5)
	d.click(".step-link:has-text('Tools')", 1)
	d.click("#toolRows tr:has-text('calculator') input")
	d.slide("[data-path='memory.max_turns']", 15)
	d.caption("Step 9 · Add guardrails so answers stay safe and on topic", 0.5)
	d.click(".step-link:has-text('Guardrails')", 1)
	d.click("label.toggle:has([data-path='safety.cite_sources']) span")
	d.click("[data-list='safety.refuse_topics'] button:has-text('Add')", 0.3)
	page.keyboard.type("Legal advice", delay=50)
	d.wait(0.8)
	d.caption("Next video: test your agent, download it and use it every day", 3)


def demo_finish(d: Demo, page, ctx):
	page.click(".template:has-text('Customer Support')")
	page.click(".step-link:has-text('Tools')")
	page.locator("#toolRows tr:has-text('calculator') input").check()
	page.click(".step-link:has-text('Test')")
	d.wait(0.8)
	d.caption("Step 10 · Test your agent in the playground before downloading", 0.5)
	d.click(".pg-chat .chip:has-text('Where is my order?')", 0.2)
	page.wait_for_selector(".pg-chat .msg.assistant:has-text('2 business days')")
	d.wait(2)
	d.caption("Tools such as the calculator are used automatically when needed", 0.3)
	d.type("#pgInput", "What is 15% of 240?")
	page.keyboard.press("Enter")
	page.wait_for_selector(".pg-chat .msg.assistant:has-text('is 36')")
	d.wait(2.5)
	d.caption("Choose what goes into your download", 0.5)
	d.move(".export-card:has-text('Terminal app')")
	d.move(".export-card:has-text('Browser chat')")
	d.move(".export-card:has-text('Ollama model')")
	d.move(".export-card:has-text('Copilot agent')")
	d.caption("Download a .zip with everything needed to use your agent", 0.3)
	with page.expect_download() as dl:
		d.click("#btnDownload", 0.3)
	zip_path = Path(tempfile.mkdtemp()) / dl.value.suggested_filename
	dl.value.save_as(zip_path)
	d.wait(2)
	d.caption("Save it to My Agents to edit, duplicate or download it again later", 0.3)
	d.click("#btnSaveLib", 0.8)
	d.click(".tab[data-view=library]", 2.5)
	extract = zip_path.parent / "pkg"
	zipfile.ZipFile(zip_path).extractall(extract)
	chat_html = next(extract.glob("*/chat.html"))
	d.caption("Unzip it and open chat.html – your personal agent is ready for daily use", 0.3)
	page.goto(chat_html.as_uri())
	page.wait_for_selector(".msg.assistant")
	d.caption("Unzip it and open chat.html – your personal agent is ready for daily use", 2)
	d.click(".starters button:has-text('return')", 0.2)
	page.wait_for_selector(".msg.assistant:has-text('30 days')")
	d.wait(2.5)
	d.caption("You can also double-click run.bat for a terminal chat, or load the Modelfile into Ollama", 4)
	d.caption("That's it – happy building! 🎉", 2.5)


DEMOS = [
	("01-build-your-first-agent", demo_build),
	("02-knowledge-model-tools", demo_knowledge),
	("03-test-download-use", demo_finish),
]
BASE = ""


def main():
	global BASE
	httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
	BASE = f"http://127.0.0.1:{httpd.server_address[1]}"
	threading.Thread(target=httpd.serve_forever, daemon=True).start()
	OUT_DIR.mkdir(parents=True, exist_ok=True)
	channel = os.environ.get("AF_BROWSER_CHANNEL", "chrome") or None
	only = set(sys.argv[1:])
	with sync_playwright() as p:
		browser = p.chromium.launch(channel=channel, headless=True)
		for name, scenario in DEMOS:
			if only and name not in only:
				continue
			tmp = tempfile.mkdtemp()
			ctx = browser.new_context(viewport=SIZE, record_video_dir=tmp, record_video_size=SIZE, accept_downloads=True)
			ctx.add_init_script(OVERLAY_JS)
			page = ctx.new_page()
			mock_backend(page)
			page.goto(BASE + "/")
			page.wait_for_selector(".template")
			page.wait_for_timeout(500)
			started = time.time()
			scenario(Demo(page), page, ctx)
			video = page.video
			ctx.close()
			target = OUT_DIR / f"{name}.webm"
			shutil.move(video.path(), target)
			shutil.rmtree(tmp, ignore_errors=True)
			print(f"recorded {target.name}: {time.time() - started:.0f}s, {target.stat().st_size / 1e6:.1f} MB")
		browser.close()
	httpd.shutdown()


if __name__ == "__main__":
	main()
