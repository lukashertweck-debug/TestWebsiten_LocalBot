#!/usr/bin/env python3
"""
LocalBot Tool v4.0 – Website analysieren → Chatbot erstellen
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Starten:  python3 localbot_tool.py
Browser:  http://localhost:5001
"""
import re, json, sys, os, urllib.parse

# ── Auto-Install ──────────────────────────────────────────────────────────────
def _pip(*pkgs):
    os.system(f"{sys.executable} -m pip install {' '.join(pkgs)} --break-system-packages -q")

try:
    from flask import Flask, request, jsonify
except ImportError:
    _pip("flask"); from flask import Flask, request, jsonify

try:
    from bs4 import BeautifulSoup
except ImportError:
    _pip("beautifulsoup4", "lxml"); from bs4 import BeautifulSoup

try:
    from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout
    PW_AVAILABLE = True
except ImportError:
    PW_AVAILABLE = False

try:
    import anthropic
    CLAUDE_AVAILABLE = True
except ImportError:
    CLAUDE_AVAILABLE = False

import requests as req_lib

app = Flask(__name__)
app.config["JSON_AS_ASCII"] = False

# ── Scraping ──────────────────────────────────────────────────────────────────
_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
       "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36")

def _html_to_text(html: str) -> str:
    """Strip HTML noise and return visible text."""
    soup = BeautifulSoup(html, "lxml")
    for tag in soup.find_all(["script", "style", "noscript", "svg", "iframe"]):
        tag.decompose()
    return re.sub(r'\s+', ' ', soup.get_text(" ", strip=True)).strip()

def _fetch(url: str) -> str:
    """Fetch URL with Playwright (JS-rendered) or requests fallback."""
    if PW_AVAILABLE:
        try:
            # Fresh browser per request – no shared state, no locks
            with sync_playwright() as pw:
                browser = pw.chromium.launch(
                    headless=True,
                    args=["--no-sandbox", "--disable-dev-shm-usage",
                          "--disable-gpu", "--disable-setuid-sandbox"]
                )
                try:
                    page = browser.new_page(
                        user_agent=_UA,
                        locale="de-DE",
                        viewport={"width": 1280, "height": 900},
                    )
                    page.goto(url, wait_until="domcontentloaded", timeout=20_000)
                    try:
                        page.wait_for_load_state("networkidle", timeout=5000)
                    except PWTimeout:
                        pass
                    return page.content()
                finally:
                    browser.close()
        except Exception:
            pass  # fall through to requests
    # HTTP fallback
    r = req_lib.get(url, headers={"User-Agent": _UA}, timeout=15, verify=False)
    r.encoding = r.apparent_encoding or "utf-8"
    return r.text

def _find_subpage(html: str, base: str, keywords: list):
    """Find first link in HTML matching any keyword."""
    soup = BeautifulSoup(html, "lxml")
    for a in soup.find_all("a", href=True):
        href = a["href"].lower().strip()
        text = a.get_text().lower().strip()
        if any(kw in href or kw in text for kw in keywords):
            full = urllib.parse.urljoin(base, a["href"])
            # Exclude same-page anchors and the base URL itself
            if full.startswith("http") and full.split("#")[0].rstrip("/") != base.rstrip("/"):
                return full
    return None

def scrape(url: str):
    """
    Scrape homepage + Impressum + Kontakt.
    Returns (text_blocks: dict, canonical_url: str, pages_loaded: list).
    """
    if not re.match(r'^https?://', url, re.I):
        url = "https://" + url

    home_html = _fetch(url)
    texts      = {"Startseite": _html_to_text(home_html)}
    pages      = ["Startseite"]

    for label, kws in [
        ("Impressum", ["impressum", "imprint", "legal"]),
        ("Kontakt",   ["kontakt", "contact", "anfahrt"]),
    ]:
        sub = _find_subpage(home_html, url, kws)
        if sub:
            try:
                texts[label] = _html_to_text(_fetch(sub))
                pages.append(label)
            except Exception:
                pass  # subpage failures are non-fatal

    return texts, url, pages

