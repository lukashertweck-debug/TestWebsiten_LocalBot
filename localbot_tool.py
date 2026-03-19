#!/usr/bin/env python3
"""
LocalBot Automation Tool v3.0 – mit Claude API & Live Preview
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Starten:  python3 localbot_tool.py
Browser:  http://localhost:5001
"""

import re, json, sys, os, urllib.parse, threading, time
from datetime import datetime

# ── Abhängigkeiten auto-installieren ────────────────────────────────────────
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

# ── Playwright Browser (einmal starten, wiederverwenden) ─────────────────────
_pw_lock  = threading.Lock()
_pw_inst  = None
_pw_brows = None

def _get_browser():
    global _pw_inst, _pw_brows
    if _pw_brows and _pw_brows.is_connected():
        return _pw_brows
    if _pw_inst:
        try: _pw_inst.stop()
        except: pass
    _pw_inst  = sync_playwright().start()
    _pw_brows = _pw_inst.chromium.launch(
        headless=True,
        args=["--no-sandbox","--disable-dev-shm-usage",
              "--disable-gpu","--disable-setuid-sandbox"]
    )
    return _pw_brows

def render_page(url: str, timeout_ms: int = 20_000) -> str:
    """Lädt eine Seite mit echtem Chrome (JS wird ausgeführt). Gibt HTML zurück."""
    with _pw_lock:
        browser = _get_browser()
        ctx = browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/122.0.0.0 Safari/537.36"
            ),
            locale="de-DE",
            viewport={"width": 1280, "height": 900},
        )
        page = ctx.new_page()
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
            # kurz warten damit lazy-loaded content erscheint
            try:
                page.wait_for_load_state("networkidle", timeout=6000)
            except PWTimeout:
                pass
            time.sleep(0.8)
            html = page.content()
        finally:
            ctx.close()
    return html

def fallback_requests(url: str) -> str:
    """Einfacher HTTP-Fallback wenn Playwright fehlschlägt."""
    headers = {
        "User-Agent": ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                       "AppleWebKit/537.36 Chrome/122.0.0.0 Safari/537.36"),
        "Accept-Language": "de-DE,de;q=0.9,en;q=0.7",
    }
    r = req_lib.get(url, headers=headers, timeout=15, verify=False, allow_redirects=True)
    r.encoding = r.apparent_encoding or "utf-8"
    return r.text

def get_html(url: str) -> str:
    if PW_AVAILABLE:
        try:
            return render_page(url)
        except Exception:
            pass
    return fallback_requests(url)

# ── Hilfsfunktionen ──────────────────────────────────────────────────────────
def clean(t) -> str:
    return " ".join(str(t).split()).strip() if t else ""

def soup_from(html: str) -> BeautifulSoup:
    return BeautifulSoup(html, "lxml")

def all_schemas(soup: BeautifulSoup) -> list:
    out = []
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            d = json.loads(tag.string or "{}")
            if isinstance(d, list):
                out.extend(d)
            else:
                out.append(d)
        except Exception:
            pass
    return out

def schema_get(schemas: list, *keys):
    for s in schemas:
        for k in keys:
            v = s.get(k)
            if v:
                return v
    return None

def find_subpages(soup: BeautifulSoup, base: str) -> dict:
    """Sucht Links zu Impressum, Kontakt und Datenschutz."""
    mapping = {
        "impressum": ["impressum", "imprint", "legal"],
        "kontakt":   ["kontakt", "contact", "anfahrt"],
    }
    found = {}
    for a in soup.find_all("a", href=True):
        href = a["href"].lower().strip()
        text = a.get_text().lower().strip()
        for key, kws in mapping.items():
            if key not in found and any(kw in href or kw in text for kw in kws):
                full = urllib.parse.urljoin(base, a["href"])
                if full.startswith("http"):
                    found[key] = full
    return found

# ── EXTRAKTION ────────────────────────────────────────────────────────────────

_FILLER_WORDS = re.compile(
    r'^(?:urlaub|übernachten|willkommen|welcome|herzlich|startseite|home|'
    r'ihr|ihre|das|der|die|buchen|booking|günstig|preiswert|schön)\s+',
    re.IGNORECASE
)

def extract_name(soups: list, schemas: list, url: str) -> str:
    # 1. og:site_name (oft sauberster Firmenname)
    for soup in soups[:1]:
        og = soup.find("meta", property="og:site_name")
        if og and og.get("content"):
            n = clean(og["content"])
            if 2 < len(n) < 60:
                return n
    # 2. Schema.org
    n = schema_get(schemas, "name")
    if n:
        n = clean(n)
        n = _FILLER_WORDS.sub("", n).strip()
        if 2 < len(n) < 60:
            return n
    # 3. <title> – letzten Teil bevorzugen (oft sauberer Name)
    for soup in soups[:1]:
        t = soup.find("title")
        if t:
            text = t.text.strip()
            for sep in ["|", "–", "—", "·", "•", "-"]:
                parts = [p.strip() for p in text.split(sep)]
                # Letztes oder vorletztes Teil oft der echte Name
                for candidate in reversed(parts):
                    c = _FILLER_WORDS.sub("", candidate).strip()
                    if 3 < len(c) < 60:
                        return c
    # 4. Domain
    domain = urllib.parse.urlparse(url).netloc.replace("www.", "").split(".")[0]
    return domain.replace("-", " ").title()

# ── Telefon ──────────────────────────────────────────────────────────────────
_TEL_RE = [
    re.compile(r'\+49\s?[\d][\d\s\-\/\(\)]{6,18}(?=[\s,<\n]|$)'),
    re.compile(r'(?<!\d)0\d{2,5}[\s\/\-\.]\d{3,5}(?:[\s\-\.]\d{2,6})+'),
    re.compile(r'(?<!\d)0\d{2,5}[\s\/\-\.]\d{4,12}(?=[\s,<\n]|$)'),
    re.compile(r'\(\s*0\d{2,5}\s*\)\s*[\d\s\-\.]{4,12}'),
]

def _clean_tel(raw: str) -> str:
    """URL-Encoding bereinigen, formatieren (+49XXXXXXXXX → +49 XXXX XXXXX)."""
    cleaned = urllib.parse.unquote(raw).replace("tel:", "").strip()
    cleaned = re.sub(r"[^\d\+\s\(\)\-\/]", "", cleaned).strip()
    cleaned = re.sub(r'^\++', '+', cleaned)   # ++ → +
    digits  = re.sub(r"\D", "", cleaned)
    if len(digits) < 7:
        return ""
    # +49XXXXXXXXX ohne Leerzeichen → lesbar formatieren
    if re.match(r'^\+49\d{8,}$', cleaned):
        rest = cleaned[3:]
        # Vorwahl 3-5 Stellen raten
        for vwl_len in [5, 4, 3]:
            if len(rest) >= vwl_len + 4:
                return f"+49 {rest[:vwl_len]} {rest[vwl_len:]}"
    return cleaned

def extract_phone(soups: list, schemas: list) -> str:
    # Schema.org
    p = schema_get(schemas, "telephone")
    if p:
        num = _clean_tel(str(p))
        if num: return num
    # tel: links (höchste Priorität, enthält oft URL-Encoding)
    for soup in soups:
        for a in soup.find_all("a", href=re.compile(r"^tel:", re.I)):
            num = _clean_tel(a["href"])
            if num:
                return num
    # Regex im Text
    for soup in soups:
        text = soup.get_text(" ", strip=True)
        for pat in _TEL_RE:
            m = pat.search(text)
            if m:
                candidate = clean(m.group())
                if len(re.sub(r"\D", "", candidate)) >= 7:
                    return candidate
    return ""

# ── E-Mail ───────────────────────────────────────────────────────────────────
_BAD_EMAIL_PREFIXES = (
    "noreply", "no-reply", "donotreply", "bounce", "mailer",
    "newsletter", "info2", "bot@",
)

_EMAIL_RE = re.compile(r'[\w.\-+]+@[\w.\-]+\.[a-z]{2,}', re.IGNORECASE)

