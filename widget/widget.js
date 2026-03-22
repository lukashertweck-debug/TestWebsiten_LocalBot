(function(){
  // ── Config from script tag ──────────────────────────
  const script = document.currentScript;
  const BOT_ID = script.getAttribute("data-bot");
  const SERVER = script.getAttribute("data-server") || "https://localbot.onrender.com";
  const COLOR = script.getAttribute("data-color") || "#7c6aef";
  const GREETING = script.getAttribute("data-greeting") || "Hallo! Wie kann ich Ihnen helfen?";
  const TITLE = script.getAttribute("data-title") || "Chat-Assistent";
  const LOGO = script.getAttribute("data-logo") || "";
  const POSITION = script.getAttribute("data-position") || "right"; // "right" or "left"

  if (!BOT_ID) { console.error("LocalBot: data-bot attribute missing"); return; }

  // ── Inject CSS ──────────────────────────────────────
  const style = document.createElement("style");
  style.textContent = `
    #lb-bubble{position:fixed;bottom:24px;${POSITION}:24px;width:60px;height:60px;border-radius:50%;background:${COLOR};display:flex;align-items:center;justify-content:center;cursor:pointer;z-index:999999;box-shadow:0 4px 20px ${COLOR}66;font-size:26px;transition:transform .2s;border:none;color:#fff;overflow:hidden}
    #lb-bubble:hover{transform:scale(1.1)}
    #lb-bubble img{width:100%;height:100%;object-fit:cover;border-radius:50%}
    #lb-window{position:fixed;bottom:96px;${POSITION}:24px;width:380px;max-height:500px;background:#fff;border-radius:16px;display:none;flex-direction:column;overflow:hidden;z-index:999999;box-shadow:0 10px 40px rgba(0,0,0,.25);font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif}
    #lb-window.lb-open{display:flex}
    #lb-head{padding:14px 16px;background:${COLOR};color:#fff;display:flex;align-items:center;justify-content:space-between}
    #lb-head .lb-title{display:flex;align-items:center;gap:10px;font-weight:600;font-size:15px}
    #lb-head .lb-title img{width:28px;height:28px;border-radius:50%;object-fit:cover}
    #lb-close{background:none;border:none;color:#fff;font-size:20px;cursor:pointer;opacity:.8}
    #lb-close:hover{opacity:1}
    #lb-msgs{flex:1;overflow-y:auto;padding:14px;display:flex;flex-direction:column;gap:8px;min-height:250px;max-height:350px;background:#f9f9fb}
    .lb-m{max-width:82%;padding:10px 14px;border-radius:14px;font-size:14px;line-height:1.5;word-wrap:break-word;white-space:pre-wrap}
    .lb-u{align-self:flex-end;background:${COLOR};color:#fff;border-bottom-right-radius:4px}
    .lb-b{align-self:flex-start;background:#fff;color:#333;border:1px solid #e8e8ee;border-bottom-left-radius:4px}
    .lb-t{color:#aaa;font-style:italic;border:none;background:transparent}
    #lb-bar{padding:10px 12px;border-top:1px solid #eee;display:flex;gap:6px;background:#fff}
    #lb-input{flex:1;padding:10px 14px;border-radius:10px;border:1px solid #ddd;font-size:14px;outline:none;color:#333}
    #lb-input:focus{border-color:${COLOR}}
    #lb-send{padding:10px 16px;border-radius:10px;border:none;background:${COLOR};color:#fff;font-weight:600;cursor:pointer;font-size:16px}
    #lb-send:disabled{background:#ccc}
    @media(max-width:500px){
      #lb-window{left:8px;right:8px;bottom:80px;width:auto;max-height:70vh;border-radius:16px 16px 0 0}
      #lb-msgs{max-height:calc(70vh - 110px)}
      #lb-bubble{bottom:16px;${POSITION}:16px;width:54px;height:54px;font-size:23px}
    }
  `;
  document.head.appendChild(style);

  // ── Inject HTML ─────────────────────────────────────
  const wrap = document.createElement("div");
  wrap.innerHTML = `
    <button id="lb-bubble">${LOGO ? `<img src="${LOGO}" alt="">` : "💬"}</button>
    <div id="lb-window">
      <div id="lb-head"><div class="lb-title">${LOGO ? `<img src="${LOGO}" alt="">` : ""}${TITLE}</div><button id="lb-close">&times;</button></div>
      <div id="lb-msgs"><div class="lb-m lb-b">${GREETING}</div></div>
      <div id="lb-bar">
        <input id="lb-input" type="text" placeholder="Frage stellen...">
        <button id="lb-send">➤</button>
      </div>
    </div>
  `;
  document.body.appendChild(wrap);

  // ── Logic ───────────────────────────────────────────
  const msgs = [];
  const bubble = document.getElementById("lb-bubble");
  const win = document.getElementById("lb-window");
  const msgBox = document.getElementById("lb-msgs");
  const input = document.getElementById("lb-input");

  function toggle() { win.classList.toggle("lb-open"); if(win.classList.contains("lb-open")) input.focus(); }
  bubble.onclick = toggle;
  document.getElementById("lb-close").onclick = toggle;

  function addMsg(cls, text) {
    const d = document.createElement("div");
    d.className = "lb-m " + cls;
    d.textContent = text;
    msgBox.appendChild(d);
    msgBox.scrollTop = msgBox.scrollHeight;
    return d;
  }

  async function send() {
    const text = input.value.trim();
    if (!text) return;
    input.value = "";

    addMsg("lb-u", text);
    msgs.push({role:"user", content:text});
    const typing = addMsg("lb-b lb-t", "...");

    try {
      const r = await fetch(SERVER + "/api/widget-chat", {
        method: "POST",
        headers: {"Content-Type":"application/json"},
        body: JSON.stringify({bot_id: BOT_ID, messages: msgs})
      });
      const d = await r.json();
      typing.remove();

      if (d.error) {
        addMsg("lb-b", "Entschuldigung, es ist ein Fehler aufgetreten.");
      } else {
        msgs.push({role:"assistant", content: d.reply});
        addMsg("lb-b", d.reply);
      }
    } catch(e) {
      typing.remove();
      addMsg("lb-b", "Verbindungsfehler. Bitte versuchen Sie es erneut.");
    }
  }

  document.getElementById("lb-send").onclick = send;
  input.addEventListener("keydown", e => { if(e.key==="Enter") send(); });
})();
