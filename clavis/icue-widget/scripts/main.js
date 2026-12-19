// Client WebSocket du bus CLAVIS (clavis.core.bus.EventBus, cf. clavis/overlay/app.py).
// Pas de plugin iCUE dédié : un widget iCUE est une page web comme une autre, ce script
// ouvre juste une connexion WebSocket locale comme le ferait n'importe quelle page.
//
// Même palette de couleurs par catégorie que l'overlay desktop (clavis/overlay/toast.py,
// _color_for_category) pour rester visuellement cohérent entre les deux surfaces.

const CATEGORY_COLORS = [
  "#5B8CFF", "#FF6B6B", "#4ECDC4", "#FFD166",
  "#C77DFF", "#06D6A0", "#F72585", "#7BDFF2",
];

function colorForCategory(category) {
  let sum = 0;
  for (let i = 0; i < category.length; i += 1) sum += category.charCodeAt(i);
  return CATEGORY_COLORS[sum % CATEGORY_COLORS.length];
}

// Choisie dans le menu "Apparence > iCUE" de l'app CLAVIS (clavis/overlay/app.py) —
// pas de canal de contrôle séparé : la mise en page voyagent sur chaque événement.
const LAYOUTS = ["A", "B", "C"];

// Gris neutre : distingue un contrôle "non assigné" d'une vraie catégorie colorée
// (même logique que clavis/overlay/toast.py, _UNBOUND_COLOR).
const UNBOUND_COLOR = "#8B8F98";

// Rouge : libellé hors-jeu assigné à la main (TeamSpeak, Discord, ARIA...) —
// même logique que clavis/overlay/toast.py, _OUTGAME_COLOR. Le libellé LUI-MÊME
// passe en rouge, pas seulement l'accent.
const OUTGAME_COLOR = "#FF4D4D";

const state = {
  busPort: "8741",
  showDevice: true,
  ttlMs: 3500,
  transparency: 0,
};

let socket = null;
let reconnectDelayMs = 1000;
let reconnectTimer = null;
let ttlTimer = null;

const cardEl = document.getElementById("card");
const labelEl = document.getElementById("label");
const subtitleEl = document.getElementById("subtitle");
const codeEl = document.getElementById("code");
const stackEl = document.getElementById("stack");

const searchToggleEl = document.getElementById("search-toggle");
const searchPanelEl = document.getElementById("search-panel");
const searchInputEl = document.getElementById("search-input");
const searchCloseEl = document.getElementById("search-close");
const searchResultsEl = document.getElementById("search-results");
let searchDebounceTimer = null;

const assignToggleEl = document.getElementById("assign-toggle");
const assignPanelEl = document.getElementById("assign-panel");
const assignInputEl = document.getElementById("assign-input");
const assignSaveEl = document.getElementById("assign-save");
const assignClearEl = document.getElementById("assign-clear");
const assignCloseEl = document.getElementById("assign-close");

// Contrôle physique du dernier événement affiché, uniquement quand il n'a pas
// de binding côté jeu (assignable) — null sinon (bouton "+" masqué).
let lastEditable = null;

function applySettings(settings = {}) {
  const busPortChanged = settings.busPort !== undefined && settings.busPort !== state.busPort;
  Object.assign(state, settings);
  document.documentElement.style.setProperty("--transparency", state.transparency + "%");
  if (busPortChanged || socket === null) {
    connect();
  }
}

function connect() {
  if (socket) {
    socket.onclose = null; // évite un reconnect en double pendant qu'on en ouvre une nouvelle
    socket.close();
  }
  clearTimeout(reconnectTimer);

  const port = parseInt(state.busPort, 10) || 8741;
  try {
    socket = new WebSocket(`ws://127.0.0.1:${port}`);
  } catch (err) {
    scheduleReconnect();
    return;
  }

  socket.onopen = () => {
    reconnectDelayMs = 1000;
  };
  socket.onmessage = (event) => {
    try {
      const payload = JSON.parse(event.data);
      if (payload && payload.cmd === "search_result") {
        renderSearchResults(payload);
      } else if (payload && payload.cmd === "set_label_result") {
        onAssignSaved(payload);
      } else {
        handleEvent(payload);
      }
    } catch (err) {
      // message mal formé : on l'ignore, dégradation propre (cf. méthodologie parsers CLAVIS)
    }
  };
  socket.onclose = scheduleReconnect;
  socket.onerror = () => socket && socket.close();
}

