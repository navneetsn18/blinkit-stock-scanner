/* ============================================================
   Blinkit Stock Scanner — Frontend
   ============================================================ */

const API_BASE = '';  // Same origin; backend serves this file

// ── State ──────────────────────────────────────────────────
let homeMarker = null;
let homeLat = null, homeLon = null;
let radiusCircle = null;
let blockLayers = {};      // idx -> L.rectangle
let storeMarkers = {};     // store_id -> L.marker
let currentScanId = null;
let eventSource = null;
let scanStartTime = null;
let elapsedTimer = null;
let totalBlocks = 0;
let doneBlocks = 0;
let inStockCount = 0;
let errorCount = 0;
let results = [];           // in-stock store entries
let isRunning = false;
let isPaused = false;
let resolvedProductName = null;
let currentProductQuery = null;

// Custom Marked Search Area State
let customBounds = null;           // { north, south, east, west }
let customBoundsLayer = null;      // L.rectangle
let isDrawingArea = false;
let drawStartLatLng = null;
let drawPreviewLayer = null;
let previewChunkLayers = [];

function haversineKm(lat1, lon1, lat2, lon2) {
  const R = 6371.0;
  const dLat = (lat2 - lat1) * Math.PI / 180;
  const dLon = (lon2 - lon1) * Math.PI / 180;
  const a = Math.sin(dLat/2)**2 + Math.cos(lat1 * Math.PI / 180) * Math.cos(lat2 * Math.PI / 180) * Math.sin(dLon/2)**2;
  return 2 * R * Math.asin(Math.sqrt(a));
}

function setResolvedProductName(name) {
  if (!name || name === resolvedProductName) return;
  resolvedProductName = name;
  const banner = document.getElementById('product-identified-banner');
  const label = document.getElementById('product-identified-name');
  if (banner && label) {
    label.innerHTML = `Identified: <b>${name}</b>`;
    banner.classList.remove('hidden');
  }
}

// ── Map setup ─────────────────────────────────────────────
const map = L.map('map', {
  center: [28.6432, 77.0476],
  zoom: 13,
  zoomControl: true,
});
L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
  attribution: '© OpenStreetMap contributors',
  maxZoom: 18,
}).addTo(map);

window.addEventListener('resize', () => map.invalidateSize());
setTimeout(() => map.invalidateSize(), 250);

// ── Block colors ─────────────────────────────────────────
const BLOCK_COLORS = {
  QUEUED: '#334155',
  CHECKING: '#ffd000',        // Scanning / checking (bright gold)
  IN_STOCK: '#22c55e',        // Found (bright green)
  OUT_OF_STOCK: '#ef4444',    // Not found (bold red)
  NOT_SERVICEABLE: '#ef4444', // Not found (bold red)
  ERROR: '#f97316',
};

function blockColor(status) {
  return BLOCK_COLORS[status] || BLOCK_COLORS.QUEUED;
}

// ── Map click sets home ───────────────────────────────────
map.on('click', (e) => {
  if (isRunning || isDrawingArea) return;
  setHome(e.latlng.lat, e.latlng.lng);
});

let reverseGeocodeTimer = null;
function reverseGeocode(lat, lon) {
  clearTimeout(reverseGeocodeTimer);
  reverseGeocodeTimer = setTimeout(async () => {
    try {
      const url = `https://nominatim.openstreetmap.org/reverse?format=json&lat=${lat}&lon=${lon}`;
      const res = await fetch(url, { headers: { 'User-Agent': 'BlinkitStockScanner/1.0' } });
      const data = await res.json();
      if (data && data.display_name) {
        const parts = data.display_name.split(',').map(s => s.trim());
        const shortAddr = parts.slice(0, 3).join(', ');
        const addrEl = document.getElementById('home-address');
        if (addrEl) addrEl.textContent = shortAddr;
      }
    } catch (e) {
      console.debug('Reverse geocode failed:', e);
    }
  }, 400);
}

function setHome(lat, lon, knownName = null) {
  homeLat = lat; homeLon = lon;
  document.getElementById('home-coords').textContent = `${lat.toFixed(6)}, ${lon.toFixed(6)}`;
  const addrEl = document.getElementById('home-address');
  if (knownName) {
    if (addrEl) addrEl.textContent = knownName;
  } else {
    if (addrEl) addrEl.textContent = 'Fetching address…';
    reverseGeocode(lat, lon);
  }
  if (homeMarker) homeMarker.remove();
  homeMarker = L.marker([lat, lon], {
    icon: L.divIcon({
      className: '',
      html: `<div style="font-size:28px;line-height:1;transform:translate(-50%,-85%)">🏠</div>`,
      iconSize: [0, 0],
    }),
    draggable: !isRunning,
    zIndexOffset: 1000,
  }).addTo(map);
  homeMarker.on('dragend', (e) => {
    const pos = e.target.getLatLng();
    setHome(pos.lat, pos.lng);
  });
  updateRadiusCircle();
  updateEstimatedBlocks();
}

function getSelectedBlockKm() {
  const slider = document.getElementById('block-slider');
  return slider ? parseFloat(slider.value) : 1.0;
}

function getSelectedRadiusKm() {
  const slider = document.getElementById('radius-slider');
  return slider ? parseFloat(slider.value) : 5.0;
}

function formatDistance(km) {
  if (km < 1.0) {
    return `${Math.round(km * 1000)} m`;
  }
  return `${km.toFixed(1)} km`;
}

function updateRadiusCircle() {
  if (!homeLat) return;
  if (customBounds) return; // Custom marked area takes precedence
  const radius = getSelectedRadiusKm();
  if (radiusCircle) radiusCircle.remove();
  radiusCircle = L.circle([homeLat, homeLon], {
    radius: radius * 1000,
    color: '#ffd000',
    weight: 1.5,
    opacity: 0.6,
    fillOpacity: 0.04,
    dashArray: '6,4',
  }).addTo(map);
}

function updateEstimatedBlocks() {
  const r = getSelectedRadiusKm();
  const b = getSelectedBlockKm();
  const estLabel = document.getElementById('blocks-est-label');
  if (!estLabel) return;
  if (customBounds) {
    const wKm = haversineKm(customBounds.south, customBounds.west, customBounds.south, customBounds.east);
    const hKm = haversineKm(customBounds.south, customBounds.west, customBounds.north, customBounds.west);
    const total = Math.max(1, Math.ceil(hKm / b)) * Math.max(1, Math.ceil(wKm / b));
    estLabel.textContent = `~${total} chunks (~${Math.round(total * 1.5)}s)`;
  } else {
    const total = Math.max(1, Math.round((Math.PI * r * r) / (b * b)));
    estLabel.textContent = `~${total} blocks (~${Math.round(total * 1.5)}s)`;
  }
}

// ── Sliders Logic ─────────────────────────────────────────
const blockSlider = document.getElementById('block-slider');
const radiusSlider = document.getElementById('radius-slider');

if (blockSlider) {
  blockSlider.addEventListener('input', (e) => {
    onBlockSliderUpdate(parseFloat(e.target.value));
  });
}

if (radiusSlider) {
  radiusSlider.addEventListener('input', (e) => {
    onRadiusSliderUpdate(parseFloat(e.target.value));
  });
}

function onBlockSliderUpdate(val) {
  const label = document.getElementById('block-val-label');
  const desc = document.getElementById('block-desc-label');
  if (label) label.textContent = formatDistance(val);
  if (desc) {
    if (val <= 0.3) desc.textContent = '🔬 Ultra-deep';
    else if (val <= 0.7) desc.textContent = '🎯 High precision';
    else if (val <= 1.6) desc.textContent = '⚖️ Balanced';
    else desc.textContent = '🚀 Broad sweep';
  }

  // Update preset button active state
  document.querySelectorAll('[data-slider="block"]').forEach(btn => {
    const bVal = parseFloat(btn.dataset.val);
    btn.classList.toggle('active', Math.abs(bVal - val) < 0.05);
  });

  updateEstimatedBlocks();
  if (customBounds) {
    updateCustomAreaStatsAndPreview(customBounds);
  }
}

