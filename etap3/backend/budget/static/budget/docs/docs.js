
(function () {
  "use strict";

  const AUTH_NAME = "jwtAuth";
  const store = {
    get(key) { try { return sessionStorage.getItem(key); } catch (e) { return null; } },
    set(key, value) { try { sessionStorage.setItem(key, value); } catch (e) { /* tryb prywatny */ } },
    clear() { try { sessionStorage.removeItem("budget.token"); sessionStorage.removeItem("budget.user"); } catch (e) { /* */ } },
  };

  const $ = (sel) => document.querySelector(sel);
  const form = $("#login-form");
  const session = $("#session");
  const errorBox = $("#login-error");

  function showError(message) {
    errorBox.textContent = message;
    errorBox.hidden = !message;
  }

  async function api(path, token) {
    const response = await fetch(path, { headers: { Authorization: "Bearer " + token, Accept: "application/json" } });
    if (!response.ok) throw new Error(String(response.status));
    return response.json();
  }

  function authorize(token) {
    ui.preauthorizeApiKey(AUTH_NAME, token);
  }

  async function showSession(token, username) {
    form.hidden = true;
    session.hidden = false;
    $("#session-user").textContent = username;
    const list = $("#households");
    list.innerHTML = "";
    try {
      const data = await api("/api/households/", token);
      for (const h of data.results || []) {
        const li = document.createElement("li");
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "hh";
        btn.title = "Kliknij, aby skopiować identyfikator";
        btn.innerHTML = `<span>${h.name.replace(/[<>&]/g, "")}</span><code>household_id = ${h.id}</code>`;
        btn.addEventListener("click", () => {
          navigator.clipboard && navigator.clipboard.writeText(String(h.id));
          btn.classList.add("copied");
          setTimeout(() => btn.classList.remove("copied"), 1200);
        });
        li.appendChild(btn);
        list.appendChild(li);
      }
      if (!list.children.length) list.innerHTML = '<li class="muted">Brak gospodarstw – utwórz je przez POST /api/households/</li>';
    } catch (e) {
      logout();
      showError("Sesja wygasła. Zaloguj się ponownie.");
    }
  }

  function logout() {
    store.clear();
    try { ui.authActions.logout([AUTH_NAME]); } catch (e) { /* */ }
    session.hidden = true;
    form.hidden = false;
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    showError("");
    const button = form.querySelector("button");
    button.disabled = true;
    const username = form.username.value.trim();
    try {
      const response = await fetch("/api/auth/token/", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({ username, password: form.password.value }),
      });
      const body = await response.json().catch(() => ({}));
      if (!response.ok) {
        showError((body.error && body.error.message) || "Nie udało się zalogować.");
        return;
      }
      store.set("budget.token", body.access);
      store.set("budget.user", username);
      authorize(body.access);
      await showSession(body.access, username);
    } catch (e) {
      showError("Brak połączenia z serwerem.");
    } finally {
      button.disabled = false;
    }
  });

  $("#logout").addEventListener("click", logout);
  const savedToken = store.get("budget.token");
  if (savedToken) {
    authorize(savedToken);
    showSession(savedToken, store.get("budget.user") || "");
  }
  function openOperation(tag, operationId) {
    ui.layoutActions.show(["operations-tag", tag], true);
    ui.layoutActions.show(["operations", tag, operationId], true);
    let tries = 0;
    const timer = setInterval(() => {
      const el = document.getElementById(`operations-${tag}-${operationId}`);
      if (el || ++tries > 30) {
        clearInterval(timer);
        if (!el) return;
        el.scrollIntoView({ behavior: "smooth", block: "start" });
        el.classList.remove("flash");
        void el.offsetWidth;
        el.classList.add("flash");
      }
    }, 60);
  }

  const filterTimer = setInterval(() => {
    const input = document.querySelector(".operation-filter-input");
    if (input) {
      input.placeholder = "Filtruj grupy: transactions, reports, goals…";
      clearInterval(filterTimer);
    }
  }, 100);
  setTimeout(() => clearInterval(filterTimer), 10000);

  document.querySelectorAll(".chip").forEach((chip) => {
    chip.addEventListener("click", () => openOperation(chip.dataset.tag, chip.dataset.op));
  });
})();
