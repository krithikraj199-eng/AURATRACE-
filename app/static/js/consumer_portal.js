/* AURA TRACE — Day 20 Consumer Verification Portal, Timeline & Regional Origin Map */
(function (window, document) {
  "use strict";

  function initConsumerPortal() {
    var root = document.getElementById("consumerPortalRoot");
    if (!root) return;

    var tabButtons = Array.prototype.slice.call(root.querySelectorAll("[data-ingredient-tab]"));
    var panels = Array.prototype.slice.call(root.querySelectorAll("[data-ingredient-panel]"));

    var mapRegions = [];
    var regionsNode = document.getElementById("consumerMapRegionsJson");
    if (regionsNode && regionsNode.textContent) {
      try {
        mapRegions = JSON.parse(regionsNode.textContent) || [];
      } catch (_e) {
        mapRegions = [];
      }
    }

    var activeIndex = 0;
    var mapObj = null;
    var layerByBatch = {};

    function createPopupEl(regionItem) {
      var box = document.createElement("div");
      box.className = "small";
      var title = document.createElement("strong");
      title.textContent = regionItem.herb_name + " (" + regionItem.collection_type + ")";
      box.appendChild(title);

      var br1 = document.createElement("br");
      box.appendChild(br1);
      var reg = document.createElement("span");
      reg.textContent = regionItem.display_region;
      box.appendChild(reg);

      var br2 = document.createElement("br");
      box.appendChild(br2);
      var note = document.createElement("span");
      note.className = "text-muted";
      note.textContent = "Approximate Regional Centroid only (exact site protected)";
      box.appendChild(note);
      return box;
    }

    function initRegionalMap() {
      var mapEl = document.getElementById("consumerOriginMap");
      var tileWarn = document.getElementById("consumerMapTileWarn");
      if (!mapEl || !window.L) return;

      var mappable = mapRegions.filter(function (r) {
        return r && r.mappable && typeof r.approx_lat === "number" && typeof r.approx_lng === "number";
      });
      if (!mappable.length) return;

      if (window.L.Icon && window.L.Icon.Default) {
        delete window.L.Icon.Default.prototype._getIconUrl;
        window.L.Icon.Default.mergeOptions({
          iconRetinaUrl: "/static/vendor/leaflet/images/marker-icon-2x.png",
          iconUrl: "/static/vendor/leaflet/images/marker-icon.png",
          shadowUrl: "/static/vendor/leaflet/images/marker-shadow.png",
        });
      }

      mapObj = window.L.map(mapEl, {
        minZoom: 4,
        maxZoom: 9,
        scrollWheelZoom: false,
      });

      var tileLayer = window.L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
        maxZoom: 9,
        attribution:
          '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener noreferrer">OpenStreetMap</a> contributors',
      });
      var warned = false;
      tileLayer.on("tileerror", function () {
        if (!warned && tileWarn) {
          warned = true;
          tileWarn.classList.remove("d-none");
        }
      });
      tileLayer.addTo(mapObj);

      var bounds = [];
      mappable.forEach(function (item) {
        var latlng = [item.approx_lat, item.approx_lng];
        bounds.push(latlng);

        var isWild = Boolean(item.is_wild_harvested);
        var circle = window.L.circle(latlng, {
          radius: item.approx_radius_m || 14000,
          color: isWild ? "#B47812" : "#245C35",
          fillColor: isWild ? "#B47812" : "#245C35",
          fillOpacity: 0.14,
          weight: 1.5,
        }).addTo(mapObj);

        var marker = window.L.circleMarker(latlng, {
          radius: 7,
          color: "#0B2D1C",
          weight: 2,
          fillColor: isWild ? "#D9A441" : "#2E7D47",
          fillOpacity: 0.95,
        }).addTo(mapObj);
        marker.bindPopup(createPopupEl(item));
        layerByBatch[item.batch_code] = { marker: marker, circle: circle, latlng: latlng };
      });

      if (bounds.length === 1) {
        mapObj.setView(bounds[0], 8);
      } else {
        mapObj.fitBounds(bounds, { padding: [28, 28], maxZoom: 8 });
      }
    }

    function selectIngredient(index, moveFocus) {
      activeIndex = index;
      tabButtons.forEach(function (btn, idx) {
        var active = idx === index;
        btn.classList.toggle("is-active", active);
        btn.setAttribute("aria-selected", active ? "true" : "false");
        btn.setAttribute("tabindex", active ? "0" : "-1");
        if (active && moveFocus) {
          btn.focus();
        }
      });
      panels.forEach(function (panel, idx) {
        var active = idx === index;
        panel.classList.toggle("d-none", !active);
      });

      var selectedBtn = tabButtons[index];
      var batchCode = selectedBtn ? selectedBtn.getAttribute("data-batch-code") : null;
      if (mapObj && batchCode && layerByBatch[batchCode]) {
        var entry = layerByBatch[batchCode];
        var reduced = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
        mapObj.panTo(entry.latlng, { animate: !reduced });
        entry.marker.openPopup();
      }
    }

    tabButtons.forEach(function (btn, idx) {
      btn.addEventListener("click", function () {
        selectIngredient(idx, false);
      });
      btn.addEventListener("keydown", function (ev) {
        if (!tabButtons.length) return;
        var nextIdx = null;
        if (ev.key === "ArrowRight" || ev.key === "ArrowDown") {
          nextIdx = (idx + 1) % tabButtons.length;
        } else if (ev.key === "ArrowLeft" || ev.key === "ArrowUp") {
          nextIdx = (idx - 1 + tabButtons.length) % tabButtons.length;
        } else if (ev.key === "Home") {
          nextIdx = 0;
        } else if (ev.key === "End") {
          nextIdx = tabButtons.length - 1;
        }
        if (nextIdx !== null) {
          ev.preventDefault();
          selectIngredient(nextIdx, true);
        }
      });
    });

    // Expandable timeline step accordions (keyboard & screen-reader accessible)
    root.addEventListener("click", function (ev) {
      var toggle = ev.target.closest ? ev.target.closest("[data-stage-toggle]") : null;
      if (toggle) {
        var targetId = toggle.getAttribute("data-stage-toggle");
        var detailEl = targetId ? document.getElementById(targetId) : null;
        if (!detailEl) return;
        var expanded = toggle.getAttribute("aria-expanded") === "true";
        toggle.setAttribute("aria-expanded", expanded ? "false" : "true");
        detailEl.classList.toggle("d-none", expanded);
        return;
      }

      var jump = ev.target.closest ? ev.target.closest("[data-stage-jump]") : null;
      if (jump) {
        ev.preventDefault();
        var stepId = jump.getAttribute("data-stage-jump");
        var stepEl = stepId ? document.getElementById(stepId) : null;
        if (stepEl) {
          var reduced = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
          stepEl.scrollIntoView({ behavior: reduced ? "auto" : "smooth", block: "center" });
          var btn = stepEl.querySelector("[data-stage-toggle]");
          if (btn && btn.getAttribute("aria-expanded") !== "true") {
            btn.click();
          }
          if (btn) btn.focus({ preventScroll: true });
        }
      }
    });

    initRegionalMap();
    if (tabButtons.length > 0) {
      selectIngredient(activeIndex, false);
    }
  }

  document.addEventListener("DOMContentLoaded", initConsumerPortal);
})(window, document);