def extract_email(soups: list, schemas: list) -> str:
    # Schema.org
    e = schema_get(schemas, "email")
    if e and "@" in str(e):
        addr = clean(e).lstrip("mailto:").split("?")[0].strip().lower()
        if addr and not any(b in addr for b in _BAD_EMAIL_PREFIXES):
            return addr
    # Alle Emails sammeln (mailto: links + Regex im Text)
    emails = []
    for soup in soups:
        # mailto: Links
        for a in soup.find_all("a", href=re.compile(r"^mailto:", re.I)):
            raw = urllib.parse.unquote(a["href"])
            addr = raw.replace("mailto:", "").split("?")[0].strip().lower()
            if addr and "@" in addr and "." in addr:
                emails.append(addr)
        # Regex im gesamten Text (findet auch nicht verlinkte Adressen)
        text = soup.get_text(" ", strip=True)
        for m in _EMAIL_RE.finditer(text):
            addr = m.group().lower()
            if addr not in emails:
                emails.append(addr)

    # Unerwünschte filtern
    emails = [e for e in emails if not any(b in e for b in _BAD_EMAIL_PREFIXES)
              and len(e) < 60 and "example" not in e and "your@" not in e]

    if not emails:
        return ""
    priority = ["info@","kontakt@","contact@","hallo@","hello@",
                "mail@","office@","anfrage@","service@","booking@"]
    for pref in priority:
        for em in emails:
            if em.startswith(pref):
                return em
    return emails[0]

# ── Adresse ──────────────────────────────────────────────────────────────────
_STR_TYPES = r'(?:straße|strasse|str\.|weg|allee|platz|gasse|ring|damm|ufer|chaussee|promenade|boulevard)'
_ADDR_RE   = re.compile(
    rf'([A-ZÄÖÜ][a-zäöüß\-A-ZÄÖÜ]{{2,30}}{_STR_TYPES}\s*\d{{1,4}}[a-zA-Z]?'
    rf'(?:\s*[,\-–]\s*\d{{5}}\s+[A-ZÄÖÜ][a-zäöü\-]+)?)',
    re.IGNORECASE
)
_PLZ_RE = re.compile(r'(\d{5})\s+([A-ZÄÖÜa-zäöüß][a-zäöüß\-\s]{2,25})(?=[\s,\n<]|$)')

def extract_address(soups: list, schemas: list) -> str:
    # Schema.org
    for s in schemas:
        addr = s.get("address")
        if isinstance(addr, dict):
            parts = [addr.get("streetAddress",""), addr.get("postalCode",""), addr.get("addressLocality","")]
            r = ", ".join(p for p in parts if p)
            if r: return r
        elif isinstance(addr, str) and addr:
            return clean(addr)[:120]
    # <address> Tag
    for soup in soups:
        tag = soup.find("address")
        if tag:
            t = clean(tag.get_text(" "))
            if len(t) > 10: return t[:120]
    # Straßen-Regex
    for soup in soups:
        text = soup.get_text(" ", strip=True)
        m = _ADDR_RE.search(text)
        if m:
            hit = m.group().strip()
            # PLZ ergänzen?
            if not re.search(r"\d{5}", hit):
                p = _PLZ_RE.search(text[max(0, m.start()-20):m.end()+60])
                if p:
                    hit = f"{hit}, {p.group(1)} {p.group(2).strip()}"
            return clean(hit)[:120]
    # PLZ allein
    for soup in soups:
        text = soup.get_text(" ", strip=True)
        p = _PLZ_RE.search(text)
        if p:
            start = max(0, p.start() - 50)
            ctx = text[start:p.end()].strip()
            return clean(ctx)[:120]
    return ""

# ── Öffnungszeiten ───────────────────────────────────────────────────────────
_DAY_DE = r'(?:Mo(?:ntag)?|Di(?:enstag)?|Mi(?:ttwoch)?|Do(?:nnerstag)?|Fr(?:eitag)?|Sa(?:mstag)?|So(?:nntag)?|täglich|Werktag|Wochentag|Daily)'
_TIME   = r'\d{1,2}[.:]\d{2}|\d{1,2}\s*Uhr'
_HOURS_RE = [
    re.compile(rf'({_DAY_DE}(?:\s*[–\-bis]+\s*{_DAY_DE})?)\s*[:\-–]?\s*({_TIME})\s*[–\-bis]+\s*({_TIME})', re.I),
    re.compile(rf'täglich\s+({_TIME})\s*[–\-bis]+\s*({_TIME})', re.I),
    re.compile(rf'({_DAY_DE}(?:\s*[,und]+\s*{_DAY_DE})*)\s*[:\-]?\s*({_TIME})\s*[\-–]\s*({_TIME})', re.I),
]

def extract_hours(soups: list, schemas: list) -> str:
    # Schema.org
    oh = schema_get(schemas, "openingHours")
    if oh:
        if isinstance(oh, list): return " | ".join(str(x) for x in oh[:6])
        return clean(oh)
    # Öffnungszeiten-Abschnitt finden
    results = []
    for soup in soups:
        text = soup.get_text(" ", strip=True)
        for pat in _HOURS_RE:
            for m in pat.finditer(text):
                candidate = clean(m.group())
                if candidate not in results:
                    results.append(candidate)
        if results:
            break
    return " | ".join(results[:4]) if results else ""

# ── Leistungen ───────────────────────────────────────────────────────────────
_SKIP_NAV = {"home", "startseite", "impressum", "datenschutz", "kontakt",
             "contact", "about", "über uns", "agb", "blog", "news", "karriere",
             "jobs", "team", "galerie", "gallery", "presse", "", "de", "en",
             "fr", "it", "es", "nl", "pl", "ru", "zh", "ja", "suche", "search",
             "menü", "menu", "skip", "navigation", "toggle", "close", "open"}
_SKIP_NAV_RE = re.compile(r'^[a-z]{2}$|^\d+$', re.I)  # 2-letter codes, reine Zahlen

def extract_services(soups: list, schemas: list) -> list:
    services = []
    # Schema.org
    for s in schemas:
        for key in ("hasOfferCatalog", "makesOffer", "serviceType", "amenityFeature"):
            val = s.get(key)
            if isinstance(val, list):
                for item in val:
                    if isinstance(item, dict):
                        n = item.get("name") or item.get("value") or item.get("itemOffered", {}).get("name","")
                    else:
                        n = str(item)
                    if n and 4 < len(n) < 60:
                        services.append(clean(n))
    # Navigation – nur Einträge mit >2 Wörtern oder >8 Zeichen (filtert Sprachcodes raus)
    for soup in soups[:1]:
        nav = soup.find("nav") or soup.find(attrs={"role":"navigation"})
        if nav:
            for el in nav.find_all(["li","a"])[:30]:
                t = clean(el.get_text())
                if (t and 6 < len(t) < 50
                        and t.lower() not in _SKIP_NAV
                        and not _SKIP_NAV_RE.match(t)
                        and not t.startswith(("http","www","#"))):
                    services.append(t)
    # h2/h3 Abschnittsüberschriften
    for soup in soups[:1]:
        main = soup.find("main") or soup.find(attrs={"role":"main"}) or soup
        for tag in main.find_all(["h2","h3"])[:20]:
            t = clean(tag.get_text())
            skip_words = {"impressum","datenschutz","cookie","newsletter","über","about",
                          "team","galerie","presse","jobs","karriere","agb","partner","kontakt"}
            if (t and 4 < len(t) < 60
                    and not any(w in t.lower() for w in skip_words)
                    and not _SKIP_NAV_RE.match(t)):
                services.append(t)
    # Deduplication
    seen, out = set(), []
    for s in services:
        if s.lower() not in seen:
            seen.add(s.lower())
            out.append(s)
    return out[:8]

# ── Farben ───────────────────────────────────────────────────────────────────
_HEX = re.compile(r'#[0-9a-fA-F]{6}')
_CSS_PROPS = ["--primary","--color-primary","--brand","--color-brand",
              "--color-main","--accent","--color-accent","--theme-color"]