# ── Claude: Extraktion ────────────────────────────────────────────────────────
# NOTE: uses .replace() not .format() to avoid conflicts with JSON braces in template
_EXTRACT_TMPL = """\
Extrahiere Geschäftsdaten aus folgendem Website-Text.
Antworte NUR mit einem validen JSON-Objekt – kein erklärender Text, keine Markdown-Blöcke.
Nutze null für fehlende Felder. Services: max. 6 konkrete Angebote (keine Navigationslinks wie Home, Impressum, Kontakt, Datenschutz).

{"name":"Offizieller Firmenname","phone":"Telefonnummer","email":"E-Mail-Adresse","address":"Vollständige Adresse mit PLZ und Ort","hours":"Öffnungszeiten","services":["Leistung 1","Leistung 2"],"description":"1-2 Sätze Geschäftsbeschreibung"}

Website-URL: PLACEHOLDER_URL
PLACEHOLDER_TEXT"""

def _parse_json(raw: str) -> dict:
    """Robustly parse JSON from Claude's response."""
    raw = raw.strip()
    # Strip markdown code fences if present
    if "```" in raw:
        for part in raw.split("```"):
            part = part.strip().lstrip("json").strip()
            if part.startswith("{"):
                raw = part
                break
    try:
        return json.loads(raw)
    except Exception:
        pass
    # Regex fallback
    m = re.search(r'\{[\s\S]*\}', raw)
    if m:
        return json.loads(m.group())
    raise ValueError(f"Kein gültiges JSON in Antwort: {raw[:150]}")

def extract(texts: dict, url: str) -> dict:
    """Single Claude Haiku call to extract all business data."""
    if not CLAUDE_AVAILABLE:
        raise RuntimeError("anthropic nicht installiert – bitte: pip install anthropic")
    key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not key:
        raise RuntimeError(
            "ANTHROPIC_API_KEY nicht gesetzt.\n"
            "Bitte setzen: export ANTHROPIC_API_KEY='sk-ant-...'"
        )

    # Combine all scraped pages (capped per page to control token usage)
    combined = ""
    for page, text in texts.items():
        combined += f"\n=== {page.upper()} ===\n{text[:2500]}\n"

    prompt = (_EXTRACT_TMPL
              .replace("PLACEHOLDER_URL", url)
              .replace("PLACEHOLDER_TEXT", combined))

    client = anthropic.Anthropic(api_key=key)
    r = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=700,
        system="Du bist ein Datenextraktions-Assistent. Antworte ausschließlich mit validem JSON.",
        messages=[{"role": "user", "content": prompt}],
    )

    data = _parse_json(r.content[0].text)
    data.setdefault("url", url)
    if not isinstance(data.get("services"), list):
        data["services"] = []
    data["services"] = [s for s in data["services"] if s and len(str(s)) > 2]
    return data

# ── System-Prompt Generator ───────────────────────────────────────────────────
def build_prompt(info: dict) -> str:
    name        = (info.get("name")        or "").strip() or "das Unternehmen"
    phone       = (info.get("phone")       or "").strip() or "[Telefon ergänzen]"
    email       = (info.get("email")       or "").strip() or "[E-Mail ergänzen]"
    address     = (info.get("address")     or "").strip() or "[Adresse ergänzen]"
    hours       = (info.get("hours")       or "").strip() or "[Öffnungszeiten ergänzen]"
    description = (info.get("description") or "").strip()
    services    = [s for s in (info.get("services") or []) if s]

    # services may come as a newline-string from the UI textarea
    if isinstance(info.get("services"), str):
        services = [s.strip() for s in info["services"].split("\n") if s.strip()]

    svc   = "\n".join(f"- {s}" for s in services) if services else "- [Leistungen ergänzen]"
    desc  = f"\n{description}\n" if description else ""

    return f"""Du bist der digitale Assistent von {name}.{desc}
KONTAKTDATEN:
- Adresse:        {address}
- Telefon:        {phone}
- E-Mail:         {email}
- Öffnungszeiten: {hours}

LEISTUNGEN:
{svc}

VERHALTEN:
- Antworte in der Sprache des Kunden (Deutsch/Englisch – automatisch erkennen)
- Kurze, präzise Antworten – maximal 2–3 Sätze
- Erfinde keine Informationen. Bei Unbekanntem: "Das beantwortet unser Team gerne direkt – {phone} oder {email}."
- Buchungen können hier nicht angelegt werden – erkläre den Buchungsweg
- Keine medizinischen, rechtlichen oder finanziellen Ratschläge"""

