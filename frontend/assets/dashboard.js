/* =====================================================
   AMBULANCE DISPATCH SYSTEM — DASHBOARD JS
   ===================================================== */

'use strict';

// ── State ────────────────────────────────────────────
let map = null;
let ws = null;
let wsConnected = false;

const state = {
  ambulances: {},
  hospitals: {},
  emergencies: {},
  signals: {},
  hotspots: [],
  metrics: {}
};

const markers = {
  ambulances: {},
  hospitals: {},
  emergencies: {},
  signals: {}
};

const routes = {}; // emergency_id → L.polyline
const hotspotLayers = []; // L.circle instances

// ETA countdown timers
const etaIntervals = {}; // emergency_id → { remaining, intervalId }

// Track known emergency IDs to detect new ones
const knownEmergencies = new Set();

// ── Emergency type icons ─────────────────────────────
const TYPE_ICONS = {
  cardiac:      '❤️',
  trauma:       '🩹',
  neuro:        '🧠',
  maternity:    '🤱',
  neonatal:     '👶',
  road_accident:'🚗',
  general:      '🏥',
  default:      '🚨'
};

function typeIcon(type) {
  return TYPE_ICONS[type] || TYPE_ICONS.default;
}

// ── Severity ordering ────────────────────────────────
const SEVERITY_ORDER = { critical: 0, high: 1, medium: 2, low: 3 };

// ── Status display ───────────────────────────────────
const STATUS_LABELS = {
  pending:           'PENDING',
  dispatched:        'DISPATCHED',
  at_scene:          'AT SCENE',
  en_route_hospital: 'EN ROUTE',
  completed:         'COMPLETED'
};

// ── Map Initialization ───────────────────────────────
function initMap() {
  map = L.map('map', {
    center: [17.3850, 78.4867],
    zoom: 12,
    zoomControl: true
  });

  L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
    attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    maxZoom: 18
  }).addTo(map);

  // Move zoom control to top-right
  map.zoomControl.setPosition('topright');
}

// ── WebSocket Management ─────────────────────────────
function connectWS() {
  try {
    ws = new WebSocket('ws://localhost:8000/ws');
  } catch (e) {
    scheduleReconnect();
    return;
  }

  ws.onopen = () => {
    wsConnected = true;
    setConnectionStatus(true);
    hideReconnectOverlay();
    showToast('Connected', 'Live data stream established.', 'success', '📡');
  };

  ws.onmessage = (e) => {
    try {
      const data = JSON.parse(e.data);
      if (data.type === 'update') handleUpdate(data);
    } catch (err) {
      console.warn('WS parse error:', err);
    }
  };

  ws.onclose = () => {
    wsConnected = false;
    setConnectionStatus(false);
    showReconnectOverlay();
    scheduleReconnect();
  };

  ws.onerror = () => {
    ws.close();
  };
}

function scheduleReconnect() {
  setTimeout(connectWS, 3000);
}

function setConnectionStatus(connected) {
  const dot = document.getElementById('live-dot');
  const badge = document.getElementById('live-badge');
  if (!dot || !badge) return;
  if (connected) {
    dot.classList.remove('offline');
    badge.textContent = ' LIVE';
  } else {
    dot.classList.add('offline');
    badge.textContent = ' RECONNECTING';
  }
}

function showReconnectOverlay() {
  const overlay = document.getElementById('reconnect-overlay');
  if (overlay) overlay.classList.add('active');
}

function hideReconnectOverlay() {
  const overlay = document.getElementById('reconnect-overlay');
  if (overlay) overlay.classList.remove('active');
}

// ── Main Update Handler ──────────────────────────────
function handleUpdate(data) {
  if (data.ambulances) updateAmbulances(data.ambulances);
  if (data.hospitals)  updateHospitals(data.hospitals);
  if (data.emergencies) updateEmergencies(data.emergencies);
  if (data.signals)    updateSignals(data.signals);
  if (data.metrics)    updateMetrics(data.metrics);
  if (data.hotspots)   updateHotspots(data.hotspots);
  updatePanels(data);
}

