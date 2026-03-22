#!/usr/bin/env python3
"""
LocalBot v5 – Simple Chatbot Creator
=====================================
python3 localbot_tool.py → http://localhost:5000
"""

import os, sys, json, re

# ── Install deps if missing ───────────────────────────
for pkg, imp in [("flask","flask"), ("requests","requests"), ("beautifulsoup4","bs4"), ("lxml","lxml")]:
    try:
        __import__(imp)
    except ImportError:
        os.system(f"{sys.executable} -m pip install {pkg} --break-system-packages -q 2>/dev/null")

from flask import Flask, request, jsonify, send_from_directory, session, redirect, url_for, Response
from bs4 import BeautifulSoup
import requests as http

app = Flask(__name__)
app.config["JSONIFY_PRETTYPRINT_REGULAR"] = False
app.secret_key = os.environ.get("FLASK_SECRET", "localbot-dev-secret-change-me")

# ── Auth ──────────────────────────────────────────────
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "")

def is_logged_in():
    return session.get("admin") == True

def admin_required(f):
    """Decorator: redirect to coming-soon page if not logged in."""
    from functools import wraps
    @wraps(f)
    def decorated(*args, **kwargs):
        if not is_logged_in():
            return redirect("/coming-soon")
        return f(*args, **kwargs)
    return decorated

# ── Bot storage (published bots) ──────────────────────
BOTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bots")
os.makedirs(BOTS_DIR, exist_ok=True)

# ── Config ─────────────────────────────────────────────
NVIDIA_KEY = os.environ.get("NVIDIA_API_KEY", "")
NVIDIA_URL = "https://integrate.api.nvidia.com/v1/chat/completions"
MODEL = "meta/llama-3.1-70b-instruct"


# ══════════════════════════════════════════════════════
#  SCRAPING
# ══════════════════════════════════════════════════════

def get_text(url):
    """Fetch a URL and return clean text."""
    try:
        r = http.get(url, timeout=12, headers={
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
        }, allow_redirects=True)
        r.encoding = r.apparent_encoding  # fix encoding (important for German umlauts)
        soup = BeautifulSoup(r.text, "lxml")
        # Remove junk but keep footer (often has Impressum/contact info)
        for junk in soup(["script","style","noscript","svg","iframe"]):
            junk.decompose()
        text = soup.get_text("\n", strip=True)
        # clean up
        lines = [l.strip() for l in text.splitlines() if len(l.strip()) > 3]
        return "\n".join(lines)
    except Exception as e:
        return ""

def find_links(url):
    """Find important subpages. Prioritizes Impressum/Kontakt."""
    try:
        r = http.get(url, timeout=10, headers={
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
        }, allow_redirects=True)
        r.encoding = r.apparent_encoding
        soup = BeautifulSoup(r.text, "lxml")
        final_url = r.url  # use final URL after redirects
    except:
        return []

    from urllib.parse import urljoin
    # Priority keywords (always included first)
    priority_kw = ["impressum","kontakt","contact","legal","datenschutz","privacy"]
    # Normal keywords
    normal_kw = ["about","ueber","über","leistung","service","angebot",
                 "preis","price","öffnungszeit","hours","faq","team",
                 "speisekarte","menu","zimmer","room"]

    base = final_url.rstrip("/")
    priority = set()
    normal = set()

    for a in soup.find_all("a", href=True):
        href = a["href"]
        label = (a.get_text(strip=True) + " " + href).lower()
        full = urljoin(final_url, href).split("#")[0].split("?")[0].rstrip("/")
        if not full.startswith("http") or full == base:
            continue
        if any(k in label for k in priority_kw):
            priority.add(full)
        elif any(k in label for k in normal_kw):
            normal.add(full)

    # Priority links first, then fill up with normal links (max 8 total)
    return list(priority) + list(normal)[:8 - len(priority)]