function onRadiusSliderUpdate(val) {
  const label = document.getElementById('radius-val-label');
  if (label) label.textContent = `${val.toFixed(1)} km`;

  // Update preset button active state
  document.querySelectorAll('[data-slider="radius"]').forEach(btn => {
    const rVal = parseFloat(btn.dataset.val);
    btn.classList.toggle('active', Math.abs(rVal - val) < 0.2);
  });

  updateRadiusCircle();
  updateEstimatedBlocks();
}

// Preset button click listeners
document.querySelectorAll('.preset-btn').forEach(btn => {
  btn.addEventListener('click', () => {
    const val = parseFloat(btn.dataset.val);
    if (btn.dataset.slider === 'block') {
      if (blockSlider) blockSlider.value = val;
      onBlockSliderUpdate(val);
    } else if (btn.dataset.slider === 'radius') {
      if (radiusSlider) radiusSlider.value = val;
      onRadiusSliderUpdate(val);
    }
  });
});

// Toast notification helper
function showToast(msg, duration = 3000) {
  const toast = document.getElementById('toast');
  if (!toast) return;
  toast.textContent = msg;
  toast.classList.remove('hidden');
  clearTimeout(toast._timer);
  toast._timer = setTimeout(() => {
    toast.classList.add('hidden');
  }, duration);
}

// ── Custom Marked Search Area (Bounding Box & Chunks) ─────
const btnDrawArea = document.getElementById('btn-draw-area');
const btnClearArea = document.getElementById('btn-clear-area');
const btnCancelDraw = document.getElementById('btn-cancel-draw');
const btnRemoveArea = document.getElementById('btn-remove-area');
const drawBanner = document.getElementById('draw-instruction-banner');
const customAreaCard = document.getElementById('custom-area-card');
const customAreaDetails = document.getElementById('custom-area-details');
const radiusGroup = document.getElementById('radius-group');
const blockSizeSelect = document.getElementById('block-size');

btnDrawArea.addEventListener('click', () => {
  if (isDrawingArea) {
    cancelAreaDrawing();
  } else {
    startAreaDrawing();
  }
});

if (btnClearArea) btnClearArea.addEventListener('click', clearCustomArea);
if (btnCancelDraw) btnCancelDraw.addEventListener('click', cancelAreaDrawing);
if (btnRemoveArea) btnRemoveArea.addEventListener('click', clearCustomArea);
if (blockSizeSelect) {
  blockSizeSelect.addEventListener('change', () => {
    if (customBounds) {
      updateCustomAreaStatsAndPreview(customBounds);
    }
  });
}

function startAreaDrawing() {
  if (isRunning) return alert('Cannot mark a new area while a scan is running.');
  isDrawingArea = true;
  drawStartLatLng = null;
  btnDrawArea.classList.add('active');
  btnDrawArea.textContent = '✕ Cancel Drawing';
  drawBanner.classList.remove('hidden');
  document.getElementById('map').classList.add('map-crosshair');
  map.dragging.disable();
  setStatus('🖱️ Click and drag across the map to mark your search area.');
}

function cancelAreaDrawing() {
  isDrawingArea = false;
  drawStartLatLng = null;
  btnDrawArea.classList.remove('active');
  btnDrawArea.textContent = '📐 Mark Search Area';
  drawBanner.classList.add('hidden');
  document.getElementById('map').classList.remove('map-crosshair');
  map.dragging.enable();
  if (drawPreviewLayer) {
    map.removeLayer(drawPreviewLayer);
    drawPreviewLayer = null;
  }
  if (!customBounds) {
    setStatus('');
  }
}

map.on('mousedown', (e) => {
  if (!isDrawingArea || isRunning) return;
  drawStartLatLng = e.latlng;
  if (drawPreviewLayer) map.removeLayer(drawPreviewLayer);
  drawPreviewLayer = L.rectangle([e.latlng, e.latlng], {
    color: '#ffd000',
    weight: 2,
    dashArray: '5,5',
    fillColor: '#ffd000',
    fillOpacity: 0.15,
  }).addTo(map);
});

map.on('mousemove', (e) => {
  if (!isDrawingArea || !drawStartLatLng || !drawPreviewLayer) return;
  drawPreviewLayer.setBounds([drawStartLatLng, e.latlng]);
});

map.on('mouseup', (e) => {
  if (!isDrawingArea || !drawStartLatLng) return;
  const endLatLng = e.latlng;
  const dist = haversineKm(drawStartLatLng.lat, drawStartLatLng.lng, endLatLng.lat, endLatLng.lng);
  if (dist < 0.1) {
    // Too small or accidental click, keep drawing mode active
    if (drawPreviewLayer) {
      map.removeLayer(drawPreviewLayer);
      drawPreviewLayer = null;
    }
    drawStartLatLng = null;
    return;
  }

  const bounds = L.latLngBounds(drawStartLatLng, endLatLng);
  if (drawPreviewLayer) {
    map.removeLayer(drawPreviewLayer);
    drawPreviewLayer = null;
  }
  finishAreaDrawing(bounds);
});

function finishAreaDrawing(bounds) {
  const north = bounds.getNorth();
  const south = bounds.getSouth();
  const east = bounds.getEast();
  const west = bounds.getWest();

  customBounds = { north, south, east, west };

  // Set home to center of marked area if not yet set
  if (!homeLat) {
    const center = bounds.getCenter();
    setHome(center.lat, center.lng);
  }

  // Remove radius circle when custom bounds is active
  if (radiusCircle) {
    radiusCircle.remove();
    radiusCircle = null;
  }

  // Draw permanent marked rectangle
  if (customBoundsLayer) map.removeLayer(customBoundsLayer);
  customBoundsLayer = L.rectangle(bounds, {
    color: '#ffd000',
    weight: 2.5,
    dashArray: '8,5',
    fillColor: '#ffd000',
    fillOpacity: 0.08,
  }).addTo(map);

  updateCustomAreaStatsAndPreview(customBounds);

  cancelAreaDrawing();
  btnDrawArea.textContent = '📐 Redraw Area';
  btnClearArea.classList.remove('hidden');
  customAreaCard.classList.remove('hidden');
  if (radiusGroup) radiusGroup.style.opacity = '0.4';

  document.getElementById('btn-start').textContent = '▶ Start Scan in Marked Area';
}

function updateCustomAreaStatsAndPreview(b) {
  const wKm = haversineKm(b.south, b.west, b.south, b.east);
  const hKm = haversineKm(b.south, b.west, b.north, b.west);
  const blockSize = getSelectedBlockKm();

  const stepsLat = Math.max(1, Math.ceil(hKm / blockSize));
  const stepsLon = Math.max(1, Math.ceil(wKm / blockSize));
  const totalChunks = stepsLat * stepsLon;

  customAreaDetails.innerHTML = `📐 <b>${wKm.toFixed(1)} km × ${hKm.toFixed(1)} km</b> (${(wKm * hKm).toFixed(1)} km²)<br>Divided into <b>${totalChunks} small chunks</b> (${formatDistance(blockSize)} each).`;
  setStatus(`🔲 Search area marked (${wKm.toFixed(1)} × ${hKm.toFixed(1)} km, ${totalChunks} chunks). Ready to scan!`, 'green');

  renderPreviewChunks(b, stepsLat, stepsLon);
}

function renderPreviewChunks(b, stepsLat, stepsLon) {
  previewChunkLayers.forEach(l => map.removeLayer(l));
  previewChunkLayers = [];

  const latSpan = b.north - b.south;
  const lonSpan = b.east - b.west;
  const stepLat = latSpan / stepsLat;
  const stepLon = lonSpan / stepsLon;

  for (let i = 0; i < stepsLat; i++) {
    const s = b.south + i * stepLat;
    const n = s + stepLat;
    for (let j = 0; j < stepsLon; j++) {
      const w = b.west + j * stepLon;
      const e = w + stepLon;
      const chunkRect = L.rectangle([[s, w], [n, e]], {
        color: '#60a5fa',
        weight: 1,
        dashArray: '3,3',
        fillOpacity: 0.04,
        fillColor: '#3b82f6',
      }).addTo(map);
      previewChunkLayers.push(chunkRect);
    }
  }
}