// ── Ambulances ───────────────────────────────────────
function updateAmbulances(ambulances) {
  const seen = new Set();

  ambulances.forEach(amb => {
    seen.add(amb.id);
    state.ambulances[amb.id] = amb;

    const latlng = [amb.lat, amb.lng];
    const iconHtml = makeAmbulanceIcon(amb.status);

    if (markers.ambulances[amb.id]) {
      // Update existing marker position and icon
      markers.ambulances[amb.id].setLatLng(latlng);
      markers.ambulances[amb.id].setIcon(iconHtml);
    } else {
      // Create new marker
      const marker = L.marker(latlng, { icon: iconHtml, zIndexOffset: 200 });
      marker.bindPopup(() => makeAmbulancePopup(amb), { maxWidth: 220 });
      marker.on('click', () => marker.openPopup());
      marker.addTo(map);
      markers.ambulances[amb.id] = marker;
    }

    // Update popup content when data refreshes
    markers.ambulances[amb.id].amb = amb;
  });

  // Remove stale markers
  Object.keys(markers.ambulances).forEach(id => {
    if (!seen.has(id)) {
      map.removeLayer(markers.ambulances[id]);
      delete markers.ambulances[id];
      delete state.ambulances[id];
    }
  });
}

function makeAmbulanceIcon(status) {
  const cls = status || 'available';
  return L.divIcon({
    className: '',
    html: `<div class="ambulance-marker ${cls}">🚑</div>`,
    iconSize: [32, 32],
    iconAnchor: [16, 16],
    popupAnchor: [0, -18]
  });
}

function makeAmbulancePopup(amb) {
  const a = state.ambulances[amb.id] || amb;
  const fuelColor = a.fuel > 50 ? '#3fb950' : a.fuel > 20 ? '#e3b341' : '#f85149';
  return `
    <div style="min-width:180px">
      <div class="popup-title">🚑 ${a.name}</div>
      <div class="popup-row">Status: <span>${(a.status || '').replace(/_/g,' ').toUpperCase()}</span></div>
      <div class="popup-row">Type: <span>${a.type || 'BLS'}</span></div>
      <div class="popup-row">Network: <span>${a.network || '108'}</span></div>
      <div class="popup-row">Crew: <span>${a.crew || 2}</span></div>
      <div class="popup-row">Fuel:
        <span style="color:${fuelColor}">${a.fuel || 0}%</span>
      </div>
      ${a.emergency_id ? `<div class="popup-row">Emergency: <span>${a.emergency_id}</span></div>` : ''}
    </div>`;
}

// ── Hospitals ────────────────────────────────────────
function updateHospitals(hospitals) {
  const seen = new Set();

  hospitals.forEach(hosp => {
    seen.add(hosp.id);
    state.hospitals[hosp.id] = hosp;

    const latlng = [hosp.lat, hosp.lng];
    const iconHtml = makeHospitalIcon(hosp);

    if (markers.hospitals[hosp.id]) {
      markers.hospitals[hosp.id].setIcon(iconHtml);
    } else {
      const marker = L.marker(latlng, { icon: iconHtml, zIndexOffset: 100 });
      marker.bindPopup(() => makeHospitalPopup(state.hospitals[hosp.id] || hosp), { maxWidth: 240 });
      marker.on('click', () => marker.openPopup());
      marker.addTo(map);
      markers.hospitals[hosp.id] = marker;
    }
  });

  // Remove stale markers
  Object.keys(markers.hospitals).forEach(id => {
    if (!seen.has(id)) {
      map.removeLayer(markers.hospitals[id]);
      delete markers.hospitals[id];
      delete state.hospitals[id];
    }
  });
}

function makeHospitalIcon(hosp) {
  const occ = hosp.occupancy_pct || 0;
  let borderColor = '#3fb950';
  if (occ > 90) borderColor = '#f85149';
  else if (occ > 70) borderColor = '#e3b341';

  return L.divIcon({
    className: '',
    html: `<div class="hospital-marker" style="border-color:${borderColor}">🏥</div>`,
    iconSize: [34, 34],
    iconAnchor: [17, 17],
    popupAnchor: [0, -20]
  });
}

