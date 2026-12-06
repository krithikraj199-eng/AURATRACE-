/* AURA TRACE — Reusable Leaflet + OpenStreetMap & Browser Geolocation helpers (Day 10) */
(function (window, document) {
  "use strict";

  const DEFAULT_CENTER = [11.2588, 75.7804];
  const DEFAULT_ZOOM = 6;
  const POOR_ACCURACY_THRESHOLD_M = 100;

  function configureLeafletIconPaths() {
    if (!window.L || !L.Icon || !L.Icon.Default) return;
    delete L.Icon.Default.prototype._getIconUrl;
    L.Icon.Default.mergeOptions({
      iconRetinaUrl: "/static/vendor/leaflet/images/marker-icon-2x.png",
      iconUrl: "/static/vendor/leaflet/images/marker-icon.png",
      shadowUrl: "/static/vendor/leaflet/images/marker-shadow.png",
    });
  }

  function createOsmTileLayer(onTileError) {
    const layer = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19,
      attribution:
        '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener noreferrer">OpenStreetMap</a> contributors',
    });
    let errorReported = false;
    layer.on("tileerror", function () {
      if (!errorReported && typeof onTileError === "function") {
        errorReported = true;
        onTileError();
      }
    });
    return layer;
  }

  function isFiniteCoordPair(lat, lng) {
    return (
      Number.isFinite(lat) &&
      Number.isFinite(lng) &&
      lat >= -90 &&
      lat <= 90 &&
      lng >= -180 &&
      lng <= 180
    );
  }

  function clampVisualLat(lat) {
    if (lat > 85) return 85;
    if (lat < -85) return -85;
    return lat;
  }

  function initCollectionPicker(cfg) {
    const mapEl = document.getElementById(cfg.mapId);
    const latInput = document.getElementById(cfg.latId);
    const lngInput = document.getElementById(cfg.lngId);
    const accInput = document.getElementById(cfg.accId);
    const methodInput = document.getElementById(cfg.methodId);
    const capturedAtInput = document.getElementById(cfg.capturedAtId);
    const captureBtn = document.getElementById(cfg.captureBtnId);
    const badgeEl = document.getElementById(cfg.badgeId);
    const statusBox = document.getElementById(cfg.statusBoxId);
    const accuracyInfoEl = document.getElementById(cfg.accuracyInfoId);
    const accuracyWarnEl = document.getElementById(cfg.accuracyWarnId);
    const tileWarnEl = document.getElementById(cfg.tileWarnId);
    const gpsConfirmGroup = document.getElementById(cfg.gpsConfirmGroupId);
    const gpsConfirmCheckbox = document.getElementById(cfg.gpsConfirmCheckboxId);

    if (!mapEl || !latInput || !lngInput || !methodInput) return;

    let map = null;
    let marker = null;
    let accuracyCircle = null;

    function showStatus(msg, tone) {
      if (!statusBox) return;
      statusBox.textContent = msg;
      statusBox.className = "alert py-2 px-3 small mb-3";
      if (tone === "success") statusBox.classList.add("alert-success");
      else if (tone === "warning") statusBox.classList.add("alert-warning");
      else if (tone === "danger") statusBox.classList.add("alert-danger");
      else statusBox.classList.add("alert-light", "border");
      statusBox.classList.remove("d-none");
    }

    function updateAccuracyWarning(accMeters, isGps) {
      if (!accuracyInfoEl || !accuracyWarnEl) return;
      if (!isGps || accMeters === null || !Number.isFinite(accMeters)) {
        accuracyInfoEl.classList.add("d-none");
        accuracyWarnEl.classList.add("d-none");
        return;
      }
      accuracyInfoEl.textContent =
        "Estimated accuracy: ± " + Math.round(accMeters) + " metres (browser positioning via GPS, Wi-Fi, or network).";
      accuracyInfoEl.classList.remove("d-none");

      if (accMeters > POOR_ACCURACY_THRESHOLD_M) {
        accuracyWarnEl.classList.remove("d-none");
      } else {
        accuracyWarnEl.classList.add("d-none");
      }
    }

    function setCaptureMode(mode, accMeters, capturedIso) {
      const isGps = mode === "gps";
      methodInput.value = isGps ? "gps" : "manual";

      if (badgeEl) {
        badgeEl.className = "aura-status " + (isGps ? "aura-status-success" : "aura-status-warning");
        badgeEl.textContent = isGps ? "Device-Captured Location (GPS/Browser)" : "Manual Location Entry";
      }

      if (!isGps) {
        if (accInput) accInput.value = "";
        if (capturedAtInput) capturedAtInput.value = "";
        if (gpsConfirmGroup) gpsConfirmGroup.classList.add("d-none");
        if (gpsConfirmCheckbox) {
          gpsConfirmCheckbox.checked = false;
          gpsConfirmCheckbox.required = false;
        }
        if (accuracyCircle && map) {
          map.removeLayer(accuracyCircle);
          accuracyCircle = null;
        }
        updateAccuracyWarning(null, false);
      } else {
        if (accInput && Number.isFinite(accMeters)) accInput.value = accMeters.toFixed(2);
        if (capturedAtInput && capturedIso) capturedAtInput.value = capturedIso;
        if (gpsConfirmGroup) gpsConfirmGroup.classList.remove("d-none");
        if (gpsConfirmCheckbox) gpsConfirmCheckbox.required = true;
        updateAccuracyWarning(accMeters, true);
      }
    }

    function placeOrMoveMarker(lat, lng, isGps, accMeters, centerMap) {
      if (!map || !window.L) return;
      const visualLat = clampVisualLat(lat);
      const latLng = [visualLat, lng];

      if (!marker) {
        marker = L.marker(latLng, { draggable: true }).addTo(map);
        marker.on("dragend", function () {
          const pos = marker.getLatLng();
          latInput.value = pos.lat.toFixed(7);
          lngInput.value = pos.lng.toFixed(7);
          setCaptureMode("manual", null, "");
          showStatus(
            "Marker moved manually — capture method switched to Manual and previous browser accuracy cleared.",
            "warning"
          );
        });
      } else {
        marker.setLatLng(latLng);
      }

      if (accuracyCircle) {
        map.removeLayer(accuracyCircle);
        accuracyCircle = null;
      }
      if (isGps && Number.isFinite(accMeters) && accMeters > 0) {
        accuracyCircle = L.circle(latLng, {
          radius: accMeters,
          color: "#245C35",
          fillColor: "#5C7D4C",
          fillOpacity: 0.16,
          weight: 2,
        }).addTo(map);
      }

      if (centerMap) {
        const targetZoom = isGps ? 15 : Math.max(map.getZoom(), 13);
        map.setView(latLng, targetZoom);
      }
    }

    // Initialize Leaflet safely without blocking manual inputs on CDN/tile errors
    if (window.L) {
      configureLeafletIconPaths();
      map = L.map(mapEl, { scrollWheelZoom: false }).setView(DEFAULT_CENTER, DEFAULT_ZOOM);
      createOsmTileLayer(function () {
        if (tileWarnEl) tileWarnEl.classList.remove("d-none");
      }).addTo(map);

      map.on("click", function (ev) {
        const lat = ev.latlng.lat;
        const lng = ev.latlng.lng;
        if (!isFiniteCoordPair(lat, lng)) return;
        latInput.value = lat.toFixed(7);
        lngInput.value = lng.toFixed(7);
        setCaptureMode("manual", null, "");
        placeOrMoveMarker(lat, lng, false, null, false);
        showStatus("Selected manual collection point on map.", "info");
      });

      setTimeout(function () {
        map.invalidateSize();
      }, 150);
    }

    // Sync initial state (e.g., on form re-render after server validation error)
    const initLat = parseFloat(latInput.value);
    const initLng = parseFloat(lngInput.value);
    const initAcc = parseFloat(accInput ? accInput.value : "");
    const initMode = methodInput.value === "gps" ? "gps" : "manual";
    if (isFiniteCoordPair(initLat, initLng)) {
      setCaptureMode(initMode, initMode === "gps" ? initAcc : null, capturedAtInput ? capturedAtInput.value : "");
      placeOrMoveMarker(initLat, initLng, initMode === "gps", initAcc, true);
    } else {
      setCaptureMode("manual", null, "");
    }

    // Any manual typing clears GPS mode & accuracy immediately
    function handleManualTyping() {
      const wasGps = methodInput.value === "gps";
      setCaptureMode("manual", null, "");
      const latVal = parseFloat(latInput.value);
      const lngVal = parseFloat(lngInput.value);
      if (isFiniteCoordPair(latVal, lngVal)) {
        placeOrMoveMarker(latVal, lngVal, false, null, true);
      }
      if (wasGps) {
        showStatus(
          "Coordinates edited manually — capture method changed to Manual and browser accuracy cleared.",
          "warning"
        );
      }
    }
    latInput.addEventListener("input", handleManualTyping);
    lngInput.addEventListener("input", handleManualTyping);

    if (captureBtn) {
      captureBtn.addEventListener("click", function () {
        if (!window.isSecureContext) {
          showStatus(
            "Browser geolocation requires HTTPS or localhost. Please use localhost/HTTPS or enter coordinates manually below.",
            "danger"
          );
          return;
        }
        if (!navigator.geolocation) {
          showStatus(
            "This browser does not support device geolocation. Please select a point on the map or enter coordinates manually.",
            "danger"
          );
          return;
        }

        const originalLabel = captureBtn.textContent;
        captureBtn.disabled = true;
        captureBtn.textContent = "Capturing Location...";

        navigator.geolocation.getCurrentPosition(
          function (pos) {
            captureBtn.disabled = false;
            captureBtn.textContent = "Capture Again";

            const lat = pos.coords.latitude;
            const lng = pos.coords.longitude;
            const acc = Number.isFinite(pos.coords.accuracy) ? pos.coords.accuracy : 0;
            const capturedIso = pos.timestamp
              ? new Date(pos.timestamp).toISOString()
              : new Date().toISOString();

            latInput.value = lat.toFixed(7);
            lngInput.value = lng.toFixed(7);
            setCaptureMode("gps", acc, capturedIso);
            placeOrMoveMarker(lat, lng, true, acc, true);

            showStatus(
              "Device location captured (" +
                lat.toFixed(5) +
                ", " +
                lng.toFixed(5) +
                "). Confirm below before registering this origin.",
              acc > POOR_ACCURACY_THRESHOLD_M ? "warning" : "success"
            );
          },
          function (err) {
            captureBtn.disabled = false;
            captureBtn.textContent = originalLabel;

            let message = "Unable to retrieve device location. Please enter coordinates manually or pick on the map.";
            if (err && err.code === 1) {
              message = "Location permission was denied. Enable browser location permission or enter coordinates manually.";
            } else if (err && err.code === 2) {
              message = "Device position is unavailable (disabled GPS/location services or weak signal). Manual coordinate entry remains available.";
            } else if (err && err.code === 3) {
              message = "Location request timed out. Move to an open area and capture again, or use manual entry.";
            }
            showStatus(message, "danger");
          },
          {
            enableHighAccuracy: true,
            timeout: 12000,
            maximumAge: 0,
          }
        );
      });
    }
  }

  function renderReadOnlyDetailMap(mapEl, tileWarnEl) {
    if (!mapEl || !window.L) return;
    const lat = parseFloat(mapEl.getAttribute("data-lat"));
    const lng = parseFloat(mapEl.getAttribute("data-lng"));
    const method = mapEl.getAttribute("data-method") || "manual";
    const acc = parseFloat(mapEl.getAttribute("data-accuracy"));
    const batchCode = mapEl.getAttribute("data-batch-code") || "Herb Batch";
    if (!isFiniteCoordPair(lat, lng)) return;

    configureLeafletIconPaths();
    const visualLat = clampVisualLat(lat);
    const map = L.map(mapEl, { scrollWheelZoom: false }).setView([visualLat, lng], method === "gps" ? 15 : 13);
    createOsmTileLayer(function () {
      if (tileWarnEl) tileWarnEl.classList.remove("d-none");
    }).addTo(map);

    const marker = L.marker([visualLat, lng]).addTo(map);
    marker.bindPopup(document.createTextNode(batchCode + " (" + method.toUpperCase() + ")"));

    if (method === "gps" && Number.isFinite(acc) && acc > 0) {
      L.circle([visualLat, lng], {
        radius: acc,
        color: "#245C35",
        fillColor: "#5C7D4C",
        fillOpacity: 0.18,
        weight: 2,
      }).addTo(map);
    }

    setTimeout(function () {
      map.invalidateSize();
    }, 150);
  }

  function initBatchDetailMap(cfg) {
    const mapEl = document.getElementById(cfg.mapId);
    const privacyGateEl = document.getElementById(cfg.privacyGateId);
    const revealBtn = document.getElementById(cfg.revealBtnId);
    const tileWarnEl = document.getElementById(cfg.tileWarnId);
    if (!mapEl) return;

    const sensitiveWild = mapEl.getAttribute("data-sensitive-wild") === "true";
    if (sensitiveWild && privacyGateEl && revealBtn) {
      revealBtn.addEventListener("click", function () {
        privacyGateEl.classList.add("d-none");
        mapEl.classList.remove("d-none");
        renderReadOnlyDetailMap(mapEl, tileWarnEl);
      });
    } else {
      mapEl.classList.remove("d-none");
      renderReadOnlyDetailMap(mapEl, tileWarnEl);
    }
  }

  function buildLocationPopupNode(item) {
    const wrap = document.createElement("div");
    wrap.className = "small";

    const code = document.createElement("strong");
    code.className = "d-block";
    code.textContent = item.batch_code + " — " + item.herb_name;
    wrap.appendChild(code);

    const meta = document.createElement("div");
    meta.className = "text-muted mb-1";
    meta.textContent = item.collection_region + " (" + item.capture_method.toUpperCase() + ")";
    wrap.appendChild(meta);

    const qty = document.createElement("div");
    qty.className = "mb-2";
    qty.textContent = item.quantity_label + " • " + item.collection_date;
    wrap.appendChild(qty);

    const link = document.createElement("a");
    link.href = "/farmer/batches/" + encodeURIComponent(item.batch_code);
    link.className = "fw-semibold";
    link.textContent = "View Batch Details";
    wrap.appendChild(link);
    return wrap;
  }

  function renderLocationsOverviewMap(mapEl, markers, tileWarnEl) {
    if (!mapEl || !window.L || !Array.isArray(markers) || markers.length === 0) return;

    configureLeafletIconPaths();
    const map = L.map(mapEl, { scrollWheelZoom: false }).setView(DEFAULT_CENTER, DEFAULT_ZOOM);
    createOsmTileLayer(function () {
      if (tileWarnEl) tileWarnEl.classList.remove("d-none");
    }).addTo(map);

    const group = L.featureGroup();
    markers.forEach(function (item) {
      if (!isFiniteCoordPair(item.latitude, item.longitude)) return;
      const latLng = [clampVisualLat(item.latitude), item.longitude];
      const marker = L.marker(latLng).bindPopup(buildLocationPopupNode(item));
      group.addLayer(marker);

      if (item.capture_method === "gps" && Number.isFinite(item.accuracy_m) && item.accuracy_m > 0) {
        L.circle(latLng, {
          radius: item.accuracy_m,
          color: "#245C35",
          fillColor: "#5C7D4C",
          fillOpacity: 0.14,
          weight: 1.5,
        }).addTo(map);
      }
    });

    group.addTo(map);
    if (group.getLayers().length > 0) {
      map.fitBounds(group.getBounds(), { padding: [36, 36], maxZoom: 13 });
    }
    setTimeout(function () {
      map.invalidateSize();
    }, 150);
  }

  function initLocationsPageMap(cfg) {
    const mapEl = document.getElementById(cfg.mapId);
    const dataEl = document.getElementById(cfg.dataScriptId);
    const privacyGateEl = document.getElementById(cfg.privacyGateId);
    const revealBtn = document.getElementById(cfg.revealBtnId);
    const tileWarnEl = document.getElementById(cfg.tileWarnId);
    if (!mapEl || !dataEl) return;

    let markers = [];
    try {
      markers = JSON.parse(dataEl.textContent || "[]");
    } catch (_e) {
      markers = [];
    }
    if (!markers.length) return;

    const hasWild = mapEl.getAttribute("data-has-wild") === "true";
    if (hasWild && privacyGateEl && revealBtn) {
      revealBtn.addEventListener("click", function () {
        privacyGateEl.classList.add("d-none");
        mapEl.classList.remove("d-none");
        renderLocationsOverviewMap(mapEl, markers, tileWarnEl);
      });
    } else {
      mapEl.classList.remove("d-none");
      renderLocationsOverviewMap(mapEl, markers, tileWarnEl);
    }
  }

  window.AuraTraceGeo = {
    initCollectionPicker: initCollectionPicker,
    initBatchDetailMap: initBatchDetailMap,
    initLocationsPageMap: initLocationsPageMap,
  };
})(window, document);