def extract_colors(soups: list) -> dict:
    colors = {"primary": "#2D2D2D", "accent": "#C4956A"}
    for soup in soups[:1]:
        tc = soup.find("meta", attrs={"name":"theme-color"})
        if tc and tc.get("content","").startswith("#"):
            colors["primary"] = tc["content"]
            return colors
        for style in soup.find_all("style"):
            css = style.string or ""
            for prop in _CSS_PROPS:
                m = re.search(rf'{re.escape(prop)}\s*:\s*(#[0-9a-fA-F]{{6}})', css, re.I)
                if m:
                    colors["primary"] = m.group(1)
                    return colors
    return colors

# ── Chatbot-Erkennung ─────────────────────────────────────────────────────────
_CHATBOT_SIG = [
    "tidio","tidiochat","intercom","drift.com","zopim","zendesk",
    "livechat","crisp.chat","tawk.to","freshchat","userlike",
    "landbot","chatbase","botpress","kommunicate","smartsupp",
    "manychat","chat-widget","data-chat","__lc","__talkjs",
]

def detect_chatbot(htmls: list) -> bool:
    combined = " ".join(h.lower() for h in htmls)
    return any(sig in combined for sig in _CHATBOT_SIG)

# ── Branchenerkennung ─────────────────────────────────────────────────────────
_INDUSTRIES = {
    "Hotel":          ["hotel","zimmer","suite","übernachtung","unterkunft","rezeption","check-in","room","pension"],
    "Restaurant":     ["restaurant","speisekarte","küche","speisen","tisch","menü","reservierung","gericht","vorspeise","gastro"],
    "Wellness/Spa":   ["wellness","spa","massage","entspannung","beauty","kosmetik","therme","treatment","peeling","sauna","badehaus"],
    "Arztpraxis":     ["praxis","arzt","ärztin","therapie","patient","gesundheit","medizin","sprechzeiten","diagnose","facharzt"],
    "Friseur/Salon":  ["friseur","frisör","haarschnitt","salon","coiffeur","styling","haare","balayage","colorist"],
    "Fitnessstudio":  ["fitness","gym","training","kursplan","mitgliedschaft","sport","workout","crossfit","pilates"],
    "Einzelhandel":   ["shop","kaufen","bestellen","produkt","sortiment","warenkorb","artikel","kollektion","boutique"],
    "Handwerk":       ["handwerk","montage","installation","reparatur","meister","auftragsarbeit","bauleistung","sanitär","elektro"],
    "Café/Bäckerei":  ["café","coffee","bäckerei","brot","kuchen","torte","espresso","bäcker","konditorei"],
}

def detect_industry(soups: list, url: str) -> str:
    text = url.lower()
    for soup in soups:
        text += " " + soup.get_text(" ").lower()
    scores = {ind: sum(text.count(kw) for kw in kws) for ind, kws in _INDUSTRIES.items()}
    best = max(scores, key=scores.get)
    return best if scores[best] > 0 else "Lokales Unternehmen"

# ── Preise extrahieren (Bonus für den System-Prompt) ──────────────────────────
_PRICE_RE = re.compile(
    r'(?<!\w)'                               # kein Zeichen davor
    r'([A-ZÄÖÜ][a-zäöüß][a-zA-ZäöüÄÖÜß\s\-\/]{2,35}?)'  # Label: startet mit Großbuchstabe
    r'\s{0,3}(?:[:\-–]\s{0,3}|\s)'          # Trenner
    r'(?:ab\s*)?'
    r'(\d{1,4}(?:[,\.]\d{2})?)'             # Betrag
    r'\s*(?:,-\s*)?€',                       # Eurozeichen
    re.UNICODE
)
# Wörter die NICHT als Label-Anfang gelten
_BAD_PRICE_LABELS = {"Stunden","Minuten","Tag","Monat","Jahr","Seiten","Schritt",
                     "Bis","Und","Oder","Mit","Von","Für","Bei","Ab","An","Aus"}

def extract_prices(soups: list) -> list:
    prices = []
    seen = set()
    for soup in soups:
        # Nur Content-Bereich (kein Header/Footer/Nav)
        for noise in soup.find_all(["header","footer","nav","script","style"]):
            noise.decompose()
        text = soup.get_text(" ", strip=True)
        for m in _PRICE_RE.finditer(text):
            label  = clean(m.group(1))
            amount = m.group(2).replace(",",".")
            try: val = float(amount)
            except: continue
            # Filter: Label zu kurz/lang, Betrag unrealistisch, schlechtes Label
            first_word = label.split()[0] if label.split() else ""
            if (len(label) < 3 or len(label) > 45 or val > 5000 or val < 1
                    or first_word in _BAD_PRICE_LABELS):
                continue
            key = label.lower()[:20]
            if key not in seen:
                seen.add(key)
                prices.append(f"{label}: {m.group(2)} €")
    return prices[:10]

# ── HAUPT-ANALYSE ─────────────────────────────────────────────────────────────
def analyze_website(url: str) -> dict:
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url

    status = {}   # welche Seiten geladen wurden
    htmls   = {}  # url -> html-string
    soups   = []  # alle BeautifulSoup-Objekte in Reihenfolge
    schemas = []  # alle JSON-LD-Einträge

    # 1. Startseite laden
    html = get_html(url)
    htmls["home"] = html
    home_soup = soup_from(html)
    soups.append(home_soup)
    schemas += all_schemas(home_soup)
    # Finale URL ermitteln (nach Redirect)
    base_url = url

    # 2. Unterseiten finden und laden
    subpages = find_subpages(home_soup, base_url)
    for page_key in ["impressum", "kontakt"]:
        sub_url = subpages.get(page_key)
        if sub_url and sub_url != base_url:
            try:
                sub_html = get_html(sub_url)
                htmls[page_key] = sub_html
                sub_soup = soup_from(sub_html)
                soups.append(sub_soup)
                schemas += all_schemas(sub_soup)
                status[page_key] = "ok"
            except Exception as e:
                status[page_key] = f"fehler: {e}"

    # 3. Extrahieren
    extracted = {
        "name":        extract_name(soups, schemas, url),
        "phone":       extract_phone(soups, schemas),
        "email":       extract_email(soups, schemas),
        "address":     extract_address(soups, schemas),
        "hours":       extract_hours(soups, schemas),
        "services":    extract_services(soups, schemas),
        "prices":      extract_prices(soups),
        "colors":      extract_colors(soups),
        "has_chatbot": detect_chatbot(list(htmls.values())),
        "industry":    detect_industry(soups, url),
        "url":         url,
        "pages_loaded": list(htmls.keys()),
    }

    return extracted

# ── CONTENT-GENERIERUNG ──────────────────────────────────────────────────────
_TONE = {
    "Hotel":         "elegant und einladend, wie ein erfahrener Concierge eines gehobenen Hauses",
    "Restaurant":    "warm und gastfreundlich, wie ein aufmerksamer Gastgeber am Tisch",
    "Wellness/Spa":  "ruhig, beruhigend und wärmend – wie ein professioneller Wellness-Concierge",
    "Arztpraxis":    "sachlich, einfühlsam und klar verständlich – ohne Fachjargon",
    "Friseur/Salon": "freundlich, modern und persönlich – nahbar aber professionell",
    "Fitnessstudio": "motivierend, direkt und unterstützend",
    "Einzelhandel":  "hilfsbereit, kompetent und serviceorientiert",
    "Handwerk":      "kompetent, direkt und verlässlich – klar und ohne Umschweife",
    "Café/Bäckerei": "herzlich, gemütlich und einladend",
}