# ── Flask Routes ──────────────────────────────────────────────────────────────
@app.route("/")
def index():
    return HTML_TEMPLATE

@app.route("/analyze", methods=["POST"])
def analyze_route():
    url = (request.get_json(force=True).get("url") or "").strip()
    if not url:
        return jsonify({"ok": False, "error": "Keine URL angegeben"})
    try:
        import urllib3; urllib3.disable_warnings()
        texts, canon_url, pages = scrape(url)
        info = extract(texts, canon_url)
        return jsonify({
            "ok":     True,
            "info":   info,
            "prompt": build_prompt(info),
            "pages":  pages,
        })
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)})

@app.route("/build-prompt", methods=["POST"])
def build_prompt_route():
    """Regenerate system prompt from (possibly edited) info fields."""
    info = request.get_json(force=True)
    return jsonify({"prompt": build_prompt(info)})

@app.route("/chat", methods=["POST"])
def chat_route():
    """Proxy to Claude – powers the live chat test."""
    key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not key:
        return jsonify({"error": "ANTHROPIC_API_KEY nicht gesetzt"}), 401
    d = request.get_json(force=True)
    try:
        client = anthropic.Anthropic(api_key=key)
        r = client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=400,
            system=d.get("system_prompt", ""),
            messages=d.get("messages", []),
        )
        return jsonify({"reply": r.content[0].text})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

# ── HTML ──────────────────────────────────────────────────────────────────────
HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="de">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>LocalBot – Website → Chatbot</title>
<style>
:root {
  --bg:#0D0D0D; --card:#161616; --border:#252525;
  --gold:#C4956A; --gold-l:#d4a97e;
  --text:#F0F0F0; --muted:#777;
  --ok:#4ade80; --err:#f87171;
}
* { margin:0; padding:0; box-sizing:border-box; }
body { background:var(--bg); color:var(--text);
       font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif; line-height:1.6; }

/* Header */
header { display:flex; align-items:center; gap:12px; padding:16px 28px;
         border-bottom:1px solid var(--border); position:sticky; top:0; z-index:100;
         background:rgba(13,13,13,.95); backdrop-filter:blur(12px); }
.logo { width:32px; height:32px; background:var(--gold); border-radius:7px;
        display:grid; place-items:center; font-weight:800; font-size:12px; color:#fff; }
.logo-name { font-weight:700; font-size:17px; }
.logo-name span { color:var(--gold); }
.version { margin-left:auto; color:var(--muted); font-size:12px; }

/* Layout */
main { max-width:1000px; margin:0 auto; padding:44px 24px 80px; }

/* URL Input */
.input-wrap { text-align:center; margin-bottom:32px; }
.input-row  { display:flex; gap:10px; max-width:620px; margin:0 auto 10px; }
#url-input  { flex:1; background:var(--card); border:1.5px solid var(--border);
               border-radius:8px; padding:13px 16px; color:var(--text); font-size:15px;
               font-family:inherit; outline:none; transition:border-color .2s; }
#url-input:focus { border-color:var(--gold); }
#url-input::placeholder { color:var(--muted); }
.hint { color:var(--muted); font-size:13px; }

