// Inlined in the head so direct links and the offline atlas paint in the right theme.
(() => {
  const key = "bleakrock.appearance";
  const system = matchMedia("(prefers-color-scheme: dark)");
  const root = document.documentElement;

  function saved() {
    try { return localStorage.getItem(key); } catch { return null; }
  }

  function apply(value) {
    const mode = ["light", "dark"].includes(value) ? value : "system";
    const theme = mode === "system" ? (system.matches ? "dark" : "light") : mode;
    const changed = root.dataset.theme !== theme;
    root.dataset.appearance = mode;
    root.dataset.theme = theme;
    root.style.colorScheme = theme;
    document.querySelector('meta[name="theme-color"]').content = theme === "dark" ? "#101923" : "#ffffff";
    for (const select of document.querySelectorAll(".appearance select")) {
      select.value = mode;
      select.title = "Appearance · " + select.selectedOptions[0].text;
    }
    if (changed) window.dispatchEvent(new Event("themechange"));
  }

  apply(saved());
  system.addEventListener("change", () => apply(root.dataset.appearance));
  window.addEventListener("storage", event => {
    if (!event.key || event.key === key) apply(saved());
  });
  document.addEventListener("DOMContentLoaded", () => {
    apply(root.dataset.appearance);
    for (const select of document.querySelectorAll(".appearance select")) {
      select.addEventListener("change", () => {
        apply(select.value);
        try { localStorage.setItem(key, select.value); } catch { /* This tab only. */ }
      });
    }
  });
})();