def generate_system_prompt(d: dict) -> str:
    name     = d.get("name","Unser Unternehmen")
    phone    = d.get("phone") or "[Telefonnummer bitte ergänzen]"
    email    = d.get("email") or "[E-Mail bitte ergänzen]"
    address  = d.get("address") or "[Adresse bitte ergänzen]"
    hours    = d.get("hours") or "[Öffnungszeiten bitte ergänzen]"
    services = d.get("services",[])
    prices   = d.get("prices",[])
    industry = d.get("industry","Lokales Unternehmen")
    tone     = _TONE.get(industry, "freundlich, professionell und hilfsbereit")

    svc_block = "\n".join(f"- {s}" for s in services[:6]) if services else "- [Leistungen bitte ergänzen]"
    price_block = ""
    if prices:
        price_block = "\nPREISE (automatisch erkannt):\n" + "\n".join(f"- {p}" for p in prices[:10])

    return f"""Du bist der digitale Assistent von {name}.

DEINE PERSÖNLICHKEIT:
Du bist {tone}. Du antwortest immer in der Sprache des Gastes.
Antworte präzise und warm – kein Kanzleideutsch, kein Slang.
Halte Antworten kurz: lieber 2 klare Sätze als 6 ausschweifende.

SPRACHEN:
- Deutsch (primär) – Englisch (sekundär, automatisch erkennen und wechseln)

FAKTEN ÜBER {name.upper()}:
- Adresse:        {address}
- Telefon:        {phone}
- E-Mail:         {email}
- Öffnungszeiten: {hours}

LEISTUNGEN / ANGEBOT:
{svc_block}{price_block}

VERHALTENSREGELN:
1. ERFINDE NICHTS. Antworte ausschließlich auf Basis der Fakten oben.
2. Was du nicht weißt → weitergeben:
   "Dafür hilft unser Team am besten weiter – erreichbar unter {phone} oder {email}."
3. Buchungen: Du kannst keine direkt anlegen. Erkläre den Buchungsweg.
4. Beschwerden: Empathisch reagieren, direkt ans Team weitergeben.
5. Keine medizinischen, rechtlichen oder finanziellen Ratschläge.

ABSCHLUSS (wenn passend):
"Darf ich noch mit etwas anderem helfen?" · "Wir freuen uns auf Ihren Besuch." """

def generate_widget_config(d: dict) -> str:
    name    = d.get("name","Unternehmen")
    colors  = d.get("colors",{})
    inits   = "".join(w[0].upper() for w in name.split()[:2]) or "BO"
    cid     = re.sub(r"[^a-z0-9]","-", name.lower())[:24].strip("-")
    primary = colors.get("primary","#2D2D2D")
    cfg = {
        "customer_id": cid,
        "generated":   datetime.now().strftime("%Y-%m-%d"),
        "branding": {
            "display_name": "Ihr digitaler Assistent",
            "avatar":       {"type":"initials","text":inits,"bg":primary,"fg":"#FFFFFF"},
            "colors":       {"primary":primary,"user_bubble":primary,
                             "bot_bubble":"#F0EBE3","header_bg":"#2D2D2D","chat_bg":"#FAF7F2"},
        },
        "messages": {
            "greeting":    f"Willkommen bei {name}! 👋 Wie darf ich Ihnen helfen?",
            "placeholder": "Ihre Frage …",
        },
        "position":  {"location":"bottom-right","margin":"24px"},
        "language":  {"default":"de","auto_detect":True,"supported":["de","en"]},
        "behavior":  {"open_on_load":False,"open_delay_sec":10},
        "embed":     f"<script src='https://cdn.localbot.de/widget.js' data-customer='{cid}' async defer></script>",
    }
    return json.dumps(cfg, ensure_ascii=False, indent=2)

def generate_email(d: dict) -> dict:
    name        = d.get("name","Ihr Unternehmen")
    email       = d.get("email","")
    industry    = d.get("industry","Unternehmen")
    services    = d.get("services",[])
    has_chatbot = d.get("has_chatbot", False)
    hours       = d.get("hours","")
    prices      = d.get("prices",[])

    ind_label = {"Hotel":"Hotel","Restaurant":"Restaurant","Wellness/Spa":"Wellness-Studio",
                 "Arztpraxis":"Praxis","Café/Bäckerei":"Café"}.get(industry, "Unternehmen")
    svc_hint  = services[0] if services else "Ihr Angebot"

    chatbot_line = (
        "Ich habe gesehen, dass Sie bereits einen Chat-Assistenten einsetzen – da ist oft noch viel Potenzial. "
        if has_chatbot else
        f"Auf Ihrer Website habe ich gesehen, dass Sie noch keinen Chatbot einsetzen – "
        f"dabei kommen täglich Anfragen rein, die nachts oder am Wochenende unbeantwortet bleiben. "
    )

    price_note = ""
    if prices:
        price_note = f"Ich habe beispielsweise gesehen, dass Sie {prices[0]} anbieten – das genau sind die Infos, die Ihr Bot sofort beantworten kann. "

    subject = f"Mehr Anfragen für {name} – automatisch & rund um die Uhr beantwortet"
    body = f"""Guten Tag,

ich bin auf die Website von {name} aufmerksam geworden – {svc_hint} klingt wirklich überzeugend.

{chatbot_line}{price_note}

Ich bin Lukas, Gründer von LocalBot aus Baden-Baden. Wir helfen lokalen {ind_label}s dabei, Kundenanfragen automatisch zu beantworten – Preise, Öffnungszeiten, Terminanfragen – in Deutsch und Englisch, rund um die Uhr.

Was das für {name} konkret bedeutet:
• 200–400 automatisch beantwortete Anfragen pro Monat
• ~85 % ohne Eingriff Ihres Teams
• ~300–400 € gesparte Personalzeit monatlich
• Kosten: ab 49 €/Monat – mit kostenlosem Testmonat

Ich habe bereits eine Demo speziell für {name} vorbereitet. Darf ich sie Ihnen zeigen – 10 Minuten, kein Verkaufsgespräch?

Herzliche Grüße aus Baden-Baden,
Lukas

──────────────────
LocalBot
hallo@localbot.de | localbot.de"""

    return {"to": email, "subject": subject, "body": body}

# ── Flask-Routen ─────────────────────────────────────────────────────────────
@app.route("/")
def index():
    return HTML_TEMPLATE

@app.route("/analyze", methods=["POST"])
def analyze():
    data  = request.get_json(force=True)
    url   = (data.get("url") or "").strip()
    if not url:
        return jsonify({"success": False, "error": "Keine URL angegeben."})
    try:
        import urllib3; urllib3.disable_warnings()
        extracted = analyze_website(url)
        return jsonify({
            "success":       True,
            "extracted":     extracted,
            "system_prompt": generate_system_prompt(extracted),
            "widget_config": generate_widget_config(extracted),
            "email_draft":   generate_email(extracted),
        })
    except Exception as e:
        return jsonify({"success": False, "error": str(e)})

@app.route("/api/chat", methods=["POST"])
def chat():
    """Proxy zur Claude API – Power für das Live-Preview Chatbot."""
    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not api_key:
        return jsonify({"error": "ANTHROPIC_API_KEY nicht gesetzt"}), 401

    if not CLAUDE_AVAILABLE:
        return jsonify({"error": "anthropic package nicht installiert"}), 500

    data = request.get_json(force=True)
    system_prompt = data.get("system_prompt", "")
    messages = data.get("messages", [])

    try:
        client = anthropic.Anthropic(api_key=api_key)
        response = client.messages.create(
            model="claude-sonnet-4-20250514",
            max_tokens=500,
            system=system_prompt,
            messages=messages,
        )
        return jsonify({"reply": response.content[0].text})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route("/preview")
def preview():
    """Live-Preview Seite mit echtem Website-Iframe und Chat-Widget."""
    url = request.args.get("url", "").strip()
    name = request.args.get("name", "LocalBot")
    primary_color = request.args.get("color", "#2D2D2D")

    if not url:
        return HTML_PREVIEW_EMPTY

    return render_preview_page(url, name, primary_color)