function scheduleReconnect() {
  clearTimeout(reconnectTimer);
  reconnectTimer = setTimeout(connect, reconnectDelayMs);
  reconnectDelayMs = Math.min(reconnectDelayMs * 1.5, 5000);
}

function handleEvent(payload) {
  if (!payload) return;
  const matches = Array.isArray(payload.matches) ? payload.matches : [];
  if (matches.length === 0) return;

  if (LAYOUTS.includes(payload.layout)) {
    cardEl.dataset.layout = payload.layout;
  }

  // Un seul message = un seul appui physique. Plusieurs bindings dans CE
  // message (ex. appui court + maintien sur le même bouton) → empilé. Des
  // appuis distincts arrivent chacun dans leur propre message, jamais empilés.
  if (matches.length > 1) {
    renderStacked(payload, matches);
  } else {
    renderSingle(payload, matches[0]);
  }

  cardEl.classList.remove("waiting");

  clearTimeout(ttlTimer);
  ttlTimer = setTimeout(() => cardEl.classList.add("waiting"), state.ttlMs);
}

function subtitleFor(category, deviceLabel) {
  const parts = [category];
  if (state.showDevice && deviceLabel) parts.push(deviceLabel);
  return parts.filter(Boolean).join(" · ");
}

function accentFor(match) {
  if (match.outgame) return OUTGAME_COLOR;
  if (match.unbound) return UNBOUND_COLOR;
  return colorForCategory(match.category || "");
}

function renderSingle(payload, match) {
  cardEl.classList.remove("stacked");

  const color = accentFor(match);
  document.documentElement.style.setProperty("--accent", color);

  labelEl.textContent = match.label || "";
  labelEl.style.color = match.outgame ? OUTGAME_COLOR : "";
  subtitleEl.textContent = subtitleFor(match.category, payload.device_label);
  codeEl.textContent = payload.control_code || "";

  // Assignation manuelle possible seulement pour un contrôle sans binding
  // côté jeu (non assigné ou déjà hors-jeu) — jamais pour une vraie action SC.
  if (match.unbound || match.outgame) {
    lastEditable = {
      deviceKey: payload.device_key,
      kind: payload.kind,
      index: payload.index,
      direction: payload.direction,
      currentText: match.outgame ? match.label : "",
    };
  } else {
    lastEditable = null;
  }
  updateEditButtonVisibility();
}

function renderStacked(payload, matches) {
  cardEl.classList.add("stacked");
  stackEl.innerHTML = "";
  lastEditable = null; // toujours des vraies actions jeu (jamais éditable)
  updateEditButtonVisibility();

  // Accent global = première correspondance, pour les badges/animations qui
  // lisent --accent en dehors de #stack (ex. #search-toggle au survol).
  document.documentElement.style.setProperty("--accent", accentFor(matches[0]));

  for (const match of matches) {
    const row = document.createElement("div");
    row.className = "stack-row";

    const accent = document.createElement("div");
    accent.className = "row-accent";
    accent.style.background = accentFor(match);

    const text = document.createElement("div");
    text.className = "row-text";
    const label = document.createElement("span");
    label.className = "row-label";
    label.textContent = match.label || "";
    if (match.outgame) label.style.color = OUTGAME_COLOR;
    const meta = document.createElement("span");
    meta.className = "row-meta";
    meta.textContent = subtitleFor(match.category, payload.device_label);
    text.appendChild(label);
    text.appendChild(meta);

    const code = document.createElement("span");
    code.className = "row-code";
    code.textContent = payload.control_code || "";
    code.style.color = accentFor(match);

    row.appendChild(accent);
    row.appendChild(text);
    row.appendChild(code);
    stackEl.appendChild(row);
  }
}

// --- recherche inverse tactile (§7.1 mode 4) -------------------------------
// Nécessite "interactive": true dans manifest.json pour que le tactile atteigne
// le widget. Le bus répond avec {"cmd":"search_result", matches:[...]}
// (clavis/overlay/app.py, handle_search) — pas d'antisèche graphique en P1,
// juste la liste des bindings correspondants.