def scrape(url):
    """Scrape a website: main page + subpages → combined text."""
    if not url.startswith("http"):
        url = "https://" + url

    # Follow redirects to get final URL
    try:
        r = http.head(url, timeout=10, allow_redirects=True, headers={
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
        })
        url = r.url
    except:
        pass

    main = get_text(url)
    if not main:
        return None, "Konnte die Website nicht laden."

    parts = [f"[Hauptseite: {url}]\n{main}"]
    pages = [url]
    seen = {url.rstrip("/")}

    for link in find_links(url):
        if link.rstrip("/") in seen:
            continue
        seen.add(link.rstrip("/"))
        text = get_text(link)
        if text and len(text) > 50:
            parts.append(f"\n[Seite: {link}]\n{text}")
            pages.append(link)

    content = "\n\n".join(parts)
    if len(content) > 40000:
        content = content[:40000]

    return content, pages


# ══════════════════════════════════════════════════════
#  API ROUTES
# ══════════════════════════════════════════════════════

@app.route("/healthz")
def health():
    return "ok"


# ── Coming Soon + Login ───────────────────────────────
COMING_SOON_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>LocalBot</title>
<style>
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;background:#0b0b0f;color:#ddd;min-height:100vh;display:flex;flex-direction:column;align-items:center;justify-content:center;text-align:center;padding:40px 20px}
h1{font-size:clamp(32px,6vw,52px);margin-bottom:8px;color:#fff}
h1 b{color:#7c6aef}
.tagline{font-size:clamp(16px,3vw,22px);color:#888;margin-bottom:40px;max-width:500px;line-height:1.6}
.badge{display:inline-block;padding:8px 24px;border-radius:50px;border:1px solid #7c6aef44;background:#7c6aef11;color:#7c6aef;font-size:14px;font-weight:600;letter-spacing:1px;margin-bottom:30px}
.login-link{color:#555;font-size:13px;text-decoration:none;border-bottom:1px dashed #333;transition:color .2s}
.login-link:hover{color:#7c6aef}
.dots{display:flex;gap:8px;margin-bottom:30px}
.dots span{width:10px;height:10px;border-radius:50%;background:#7c6aef;opacity:.3;animation:pulse 1.5s infinite}
.dots span:nth-child(2){animation-delay:.3s}
.dots span:nth-child(3){animation-delay:.6s}
@keyframes pulse{0%,100%{opacity:.3;transform:scale(1)}50%{opacity:1;transform:scale(1.3)}}
</style>
</head>
<body>
<h1>Local<b>Bot</b></h1>
<p class="tagline">AI-powered chatbots for local businesses. We're building something great.</p>
<div class="dots"><span></span><span></span><span></span></div>
<div class="badge">COMING SOON</div>
<br><br>
<a href="/login" class="login-link">Admin</a>
</body>
</html>"""

LOGIN_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>LocalBot – Login</title>
<style>
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;background:#0b0b0f;color:#ddd;min-height:100vh;display:flex;align-items:center;justify-content:center;padding:20px}
.card{background:#111;border:1px solid #1a1a24;border-radius:16px;padding:36px;width:100%;max-width:380px;text-align:center}
h2{font-size:20px;color:#fff;margin-bottom:6px}
h2 b{color:#7c6aef}
.sub{color:#666;font-size:13px;margin-bottom:24px}
input{width:100%;padding:12px 16px;border-radius:10px;border:1px solid #222;background:#0a0a0a;color:#fff;font-size:15px;outline:none;margin-bottom:14px}
input:focus{border-color:#7c6aef}
button{width:100%;padding:12px;border-radius:10px;border:none;background:#7c6aef;color:#fff;font-size:15px;font-weight:600;cursor:pointer}
button:hover{background:#6b5ce7}
.err{color:#f88;font-size:13px;margin-bottom:12px}
a{color:#555;font-size:12px;text-decoration:none;display:inline-block;margin-top:16px}
a:hover{color:#7c6aef}
</style>
</head>
<body>
<div class="card">
<h2>Local<b>Bot</b></h2>
<p class="sub">Admin Login</p>
%%ERROR%%
<form method="POST" action="/login">
<input type="password" name="password" placeholder="Password" autofocus required>
<button type="submit">Login</button>
</form>
<a href="/coming-soon">&larr; Back</a>
</div>
</body>
</html>"""


@app.route("/coming-soon")
def coming_soon():
    if is_logged_in():
        return redirect("/")
    return COMING_SOON_HTML


@app.route("/login", methods=["GET", "POST"])
def login():
    if is_logged_in():
        return redirect("/")
    if request.method == "POST":
        pw = request.form.get("password", "")
        if ADMIN_PASSWORD and pw == ADMIN_PASSWORD:
            session["admin"] = True
            return redirect("/")
        return LOGIN_HTML.replace("%%ERROR%%", '<p class="err">Wrong password</p>')
    return LOGIN_HTML.replace("%%ERROR%%", "")


@app.route("/logout")
def logout():
    session.clear()
    return redirect("/coming-soon")


@app.route("/")
@admin_required
def index():
    return HTML

@app.route("/api/scrape", methods=["POST"])
@admin_required
def api_scrape():
    url = request.json.get("url", "").strip()
    if not url:
        return jsonify({"error": "Keine URL"}), 400

    content, pages = scrape(url)
    if content is None:
        return jsonify({"error": pages}), 500

    return jsonify({"content": content, "pages": pages, "chars": len(content)})

@app.route("/api/chat", methods=["POST"])
@admin_required
def api_chat():
    data = request.json
    website_content = data.get("context", "")
    messages = data.get("messages", [])

    system = f"""Du bist ein freundlicher Chatbot-Assistent für eine Website.
Beantworte Fragen NUR basierend auf diesen Website-Inhalten:

{website_content}

REGELN:
- Antworte in der Sprache des Nutzers.
- Nur Infos aus den Website-Inhalten nutzen. Nichts erfinden.
- Kurz und hilfreich antworten (2-3 Sätze).
- Wenn du etwas nicht weißt: sag es ehrlich."""

    try:
        r = http.post(NVIDIA_URL, timeout=30, headers={
            "Authorization": f"Bearer {NVIDIA_KEY}",
            "Content-Type": "application/json"
        }, json={
            "model": MODEL,
            "messages": [{"role": "system", "content": system}] + messages,
            "max_tokens": 400,
            "temperature": 0.7
        })

        if r.status_code != 200:
            return jsonify({"error": f"API Error {r.status_code}: {r.text[:200]}"}), 500

        reply = r.json()["choices"][0]["message"]["content"]
        return jsonify({"reply": reply})

    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ── Publish a bot (save scraped content) ───────────────
@app.route("/api/publish", methods=["POST"])
@admin_required
def api_publish():
    data = request.json
    bot_id = re.sub(r"[^a-z0-9-]", "", data.get("bot_id", "").lower().strip())
    content = data.get("content", "")
    url = data.get("url", "")
    greeting = data.get("greeting", "Hallo! Wie kann ich Ihnen helfen?")
    title = data.get("title", "Chat-Assistent")
    color = data.get("color", "#7c6aef")

    if not bot_id or not content:
        return jsonify({"error": "bot_id und content erforderlich"}), 400

    bot_data = {
        "bot_id": bot_id,
        "url": url,
        "content": content,
        "greeting": greeting,
        "title": title,
        "color": color,
    }

    with open(os.path.join(BOTS_DIR, f"{bot_id}.json"), "w", encoding="utf-8") as f:
        json.dump(bot_data, f, ensure_ascii=False)

    server = request.host_url.rstrip("/")
    embed_code = f'<script src="{server}/widget.js" data-bot="{bot_id}" data-server="{server}" data-color="{color}" data-greeting="{greeting}" data-title="{title}"></script>'

    return jsonify({"ok": True, "bot_id": bot_id, "embed_code": embed_code})


# ── Widget chat (for embedded widgets) ─────────────────
@app.route("/api/widget-chat", methods=["POST"])
def api_widget_chat():
    data = request.json
    bot_id = data.get("bot_id", "")
    messages = data.get("messages", [])

    # Load bot content
    bot_file = os.path.join(BOTS_DIR, f"{bot_id}.json")
    if not os.path.exists(bot_file):
        return jsonify({"error": "Bot nicht gefunden"}), 404

    with open(bot_file, "r", encoding="utf-8") as f:
        bot = json.load(f)

    system = f"""Du bist ein freundlicher Chatbot-Assistent für die Website {bot.get('url','')}.
Beantworte Fragen NUR basierend auf diesen Website-Inhalten:

{bot['content']}

REGELN:
- Antworte in der Sprache des Nutzers.
- Nur Infos aus den Website-Inhalten nutzen. Nichts erfinden.
- Kurz und hilfreich antworten (2-3 Sätze).
- Wenn du etwas nicht weißt: sag es ehrlich."""

    try:
        r = http.post(NVIDIA_URL, timeout=30, headers={
            "Authorization": f"Bearer {NVIDIA_KEY}",
            "Content-Type": "application/json"
        }, json={
            "model": MODEL,
            "messages": [{"role": "system", "content": system}] + messages,
            "max_tokens": 400,
            "temperature": 0.7
        })
        if r.status_code != 200:
            return jsonify({"error": f"API Error {r.status_code}"}), 500
        reply = r.json()["choices"][0]["message"]["content"]
        return jsonify({"reply": reply})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ── Website proxy (bypass X-Frame-Options) ─────────────
@app.route("/proxy")
@admin_required
def proxy():
    from urllib.parse import urljoin, urlparse
    url = request.args.get("url", "")
    if not url:
        return "Missing url parameter", 400

    try:
        r = http.get(url, timeout=15, headers={
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
        }, allow_redirects=True)
        r.encoding = r.apparent_encoding
        html = r.text
        final_url = r.url
    except Exception as e:
        return f"<html><body><h2>Website konnte nicht geladen werden</h2><p>{e}</p></body></html>", 502

    # Rewrite relative URLs to absolute so images/CSS/JS load correctly
    parsed = urlparse(final_url)
    base = f"{parsed.scheme}://{parsed.netloc}"

    # Inject <base> tag so all relative URLs resolve correctly
    base_tag = f'<base href="{final_url}">'
    if "<head>" in html.lower():
        html = html.replace("<head>", f"<head>{base_tag}", 1)
        html = html.replace("<HEAD>", f"<HEAD>{base_tag}", 1)
    else:
        html = base_tag + html

    # Build response without frame-blocking headers
    from flask import Response
    resp = Response(html, content_type="text/html; charset=utf-8")
    resp.headers["Access-Control-Allow-Origin"] = "*"
    # Explicitly allow framing
    resp.headers["X-Frame-Options"] = "ALLOWALL"
    resp.headers["Content-Security-Policy"] = ""
    return resp



# ── Serve widget.js ────────────────────────────────────
@app.route("/widget.js")
def serve_widget():
    widget_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "widget")
    resp = send_from_directory(widget_dir, "widget.js")
    resp.headers["Access-Control-Allow-Origin"] = "*"
    resp.headers["Content-Type"] = "application/javascript"
    return resp


# ── CORS for widget API calls ──────────────────────────
@app.after_request
def add_cors(response):
    if request.path.startswith("/api/widget"):
        response.headers["Access-Control-Allow-Origin"] = "*"
        response.headers["Access-Control-Allow-Headers"] = "Content-Type"
        response.headers["Access-Control-Allow-Methods"] = "POST, OPTIONS"
    return response


# ── List published bots ────────────────────────────────
@app.route("/api/bots")
def api_bots():
    bots = []
    for f in os.listdir(BOTS_DIR):
        if f.endswith(".json"):
            with open(os.path.join(BOTS_DIR, f), "r", encoding="utf-8") as fh:
                b = json.load(fh)
                bots.append({"bot_id": b["bot_id"], "url": b.get("url","")})
    return jsonify(bots)


# ══════════════════════════════════════════════════════
#  FRONTEND
# ══════════════════════════════════════════════════════

HTML = r"""<!DOCTYPE html>
<html lang="de">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>LocalBot</title>
<style>
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;background:#0b0b0f;color:#ddd;height:100vh;display:flex;flex-direction:column;overflow:hidden}

/* Top bar */
.topbar{padding:12px 20px;display:flex;gap:10px;align-items:center;border-bottom:1px solid #1a1a24;background:#0b0b0f;z-index:10;flex-shrink:0}
.topbar h1{font-size:18px;color:#fff;white-space:nowrap}
.topbar h1 b{color:#7c6aef}
.topbar input{flex:1;padding:10px 14px;border-radius:10px;border:1px solid #222;background:#111;color:#fff;font-size:14px;outline:none}
.topbar input:focus{border-color:#7c6aef}
.topbar button{padding:10px 20px;border-radius:10px;border:none;background:#7c6aef;color:#fff;font-size:14px;font-weight:600;cursor:pointer;white-space:nowrap}
.topbar button:hover{background:#6b5ce7}
.topbar button:disabled{background:#333;cursor:wait}

.info-bar{padding:6px 20px;font-size:12px;color:#555;border-bottom:1px solid #1a1a24;display:none;flex-shrink:0}
.info-bar.show{display:block}
.info-bar .ok{color:#5cb87a}

/* Main area: iframe fills everything */
.main{flex:1;position:relative;overflow:hidden}
.main iframe{width:100%;height:100%;border:none;background:#fff}
.main .placeholder{display:flex;align-items:center;justify-content:center;height:100%;color:#444;font-size:16px;text-align:center;padding:40px}

/* Chat bubble - bottom right */
#chatBubble{
  position:absolute;bottom:24px;right:24px;width:56px;height:56px;
  border-radius:50%;background:#7c6aef;display:flex;align-items:center;
  justify-content:center;cursor:pointer;z-index:100;
  box-shadow:0 4px 20px rgba(124,106,239,0.5);font-size:24px;
  transition:transform 0.2s;color:#fff;
}
#chatBubble:hover{transform:scale(1.1)}

/* Chat window */
#chatWindow{
  position:absolute;bottom:90px;right:24px;width:370px;max-height:480px;
  background:#111;border-radius:16px;border:1px solid #2a2a2a;
  display:none;flex-direction:column;overflow:hidden;z-index:100;
  box-shadow:0 10px 40px rgba(0,0,0,0.6);
}
#chatWindow.open{display:flex}

#chatWindow .ch-head{
  padding:14px 16px;border-bottom:1px solid #222;display:flex;
  align-items:center;justify-content:space-between;flex-shrink:0;
}
#chatWindow .ch-head span{font-weight:600;color:#fff;font-size:14px}
#chatWindow .ch-head .close{background:none;border:none;color:#666;font-size:18px;cursor:pointer}
#chatWindow .ch-head .close:hover{color:#fff}

#chatWindow .ch-msgs{
  flex:1;overflow-y:auto;padding:14px;display:flex;flex-direction:column;
  gap:8px;min-height:200px;max-height:320px;
}

.msg{max-width:82%;padding:10px 14px;border-radius:14px;font-size:13px;line-height:1.5;word-wrap:break-word;white-space:pre-wrap}
.msg.u{align-self:flex-end;background:#7c6aef;color:#fff;border-bottom-right-radius:4px}
.msg.b{align-self:flex-start;background:#1e1e28;color:#ddd;border-bottom-left-radius:4px}
.msg.b.t{color:#666;font-style:italic}
.msg.b.e{background:#2a1515;color:#f88}

#chatWindow .ch-bar{
  padding:10px 12px;border-top:1px solid #222;display:flex;gap:6px;flex-shrink:0;
}
#chatWindow .ch-bar input{
  flex:1;padding:10px 12px;border-radius:10px;border:1px solid #222;
  background:#0a0a0a;color:#fff;font-size:13px;outline:none;
}
#chatWindow .ch-bar input:focus{border-color:#7c6aef}
#chatWindow .ch-bar button{
  padding:10px 16px;border-radius:10px;border:none;background:#7c6aef;
  color:#fff;font-weight:600;cursor:pointer;font-size:15px;
}
#chatWindow .ch-bar button:disabled{background:#333}

/* ── Mobile responsive ─────────────────────────────── */
@media(max-width:600px){
  /* Topbar: Titel + Button in Zeile 1, Input in Zeile 2 */
  .topbar{flex-wrap:wrap;padding:8px 12px;gap:6px}
  .topbar h1{font-size:15px;flex:1}
  .topbar button{padding:9px 14px;font-size:13px;flex-shrink:0}
  .topbar input{order:3;flex:1 0 100%;font-size:16px} /* 16px verhindert iOS-Zoom */

  .info-bar{padding:4px 12px;font-size:11px}

  /* Chat-Bubble: ans Viewport geheftet */
  #chatBubble{position:fixed;bottom:16px;right:16px;width:52px;height:52px;font-size:21px}

  /* Chat-Fenster: Vollbreite Bottom-Sheet */
  #chatWindow{
    position:fixed;left:0;right:0;bottom:0;
    width:100%;border-radius:16px 16px 0 0;
    border-left:none;border-right:none;border-bottom:none;
    max-height:75vh;
  }
  #chatWindow .ch-msgs{max-height:calc(75vh - 110px)}
  #chatWindow .ch-bar input{font-size:16px}
  .msg{max-width:88%;font-size:14px}
}
</style>
</head>
<body>

<!-- Top bar: logo + URL input -->
<div class="topbar">
  <h1>Local<b>Bot</b></h1>
  <input type="text" id="url" placeholder="https://www.example.com" autofocus>
  <button id="go" onclick="doScrape()">Bot erstellen</button>
</div>

<div class="info-bar" id="info"></div>

<!-- Main: website iframe -->
<div class="main" id="main">
  <div class="placeholder" id="placeholder">Website-URL oben eingeben, um die Seite mit Bot-Preview zu laden</div>
</div>

<!-- Floating chat bubble -->
<div id="chatBubble" onclick="toggleChat()" style="display:none" title="Chat">💬</div>

<!-- Chat window -->
<div id="chatWindow">
  <div class="ch-head">
    <span>LocalBot</span>
    <button class="close" onclick="toggleChat()">&times;</button>
  </div>
  <div class="ch-msgs" id="chatMsgs">
    <div class="msg b">Hallo! Wie kann ich Ihnen helfen?</div>
  </div>
  <div class="ch-bar">
    <input type="text" id="inp" placeholder="Frage stellen..." onkeydown="if(event.key==='Enter')sendMsg()" disabled>
    <button id="sendbtn" onclick="sendMsg()" disabled>➤</button>
  </div>
</div>

<script>
let ctx = "";
let msgs = [];
let siteUrl = "";

const $=s=>document.getElementById(s);

function toggleChat() {
  const w = $("chatWindow");
  const open = w.classList.toggle("open");
  if (open) $("inp").focus();
}

function addMsg(cls, text) {
  const c = $("chatMsgs");
  const d = document.createElement("div");
  d.className = "msg " + cls;
  d.textContent = text;
  c.appendChild(d);
  c.scrollTop = c.scrollHeight;
  return d;
}

async function doScrape() {
  const url = $("url").value.trim();
  if (!url) return;

  $("go").disabled = true;
  $("go").textContent = "Lädt...";

  try {
    const r = await fetch("/api/scrape", {
      method: "POST",
      headers: {"Content-Type":"application/json"},
      body: JSON.stringify({url})
    });
    const d = await r.json();

    if (d.error) {
      $("info").className = "info-bar show";
      $("info").innerHTML = '<span style="color:#f88">✗ ' + d.error + '</span>';
      return;
    }

    ctx = d.content;
    msgs = [];
    siteUrl = url.startsWith("http") ? url : "https://" + url;

    // Show info
    $("info").className = "info-bar show";
    $("info").innerHTML = '<span class="ok">✓</span> ' + d.pages.length + ' Seiten gescrapt · ' + Math.round(d.chars/1024) + ' KB · Bot bereit &nbsp; <button onclick="showPublish()" style="padding:3px 12px;border-radius:6px;border:1px solid #5cb87a;background:transparent;color:#5cb87a;font-size:12px;cursor:pointer">Veröffentlichen</button>';

    // Load website in iframe
    const main = $("main");
    $("placeholder")?.remove();
    let iframe = main.querySelector("iframe");
    if (!iframe) {
      iframe = document.createElement("iframe");
      iframe.style.cssText = "width:100%;height:100%;border:none;background:#fff";
      main.appendChild(iframe);
    }
    iframe.src = "/proxy?url=" + encodeURIComponent(siteUrl);

    // Show chat bubble + reset chat
    $("chatBubble").style.display = "flex";
    $("chatMsgs").innerHTML = "";
    addMsg("b", "Hallo! Fragen Sie mich etwas über diese Website.");
    $("inp").disabled = false;
    $("sendbtn").disabled = false;

    // Auto-open chat
    $("chatWindow").classList.add("open");
    $("inp").focus();

  } catch(e) {
    $("info").className = "info-bar show";
    $("info").innerHTML = '<span style="color:#f88">✗ ' + e.message + '</span>';
  } finally {
    $("go").disabled = false;
    $("go").textContent = "Bot erstellen";
  }
}

async function sendMsg() {
  const text = $("inp").value.trim();
  if (!text || !ctx) return;
  $("inp").value = "";

  addMsg("u", text);
  msgs.push({role:"user", content:text});
  const typing = addMsg("b t", "...");

  try {
    const r = await fetch("/api/chat", {
      method: "POST",
      headers: {"Content-Type":"application/json"},
      body: JSON.stringify({context: ctx, messages: msgs})
    });
    const d = await r.json();
    typing.remove();

    if (d.error) {
      addMsg("b e", d.error);
    } else {
      msgs.push({role:"assistant", content: d.reply});
      addMsg("b", d.reply);
    }
  } catch(e) {
    typing.remove();
    addMsg("b e", "Verbindungsfehler");
  }
}

// ── Publish ──────────────────────────────────────────
function showPublish() {
  const name = prompt("Bot-ID eingeben (z.B. 'caracalla', 'badischer-hof').\nKleinbuchstaben, keine Leerzeichen:");
  if (!name) return;
  publishBot(name.toLowerCase().replace(/[^a-z0-9-]/g, "-"));
}

async function publishBot(botId) {
  try {
    const r = await fetch("/api/publish", {
      method: "POST",
      headers: {"Content-Type":"application/json"},
      body: JSON.stringify({
        bot_id: botId,
        content: ctx,
        url: siteUrl,
        greeting: "Hallo! Wie kann ich Ihnen helfen?",
        title: "Chat-Assistent",
        color: "#7c6aef"
      })
    });
    const d = await r.json();
    if (d.error) { alert("Fehler: " + d.error); return; }

    // Show embed code
    const code = d.embed_code;
    const overlay = document.createElement("div");
    overlay.style.cssText = "position:fixed;inset:0;background:rgba(0,0,0,.7);z-index:9999;display:flex;align-items:center;justify-content:center";
    overlay.innerHTML = `
      <div style="background:#111;border-radius:16px;padding:28px;max-width:600px;width:90%;color:#ddd;font-family:system-ui">
        <h2 style="color:#5cb87a;margin-bottom:12px;font-size:18px">✓ Bot "${botId}" veröffentlicht!</h2>
        <p style="font-size:13px;color:#888;margin-bottom:16px">Diesen Code in die Kunden-Website einbauen (vor &lt;/body&gt;):</p>
        <div style="background:#0a0a0a;border:1px solid #222;border-radius:10px;padding:14px;font-family:monospace;font-size:12px;color:#7c6aef;word-break:break-all;line-height:1.6">${code.replace(/</g,"&lt;")}</div>
        <div style="display:flex;gap:8px;margin-top:16px">
          <button onclick="navigator.clipboard.writeText(\`${code.replace(/`/g,"\\`")}\`);this.textContent='Kopiert!'" style="padding:8px 20px;border-radius:8px;border:none;background:#7c6aef;color:#fff;font-weight:600;cursor:pointer">Code kopieren</button>
          <button onclick="this.closest('div[style]').parentElement.remove()" style="padding:8px 20px;border-radius:8px;border:1px solid #333;background:transparent;color:#888;cursor:pointer">Schließen</button>
        </div>
      </div>
    `;
    document.body.appendChild(overlay);
    overlay.onclick = e => { if(e.target===overlay) overlay.remove(); };

  } catch(e) { alert("Fehler: " + e.message); }
}

$("url").addEventListener("keydown", e => { if(e.key==="Enter") doScrape(); });
</script>
</body>
</html>"""


# ══════════════════════════════════════════════════════
#  START
# ══════════════════════════════════════════════════════

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5001))
    print(f"\n  LocalBot v5 – http://localhost:{port}\n")
    app.run(host="0.0.0.0", port=port, debug=False)
