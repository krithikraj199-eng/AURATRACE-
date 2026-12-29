/**
 * AURA TRACE Cinematic Frontend Interactions
 * Progressive enhancement: Lucide icons, scroll reveals, subtle hero parallax,
 * password visibility toggles, and CSP-safe print controls.
 */

document.documentElement.classList.add("aura-js-ready");

document.addEventListener("DOMContentLoaded", () => {
  if (window.lucide && typeof window.lucide.createIcons === "function") {
    window.lucide.createIcons();
  }

  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  const syncTabVisibilityClass = () => {
    document.documentElement.classList.toggle("aura-tab-hidden", Boolean(document.hidden));
  };
  syncTabVisibilityClass();
  document.addEventListener("visibilitychange", syncTabVisibilityClass);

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

  // Gentle parallax depth on hero backdrop + layered pointer parallax & herb inspection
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

  const heroFrame = document.querySelector(".aura-hero-frame");
  const heroComposition = document.querySelector("[data-hero-composition]");
  if (heroComposition) {
    const layers = Array.from(heroComposition.querySelectorAll("[data-depth]"));
    const herbButtons = Array.from(heroComposition.querySelectorAll("[data-herb-item]"));
    const constellationNodes = Array.from(heroComposition.querySelectorAll("[data-constellation-node]"));
    const constellationTraces = Array.from(heroComposition.querySelectorAll("[data-trace-herb]"));
    const tooltip = document.getElementById("auraHeroHerbTooltip");
    const tipCommon = tooltip ? tooltip.querySelector("[data-tooltip-common]") : null;
    const tipBotanical = tooltip ? tooltip.querySelector("[data-tooltip-botanical]") : null;
    const tipPart = tooltip ? tooltip.querySelector("[data-tooltip-part]") : null;
    let lockedHerbBtn = null;

    const findHerbBtnForNode = (node) => {
      const targetId = node.getAttribute("data-herb-target-id");
      if (targetId) {
        const byId = document.getElementById(targetId);
        if (byId) return byId;
      }
      const targetName = node.getAttribute("data-herb-target");
      return herbButtons.find((item) => item.getAttribute("data-herb-name") === targetName) || null;
    };

    const syncConstellationState = (activeHerbName) => {
      constellationNodes.forEach((node) => {
        const isMatch = Boolean(activeHerbName) && node.getAttribute("data-herb-target") === activeHerbName;
        node.classList.toggle("is-active", isMatch);
        node.setAttribute("aria-pressed", String(isMatch));
      });
      constellationTraces.forEach((trace) => {
        const isMatch = Boolean(activeHerbName) && trace.getAttribute("data-trace-herb") === activeHerbName;
        trace.classList.toggle("is-active", isMatch);
      });
    };

    const showHerbInfo = (btn, lock = false) => {
      if (!btn || !tooltip) return;
      if (lock) {
        lockedHerbBtn = btn;
      }
      herbButtons.forEach((item) => {
        const layer = item.closest(".aura-hero-layer");
        if (layer) {
          layer.classList.toggle("is-active", item === btn);
        }
        item.setAttribute("aria-pressed", String(item === btn));
      });
      syncConstellationState(btn.getAttribute("data-herb-name") || "");
      heroComposition.classList.add("is-inspecting");
      if (tipCommon) tipCommon.textContent = btn.getAttribute("data-herb-name") || "";
      if (tipBotanical) tipBotanical.textContent = btn.getAttribute("data-botanical-name") || "";
      if (tipPart) tipPart.textContent = btn.getAttribute("data-herb-part") || "";
      tooltip.hidden = false;
      window.requestAnimationFrame(() => {
        tooltip.classList.add("is-visible");
      });
    };

    const clearHerbInfo = (force = false) => {
      if (!force && lockedHerbBtn) return;
      lockedHerbBtn = null;
      herbButtons.forEach((item) => {
        const layer = item.closest(".aura-hero-layer");
        if (layer) layer.classList.remove("is-active");
        item.setAttribute("aria-pressed", "false");
      });
      syncConstellationState("");
      heroComposition.classList.remove("is-inspecting");
      if (tooltip) {
        tooltip.classList.remove("is-visible");
        tooltip.hidden = true;
      }
    };

    constellationNodes.forEach((node) => {
      node.setAttribute("aria-pressed", "false");
      node.addEventListener("pointerenter", (ev) => {
        if (ev.pointerType === "mouse") {
          const btn = findHerbBtnForNode(node);
          if (btn) showHerbInfo(btn, false);
        }
      });
      node.addEventListener("pointerleave", (ev) => {
        if (ev.pointerType === "mouse" && !lockedHerbBtn) {
          clearHerbInfo(false);
        }
      });
      node.addEventListener("focus", () => {
        const btn = findHerbBtnForNode(node);
        if (btn) showHerbInfo(btn, false);
      });
      node.addEventListener("blur", () => {
        if (!lockedHerbBtn) {
          clearHerbInfo(false);
        }
      });
      node.addEventListener("click", (ev) => {
        ev.stopPropagation();
        const btn = findHerbBtnForNode(node);
        if (!btn) return;
        if (lockedHerbBtn === btn) {
          clearHerbInfo(true);
        } else {
          showHerbInfo(btn, true);
        }
      });
    });

    herbButtons.forEach((btn) => {
      btn.setAttribute("aria-pressed", "false");
      btn.addEventListener("pointerenter", (ev) => {
        if (ev.pointerType === "mouse") {
          showHerbInfo(btn, false);
        }
      });
      btn.addEventListener("pointerleave", (ev) => {
        if (ev.pointerType === "mouse" && !lockedHerbBtn) {
          clearHerbInfo(false);
        }
      });
      btn.addEventListener("focus", () => {
        showHerbInfo(btn, false);
      });
      btn.addEventListener("blur", () => {
        if (!lockedHerbBtn) {
          clearHerbInfo(false);
        }
      });
      btn.addEventListener("click", (ev) => {
        ev.stopPropagation();
        if (lockedHerbBtn === btn) {
          clearHerbInfo(true);
        } else {
          showHerbInfo(btn, true);
        }
      });
    });

    document.addEventListener("click", (ev) => {
      if (!heroComposition.contains(ev.target)) {
        clearHerbInfo(true);
      }
    });

    document.addEventListener("keydown", (ev) => {
      if (ev.key === "Escape") {
        clearHerbInfo(true);
      }
    });

    // Smooth pointer-responsive parallax across depth layers (desktop fine pointers)
    const finePointer = window.matchMedia("(pointer: fine)").matches;
    const heroDeckOwner = heroComposition.closest("[data-home-deck]");
    const heroSlideOwner = heroComposition.closest("[data-home-slide]");
    let isHeroSlideActive = !heroSlideOwner || heroSlideOwner.classList.contains("is-active");
    if (!reducedMotion && finePointer && heroFrame && layers.length > 0) {
      let targetX = 0;
      let targetY = 0;
      let currentX = 0;
      let currentY = 0;
      let rafId = null;

      const stopParallaxLoop = () => {
        if (rafId) {
          window.cancelAnimationFrame(rafId);
          rafId = null;
        }
      };

      const animateParallax = () => {
        if (document.hidden || !isHeroSlideActive) {
          rafId = null;
          return;
        }
        currentX += (targetX - currentX) * 0.09;
        currentY += (targetY - currentY) * 0.09;
        layers.forEach((layer) => {
          const depth = parseFloat(layer.getAttribute("data-depth") || "0.5");
          layer.style.setProperty("--aura-px", `${(currentX * depth).toFixed(2)}px`);
          layer.style.setProperty("--aura-py", `${(currentY * depth).toFixed(2)}px`);
        });
        if (Math.abs(targetX - currentX) > 0.06 || Math.abs(targetY - currentY) > 0.06) {
          rafId = window.requestAnimationFrame(animateParallax);
        } else {
          rafId = null;
        }
      };

      const startLoop = () => {
        if (!rafId && !document.hidden && isHeroSlideActive) {
          rafId = window.requestAnimationFrame(animateParallax);
        }
      };

      if (heroDeckOwner && heroSlideOwner) {
        const heroSlideIdx = Number(heroSlideOwner.getAttribute("data-home-slide"));
        heroDeckOwner.addEventListener("aura:deckchange", (ev) => {
          const activeIdx = ev.detail && typeof ev.detail.index === "number" ? ev.detail.index : 0;
          isHeroSlideActive = activeIdx === heroSlideIdx;
          if (!isHeroSlideActive) {
            stopParallaxLoop();
          }
        });
      }

      document.addEventListener("visibilitychange", () => {
        if (document.hidden) {
          stopParallaxLoop();
        }
      });

      heroFrame.addEventListener(
        "pointermove",
        (ev) => {
          if (document.hidden || !isHeroSlideActive) return;
          if (ev.pointerType && ev.pointerType !== "mouse") return;
          const rect = heroFrame.getBoundingClientRect();
          const normX = ((ev.clientX - rect.left) / rect.width - 0.5) * 2;
          const normY = ((ev.clientY - rect.top) / rect.height - 0.5) * 2;
          targetX = Math.max(-1, Math.min(1, normX)) * 16;
          targetY = Math.max(-1, Math.min(1, normY)) * 12;
          startLoop();
        },
        { passive: true }
      );

      heroFrame.addEventListener("pointerleave", () => {
        targetX = 0;
        targetY = 0;
        startLoop();
      });
    }
  }

  // Section 02: Infinite 3D Curved Botanical Showcase (Left -> Right)
  const carouselStage = document.querySelector("[data-botanical-carousel]");
  if (carouselStage) {
    const carousel3d = carouselStage.querySelector("[data-carousel-3d]");
    const carouselBg = carouselStage.querySelector("[data-carousel-bg]");
    const farItems = Array.from(carouselStage.querySelectorAll('[data-c-layer="far"]'));
    const mainItems = Array.from(carouselStage.querySelectorAll('[data-c-layer="main"]'));
    const cTooltip = document.getElementById("auraCarouselTooltip");
    const cCommon = cTooltip ? cTooltip.querySelector("[data-c-tip-common]") : null;
    const cBotanical = cTooltip ? cTooltip.querySelector("[data-c-tip-botanical]") : null;
    const cNote = cTooltip ? cTooltip.querySelector("[data-c-tip-note]") : null;

    const SPAN = 1.44; // u sweeps [-0.22 .. 1.22] smoothly without visible resets
    const BASE_SPEED = 0.056; // phase units / sec left-to-right
    const FAR_FACTOR = 0.56;

    let orbitTime = 0;
    let timeScale = 1;
    let targetTimeScale = 1;
    let lastTs = null;
    let rafId = null;
    let isVisible = true;
    let isSlideActive = true;
    let isInspecting = false;
    let lockedItem = null;

    const deckOwner = carouselStage.closest("[data-home-deck]");
    const slideOwner = carouselStage.closest("[data-home-slide]");
    if (deckOwner && slideOwner) {
      isSlideActive = slideOwner.classList.contains("is-active");
    }

    // Cursor parallax state
    let pointerTargetX = 0;
    let pointerTargetY = 0;
    let pointerCurX = 0;
    let pointerCurY = 0;

    const showSpecTooltip = (btn, lock = false) => {
      if (!btn || !cTooltip) return;
      if (lock) {
        lockedItem = btn;
      }
      isInspecting = true;
      targetTimeScale = 0.14;
      carouselStage.classList.add("is-inspecting");
      mainItems.forEach((item) => {
        const active = item === btn;
        item.classList.toggle("is-active", active);
        item.setAttribute("aria-pressed", String(active));
      });
      if (cCommon) cCommon.textContent = btn.getAttribute("data-herb-name") || "";
      if (cBotanical) cBotanical.textContent = btn.getAttribute("data-botanical-name") || "";
      if (cNote) cNote.textContent = btn.getAttribute("data-herb-note") || "";
      cTooltip.hidden = false;
      window.requestAnimationFrame(() => cTooltip.classList.add("is-visible"));
    };

    const clearSpecTooltip = (force = false) => {
      if (!force && lockedItem) return;
      lockedItem = null;
      isInspecting = false;
      targetTimeScale = 1;
      carouselStage.classList.remove("is-inspecting");
      mainItems.forEach((item) => {
        item.classList.remove("is-active");
        item.setAttribute("aria-pressed", "false");
      });
      if (cTooltip) {
        cTooltip.classList.remove("is-visible");
        cTooltip.hidden = true;
      }
    };

    mainItems.forEach((btn) => {
      btn.setAttribute("aria-pressed", "false");
      btn.addEventListener("pointerenter", (ev) => {
        if (ev.pointerType === "mouse") showSpecTooltip(btn, false);
      });
      btn.addEventListener("pointerleave", (ev) => {
        if (ev.pointerType === "mouse" && !lockedItem) clearSpecTooltip(false);
      });
      btn.addEventListener("focus", () => showSpecTooltip(btn, false));
      btn.addEventListener("blur", () => {
        if (!lockedItem) clearSpecTooltip(false);
      });
      btn.addEventListener("click", (ev) => {
        ev.stopPropagation();
        if (lockedItem === btn) {
          clearSpecTooltip(true);
        } else {
          showSpecTooltip(btn, true);
        }
      });
    });

    document.addEventListener("click", (ev) => {
      if (!carouselStage.contains(ev.target)) clearSpecTooltip(true);
    });

    document.addEventListener("keydown", (ev) => {
      if (ev.key === "Escape") clearSpecTooltip(true);
    });

    const renderCarouselFrame = (tSec, staticMode = false) => {
      const stageW = carouselStage.clientWidth || 560;
      const stageH = carouselStage.clientHeight || 420;

      // Interpolate cursor 3D perspective & backdrop drift
      pointerCurX += (pointerTargetX - pointerCurX) * 0.1;
      pointerCurY += (pointerTargetY - pointerCurY) * 0.1;
      if (carousel3d) {
        carousel3d.style.setProperty("--c-tilt-y", `${(pointerCurX * 4.2).toFixed(2)}deg`);
        carousel3d.style.setProperty("--c-tilt-x", `${(-pointerCurY * 3.2).toFixed(2)}deg`);
      }
      if (carouselBg) {
        carouselBg.style.setProperty("--c-bg-x", `${(-pointerCurX * 10).toFixed(2)}px`);
        carouselBg.style.setProperty("--c-bg-y", `${(-pointerCurY * 7).toFixed(2)}px`);
      }

      // Render slower distant depth items
      farItems.forEach((el) => {
        const base = parseFloat(el.getAttribute("data-c-phase") || "0");
        const bobSeed = parseFloat(el.getAttribute("data-c-bob") || "0");
        const raw = (base + tSec * BASE_SPEED * FAR_FACTOR) % SPAN;
        const u = (raw < 0 ? raw + SPAN : raw) - 0.22; // [-0.22, 1.22] left-to-right
        const d = (u - 0.5) * 2;
        const arc = Math.cos(Math.max(-1.25, Math.min(1.25, d)) * Math.PI * 0.42);
        const xPx = u * stageW + pointerCurX * 8;
        const floatY = staticMode ? 0 : Math.sin(tSec * 1.15 + bobSeed) * 6;
        const yPx = -stageH * 0.16 + (1 - arc) * 16 + floatY + pointerCurY * 6;
        const scale = 0.46 + 0.22 * arc;
        const zPx = -120 + 45 * arc;
        const rotZ = d * 5 + (staticMode ? 0 : Math.sin(tSec * 0.7 + bobSeed) * 3);
        const leftFarFade = Math.min(1, Math.max(0, (u + 0.14) / 0.16));
        const rightFarFade = Math.min(1, Math.max(0, (1.14 - u) / 0.16));
        const alpha = (0.72 * leftFarFade * rightFarFade).toFixed(3);

        el.style.transform = `perspective(960px) translate3d(${xPx.toFixed(1)}px, calc(-50% + ${yPx.toFixed(1)}px), ${zPx.toFixed(1)}px) translateX(-50%) scale(${scale.toFixed(3)}) rotateZ(${rotZ.toFixed(2)}deg)`;
        el.style.zIndex = String(4 + Math.round(arc * 6));
        el.style.opacity = alpha;
      });

      // Render primary curved 3D showcase specimens (left -> right)
      mainItems.forEach((el, idx) => {
        const base = parseFloat(el.getAttribute("data-c-phase") || "0");
        const bobSeed = parseFloat(el.getAttribute("data-c-bob") || "0");
        const baseTilt = parseFloat(el.getAttribute("data-c-tilt") || "0");
        const depthBias = parseFloat(el.getAttribute("data-c-depth-bias") || "0");
        const raw = (base + tSec * BASE_SPEED) % SPAN;
        const u = (raw < 0 ? raw + SPAN : raw) - 0.22; // [-0.22, 1.22] left-to-right
        const d = (u - 0.5) * 2; // centered at 0
        const clamped = Math.max(-1.28, Math.min(1.28, d));
        const arc = Math.cos(clamped * Math.PI * 0.42); // ~1.0 center, ~0.18 outer edges

        const xPx = u * stageW + pointerCurX * (16 + depthBias * 0.18);
        const bobY = staticMode ? 0 : Math.sin(tSec * 1.45 + bobSeed) * (el.classList.contains("aura-c-bottle") ? 5.5 : 8.5);
        const waveOffsetY = idx % 2 === 0 ? -stageH * 0.025 : stageH * 0.065;
        const curveDropY = (1 - arc) * -14;
        const yPx = waveOffsetY + curveDropY + bobY + pointerCurY * 10;

        const scale = 0.62 + 0.52 * arc;
        const zPx = -75 + 145 * arc + depthBias;
        const rotY = -d * 14;
        const rotZ = baseTilt + (staticMode ? 0 : Math.sin(tSec * 0.95 + bobSeed) * 2.8);

        // Smooth fade only outside visible borders so items glide cleanly with zero hard pops
        const leftFade = Math.min(1, Math.max(0, (u + 0.14) / 0.14));
        const rightFade = Math.min(1, Math.max(0, (1.14 - u) / 0.14));
        const alpha = (leftFade * rightFade).toFixed(3);

        el.style.transform = `perspective(960px) translate3d(${xPx.toFixed(1)}px, calc(-50% + ${yPx.toFixed(1)}px), ${zPx.toFixed(1)}px) translateX(-50%) rotateY(${rotY.toFixed(2)}deg) rotateZ(${rotZ.toFixed(2)}deg) scale(${scale.toFixed(3)})`;
        el.style.zIndex = el.classList.contains("is-active") ? "55" : String(15 + Math.round(arc * 32));
        el.style.opacity = alpha;
      });
    };

    const tickCarousel = (ts) => {
      if (!isVisible || !isSlideActive || document.hidden || reducedMotion) {
        rafId = null;
        return;
      }
      if (lastTs !== null) {
        const dt = Math.min(0.05, (ts - lastTs) / 1000);
        timeScale += (targetTimeScale - timeScale) * 0.08;
        orbitTime += dt * timeScale;
      }
      lastTs = ts;
      renderCarouselFrame(orbitTime, false);
      rafId = window.requestAnimationFrame(tickCarousel);
    };

    const startCarousel = () => {
      if (reducedMotion) {
        renderCarouselFrame(2.4, true);
        return;
      }
      if (!rafId && isVisible && isSlideActive && !document.hidden) {
        lastTs = null;
        rafId = window.requestAnimationFrame(tickCarousel);
      }
    };

    const stopCarousel = () => {
      if (rafId) {
        window.cancelAnimationFrame(rafId);
        rafId = null;
      }
      lastTs = null;
    };

    if (deckOwner && slideOwner) {
      renderCarouselFrame(0.2, true);
      deckOwner.addEventListener("aura:deckchange", (ev) => {
        const activeIdx = ev.detail && typeof ev.detail.index === "number" ? ev.detail.index : 0;
        isSlideActive = Number(slideOwner.getAttribute("data-home-slide")) === activeIdx;
        if (isSlideActive && isVisible) startCarousel();
        else stopCarousel();
      });
    }

    // Pause automatically when scrolled off-screen or browser tab is hidden
    if ("IntersectionObserver" in window) {
      const cObserver = new IntersectionObserver(
        (entries) => {
          entries.forEach((entry) => {
            isVisible = entry.isIntersecting;
            if (isVisible) startCarousel();
            else stopCarousel();
          });
        },
        { threshold: 0.05 }
      );
      cObserver.observe(carouselStage);
    }

    document.addEventListener("visibilitychange", () => {
      if (document.hidden) stopCarousel();
      else if (isVisible) startCarousel();
    });

    if (window.matchMedia("(pointer: fine)").matches) {
      carouselStage.addEventListener(
        "pointermove",
        (ev) => {
          if (document.hidden || !isSlideActive) return;
          if (ev.pointerType && ev.pointerType !== "mouse") return;
          const r = carouselStage.getBoundingClientRect();
          pointerTargetX = Math.max(-1, Math.min(1, ((ev.clientX - r.left) / r.width - 0.5) * 2));
          pointerTargetY = Math.max(-1, Math.min(1, ((ev.clientY - r.top) / r.height - 0.5) * 2));
          if (reducedMotion) renderCarouselFrame(2.4, true);
        },
        { passive: true }
      );

      carouselStage.addEventListener("pointerleave", () => {
        pointerTargetX = 0;
        pointerTargetY = 0;
        if (!isInspecting) targetTimeScale = 1;
        if (reducedMotion) renderCarouselFrame(2.4, true);
      });
    }

    startCarousel();
  }

  // Homepage 3D Stacked Slide Deck Navigation (Homepage Exclusive)
  const homeDeck = document.querySelector("[data-home-deck]");
  if (homeDeck) {
    const viewport = homeDeck.querySelector("[data-deck-viewport]");
    const slides = Array.from(homeDeck.querySelectorAll("[data-home-slide]"));
    const dots = Array.from(homeDeck.querySelectorAll("[data-deck-dot]"));
    const prevBtn = homeDeck.querySelector("[data-deck-prev]");
    const nextBtn = homeDeck.querySelector("[data-deck-next]");
    const counterEl = homeDeck.querySelector("[data-deck-counter]");
    const titleEl = homeDeck.querySelector("[data-deck-title]");
    const progressEl = homeDeck.querySelector("[data-deck-progress]");

    const totalSlides = slides.length;
    let activeIndex = 0;
    let heightRafId = null;
    let settleTimerId = null;

    const syncDeckViewportHeight = () => {
      if (!viewport) return;
      const currentSlide = slides[activeIndex];
      if (!currentSlide) return;

      const prevHeight = currentSlide.style.height;
      const prevMinHeight = currentSlide.style.minHeight;
      currentSlide.style.minHeight = "0px";
      currentSlide.style.height = "auto";
      const naturalHeight = Math.max(
        Math.ceil(currentSlide.scrollHeight),
        Math.ceil(currentSlide.offsetHeight)
      );
      currentSlide.style.height = prevHeight;
      currentSlide.style.minHeight = prevMinHeight;

      const minCss = parseFloat(window.getComputedStyle(viewport).minHeight) || 0;
      const targetHeight = Math.max(minCss, naturalHeight);
      if (targetHeight > 0) {
        viewport.style.height = `${targetHeight}px`;
      }
    };

    const scheduleHeightSync = () => {
      if (heightRafId) return;
      heightRafId = window.requestAnimationFrame(() => {
        heightRafId = null;
        syncDeckViewportHeight();
      });
    };

    const applySlideTransforms = (progress = 0) => {
      if (settleTimerId) {
        window.clearTimeout(settleTimerId);
        settleTimerId = null;
      }

      if (reducedMotion) {
        slides.forEach((slide, idx) => {
          const isCurrent = idx === activeIndex;
          slide.style.visibility = isCurrent ? "visible" : "hidden";
          slide.style.transform = "translate3d(0, 0, 0)";
          slide.style.opacity = isCurrent ? "1" : "0";
          slide.style.zIndex = isCurrent ? "30" : "1";
          slide.style.pointerEvents = isCurrent ? "auto" : "none";
        });
        return;
      }

      slides.forEach((slide, idx) => {
        if (
          (activeIndex === 0 && progress > 0 && idx === 0) ||
          (activeIndex === totalSlides - 1 && progress < 0 && idx === totalSlides - 1)
        ) {
          slide.style.visibility = "visible";
          slide.style.transform = `perspective(1600px) translate3d(${(progress * 32).toFixed(2)}%, 0px, 0px) rotateY(${(progress * 9).toFixed(2)}deg) scale(1)`;
          slide.style.opacity = "1";
          slide.style.zIndex = "30";
          slide.style.pointerEvents = "auto";
          return;
        }

        const u = idx - activeIndex + progress;
        if (u < 0) {
          const t = Math.min(1.15, -u);
          const txPct = (-t * 106).toFixed(2);
          const tyPx = (-t * 14).toFixed(2);
          const tzPx = (t * 72).toFixed(2);
          const rotY = (-t * 20).toFixed(2);
          const rotZ = (-t * 5.5).toFixed(2);
          const scale = (1 - t * 0.06).toFixed(4);
          const alpha = t <= 0.45 ? 1 : Math.max(0, 1 - (t - 0.45) / 0.55);

          if (progress !== 0 || idx >= activeIndex - 1 || alpha > 0.01) {
            slide.style.visibility = "visible";
          }
          slide.style.transform = `perspective(1600px) translate3d(${txPct}%, ${tyPx}px, ${tzPx}px) rotateY(${rotY}deg) rotateZ(${rotZ}deg) scale(${scale})`;
          slide.style.opacity = alpha.toFixed(3);
          slide.style.zIndex = String(40 - Math.min(8, Math.round(t * 4)));
          slide.style.pointerEvents = idx === activeIndex && Math.abs(progress) < 0.25 ? "auto" : "none";
        } else {
          const depth = Math.min(u, 3.6);
          const tyPx = (depth * 15).toFixed(2);
          const tzPx = (-depth * 68).toFixed(2);
          const rotX = (-depth * 1.4).toFixed(2);
          const scale = (1 - depth * 0.036).toFixed(4);
          const alpha =
            depth <= 2.2
              ? 1 - depth * 0.11
              : Math.max(0, 0.758 * (1 - (depth - 2.2) / 1.1));

          slide.style.visibility = alpha > 0.01 || progress !== 0 ? "visible" : "hidden";
          slide.style.transform = `perspective(1600px) translate3d(0%, ${tyPx}px, ${tzPx}px) rotateX(${rotX}deg) scale(${scale})`;
          slide.style.opacity = alpha.toFixed(3);
          slide.style.zIndex = String(Math.max(4, Math.round(30 - depth * 6)));
          slide.style.pointerEvents = idx === activeIndex && Math.abs(progress) < 0.25 ? "auto" : "none";
        }
      });

      if (progress === 0) {
        settleTimerId = window.setTimeout(() => {
          settleTimerId = null;
          slides.forEach((slide) => {
            if (parseFloat(slide.style.opacity || "1") <= 0.01) {
              slide.style.visibility = "hidden";
            }
          });
        }, 740);
      }
    };

    const updateDeckControls = () => {
      const currentSlide = slides[activeIndex];
      const slideTitle = currentSlide ? currentSlide.getAttribute("data-slide-title") || "" : "";
      if (counterEl) {
        counterEl.textContent = `${String(activeIndex + 1).padStart(2, "0")} / ${String(totalSlides).padStart(2, "0")}`;
      }
      if (titleEl) {
        titleEl.textContent = slideTitle;
      }
      if (progressEl && totalSlides > 0) {
        progressEl.style.width = `${(((activeIndex + 1) / totalSlides) * 100).toFixed(4)}%`;
      }
      if (prevBtn) {
        prevBtn.disabled = activeIndex <= 0;
      }
      if (nextBtn) {
        nextBtn.disabled = activeIndex >= totalSlides - 1;
      }
      dots.forEach((dot, idx) => {
        const isCurrent = idx === activeIndex;
        dot.classList.toggle("is-active", isCurrent);
        dot.setAttribute("aria-selected", String(isCurrent));
      });
      slides.forEach((slide, idx) => {
        const isCurrent = idx === activeIndex;
        slide.classList.toggle("is-active", isCurrent);
        slide.classList.toggle("is-stacked-behind", idx > activeIndex);
        slide.setAttribute("aria-hidden", String(!isCurrent));
        if ("inert" in slide) {
          slide.inert = !isCurrent;
        }
      });

      syncDeckViewportHeight();

      homeDeck.dispatchEvent(
        new CustomEvent("aura:deckchange", { detail: { index: activeIndex } })
      );
    };

    const goToSlide = (targetIdx) => {
      const clamped = Math.max(0, Math.min(totalSlides - 1, targetIdx));
      if (clamped !== activeIndex) {
        activeIndex = clamped;
        updateDeckControls();
      }
      applySlideTransforms(0);
    };

    if (prevBtn) {
      prevBtn.addEventListener("click", () => goToSlide(activeIndex - 1));
    }
    if (nextBtn) {
      nextBtn.addEventListener("click", () => goToSlide(activeIndex + 1));
    }

    dots.forEach((dot) => {
      dot.addEventListener("click", () => {
        const targetIdx = parseInt(dot.getAttribute("data-deck-dot") || "0", 10);
        if (!Number.isNaN(targetIdx)) {
          goToSlide(targetIdx);
        }
      });
    });

    // Keyboard Left / Right navigation (ignored inside form inputs)
    document.addEventListener("keydown", (ev) => {
      if (ev.defaultPrevented || ev.ctrlKey || ev.metaKey || ev.altKey) return;
      const tgt = ev.target;
      if (tgt && typeof tgt.closest === "function" && tgt.closest("input, textarea, select, [contenteditable='true']")) {
        return;
      }
      if (ev.key === "ArrowRight") {
        ev.preventDefault();
        goToSlide(activeIndex + 1);
      } else if (ev.key === "ArrowLeft") {
        ev.preventDefault();
        goToSlide(activeIndex - 1);
      } else if (ev.key === "Home") {
        ev.preventDefault();
        goToSlide(0);
      } else if (ev.key === "End") {
        ev.preventDefault();
        goToSlide(slides.length - 1);
      }
    });

    // Real-time mouse drag & touchscreen swipe (Pointer Events)
    if (viewport) {
      let activePointerId = null;
      let dragStartX = 0;
      let dragStartY = 0;
      let dragStartTime = 0;
      let draggingHorizontal = false;
      let lastDx = 0;

      viewport.addEventListener("pointerdown", (ev) => {
        if (!ev.isPrimary) return;
        if (ev.pointerType === "mouse" && ev.button !== 0) return;
        const tgt = ev.target;
        if (
          tgt &&
          typeof tgt.closest === "function" &&
          tgt.closest("a, button, input, textarea, select, label, [data-herb-item], [data-c-layer='main']")
        ) {
          return;
        }
        activePointerId = ev.pointerId;
        dragStartX = ev.clientX;
        dragStartY = ev.clientY;
        dragStartTime = performance.now();
        draggingHorizontal = false;
        lastDx = 0;
      });

      viewport.addEventListener("pointermove", (ev) => {
        if (ev.pointerId !== activePointerId) return;
        const dx = ev.clientX - dragStartX;
        const dy = ev.clientY - dragStartY;

        if (!draggingHorizontal) {
          if (Math.abs(dy) > 12 && Math.abs(dy) > Math.abs(dx)) {
            activePointerId = null;
            return;
          }
          if (Math.abs(dx) > 10 && Math.abs(dx) > Math.abs(dy) * 1.1) {
            draggingHorizontal = true;
            viewport.classList.add("is-dragging");
            if (window.getSelection) {
              const sel = window.getSelection();
              if (sel && sel.removeAllRanges) sel.removeAllRanges();
            }
            try {
              viewport.setPointerCapture(ev.pointerId);
            } catch (_) {
              // Ignore if capture is unsupported
            }
          }
        }

        if (draggingHorizontal) {
          lastDx = dx;
          const width = viewport.clientWidth || 800;
          const rawProgress = Math.max(-1, Math.min(1, dx / (width * 0.72)));
          const atLeadingEdge = activeIndex === 0 && rawProgress > 0;
          const atTrailingEdge = activeIndex === totalSlides - 1 && rawProgress < 0;
          const progress = atLeadingEdge || atTrailingEdge ? rawProgress * 0.22 : rawProgress;
          applySlideTransforms(progress);
        }
      });

      const finishPointerDrag = (ev) => {
        if (ev.pointerId !== activePointerId) return;
        const wasHorizontal = draggingHorizontal;
        const dx = lastDx;
        const elapsed = Math.max(1, performance.now() - dragStartTime);
        const velocity = dx / elapsed;

        activePointerId = null;
        draggingHorizontal = false;
        lastDx = 0;

        if (wasHorizontal) {
          viewport.classList.remove("is-dragging");
          try {
            if (viewport.hasPointerCapture && viewport.hasPointerCapture(ev.pointerId)) {
              viewport.releasePointerCapture(ev.pointerId);
            }
          } catch (_) {
            // Ignore release errors
          }

          const width = viewport.clientWidth || 800;
          const threshold = Math.min(115, width * 0.16);
          if ((dx <= -threshold || (velocity < -0.32 && dx < -24)) && activeIndex < totalSlides - 1) {
            goToSlide(activeIndex + 1);
          } else if ((dx >= threshold || (velocity > 0.32 && dx > 24)) && activeIndex > 0) {
            goToSlide(activeIndex - 1);
          } else {
            applySlideTransforms(0);
          }
        }
      };

      viewport.addEventListener("pointerup", finishPointerDrag);
      viewport.addEventListener("pointercancel", finishPointerDrag);
    }

    if ("ResizeObserver" in window) {
      const slideObserver = new ResizeObserver(() => scheduleHeightSync());
      slides.forEach((slide) => {
        const innerSection = slide.querySelector("section");
        slideObserver.observe(innerSection || slide);
      });
    }
    window.addEventListener("resize", scheduleHeightSync, { passive: true });
    window.addEventListener("load", scheduleHeightSync);

    updateDeckControls();
    applySlideTransforms(0);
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

  // CSP-safe print triggers (avoids inline onclick handlers)
  document.querySelectorAll("[data-print-label]").forEach((btn) => {
    btn.addEventListener("click", () => {
      window.print();
    });
  });

  // Minimal transparent logo-based page loading transition (concurrent 800ms synchronization)
  const LOADER_STORAGE_KEY = "aura_logo_transition";
  const docEl = document.documentElement;
  let holdTimerId = null;
  let revealTimerId = null;
  let safetyTimerId = null;

  const clearPageLoaderTimers = () => {
    if (holdTimerId) {
      window.clearTimeout(holdTimerId);
      holdTimerId = null;
    }
    if (revealTimerId) {
      window.clearTimeout(revealTimerId);
      revealTimerId = null;
    }
    if (safetyTimerId) {
      window.clearTimeout(safetyTimerId);
      safetyTimerId = null;
    }
  };

  const clearPageTransitionClasses = () => {
    clearPageLoaderTimers();
    docEl.classList.remove("aura-loader-leaving", "aura-loader-entering", "aura-loader-revealing");
    docEl.style.removeProperty("--aura-loader-offset");
  };

  const startSimultaneousReveal = () => {
    docEl.classList.remove("aura-loader-entering");
    docEl.classList.add("aura-loader-revealing");
    revealTimerId = window.setTimeout(() => {
      clearPageTransitionClasses();
    }, 290);
  };

  const runIncomingReveal = (startedAtTs = 0) => {
    if (reducedMotion || !docEl.classList.contains("aura-loader-entering")) {
      clearPageTransitionClasses();
      return;
    }
    try {
      sessionStorage.removeItem(LOADER_STORAGE_KEY);
    } catch (_) {}

    const elapsed = startedAtTs ? Math.max(0, Date.now() - startedAtTs) : 520;
    const remainingBeforeReveal = Math.max(0, 520 - elapsed);

    if (remainingBeforeReveal === 0) {
      window.requestAnimationFrame(startSimultaneousReveal);
    } else {
      holdTimerId = window.setTimeout(() => {
        holdTimerId = null;
        startSimultaneousReveal();
      }, remainingBeforeReveal);
    }
  };

  let initialStartedAt = 0;
  try {
    initialStartedAt = parseInt(sessionStorage.getItem(LOADER_STORAGE_KEY) || "0", 10) || 0;
  } catch (_) {}
  runIncomingReveal(initialStartedAt);

  window.addEventListener("pageshow", (ev) => {
    if (ev.persisted) {
      try {
        sessionStorage.removeItem(LOADER_STORAGE_KEY);
      } catch (_) {}
      clearPageTransitionClasses();
      if (!reducedMotion && document.getElementById("auraPageLoader")) {
        docEl.style.setProperty("--aura-loader-offset", "-220ms");
        docEl.classList.add("aura-loader-entering");
        window.requestAnimationFrame(startSimultaneousReveal);
      }
    }
  });

  window.addEventListener("pagehide", () => {
    clearPageLoaderTimers();
  });

  const shouldBypassPageTransition = (anchor, ev) => {
    if (reducedMotion || !anchor) return true;
    if (ev.defaultPrevented || ev.button !== 0) return true;
    if (ev.ctrlKey || ev.metaKey || ev.shiftKey || ev.altKey) return true;
    if (anchor.hasAttribute("download") || anchor.hasAttribute("data-no-transition")) return true;

    const targetAttr = (anchor.getAttribute("target") || "").trim().toLowerCase();
    if (targetAttr && targetAttr !== "_self") return true;

    const rawHref = (anchor.getAttribute("href") || "").trim();
    if (!rawHref || rawHref.startsWith("#") || /^(mailto:|tel:|javascript:|blob:|data:)/i.test(rawHref)) {
      return true;
    }

    let url;
    try {
      url = new URL(anchor.href, window.location.href);
    } catch (_) {
      return true;
    }
    if (url.origin !== window.location.origin) return true;
    if (url.pathname === window.location.pathname && url.search === window.location.search && url.hash) {
      return true;
    }

    // Never delay or intercept file downloads, QR verification landing routes, or wallet endpoints
    const path = url.pathname.toLowerCase();
    if (
      path.includes("/download/") ||
      path.endsWith("/certificate") ||
      path.endsWith("/photo") ||
      path.startsWith("/verify/demo/") ||
      path.startsWith("/verify/qr/") ||
      path.startsWith("/wallet") ||
      path.includes("/blockchain")
    ) {
      return true;
    }

    return false;
  };

  document.addEventListener("click", (ev) => {
    const targetEl = ev.target;
    if (!targetEl || typeof targetEl.closest !== "function") return;
    const anchor = targetEl.closest("a[href]");
    if (!anchor || shouldBypassPageTransition(anchor, ev)) return;

    clearPageLoaderTimers();

    // Close open mobile navigation collapse cleanly
    const navCollapse = document.getElementById("auraMainNav");
    if (navCollapse && navCollapse.classList.contains("show")) {
      navCollapse.classList.remove("show");
    }

    try {
      sessionStorage.setItem(LOADER_STORAGE_KEY, String(Date.now()));
    } catch (_) {}

    // Begin outgoing logo overlay concurrently without blocking native browser navigation
    docEl.classList.remove("aura-loader-entering", "aura-loader-revealing");
    docEl.classList.add("aura-loader-leaving");

    // Safety cleanup if browser stays on page (e.g., cancelled navigation or attachment)
    safetyTimerId = window.setTimeout(() => {
      clearPageTransitionClasses();
      try {
        sessionStorage.removeItem(LOADER_STORAGE_KEY);
      } catch (_) {}
    }, 5000);
  });
});