function makeHospitalPopup(hosp) {
  const icuPct = hosp.icu_total ? Math.round((hosp.icu_available / hosp.icu_total) * 100) : 0;
  const traumaPct = hosp.trauma_total ? Math.round((hosp.trauma_available / hosp.trauma_total) * 100) : 0;
  const specs = (hosp.specialists || []).map(s =>
    `<span style="background:rgba(88,166,255,0.15);color:#58a6ff;border:1px solid rgba(88,166,255,0.25);padding:1px 6px;border-radius:6px;font-size:0.72rem;text-transform:capitalize">${s}</span>`
  ).join(' ');

  return `
    <div style="min-width:200px">
      <div class="popup-title">🏥 ${hosp.name}</div>
      <div class="popup-row">ICU: <span>${hosp.icu_available}/${hosp.icu_total}</span></div>
      <div style="height:5px;background:#30363d;border-radius:3px;margin:3px 0 6px">
        <div style="height:100%;width:${icuPct}%;background:${icuPct > 70 ? '#3fb950' : '#e3b341'};border-radius:3px"></div>
      </div>
      <div class="popup-row">Trauma: <span>${hosp.trauma_available}/${hosp.trauma_total}</span></div>
      <div style="height:5px;background:#30363d;border-radius:3px;margin:3px 0 6px">
        <div style="height:100%;width:${traumaPct}%;background:${traumaPct > 70 ? '#3fb950' : '#e3b341'};border-radius:3px"></div>
      </div>
      <div class="popup-row">Occupancy: <span>${hosp.occupancy_pct || 0}%</span></div>
      <div style="margin-top:6px;display:flex;flex-wrap:wrap;gap:3px">${specs}</div>
    </div>`;
}

// ── Emergencies ──────────────────────────────────────
function updateEmergencies(emergencies) {
  const seen = new Set();

  emergencies.forEach(em => {
    seen.add(em.id);

    // Detect new emergencies for toast
    if (!knownEmergencies.has(em.id)) {
      knownEmergencies.add(em.id);
      if (state.emergencies[em.id] === undefined) {
        // Only toast if we already had some data (not first load)
        if (Object.keys(state.emergencies).length > 0) {
          showToast(
            `New Emergency ${em.id}`,
            `${typeIcon(em.type)} ${em.type?.toUpperCase() || 'UNKNOWN'} — ${em.severity?.toUpperCase() || ''} | ${em.caller_name || 'Unknown'}`,
            em.severity === 'critical' ? 'critical' : 'warning',
            typeIcon(em.type)
          );
        }
      }
    }

    state.emergencies[em.id] = em;

    const latlng = [em.lat, em.lng];

    if (!markers.emergencies[em.id]) {
      // Create pulsing marker
      const icon = L.divIcon({
        className: '',
        html: `<div class="emergency-marker-wrap">
                 <div class="emergency-dot"></div>
                 <div class="emergency-pulse-ring"></div>
               </div>`,
        iconSize: [20, 20],
        iconAnchor: [10, 10],
        popupAnchor: [0, -14]
      });
      const marker = L.marker(latlng, { icon, zIndexOffset: 300 });
      marker.bindPopup(() => makeEmergencyPopup(state.emergencies[em.id] || em), { maxWidth: 240 });
      marker.on('click', () => marker.openPopup());
      marker.addTo(map);
      markers.emergencies[em.id] = marker;
    }

    // Draw/update route polyline if dispatched and route exists
    if ((em.status === 'dispatched' || em.status === 'at_scene') && em.route && em.route.length > 0) {
      const routeCoords = em.route.map(p => [p.lat, p.lng]);

      // Prepend ambulance position if we have it
      if (em.ambulance_id && state.ambulances[em.ambulance_id]) {
        const amb = state.ambulances[em.ambulance_id];
        routeCoords.unshift([amb.lat, amb.lng]);
      }

      routeCoords.push(latlng); // Emergency location at end

      if (routes[em.id]) {
        routes[em.id].setLatLngs(routeCoords);
      } else {
        routes[em.id] = L.polyline(routeCoords, {
          color: em.status === 'at_scene' ? '#e3b341' : '#f85149',
          weight: 3,
          opacity: 0.75,
          dashArray: '6 4'
        }).addTo(map);
      }
    } else if (em.status === 'completed' || em.status === 'en_route_hospital') {
      // Remove route when completed or en-route to hospital
      if (routes[em.id]) {
        map.removeLayer(routes[em.id]);
        delete routes[em.id];
      }
    }

    // Remove completed emergency markers after a delay
    if (em.status === 'completed') {
      setTimeout(() => {
        if (markers.emergencies[em.id]) {
          map.removeLayer(markers.emergencies[em.id]);
          delete markers.emergencies[em.id];
        }
        if (routes[em.id]) {
          map.removeLayer(routes[em.id]);
          delete routes[em.id];
        }
      }, 10000);
    }

    // Manage ETA countdown
    if (em.eta_seconds > 0 && em.status !== 'completed') {
      if (!etaIntervals[em.id]) {
        etaIntervals[em.id] = { remaining: em.eta_seconds };
        etaIntervals[em.id].interval = setInterval(() => {
          if (etaIntervals[em.id]) {
            etaIntervals[em.id].remaining = Math.max(0, etaIntervals[em.id].remaining - 1);
            refreshEmergencyCard(em.id);
          }
        }, 1000);
      } else {
        // Sync with server value
        etaIntervals[em.id].remaining = em.eta_seconds;
      }
    }
  });

  // Remove stale emergency markers (not in this update)
  Object.keys(markers.emergencies).forEach(id => {
    if (!seen.has(id)) {
      map.removeLayer(markers.emergencies[id]);
      delete markers.emergencies[id];
      if (routes[id]) {
        map.removeLayer(routes[id]);
        delete routes[id];
      }
      if (etaIntervals[id]) {
        clearInterval(etaIntervals[id].interval);
        delete etaIntervals[id];
      }
      delete state.emergencies[id];
    }
  });
}

