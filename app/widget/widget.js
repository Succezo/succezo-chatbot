/* Succezo — embeddable widget (vanilla JS, no dependencies).
 * Brand defaults mirror app/core/brand.py: Succezo wordmark, deep navy
 * #0A1F44, peacock #0E7C7B, sunrise #FF6B1A.
 *
 * Usage (copy from Admin -> Embed Widget):
 *   <script src="https://YOUR-BACKEND/api/v1/widget.js"
 *           data-backend="https://YOUR-BACKEND/api/v1"
 *           data-title="Succezo"
 *           data-collections="default"
 *           data-welcome="Welcome to Succezo — ask about our documents."
 *           data-theme="dark"
 *           data-accent="succezo_blend"
 *           data-color="#0A1F44"></script>
 *
 * data-theme: dark (default) | light | system (follows the OS).
 * data-accent: succezo_blend (default) | navy | peacock | sunrise.
 * data-color, when given, overrides the accent's primary colour.
 * data-identity: off (default, anonymous) | customer (login name, or
 *   name + phone + email) | employee (employee id instead). When set,
 *   the widget asks for identity once and stores it in localStorage,
 *   so later visits stack under the same person on the backend.
 *
 * The widget talks only to POST /widget/chat. That endpoint is opt-in
 * on the backend (WIDGET_PUBLIC_CHAT_ENABLED=1) and rate-limited, and
 * it only answers in grounded rag mode — it cannot change the system
 * prompt, read admin endpoints, or use the backend API key. If the
 * website's origin is not in the backend's CORS_ORIGINS, the browser
 * blocks the chat request and the widget shows that plainly.
 */
