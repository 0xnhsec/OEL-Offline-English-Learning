/* AIE — slide-in tutor panel, available on every page (Home + Learn 101).
   Persona-driven, context-aware: it reads the question/chunk currently on
   screen and sends it to POST /api/aie/chat. */

(function () {
  "use strict";

  const PERSONAS = [
    { key: "natural", label: "Natural", tag: "kalem · santai · gen-Z", greet: "hei, santai aja — aku AIE. lagi ngerjain soal apa? tanya pelan-pelan juga nggak apa-apa kok." },
    { key: "tegas", label: "Tegas", tag: "tajam · sarkas · tetap sayang", greet: "oh, kamu akhirnya datang juga. baik. tulis pertanyaanmu — yang jelas ya, jangan muter-muter." },
    { key: "unik", label: "Unik", tag: "cewek · humoris · tegas soal grammar", greet: "oh hai~ AIE di sini. duduk manis ya, kita bedah grammar-nya satu-satu. yang rapi kalimatnya, oke?" },
  ];
  const GREET_EXTRA = "aku bisa menjelaskan soal yang lagi kamu kerjakan, mengecek satu kalimat Inggris, atau menjelaskan topik grammar. mulai dari mana?";
  const TOKEN_KEY = "xl_token";
  const PERSONA_KEY = "xl_aie_persona";

  const state = {
    open: false,
    persona: localStorage.getItem(PERSONA_KEY) || "natural",
    history: [],
    greeted: new Set(),
  };
  if (!PERSONAS.some((p) => p.key === state.persona)) state.persona = "natural";

  const $ = (id) => document.getElementById(id);
  const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (ch) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[ch]));

  function formatReply(text) {
    return esc(text)
      .replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>")
      .split(/\n{2,}/)
      .map((para) => `<p>${para.replace(/\n/g, "<br>")}</p>`)
      .join("");
  }

  /* ─────────────────────────── context ─────────────────────────── */

  function gatherContext() {
    const path = location.pathname;
    if (path.startsWith("/learn")) {
      return {
        page: "learn",
        viewLabel: "Learn 101",
        user: $("topName") ? $("topName").textContent : "",
        points: $("statPoints") ? $("statPoints").textContent : "",
        accuracy: $("statAcc") ? $("statAcc").textContent : "",
        sets: $("statSets") ? $("statSets").textContent : "",
      };
    }
    const active = document.querySelector(".view.active");
    const view = active ? active.id.replace("view-", "") : "home";
    const labels = { home: "Home", listen: "Listen", practice: "Practice", study: "Study", settings: "Settings" };
    const ctx = { view, viewLabel: labels[view] || view };
    const st = window.XL && window.XL.state;
    if (st) {
      const chunk = st.chunks && st.chunks[st.current];
      if (chunk) ctx.currentChunk = chunk.text || chunk.chunk || ctx.currentChunk || "";
      if (view === "study" && st.study && st.study.questions && st.study.questions.length) {
        const s = st.study;
        const q = s.questions[s.index];
        if (q) {
          ctx.question = {
            title: s.title || "",
            topic: q.topic || "",
            difficulty: q.difficulty || "",
            text: q.text || "",
            options: q.options || {},
            answer: q.answer || "",
            why: q.why || "",
            trap: q.trap || "",
            chosen: s.answers[q.n] || "",
            revealed: Boolean(s.revealed[q.n]),
            index: s.index,
            total: s.questions.length,
          };
        }
      }
    }
    return ctx;
  }

  function contextLabel(ctx) {
    const bits = [ctx.viewLabel || ctx.page || "OEL"];
    if (ctx.question) {
      bits.push(`soal ${ctx.question.index + 1}/${ctx.question.total}`);
      if (ctx.question.topic) bits.push(ctx.question.topic);
    } else if (ctx.currentChunk) {
      bits.push(`"${String(ctx.currentChunk).slice(0, 42)}…"`);
    } else if (ctx.page === "learn") {
      bits.push(`${ctx.points || 0} poin · ${ctx.sets || 0} set`);
    }
    return bits.join(" · ");
  }

  /* ─────────────────────────── panel ─────────────────────────── */

  function buildPanel() {
    const wrap = document.createElement("div");
    wrap.innerHTML = `
      <div class="aie-backdrop" id="aieBackdrop" hidden></div>
      <aside class="aie-panel" id="aiePanel" role="dialog" aria-modal="true" aria-labelledby="aieTitle" aria-hidden="true">
        <div class="aie-head">
          <span class="aie-avatar" aria-hidden="true">✦</span>
          <div class="aie-id">
            <b id="aieTitle">AIE</b>
            <span id="aieTagline"></span>
          </div>
          <button class="aie-x" id="aieClose" aria-label="tutup AIE">×</button>
        </div>
        <div class="aie-personas" role="tablist" aria-label="persona AIE">
          ${PERSONAS.map((p) => `<button type="button" role="tab" data-persona="${p.key}">${p.label}</button>`).join("")}
        </div>
        <p class="aie-ctx" id="aieCtx" title="konteks yang dibaca AIE saat ini"></p>
        <div class="aie-msgs" id="aieMsgs"></div>
        <div class="aie-quick">
          <button type="button" data-quick="jelaskan soal ini">Jelaskan soal ini</button>
          <button type="button" data-quick="cek">Cek kalimatku</button>
          <button type="button" data-quick="latih">Latih aku topik agreement</button>
          <button type="button" data-quick="cara pakai aplikasi ini">Cara pakai OEL</button>
        </div>
        <form class="aie-form" id="aieForm">
          <textarea id="aieInput" rows="2" placeholder="Tanya AIE… (soal, kalimat, atau cara pakai)" aria-label="pesan untuk AIE"></textarea>
          <button class="aie-send" id="aieSend" type="submit" aria-label="kirim">↑</button>
        </form>
        <p class="aie-foot" id="aieFoot">mode lokal · offline — isi API key di Settings untuk jawaban AI penuh</p>
      </aside>`;
    document.body.appendChild(wrap);
    return wrap;
  }

  function personaMeta() {
    return PERSONAS.find((p) => p.key === state.persona) || PERSONAS[0];
  }

  function syncPersonaUI() {
    const meta = personaMeta();
    $("aieTagline").textContent = meta.tag;
    document.querySelectorAll("[data-persona]").forEach((btn) =>
      btn.classList.toggle("active", btn.dataset.persona === state.persona));
  }

  function addBubble(text, who, isHtml) {
    const box = $("aieMsgs");
    const row = document.createElement("div");
    row.className = `aie-row ${who}`;
    row.innerHTML = `<div class="aie-bubble">${isHtml ? text : formatReply(text)}</div>`;
    box.appendChild(row);
    box.scrollTop = box.scrollHeight;
    return row;
  }

  function greet() {
    if (state.greeted.has(state.persona)) return;
    state.greeted.add(state.persona);
    const meta = personaMeta();
    addBubble(`${meta.greet} ${GREET_EXTRA}`, "aie");
    state.history.push({ role: "assistant", content: meta.greet });
  }

  function refreshContext() {
    $("aieCtx").textContent = "konteks: " + contextLabel(gatherContext());
  }

  function openAie() {
    state.open = true;
    const panel = $("aiePanel");
    $("aieBackdrop").hidden = false;
    panel.classList.add("open");
    panel.setAttribute("aria-hidden", "false");
    document.body.classList.add("modal-open");
    syncPersonaUI();
    refreshContext();
    greet();
    setTimeout(() => $("aieInput").focus(), 120);
  }

  function closeAie() {
    state.open = false;
    const panel = $("aiePanel");
    panel.classList.remove("open");
    panel.setAttribute("aria-hidden", "true");
    $("aieBackdrop").hidden = true;
    document.body.classList.remove("modal-open");
  }

  async function sendAie(rawText) {
    const text = (rawText ?? $("aieInput").value).trim();
    if (!text) return;
    $("aieInput").value = "";
    addBubble(text, "user");
    state.history.push({ role: "user", content: text });
    const typing = addBubble('<span class="aie-dots"><i></i><i></i><i></i></span>', "aie", true);
    const token = localStorage.getItem(TOKEN_KEY);
    try {
      const res = await fetch("/api/aie/chat", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        body: JSON.stringify({
          message: text,
          persona: state.persona,
          context: gatherContext(),
          history: state.history.slice(-7, -1),
        }),
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.detail || `HTTP ${res.status}`);
      typing.querySelector(".aie-bubble").innerHTML = formatReply(body.reply || "…");
      state.history.push({ role: "assistant", content: body.reply || "" });
      if (body.mode === "api") $("aieFoot").textContent = "via API media · persona " + personaMeta().label;
    } catch (error) {
      typing.querySelector(".aie-bubble").innerHTML =
        formatReply(`AIE nggak bisa menjawab sekarang (${error.message}). Coba lagi sebentar ya.`);
    }
    const box = $("aieMsgs");
    box.scrollTop = box.scrollHeight;
  }

  /* ─────────────────────────── launcher ─────────────────────────── */

  function makeLauncher() {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "aie-launcher";
    btn.title = "Tanya AIE — tutor OEL";
    btn.setAttribute("aria-label", "Buka panel AIE");
    btn.innerHTML = "<span class=\"aie-star\" aria-hidden=\"true\">✦</span> AIE";
    btn.addEventListener("click", openAie);
    return btn;
  }

  function addLauncher() {
    const topbar = document.querySelector(".topbar");
    const learnProfile = document.querySelector(".learn-profile");
    if (topbar) {
      const btn = makeLauncher();
      btn.id = "aieLauncher";
      const health = $("health");
      if (health) topbar.insertBefore(btn, health);
      else topbar.appendChild(btn);
      return;
    }
    // Learn 101: satu launcher di header dashboard, satu lagi di kartu
    // login — keduanya membuka panel yang sama, mana pun yang sedang tampil.
    let placed = false;
    if (learnProfile) {
      const btn = makeLauncher();
      const homeLink = learnProfile.querySelector(".logout-link");
      if (homeLink) learnProfile.insertBefore(btn, homeLink);
      else learnProfile.appendChild(btn);
      placed = true;
    }
    const loginCard = document.querySelector(".login-card");
    if (loginCard) {
      const btn = makeLauncher();
      const back = loginCard.querySelector(".login-back");
      if (back) loginCard.insertBefore(btn, back);
      else loginCard.appendChild(btn);
      placed = true;
    }
    if (!placed) document.body.appendChild(makeLauncher());
  }

  function bind() {
    $("aieClose").addEventListener("click", closeAie);
    $("aieBackdrop").addEventListener("click", closeAie);
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && state.open) closeAie();
    });
    document.querySelectorAll("[data-persona]").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (btn.dataset.persona === state.persona) return;
        state.persona = btn.dataset.persona;
        localStorage.setItem(PERSONA_KEY, state.persona);
        state.history = [];
        syncPersonaUI();
        greet();
      });
    });
    document.querySelectorAll("[data-quick]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const kind = btn.dataset.quick;
        if (kind === "cek") {
          $("aieInput").value = "Cek kalimat ini: ";
          $("aieInput").focus();
          return;
        }
        if (kind === "latih") {
          sendAie("Jelaskan subject-verb agreement dengan contoh dan satu latihan singkat");
          return;
        }
        sendAie(kind);
      });
    });
    $("aieForm").addEventListener("submit", (event) => {
      event.preventDefault();
      sendAie();
    });
    $("aieInput").addEventListener("keydown", (event) => {
      if (event.key === "Enter" && !event.shiftKey) {
        event.preventDefault();
        sendAie();
      }
    });
  }

  function init() {
    buildPanel();
    addLauncher();
    bind();
    syncPersonaUI();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }

  window.AIE = { open: openAie, close: closeAie, gatherContext, personas: PERSONAS };
})();
