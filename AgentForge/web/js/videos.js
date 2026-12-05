/* Help videos for AgentForge.
 * DEMO_VIDEOS are screen recordings of this app (regenerate with: python tools/record_demos.py).
 * YouTube entries were checked with YouTube's oEmbed API (Dec 2026); they are third-party videos. */
window.DEMO_VIDEOS = [
  {
    id: "build", file: "videos/01-build-your-first-agent.webm", duration: "0:40",
    title: "1 · Build your first agent",
    blurb: "Pick a template, name your agent, set its personality and write rules in plain English.",
    steps: ["template", "identity", "persona", "instructions"],
  },
  {
    id: "knowledge", file: "videos/02-knowledge-model-tools.webm", duration: "0:51",
    title: "2 · Knowledge, model, tools & guardrails",
    blurb: "Add knowledge and examples, choose a free local model, switch on tools and set guardrails.",
    steps: ["knowledge", "examples", "model", "tools", "safety"],
  },
  {
    id: "finish", file: "videos/03-test-download-use.webm", duration: "0:40",
    title: "3 · Test, download & use every day",
    blurb: "Chat in the playground, download the package, save to My Agents and open your agent.",
    steps: ["finish"],
  },
];

window.YOUTUBE_SECTIONS = [
  {
    id: "basics", icon: "🧠", title: "Understand AI agents & language models",
    videos: [
      { id: "F8NKVhkZZWI", title: "What are AI Agents?", channel: "IBM Technology" },
      { id: "hLJTcVHW8_I", title: "AI Agents Explained: A Comprehensive Guide for Beginners", channel: "AI Alfie" },
      { id: "LPZh9BOjkQs", title: "Large Language Models explained briefly", channel: "3Blue1Brown" },
      { id: "sal78ACtGTc", title: "What's next for AI agentic workflows ft. Andrew Ng", channel: "Sequoia Capital" },
      { id: "zjkBMFhNj_g", title: "[1hr Talk] Intro to Large Language Models", channel: "Andrej Karpathy" },
    ],
  },
  {
    id: "local", icon: "🦙", title: "Free local models: Ollama & LM Studio",
    videos: [
      { id: "UtSSMs6ObqY", title: "Learn Ollama in 15 Minutes – Run LLM Models Locally for FREE", channel: "Tech With Tim" },
      { id: "90ozfdsQOKo", title: "Getting Started on Ollama", channel: "Matt Williams" },
      { id: "Wjrdr0NU4Sk", title: "host ALL your AI locally", channel: "NetworkChuck" },
      { id: "ygUEbCpOOLg", title: "LM Studio Tutorial for Beginners (Free & Local AI)", channel: "Kevin Stratvert" },
      { id: "0Lm3LF52nyU", title: "LM Studio Tutorial in Hindi – Install and Use LM Studio on Windows 11", channel: "AI Tech Gyan" },
      { id: "MI_GwXlqV1A", title: "Custom Ollama Models", channel: "Douglas Starnes" },
      { id: "QTv3DQ1tY6I", title: "Unlock Ollama's Modelfile", channel: "Prompt Engineer 48" },
    ],
  },
  {
    id: "keys", icon: "🔑", title: "Free cloud API keys (Gemini, Groq, OpenRouter)",
    videos: [
      { id: "JdKcFCLotZY", title: "Get Your Gemini API Key in Google AI Studio", channel: "Google Cloud" },
      { id: "EubRtf6SW0w", title: "Get FREE API Keys for ANY AI Project (Gemini, Groq, OpenRouter)", channel: "KG Tech Talks" },
    ],
  },
  {
    id: "prompts", icon: "✍️", title: "Write great instructions (prompt engineering)",
    videos: [
      { id: "MO3U1X8-NNQ", title: "How to Write Better System Prompts", channel: "ZazenCodes" },
      { id: "pwWBcsxEoLk", title: "You SUCK at Prompting AI (Here's the secret)", channel: "NetworkChuck" },
      { id: "T9aRN5JkmL8", title: "AI prompt engineering: A deep dive", channel: "Anthropic" },
    ],
  },
  {
    id: "copilot", icon: "🤖", title: "Use your agent in GitHub Copilot",
    videos: [
      { id: "yb_W8f4mulk", title: "GitHub Copilot Custom Agents Explained", channel: "CodeSnippet by Chetan" },
      { id: "YP-fop0gBw8", title: "How to Create Custom Agents in VS Code", channel: "AI and Technology Simplified" },
    ],
  },
];

/* Which YouTube topics are relevant for each wizard step (shown under the step's help video). */
window.STEP_YOUTUBE = {
  template: ["F8NKVhkZZWI", "hLJTcVHW8_I"],
  identity: ["F8NKVhkZZWI"],
  persona: ["MO3U1X8-NNQ", "pwWBcsxEoLk"],
  instructions: ["MO3U1X8-NNQ", "T9aRN5JkmL8"],
  knowledge: ["MO3U1X8-NNQ"],
  examples: ["pwWBcsxEoLk"],
  model: ["UtSSMs6ObqY", "ygUEbCpOOLg", "JdKcFCLotZY", "EubRtf6SW0w"],
  tools: ["F8NKVhkZZWI", "sal78ACtGTc"],
  safety: ["T9aRN5JkmL8"],
  finish: ["MI_GwXlqV1A", "yb_W8f4mulk"],
};

window.YOUTUBE_SEARCHES = [
  "how to build an AI agent without code",
  "Ollama tutorial for beginners",
  "LM Studio tutorial",
  "Ollama Modelfile custom model",
  "system prompt writing tips",
  "few-shot prompting examples",
  "Gemini API key free",
  "Groq API free tier",
  "OpenRouter free models",
  "GitHub Copilot custom agents",
  "AI agent tools and function calling explained",
  "Ollama tutorial in Hindi",
];