function clearCustomArea() {
  customBounds = null;
  if (customBoundsLayer) {
    map.removeLayer(customBoundsLayer);
    customBoundsLayer = null;
  }
  previewChunkLayers.forEach(l => map.removeLayer(l));
  previewChunkLayers = [];

  btnClearArea.classList.add('hidden');
  customAreaCard.classList.add('hidden');
  btnDrawArea.textContent = '📐 Mark Search Area';
  document.getElementById('btn-start').textContent = '▶ Start Scan';
  if (radiusGroup) radiusGroup.style.opacity = '1';

  updateRadiusCircle();
  updateEstimatedBlocks();
  setStatus('Marked area cleared. Restored circular radius search.');
}

// ── Geolocation (GPS) ─────────────────────────────────────
document.getElementById('btn-my-location').addEventListener('click', () => {
  if (!navigator.geolocation) return alert('Geolocation is not supported by your browser.');
  setStatus('📍 Locating your position via GPS…');
  navigator.geolocation.getCurrentPosition(
    (pos) => {
      const { latitude, longitude, accuracy } = pos.coords;
      setHome(latitude, longitude);
      map.flyTo([latitude, longitude], 15, { duration: 1.2 });
      setStatus(`📍 Centered at your location (accuracy: ~${Math.round(accuracy)}m).`, 'green');
      showToast('📍 Located via GPS!');
    },
    (err) => {
      setStatus(`⚠️ GPS location error: ${err.message}`, 'orange');
      alert('Could not get GPS location: ' + err.message);
    },
    { enableHighAccuracy: true, timeout: 10000, maximumAge: 30000 }
  );
});

// ── Coordinates and Google Maps Link Parser ──────────────
function parseCoordinatesOrUrl(input) {
  if (!input) return null;
  const str = input.trim();

  // Pattern: 28.6431, 77.0476 or 28.6431 77.0476
  const coordMatch = str.match(/^(-?\d{1,2}(?:\.\d+)?)[,\s]+(-?\d{1,3}(?:\.\d+)?)$/);
  if (coordMatch) {
    const lat = parseFloat(coordMatch[1]);
    const lon = parseFloat(coordMatch[2]);
    if (lat >= -90 && lat <= 90 && lon >= -180 && lon <= 180) {
      return { lat, lon, label: `Coords (${lat.toFixed(4)}, ${lon.toFixed(4)})` };
    }
  }

  // Google Maps URL pattern: @28.6431,77.0476 or query=28.6431,77.0476 or ?q=28.6431,77.0476
  const gmapsMatch = str.match(/(?:@|query=|q=)(-?\d{1,2}\.\d+),(-?\d{1,3}\.\d+)/);
  if (gmapsMatch) {
    const lat = parseFloat(gmapsMatch[1]);
    const lon = parseFloat(gmapsMatch[2]);
    return { lat, lon, label: `Google Maps Pin (${lat.toFixed(4)}, ${lon.toFixed(4)})` };
  }

  return null;
}

// ── Place Search & Autocomplete ───────────────────────────
const placeInput = document.getElementById('place-search');
const searchPopover = document.getElementById('search-popover');
const placeSuggestions = document.getElementById('place-suggestions');
const btnClearSearch = document.getElementById('btn-clear-search');
let activeSuggestionIdx = -1;
let currentSuggestions = [];
let searchDebounceTimer = null;

// Keep CSS --topbar-height synced with actual rendered topbar height
const topbarEl = document.getElementById('topbar');
if (topbarEl && typeof ResizeObserver !== 'undefined') {
  new ResizeObserver(() => {
    document.documentElement.style.setProperty('--topbar-height', `${topbarEl.offsetHeight}px`);
    map.invalidateSize();
  }).observe(topbarEl);
}

if (btnClearSearch) {
  btnClearSearch.addEventListener('click', () => {
    placeInput.value = '';
    btnClearSearch.classList.add('hidden');
    placeSuggestions.innerHTML = '';
    currentSuggestions = [];
    if (searchPopover) searchPopover.classList.remove('hidden');
    placeInput.focus();
  });
}

if (placeInput) {
  placeInput.addEventListener('focus', () => {
    if (searchPopover) searchPopover.classList.remove('hidden');
  });

  placeInput.addEventListener('input', () => {
    const val = placeInput.value.trim();
    if (searchPopover) searchPopover.classList.remove('hidden');
    if (val.length > 0) {
      if (btnClearSearch) btnClearSearch.classList.remove('hidden');
    } else {
      if (btnClearSearch) btnClearSearch.classList.add('hidden');
      placeSuggestions.innerHTML = '';
      currentSuggestions = [];
      return;
    }

    // Direct coordinate match?
    const directCoord = parseCoordinatesOrUrl(val);
    if (directCoord) {
      setHome(directCoord.lat, directCoord.lon, directCoord.label);
      map.flyTo([directCoord.lat, directCoord.lon], 14, { duration: 1.2 });
      closeSuggestions();
      showToast(`📍 Centered on ${directCoord.label}`);
      return;
    }

    clearTimeout(searchDebounceTimer);
    searchDebounceTimer = setTimeout(() => {
      fetchPlaceSuggestions(val);
    }, 320);
  });

  placeInput.addEventListener('keydown', (e) => {
    const items = placeSuggestions.querySelectorAll('.suggestion-item');
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      if (items.length === 0) return;
      activeSuggestionIdx = (activeSuggestionIdx + 1) % items.length;
      highlightSuggestion(items);
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      if (items.length === 0) return;
      activeSuggestionIdx = (activeSuggestionIdx - 1 + items.length) % items.length;
      highlightSuggestion(items);
    } else if (e.key === 'Enter') {
      e.preventDefault();
      if (activeSuggestionIdx >= 0 && currentSuggestions[activeSuggestionIdx]) {
        selectSuggestion(currentSuggestions[activeSuggestionIdx]);
      } else if (currentSuggestions.length > 0) {
        selectSuggestion(currentSuggestions[0]);
      } else {
        const q = placeInput.value.trim();
        const coord = parseCoordinatesOrUrl(q);
        if (coord) {
          setHome(coord.lat, coord.lon, coord.label);
          map.flyTo([coord.lat, coord.lon], 14, { duration: 1.2 });
        } else if (q.length >= 2) {
          fetchPlaceSuggestions(q, true);
        }
      }
    } else if (e.key === 'Escape') {
      closeSuggestions();
    }
  });
}

async function fetchPlaceSuggestions(query, selectFirst = false) {
  if (query.length < 2) {
    closeSuggestions();
    return;
  }

  try {
    const url = `https://nominatim.openstreetmap.org/search?format=json&limit=5&countrycodes=in&q=${encodeURIComponent(query)}`;
    const res = await fetch(url, { headers: { 'User-Agent': 'BlinkitStockScanner/1.0' } });
    const items = await res.json();
    currentSuggestions = items || [];
    if (selectFirst && currentSuggestions.length > 0) {
      selectSuggestion(currentSuggestions[0]);
    } else {
      renderSuggestions(currentSuggestions);
    }
  } catch (err) {
    console.debug('Search suggestions error:', err);
  }
}

