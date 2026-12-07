// The color switch: System (follow the computer's light or dark setting), Light, or Dark.
// Loaded in <head> without defer, so a chosen scheme is on <html> before the page paints and the
// other scheme never flashes first. The choice is kept in this browser only (localStorage).
(() => {
  const KEY = "lab-theme";
  const CHOICES = ["system", "light", "dark"];
  const root = document.documentElement;
  const media = window.matchMedia("(prefers-color-scheme: dark)");

  let choice = "system";
  try {
    const saved = localStorage.getItem(KEY);
    if (CHOICES.includes(saved)) choice = saved;
  } catch {
    // Storage blocked: the switch still works for this page.
  }

  const apply = () => {
    if (choice === "system") delete root.dataset.theme;
    else root.dataset.theme = choice;
  };
  apply();

  const describe = () => {
    if (choice === "system") return `Showing ${media.matches ? "dark" : "light"}, from your system setting.`;
    return `Showing ${choice}, chosen here.`;
  };

  document.addEventListener("DOMContentLoaded", () => {
    const box = document.querySelector("[data-theme-switch]");
    if (!box) return;
    const status = box.querySelector("[data-theme-status]");
    const update = () => {
      status.textContent = describe();
    };

    for (const input of box.querySelectorAll('input[name="theme"]')) {
      input.checked = input.value === choice;
      input.addEventListener("change", () => {
        choice = input.value;
        try {
          if (choice === "system") localStorage.removeItem(KEY);
          else localStorage.setItem(KEY, choice);
        } catch {
          // Storage blocked: keep the choice for this page only.
        }
        apply();
        update();
      });
    }
    media.addEventListener("change", update);

    update();
    box.hidden = false;
    // Announce later changes, not the first sentence on every page load.
    status.setAttribute("aria-live", "polite");
  });
})();
