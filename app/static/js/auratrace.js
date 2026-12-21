/**
 * AURA TRACE Cinematic Frontend Interactions
 * Progressive enhancement: Lucide icons, scroll reveals, subtle hero parallax,
 * password visibility toggles, and Day 5 honest form previews.
 */

document.documentElement.classList.add("aura-js-ready");

document.addEventListener("DOMContentLoaded", () => {
  if (window.lucide && typeof window.lucide.createIcons === "function") {
    window.lucide.createIcons();
  }

  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  // Scroll reveal animations
  const revealItems = document.querySelectorAll(".aura-reveal");
  if (!reducedMotion && "IntersectionObserver" in window && revealItems.length > 0) {
    const observer = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting) {
            entry.target.classList.add("is-visible");
            observer.unobserve(entry.target);
          }
        });
      },
      { threshold: 0.1, rootMargin: "0px 0px -30px 0px" }
    );
    revealItems.forEach((el) => observer.observe(el));
  } else {
    revealItems.forEach((el) => el.classList.add("is-visible"));
  }

  // Gentle parallax depth on hero backdrop
  const parallaxEl = document.querySelector("[data-parallax]");
  if (!reducedMotion && parallaxEl) {
    let ticking = false;
    window.addEventListener(
      "scroll",
      () => {
        if (!ticking) {
          window.requestAnimationFrame(() => {
            const offset = Math.min(window.scrollY * 0.12, 48);
            parallaxEl.style.transform = `translate3d(0, ${offset}px, 0) scale(1.04)`;
            ticking = false;
          });
          ticking = true;
        }
      },
      { passive: true }
    );
  }

  // Show/hide password toggles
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

  // Preview form handlers for Day 5 UI placeholders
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

  // CSP-safe print triggers (avoids inline onclick handlers)
  document.querySelectorAll("[data-print-label]").forEach((btn) => {
    btn.addEventListener("click", () => {
      window.print();
    });
  });
});