function makeEmergencyPopup(em) {
  const eta = em.eta_seconds > 0 ? formatETA(em.eta_seconds) : '--:--';
  return `
    <div style="min-width:200px">
      <div class="popup-title">${typeIcon(em.type)} Emergency ${em.id}</div>
      <div class="popup-row">Type: <span>${em.type?.replace(/_/g,' ')?.toUpperCase() || 'UNKNOWN'}</span></div>
      <div class="popup-row">Severity: <span style="color:var(--${em.severity})">${em.severity?.toUpperCase() || ''}</span></div>
      <div class="popup-row">Caller: <span>${em.caller_name || 'Unknown'}</span></div>
      <div class="popup-row">Phone: <span>${em.caller_phone || '--'}</span></div>
      <div class="popup-row">Status: <span>${STATUS_LABELS[em.status] || em.status}</span></div>
      <div class="popup-row">ETA: <span>${eta}</span></div>
      ${em.ambulance_id ? `<div class="popup-row">Ambulance: <span>${em.ambulance_id}</span></div>` : ''}
      ${em.hospital_id ? `<div class="popup-row">Hospital: <span>${em.hospital_id}</span></div>` : ''}
      ${em.description ? `<div class="popup-row" style="margin-top:4px">${em.description}</div>` : ''}
    </div>`;
}

// ── Signals ──────────────────────────────────────────
function updateSignals(signals) {
  const seen = new Set();

  signals.forEach(sig => {
    if (!sig.preempted) return;
    seen.add(sig.id);

    if (!markers.signals[sig.id]) {
      const icon = L.divIcon({
        className: '',
        html: `<div class="signal-marker" title="Signal preempted for ${sig.emergency_id}"></div>`,
        iconSize: [16, 16],
        iconAnchor: [8, 8]
      });
      const marker = L.marker([sig.lat, sig.lng], { icon, zIndexOffset: 50 });
      marker.bindTooltip(`🟢 Signal preempted — ${sig.emergency_id}`, { direction: 'top' });
      marker.addTo(map);
      markers.signals[sig.id] = marker;
    }
  });

  Object.keys(markers.signals).forEach(id => {
    if (!seen.has(id)) {
      map.removeLayer(markers.signals[id]);
      delete markers.signals[id];
    }
  });
}