function renderSuggestions(items) {
  if (!items || items.length === 0) {
    placeSuggestions.innerHTML = '';
    return;
  }

  activeSuggestionIdx = -1;
  placeSuggestions.innerHTML = '';
  items.forEach((item, idx) => {
    const div = document.createElement('div');
    div.className = 'suggestion-item';
    div.dataset.idx = idx;

    const parts = (item.display_name || '').split(',').map(s => s.trim());
    const mainTitle = parts[0] || 'Location';
    const subTitle = parts.slice(1, 4).join(', ');

    let distText = '';
    const lat = parseFloat(item.lat);
    const lon = parseFloat(item.lon);
    if (homeLat && !isNaN(lat) && !isNaN(lon)) {
      const d = haversineKm(homeLat, homeLon, lat, lon);
      distText = `<span style="color:var(--accent);font-size:11px;margin-left:auto;white-space:nowrap">${d.toFixed(1)} km away</span>`;
    }

    div.innerHTML = `
      <span class="suggestion-icon">📍</span>
      <div class="suggestion-text">
        <span class="suggestion-title">${mainTitle}</span>
        <span class="suggestion-subtitle">${subTitle}</span>
      </div>
      ${distText}
    `;

    div.addEventListener('click', () => {
      selectSuggestion(item);
    });

    placeSuggestions.appendChild(div);
  });

  if (searchPopover) searchPopover.classList.remove('hidden');
}

function highlightSuggestion(items) {
  items.forEach((el, i) => {
    el.classList.toggle('active', i === activeSuggestionIdx);
    if (i === activeSuggestionIdx) el.scrollIntoView({ block: 'nearest' });
  });
}

function selectSuggestion(item) {
  const lat = parseFloat(item.lat);
  const lon = parseFloat(item.lon);
  const parts = (item.display_name || '').split(',').map(s => s.trim());
  const mainTitle = parts.slice(0, 2).join(', ');

  placeInput.value = mainTitle;
  if (btnClearSearch) btnClearSearch.classList.remove('hidden');
  setHome(lat, lon, mainTitle);
  map.flyTo([lat, lon], 14, { duration: 1.2 });
  closeSuggestions();
  showToast(`📍 Set home to ${mainTitle}`);
}

function closeSuggestions() {
  if (searchPopover) {
    searchPopover.classList.add('hidden');
  }
  if (placeSuggestions) {
    placeSuggestions.innerHTML = '';
  }
  activeSuggestionIdx = -1;
  currentSuggestions = [];
}

// Quick hub chips click listener
document.querySelectorAll('.hub-pill').forEach(pill => {
  pill.addEventListener('click', () => {
    const lat = parseFloat(pill.dataset.lat);
    const lon = parseFloat(pill.dataset.lon);
    const name = pill.dataset.name;
    if (placeInput) placeInput.value = name;
    if (btnClearSearch) btnClearSearch.classList.remove('hidden');
    setHome(lat, lon, name);
    map.flyTo([lat, lon], 14, { duration: 1.2 });
    closeSuggestions();
    showToast(`📍 Flew to ${name}`);
  });
});

// Click outside closes suggestions
document.addEventListener('click', (e) => {
  const searchSection = document.getElementById('search-section');
  if (searchSection && !searchSection.contains(e.target)) {
    closeSuggestions();
  }
});

// ── Tabs ──────────────────────────────────────────────────
document.querySelectorAll('.tab-btn').forEach(btn => {
  btn.addEventListener('click', () => {
    switchTab(btn.dataset.tab);
  });
});

// ── Scan controls ─────────────────────────────────────────
document.getElementById('btn-start').addEventListener('click', startScan);
document.getElementById('btn-pause').addEventListener('click', pauseScan);
document.getElementById('btn-resume').addEventListener('click', resumeScan);
document.getElementById('btn-stop').addEventListener('click', stopScan);

