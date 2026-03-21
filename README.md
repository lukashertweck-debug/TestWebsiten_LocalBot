# LocalBot – Chatbot Creator

Turn any website into an AI chatbot. Enter a URL, LocalBot scrapes the content, and you can chat with it instantly.

## Start

```bash
cd LocalBot
python3 localbot_tool.py
# → http://localhost:5000
```

Dependencies install automatically on first run.

## How It Works

1. Enter any website URL
2. LocalBot scrapes the site + subpages (Impressum, Kontakt, Preise, etc.)
3. Chat with the bot — it answers based on real website content only

Uses NVIDIA API (Llama 3.1 70B) for chat responses. No hallucination — the bot only knows what's on the website.

## Requirements

- Python 3.9+
- NVIDIA API key (free at [build.nvidia.com](https://build.nvidia.com))

---

Built by [Lukas Hertweck](https://github.com/lukashertweck-debug)