/* Buttons */
.btn-primary { background:var(--gold); color:#fff; border:none; border-radius:8px;
               padding:13px 22px; font-size:14px; font-weight:600; cursor:pointer;
               font-family:inherit; transition:all .2s; white-space:nowrap; }
.btn-primary:hover { background:var(--gold-l); transform:translateY(-1px); }
.btn-primary:disabled { opacity:.45; cursor:not-allowed; transform:none; }
.btn-ghost   { background:transparent; color:var(--muted); border:1.5px solid var(--border);
               border-radius:8px; padding:9px 16px; font-size:13px; font-weight:500;
               cursor:pointer; font-family:inherit; transition:all .2s; }
.btn-ghost:hover { border-color:var(--gold); color:var(--gold); }
.btn-ghost:disabled { opacity:.45; cursor:not-allowed; }
.btn-copy    { background:transparent; border:1px solid var(--border); color:var(--muted);
               border-radius:6px; padding:4px 12px; font-size:11px; cursor:pointer;
               font-family:inherit; transition:all .15s; }
.btn-copy:hover { border-color:var(--gold); color:var(--gold); }
.btn-copy.done { border-color:var(--ok); color:var(--ok); }

/* Error */
.error-box { background:#1a0808; border:1px solid #3d1515; border-radius:8px;
             padding:14px 18px; color:var(--err); font-size:14px; margin-bottom:20px;
             white-space:pre-wrap; }

/* Loading */
#loading { text-align:center; padding:60px 20px; }
.spinner { width:38px; height:38px; border:3px solid var(--border);
           border-top-color:var(--gold); border-radius:50%;
           animation:spin .8s linear infinite; margin:0 auto 16px; }
@keyframes spin { to { transform:rotate(360deg); } }
#loading p { color:var(--muted); font-size:14px; }