// ── Hotspots ─────────────────────────────────────────
function updateHotspots(hotspots) {
  // Clear old circles
  hotspotLayers.forEach(c => map.removeLayer(c));
  hotspotLayers.length = 0;

  hotspots.forEach(h => {
    let color = '#ffd700';
    let fillColor = '#ffd700';

    if (h.intensity >= 0.8) {
      color = '#ff6b35';
      fillColor = '#ff6b35';
    } else if (h.intensity >= 0.6) {
      color = '#ffa500';
      fillColor = '#ffa500';
    }

    const circle = L.circle([h.lat, h.lng], {
      radius: 800 + h.intensity * 600,
      color: color,
      fillColor: fillColor,
      fillOpacity: 0.08 + h.intensity * 0.1,
      weight: 1,
      opacity: 0.4
    });

    circle.bindTooltip(`🔴 Hotspot: ${h.label} (intensity: ${Math.round(h.intensity * 100)}%)`, {
      direction: 'top',
      permanent: false
    });
    circle.addTo(map);
    hotspotLayers.push(circle);
  });
}

// ── Metrics Bar ──────────────────────────────────────
function updateMetrics(metrics) {
  setEl('m-active', metrics.active_emergencies ?? '--');
  setEl('m-available', metrics.available_ambulances ?? '--');
  setEl('m-response', metrics.avg_response_time_sec != null
    ? formatETA(metrics.avg_response_time_sec) : '--:--');
  setEl('m-ai', metrics.improvement_pct != null ? `+${metrics.improvement_pct}%` : '--');
  setEl('m-today', metrics.emergencies_today ?? '--');
  setEl('m-util', metrics.utilization_pct != null ? `${metrics.utilization_pct}%` : '--');
}

function setEl(id, val) {
  const el = document.getElementById(id);
  if (el) el.textContent = val;
}

// ── Panel Updates ────────────────────────────────────
function updatePanels(data) {
  if (data.emergencies) updateEmergencyPanel(data.emergencies);
  if (data.ambulances)  updateFleetPanel(data.ambulances);
  if (data.hospitals)   updateHospitalPanel(data.hospitals);
}

function updateEmergencyPanel(emergencies) {
  const list = document.getElementById('emergency-list');
  if (!list) return;

  // Sort: critical first, then by creation time (newest = smallest created_ago_sec)
  const sorted = [...emergencies].sort((a, b) => {
    const sa = SEVERITY_ORDER[a.severity] ?? 99;
    const sb = SEVERITY_ORDER[b.severity] ?? 99;
    if (sa !== sb) return sa - sb;
    return (a.created_ago_sec ?? 0) - (b.created_ago_sec ?? 0);
  });

  // Build cards
  const html = sorted.map(em => emergencyCardHTML(em)).join('');
  list.innerHTML = html || `<div style="padding:20px;text-align:center;color:var(--text-secondary);font-size:0.82rem">No active emergencies</div>`;

  // Update count badge
  const countEl = document.getElementById('emergency-count');
  if (countEl) countEl.textContent = emergencies.filter(e => e.status !== 'completed').length;
}

function emergencyCardHTML(em) {
  const etaObj = etaIntervals[em.id];
  const etaSec = etaObj ? etaObj.remaining : em.eta_seconds;
  const etaStr = etaSec > 0 ? formatETA(etaSec) : '—';
  const statusLabel = STATUS_LABELS[em.status] || em.status;
  const typeIc = typeIcon(em.type);

  return `<div class="emergency-card severity-${em.severity}" id="ecard-${em.id}" onclick="zoomToEmergency('${em.id}')">
    <div class="emergency-card-header">
      <span class="emergency-type-icon">${typeIc}</span>
      <span class="emergency-id">${em.id}</span>
      <div class="emergency-card-header-right">
        <span class="severity-badge ${em.severity}">${em.severity?.toUpperCase() || ''}</span>
      </div>
    </div>
    <div class="emergency-caller">${em.caller_name || 'Unknown Caller'}</div>
    <div class="emergency-desc">${em.description || em.type?.replace(/_/g,' ') || 'Emergency'}</div>
    <div class="emergency-footer">
      <span class="status-badge ${em.status}">${statusLabel}</span>
      ${etaSec > 0 ? `<span class="eta-countdown" id="eta-${em.id}">ETA ${etaStr}</span>` : ''}
    </div>
    ${em.ambulance_id ? `<div class="emergency-amb">🚑 ${em.ambulance_id}${em.hospital_id ? ` → 🏥 ${em.hospital_id}` : ''}</div>` : ''}
  </div>`;
}