async function startScan() {
  if (!homeLat) return alert('Click the map to set your home location first.');
  const product = document.getElementById('product-input').value.trim();
  if (!product) return alert('Enter a product name.');

  const userConfig = getUserSettings();

  const body = {
    home_lat: homeLat,
    home_lon: homeLon,
    product_query: product,
    product_id: product.match(/^\d+$/) ? product : null,
    block_km: getSelectedBlockKm(),
    radius_km: getSelectedRadiusKm(),
    mode: document.querySelector('input[name="mode"]:checked').value,
    fast_rescan: document.getElementById('fast-rescan-check') ? document.getElementById('fast-rescan-check').checked : true,
    bounds: customBounds,
    user_config: {
      auth_token: userConfig.authToken || null,
      session_cookie: userConfig.sessionCookie || null,
      device_id: userConfig.deviceId || null,
      session_uuid: userConfig.sessionUuid || null,
      use_mock_adapter: userConfig.useMockAdapter,
      telegram_bot_token: userConfig.telegramBotToken || null,
      telegram_chat_id: userConfig.telegramChatId || null,
      min_delay_seconds: userConfig.minDelaySeconds ?? null,
      max_delay_seconds: userConfig.maxDelaySeconds ?? null,
      max_requests_per_minute: userConfig.maxRequestsPerMinute ?? null,
    }
  };

  // Clear previous state
  clearScanUI();
  isRunning = true; isPaused = false;
  currentProductQuery = product;
  resolvedProductName = null;
  scanStartTime = Date.now();
  setControls('running');

  try {
    const res = await fetch(`${API_BASE}/api/scans`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    const { scan_id } = await res.json();
    currentScanId = scan_id;
    startElapsedTimer();
    subscribeToEvents(scan_id);
  } catch (err) {
    setStatus(`Error starting scan: ${err.message}`, 'red');
    setControls('idle');
    isRunning = false;
  }
}

async function pauseScan() {
  if (!currentScanId) return;
  await fetch(`${API_BASE}/api/scans/${currentScanId}/pause`, { method: 'POST' });
  isPaused = true;
  setControls('paused');
  setStatus('Paused.');
}

async function resumeScan() {
  if (!currentScanId) return;
  await fetch(`${API_BASE}/api/scans/${currentScanId}/resume`, { method: 'POST' });
  isPaused = false;
  setControls('running');
  setStatus('Resumed.');
}

async function stopScan() {
  if (!currentScanId) return;
  await fetch(`${API_BASE}/api/scans/${currentScanId}/stop`, { method: 'POST' });
  if (eventSource) { eventSource.close(); eventSource = null; }
  isRunning = false; isPaused = false;
  setControls('idle');
  stopElapsedTimer();
  setStatus('Scan stopped.');
}

// ── SSE event subscription ────────────────────────────────
function subscribeToEvents(scanId) {
  if (eventSource) eventSource.close();
  eventSource = new EventSource(`${API_BASE}/api/scans/${scanId}/events`);

  eventSource.addEventListener('plan', (e) => {
    const { blocks } = JSON.parse(e.data);
    totalBlocks = blocks.length;
    renderBlockPlan(blocks);
    document.getElementById('progress-section').classList.remove('hidden');
  });

  eventSource.addEventListener('cached_check_start', (e) => {
    const { count } = JSON.parse(e.data);
    setStatus(`⚡ Checking ${count} known dark store(s) first…`);
  });

  eventSource.addEventListener('block_start', (e) => {
    const d = JSON.parse(e.data);
    updateBlock(d.idx, 'CHECKING');
    const blockNum = d.idx + 1;
    const total = d.total || totalBlocks;
    const distStr = (d.dist_km !== undefined) ? `(${d.dist_km.toFixed(1)} km)` : '';
    const coordsStr = (d.lat && d.lon) ? `at [${d.lat.toFixed(4)}, ${d.lon.toFixed(4)}]` : '';
    
    // Explicit console.log as requested
    console.log(`%c[Scanning Block ${blockNum}/${total}]%c Checking ${coordsStr} ${distStr}...`, 'color:#ffd000;font-weight:bold', 'color:#e2e8f0');
    
    setStatus(`🔍 Scanning block ${blockNum}/${total} ${coordsStr} ${distStr}...`);
  });

  eventSource.addEventListener('block_result', (e) => {
    const d = JSON.parse(e.data);
    updateBlock(d.idx, d.status);
    doneBlocks = d.done;
    inStockCount = d.in_stock_count;
    errorCount = d.error_count;
    updateProgress();
    logDebug(d);

    if (d.product_name) {
      setResolvedProductName(d.product_name);
    }

    const blockNum = d.idx + 1;
    const total = d.total || totalBlocks;
    const isFound = (d.status === 'IN_STOCK');
    const statusColor = isFound ? '#22c55e' : '#ef4444';
    const statusIcon = isFound ? '✔ IN STOCK' : '✘ NOT FOUND';
    const storeInfo = d.store_name ? `| Store: ${d.store_name}` : (d.store_id ? `| Store: #${d.store_id}` : '');
    const priceInfo = d.price ? `| Price: ₹${d.price}` : '';
    const prodInfo = (d.product_name || resolvedProductName) ? `| Product: ${d.product_name || resolvedProductName}` : '';

    // Explicit console.log as requested
    console.log(`%c[Block ${blockNum}/${total}] ${statusIcon}%c ${storeInfo} ${priceInfo} ${prodInfo}`, `color:${statusColor};font-weight:bold`, 'color:#cbd5e1');
  });

  eventSource.addEventListener('store_found', (e) => {
    const d = JSON.parse(e.data);
    if (d.product_name) setResolvedProductName(d.product_name);
    updateStoreMarker(d);
    if (d.in_stock) addResult(d);
  });

  eventSource.addEventListener('paused', () => {
    setStatus('Paused — waiting to resume…');
  });

  eventSource.addEventListener('breaker_open', (e) => {
    const { cooldown_remaining } = JSON.parse(e.data);
    showBreakerBanner(Math.ceil(cooldown_remaining));
  });

  eventSource.addEventListener('done', (e) => {
    const d = JSON.parse(e.data);
    if (d.product_name) setResolvedProductName(d.product_name);
    isRunning = false;
    setControls('idle');
    stopElapsedTimer();
    closeBreakerBanner();
    const prodTitle = resolvedProductName || currentProductQuery || 'Product';
    if (d.in_stock_count > 0) {
      setStatus(`✅ Done — found stock in ${d.in_stock_count} store(s) for "${prodTitle}".`, 'green');
      switchTab('results');
    } else {
      setStatus(`❌ "${prodTitle}" not found anywhere within the scan radius.`, 'red');
    }
    if (eventSource) { eventSource.close(); eventSource = null; }
  });

  eventSource.addEventListener('error', (e) => {
    let msg = 'Scan error';
    try { msg = JSON.parse(e.data).message; } catch {}
    setStatus(`⚠️ ${msg}`, 'red');
    isRunning = false;
    setControls('idle');
    stopElapsedTimer();
    if (eventSource) { eventSource.close(); eventSource = null; }
  });

  eventSource.onerror = () => {
    if (!isRunning) return;
    setStatus('Connection lost. Scan may still be running on the server.', 'orange');
  };
}

// ── Block rendering ───────────────────────────────────────
const BLOCK_KM_TO_DEG = 1.5 / 111.0;

function renderBlockPlan(blocks) {
  // Remove old layers
  Object.values(blockLayers).forEach(l => map.removeLayer(l));
  blockLayers = {};

  blocks.forEach(b => {
    const latOff = BLOCK_KM_TO_DEG / 2;
    const lonOff = BLOCK_KM_TO_DEG / (2 * Math.cos(b.center_lat * Math.PI / 180));
    const rect = L.rectangle([
      [b.center_lat - latOff, b.center_lon - lonOff],
      [b.center_lat + latOff, b.center_lon + lonOff],
    ], {
      color: blockColor('QUEUED'),
      weight: 0.5,
      opacity: 0.6,
      fillOpacity: 0.25,
      fillColor: blockColor('QUEUED'),
    }).addTo(map);
    blockLayers[b.idx] = rect;
  });
}

function updateBlock(idx, status) {
  const rect = blockLayers[idx];
  if (!rect) return;
  const color = blockColor(status);
  if (status === 'CHECKING') {
    rect.setStyle({
      color: '#ffd000',
      fillColor: '#ffd000',
      weight: 2,
      opacity: 0.95,
      fillOpacity: 0.65,
    });
  } else if (status === 'IN_STOCK') {
    rect.setStyle({
      color: '#22c55e',
      fillColor: '#22c55e',
      weight: 2,
      opacity: 1.0,
      fillOpacity: 0.55,
    });
  } else if (status === 'OUT_OF_STOCK' || status === 'NOT_SERVICEABLE') {
    rect.setStyle({
      color: '#ef4444',
      fillColor: '#ef4444',
      weight: 1,
      opacity: 0.85,
      fillOpacity: 0.45,
    });
  } else {
    rect.setStyle({
      color: color,
      fillColor: color,
      weight: 0.5,
      opacity: 0.6,
      fillOpacity: 0.25,
    });
  }
}

// ── Store markers ─────────────────────────────────────────
function updateStoreMarker(d) {
  const prodTitle = d.product_name || resolvedProductName || '';
  const prodHtml = prodTitle ? `<br><b>Product:</b> ${prodTitle}` : '';
  const priceHtml = d.price ? `<br><b>Price:</b> ₹${d.price.toFixed(2)}` : '';
  const icon = L.divIcon({
    className: '',
    html: `<div style="background:${d.in_stock ? '#22c55e' : '#ef4444'};color:#fff;font-size:11px;font-weight:700;padding:4px 7px;border-radius:12px;white-space:nowrap;box-shadow:0 2px 8px rgba(0,0,0,0.5)">${d.store_name || d.store_id}</div>`,
    iconSize: [0, 0],
    iconAnchor: [0, 0],
  });
  if (storeMarkers[d.store_id]) {
    storeMarkers[d.store_id].setLatLng([d.centroid_lat, d.centroid_lon]).setIcon(icon);
  } else {
    storeMarkers[d.store_id] = L.marker([d.centroid_lat, d.centroid_lon], { icon, zIndexOffset: 500 })
      .bindPopup(`<b>${d.store_name || d.store_id}</b>${prodHtml}${priceHtml}<br>${d.dist_km.toFixed(1)} km from home`)
      .addTo(map);
  }
}

// ── Results panel ─────────────────────────────────────────
function addResult(d) {
  if (d.product_name) setResolvedProductName(d.product_name);
  results.push(d);
  results.sort((a, b) => a.dist_km - b.dist_km);
  renderResults();
  const badge = document.getElementById('results-badge');
  badge.textContent = results.length;
  badge.classList.remove('hidden');
}

function renderResults() {
  const list = document.getElementById('results-list');
  const empty = document.getElementById('results-empty');
  list.innerHTML = '';
  if (results.length === 0) { empty.classList.remove('hidden'); return; }
  empty.classList.add('hidden');
  results.forEach((r, i) => {
    const mapsUrl = `https://www.google.com/maps/search/?api=1&query=${r.best_lat || r.centroid_lat},${r.best_lon || r.centroid_lon}`;
    const coords = `${(r.best_lat || r.centroid_lat).toFixed(6)},${(r.best_lon || r.centroid_lon).toFixed(6)}`;
    const prodTitle = r.product_name || resolvedProductName || currentProductQuery || 'Product';
    const card = document.createElement('div');
    card.className = `result-card${i === 0 ? ' top' : ''}`;
    card.innerHTML = `
      <div class="result-header">
        <span class="result-rank">#${i + 1}${i === 0 ? ' · Nearest' : ''}</span>
        <span class="result-dist">${r.dist_km.toFixed(1)} km</span>
      </div>
      <div class="result-product-title" style="color:var(--accent);font-size:14px;font-weight:700;margin-bottom:4px">📦 ${prodTitle}</div>
      <div class="result-name" style="font-size:13px;color:#e2e8f0;margin-bottom:4px">🏬 ${r.store_name || r.store_id}</div>
      ${r.price ? `<div class="result-price" style="font-size:16px;color:var(--green);font-weight:800;margin-bottom:8px">₹${r.price.toFixed(2)}</div>` : ''}
      <div class="result-actions">
        <a href="${mapsUrl}" target="_blank" class="btn-maps">📍 Open in Maps</a>
        <button class="btn-copy" onclick="copyCoords('${coords}')">📋 Copy pin</button>
      </div>`;
    list.appendChild(card);
  });
}

function copyCoords(coords) {
  navigator.clipboard.writeText(coords).then(() => {
    setStatus(`Copied: ${coords}`, 'green');
  });
}

// ── Progress UI ───────────────────────────────────────────
function updateProgress() {
  const pct = totalBlocks ? (doneBlocks / totalBlocks * 100) : 0;
  document.getElementById('progress-bar').style.width = pct + '%';
  document.getElementById('stat-checked').textContent = `${doneBlocks}/${totalBlocks} checked`;
  document.getElementById('stat-instock').textContent = `${inStockCount} in stock`;
  document.getElementById('stat-errors').textContent = `${errorCount} errors`;
  if (doneBlocks > 0 && scanStartTime) {
    const elapsed = (Date.now() - scanStartTime) / 1000;
    const rate = doneBlocks / elapsed;
    const remaining = rate > 0 ? (totalBlocks - doneBlocks) / rate : 0;
    document.getElementById('stat-remaining').textContent = `~${formatTime(remaining)} remaining`;
  }
}

function startElapsedTimer() {
  stopElapsedTimer();
  elapsedTimer = setInterval(() => {
    if (scanStartTime) {
      const elapsed = (Date.now() - scanStartTime) / 1000;
      document.getElementById('stat-elapsed').textContent = formatTime(elapsed) + ' elapsed';
    }
  }, 1000);
}

function stopElapsedTimer() {
  if (elapsedTimer) { clearInterval(elapsedTimer); elapsedTimer = null; }
}

function formatTime(secs) {
  const m = Math.floor(secs / 60), s = Math.floor(secs % 60);
  return m > 0 ? `${m}m ${s}s` : `${s}s`;
}

// ── Debug log ─────────────────────────────────────────────
function logDebug(d) {
  const log = document.getElementById('debug-log');
  const time = new Date().toLocaleTimeString();
  const entry = document.createElement('div');
  entry.className = `debug-entry ${d.status.toLowerCase()}`;
  entry.innerHTML = `<span class="debug-time">${time}</span> Block ${d.idx} → <b>${d.status}</b>${d.store_name ? ` | ${d.store_name}` : ''}${d.price ? ` | ₹${d.price}` : ''}`;
  log.prepend(entry);
  if (log.children.length > 100) log.removeChild(log.lastChild);
}

document.getElementById('btn-clear-debug').addEventListener('click', () => {
  document.getElementById('debug-log').innerHTML = '';
});

// ── Status helpers ────────────────────────────────────────
function setStatus(msg, color = '') {
  const el = document.getElementById('status-message');
  el.textContent = msg;
  el.style.color = color === 'green' ? 'var(--green)' : color === 'red' ? 'var(--red)' : color === 'orange' ? 'var(--orange)' : 'var(--text-muted)';
}

function setControls(state) {
  const start = document.getElementById('btn-start');
  const pause = document.getElementById('btn-pause');
  const resume = document.getElementById('btn-resume');
  const stop = document.getElementById('btn-stop');
  start.classList.toggle('hidden', state !== 'idle');
  pause.classList.toggle('hidden', state !== 'running');
  resume.classList.toggle('hidden', state !== 'paused');
  stop.classList.toggle('hidden', state === 'idle');
}

function switchTab(name) {
  document.querySelectorAll('.tab-btn').forEach(b => b.classList.toggle('active', b.dataset.tab === name));
  document.querySelectorAll('.tab-content').forEach(c => {
    if (c.id === 'tab-' + name) { c.classList.remove('hidden'); c.classList.add('active'); }
    else { c.classList.remove('active'); c.classList.add('hidden'); }
  });
}

function clearScanUI() {
  Object.values(blockLayers).forEach(l => map.removeLayer(l));
  Object.values(storeMarkers).forEach(l => map.removeLayer(l));
  previewChunkLayers.forEach(l => map.removeLayer(l));
  previewChunkLayers = [];
  blockLayers = {}; storeMarkers = {};
  results = []; doneBlocks = 0; inStockCount = 0; errorCount = 0;
  resolvedProductName = null;
  const banner = document.getElementById('product-identified-banner');
  if (banner) banner.classList.add('hidden');
  document.getElementById('results-list').innerHTML = '';
  document.getElementById('results-empty').classList.remove('hidden');
  document.getElementById('results-badge').classList.add('hidden');
  document.getElementById('debug-log').innerHTML = '';
  document.getElementById('progress-bar').style.width = '0%';
  setStatus('');
}

// ── Breaker banner ────────────────────────────────────────
let breakerTimer = null;
function showBreakerBanner(seconds) {
  const banner = document.getElementById('breaker-banner');
  const countdown = document.getElementById('breaker-countdown');
  banner.classList.remove('hidden');
  let remaining = seconds;
  countdown.textContent = remaining;
  if (breakerTimer) clearInterval(breakerTimer);
  breakerTimer = setInterval(() => {
    remaining--;
    countdown.textContent = remaining;
    if (remaining <= 0) closeBreakerBanner();
  }, 1000);
}
function closeBreakerBanner() {
  document.getElementById('breaker-banner').classList.add('hidden');
  if (breakerTimer) { clearInterval(breakerTimer); breakerTimer = null; }
}

// ── History modal ─────────────────────────────────────────
document.getElementById('btn-history').addEventListener('click', async () => {
  const modal = document.getElementById('history-modal');
  modal.classList.remove('hidden');
  const list = document.getElementById('history-list');
  list.innerHTML = '<p style="color:var(--text-muted);font-size:13px">Loading…</p>';
  try {
    const res = await fetch(`${API_BASE}/api/history`);
    const { scans } = await res.json();
    if (scans.length === 0) {
      list.innerHTML = '<p style="color:var(--text-muted);font-size:13px">No scans yet.</p>';
      return;
    }
    list.innerHTML = scans.map(s => `
      <div class="history-item" onclick="loadHistoryScan('${s.id}')">
        <div class="hist-product">🔍 ${s.product_query}</div>
        <div class="hist-meta">${new Date(s.created_at).toLocaleString()} · ${s.radius_km}km radius · ${s.in_stock_count || 0} hits · <b>${s.status}</b></div>
      </div>`).join('');
  } catch (e) {
    list.innerHTML = `<p style="color:var(--red);font-size:13px">Error: ${e.message}</p>`;
  }
});

document.getElementById('btn-close-history').addEventListener('click', () => {
  document.getElementById('history-modal').classList.add('hidden');
});

async function loadHistoryScan(id) {
  document.getElementById('history-modal').classList.add('hidden');
  try {
    const res = await fetch(`${API_BASE}/api/scans/${id}`);
    const scan = await res.json();
    clearScanUI();
    setHome(scan.home_lat, scan.home_lon);
    map.setView([scan.home_lat, scan.home_lon], 13);
    document.getElementById('product-input').value = scan.product_query;
    // Render final block states
    scan.blocks.forEach(b => {
      const latOff = scan.block_km / 111.0 / 2;
      const lonOff = scan.block_km / (111.0 * Math.cos(b.center_lat * Math.PI / 180)) / 2;
      const rect = L.rectangle([
        [b.center_lat - latOff, b.center_lon - lonOff],
        [b.center_lat + latOff, b.center_lon + lonOff],
      ], {
        color: blockColor(b.status),
        weight: 0.5,
        fillOpacity: 0.4,
        fillColor: blockColor(b.status),
      }).addTo(map);
      blockLayers[b.idx] = rect;
    });
    setStatus(`Loaded scan from ${new Date(scan.created_at).toLocaleString()} — ${scan.in_stock_count || 0} hits`);
  } catch (e) {
    setStatus(`Error loading scan: ${e.message}`, 'red');
  }
}

// ── Phase 5: Watch Mode & Telegram ─────────────────────────
document.getElementById('btn-watch').addEventListener('click', async () => {
  if (!homeLat) return alert('Click the map to set your home location first.');
  const product = document.getElementById('product-input').value.trim();
  if (!product) return alert('Enter a product name or ID to watch.');

  const userConfig = getUserSettings();

  try {
    const res = await fetch(`${API_BASE}/api/watch/start`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        home_lat: homeLat,
        home_lon: homeLon,
        product_query: product,
        interval_minutes: 20,
        user_config: {
          auth_token: userConfig.authToken || null,
          session_cookie: userConfig.sessionCookie || null,
          device_id: userConfig.deviceId || null,
          session_uuid: userConfig.sessionUuid || null,
          use_mock_adapter: userConfig.useMockAdapter,
          telegram_bot_token: userConfig.telegramBotToken || null,
          telegram_chat_id: userConfig.telegramChatId || null,
        }
      }),
    });
    const d = await res.json();
    updateWatchUI(true, product);
    setStatus(`👁️ Watch mode active for "${product}". Checking every 20m.`, 'green');
    showToast(`👁️ Watch mode started for ${product}`);
  } catch (e) {
    alert('Failed to start watch mode: ' + e.message);
  }
});