def render_preview_page(customer_url: str, customer_name: str, primary_color: str) -> str:
    """Generiert die HTML-Seite für die Live-Preview."""
    return f"""<!DOCTYPE html>
<html lang="de">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>LocalBot Preview – {customer_name}</title>
<style>
* {{ margin: 0; padding: 0; box-sizing: border-box; }}
body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; overflow: hidden; }}
.header {{
  position: absolute; top: 0; left: 0; right: 0; height: 48px; z-index: 1000;
  background: linear-gradient(135deg, {primary_color} 0%, rgba(45,45,45,0.95) 100%);
  display: flex; align-items: center; padding: 0 20px; color: #fff; font-weight: 600;
  box-shadow: 0 2px 12px rgba(0,0,0,0.15);
}}
.header-title {{ flex: 1; font-size: 14px; }}
.header-note {{ font-size: 12px; color: rgba(255,255,255,0.7); }}
#preview-frame {{
  position: absolute; top: 48px; left: 0; right: 0; bottom: 0;
  border: none; width: 100%; height: calc(100% - 48px);
}}
.chat-widget {{
  position: fixed; bottom: 24px; right: 24px; z-index: 10000;
  width: 380px; height: 500px; border-radius: 12px; box-shadow: 0 8px 32px rgba(0,0,0,0.2);
  display: flex; flex-direction: column; background: #fff;
}}
.chat-header {{
  background: {primary_color}; color: #fff; padding: 16px; border-radius: 12px 12px 0 0;
  font-weight: 600; font-size: 14px; text-align: center;
}}
.chat-messages {{
  flex: 1; overflow-y: auto; padding: 16px; display: flex; flex-direction: column; gap: 12px;
}}
.chat-message {{
  padding: 10px 14px; border-radius: 8px; font-size: 13px; line-height: 1.4; max-width: 85%;
}}
.chat-message.bot {{
  background: #f0f0f0; color: #333; align-self: flex-start;
}}
.chat-message.user {{
  background: {primary_color}; color: #fff; align-self: flex-end; margin-left: auto;
}}
.chat-typing {{
  align-self: flex-start; padding: 10px 14px; font-size: 13px; color: #666;
}}
.chat-typing span {{
  display: inline-block; width: 6px; height: 6px; border-radius: 50%; background: #999;
  margin: 0 2px; animation: typing 1.4s infinite;
}}
.chat-typing span:nth-child(2) {{ animation-delay: 0.2s; }}
.chat-typing span:nth-child(3) {{ animation-delay: 0.4s; }}
@keyframes typing {{ 0%, 60%, 100% {{ opacity: 0.3; }} 30% {{ opacity: 1; }} }}
.chat-input-area {{
  padding: 12px; border-top: 1px solid #ddd; display: flex; gap: 8px;
}}
.chat-input {{ flex: 1; border: 1px solid #ddd; border-radius: 6px; padding: 8px 12px;
  font-size: 13px; font-family: inherit; outline: none; transition: border-color 0.2s;
}}
.chat-input:focus {{ border-color: {primary_color}; }}
.chat-btn {{
  background: {primary_color}; color: #fff; border: none; border-radius: 6px; padding: 8px 14px;
  cursor: pointer; font-size: 13px; font-weight: 600; transition: all 0.2s;
}}
.chat-btn:hover {{ opacity: 0.9; transform: translateY(-1px); }}
.quick-replies {{
  padding: 0 12px 8px; display: flex; flex-wrap: wrap; gap: 6px;
}}
.quick-reply {{
  padding: 6px 10px; border-radius: 16px; border: 1px solid {primary_color};
  color: {primary_color}; background: #f9f9f9; cursor: pointer; font-size: 12px;
  transition: all 0.2s;
}}
.quick-reply:hover {{
  background: {primary_color}; color: #fff;
}}
@media (max-width: 600px) {{
  .chat-widget {{ width: 100%; height: 100%; right: 0; bottom: 0; border-radius: 0; }}
}}
</style>
</head>
<body>
<div class="header">
  <div class="header-title">🔴 LocalBot Preview – {customer_name}</div>
  <div class="header-note">Live mit Claude API</div>
</div>
<iframe id="preview-frame" src="{customer_url}"></iframe>

<div class="chat-widget">
  <div class="chat-header">Ihr digitaler Assistent</div>
  <div class="chat-messages" id="messages"></div>
  <div class="quick-replies" id="quick-replies"></div>
  <div class="chat-input-area">
    <input type="text" class="chat-input" id="chat-input" placeholder="Ihre Frage …">
    <button class="chat-btn" onclick="sendMessage()">Senden</button>
  </div>
</div>

<script>
const API_URL = '/api/chat';
const SYSTEM_PROMPT = `""" + customer_name + """ ist ein Unternehmen. Du bist der digitale Assistent und antwortest freundlich, kompetent und hilfsbereit auf Kundenfragen. Halte deine Antworten präzise und verständlich.`;

let messages = [];
let systemPrompt = SYSTEM_PROMPT;

function setSystemPrompt(prompt) {{ systemPrompt = prompt; }}

function renderMessages() {{
  const container = document.getElementById('messages');
  container.innerHTML = '';
  messages.forEach(msg => {{
    const div = document.createElement('div');
    div.className = 'chat-message ' + msg.role;
    div.textContent = msg.content;
    container.appendChild(div);
  }});
  container.scrollTop = container.scrollHeight;
}}

async function sendMessage() {{
  const input = document.getElementById('chat-input');
  const text = input.value.trim();
  if (!text) return;

  input.value = '';
  messages.push({{ role: 'user', content: text }});
  renderMessages();

  // Typing indicator
  const typingDiv = document.createElement('div');
  typingDiv.className = 'chat-typing';
  typingDiv.innerHTML = '<span></span><span></span><span></span>';
  document.getElementById('messages').appendChild(typingDiv);

  try {{
    const response = await fetch(API_URL, {{
      method: 'POST',
      headers: {{ 'Content-Type': 'application/json' }},
      body: JSON.stringify({{
        system_prompt: systemPrompt,
        messages: messages
      }})
    }});

    const data = await response.json();
    if (data.error) throw new Error(data.error);

    messages.push({{ role: 'assistant', content: data.reply }});
    renderMessages();
  }} catch (e) {{
    messages.push({{ role: 'assistant', content: '⚠ Fehler: ' + e.message }});
    renderMessages();
  }}
}}

document.getElementById('chat-input').addEventListener('keypress', (e) => {{
  if (e.key === 'Enter') sendMessage();
}});

// Initial greeting
const greeting = 'Willkommen! Wie darf ich Ihnen heute helfen?';
messages.push({{ role: 'assistant', content: greeting }});
renderMessages();
</script>
</body>
</html>"""

HTML_PREVIEW_EMPTY = """<!DOCTYPE html>
<html>
<head>
<meta charset="UTF-8">
<title>LocalBot Preview</title>
<style>
body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; display: flex;
  align-items: center; justify-content: center; height: 100vh; background: #f5f5f5; color: #333; }
.msg { text-align: center; }
.msg h1 { font-size: 24px; margin-bottom: 8px; }
.msg p { color: #666; }
</style>
</head>
<body>
<div class="msg">
  <h1>🔴 LocalBot Preview</h1>
  <p>Keine URL angegeben. Bitte von der Analyse-Seite aus einen Preview starten.</p>
</div>
</body>
</html>"""

# ── HTML / CSS / JS ──────────────────────────────────────────────────────────
HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="de">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>LocalBot – Automation Tool</title>
<style>
:root{
  --bg:#0D0D0D;--card:#161616;--border:#252525;
  --gold:#C4956A;--gold-l:#d4a97e;--gold-d:#7a5c40;
  --text:#F0F0F0;--muted:#777;--ok:#4ade80;--warn:#fbbf24;--err:#f87171;
  --r:12px;
}
*{margin:0;padding:0;box-sizing:border-box}
body{background:var(--bg);color:var(--text);font-family:'Inter',system-ui,sans-serif;min-height:100vh;line-height:1.6}

