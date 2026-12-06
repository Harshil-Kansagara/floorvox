// "Ask FloorVox" on the console: questions from the plant lead or owner, answered by the plant
// head's agent (registered in Gemini Enterprise, deployed on Agent Runtime). Read-only.
const $ = (id) => document.getElementById(id);

function escapeHtml(text) {
  return text.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

// The agent answers in light Markdown: **bold** and "* " or "- " bullets. Escaped first.
export function renderAnswer(text) {
  const inline = (line) => escapeHtml(line).replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
  const html = [];
  let list = [];
  const flush = () => {
    if (list.length) html.push(`<ul class="list-disc pl-5">${list.join("")}</ul>`);
    list = [];
  };
  for (const raw of text.split("\n")) {
    const line = raw.trim();
    const bullet = line.match(/^[*-]\s+(.*)$/);
    if (bullet) {
      list.push(`<li>${inline(bullet[1])}</li>`);
    } else {
      flush();
      if (line) html.push(`<p>${inline(line)}</p>`);
    }
  }
  flush();
  return html.join("");
}

function describeTools(tools) {
  if (!tools.length) return "Answered without looking anything up.";
  const calls = tools.map((t) => {
    const args = Object.entries(t.args || {})
      .filter(([, v]) => v !== "" && v !== null)
      .map(([k, v]) => `${k}=${v}`)
      .join(", ");
    return `${t.name}(${args})`;
  });
  return `Looked up: ${calls.join(" · ")}`;
}

function setStatus(available, location) {
  $("ask-dot").className = `h-2 w-2 rounded-full ${available ? "bg-secondary-container" : "bg-outline"}`;
  $("ask-state").textContent = available
    ? `Gemini Enterprise agent · ${location}`
    : "Agent not deployed here";
  $("ask-send").disabled = !available;
}

async function ask(question) {
  const button = $("ask-send");
  $("ask-answer").classList.remove("hidden");
  $("ask-answer").classList.add("flex");
  $("ask-question").textContent = question;
  $("ask-text").innerHTML = "<p>Looking through the plant's records…</p>";
  $("ask-trace").textContent = "";
  button.disabled = true;
  try {
    const response = await fetch("/api/plant-head/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question }),
    });
    const body = await response.json();
    if (!response.ok) throw new Error(body.detail || `Error ${response.status}`);
    $("ask-text").innerHTML = renderAnswer(body.answer);
    $("ask-trace").textContent = `${describeTools(body.tools)} · ${body.seconds} s`;
  } catch (error) {
    $("ask-text").innerHTML = `<p>${escapeHtml(String(error.message || error))}</p>`;
  } finally {
    button.disabled = false;
  }
}

export async function bindAsk() {
  try {
    const s = await (await fetch("/api/plant-head/status")).json();
    setStatus(s.available, s.location);
  } catch {
    setStatus(false, "");
  }
  $("ask-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const question = $("ask-input").value.trim();
    if (question && !$("ask-send").disabled) ask(question);
  });
  document.querySelectorAll(".ask-suggestion").forEach((chip) =>
    chip.addEventListener("click", () => {
      if ($("ask-send").disabled) return;
      $("ask-input").value = chip.dataset.ask;
      ask(chip.dataset.ask);
    }),
  );
}