function refreshEmergencyCard(emId) {
  const card = document.getElementById(`eta-${emId}`);
  if (!card || !etaIntervals[emId]) return;
  card.textContent = `ETA ${formatETA(etaIntervals[emId].remaining)}`;
}

function zoomToEmergency(id) {
  const em = state.emergencies[id];
  if (!em) return;
  map.setView([em.lat, em.lng], 14, { animate: true });
  if (markers.emergencies[id]) markers.emergencies[id].openPopup();
}

function updateFleetPanel(ambulances) {
  const container = document.getElementById('fleet-list');
  if (!container) return;

  const sorted = [...ambulances].sort((a, b) => {
    const order = { available: 0, dispatched: 1, at_scene: 2, en_route_hospital: 3, at_hospital: 4 };
    return (order[a.status] ?? 9) - (order[b.status] ?? 9);
  });

  container.innerHTML = sorted.map(amb => {
    const fuelClass = amb.fuel > 50 ? 'fuel-high' : amb.fuel > 20 ? 'fuel-mid' : 'fuel-low';
    const typeClass = (amb.type || 'BLS').toLowerCase();
    return `<div class="fleet-card" onclick="zoomToAmbulance('${amb.id}')">
      <div class="fleet-header">
        <div class="amb-status-dot amb-${amb.status}"></div>
        <span class="amb-name">${amb.name}</span>
        <span class="type-badge ${typeClass}">${amb.type}</span>
      </div>
      <div class="fuel-bar-wrap">
        <span class="fuel-label">${amb.fuel}%</span>
        <div class="fuel-track">
          <div class="fuel-fill ${fuelClass}" style="width:${amb.fuel}%"></div>
        </div>
      </div>
    </div>`;
  }).join('');
}

function zoomToAmbulance(id) {
  const amb = state.ambulances[id];
  if (!amb) return;
  map.setView([amb.lat, amb.lng], 14, { animate: true });
  if (markers.ambulances[id]) markers.ambulances[id].openPopup();
}

function updateHospitalPanel(hospitals) {
  const container = document.getElementById('hospital-list');
  if (!container) return;

  container.innerHTML = hospitals.map(hosp => {
    const occ = hosp.occupancy_pct || 0;
    const dotClass = occ > 90 ? 'hosp-full' : occ > 70 ? 'hosp-busy' : 'hosp-normal';
    const icuPct = hosp.icu_total ? (hosp.icu_available / hosp.icu_total) * 100 : 0;
    const traumaPct = hosp.trauma_total ? (hosp.trauma_available / hosp.trauma_total) * 100 : 0;
    const icuFillClass = icuPct < 30 ? 'icu-high' : icuPct < 60 ? 'icu-mid' : 'icu-low';
    const traumaFillClass = traumaPct < 30 ? 'icu-high' : traumaPct < 60 ? 'icu-mid' : 'icu-low';

    const specs = (hosp.specialists || []).map(s =>
      `<span class="spec-tag">${s}</span>`
    ).join('');

    return `<div class="hospital-card" onclick="zoomToHospital('${hosp.id}')">
      <div class="hospital-name">
        <div class="hospital-status-dot ${dotClass}"></div>
        ${hosp.name}
      </div>
      <div class="icu-row">
        <span class="icu-label">ICU</span>
        <div class="icu-track">
          <div class="icu-fill ${icuFillClass}" style="width:${icuPct}%"></div>
        </div>
        <span class="icu-count">${hosp.icu_available}/${hosp.icu_total}</span>
      </div>
      <div class="icu-row">
        <span class="icu-label">TRM</span>
        <div class="icu-track">
          <div class="icu-fill ${traumaFillClass}" style="width:${traumaPct}%"></div>
        </div>
        <span class="icu-count">${hosp.trauma_available}/${hosp.trauma_total}</span>
      </div>
      ${specs ? `<div class="specialist-tags">${specs}</div>` : ''}
    </div>`;
  }).join('');
}

