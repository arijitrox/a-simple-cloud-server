/* arijitroy.com — "ask my server" chat box (vanilla JS, no deps).
   Talks to /api/chat (homepage/site-chat). History lives in this page only. */
(function () {
  "use strict";
  var API = "/api/chat";
  var history = [];       // [{role, content}] sent with each request
  var busy = false, ctrl = null, panel, log, form, input, send, launcher;

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text) e.textContent = text;
    return e;
  }

  launcher = el("button", "chat-launch");
  launcher.type = "button";
  launcher.setAttribute("aria-label", "Chat with the AI running on my server");
  launcher.setAttribute("aria-expanded", "false");
  launcher.innerHTML =
    '<svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true"><path fill="none" stroke="currentColor" ' +
    'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" d="M4 5h16v11H9l-5 4z"/></svg>' +
    "<span>Ask my server</span>";
  launcher.addEventListener("click", function () { toggle(true); });
  document.body.appendChild(launcher);

  function build() {
    panel = el("section", "chat-panel");
    panel.setAttribute("role", "dialog");
    panel.setAttribute("aria-label", "Chat with the AI running on my server");

    var head = el("header", "chat-head");
    var title = el("div", "chat-title");
    title.appendChild(el("strong", "", "Ask my server"));
    title.appendChild(el("span", "", "A small AI model running at my home"));
    var close = el("button", "chat-close", "×");
    close.type = "button";
    close.setAttribute("aria-label", "Close chat");
    close.addEventListener("click", function () { toggle(false); });
    head.appendChild(title);
    head.appendChild(close);

    log = el("div", "chat-log");
    log.setAttribute("aria-live", "polite");
    add("bot", "Hi! I'm an open-weight AI model running on Arijit's own server. Ask me about " +
      "the site, the homelab or the blog. I can also search the web and draw pictures.");

    form = el("form", "chat-form");
    input = el("textarea");
    input.rows = 1;
    input.maxLength = 1000;
    input.placeholder = "Type a question…";
    input.setAttribute("aria-label", "Your message");
    send = el("button", "chat-send", "Send");
    send.type = "submit";
    form.appendChild(input);
    form.appendChild(send);
    form.addEventListener("submit", function (e) { e.preventDefault(); busy ? stop() : submit(); });
    input.addEventListener("keydown", function (e) {
      if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); if (!busy) submit(); }
    });
    input.addEventListener("input", grow);

    var note = el("p", "chat-note",
      "It can be wrong. Messages aren't stored; please don't share personal details.");

    panel.appendChild(head);
    panel.appendChild(log);
    panel.appendChild(form);
    panel.appendChild(note);
    panel.addEventListener("keydown", function (e) { if (e.key === "Escape") toggle(false); });
    document.body.appendChild(panel);
  }

  function toggle(open) {
    if (open && !panel) build();
    if (!panel) return;
    panel.classList.toggle("open", open);
    launcher.classList.toggle("hidden", open);
    launcher.setAttribute("aria-expanded", open ? "true" : "false");
    if (open) input.focus(); else launcher.focus();
  }

  function grow() {
    input.style.height = "auto";
    input.style.height = Math.min(input.scrollHeight, 120) + "px";
  }

  function add(who, text) {
    var m = el("div", "chat-msg chat-" + who);
    if (text) render(m, text);
    log.appendChild(m);
    log.scrollTop = log.scrollHeight;
    return m;
  }

  /* Model output is rendered as text only. The one exception: paths to pages
     on this site and http(s) URLs become links, built with DOM nodes. */
  function render(node, text) {
    node.textContent = "";
    text = text.replace(/\*\*|__|`/g, "").replace(/^#{1,6}\s+/gm, "");  // plain text: drop markdown marks
    var re = /(https?:\/\/[^\s<>"')\]]+|\/(?:blog\/[a-z0-9-]*(?:\.html)?|photography\.html|homelab\.html|tools\.html))/g;
    var last = 0, m;
    while ((m = re.exec(text))) {
      var url = m[0].replace(/[.,;:!?]+$/, "");
      node.appendChild(document.createTextNode(text.slice(last, m.index)));
      var a = el("a", "", url);
      a.href = url;
      if (url.charAt(0) !== "/") { a.target = "_blank"; a.rel = "noopener noreferrer nofollow"; }
      node.appendChild(a);
      last = m.index + url.length;
      re.lastIndex = last;
    }
    node.appendChild(document.createTextNode(text.slice(last)));
  }

  function hostOf(u) {
    try { return new URL(u).hostname.replace(/^www\./, ""); } catch (e) { return "link"; }
  }

  function setBusy(b) {
    busy = b;
    send.textContent = b ? "Stop" : "Send";
    send.classList.toggle("stop", b);
  }

  function stop() { if (ctrl) ctrl.abort(); }

  function submit() {
    var text = input.value.trim();
    if (!text) return;
    input.value = "";
    grow();
    add("user", text);
    history.push({ role: "user", content: text });
    if (history.length > 10) history = history.slice(-10);

    var bubble = add("bot", "");
    bubble.classList.add("pending");
    var status = el("span", "chat-status", "Thinking");
    bubble.appendChild(status);
    var answer = "", failed = false, gotImg = false;
    setBusy(true);
    ctrl = new AbortController();

    function fail(msg) {
      failed = true;
      bubble.classList.remove("pending");
      bubble.classList.add("chat-error");
      bubble.textContent = msg;
    }

    function handle(d) {
      if (d.t === "tok") {
        answer += d.v;
        bubble.classList.remove("pending");
        render(bubble, answer);
      } else if (d.t === "status") {
        if (!answer) { status.textContent = d.v; if (!status.parentNode) bubble.appendChild(status); }
      } else if (d.t === "img") {
        if (/^\/api\/chat\/img\/[A-Za-z0-9_-]+$/.test(d.v)) {
          var wrap = el("a", "chat-img");
          wrap.href = d.v; wrap.target = "_blank"; wrap.rel = "noopener";
          var img = el("img");
          img.src = d.v; img.alt = "Image drawn by the server";
          img.addEventListener("load", function () { log.scrollTop = log.scrollHeight; });
          wrap.appendChild(img);
          log.insertBefore(wrap, bubble);
          gotImg = true;
        }
      } else if (d.t === "src" && Array.isArray(d.v) && d.v.length) {
        var src = el("div", "chat-src", "Sources: ");
        var seen = {};
        d.v.forEach(function (x) {
          if (!x || typeof x.url !== "string" || !/^https?:\/\//.test(x.url)) return;
          var host = hostOf(x.url);
          if (seen[host]) return;
          seen[host] = true;
          var a = el("a", "", host);
          a.href = x.url; a.title = String(x.title || "");
          a.target = "_blank"; a.rel = "noopener noreferrer nofollow";
          if (src.childNodes.length > 1) src.appendChild(document.createTextNode(" · "));
          src.appendChild(a);
        });
        if (src.childNodes.length > 1) log.insertBefore(src, bubble.nextSibling);
      } else if (d.t === "err") {
        fail(d.v);
      }
      log.scrollTop = log.scrollHeight;
    }

    fetch(API, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ messages: history }),
      signal: ctrl.signal
    }).then(function (r) {
      if (!r.ok || !r.body) {
        return r.json().catch(function () { return {}; }).then(function (j) {
          fail(j.error || "The chat isn't available right now.");
        });
      }
      var reader = r.body.getReader(), dec = new TextDecoder(), buf = "";
      function pump() {
        return reader.read().then(function (res) {
          if (res.done) return;
          buf += dec.decode(res.value, { stream: true });
          var parts = buf.split("\n\n");
          buf = parts.pop();
          parts.forEach(function (p) {
            if (p.indexOf("data:") !== 0) return;
            try { handle(JSON.parse(p.slice(5))); } catch (e) { /* ignore a bad frame */ }
          });
          return pump();
        });
      }
      return pump();
    }).catch(function (e) {
      if (e && e.name === "AbortError") {
        if (!answer) { status.remove(); bubble.textContent = "(stopped)"; }
      } else {
        fail("Couldn't reach the server. Check your connection and try again.");
      }
    }).then(function () {
      bubble.classList.remove("pending");
      if (status.parentNode) status.remove();
      if (!failed && !answer && !bubble.textContent) {
        if (gotImg) bubble.remove(); else bubble.textContent = "(no answer)";
      }
      if (failed) history.pop();                       // let the visitor retry the same question
      else if (answer) history.push({ role: "assistant", content: answer });
      else history.pop();
      setBusy(false);
      ctrl = null;
      input.focus();
    });
  }
})();