/* Pages strip */
.pages-row { display:flex; gap:8px; margin-bottom:20px; flex-wrap:wrap; }
.page-tag  { padding:4px 12px; border-radius:20px; font-size:12px;
             background:#0a1a0a; border:1px solid #2a4a2a; color:var(--ok); }

/* Results grid */
.results-grid { display:grid; grid-template-columns:1fr 1fr; gap:16px; margin-bottom:16px; }
@media (max-width:720px) { .results-grid { grid-template-columns:1fr; } }

/* Panel */
.panel { background:var(--card); border:1px solid var(--border); border-radius:12px; padding:20px; }
.panel-head { display:flex; align-items:center; justify-content:space-between; margin-bottom:16px; }
.panel-head h2 { font-size:13px; font-weight:700; letter-spacing:.3px; }
.panel-note { font-size:11px; color:var(--muted); }

/* Fields */
.fields { display:flex; flex-direction:column; gap:4px; }
.fields label { font-size:10px; font-weight:700; letter-spacing:.8px;
                text-transform:uppercase; color:var(--muted); margin-top:10px; }
.fields input, .fields textarea {
  background:#0D0D0D; border:1.5px solid var(--border); border-radius:7px;
  padding:9px 12px; color:var(--text); font-size:13px; font-family:inherit;
  outline:none; transition:border-color .2s; width:100%;
}
.fields input:focus, .fields textarea:focus { border-color:var(--gold); }
.fields textarea { resize:vertical; line-height:1.5; }
.regen-btn { margin-top:14px; width:100%; }

/* Prompt area */
.prompt-area { width:100%; background:#0D0D0D; border:1.5px solid var(--border);
               border-radius:8px; padding:13px 15px; color:var(--text);
               font-size:12px; line-height:1.65; resize:vertical; min-height:390px;
               font-family:'Menlo','Monaco','Courier New',monospace;
               outline:none; transition:border-color .2s; }
.prompt-area:focus { border-color:var(--gold); }

/* Chat */
.chat-panel { background:var(--card); border:1px solid var(--border);
              border-radius:12px; padding:20px; margin-bottom:20px; }
.chat-messages { min-height:160px; max-height:320px; overflow-y:auto;
                 display:flex; flex-direction:column; gap:10px;
                 padding:8px 0 12px; margin-bottom:12px; }
.msg      { max-width:82%; padding:10px 14px; border-radius:10px;
            font-size:13px; line-height:1.45; }
.msg.bot  { background:#1e1e1e; color:var(--text); align-self:flex-start; }
.msg.user { background:var(--gold); color:#fff; align-self:flex-end; }
.msg.err  { background:#1a0808; color:var(--err); align-self:flex-start; font-style:italic; }
.typing   { align-self:flex-start; color:var(--muted); font-size:20px;
            padding:4px 14px; letter-spacing:4px; }
.chat-input-row { display:flex; gap:10px; }
#chat-in { flex:1; background:#0D0D0D; border:1.5px solid var(--border);
           border-radius:8px; padding:10px 14px; color:var(--text);
           font-size:14px; font-family:inherit; outline:none; transition:border-color .2s; }
#chat-in:focus { border-color:var(--gold); }
#chat-in::placeholder { color:var(--muted); }

.reset-row { text-align:center; margin-top:8px; }
.btn-reset { background:transparent; border:none; color:var(--muted);
             font-size:13px; cursor:pointer; text-decoration:underline; font-family:inherit; }
.btn-reset:hover { color:var(--text); }
</style>
</head>
<body>
<header>
  <div class="logo">LB</div>
  <div class="logo-name">Local<span>Bot</span></div>
  <div class="version">v4.0 · Claude AI</div>
</header>

<main>
  <div class="input-wrap">
    <div class="input-row">
      <input id="url-input" type="url" placeholder="https://restaurant-beispiel.de"
             onkeydown="if(event.key==='Enter')analyze()">
      <button id="analyze-btn" class="btn-primary" onclick="analyze()">⚡ Analysieren</button>
    </div>
    <p class="hint">Analysiert Startseite, Impressum &amp; Kontaktseite – extrahiert alle Daten mit Claude KI</p>
  </div>

  <div id="error-box" class="error-box" style="display:none"></div>

  <div id="loading" style="display:none">
    <div class="spinner"></div>
    <p id="loading-text">Website wird geladen …</p>
  </div>

  <div id="results" style="display:none">
    <div id="pages-row" class="pages-row"></div>

    <div class="results-grid">
      <!-- Left: Extracted fields -->
      <div class="panel">
        <div class="panel-head">
          <h2>📋 Extrahierte Daten</h2>
          <span class="panel-note">Direkt bearbeitbar</span>
        </div>
        <div class="fields">
          <label>Firmenname</label>
          <input id="f-name" type="text" placeholder="–">
          <label>Branche</label>
          <input id="f-industry" type="text" placeholder="–">
          <label>Telefon</label>
          <input id="f-phone" type="text" placeholder="–">
          <label>E-Mail</label>
          <input id="f-email" type="email" placeholder="–">
          <label>Adresse</label>
          <input id="f-address" type="text" placeholder="–">
          <label>Öffnungszeiten</label>
          <input id="f-hours" type="text" placeholder="–">
          <label>Leistungen <span style="text-transform:none;letter-spacing:0;font-weight:400">(eine pro Zeile)</span></label>
          <textarea id="f-services" rows="4" placeholder="Massage&#10;Sauna&#10;Beauty-Behandlung"></textarea>
          <label>Beschreibung</label>
          <textarea id="f-description" rows="2" placeholder="Kurze Beschreibung des Unternehmens"></textarea>
        </div>
        <button class="btn-ghost regen-btn" onclick="rebuildPrompt(this)">↻ Prompt aktualisieren</button>
      </div>

      <!-- Right: System prompt -->
      <div class="panel">
        <div class="panel-head">
          <h2>🤖 System-Prompt</h2>
          <button id="copy-btn" class="btn-copy" onclick="copyPrompt()">Kopieren</button>
        </div>
        <textarea id="prompt-area" class="prompt-area" placeholder="Wird nach der Analyse generiert …"></textarea>
      </div>
    </div>

    <!-- Chat test -->
    <div class="chat-panel">
      <div class="panel-head">
        <h2>💬 Chatbot testen</h2>
        <span class="panel-note">Nutzt den aktuellen System-Prompt live</span>
      </div>
      <div id="chat-messages" class="chat-messages"></div>
      <div class="chat-input-row">
        <input id="chat-in" type="text" placeholder="Nachricht eingeben …"
               onkeydown="if(event.key==='Enter')sendChat()">
        <button class="btn-primary" onclick="sendChat()">Senden</button>
      </div>
    </div>

    <div class="reset-row">
      <button class="btn-reset" onclick="reset()">↩ Neue Website analysieren</button>
    </div>
  </div>
</main>

<script>
let chatHistory = [];
let busy = false;

// ── Analyze ───────────────────────────────────────────────────────────────────
async function analyze() {
  if (busy) return;
  const url = document.getElementById('url-input').value.trim();
  if (!url) { showErr('Bitte eine URL eingeben.'); return; }

  busy = true;
  hideErr();
  setLoading(true, 'Website wird geladen \u2026');
  const btn = document.getElementById('analyze-btn');
  btn.disabled = true;
  btn.textContent = '\u23F3 Analysiere \u2026';
  document.getElementById('results').style.display = 'none';

  try {
    const res = await fetch('/analyze', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({url})
    });
    const d = await res.json();
    if (!d.ok) throw new Error(d.error || 'Unbekannter Fehler');
    showResults(d);
  } catch(e) {
    showErr(e.message);
  } finally {
    busy = false;
    setLoading(false);
    btn.disabled = false;
    btn.textContent = '\u26A1 Analysieren';
  }
}

// ── Show Results ──────────────────────────────────────────────────────────────
function showResults(d) {
  const info = d.info;

  // Pages loaded badges
  document.getElementById('pages-row').innerHTML =
    (d.pages || []).map(p => `<span class="page-tag">\u2713 ${p}</span>`).join('');

  // Populate editable fields
  setField('f-name',        info.name);
  setField('f-industry',    info.industry);
  setField('f-phone',       info.phone);
  setField('f-email',       info.email);
  setField('f-address',     info.address);
  setField('f-hours',       info.hours);
  setField('f-description', info.description);
  document.getElementById('f-services').value = (info.services || []).join('\n');

  // System prompt
  document.getElementById('prompt-area').value = d.prompt || '';

  // Reset chat and show greeting
  chatHistory = [];
  document.getElementById('chat-messages').innerHTML = '';
  addMsg('bot', 'Willkommen! Ich bin der digitale Assistent'
    + (info.name ? ' von ' + info.name : '') + '. Wie kann ich Ihnen helfen?');

  document.getElementById('results').style.display = 'block';
  document.getElementById('results').scrollIntoView({behavior: 'smooth'});
}

function setField(id, val) {
  document.getElementById(id).value = (val && val !== 'null') ? val : '';
}

// ── Rebuild Prompt ────────────────────────────────────────────────────────────
async function rebuildPrompt(btn) {
  btn.textContent = '\u23F3 Generiere \u2026';
  btn.disabled = true;
  try {
    const res = await fetch('/build-prompt', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(collectFields())
    });
    const d = await res.json();
    document.getElementById('prompt-area').value = d.prompt;
    // Reset chat so it reflects the new prompt
    chatHistory = [];
    document.getElementById('chat-messages').innerHTML = '';
    addMsg('bot', 'Prompt wurde aktualisiert! Stellen Sie gerne eine Frage.');
  } catch(e) {
    showErr('Fehler beim Neuerstellen: ' + e.message);
  } finally {
    btn.textContent = '\u21BB Prompt aktualisieren';
    btn.disabled = false;
  }
}

function collectFields() {
  return {
    name:        document.getElementById('f-name').value.trim(),
    industry:    document.getElementById('f-industry').value.trim(),
    phone:       document.getElementById('f-phone').value.trim(),
    email:       document.getElementById('f-email').value.trim(),
    address:     document.getElementById('f-address').value.trim(),
    hours:       document.getElementById('f-hours').value.trim(),
    services:    document.getElementById('f-services').value,   // newline-separated string
    description: document.getElementById('f-description').value.trim(),
  };
}

// ── Copy Prompt ───────────────────────────────────────────────────────────────
function copyPrompt() {
  navigator.clipboard.writeText(document.getElementById('prompt-area').value).then(() => {
    const btn = document.getElementById('copy-btn');
    btn.textContent = '\u2713 Kopiert'; btn.classList.add('done');
    setTimeout(() => { btn.textContent = 'Kopieren'; btn.classList.remove('done'); }, 2000);
  });
}

// ── Chat ──────────────────────────────────────────────────────────────────────
async function sendChat() {
  const input = document.getElementById('chat-in');
  const text  = input.value.trim();
  if (!text || busy) return;

  input.value = '';
  addMsg('user', text);
  chatHistory.push({role: 'user', content: text});

  const typing = addMsg('typing', '\u2022\u2022\u2022');
  busy = true;

  try {
    const res = await fetch('/chat', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        system_prompt: document.getElementById('prompt-area').value,
        messages: chatHistory
      })
    });
    const d = await res.json();
    typing.remove();
    if (d.error) throw new Error(d.error);
    chatHistory.push({role: 'assistant', content: d.reply});
    addMsg('bot', d.reply);
  } catch(e) {
    typing.remove();
    addMsg('err', '\u26A0 ' + e.message);
  } finally {
    busy = false;
  }
}

