"use strict";
const at = (id) => document.getElementById(id);
let shown = "";

function button({ action, label }, index) {
  const element = document.createElement("button");
  element.type = "button";
  element.textContent = label;
  if (index === 0) element.className = "main";
  element.addEventListener("click", () => window.start.ask(action));
  return element;
}

window.start.onStatus((status) => {
  document.documentElement.lang = status.language;
  document.documentElement.dir = status.language === "ar" ? "rtl" : "ltr";
  document.body.classList.toggle("busy", status.busy);
  at("title").textContent = status.title;
  at("hint").textContent = status.hint;
  at("detail").textContent = status.detail;
  // Not again for the same ones: the chosen button would lose the focus.
  const buttons = JSON.stringify(status.buttons);
  if (buttons === shown) return;
  shown = buttons;
  at("buttons").replaceChildren(...status.buttons.map(button));
  at("buttons").firstChild?.focus();
});
window.start.ask("status");