document.getElementById('btn-stop-watch').addEventListener('click', async () => {
  try {
    await fetch(`${API_BASE}/api/watch/stop`, { method: 'POST' });
    updateWatchUI(false);
    setStatus('Watch mode stopped.');
    showToast('Watch mode stopped');
  } catch (e) {
    alert('Failed to stop watch: ' + e.message);
  }
});

function updateWatchUI(active, product = '') {
  const bar = document.getElementById('watch-badge-bar');
  const label = document.getElementById('watch-product-label');
  if (active) {
    bar.classList.remove('hidden');
    if (label && product) label.textContent = product;
  } else {
    bar.classList.add('hidden');
  }
}

document.getElementById('btn-test-telegram').addEventListener('click', async () => {
  const userConfig = getUserSettings();
  setStatus('Testing Telegram bot connection…');
  try {
    const res = await fetch(`${API_BASE}/api/telegram/test`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        bot_token: userConfig.telegramBotToken || null,
        chat_id: userConfig.telegramChatId || null,
      }),
    });
    const d = await res.json();
    if (d.ok) {
      setStatus('✅ Telegram test message sent! Check your Telegram chat.', 'green');
      showToast('✅ Telegram test sent!');
    } else {
      setStatus(`⚠️ Telegram test failed: ${d.error || 'Check bot token & chat ID in Settings'}`, 'orange');
    }
  } catch (e) {
    setStatus(`Error testing Telegram: ${e.message}`, 'red');
  }
});

