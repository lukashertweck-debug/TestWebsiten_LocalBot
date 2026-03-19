# LocalBot Automation Tool 🤖

**Automatische Bot-Erstellung für lokale Unternehmen** — Analysiert Kunden-Websites, generiert Bot-Konfigurationen und erstellt personalisierte Akquise-Emails in einem Schritt.

## Features

- **Website-Analyse** — Scannt echte Websites mit Playwright (JavaScript-Rendering) und extrahiert Firmenname, Adresse, Telefon, E-Mail, Öffnungszeiten, Services und Preise
- **Multi-Page Scraping** — Analysiert automatisch Homepage, Impressum und Kontakt-Seiten
- **Bot-Generierung** — Erstellt System-Prompt, Widget-Config und Willkommens-Email automatisch
- **Live-Preview** — Zeigt den Bot als Overlay auf der echten Kunden-Website (mit Claude API)
- **Akquise-Email** — Generiert personalisierte Outreach-Emails mit einem Klick zum Versenden
- **Branchen-Erkennung** — Erkennt automatisch Hotel, Restaurant, Wellness, Arzt, etc.
- **Chatbot-Erkennung** — Prüft ob die Website bereits einen Chatbot hat

## Voraussetzungen

- **Python 3.9+**
- **Chromium** (wird automatisch via Playwright installiert)

### Abhängigkeiten (werden automatisch installiert)

```
flask
beautifulsoup4
lxml
playwright
anthropic
```

## Installation & Start

```bash
# Repository klonen
git clone https://github.com/lukashertweck-debug/LocalBot.git
cd LocalBot

# Tool starten (installiert Dependencies automatisch)
python3 localbot_tool.py

# Browser öffnen
# → http://localhost:5000
```

Beim ersten Start werden alle Dependencies und Playwright Chromium automatisch installiert.

## Claude API (Optional)

Für die Live-Preview mit echten Bot-Antworten wird ein Anthropic API Key benötigt:

```bash
# API Key setzen
export ANTHROPIC_API_KEY="sk-ant-..."

# Dann Tool starten
python3 localbot_tool.py
```

API Key erstellen: [console.anthropic.com](https://console.anthropic.com/)

**Ohne API Key** funktioniert die Website-Analyse und Bot-Generierung trotzdem — nur die Live-Preview ist dann nicht verfügbar.

## Nutzung

1. **URL eingeben** — Website des potenziellen Kunden
2. **Analysieren** — Tool scrapt die Website und extrahiert alle relevanten Daten
3. **Ergebnisse prüfen** — Firmendaten, erkannte Services, generierter Bot-Prompt
4. **Email senden** — Personalisierte Akquise-Email mit einem Klick
5. **Preview** — Live-Preview des Bots auf der Kunden-Website (mit API Key)

## Preismodell (LocalBot Service)

| Paket | Preis | Features |
|-------|-------|----------|
| Starter | 49€/Monat | Basis-Chatbot, 500 Chats/Monat |
| Pro | 149€/Monat | Erweitert, 2.000 Chats/Monat, Mehrsprachig |
| Premium | 299€/Monat | Unbegrenzt, Priority Support, Custom Training |
| Whitelabel | 299€/Monat | Eigenes Branding, API-Zugang |

## Technologie

- **Playwright** — Headless Chromium für JS-gerendertes Scraping
- **Flask** — Leichtgewichtiger Webserver
- **BeautifulSoup4** — HTML-Parsing und Datenextraktion
- **Claude API** — KI-gestützte Bot-Antworten (Anthropic)

## Screenshots

Nach dem Start unter `http://localhost:5000`:

- **Analyse-Tab** — Website-URL eingeben und analysieren
- **Bot-Tab** — Generierter System-Prompt und Widget-Config
- **Email-Tab** — Personalisierte Akquise-Email
- **Preview-Tab** — Live-Bot auf der Kunden-Website

---

Entwickelt von [Lukas Hertweck](https://github.com/lukashertweck-debug) | Baden-Baden, Deutschland
