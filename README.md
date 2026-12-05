# It's All Dev Tools

🌐 **Live site: [https://www.itsalldevtools.com](https://www.itsalldevtools.com)**

50+ free developer tools and electrical engineering calculators that run **100% in your browser**. Nothing you type is uploaded, there's no sign-up, and the tools work offline once a page has loaded.

Built with **Blazor WebAssembly (.NET 8)** and prerendered to static HTML for fast loads and SEO.

## 🤖 AI Agent Builder

[AI Agent Builder](https://www.itsalldevtools.com/ai-agent-builder) lets you build a custom AI agent without writing code. You pick one of 21 templates, a persona, model, tools and knowledge, test it in a playground, and download a ready-to-run package (terminal app, browser chat, Ollama Modelfile, GitHub Copilot agent or Docker container). It's free, with no billing.

- Source: [`AgentForge/`](AgentForge/README.md), a standalone app that also runs locally with `python server.py`.
- On the website it runs entirely in the browser (`AgentForge/web/js/local-api.js`). The project file publishes it to `/agent-builder-app/`, and [`Pages/AiAgentBuilder.razor`](Pages/AiAgentBuilder.razor) embeds it.

### Agent-only mode

Right now the site only shows the AI Agent Builder, and it fills the whole browser window; its ⛶ button switches to true full screen. Every other page redirects to `/ai-agent-builder` and is marked `noindex`; shared `/q/*` links keep working. To bring the other tools back, set `AgentBuilderOnly` to `false` in [`SiteFeatures.cs`](SiteFeatures.cs) and redeploy.

## Tools

### Format & validate
- [JSON Formatter & Validator](https://www.itsalldevtools.com/json-formatter)
- [JSON to C# Classes](https://www.itsalldevtools.com/json-to-csharp)
- [JSON ↔ YAML ↔ XML ↔ CSV Converter](https://www.itsalldevtools.com/format-converter)
- [XML Formatter](https://www.itsalldevtools.com/xml-formatter)
- [YAML Validator](https://www.itsalldevtools.com/yaml-validator)
- [SQL Formatter](https://www.itsalldevtools.com/sql-formatter)
- [Regex Tester (.NET)](https://www.itsalldevtools.com/regex-tester)
- [Cron Expression Explainer](https://www.itsalldevtools.com/cron-explainer)
- [Diff Checker](https://www.itsalldevtools.com/diff-checker)
- [Markdown Preview](https://www.itsalldevtools.com/markdown-preview)
- [JSONPath Tester](https://www.itsalldevtools.com/json-path)

### Encode & decode
- [Base64 Encode / Decode](https://www.itsalldevtools.com/base64)
- [URL Encode / Decode](https://www.itsalldevtools.com/url-encoder)
- [HTML Entities](https://www.itsalldevtools.com/html-entities)
- [String Escape / Unescape](https://www.itsalldevtools.com/string-escape)
- [JWT Decoder](https://www.itsalldevtools.com/jwt-decoder)
- [JWT Generator](https://www.itsalldevtools.com/jwt-generator)
- [HMAC Generator](https://www.itsalldevtools.com/hmac-generator)
- [Image to Base64](https://www.itsalldevtools.com/image-to-base64)
- [X.509 Certificate Decoder](https://www.itsalldevtools.com/certificate-decoder)

### Generate
- [Hash Generator (SHA-1/256/384/512)](https://www.itsalldevtools.com/hash-generator)
- [GUID / UUID Generator](https://www.itsalldevtools.com/guid-generator)
- [Password Generator](https://www.itsalldevtools.com/password-generator)
- [QR Code Generator](https://www.itsalldevtools.com/qr-code)
- [Dynamic QR Code](https://www.itsalldevtools.com/dynamic-qr-code)
- [Lorem Ipsum Generator](https://www.itsalldevtools.com/lorem-ipsum)
- [Fake Data Generator](https://www.itsalldevtools.com/fake-data)
- [Cron Expression Builder](https://www.itsalldevtools.com/cron-builder)
- [.gitignore Generator](https://www.itsalldevtools.com/gitignore-generator)
- [Invoice / Quote Generator](https://www.itsalldevtools.com/invoice-generator)

### Convert
- [Unix Timestamp Converter](https://www.itsalldevtools.com/timestamp-converter)
- [Number Base Converter](https://www.itsalldevtools.com/number-base)
- [Color Converter & Contrast Checker](https://www.itsalldevtools.com/color-converter)
- [Case Converter](https://www.itsalldevtools.com/case-converter)
- [Time Zone Converter](https://www.itsalldevtools.com/time-zone-converter)
- [Byte Size Converter](https://www.itsalldevtools.com/byte-size)
- [Chmod Calculator](https://www.itsalldevtools.com/chmod-calculator)
- [HTML to PDF](https://www.itsalldevtools.com/html-to-pdf)

### Inspect
- [Word & Character Counter](https://www.itsalldevtools.com/text-statistics)
- [HTTP Status Codes](https://www.itsalldevtools.com/http-status-codes)
- [User-Agent Parser](https://www.itsalldevtools.com/user-agent-parser)
- [CSS Gradient & Shadow Generator](https://www.itsalldevtools.com/css-generator)
- [Uptime & SSL Monitor](https://www.itsalldevtools.com/uptime-monitor)

### Electrical engineering
- [Cable Size & Voltage Drop Calculator (IEC / NEC)](https://www.itsalldevtools.com/cable-size-calculator)
- [Ohm's Law & Power Calculator](https://www.itsalldevtools.com/ohms-law-calculator)
- [Power Factor Correction Calculator](https://www.itsalldevtools.com/power-factor-correction)
- [kW, kVA & Amps Converter](https://www.itsalldevtools.com/power-converter)
- [Resistor Color Code Calculator](https://www.itsalldevtools.com/resistor-color-code)
- [Transformer Fault Current Calculator](https://www.itsalldevtools.com/transformer-calculator)
- [LED Resistor Calculator](https://www.itsalldevtools.com/led-resistor-calculator)

## Run locally

```bash
dotnet run
```

Then open http://localhost:5050/ai-agent-builder. On Windows, double-click **`start.cmd`** (or press F5 in Visual Studio) to start the site and open that page automatically. The build copies `AgentForge/web` into `wwwroot/agent-builder-app/` (git-ignored), so edit the files under `AgentForge/`, not the copy.
Run the AI Agent Builder on its own (Python 3.8+, no packages needed):

```bash
cd AgentForge
python server.py
```

## Feedback

Found a bug or want a new tool? [Open an issue](https://github.com/shivakamesh/DevToolsHub/issues) or use the [contact page](https://www.itsalldevtools.com/contact).
