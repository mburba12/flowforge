// Krov AI on the website: answers visitors' questions about Krov WorkAgent.
// It talks only to the Krov AI Worker (KROV_AI_URL in krov-config.js), which knows the
// public product guide and nothing about any account. Hidden until KROV_AI_URL is set.
(function () {
  // "Try the demo" buttons open the app's demo page (a private made-up company for 24 hours).
  var appUrl = (window.KROV_APP_URL || "").replace(/\/$/, "");
  Array.prototype.forEach.call(document.querySelectorAll("[data-demo]"), function (a) {
    if (appUrl) a.setAttribute("href", appUrl + "/demo");
  });
  var url = (window.KROV_AI_URL || "").replace(/\/$/, "");
  if (!url) return;
  var app = (window.KROV_APP_URL || "").replace(/\/$/, "");
  var history = [];
  var busy = false;

  var css =
    ".kai-btn{position:fixed;right:20px;bottom:20px;z-index:60;display:inline-flex;align-items:center;gap:8px;padding:12px 18px;border:0;border-radius:999px;background:linear-gradient(135deg,#57d3ff,#8b7cff);color:#06101e;font:700 15px/1 Inter,Segoe UI,Arial,sans-serif;cursor:pointer;box-shadow:0 12px 30px rgba(0,0,0,.35)}" +
    ".kai{position:fixed;right:20px;bottom:76px;z-index:60;width:min(400px,calc(100% - 24px));height:min(560px,calc(100vh - 110px));display:flex;flex-direction:column;background:#0d1b2e;color:#edf5ff;border:1px solid #243956;border-radius:16px;box-shadow:0 20px 60px rgba(0,0,0,.45);font:15px/1.5 Inter,Segoe UI,Arial,sans-serif}" +
    ".kai[hidden]{display:none}.kai header{display:flex;justify-content:space-between;align-items:flex-start;gap:10px;padding:14px 16px;border-bottom:1px solid #243956}.kai header small{display:block;color:#a9bad0;font-size:12px}" +
    ".kai-x{background:none;border:1px solid #243956;color:#edf5ff;border-radius:8px;width:32px;height:32px;cursor:pointer}" +
    ".kai-log{flex:1;overflow:auto;padding:14px 16px;display:flex;flex-direction:column;gap:10px}" +
    ".kai-msg{padding:10px 12px;border-radius:12px;max-width:92%;overflow-wrap:anywhere}.kai-msg p{margin:0 0 6px}.kai-msg p:last-child{margin:0}.kai-msg ul,.kai-msg ol{margin:4px 0;padding-left:20px}" +
    ".kai-msg.user{align-self:flex-end;background:#11243c;border:1px solid #285073}.kai-msg.bot{align-self:flex-start;background:#0b2137;border:1px solid #243956}.kai-msg a{color:#57d3ff;text-decoration:underline}" +
    ".kai-sug{display:flex;flex-wrap:wrap;gap:6px}.kai-sug button{background:transparent;border:1px solid #285073;color:#edf5ff;border-radius:999px;padding:6px 10px;font:inherit;font-size:13px;cursor:pointer}" +
    ".kai-wait{color:#a9bad0;font-size:13px}.kai-err{color:#ff7f8e;font-size:13px}" +
    ".kai form{display:flex;gap:8px;padding:12px;border-top:1px solid #243956}.kai textarea{flex:1;resize:none;background:#07111f;color:#edf5ff;border:1px solid #243956;border-radius:10px;padding:8px 10px;font:inherit}" +
    ".kai form button{border:0;border-radius:10px;padding:0 16px;background:linear-gradient(135deg,#57d3ff,#8b7cff);color:#06101e;font:inherit;font-weight:750;cursor:pointer}.kai form button:disabled{opacity:.5;cursor:default}" +
    ".kai-foot{margin:0;padding:0 14px 10px;color:#a9bad0;font-size:12px}";
  var style = document.createElement("style");
  style.textContent = css;
  document.head.appendChild(style);

  function el(tag, attrs, text) {
    var e = document.createElement(tag);
    for (var k in attrs || {}) e.setAttribute(k, attrs[k]);
    if (text) e.textContent = text;
    return e;
  }

  // Links only to this website or the app; anything else shows as plain text.
  function safeHref(href) {
    if (/^(\/|[a-z0-9-]+\.html|#)/i.test(href) && !/^\/\//.test(href)) return href;
    if (app && href.indexOf(app + "/") === 0) return href;
    return null;
  }
  function inline(parent, text) {
    var re = /\[([^\]]+)\]\(([^)\s]+)\)|\*\*([^*]+)\*\*/g;
    var last = 0, m;
    while ((m = re.exec(text))) {
      if (m.index > last) parent.appendChild(document.createTextNode(text.slice(last, m.index)));
      if (m[1] !== undefined) {
        var href = safeHref(m[2]);
        if (href) parent.appendChild(el("a", { href: href }, m[1]));
        else parent.appendChild(document.createTextNode(m[1]));
      } else parent.appendChild(el("b", {}, m[3]));
      last = m.index + m[0].length;
    }
    if (last < text.length) parent.appendChild(document.createTextNode(text.slice(last)));
  }
  function render(box, text) {
    var list = null;
    text.split("\n").forEach(function (raw) {
      var line = raw.trim();
      var item = /^(?:[-*•]|\d+[.)])\s+(.*)$/.exec(line);
      if (item) {
        var ordered = /^\d/.test(line);
        if (!list || (list.tagName === "OL") !== ordered) {
          list = el(ordered ? "ol" : "ul");
          box.appendChild(list);
        }
        var li = el("li");
        inline(li, item[1]);
        list.appendChild(li);
        return;
      }
      list = null;
      if (line) {
        var p = el("p");
        inline(p, line.replace(/^#+\s*/, ""));
        box.appendChild(p);
      }
    });
  }

  var button = el("button", { type: "button", class: "kai-btn", "aria-expanded": "false" });
  button.innerHTML = '<span aria-hidden="true">✦</span> Krov AI';
  var panel = el("section", { class: "kai", role: "dialog", "aria-label": "Krov AI", hidden: "" });
  var head = el("header");
  var title = el("div");
  title.appendChild(el("b", {}, "Krov AI"));
  title.appendChild(el("small", {}, "Questions about Krov WorkAgent. I can't see any account data."));
  var close = el("button", { type: "button", class: "kai-x", "aria-label": "Close Krov AI" }, "✕");
  head.appendChild(title);
  head.appendChild(close);
  var log = el("div", { class: "kai-log", "aria-live": "polite" });
  var welcome = el("div", { class: "kai-msg bot" });
  render(welcome, "Hi! I'm Krov AI. Ask me anything about Krov WorkAgent: what it does, how it works, pricing, or getting started.");
  log.appendChild(welcome);
  var sug = el("div", { class: "kai-sug" });
  ["What does Krov WorkAgent do?", "How does pricing work?", "Can I import my bank statements?", "Is my data private?", "Can I try it first?"].forEach(function (q) {
    var b = el("button", { type: "button" }, q);
    b.addEventListener("click", function () { ask(q); });
    sug.appendChild(b);
  });
  log.appendChild(sug);
  var form = el("form");
  var input = el("textarea", { rows: "2", maxlength: "1500", placeholder: "Ask Krov AI…", "aria-label": "Your question for Krov AI" });
  var send = el("button", { type: "submit" }, "Ask");
  form.appendChild(input);
  form.appendChild(send);
  var foot = el("p", { class: "kai-foot" }, "Answers can be wrong. For your own figures, sign in and ask Krov AI inside the app.");
  panel.appendChild(head);
  panel.appendChild(log);
  panel.appendChild(form);
  panel.appendChild(foot);
  document.body.appendChild(button);
  document.body.appendChild(panel);

  function toggle(open) {
    panel.hidden = !open;
    button.setAttribute("aria-expanded", String(open));
    if (open) input.focus();
  }
  button.addEventListener("click", function () { toggle(panel.hidden); });
  close.addEventListener("click", function () { toggle(false); });
  input.addEventListener("keydown", function (e) {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      ask(input.value);
    }
  });
  form.addEventListener("submit", function (e) {
    e.preventDefault();
    ask(input.value);
  });

  function ask(question) {
    var text = (question || "").trim();
    if (!text || busy) return;
    busy = true;
    send.disabled = true;
    if (sug.parentNode) sug.parentNode.removeChild(sug);
    input.value = "";
    log.appendChild(el("div", { class: "kai-msg user" }, text));
    history.push({ role: "user", content: text });
    var wait = el("div", { class: "kai-wait" }, "Krov AI is thinking…");
    log.appendChild(wait);
    log.scrollTop = log.scrollHeight;
    fetch(url, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ messages: history.slice(-6) }) })
      .then(function (r) {
        return r.json().catch(function () { return {}; }).then(function (body) {
          if (!r.ok || !body.answer) throw new Error(body.error || "Krov AI isn't available right now. Please try again later.");
          return body.answer;
        });
      })
      .then(function (answer) {
        var box = el("div", { class: "kai-msg bot" });
        render(box, answer);
        log.appendChild(box);
        history.push({ role: "assistant", content: answer });
      })
      .catch(function (err) {
        history.pop();
        log.appendChild(el("div", { class: "kai-err", role: "alert" }, err.message || "Something went wrong."));
      })
      .then(function () {
        if (wait.parentNode) wait.parentNode.removeChild(wait);
        busy = false;
        send.disabled = false;
        log.scrollTop = log.scrollHeight;
      });
  }
})();