// ── User Settings & LocalStorage ──────────────────────────
const USER_SETTINGS_KEY = 'blinkit_user_settings';

function getUserSettings() {
  try {
    const raw = localStorage.getItem(USER_SETTINGS_KEY);
    return raw ? JSON.parse(raw) : {};
  } catch (e) {
    return {};
  }
}

function saveUserSettings(settings) {
  try {
    localStorage.setItem(USER_SETTINGS_KEY, JSON.stringify(settings));
    updateAdapterBadge();
    showToast('💾 Settings saved to browser storage!');
  } catch (e) {
    alert('Failed to save settings: ' + e.message);
  }
}

function updateAdapterBadge() {
  const badge = document.getElementById('adapter-badge');
  if (!badge) return;
  const cfg = getUserSettings();

  if (cfg.useMockAdapter === true) {
    badge.textContent = 'MOCK';
    badge.style.background = '#ffd000';
    badge.style.color = '#000';
    badge.title = 'Mock Adapter: Simulated Delhi test stores';
  } else if (cfg.sessionCookie && cfg.sessionCookie.trim().length > 10) {
    badge.textContent = 'LIVE (Custom)';
    badge.style.background = '#38bdf8';
    badge.style.color = '#000';
    badge.title = 'Live API: Using your custom browser cookies';
  } else {
    badge.textContent = 'LIVE (Auto)';
    badge.style.background = '#22c55e';
    badge.style.color = '#fff';
    badge.title = 'Live API: Zero-config automatic Blinkit session';
  }
}

function initSettingsModal() {
  const modal = document.getElementById('settings-modal');
  const btnSettings = document.getElementById('btn-settings');
  const btnClose = document.getElementById('btn-close-settings');
  const btnSave = document.getElementById('btn-save-settings');
  const btnReset = document.getElementById('btn-reset-settings');
  const btnTestTg = document.getElementById('btn-test-tg-settings');
  const btnUseCoords = document.getElementById('btn-use-pin-coords');
  const btnOpenGuide = document.getElementById('btn-open-guide-from-settings');
  const btnTestBlinkit = document.getElementById('btn-test-blinkit-session');

  if (btnTestBlinkit) {
    btnTestBlinkit.addEventListener('click', async () => {
      const statusEl = document.getElementById('blinkit-test-status');
      statusEl.innerHTML = '<span style="color:var(--text-muted)">⏳ Connecting to Blinkit & acquiring session cookies…</span>';
      try {
        const res = await fetch(`${API_BASE}/api/blinkit/session/test`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            lat: homeLat || 28.643168,
            lon: homeLon || 77.047642,
            user_config: {
              auth_token: document.getElementById('cfg-token').value.trim() || null,
              session_cookie: document.getElementById('cfg-cookie').value.trim() || null,
              device_id: document.getElementById('cfg-device-id').value.trim() || null,
              session_uuid: document.getElementById('cfg-session-uuid').value.trim() || null,
            }
          }),
        });
        const d = await res.json();
        if (d.ok) {
          const cookiesStr = (d.cookies_acquired || []).join(', ') || 'active';
          statusEl.innerHTML = `<span style="color:var(--green)">✅ Live session OK! Verified <b>${d.product_name || '561268'}</b> (${d.status}) · Cookies: <code>${cookiesStr}</code></span>`;
        } else {
          statusEl.innerHTML = `<span style="color:var(--orange)">⚠️ Check returned ${d.status}: ${d.error || 'Try adding a custom Cookie or switching to Mock mode'}</span>`;
        }
      } catch (err) {
        statusEl.innerHTML = `<span style="color:var(--red)">❌ Error: ${err.message}</span>`;
      }
    });
  }

  if (btnSettings) {
    btnSettings.addEventListener('click', () => {
      populateSettingsForm();
      modal.classList.remove('hidden');
    });
  }

  if (btnClose) {
    btnClose.addEventListener('click', () => {
      modal.classList.add('hidden');
    });
  }

  if (btnOpenGuide) {
    btnOpenGuide.addEventListener('click', () => {
      modal.classList.add('hidden');
      document.getElementById('guide-modal').classList.remove('hidden');
    });
  }

  // Settings subnav tabs
  document.querySelectorAll('.settings-tab-btn').forEach(btn => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('.settings-tab-btn').forEach(b => b.classList.remove('active'));
      document.querySelectorAll('.stab-content').forEach(c => {
        c.classList.remove('active');
        c.classList.add('hidden');
      });
      btn.classList.add('active');
      const target = document.getElementById('stab-' + btn.dataset.stab);
      if (target) {
        target.classList.remove('hidden');
        target.classList.add('active');
      }
    });
  });

  if (btnUseCoords) {
    btnUseCoords.addEventListener('click', () => {
      if (homeLat && homeLon) {
        document.getElementById('cfg-def-lat').value = homeLat.toFixed(6);
        document.getElementById('cfg-def-lon').value = homeLon.toFixed(6);
        showToast('📍 Copied current pin coordinates');
      } else {
        alert('Set a pin on the map first.');
      }
    });
  }

  if (btnTestTg) {
    btnTestTg.addEventListener('click', async () => {
      const token = document.getElementById('cfg-tg-token').value.trim();
      const chat = document.getElementById('cfg-tg-chat').value.trim();
      const statusEl = document.getElementById('tg-test-status');

      if (!token || !chat) {
        statusEl.innerHTML = '<span style="color:var(--orange)">⚠️ Enter bot token & chat ID first</span>';
        return;
      }

      statusEl.innerHTML = '<span style="color:var(--text-muted)">Testing connection…</span>';
      try {
        const res = await fetch(`${API_BASE}/api/telegram/test`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ bot_token: token, chat_id: chat }),
        });
        const d = await res.json();
        if (d.ok) {
          statusEl.innerHTML = '<span style="color:var(--green)">✅ Success! Test message sent to your Telegram.</span>';
        } else {
          statusEl.innerHTML = `<span style="color:var(--red)">❌ Failed: ${d.error || 'Invalid token or chat ID'}</span>`;
        }
      } catch (err) {
        statusEl.innerHTML = `<span style="color:var(--red)">❌ Network error: ${err.message}</span>`;
      }
    });
  }

  if (btnSave) {
    btnSave.addEventListener('click', () => {
      const modeVal = document.querySelector('input[name="cfg-adapter-mode"]:checked')?.value;
      const settings = {
        useMockAdapter: (modeVal === 'mock'),
        sessionCookie: document.getElementById('cfg-cookie').value.trim(),
        authToken: document.getElementById('cfg-token').value.trim(),
        deviceId: document.getElementById('cfg-device-id').value.trim(),
        sessionUuid: document.getElementById('cfg-session-uuid').value.trim(),
        telegramBotToken: document.getElementById('cfg-tg-token').value.trim(),
        telegramChatId: document.getElementById('cfg-tg-chat').value.trim(),
        defaultLat: parseFloat(document.getElementById('cfg-def-lat').value) || null,
        defaultLon: parseFloat(document.getElementById('cfg-def-lon').value) || null,
        minDelaySeconds: parseFloat(document.getElementById('cfg-min-delay').value) || 1.5,
        maxDelaySeconds: parseFloat(document.getElementById('cfg-max-delay').value) || 3.0,
        maxRequestsPerMinute: parseInt(document.getElementById('cfg-max-rpm').value, 10) || 20,
      };

      saveUserSettings(settings);
      modal.classList.add('hidden');
    });
  }

  if (btnReset) {
    btnReset.addEventListener('click', async () => {
      if (!confirm('Reset all settings to server defaults?')) return;
      localStorage.removeItem(USER_SETTINGS_KEY);
      await seedSettingsFromServerDefaults();
      populateSettingsForm();
      updateAdapterBadge();
      showToast('↺ Reset settings to server defaults');
    });
  }
}