header{border-bottom:1px solid var(--border);padding:18px 28px;display:flex;align-items:center;gap:14px;position:sticky;top:0;background:rgba(13,13,13,.94);backdrop-filter:blur(14px);z-index:100}
.logo-mark{width:34px;height:34px;background:var(--gold);border-radius:8px;display:grid;place-items:center;font-weight:800;font-size:13px;color:#fff;letter-spacing:.5px;flex-shrink:0}
.logo-name{font-weight:700;font-size:18px}.logo-name span{color:var(--gold)}
.hbadge{margin-left:auto;background:#1a1a1a;border:1px solid var(--border);border-radius:20px;padding:5px 12px;font-size:11px;color:var(--muted)}

.wrap{max-width:1000px;margin:0 auto;padding:0 24px 80px}
.hero{text-align:center;padding:56px 0 36px}
.hero h1{font-size:clamp(24px,3.5vw,38px);font-weight:700;letter-spacing:-.5px;line-height:1.2;margin-bottom:10px}
.hero h1 span{color:var(--gold)}
.hero p{color:var(--muted);font-size:15px;max-width:500px;margin:0 auto}

.icard{background:var(--card);border:1px solid var(--border);border-radius:var(--r);padding:26px;margin-bottom:24px}
.urow{display:flex;gap:10px}
.uinput{flex:1;background:#0D0D0D;border:1.5px solid var(--border);border-radius:8px;padding:13px 16px;color:var(--text);font-size:15px;outline:none;transition:border-color .2s;font-family:inherit}
.uinput::placeholder{color:var(--muted)}
.uinput:focus{border-color:var(--gold)}
.hint{color:var(--muted);font-size:12px;margin-top:10px}

.btn{padding:13px 22px;border-radius:8px;border:none;font-size:14px;font-weight:600;cursor:pointer;transition:all .2s;font-family:inherit;white-space:nowrap}
.btn-p{background:var(--gold);color:#fff}.btn-p:hover{background:var(--gold-l);transform:translateY(-1px)}.btn-p:disabled{opacity:.45;cursor:not-allowed;transform:none}
.btn-g{background:transparent;color:var(--muted);border:1.5px solid var(--border)}.btn-g:hover{border-color:var(--gold);color:var(--gold)}

/* Progress */
#prog-sec{display:none}
.pcard{background:var(--card);border:1px solid var(--border);border-radius:var(--r);padding:28px;margin-bottom:24px}
.ptitle{font-size:12px;font-weight:600;letter-spacing:.8px;text-transform:uppercase;color:var(--muted);margin-bottom:18px}
.steps{display:flex;flex-direction:column;gap:8px}
.step{display:flex;align-items:center;gap:12px;padding:10px 14px;border-radius:8px;font-size:14px;color:var(--muted);transition:all .3s}
.step.active{background:#1e1e1e;color:var(--text)}
.step.done{color:var(--ok)}
.sicon{width:22px;height:22px;border-radius:50%;border:1.5px solid currentColor;display:grid;place-items:center;font-size:11px;flex-shrink:0;transition:all .3s}
.step.active .sicon{border-color:var(--gold);animation:spin 1s linear infinite}
.step.done .sicon{background:var(--ok);border-color:var(--ok);color:#000}
@keyframes spin{to{transform:rotate(360deg)}}
.pbar-wrap{margin-top:18px;height:3px;background:#1e1e1e;border-radius:2px;overflow:hidden}
.pbar{height:100%;background:linear-gradient(90deg,var(--gold),var(--gold-l));width:0%;transition:width .5s ease;border-radius:2px}

.ebox{background:#1a0a0a;border:1px solid #3d1515;border-radius:8px;padding:14px 18px;color:var(--err);font-size:14px;display:none;margin-bottom:16px}

/* Results */
#res-sec{display:none}
.slabel{font-size:11px;font-weight:700;letter-spacing:.9px;text-transform:uppercase;color:var(--muted);margin-bottom:12px;margin-top:24px;padding-bottom:8px;border-bottom:1px solid var(--border)}

/* Summary grid */
.sgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(190px,1fr));gap:10px;margin-bottom:8px}
.scard{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:14px 16px}
.slbl{font-size:10px;font-weight:700;letter-spacing:.8px;text-transform:uppercase;color:var(--muted);margin-bottom:4px;display:flex;align-items:center;gap:6px}
.sval{font-size:13px;color:var(--text);word-break:break-word;line-height:1.4}
.dot{width:7px;height:7px;border-radius:50%;flex-shrink:0}
.dot-ok{background:var(--ok)}.dot-warn{background:var(--warn)}.dot-err{background:var(--err)}

/* Pages-loaded strip */
.pages-strip{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:16px}
.page-tag{display:inline-flex;align-items:center;gap:5px;padding:4px 10px;border-radius:20px;font-size:12px;background:#1a1a1a;border:1px solid var(--border);color:var(--muted)}
.page-tag.loaded{border-color:#2a4a2a;color:var(--ok)}
.page-tag.skip{border-color:var(--border);color:#555}

/* Tabs */
.tabs{background:var(--card);border:1px solid var(--border);border-radius:var(--r);overflow:hidden;margin-bottom:18px}
.tabs-hdr{display:flex;border-bottom:1px solid var(--border);overflow-x:auto}
.tbtn{padding:13px 20px;background:transparent;border:none;color:var(--muted);font-size:13px;font-weight:500;cursor:pointer;white-space:nowrap;font-family:inherit;border-bottom:2px solid transparent;margin-bottom:-1px;transition:all .15s}
.tbtn.active{color:var(--gold);border-bottom-color:var(--gold)}
.tbtn:hover:not(.active){color:var(--text)}
.tpanel{display:none;padding:20px}
.tpanel.active{display:block}

/* Edit areas */
.elabel{font-size:11px;font-weight:700;letter-spacing:.8px;text-transform:uppercase;color:var(--muted);margin-bottom:8px;display:flex;align-items:center;justify-content:space-between}
.earea{width:100%;background:#0D0D0D;border:1.5px solid var(--border);border-radius:8px;padding:13px 15px;color:var(--text);font-size:12.5px;line-height:1.65;resize:vertical;outline:none;font-family:'Menlo','Monaco','Courier New',monospace;transition:border-color .2s;min-height:300px}
.earea:focus{border-color:var(--gold)}
.cbtn{background:transparent;border:1px solid var(--border);color:var(--muted);padding:4px 10px;border-radius:5px;font-size:11px;cursor:pointer;font-family:inherit;transition:all .15s}
.cbtn:hover{border-color:var(--gold);color:var(--gold)}
.cbtn.copied{border-color:var(--ok);color:var(--ok)}

/* Email panel */
.efields{display:grid;gap:10px;margin-bottom:14px}
.erow{display:flex;flex-direction:column;gap:4px}
.erow label{font-size:10px;font-weight:700;letter-spacing:.8px;text-transform:uppercase;color:var(--muted)}
.erow input{background:#0D0D0D;border:1.5px solid var(--border);border-radius:8px;padding:10px 14px;color:var(--text);font-size:14px;outline:none;font-family:inherit;transition:border-color .2s}
.erow input:focus{border-color:var(--gold)}
.mabtn{width:100%;padding:14px;background:var(--gold);color:#fff;border:none;border-radius:8px;font-size:15px;font-weight:700;cursor:pointer;font-family:inherit;transition:all .2s;margin-top:6px}
.mabtn:hover{background:var(--gold-l);transform:translateY(-1px)}
.mahint{font-size:12px;color:var(--muted);text-align:center;margin-top:8px}

/* Badge */
.badge{display:inline-flex;align-items:center;gap:5px;padding:3px 9px;border-radius:20px;font-size:12px;font-weight:600}
.badge-no{background:#1a0a0a;color:var(--err)}
.badge-yes{background:#0a1a0a;color:var(--ok)}

/* Actions */
.abar{display:flex;gap:10px;flex-wrap:wrap;margin-bottom:20px}
.abar .btn{flex:1;min-width:160px;text-align:center}

/* Preview iframe */
.preview-container{border-radius:8px;overflow:hidden;border:1px solid var(--border);height:600px;margin-bottom:18px}
.preview-container iframe{width:100%;height:100%;border:none}

#api-status{padding:12px;border-radius:6px;font-size:12px;margin-bottom:12px;text-align:center}
#api-status.ok{background:#0a1a0a;color:var(--ok)}
#api-status.error{background:#1a0a0a;color:var(--err)}

@media(max-width:600px){.urow{flex-direction:column}.sgrid{grid-template-columns:1fr 1fr}.preview-container{height:400px}}
</style>
</head>
<body>
<header>
  <div class="logo-mark">LB</div>
  <div class="logo-name">Local<span>Bot</span></div>
  <div class="hbadge">Automation Tool v3.0 · Claude API & Live Preview</div>
</header>

<div class="wrap">
<div class="hero">
  <h1>Website rein.<br><span>Fertiger Bot raus.</span></h1>
  <p>Echter Chrome lädt die Seite, liest Impressum und Kontaktseite – alles wird automatisch extrahiert und generiert. Mit Live-Preview und Claude API.</p>
</div>

<div class="icard">
  <div class="urow">
    <input id="url-input" class="uinput" type="url" placeholder="https://spa-badenbaden.de"
           onkeydown="if(event.key==='Enter')run()">
    <button id="abtn" class="btn btn-p" onclick="run()">⚡ Analysieren</button>
  </div>
  <div class="hint">Liest: Startseite · Impressum · Kontaktseite · extrahiert alle Infos mit echtem Chrome (JS-Rendering) · generiert System-Prompt für Claude AI</div>
</div>

<div id="ebox" class="ebox"></div>

<!-- PROGRESS -->
<div id="prog-sec">
<div class="pcard">
  <div class="ptitle">ANALYSE LÄUFT …</div>
  <div class="steps">
    <div class="step" id="s1"><div class="sicon">○</div><span>Startseite mit Chrome laden (JS wird ausgeführt)</span></div>
    <div class="step" id="s2"><div class="sicon">○</div><span>Impressum laden (Adresse, Telefon, E-Mail)</span></div>
    <div class="step" id="s3"><div class="sicon">○</div><span>Kontaktseite laden</span></div>
    <div class="step" id="s4"><div class="sicon">○</div><span>Daten extrahieren &amp; Branche erkennen</span></div>
    <div class="step" id="s5"><div class="sicon">○</div><span>System-Prompt generieren</span></div>
    <div class="step" id="s6"><div class="sicon">○</div><span>Widget-Config &amp; Outreach-E-Mail erstellen</span></div>
  </div>
  <div class="pbar-wrap"><div class="pbar" id="pbar"></div></div>
</div>
</div>

<!-- RESULTS -->
<div id="res-sec">

  <div class="slabel">📋 Analysierte Seiten</div>
  <div class="pages-strip" id="pages-strip"></div>

  <div class="slabel">📊 Extrahierte Daten</div>
  <div class="sgrid">
    <div class="scard"><div class="slbl"><span class="dot" id="dot-name"></span>Firmenname</div><div class="sval" id="r-name">–</div></div>
    <div class="scard"><div class="slbl"><span class="dot" id="dot-industry"></span>Branche</div><div class="sval" id="r-industry">–</div></div>
    <div class="scard"><div class="slbl"><span class="dot" id="dot-phone"></span>Telefon</div><div class="sval" id="r-phone">–</div></div>
    <div class="scard"><div class="slbl"><span class="dot" id="dot-email"></span>E-Mail</div><div class="sval" id="r-email">–</div></div>
    <div class="scard"><div class="slbl"><span class="dot" id="dot-address"></span>Adresse</div><div class="sval" id="r-address">–</div></div>
    <div class="scard"><div class="slbl"><span class="dot" id="dot-hours"></span>Öffnungszeiten</div><div class="sval" id="r-hours">–</div></div>
    <div class="scard"><div class="slbl"><span class="dot" id="dot-services"></span>Leistungen</div><div class="sval" id="r-services">–</div></div>
    <div class="scard"><div class="slbl"><span class="dot" id="dot-prices"></span>Preise erkannt</div><div class="sval" id="r-prices">–</div></div>
    <div class="scard"><div class="slbl"><span class="dot dot-ok"></span>Chatbot</div><div class="sval" id="r-chatbot">–</div></div>
    <div class="scard"><div class="slbl"><span class="dot dot-ok"></span>Primärfarbe</div><div class="sval" id="r-color">–</div></div>
  </div>

  <div class="slabel">⚙️ Generierte Inhalte</div>
  <div class="tabs">
    <div class="tabs-hdr">
      <button class="tbtn active" onclick="tab('prompt')">🤖 System-Prompt</button>
      <button class="tbtn" onclick="tab('config')">🎨 Widget-Config</button>
      <button class="tbtn" onclick="tab('email')">📧 Outreach-E-Mail</button>
      <button class="tbtn" onclick="tab('preview')">🔴 Live-Preview</button>
    </div>

    <div class="tpanel active" id="tab-prompt">
      <div class="elabel">SYSTEM-PROMPT (bearbeitbar)<button class="cbtn" onclick="cp('pa',this)">Kopieren</button></div>
      <textarea id="pa" class="earea"></textarea>
    </div>

    <div class="tpanel" id="tab-config">
      <div class="elabel">WIDGET-CONFIG JSON (bearbeitbar)<button class="cbtn" onclick="cp('ca',this)">Kopieren</button></div>
      <textarea id="ca" class="earea"></textarea>
    </div>

    <div class="tpanel" id="tab-email">
      <div class="efields">
        <div class="erow"><label>An</label><input id="eto" type="email" placeholder="info@kundenwebsite.de"></div>
        <div class="erow"><label>Betreff</label><input id="esubj" type="text"></div>
      </div>
      <div class="elabel">E-MAIL-TEXT (bearbeitbar)<button class="cbtn" onclick="cp('ea',this)">Kopieren</button></div>
      <textarea id="ea" class="earea"></textarea>
      <button class="mabtn" onclick="mailto()">📨 E-Mail bestätigen &amp; in Mail-App öffnen</button>
      <div class="mahint">Öffnet deine Standard-Mail-App mit der fertigen E-Mail – du musst nur noch auf Senden klicken.</div>
    </div>

    <div class="tpanel" id="tab-preview">
      <div style="text-align:center;padding:12px">
        <div id="api-status" style="display:none"></div>
        <p style="color:var(--muted);font-size:13px;margin:8px 0">So sieht der Bot auf der echten Website aus. Chat funktioniert live mit Claude API.</p>
      </div>
      <div class="preview-container">
        <iframe id="preview-frame" style="width:100%;height:100%;border:none" src="about:blank"></iframe>
      </div>
    </div>
  </div>

  <div class="abar">
    <button class="btn btn-p" onclick="dlAll()">💾 Alle Dateien herunterladen</button>
    <button class="btn btn-g" onclick="reset()">🔄 Neue URL analysieren</button>
  </div>

</div><!-- /res-sec -->
</div><!-- /wrap -->

<script>
let RES = null;

// ── Tabs ──────────────────────────────────────────────────────────────────
function tab(name) {
  const names = ['prompt','config','email','preview'];
  document.querySelectorAll('.tbtn').forEach((b,i)=> b.classList.toggle('active', names[i]===name));
  document.querySelectorAll('.tpanel').forEach(p=> p.classList.remove('active'));
  document.getElementById('tab-'+name).classList.add('active');
}

// ── Progress ──────────────────────────────────────────────────────────────
const PCTS = [8, 25, 42, 62, 80, 100];
let ptimer = null, pcur = 0;

function progStep(i, pct) {
  for(let j=1;j<=6;j++){
    const el=document.getElementById('s'+j);
    const ic=el.querySelector('.sicon');
    el.className='step';ic.textContent='○';
    if(j<i){el.classList.add('done');ic.textContent='✓';}
    else if(j===i){el.classList.add('active');ic.textContent='◌';}
  }
  document.getElementById('pbar').style.width=pct+'%';
}

function startProgress(){
  pcur=1; progStep(1,PCTS[0]);
  ptimer=setInterval(()=>{pcur++;if(pcur<=5)progStep(pcur,PCTS[pcur-1]);},900);
}
function endProgress(cb){
  clearInterval(ptimer);
  progStep(6,100);
  setTimeout(()=>{
    document.getElementById('s6').classList.remove('active');
    document.getElementById('s6').classList.add('done');
    document.getElementById('s6').querySelector('.sicon').textContent='✓';
    setTimeout(cb,400);
  },300);
}

// ── Main ──────────────────────────────────────────────────────────────────
async function run(){
  const url = document.getElementById('url-input').value.trim();
  if(!url){showErr('Bitte eine URL eingeben.');return;}
  hideErr();
  document.getElementById('res-sec').style.display='none';
  document.getElementById('prog-sec').style.display='block';
  const btn=document.getElementById('abtn');
  btn.disabled=true; btn.textContent='⏳ Analysiere …';

  startProgress();

  try{
    const r=await fetch('/analyze',{
      method:'POST',
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify({url})
    });
    const d=await r.json();
    if(!d.success) throw new Error(d.error||'Unbekannter Fehler');
    RES=d;
    endProgress(()=>{
      document.getElementById('prog-sec').style.display='none';
      render(d);
      document.getElementById('res-sec').style.display='block';
      document.getElementById('res-sec').scrollIntoView({behavior:'smooth'});
    });
  }catch(e){
    clearInterval(ptimer);
    document.getElementById('prog-sec').style.display='none';
    showErr('Fehler: '+e.message);
  }
  btn.disabled=false; btn.textContent='⚡ Analysieren';
}

// ── Render ─────────────────────────────────────────────────────────────────
function render(d){
  const ex=d.extracted;

  // Pages loaded strip
  const strip=document.getElementById('pages-strip');
  strip.innerHTML='';
  const pageLabels={home:'🏠 Startseite',impressum:'⚖️ Impressum',kontakt:'📞 Kontaktseite'};
  ['home','impressum','kontakt'].forEach(k=>{
    const loaded=(ex.pages_loaded||[]).includes(k);
    const tag=document.createElement('div');
    tag.className='page-tag '+(loaded?'loaded':'skip');
    tag.textContent=(pageLabels[k]||k)+(loaded?' ✓':' –');
    strip.appendChild(tag);
  });

  // Info cards
  setVal('r-name',     ex.name,     'dot-name',     !!ex.name);
  setVal('r-industry', ex.industry, 'dot-industry',  !!ex.industry);
  setVal('r-phone',    ex.phone,    'dot-phone',     !!ex.phone);
  setVal('r-email',    ex.email,    'dot-email',     !!ex.email);
  setVal('r-address',  ex.address,  'dot-address',   !!ex.address);
  setVal('r-hours',    ex.hours,    'dot-hours',     !!ex.hours);

  const svc=(ex.services||[]).slice(0,4).join(' · ')||null;
  setVal('r-services', svc, 'dot-services', !!svc);

  const priceCount=(ex.prices||[]).length;
  setVal('r-prices', priceCount ? priceCount+' Preise erkannt' : null, 'dot-prices', priceCount>0);

  document.getElementById('r-chatbot').innerHTML=ex.has_chatbot
    ?'<span class="badge badge-yes">✓ Ja</span>'
    :'<span class="badge badge-no">✗ Nein (→ A-Lead!)</span>';

  const col=ex.colors?.primary||'#2D2D2D';
  document.getElementById('r-color').innerHTML=
    `<span style="display:inline-flex;align-items:center;gap:6px">
       <span style="width:14px;height:14px;border-radius:50%;background:${col};display:inline-block"></span>
       ${col}
     </span>`;

  // Textareas
  document.getElementById('pa').value=d.system_prompt||'';
  document.getElementById('ca').value=d.widget_config||'';
  document.getElementById('ea').value=d.email_draft.body||'';
  document.getElementById('eto').value=d.email_draft.to||'';
  document.getElementById('esubj').value=d.email_draft.subject||'';

  document.querySelectorAll('.earea').forEach(ar=>{
    ar.style.height='auto';
    ar.style.height=Math.max(280,ar.scrollHeight)+'px';
  });

  // Preview setup
  const encodedUrl = encodeURIComponent(ex.url);
  const encodedName = encodeURIComponent(ex.name);
  const encodedColor = encodeURIComponent(col);
  document.getElementById('preview-frame').src=
    `/preview?url=${encodedUrl}&name=${encodedName}&color=${encodedColor}`;

  // API status
  const statusDiv = document.getElementById('api-status');
  statusDiv.style.display = 'block';
  statusDiv.className = 'ok';
  statusDiv.innerHTML = '✅ Claude API bereit – Chatbot funktioniert live';

  tab('prompt');
}

function setVal(valId, val, dotId, ok){
  const el=document.getElementById(valId);
  const dot=document.getElementById(dotId);
  if(val){
    el.textContent=val;
    dot.className='dot dot-ok';
  } else {
    el.innerHTML='<span style="color:var(--muted);font-size:12px">nicht gefunden – bitte ergänzen</span>';
    dot.className='dot dot-warn';
  }
}

document.addEventListener('input',e=>{
  if(e.target.classList.contains('earea')){
    e.target.style.height='auto';
    e.target.style.height=Math.max(280,e.target.scrollHeight)+'px';
  }
});

// ── Copy ───────────────────────────────────────────────────────────────────
function cp(id,btn){
  navigator.clipboard.writeText(document.getElementById(id).value).then(()=>{
    btn.textContent='✓ Kopiert';btn.classList.add('copied');
    setTimeout(()=>{btn.textContent='Kopieren';btn.classList.remove('copied');},2000);
  });
}

// ── Mailto ──────────────────────────────────────────────────────────────────
function mailto(){
  const to=document.getElementById('eto').value.trim();
  const sub=document.getElementById('esubj').value.trim();
  const body=document.getElementById('ea').value.trim();
  if(!to){alert('Bitte E-Mail-Adresse des Empfängers eintragen.');return;}
  window.location.href='mailto:'+encodeURIComponent(to)
    +'?subject='+encodeURIComponent(sub)
    +'&body='+encodeURIComponent(body);
}

// ── Download ────────────────────────────────────────────────────────────────
function dlAll(){
  const slug=(RES?.extracted?.name||'kunde').replace(/[^a-z0-9äöüß]/gi,'-').toLowerCase();
  dl(slug+'-system-prompt.md',
     '# System-Prompt – '+(RES?.extracted?.name||'Kunde')+'\n\n```\n'+document.getElementById('pa').value+'\n```');
  setTimeout(()=>dl(slug+'-widget-config.json', document.getElementById('ca').value),300);
  setTimeout(()=>dl(slug+'-outreach-email.txt',
    'An: '+document.getElementById('eto').value+'\n'
    +'Betreff: '+document.getElementById('esubj').value+'\n\n'
    +document.getElementById('ea').value),600);
}
function dl(name,content){
  const a=document.createElement('a');
  a.href=URL.createObjectURL(new Blob([content],{type:'text/plain;charset=utf-8'}));
  a.download=name; a.click();
}

// ── Reset / Fehler ──────────────────────────────────────────────────────────
function reset(){
  document.getElementById('res-sec').style.display='none';
  document.getElementById('url-input').value='';
  document.getElementById('url-input').focus();
  window.scrollTo({top:0,behavior:'smooth'});
}
function showErr(m){const e=document.getElementById('ebox');e.textContent='⚠ '+m;e.style.display='block';}
function hideErr(){document.getElementById('ebox').style.display='none';}

document.getElementById('url-input').focus();
</script>
</body>
</html>"""

# ── Start ────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    import urllib3
    urllib3.disable_warnings()

    print("\n" + "━"*48)
    print("  🤖  LocalBot Automation Tool v3.0")
    print("━"*48)

    # Playwright-Status
    if PW_AVAILABLE:
        print("  ✅ Playwright verfügbar (JS-Rendering aktiv)")
        print("🌐 Chrome wird initialisiert …", flush=True)
        try:
            with _pw_lock:
                _get_browser()
            print("✅ Chrome bereit", flush=True)
        except Exception as e:
            print(f"⚠️  Chrome konnte nicht gestartet werden: {e}", flush=True)
            print("   Fallback: requests (kein JS-Rendering)", flush=True)
    else:
        print("⚠️  Playwright nicht installiert → Fallback: requests")
        print("   Für volles JS-Rendering: pip install playwright && playwright install chromium")

    # Claude API Status
    if CLAUDE_AVAILABLE:
        api_key = os.environ.get("ANTHROPIC_API_KEY", "")
        if api_key:
            print("  ✅ Claude API verfügbar (ANTHROPIC_API_KEY gesetzt)")
        else:
            print("  ⚠️  Claude API nicht konfiguriert (ANTHROPIC_API_KEY nicht gesetzt)")
            print("   Live-Preview funktioniert ohne Claude API nicht")
    else:
        print("⚠️  anthropic package nicht installiert")
        print("   Installiere mit: pip install anthropic")

    print("━"*48)
    print("  🌐 Browser öffnen:  http://localhost:5001")
    print("  🛑 Beenden:         Ctrl+C")
    print("━"*48 + "\n", flush=True)

    # threaded=False: Playwright ist nicht thread-safe → sequenziell ausführen
    app.run(debug=False, port=5001, host="0.0.0.0", threaded=False)
