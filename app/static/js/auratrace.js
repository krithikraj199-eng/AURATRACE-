/**
 * AURA TRACE Frontend Interaction Helpers (Day 5)
 * Lightweight progressive enhancements: Lucide icon hydration,
 * password visibility toggles, and UI preview form notices.
 */

document.addEventListener("DOMContentLoaded", () => {
  if (window.lucide && typeof window.lucide.createIcons === "function") {
    window.lucide.createIcons();
  }

  // Show/hide password toggles (Login & Register pages)
  document.querySelectorAll("[data-toggle-password]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const targetId = btn.getAttribute("data-toggle-password");
      const input = document.getElementById(targetId);
      if (!input) return;

      const isPassword = input.getAttribute("type") === "password";
      input.setAttribute("type", isPassword ? "text" : "password");
      btn.setAttribute("aria-pressed", String(isPassword));
      btn.setAttribute("aria-label", isPassword ? "Hide password" : "Show password");

      const labelEl = btn.querySelector("[data-toggle-label]");
      if (labelEl) {
        labelEl.textContent = isPassword ? "Hide" : "Show";
      }
    });
  });

  // Honest Day 5 UI preview handlers for forms pending Day 6+ backend integration
  document.querySelectorAll("[data-preview-form]").forEach((form) => {
    form.addEventListener("submit", (event) => {
      event.preventDefault();
      const noticeId = form.getAttribute("data-preview-notice");
      const notice = noticeId ? document.getElementById(noticeId) : null;
      if (notice) {
        notice.classList.remove("d-none");
        notice.focus();
      }
    });
  });
});