function addMsg(role, text) {
  const el  = document.getElementById('chat-messages');
  const div = document.createElement('div');
  div.className   = 'msg ' + role;
  div.textContent = text;
  el.appendChild(div);
  el.scrollTop = el.scrollHeight;
  return div;
}

// ── Utilities ─────────────────────────────────────────────────────────────────
function showErr(msg) {
  const el = document.getElementById('error-box');
  el.textContent = '\u26A0 ' + msg;
  el.style.display = 'block';
}
function hideErr() { document.getElementById('error-box').style.display = 'none'; }
function setLoading(on, text) {
  document.getElementById('loading').style.display = on ? 'block' : 'none';
  if (text) document.getElementById('loading-text').textContent = text;
}
function reset() {
  document.getElementById('results').style.display = 'none';
  document.getElementById('url-input').value = '';
  window.scrollTo({top: 0, behavior: 'smooth'});
  document.getElementById('url-input').focus();
}

document.getElementById('url-input').focus();
</script>
</body>
</html>"""

# ── Startup ───────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    import urllib3
    urllib3.disable_warnings()

    print("\n" + "━"*50)
    print("  🤖  LocalBot Tool v4.0")
    print("━"*50)

    if PW_AVAILABLE:
        print("  ✅ Playwright verfügbar (JS-Rendering aktiv)")
    else:
        print("  ⚠️  Playwright fehlt → Fallback: requests")
        print("     pip install playwright && playwright install chromium")

    key = os.environ.get("ANTHROPIC_API_KEY", "")
    if CLAUDE_AVAILABLE and key:
        print("  ✅ Claude API bereit")
    elif CLAUDE_AVAILABLE:
        print("  ⚠️  ANTHROPIC_API_KEY nicht gesetzt – Analyse nicht möglich")
        print("     export ANTHROPIC_API_KEY='sk-ant-...'")
    else:
        print("  ⚠️  anthropic nicht installiert: pip install anthropic")

    print("━"*50)
    print("  🌐 Browser öffnen:  http://localhost:5001")
    print("  🛑 Beenden:         Ctrl+C")
    print("━"*50 + "\n")

    app.run(debug=False, port=5001, host="0.0.0.0", threaded=False)