(function () {
  var script = document.currentScript;
  if (!script) return;
  var apiBase =
    script.dataset.backend ||
    new URL(script.getAttribute("src"), window.location.href).origin + "/api/v1";
  var title = script.dataset.title || "Succezo";
  var welcome = script.dataset.welcome || "Welcome to Succezo — ask about our documents.";
  var accents = {
    succezo_blend: "#0A1F44", navy: "#0A1F44", peacock: "#0E7C7B", sunrise: "#E85D04"
  };
  var accentKey = script.dataset.accent || "succezo_blend";
  var color = script.dataset.color || accents[accentKey] || "#0A1F44";
  var theme = script.dataset.theme || "dark";
  if (theme === "system") {
    theme = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  }
  var isDark = theme !== "light";
  var panelBg = isDark ? "#0E2247" : "#ffffff";
  var textCol = isDark ? "#F2F5FA" : "#0A1F44";
  var botBg = isDark ? "#132E5E" : "#EEF2F9";
  var borderCol = isDark ? "rgba(255,255,255,0.14)" : "rgba(10,31,68,0.12)";
  var collections = (script.dataset.collections || "default")
    .split(",")
    .map(function (c) { return c.trim(); })
    .filter(Boolean);

  var host = document.createElement("div");
  host.id = "llama-widget-host";
  document.body.appendChild(host);
  var shadow = host.attachShadow({ mode: "open" });
  shadow.innerHTML =
    "<style>" +
    ".wrap{position:fixed;bottom:20px;right:20px;z-index:2147483647;font-family:system-ui,sans-serif;font-size:14px;color:" + textCol + "}" +
    "@keyframes succezoFadeUp{from{opacity:0;transform:translateY(8px)}to{opacity:1;transform:translateY(0)}}" +
    ".btn{width:56px;height:56px;border-radius:50%;border:0;color:#fff;cursor:pointer;font-size:24px;background:linear-gradient(135deg," + color + ",#0E7C7B);box-shadow:0 8px 24px rgba(0,0,0,.3);transition:transform .18s ease}" +
    ".btn:hover{transform:translateY(-2px)}" +
    ".panel{display:none;width:360px;max-width:calc(100vw - 40px);height:480px;max-height:calc(100vh - 40px);flex-direction:column;background:" + panelBg + ";border:1px solid " + borderCol + ";border-radius:14px;overflow:hidden;box-shadow:0 10px 30px rgba(0,0,0,.35);margin-bottom:12px;animation:succezoFadeUp .3s ease both}" +
    ".panel.open{display:flex}" +
    ".head{padding:12px 14px;color:#fff;font-weight:600;display:flex;justify-content:space-between;background:linear-gradient(90deg,#0A1F44,#0E7C7B,#FF6B1A)}" +
    ".head button{background:none;border:0;color:#fff;cursor:pointer;font-size:18px}" +
    ".msgs{flex:1;overflow-y:auto;padding:12px;display:flex;flex-direction:column;gap:8px}" +
    ".msg{padding:8px 10px;border-radius:10px;max-width:90%;animation:succezoFadeUp .3s ease both}" +
    ".user{align-self:flex-end;background:" + color + ";color:#fff}" +
    ".bot{align-self:flex-start;background:" + botBg + ";color:" + textCol + "}" +
    ".cite{font-size:12px;opacity:.8}" +
    ".wa{display:inline-block;margin-top:6px;padding:6px 10px;border-radius:8px;background:#25d366;color:#fff;text-decoration:none}" +
    ".row{display:flex;border-top:1px solid " + borderCol + "}" +
    ".row input{flex:1;border:0;padding:12px;outline:none;background:" + panelBg + ";color:" + textCol + "}" +
    ".row button{border:0;padding:0 16px;color:#fff;cursor:pointer;background:" + color + "}" +
    "@media (prefers-reduced-motion: reduce){.panel,.msg,.btn{animation:none !important;transition:none !important}}" +
    "</style>" +
    '<div class="wrap"><div class="panel" id="panel">' +
    '<div class="head"><span>' + escapeHtml(title) + '</span><button id="close" aria-label="Close">×</button></div>' +
    '<div id="ident" style="padding:10px;border-bottom:1px solid ' + borderCol + '"></div>' +
    '<div class="msgs" id="msgs"></div>' +
    '<div class="row"><input id="input" placeholder="Type your question…" />' +
    '<button id="send">Send</button></div></div>' +
    '<button class="btn" id="toggle" aria-label="Open chat">💬</button></div>';

  var panel = shadow.getElementById("panel");
  var msgs = shadow.getElementById("msgs");
  var input = shadow.getElementById("input");
  shadow.getElementById("toggle").onclick = function () {
    panel.classList.toggle("open");
    if (panel.classList.contains("open")) input.focus();
  };
  shadow.getElementById("close").onclick = function () { panel.classList.remove("open"); };

  function escapeHtml(s) {
    return String(s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function addMsg(text, cls) {
    var d = document.createElement("div");
    d.className = "msg " + cls;
    d.textContent = text;
    msgs.appendChild(d);
    msgs.scrollTop = msgs.scrollHeight;
    return d;
  }
  function addBot(result) {
    var d = addMsg(result.answer || "", "bot");
    if (result.citations && result.citations.length) {
      var det = document.createElement("details");
      det.className = "cite";
      var sum = document.createElement("summary");
      sum.textContent = "Sources (" + result.citations.length + ")";
      det.appendChild(sum);
      result.citations.forEach(function (c) {
        var p = document.createElement("div");
        p.textContent = c.source + " — " + (c.text || "").slice(0, 200);
        det.appendChild(p);
      });
      d.appendChild(det);
    }
    var esc = result.whatsapp_escalation;
    if (esc && esc.wa_link) {
      var a = document.createElement("a");
      a.className = "wa";
      a.href = esc.wa_link;
      a.target = "_blank";
      a.rel = "noopener";
      a.textContent = "Continue on WhatsApp";
      d.appendChild(a);
    }
    msgs.scrollTop = msgs.scrollHeight;
  }

  addMsg(welcome, "bot");
  var sessionId = null;
  try { sessionId = localStorage.getItem("llama-widget-session"); } catch (e) {}
  // Identity (v1.7): off by default. When the site owner sets
  // data-identity, ask once and reuse the stored identity so later
  // visits stack under the same person on the backend.
  var identityMode = script.dataset.identity || "off";
  var identity = null;
  try {
    var _rawIdent = localStorage.getItem("succezo-widget-identity");
    if (_rawIdent) identity = JSON.parse(_rawIdent);
  } catch (e) {}
  if (identityMode !== "off" && !identity) {
    (function () {
      var box = shadow.getElementById("ident");
      function field(ph) {
        var inp = document.createElement("input");
        inp.placeholder = ph;
        inp.style.cssText = "width:100%;box-sizing:border-box;margin-bottom:6px;padding:8px;border:1px solid " + borderCol + ";border-radius:8px;background:" + panelBg + ";color:" + textCol;
        box.appendChild(inp);
        return inp;
      }
      var loginInp = field("Login name (if already logged in, only this)");
      var empInp = identityMode === "employee" ? field("Employee ID") : null;
      var nameInp = identityMode === "employee" ? null : field("Full name");
      var phoneInp = identityMode === "employee" ? null : field("Phone number");
      var emailInp = identityMode === "employee" ? null : field("Email");
      var btn = document.createElement("button");
      btn.textContent = "Save identity";
      btn.style.cssText = "width:100%;padding:8px;border:0;border-radius:8px;color:#fff;background:" + color + ";cursor:pointer";
      btn.onclick = function () {
        var v = {};
        if (loginInp.value.trim()) v = { login_name: loginInp.value.trim() };
        else if (empInp && empInp.value.trim()) v = { employee_id: empInp.value.trim() };
        else if (nameInp) v = { customer_name: nameInp.value.trim(), phone: phoneInp.value.trim(), email: emailInp.value.trim() };
        if (!Object.keys(v).length) { addMsg("Please enter your login name, or your name and phone/email.", "bot"); return; }
        identity = v;
        try { localStorage.setItem("succezo-widget-identity", JSON.stringify(v)); } catch (e) {}
        box.innerHTML = "";
        addMsg("Thanks — your future chats will be kept together under this identity.", "bot");
      };
      box.appendChild(btn);
    })();
  }

  async function send() {
    var q = input.value.trim();
    if (!q) return;
    input.value = "";
    addMsg(q, "user");
    var thinking = addMsg("…", "bot");
    try {
      var _body = { message: q, collections: collections, session_id: sessionId };
      if (identity) Object.assign(_body, identity);
      var res = await fetch(apiBase + "/widget/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(_body),
      });
      var data = await res.json().catch(function () { return {}; });
      thinking.remove();
      if (!res.ok) {
        addMsg(
          res.status === 403
            ? "Widget chat is not enabled on this site yet."
            : res.status === 429
              ? "Too many questions right now — please try again in a minute."
              : "Chat failed: " + (data.detail || res.status),
          "bot"
        );
        return;
      }
      if (data.session_id) {
        sessionId = data.session_id;
        try { localStorage.setItem("llama-widget-session", sessionId); } catch (e) {}
      }
      addBot(data);
    } catch (e) {
      thinking.remove();
      addMsg("Could not reach the chat server. The website owner may need to add this site to the backend's CORS origins.", "bot");
    }
  }
  shadow.getElementById("send").onclick = send;
  input.addEventListener("keydown", function (e) { if (e.key === "Enter") send(); });
})();