function openSearch() {
  searchPanelEl.hidden = false;
  searchResultsEl.innerHTML = "";
  searchInputEl.value = "";
  renderSearchHint("Type to search");
  searchInputEl.focus();
}

function closeSearch() {
  searchPanelEl.hidden = true;
  clearTimeout(searchDebounceTimer);
}

function sendSearch(query) {
  if (!socket || socket.readyState !== WebSocket.OPEN) return;
  socket.send(JSON.stringify({ cmd: "search", query }));
}

function renderSearchHint(text) {
  searchResultsEl.innerHTML = "";
  const hint = document.createElement("div");
  hint.className = "search-hint";
  hint.textContent = text;
  searchResultsEl.appendChild(hint);
}

function renderSearchResults(payload) {
  const matches = Array.isArray(payload.matches) ? payload.matches : [];
  searchResultsEl.innerHTML = "";

  if (!payload.query) {
    renderSearchHint("Type to search");
    return;
  }
  if (matches.length === 0) {
    renderSearchHint("No match");
    return;
  }

  for (const match of matches) {
    const row = document.createElement("div");
    row.className = "search-result";

    const text = document.createElement("div");
    text.className = "result-text";
    const label = document.createElement("span");
    label.className = "result-label";
    label.textContent = match.label || "";
    const meta = document.createElement("span");
    meta.className = "result-meta";
    meta.textContent = [match.category, match.device_label].filter(Boolean).join(" · ");
    text.appendChild(label);
    text.appendChild(meta);

    const code = document.createElement("span");
    code.className = "result-code";
    code.textContent = match.control_code || "";

    row.appendChild(text);
    row.appendChild(code);
    searchResultsEl.appendChild(row);
  }
}

searchToggleEl.addEventListener("click", openSearch);
searchCloseEl.addEventListener("click", closeSearch);
searchInputEl.addEventListener("input", () => {
  clearTimeout(searchDebounceTimer);
  const query = searchInputEl.value;
  searchDebounceTimer = setTimeout(() => sendSearch(query), 200);
});

// --- assignation manuelle hors-jeu (bouton "+" en haut à gauche) -----------
// Visible seulement quand le dernier contrôle affiché n'a pas de binding côté
// jeu (§ "Non assigné" ou déjà hors-jeu). Le texte saisi est envoyé à CLAVIS
// (clavis/overlay/app.py, handle_set_label) qui le persiste et l'utilisera
// pour les appuis suivants de ce même contrôle physique.

function updateEditButtonVisibility() {
  assignToggleEl.hidden = lastEditable === null;
}

function openAssign() {
  if (!lastEditable) return;
  assignPanelEl.hidden = false;
  assignInputEl.value = lastEditable.currentText || "";
  assignInputEl.focus();
}

function closeAssign() {
  assignPanelEl.hidden = true;
}

function sendSetLabel(text) {
  if (!lastEditable || !socket || socket.readyState !== WebSocket.OPEN) return;
  socket.send(
    JSON.stringify({
      cmd: "set_label",
      device_key: lastEditable.deviceKey,
      kind: lastEditable.kind,
      index: lastEditable.index,
      direction: lastEditable.direction,
      text,
    })
  );
}

function onAssignSaved(payload) {
  if (!payload.ok) return;
  closeAssign();
  if (!lastEditable) return;
  // Reflet immédiat sans attendre le prochain appui physique.
  const text = payload.text || "";
  lastEditable.currentText = text;
  if (text) {
    labelEl.textContent = text;
    labelEl.style.color = OUTGAME_COLOR;
    document.documentElement.style.setProperty("--accent", OUTGAME_COLOR);
  } else {
    labelEl.textContent = "Non assigné";
    labelEl.style.color = "";
    document.documentElement.style.setProperty("--accent", UNBOUND_COLOR);
  }
}

assignToggleEl.addEventListener("click", openAssign);
assignCloseEl.addEventListener("click", closeAssign);
assignSaveEl.addEventListener("click", () => sendSetLabel(assignInputEl.value.trim()));
assignClearEl.addEventListener("click", () => sendSetLabel(""));

applySettings();
cardEl.classList.add("waiting");
updateEditButtonVisibility();