function zoomToHospital(id) {
  const hosp = state.hospitals[id];
  if (!hosp) return;
  map.setView([hosp.lat, hosp.lng], 14, { animate: true });
  if (markers.hospitals[id]) markers.hospitals[id].openPopup();
}

// ── Utilities ────────────────────────────────────────
function formatETA(seconds) {
  if (!seconds || seconds <= 0) return '0:00';
  const m = Math.floor(seconds / 60);
  const s = Math.floor(seconds % 60);
  return `${m}:${s.toString().padStart(2, '0')}`;
}

// ── Clock ────────────────────────────────────────────
function startClock() {
  function tick() {
    const el = document.getElementById('header-clock');
    if (!el) return;
    const now = new Date();
    el.textContent = now.toLocaleTimeString('en-IN', {
      hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false
    });
  }
  tick();
  setInterval(tick, 1000);
}

// ── Toast Notifications ──────────────────────────────
function showToast(title, msg, type = 'info', icon = 'ℹ️') {
  const container = document.getElementById('toast-container');
  if (!container) return;

  const toast = document.createElement('div');
  toast.className = `toast ${type}`;
  toast.innerHTML = `
    <span class="toast-icon">${icon}</span>
    <div class="toast-content">
      <div class="toast-title">${title}</div>
      <div class="toast-msg">${msg}</div>
    </div>`;
  container.appendChild(toast);

  setTimeout(() => {
    toast.classList.add('removing');
    setTimeout(() => toast.remove(), 320);
  }, 4000);
}

// ── Manual Emergency Modal ───────────────────────────
function showEmergencyModal() {
  const overlay = document.getElementById('modal-overlay');
  if (overlay) overlay.classList.add('active');
}

function hideEmergencyModal() {
  const overlay = document.getElementById('modal-overlay');
  if (overlay) overlay.classList.remove('active');
}

async function submitEmergency(e) {
  e.preventDefault();
  const btn = document.getElementById('modal-submit-btn');
  if (btn) { btn.disabled = true; btn.textContent = 'Dispatching…'; }

  const payload = {
    type:         document.getElementById('m-type').value,
    severity:     document.getElementById('m-severity').value,
    caller_name:  document.getElementById('m-caller').value,
    caller_phone: document.getElementById('m-phone').value,
    description:  document.getElementById('m-desc').value,
    lat:          parseFloat(document.getElementById('m-lat').value) || 17.3850,
    lng:          parseFloat(document.getElementById('m-lng').value) || 78.4867
  };

  try {
    const res = await fetch('http://localhost:8000/api/emergency', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });

    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();

    hideEmergencyModal();
    showToast(
      `Emergency Dispatched — ${data.emergency_id}`,
      `ETA: ${data.estimated_arrival_sec ? formatETA(data.estimated_arrival_sec) : 'calculating…'}`,
      'success',
      '🚑'
    );

    // Reset form
    e.target.reset();
    document.getElementById('m-lat').value = '17.38500';
    document.getElementById('m-lng').value = '78.48670';
  } catch (err) {
    showToast('Dispatch Failed', err.message, 'error', '❌');
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = '🚨 Dispatch Emergency'; }
  }
}

// ── Init ─────────────────────────────────────────────
document.addEventListener('DOMContentLoaded', () => {
  initMap();
  connectWS();
  startClock();

  // Modal events
  const modalForm = document.getElementById('modal-form');
  if (modalForm) modalForm.addEventListener('submit', submitEmergency);

  const newEmgBtn = document.getElementById('new-emergency-btn');
  if (newEmgBtn) newEmgBtn.addEventListener('click', showEmergencyModal);

  const modalCloseBtn = document.getElementById('modal-close-btn');
  if (modalCloseBtn) modalCloseBtn.addEventListener('click', hideEmergencyModal);

  const cancelBtn = document.getElementById('modal-cancel-btn');
  if (cancelBtn) cancelBtn.addEventListener('click', hideEmergencyModal);

  const modalOverlay = document.getElementById('modal-overlay');
  if (modalOverlay) {
    modalOverlay.addEventListener('click', (e) => {
      if (e.target === modalOverlay) hideEmergencyModal();
    });
  }
});
