const $ = (id) => document.getElementById(id);
const conversation = crypto.randomUUID();
const rules = new Map();

/** Crea un elemento. El texto entra siempre como texto, nunca como HTML: lo escribe un modelo. */
function el(tag, { text, on, ...props } = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  if (text !== undefined) node.textContent = text;
  for (const [event, handler] of Object.entries(on ?? {})) node.addEventListener(event, handler);
  node.append(...children.filter(Boolean));
  return node;
}

const dayFormat = new Intl.DateTimeFormat("es-ES", { weekday: "long", day: "numeric", month: "long", timeZone: "Europe/Madrid" });
const hourFormat = new Intl.DateTimeFormat("es-ES", { hour: "2-digit", minute: "2-digit", timeZone: "Europe/Madrid" });
const day = (iso) => dayFormat.format(new Date(iso));
const hour = (iso) => hourFormat.format(new Date(iso));

// ----- Panel -----

function showBookings(bookings) {
  $("bookings").replaceChildren(
    ...bookings.map((b) => el("li", {}, el("strong", { text: b.court }), `${day(b.starts_at)}, ${hour(b.starts_at)}`)),
  );
  $("no-bookings").hidden = bookings.length > 0;
}

function showRules(list) {
  let chapter = "";
  for (const rule of list) {
    if (rule.chapter !== chapter) {
      chapter = rule.chapter;
      $("rules").append(el("h3", { text: chapter }));
    }
    const node = el(
      "article",
      { className: "rule", tabIndex: -1 },
      el("b", { text: rule.number }),
      el("p", {}, el("mark", {}, el("strong", { text: `${rule.title}. ` }), rule.body)),
    );
    rules.set(rule.number, node);
    $("rules").append(node);
  }
}

/** Marca en el reglamento los artículos citados y baja hasta el primero. */
function highlight(numbers) {
  for (const node of rules.values()) node.classList.remove("cited");
  for (const n of numbers) rules.get(n)?.classList.add("cited");
  const first = rules.get(numbers[0]);
  if (!first?.checkVisibility()) return;
  const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
  // Se mueve solo el panel: scrollIntoView movería también la conversación.
  const top = first.offsetTop - $("panel").offsetTop - 96;
  $("panel").scrollTo({ top, behavior: calm ? "auto" : "smooth" });
}

function openRule(number) {
  const panel = $("panel");
  if (matchMedia("(width < 62rem)").matches && !panel.matches(":popover-open")) panel.showPopover();
  highlight([number]);
}

// ----- Mensajes -----

function scrollDown() {
  $("scroll").scrollTo({ top: $("scroll").scrollHeight });
}

/** Convierte las citas [12] en botones y deja el resto como texto. */
function withCitations(text) {
  return text.split(/(\[\d+\])/).map((part, i, parts) => {
    const number = Number(part.match(/^\[(\d+)\]$/)?.[1]);
    if (!number) return part;
    // Unas veces escribe "[26]" y otras "según el artículo [26]". Que no salga "artículo art. 26".
    const label = /art[íi]culos?\s*$/i.test(parts[i - 1] ?? "") ? `${number}` : `art. ${number}`;
    return el("button", { type: "button", className: "cite", text: label, on: { click: () => openRule(number) } });
  });
}

function ticket(proposal) {
  const booking = proposal.action === "book";
  const status = el("p", { role: "status" });
  const decide = async (accept) => {
    yes.disabled = no.disabled = true;
    try {
      const response = await fetch(`/api/propuestas/${proposal.id}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ accept }),
      });
      const data = await response.json();
      status.textContent = data.text ?? data.detail;
      if (data.bookings) showBookings(data.bookings);
    } catch {
      status.textContent = "No hay conexión. Vuelve a probar.";
      yes.disabled = no.disabled = false;
    }
    scrollDown();
  };
  const yes = el("button", { type: "button", className: "yes", text: booking ? "Confirmar reserva" : "Cancelar la reserva", on: { click: () => decide(true) } });
  const no = el("button", { type: "button", text: booking ? "No la quiero" : "Mantenerla", on: { click: () => decide(false) } });
  return el(
    "div",
    { className: "ticket" },
    el("strong", { text: proposal.court }),
    `${day(proposal.starts_at)}, de ${hour(proposal.starts_at)} a ${hour(proposal.ends_at)}`,
    el("div", { className: "ticket-buttons" }, yes, no),
    status,
  );
}

function answer(node, { text, sources, proposal }) {
  node.replaceChildren(el("p", {}, ...withCitations(text)));
  if (proposal) node.append(ticket(proposal));
  if (!sources.length) return;
  const articles = sources.map((r) =>
    el("li", {}, el("details", {}, el("summary", { text: `Artículo ${r.number}. ${r.title}` }), el("p", { text: r.body }))),
  );
  node.append(el("ul", { className: "sources" }, ...articles));
  highlight(sources.map((r) => r.number));
}

/** Lee los eventos que va mandando el servidor (formato Server-Sent Events). */
async function* events(response) {
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) return;
    buffer += value;
    const blocks = buffer.split("\n\n");
    buffer = blocks.pop();
    for (const block of blocks) {
      const [, name, data] = block.match(/^event: (.+)\ndata: (.+)$/s);
      yield [name, JSON.parse(data)];
    }
  }
}

async function ask(message) {
  $("welcome").hidden = true;
  $("send").disabled = true;
  const waiting = el("p", { className: "waiting", text: "Pensando" });
  const reply = el("li", { className: "reply" }, waiting);
  $("messages").append(el("li", { className: "from-me", text: message }), reply);
  scrollDown();

  const fail = (text) => reply.replaceChildren(el("p", { className: "failed", text }));
  try {
    const response = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ conversation, message }),
    });
    if (!response.ok) {
      const { detail } = await response.json().catch(() => ({}));
      fail(typeof detail === "string" ? detail : "No he podido enviar el mensaje. Vuelve a intentarlo.");
    } else {
      for await (const [name, data] of events(response)) {
        if (name === "step") waiting.textContent = data.text;
        else if (name === "answer") answer(reply, data);
        else fail(data.text);
      }
    }
  } catch {
    fail("Se ha cortado la conexión. Vuelve a intentarlo.");
  }
  $("send").disabled = false;
  scrollDown();
}

// ----- Arranque -----

$("composer").addEventListener("submit", (event) => {
  event.preventDefault();
  const message = $("message").value.trim();
  if (!message || $("send").disabled) return;
  $("message").value = "";
  ask(message);
});

$("message").addEventListener("keydown", (event) => {
  if (event.key !== "Enter" || event.shiftKey) return;
  event.preventDefault();
  // Con algunos teclados, Enter solo confirma la palabra que se está escribiendo.
  if (event.isComposing || event.keyCode === 229) return;
  $("composer").requestSubmit();
});

$("examples").addEventListener("click", (event) => {
  const button = event.target.closest("button");
  if (button) ask(button.textContent);
});

const start = await fetch("/api/inicio").then((r) => r.json());
$("community").textContent = start.community;
document.title = `Asistente de ${start.community}`;
$("notice").hidden = start.writes;
showBookings(start.bookings);
showRules(start.rules);
