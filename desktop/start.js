"use strict";
const at = (id) => document.getElementById(id);

window.start.onStatus((status) => {
  document.documentElement.lang = status.language;
  document.documentElement.dir = status.language === "ar" ? "rtl" : "ltr";
  document.body.classList.toggle("failed", status.failed);
  at("title").textContent = status.title;
  at("hint").textContent = status.hint;
  at("detail").textContent = status.detail;
  at("buttons").hidden = !status.failed;
  for (const name of ["retry", "log", "quit"])
    at(name).textContent = status[name];
  if (status.failed) at("retry").focus();
});
for (const name of ["retry", "log", "quit"]) {
  at(name).addEventListener("click", () => window.start.ask(name));
}
window.start.ask("status");
