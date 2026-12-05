/* AgentForge browser-only API.
 * Used when the Python server (server.py) is not available, e.g. on the hosted static website.
 * It mirrors server.py, agentforge/exporter.py and agentforge/runtime/agent.py, so keep those in sync.
 * Everything runs in the browser: the playground calls the model provider directly and the
 * download zip is assembled locally. Nothing is sent to the website. */
(() => {
  "use strict";

  const SCHEMA = "agentforge/v1";
  const VERSION = "1.0.0";
  const MAX_TOOL_ROUNDS = 5;
  const MAX_KNOWLEDGE_CHARS = 60000;
  const RUNTIME_DIR = "runtime/"; // copies of agentforge/runtime/agent.py and chat.html

  const TOOLS = {
    datetime: { args: "{}", description: "Get the current local date and time." },
    calculator: { args: '{"expression": "(12.5*4)/3"}', description: "Evaluate an arithmetic expression exactly." },
    list_files: { args: '{"path": "."}', description: "List files in the agent workspace folder." },
    read_file: { args: '{"path": "report.txt"}', description: "Read a text file from the agent workspace folder." },
    write_note: { args: '{"text": "..."}', description: "Append a note to notes.md in the agent workspace." },
    fetch_url: { args: '{"url": "https://example.com"}', description: "Download a web page and return its text." },
  };
  const BROWSER_TOOLS = ["datetime", "calculator"];
  const PLAYGROUND_TOOLS = ["calculator", "datetime"];
  const COPILOT_TOOLS = ["codebase", "search", "usages", "problems", "changes", "editFiles", "runCommands",
    "runTasks", "terminalLastCommand", "fetch", "githubRepo", "testFailure", "findTestFiles"];
  const PROVIDERS = ["ollama", "lmstudio", "openai", "azure_openai", "anthropic", "gemini", "groq", "openrouter", "openai_compatible"];
  const DEFAULT_BASE_URLS = {
    ollama: "http://localhost:11434", lmstudio: "http://localhost:1234/v1", openai: "https://api.openai.com/v1",
    groq: "https://api.groq.com/openai/v1", openrouter: "https://openrouter.ai/api/v1",
    anthropic: "https://api.anthropic.com", gemini: "https://generativelanguage.googleapis.com",
  };
  const OPENAI_STYLE = ["openai", "lmstudio", "groq", "openrouter", "openai_compatible"];
  const KEY_REQUIRED = ["openai", "groq", "openrouter", "anthropic", "gemini", "azure_openai"];
  const LOCAL_PROVIDERS = ["ollama", "lmstudio", "openai_compatible"];

  const DEFAULT_CONFIG = {
    schema: SCHEMA, name: "My Agent", description: "", avatar: "🤖", category: "custom", theme_color: "#6d5efc",
    greeting: "", starters: [],
    persona: {
      role: "", goal: "", audience: "", tone: [], expertise: "",
      style: { length: "balanced", format: "markdown", language: "auto", emoji: false },
    },
    instructions: { custom: "", rules_do: [], rules_dont: [] },
    knowledge: [], examples: [],
    model: {
      provider: "ollama", model: "llama3.2", base_url: "", api_key_env: "", api_version: "",
      temperature: 0.7, top_p: 0.9, max_tokens: 1024, context_window: 8192,
    },
    memory: { enabled: true, max_turns: 10, save_transcripts: false },
    tools: { builtin: ["datetime", "calculator"], copilot: [] },
    safety: {
      ask_clarifying: false, admit_uncertainty: true, cite_sources: false, pii_protection: true,
      stay_on_topic: false, refuse_topics: [],
    },
    exports: { python: true, html: true, ollama: true, copilot: true, docker: false },
  };
  const FLOAT_PATHS = new Set(["model.temperature", "model.top_p"]);

  class ConfigError extends Error {}
  class LLMError extends Error {}

  const isObj = (v) => v !== null && typeof v === "object" && !Array.isArray(v);
  const clone = (v) => JSON.parse(JSON.stringify(v));
  const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));

  function slugify(name) {
    const slug = String(name || "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
    return slug.slice(0, 60) || "my-agent";
  }

  function merge(defaults, value, path = "") {
    if (isObj(defaults)) {
      const v = isObj(value) ? value : {};
      const out = {};
      for (const [k, d] of Object.entries(defaults)) out[k] = merge(d, v[k], path ? `${path}.${k}` : k);
      for (const [k, x] of Object.entries(v)) if (!(k in out)) out[k] = x;
      return out;
    }
    if (value === undefined || value === null) return clone(defaults);
    if (typeof defaults === "boolean") return Boolean(value);
    if (typeof defaults === "number") {
      const n = Number(value);
      if (typeof value === "boolean" || Number.isNaN(n) || value === "") return defaults;
      return FLOAT_PATHS.has(path) ? n : Math.trunc(n);
    }
    if (typeof defaults === "string") return String(value);
    if (Array.isArray(defaults)) return Array.isArray(value) ? value : clone(defaults);
    return value;
  }

  const strList = (items) => (Array.isArray(items) ? items : [])
    .filter((i) => typeof i === "string" || typeof i === "number").map((i) => String(i).trim()).filter(Boolean);
  const text = (v) => String(v == null ? "" : v);

  function normalizeConfig(raw, validate = true) {
    if (!isObj(raw)) throw new ConfigError("Agent configuration must be a JSON object.");
    const cfg = merge(DEFAULT_CONFIG, raw);
    cfg.schema = SCHEMA;
    cfg.name = cfg.name.trim().slice(0, 80);
    cfg.slug = slugify(cfg.name);
    cfg.starters = strList(cfg.starters).slice(0, 8);
    cfg.persona.tone = strList(cfg.persona.tone);
    for (const key of ["rules_do", "rules_dont"]) cfg.instructions[key] = strList(cfg.instructions[key]);
    cfg.safety.refuse_topics = strList(cfg.safety.refuse_topics);
    cfg.knowledge = (Array.isArray(cfg.knowledge) ? cfg.knowledge : [])
      .filter((k) => isObj(k) && text(k.content).trim())
      .map((k) => ({ title: text(k.title || "Untitled").trim(), content: text(k.content) }));
    cfg.examples = (Array.isArray(cfg.examples) ? cfg.examples : [])
      .filter((e) => isObj(e) && text(e.user).trim() && text(e.assistant).trim())
      .map((e) => ({ user: text(e.user).trim(), assistant: text(e.assistant).trim() }));
    cfg.tools.builtin = strList(cfg.tools.builtin).filter((t) => t in TOOLS);
    cfg.tools.copilot = strList(cfg.tools.copilot).filter((t) => COPILOT_TOOLS.includes(t));

    const m = cfg.model;
    delete m.api_key; // secrets never go into a package
    m.model = m.model.trim();
    m.base_url = m.base_url.trim();
    m.temperature = clamp(m.temperature, 0, 2);
    m.top_p = clamp(m.top_p, 0, 1);
    m.max_tokens = clamp(m.max_tokens, 16, 200000);
    m.context_window = clamp(m.context_window, 512, 1000000);
    cfg.memory.max_turns = clamp(cfg.memory.max_turns, 1, 100);
    if (!/^#[0-9a-fA-F]{6}$/.test(cfg.theme_color)) cfg.theme_color = DEFAULT_CONFIG.theme_color;

    const errors = [];
    if (!cfg.name) errors.push("Agent name is required.");
    if (!PROVIDERS.includes(m.provider)) errors.push(`Unknown model provider '${m.provider}'.`);
    if (!m.model) errors.push("Model name is required.");
    if (["azure_openai", "openai_compatible"].includes(m.provider) && !m.base_url) errors.push("An endpoint / base URL is required for this provider.");
    if (!Object.values(cfg.exports).some(Boolean)) errors.push("Select at least one export format.");
    if (errors.length && validate) throw new ConfigError(errors.join(" "));
    return cfg;
  }

  // ------------------------------------------------------------------ system prompt
  const LENGTH_HINTS = {
    brief: "Keep answers short (1-3 sentences) unless the user asks for more detail.",
    balanced: "Give moderately detailed answers and expand only when it is useful.",
    detailed: "Give thorough, well-structured and detailed answers.",
  };
  const FORMAT_HINTS = {
    markdown: "Format responses with Markdown (headings, lists, tables, code blocks) when helpful.",
    plain: "Respond in plain text without Markdown formatting.",
    bullets: "Prefer concise bullet points over long paragraphs.",
    steps: "Structure answers as numbered, step-by-step instructions when possible.",
    json: "Always respond with valid JSON only, without any extra prose.",
  };
  const bullets = (items) => (items || []).map((i) => text(i).trim()).filter(Boolean).map((i) => `- ${i}`).join("\n");

  function buildSystemPrompt(cfg) {
    const persona = cfg.persona || {};
    const style = persona.style || {};
    const ins = cfg.instructions || {};
    const safety = cfg.safety || {};
    const parts = [];
    const name = text(cfg.name || "Assistant").trim();
    const role = text(persona.role || "a helpful AI assistant").trim();
    parts.push(`You are ${name}, ${role}.`);
    if (text(cfg.description).trim()) parts.push(cfg.description.trim());
    if (text(persona.goal).trim()) parts.push(`Your primary goal: ${persona.goal.trim()}`);
    if (text(persona.audience).trim()) parts.push(`Your audience: ${persona.audience.trim()}`);

    const styleLines = [];
    if (persona.tone && persona.tone.length) styleLines.push(`Tone: ${persona.tone.join(", ")}.`);
    if (persona.expertise) styleLines.push(`Pitch explanations at a ${persona.expertise} level.`);
    if (LENGTH_HINTS[style.length]) styleLines.push(LENGTH_HINTS[style.length]);
    if (FORMAT_HINTS[style.format]) styleLines.push(FORMAT_HINTS[style.format]);
    const language = text(style.language).trim();
    styleLines.push(language && language.toLowerCase() !== "auto" ? `Always reply in ${language}.` : "Reply in the same language the user writes in.");
    styleLines.push(style.emoji ? "Use emojis where they add warmth or clarity." : "Do not use emojis.");
    parts.push("## Style\n" + bullets(styleLines));

    if (text(ins.custom).trim()) parts.push("## Instructions\n" + ins.custom.trim());
    if (bullets(ins.rules_do)) parts.push("## Always\n" + bullets(ins.rules_do));
    if (bullets(ins.rules_dont)) parts.push("## Never\n" + bullets(ins.rules_dont));

    const guard = [];
    if (safety.ask_clarifying) guard.push("If a request is ambiguous, ask a short clarifying question before answering.");
    if (safety.admit_uncertainty !== false) guard.push("If you are not sure about something, say so honestly instead of guessing.");
    if (safety.cite_sources) guard.push("When you use the reference knowledge or a fetched web page, mention which source you used.");
    if (safety.pii_protection) guard.push("Never ask for, store or repeat sensitive personal data (passwords, card numbers, ID numbers).");
    if (safety.stay_on_topic) guard.push("Politely decline requests that are unrelated to your purpose and steer back to your goal.");
    if (bullets(safety.refuse_topics)) guard.push("Politely refuse to discuss these topics: " + safety.refuse_topics.map((t) => text(t).trim()).filter(Boolean).join(", ") + ".");
    if (guard.length) parts.push("## Guardrails\n" + bullets(guard));

    const knowledge = (cfg.knowledge || []).filter((k) => text(k.content).trim());
    if (knowledge.length) {
      const chunks = [];
      let used = 0;
      for (const item of knowledge) {
        let body = item.content.trim();
        const remaining = MAX_KNOWLEDGE_CHARS - used;
        if (remaining <= 0) break;
        if (body.length > remaining) body = body.slice(0, remaining) + "\n[...truncated]";
        used += body.length;
        chunks.push(`### ${text(item.title || "Untitled").trim()}\n${body}`);
      }
      parts.push("## Reference knowledge\nUse the following information when it is relevant. "
        + "If the answer is not covered here or by your general knowledge, say so.\n\n" + chunks.join("\n\n"));
    }
    return parts.join("\n\n");
  }

  function toolInstructions(names) {
    if (!names.length) return "";
    const lines = names.map((n) => `- ${n}: ${TOOLS[n].description} Arguments example: ${TOOLS[n].args}`);
    return "## Tools\nYou can use tools. To call a tool, reply with ONLY this (no other text):\n"
      + '<tool_call>{"name": "TOOL_NAME", "arguments": {...}}</tool_call>\n'
      + "You will receive the result in a <tool_result> message, then continue answering the user. "
      + "Call a tool only when it is really needed.\nAvailable tools:\n" + lines.join("\n");
  }

  function enabledTools(cfg, allowed) {
    const names = ((cfg.tools || {}).builtin || []).filter((n) => n in TOOLS);
    return allowed ? names.filter((n) => allowed.includes(n)) : names;
  }

  function baseMessages(cfg, tools) {
    const extra = toolInstructions(tools);
    const messages = [{ role: "system", content: buildSystemPrompt(cfg) + (extra ? "\n\n" + extra : "") }];
    for (const ex of cfg.examples || []) {
      if (text(ex.user).trim() && text(ex.assistant).trim()) {
        messages.push({ role: "user", content: ex.user.trim() }, { role: "assistant", content: ex.assistant.trim() });
      }
    }
    return messages;
  }

  // ------------------------------------------------------------------ browser tools
  function calc(expr) {
    const s = String(expr).replace(/\^/g, "**").replace(/×/g, "*").replace(/÷/g, "/");
    if (!s.trim() || s.length > 300) throw new Error("provide a short arithmetic expression");
    let i = 0;
    const peek = () => s.slice(i).match(/^\s*(\*\*|\/\/|[-+*/%()]|\d+(?:\.\d+)?(?:e[-+]?\d+)?|\.\d+)/i);
    const next = () => { const m = peek(); if (!m) throw new Error("only numbers and + - * / // % ** ( ) are allowed"); i += m[0].length; return m[1]; };
    const primary = () => {
      const t = next();
      if (t === "(") { const v = sum(); if (next() !== ")") throw new Error("missing )"); return v; }
      if (t === "-") return -power();
      if (t === "+") return power();
      const n = parseFloat(t);
      if (Number.isNaN(n)) throw new Error("unexpected " + t);
      return n;
    };
    const power = () => {
      const b = primary();
      const m = peek();
      if (m && m[1] === "**") { next(); const e = power(); if (Math.abs(e) > 1000) throw new Error("exponent too large"); return Math.pow(b, e); }
      return b;
    };
    const product = () => {
      let v = power();
      for (;;) {
        const m = peek();
        if (!m || !["*", "/", "//", "%"].includes(m[1])) return v;
        const op = next();
        const r = power();
        if ((op === "/" || op === "//" || op === "%") && r === 0) throw new Error("division by zero");
        v = op === "*" ? v * r : op === "/" ? v / r : op === "//" ? Math.floor(v / r) : v - r * Math.floor(v / r);
      }
    };
    const sum = () => {
      let v = product();
      for (;;) {
        const m = peek();
        if (!m || !["+", "-"].includes(m[1])) return v;
        const r = (next(), m[1] === "+" ? 1 : -1) * product();
        v += r;
      }
    };
    const result = sum();
    if (s.slice(i).trim()) throw new Error("only numbers and + - * / // % ** ( ) are allowed");
    return `${s} = ${result}`;
  }

  const TOOL_FNS = {
    datetime: () => new Date().toString(),
    calculator: (a) => calc(a.expression || ""),
  };

  function parseToolCall(reply) {
    const m = /<tool_call>\s*(\{[\s\S]*?\})\s*(?:<\/tool_call>|$)/.exec(reply || "");
    if (!m) return null;
    try {
      const d = JSON.parse(m[1]);
      if (!isObj(d) || !("name" in d)) return null;
      return { name: String(d.name), arguments: isObj(d.arguments) ? d.arguments : {} };
    } catch { return null; }
  }

  function runTool(call, enabled) {
    if (!enabled.includes(call.name) || !TOOL_FNS[call.name]) return `Error: tool '${call.name}' is not available.`;
    try { return String(TOOL_FNS[call.name](call.arguments)); } catch (e) { return "Error: " + e.message; }
  }

  // ------------------------------------------------------------------ model providers (direct from the browser)
  function unreachable(url, provider, err) {
    let hint = "Check the address and that the model server is running.";
    if (provider === "ollama") hint = `Make sure Ollama is running and allows this website: set the environment variable OLLAMA_ORIGINS=${location.origin} (or *) and restart Ollama.`;
    else if (provider === "lmstudio") hint = "Start the LM Studio server (Developer tab) and turn on \"Enable CORS\".";
    else if (!LOCAL_PROVIDERS.includes(provider)) hint = "Check your internet connection and API key. Some providers block requests from web pages; if so, use the downloaded terminal app.";
    return new LLMError(`Cannot reach model provider at ${url}. ${hint} (${err.message})`);
  }

  async function request(url, provider, init) {
    let res;
    try { res = await fetch(url, init); } catch (e) { throw unreachable(url, provider, e); }
    const body = await res.text();
    if (!res.ok) throw new LLMError(`HTTP ${res.status} from model provider: ${body.slice(0, 600)}`);
    try { return JSON.parse(body); } catch { throw new LLMError(`Model provider returned something that is not JSON: ${body.slice(0, 200)}`); }
  }
  const postJson = (url, provider, payload, headers) =>
    request(url, provider, { method: "POST", headers: { "Content-Type": "application/json", ...headers }, body: JSON.stringify(payload) });

  async function chatCompletion(m, messages, apiKey) {
    const provider = m.provider || "ollama";
    const base = text(m.base_url || DEFAULT_BASE_URLS[provider] || "").replace(/\/+$/, "");
    const model = text(m.model).trim();
    const temperature = Number(m.temperature ?? 0.7), topP = Number(m.top_p ?? 1), maxTokens = Number(m.max_tokens || 1024);
    if (!base) throw new LLMError("No base URL / endpoint configured for this provider.");
    if (!model) throw new LLMError("No model name configured.");
    if (KEY_REQUIRED.includes(provider) && !apiKey) throw new LLMError(`An API key is required for provider '${provider}'.`);
    try {
      if (provider === "ollama") {
        const options = { temperature, top_p: topP, num_predict: maxTokens };
        if (m.context_window) options.num_ctx = Number(m.context_window);
        return (await postJson(`${base}/api/chat`, provider, { model, messages, stream: false, options }, {})).message.content;
      }
      if (OPENAI_STYLE.includes(provider) || provider === "azure_openai") {
        const payload = { messages, temperature, top_p: topP, max_tokens: maxTokens };
        let url, headers = {};
        if (provider === "azure_openai") {
          url = `${base}/openai/deployments/${encodeURIComponent(model)}/chat/completions?api-version=${m.api_version || "2024-10-21"}`;
          headers["api-key"] = apiKey;
        } else {
          url = `${base}/chat/completions`;
          payload.model = model;
          if (apiKey) headers.Authorization = "Bearer " + apiKey;
        }
        return (await postJson(url, provider, payload, headers)).choices[0].message.content || "";
      }
      const system = messages.filter((x) => x.role === "system").map((x) => x.content).join("\n\n");
      const convo = messages.filter((x) => x.role !== "system");
      if (provider === "anthropic") {
        const d = await postJson(`${base}/v1/messages`, provider, { model, system, messages: convo, max_tokens: maxTokens, temperature },
          { "x-api-key": apiKey, "anthropic-version": "2023-06-01", "anthropic-dangerous-direct-browser-access": "true" });
        return (d.content || []).map((b) => b.text || "").join("");
      }
      if (provider === "gemini") {
        const payload = {
          contents: convo.map((x) => ({ role: x.role === "assistant" ? "model" : "user", parts: [{ text: x.content }] })),
          generationConfig: { temperature, topP, maxOutputTokens: maxTokens },
        };
        if (system) payload.systemInstruction = { parts: [{ text: system }] };
        const d = await postJson(`${base}/v1beta/models/${encodeURIComponent(model)}:generateContent`, provider, payload, { "x-goog-api-key": apiKey });
        return (d.candidates[0].content.parts || []).map((p) => p.text || "").join("");
      }
    } catch (e) {
      if (e instanceof LLMError) throw e;
      throw new LLMError(`Unexpected response format from provider '${provider}': ${e.message}`);
    }
    throw new LLMError(`Unknown provider '${provider}'.`);
  }

  async function runTurn(cfg, history, userText, apiKey) {
    const tools = enabledTools(cfg, PLAYGROUND_TOOLS);
    const memory = cfg.memory || {};
    const trimmed = memory.enabled === false ? [] : history.slice(-Math.max(1, Number(memory.max_turns || 10)) * 2);
    const messages = baseMessages(cfg, tools).concat(trimmed, [{ role: "user", content: userText }]);
    const events = [];
    let reply = "";
    for (let round = 0; round <= MAX_TOOL_ROUNDS; round++) {
      reply = await chatCompletion(cfg.model || {}, messages, apiKey);
      const call = tools.length ? parseToolCall(reply) : null;
      if (!call || events.length >= MAX_TOOL_ROUNDS) break;
      const result = runTool(call, tools);
      events.push({ tool: call.name, arguments: call.arguments, result: result.slice(0, 2000) });
      messages.push({ role: "assistant", content: reply }, { role: "user", content: `<tool_result name="${call.name}">\n${result}\n</tool_result>` });
    }
    return { reply: reply.trim(), tool_events: events };
  }

  async function listModels(provider, baseUrl, apiKey) {
    const base = text(baseUrl || DEFAULT_BASE_URLS[provider] || "").replace(/\/+$/, "");
    if (!base) throw new LLMError("No base URL configured.");
    const headers = {};
    let url;
    if (provider === "ollama") url = `${base}/api/tags`;
    else if (OPENAI_STYLE.includes(provider)) { url = `${base}/models`; if (apiKey) headers.Authorization = "Bearer " + apiKey; }
    else if (provider === "gemini") { url = `${base}/v1beta/models`; headers["x-goog-api-key"] = apiKey || ""; }
    else throw new LLMError("Model discovery is not supported for this provider - type the model name.");
    let data;
    try { data = await request(url, provider, { headers }); } catch (e) { throw new LLMError(`Could not list models from ${base}: ${e.message}`); }
    if (provider === "ollama") return (data.models || []).map((x) => x.name).sort();
    if (provider === "gemini") {
      return (data.models || []).filter((x) => (x.supportedGenerationMethods || []).includes("generateContent"))
        .map((x) => x.name.split("/").slice(1).join("/") || x.name).sort();
    }
    return (data.data || []).map((x) => x.id).sort();
  }

  // ------------------------------------------------------------------ package files
  function modelfile(cfg) {
    const m = cfg.model;
    const base = m.provider === "ollama" ? m.model : "llama3.2";
    const quote = (s) => s.split('"""').join('" " "');
    const lines = [
      `# Ollama Modelfile for '${cfg.name}' - generated by AgentForge`,
      `# Create:  ollama create ${cfg.slug} -f Modelfile`,
      `# Use:     ollama run ${cfg.slug}`,
    ];
    if (m.provider !== "ollama") lines.push(`# Note: this agent was designed for ${m.provider} / ${m.model}; llama3.2 is used as a local base model.`);
    const pyFloat = (n) => (Number.isInteger(n) ? n.toFixed(1) : String(n));
    lines.push(`FROM ${base}`, `PARAMETER temperature ${pyFloat(m.temperature)}`, `PARAMETER top_p ${pyFloat(m.top_p)}`,
      `PARAMETER num_ctx ${m.context_window}`, `PARAMETER num_predict ${m.max_tokens}`,
      `SYSTEM """${quote(buildSystemPrompt(cfg))}"""`);
    for (const ex of cfg.examples) {
      lines.push(`MESSAGE user """${quote(ex.user)}"""`, `MESSAGE assistant """${quote(ex.assistant)}"""`);
    }
    return lines.join("\n") + "\n";
  }

  function copilotAgent(cfg) {
    const yamlStr = (s) => "'" + s.replace(/'/g, "''").replace(/\n/g, " ") + "'";
    const front = ["---", `name: ${yamlStr(cfg.name)}`, `description: ${yamlStr(cfg.description || cfg.name)}`];
    if (cfg.tools.copilot.length) front.push("tools: [" + cfg.tools.copilot.map(yamlStr).join(", ") + "]");
    front.push("---");
    let body = buildSystemPrompt(cfg);
    if (cfg.examples.length) body += "\n\n## Examples\n" + cfg.examples.map((e) => `User: ${e.user}\nAssistant: ${e.assistant}`).join("\n\n");
    return front.join("\n") + "\n\n" + body + "\n";
  }

  function chatHtml(cfg, template) {
    const tools = cfg.tools.builtin.filter((t) => BROWSER_TOOLS.includes(t));
    const embedded = {
      name: cfg.name, slug: cfg.slug, description: cfg.description, avatar: cfg.avatar, theme_color: cfg.theme_color,
      greeting: cfg.greeting, starters: cfg.starters, model: cfg.model, memory: cfg.memory, tools,
      base_messages: baseMessages(cfg, tools),
    };
    const data = JSON.stringify(embedded).replace(/<\//g, "<\\/").replace(/\u2028/g, "\\u2028").replace(/\u2029/g, "\\u2029");
    const title = cfg.name.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
    return template.split("/*__AGENT_CONFIG__*/null").join(data).split("__AGENT_TITLE__").join(title);
  }

  const PROVIDER_SETUP = {
    ollama: "1. Install Ollama (free) from https://ollama.com\n2. Download the model: `ollama pull {model}`\n3. Ollama runs in the background at http://localhost:11434",
    lmstudio: "1. Install LM Studio (free) from https://lmstudio.ai\n2. Download a model and load it, then start the local server (Developer tab).",
    openai: "1. Create an API key at https://platform.openai.com/api-keys\n2. Set the environment variable `{env}` (or paste the key when asked).",
    azure_openai: "1. Use your Azure OpenAI resource endpoint and deployment name `{model}`.\n2. Set the environment variable `{env}` to your Azure OpenAI key.",
    anthropic: "1. Create an API key at https://console.anthropic.com\n2. Set the environment variable `{env}`.",
    gemini: "1. Get a free API key at https://aistudio.google.com/apikey\n2. Set the environment variable `{env}`.",
    groq: "1. Get a free API key at https://console.groq.com/keys\n2. Set the environment variable `{env}`.",
    openrouter: "1. Get an API key at https://openrouter.ai/keys (free models are available)\n2. Set the environment variable `{env}`.",
    openai_compatible: "1. Make sure your OpenAI-compatible server is running at the configured base URL.\n2. If it needs a key, set the environment variable `{env}`.",
  };

  const pad = (n) => String(n).padStart(2, "0");
  const today = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
  function isoLocal(d) {
    const off = -d.getTimezoneOffset();
    const sign = off >= 0 ? "+" : "-";
    return `${today(d)}T${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}${sign}${pad(Math.floor(Math.abs(off) / 60))}:${pad(Math.abs(off) % 60)}`;
  }

  // ---- Docker export (mirrors exporter.py)
  const LOCAL_HOST_RE = /^(https?:\/\/)(localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\])(?=[:/]|$)/i;
  const ENV_NAME_RE = /^[A-Za-z_][A-Za-z0-9_]*$/;

  function dockerBaseUrl(cfg) {
    const m = cfg.model;
    const base = m.base_url || DEFAULT_BASE_URLS[m.provider] || "";
    const docker = base.replace(LOCAL_HOST_RE, "$1host.docker.internal");
    return docker !== base ? docker : null;
  }

  function dockerKeyEnv(cfg) {
    const m = cfg.model;
    if (m.provider === "ollama" || m.provider === "lmstudio") return null;
    return ENV_NAME_RE.test(m.api_key_env) ? m.api_key_env : "AGENT_API_KEY";
  }

  const yamlStr = (value) => JSON.stringify(value).split("$").join("$$");

  function dockerfile(cfg) {
    return `# ${cfg.slug} - AI agent container built with AgentForge\n`
      + "# Build and run:  docker compose up --build   (then open http://localhost:8080)\n"
      + "FROM python:3.12-slim\n"
      + "WORKDIR /app\n"
      + "ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1\n"
      + "COPY agent.json agent.py ./\n"
      + "COPY workspace/ ./workspace/\n"
      + "RUN useradd --create-home --uid 10001 agent && chown -R agent:agent /app\n"
      + "USER agent\n"
      + "EXPOSE 8080\n"
      + "HEALTHCHECK --interval=30s --timeout=5s --start-period=5s "
      + 'CMD ["python", "-c", "import urllib.request; urllib.request.urlopen(\'http://127.0.0.1:8080/api/health\', timeout=4)"]\n'
      + 'CMD ["python", "agent.py", "--serve", "--host", "0.0.0.0", "--port", "8080"]\n';
  }

  function dockerCompose(cfg) {
    const base = dockerBaseUrl(cfg), keyEnv = dockerKeyEnv(cfg);
    const env = [];
    if (base) {
      env.push("      # The container reaches the model server on your computer through host.docker.internal\n"
        + `      AGENT_BASE_URL: ${yamlStr(base)}\n`);
    }
    if (keyEnv) {
      env.push("      # Read from your shell or a .env file next to this file - never stored in the image\n"
        + `      ${keyEnv}: \${${keyEnv}:-}\n`);
    }
    env.push("      # Host names allowed to open the agent - add your server name to use it from other machines\n"
      + '      AGENT_ALLOWED_HOSTS: "localhost,127.0.0.1"\n');
    let ollama = "";
    if (cfg.model.provider === "ollama") {
      ollama = "\n# Prefer running Ollama in Docker too? Uncomment the lines below, set AGENT_BASE_URL to\n"
        + '# "http://ollama:11434" and pull your model with:  docker compose exec ollama ollama pull <model>\n'
        + "#  ollama:\n#    image: ollama/ollama\n#    volumes:\n#      - ollama:/root/.ollama\n#volumes:\n#  ollama:\n";
    }
    return `# ${cfg.slug} - run with:  docker compose up --build\n`
      + "# Then open http://localhost:8080 in your browser. Stop with:  docker compose down\n"
      + "services:\n"
      + "  agent:\n"
      + "    build: .\n"
      + `    image: ${cfg.slug}:latest\n`
      + "    ports:\n"
      + '      - "127.0.0.1:8080:8080"   # use "8080:8080" to allow other machines\n'
      + "    environment:\n"
      + env.join("")
      + "    extra_hosts:\n"
      + '      - "host.docker.internal:host-gateway"\n'
      + "    volumes:\n"
      + "      - ./workspace:/app/workspace\n"
      + "    restart: unless-stopped\n"
      + ollama;
  }

  const DOCKERIGNORE = ".env\ntranscripts/\n__pycache__/\n*.pyc\n";

  function dockerReadme(cfg) {
    const base = dockerBaseUrl(cfg), keyEnv = dockerKeyEnv(cfg);
    const lines = [
      "### Option E - Docker container (web chat + API)\nRequires Docker Desktop or Docker Engine with Compose.\n"
        + "```\ndocker compose up --build\n```\n"
        + "Then open http://localhost:8080 to chat in your browser. Stop it with `docker compose down`.",
    ];
    if (base) {
      lines.push("- The container talks to the model server on your computer via `host.docker.internal` "
        + "(see `AGENT_BASE_URL` in `docker-compose.yml`). On Linux, make sure that server listens on all "
        + "interfaces (for Ollama: `OLLAMA_HOST=0.0.0.0`).");
    }
    if (keyEnv) {
      lines.push(`- Set \`${keyEnv}\` in your shell or in a \`.env\` file next to \`docker-compose.yml\` before starting. `
        + "The key is passed in at run time and never stored in the image.");
    }
    lines.push("- Files for the file tools go in `workspace/` (shared with the container). On Linux, run "
      + "`chmod a+w workspace` if the agent cannot save notes.");
    lines.push('- API: `POST /api/chat` with `{"message": "...", "history": []}` returns `{"reply": "..."}`.');
    return lines.join("\n");
  }

  function readme(cfg, now) {
    const m = cfg.model, ex = cfg.exports;
    const env = m.api_key_env || "API_KEY";
    const setup = (PROVIDER_SETUP[m.provider] || "").split("{model}").join(m.model).split("{env}").join(env);
    const sections = [
      `# ${cfg.avatar} ${cfg.name}`.trim(),
      cfg.description || "",
      `Created with **AgentForge** on ${today(now)}. Model: \`${m.provider}\` / \`${m.model}\`.`,
      "## 1. Set up the model\n" + setup,
    ];
    const how = ["## 2. Use your agent"];
    if (ex.python) {
      how.push("### Option A - Terminal chat (Python 3.8+, no packages needed)\n"
        + "- Windows: double-click `run.bat`\n- macOS / Linux: `sh run.sh`\n"
        + "- One-off question: `python agent.py --once \"your question\"`\n"
        + "- Files used by file tools live in the `workspace/` folder. Chats can be saved with `/save`.");
    }
    if (ex.html) {
      how.push("### Option B - Browser chat\nOpen `chat.html` in your browser. Use **Settings** to change the model "
        + "or paste an API key (kept only in your browser).\n"
        + "If Ollama refuses the connection, set the environment variable `OLLAMA_ORIGINS=*` and restart Ollama.");
    }
    if (ex.ollama) {
      how.push(`### Option C - Your own Ollama model\n\`\`\`\nollama create ${cfg.slug} -f Modelfile\nollama run ${cfg.slug}\n\`\`\`\n`
        + "The agent then appears in any Ollama app (Open WebUI, Msty, etc.) as a normal model.");
    }
    if (ex.copilot) {
      how.push(`### Option D - GitHub Copilot custom agent\nCopy \`${cfg.slug}.agent.md\` into your repository's `
        + "`.github/agents/` folder. It will appear in the Copilot Chat agent picker in VS Code / Visual Studio.");
    }
    if (ex.docker) how.push(dockerReadme(cfg));
    sections.push(how.join("\n\n"));
    sections.push("## Files\n| File | Purpose |\n|---|---|\n| `agent.json` | Full agent definition (edit or re-import into AgentForge) |\n"
      + (ex.python ? "| `agent.py`, `run.bat`, `run.sh` | Terminal chat runtime |\n" : "")
      + (ex.html ? "| `chat.html` | Standalone browser chat |\n" : "")
      + (ex.ollama ? "| `Modelfile` | Ollama custom model |\n" : "")
      + (ex.copilot ? `| \`${cfg.slug}.agent.md\` | GitHub Copilot custom agent |\n` : "")
      + (ex.docker && !ex.python ? "| `agent.py` | Agent runtime (used by the container) |\n" : "")
      + (ex.docker ? "| `Dockerfile`, `docker-compose.yml`, `.dockerignore` | Docker container (web chat + API on port 8080) |\n" : ""));
    sections.push("## Privacy\nNo API keys are stored in this package. Your conversations go only to the model provider you configured.");
    return sections.filter(Boolean).join("\n\n") + "\n";
  }

  const RUN_BAT = "@echo off\r\ncd /d \"%~dp0\"\r\n"
    + "where python >nul 2>nul || (echo Python 3.8+ is required: https://www.python.org/downloads/ & pause & exit /b 1)\r\n"
    + "python agent.py %*\r\npause\r\n";
  const RUN_SH = '#!/usr/bin/env sh\ncd "$(dirname "$0")"\nif command -v python3 >/dev/null 2>&1; then exec python3 agent.py "$@"; else exec python agent.py "$@"; fi\n';

  const templateCache = {};
  async function runtimeFile(name) {
    if (!templateCache[name]) {
      templateCache[name] = fetch(RUNTIME_DIR + name, { cache: "no-cache" }).then((r) => {
        if (!r.ok) throw new Error(`could not load ${name} (HTTP ${r.status})`);
        return r.text();
      }).then((t) => t.replace(/\r\n?/g, "\n")); // same newline handling as Python's read_text()
      templateCache[name].catch(() => delete templateCache[name]);
    }
    return templateCache[name];
  }

  async function buildFiles(raw) {
    const cfg = normalizeConfig(raw);
    const now = new Date();
    cfg.created_with = "AgentForge";
    cfg.exported_at = isoLocal(now);
    const ex = cfg.exports;
    const files = { "agent.json": JSON.stringify(cfg, null, 2) + "\n", "README.md": readme(cfg, now) };
    if (ex.python || ex.docker) {
      files["agent.py"] = await runtimeFile("agent.py");
      files["workspace/README.txt"] = "Put files here that your agent's file tools (list_files / read_file) may access.\n";
    }
    if (ex.python) {
      files["run.bat"] = RUN_BAT;
      files["run.sh"] = RUN_SH;
    }
    if (ex.html) files["chat.html"] = chatHtml(cfg, await runtimeFile("chat.html"));
    if (ex.ollama) files["Modelfile"] = modelfile(cfg);
    if (ex.copilot) files[`${cfg.slug}.agent.md`] = copilotAgent(cfg);
    if (ex.docker) {
      files["Dockerfile"] = dockerfile(cfg);
      files["docker-compose.yml"] = dockerCompose(cfg);
      files[".dockerignore"] = DOCKERIGNORE;
    }
    return { cfg, files };
  }

  // ------------------------------------------------------------------ zip (stored, no compression)
  const CRC_TABLE = (() => {
    const t = new Uint32Array(256);
    for (let n = 0; n < 256; n++) { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xEDB88320 ^ (c >>> 1) : c >>> 1; t[n] = c >>> 0; }
    return t;
  })();
  function crc32(bytes) {
    let c = 0xFFFFFFFF;
    for (let i = 0; i < bytes.length; i++) c = CRC_TABLE[(c ^ bytes[i]) & 0xFF] ^ (c >>> 8);
    return (c ^ 0xFFFFFFFF) >>> 0;
  }

  function makeZip(entries, date = new Date()) {
    const enc = new TextEncoder();
    const dosTime = (date.getHours() << 11) | (date.getMinutes() << 5) | Math.floor(date.getSeconds() / 2);
    const dosDate = ((Math.max(1980, date.getFullYear()) - 1980) << 9) | ((date.getMonth() + 1) << 5) | date.getDate();
    const chunks = [], central = [];
    let offset = 0;
    for (const { name, data, mode } of entries) {
      const nameBytes = enc.encode(name);
      const crc = crc32(data);
      const local = new DataView(new ArrayBuffer(30));
      local.setUint32(0, 0x04034b50, true); local.setUint16(4, 20, true); local.setUint16(6, 0x0800, true);
      local.setUint16(8, 0, true); local.setUint16(10, dosTime, true); local.setUint16(12, dosDate, true);
      local.setUint32(14, crc, true); local.setUint32(18, data.length, true); local.setUint32(22, data.length, true);
      local.setUint16(26, nameBytes.length, true); local.setUint16(28, 0, true);
      chunks.push(new Uint8Array(local.buffer), nameBytes, data);
      const cen = new DataView(new ArrayBuffer(46));
      cen.setUint32(0, 0x02014b50, true); cen.setUint16(4, (3 << 8) | 20, true); cen.setUint16(6, 20, true);
      cen.setUint16(8, 0x0800, true); cen.setUint16(10, 0, true); cen.setUint16(12, dosTime, true); cen.setUint16(14, dosDate, true);
      cen.setUint32(16, crc, true); cen.setUint32(20, data.length, true); cen.setUint32(24, data.length, true);
      cen.setUint16(28, nameBytes.length, true); cen.setUint32(38, ((0o100000 | mode) << 16) >>> 0, true); cen.setUint32(42, offset, true);
      central.push(new Uint8Array(cen.buffer), nameBytes);
      offset += 30 + nameBytes.length + data.length;
    }
    const centralSize = central.reduce((n, c) => n + c.length, 0);
    const end = new DataView(new ArrayBuffer(22));
    end.setUint32(0, 0x06054b50, true); end.setUint16(8, entries.length, true); end.setUint16(10, entries.length, true);
    end.setUint32(12, centralSize, true); end.setUint32(16, offset, true);
    return new Blob([...chunks, ...central, new Uint8Array(end.buffer)], { type: "application/zip" });
  }

  async function buildZip(raw) {
    const { cfg, files } = await buildFiles(raw);
    const enc = new TextEncoder();
    const entries = Object.entries(files).map(([rel, body]) => ({
      name: `${cfg.slug}/${rel}`, data: enc.encode(body), mode: rel.endsWith(".sh") || rel === "agent.py" ? 0o755 : 0o644,
    }));
    return { filename: `${cfg.slug}.zip`, blob: makeZip(entries) };
  }

  // ------------------------------------------------------------------ fetch-like router used by app.js
  const json = (payload, status = 200) => new Response(JSON.stringify(payload), { status, headers: { "Content-Type": "application/json; charset=utf-8" } });

  async function handle(path, body) {
    const data = isObj(body) ? body : {};
    try {
      if (path === "/api/health") return json({ ok: true, version: VERSION, billing: "disabled", mode: "browser" });
      if (path === "/api/meta") {
        return json({
          version: VERSION, mode: "browser", providers: PROVIDERS,
          tools: Object.fromEntries(Object.entries(TOOLS).map(([n, t]) => [n, t.description])),
          browser_tools: BROWSER_TOOLS, playground_tools: PLAYGROUND_TOOLS, copilot_tools: COPILOT_TOOLS,
          defaults: clone(DEFAULT_CONFIG),
        });
      }
      if (path === "/api/prompt") {
        const cfg = normalizeConfig(isObj(data.config) ? data.config : {}, false);
        return json({ prompt: baseMessages(cfg, enabledTools(cfg))[0].content });
      }
      if (path === "/api/validate") { normalizeConfig(data.config || {}); return json({ ok: true }); }
      if (path === "/api/export") {
        const { filename, blob } = await buildZip(data.config || {});
        return new Response(blob, { status: 200, headers: { "Content-Type": "application/zip", "Content-Disposition": `attachment; filename="${filename}"` } });
      }
      if (path === "/api/chat") {
        const cfg = normalizeConfig(data.config || {});
        const message = text(data.message).trim();
        if (!message) return json({ error: "Message is empty." }, 400);
        const history = (Array.isArray(data.history) ? data.history : [])
          .filter((m) => isObj(m) && ["user", "assistant"].includes(m.role) && m.content)
          .map((m) => ({ role: m.role, content: String(m.content) }));
        return json(await runTurn(cfg, history, message, data.api_key || null));
      }
      if (path === "/api/models") {
        return json({ models: await listModels(text(data.provider || "ollama"), text(data.base_url), data.api_key) });
      }
    } catch (e) {
      if (e instanceof ConfigError) return json({ error: e.message }, 400);
      if (e instanceof LLMError) return json({ error: e.message }, 502);
      return json({ error: "Unexpected error: " + e.message }, 500);
    }
    return json({ error: "Not found" }, 404);
  }

  window.AgentForgeLocal = {
    handle, normalizeConfig, buildSystemPrompt, baseMessages, buildFiles, makeZip, crc32, calc, slugify,
    isLocalProvider: (p) => LOCAL_PROVIDERS.includes(p),
  };
})();