function populateSettingsForm() {
  const cfg = getUserSettings();
  const mockRadio = document.querySelector(`input[name="cfg-adapter-mode"][value="${cfg.useMockAdapter ? 'mock' : 'live'}"]`);
  if (mockRadio) mockRadio.checked = true;

  document.getElementById('cfg-cookie').value = cfg.sessionCookie || '';
  document.getElementById('cfg-token').value = cfg.authToken || '';
  document.getElementById('cfg-device-id').value = cfg.deviceId || '';
  document.getElementById('cfg-session-uuid').value = cfg.sessionUuid || '';
  document.getElementById('cfg-tg-token').value = cfg.telegramBotToken || '';
  document.getElementById('cfg-tg-chat').value = cfg.telegramChatId || '';
  document.getElementById('cfg-def-lat').value = cfg.defaultLat || '';
  document.getElementById('cfg-def-lon').value = cfg.defaultLon || '';
  document.getElementById('cfg-min-delay').value = cfg.minDelaySeconds || 1.5;
  document.getElementById('cfg-max-delay').value = cfg.maxDelaySeconds || 3.0;
  document.getElementById('cfg-max-rpm').value = cfg.maxRequestsPerMinute || 20;
  document.getElementById('tg-test-status').innerHTML = '';
}

async function seedSettingsFromServerDefaults() {
  try {
    const res = await fetch(`${API_BASE}/api/config/defaults`);
    if (!res.ok) return;
    const d = await res.json();
    const defaults = {
      useMockAdapter: d.use_mock_adapter || false,
      sessionCookie: d.session_cookie || '',
      authToken: d.auth_token || '',
      deviceId: d.device_id || '',
      sessionUuid: d.session_uuid || '',
      telegramBotToken: d.telegram_bot_token || '',
      telegramChatId: d.telegram_chat_id || '',
      defaultLat: d.default_lat || 28.643168,
      defaultLon: d.default_lon || 77.047642,
      minDelaySeconds: d.min_delay_seconds || 1.5,
      maxDelaySeconds: d.max_delay_seconds || 3.0,
      maxRequestsPerMinute: d.max_requests_per_minute || 20,
    };
    saveUserSettings(defaults);
    return defaults;
  } catch (e) {
    console.debug('Could not seed config defaults:', e);
  }
}

// ── Setup Guide Modal ─────────────────────────────────────
function initGuideModal() {
  const modal = document.getElementById('guide-modal');
  const btnGuide = document.getElementById('btn-guide');
  const btnClose = document.getElementById('btn-close-guide');

  if (btnGuide) {
    btnGuide.addEventListener('click', () => {
      modal.classList.remove('hidden');
    });
  }

  if (btnClose) {
    btnClose.addEventListener('click', () => {
      modal.classList.add('hidden');
    });
  }

  // Guide tabs
  document.querySelectorAll('.guide-tab-btn').forEach(btn => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('.guide-tab-btn').forEach(b => b.classList.remove('active'));
      document.querySelectorAll('.gtab-content').forEach(c => {
        c.classList.remove('active');
        c.classList.add('hidden');
      });
      btn.classList.add('active');
      const target = document.getElementById('gtab-' + btn.dataset.gtab);
      if (target) {
        target.classList.remove('hidden');
        target.classList.add('active');
      }
    });
  });
}

// ── Health check & Initialization ─────────────────────────
async function checkHealth() {
  try {
    const res = await fetch(`${API_BASE}/api/health`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const h = await res.json();

    // Check if user has settings in localStorage; if not, seed from server defaults
    let cfg = getUserSettings();
    if (!cfg.sessionCookie && !cfg.useMockAdapter && !cfg.defaultLat) {
      cfg = await seedSettingsFromServerDefaults() || {};
    }

    updateAdapterBadge();
    if (h.watch_mode_active) updateWatchUI(true);

    const prodInput = document.getElementById('product-input');
    if (prodInput && !prodInput.value) {
      prodInput.value = '561268';
    }

    const initLat = cfg.defaultLat || h.default_lat || 28.643168;
    const initLon = cfg.defaultLon || h.default_lon || 77.047642;

    if (!homeLat) {
      setHome(initLat, initLon);
      map.setView([initLat, initLon], 13);
      setStatus(`📍 Ready. Centered at (${initLat.toFixed(4)}, ${initLon.toFixed(4)})`);
    }

    // Initialize sliders labels
    onBlockSliderUpdate(getSelectedBlockKm());
    onRadiusSliderUpdate(getSelectedRadiusKm());

  } catch (err) {
    setStatus('⚠️ Backend not reachable. Ensure the server is running on http://127.0.0.1:8000', 'orange');
  }
}

initSettingsModal();
initGuideModal();
checkHealth();

// ── Load known stores on startup (FR7) ─────────────────────
async function loadKnownStores() {
  try {
    const res = await fetch(`${API_BASE}/api/stores`);
    const { stores } = await res.json();
    if (stores && stores.length > 0) {
      stores.forEach(s => {
        if (!storeMarkers[s.store_id]) {
          const icon = L.divIcon({
            className: '',
            html: `<div style="background:#334155;color:#e2e8f0;font-size:11px;font-weight:600;padding:3px 6px;border-radius:10px;white-space:nowrap;border:1px solid #475569">🏬 ${s.name || s.store_id}</div>`,
            iconSize: [0, 0],
            iconAnchor: [0, 0],
          });
          storeMarkers[s.store_id] = L.marker([s.centroid_lat, s.centroid_lon], { icon, zIndexOffset: 200 })
            .bindPopup(`<b>${s.name || s.store_id}</b><br>Centroid: ${s.centroid_lat.toFixed(4)}, ${s.centroid_lon.toFixed(4)}<br>Samples: ${s.sample_count}`)
            .addTo(map);
        }
      });
    }
  } catch (e) {
    console.debug('Could not load stores on startup:', e);
  }
}
loadKnownStores();
