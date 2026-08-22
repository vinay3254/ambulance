/* =====================================================
   AMBULANCE DISPATCH SYSTEM — CITIZEN JS
   ===================================================== */

'use strict';

// ── State ────────────────────────────────────────────
let trackingInterval = null;
let etaCountdownInterval = null;
let miniMap = null;
let ambulanceMarker = null;
let emergencyMarker = null;
let currentEtaSeconds = 0;
let submittedEmergencyId = null;
let statusTimestamps = {};

// ── Status definitions ───────────────────────────────
const STATUS_STEPS = [
  { key: 'pending',           label: 'Emergency Reported',     icon: '📞' },
  { key: 'dispatched',        label: 'Ambulance Dispatched',   icon: '🚑' },
  { key: 'at_scene',          label: 'Ambulance Arrived',      icon: '📍' },
  { key: 'en_route_hospital', label: 'En Route to Hospital',   icon: '🏥' },
  { key: 'completed',         label: 'Patient Admitted',       icon: '✅' }
];

const STATUS_ORDER = {};
STATUS_STEPS.forEach((s, i) => { STATUS_ORDER[s.key] = i; });

// ── Type icons ───────────────────────────────────────
const TYPE_ICONS = {
  cardiac:      '❤️',
  trauma:       '🩹',
  neuro:        '🧠',
  maternity:    '🤱',
  neonatal:     '👶',
  road_accident:'🚗',
  general:      '🏥'
};

// ── Geolocation ──────────────────────────────────────
function tryGeolocate() {
  if (!navigator.geolocation) return;
  navigator.geolocation.getCurrentPosition(
    pos => {
      const lat = pos.coords.latitude.toFixed(5);
      const lng = pos.coords.longitude.toFixed(5);
      const latEl = document.getElementById('lat');
      const lngEl = document.getElementById('lng');
      if (latEl) latEl.value = lat;
      if (lngEl) lngEl.value = lng;
      showCitizenToast('📍 Location detected automatically');
    },
    err => {
      // Silently fall back to defaults — user can edit manually
      console.warn('Geolocation unavailable:', err.message);
    },
    { timeout: 8000, maximumAge: 60000 }
  );
}

function manualLocate() {
  showCitizenToast('📡 Detecting your location…');
  tryGeolocate();
}

// ── Form submission ──────────────────────────────────
async function submitEmergency(e) {
  e.preventDefault();

  const btn = document.getElementById('submit-btn');
  if (btn) {
    btn.disabled = true;
    btn.innerHTML = `<span class="btn-spinner"></span> Reporting Emergency…`;
  }

  const payload = {
    type:         document.getElementById('emergency-type').value,
    severity:     document.getElementById('severity').value,
    caller_name:  document.getElementById('caller-name').value.trim(),
    caller_phone: document.getElementById('caller-phone').value.trim(),
    description:  document.getElementById('description').value.trim(),
    lat:          parseFloat(document.getElementById('lat').value) || 17.38500,
    lng:          parseFloat(document.getElementById('lng').value) || 78.48670
  };

  try {
    const res = await fetch('http://localhost:8000/api/emergency', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });

    if (!res.ok) {
      const errText = await res.text();
      throw new Error(`Server error ${res.status}: ${errText}`);
    }

    const data = await res.json();
    submittedEmergencyId = data.emergency_id;

    // Show initial ETA from response
    if (data.estimated_arrival_sec) {
      currentEtaSeconds = data.estimated_arrival_sec;
    }

    // Store the emergency lat/lng for the mini-map
    window._emergencyLat = payload.lat;
    window._emergencyLng = payload.lng;

    showTracking(data.emergency_id);
    showCitizenToast('✅ Emergency reported! Help is on the way.');

    // Scroll to tracking section
    const trackEl = document.getElementById('tracking');
    if (trackEl) {
      setTimeout(() => trackEl.scrollIntoView({ behavior: 'smooth', block: 'start' }), 300);
    }

  } catch (err) {
    showCitizenToast(`❌ ${err.message}`, true);
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = '🚨 Report Emergency';
    }
  }
}

// ── Tracking section ─────────────────────────────────
function showTracking(emergencyId) {
  const trackEl = document.getElementById('tracking');
  if (trackEl) trackEl.style.display = 'block';

  const idEl = document.getElementById('emergency-id');
  if (idEl) idEl.textContent = emergencyId;

  // Initialize mini Leaflet map
  if (!miniMap) {
    miniMap = L.map('mini-map', { zoomControl: true, attributionControl: false });
    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png').addTo(miniMap);
  }

  const lat = window._emergencyLat || 17.38500;
  const lng = window._emergencyLng || 78.48670;
  miniMap.setView([lat, lng], 14);

  // Add emergency location marker
  const emIcon = L.divIcon({
    className: '',
    html: `<div style="width:16px;height:16px;border-radius:50%;background:#e53e3e;border:3px solid white;box-shadow:0 2px 8px rgba(0,0,0,0.3)"></div>`,
    iconSize: [16, 16],
    iconAnchor: [8, 8]
  });
  emergencyMarker = L.marker([lat, lng], { icon: emIcon }).addTo(miniMap);
  emergencyMarker.bindTooltip('Your location', { permanent: true, direction: 'top', offset: [0, -10] });

  // Start ETA countdown
  startEtaCountdown();

  // Start polling
  pollTracking(emergencyId);
  trackingInterval = setInterval(() => pollTracking(emergencyId), 5000);

  // Render status steps immediately (pending state)
  updateStatusSteps('pending');
}

function startEtaCountdown() {
  if (etaCountdownInterval) clearInterval(etaCountdownInterval);
  etaCountdownInterval = setInterval(() => {
    if (currentEtaSeconds > 0) {
      currentEtaSeconds--;
      const etaEl = document.getElementById('eta-display');
      if (etaEl) etaEl.textContent = formatETA(currentEtaSeconds);
    }
  }, 1000);
}

// ── Polling ──────────────────────────────────────────
async function pollTracking(id) {
  try {
    const res = await fetch(`http://localhost:8000/api/emergency/${id}`);
    if (!res.ok) return;
    const data = await res.json();

    updateStatusSteps(data.status);
    updateTrackingInfo(data);

    if (data.ambulance) {
      updateAmbulanceMarker(data.ambulance.lat, data.ambulance.lng, data.ambulance.name);
      if (data.eta_to_scene_sec != null) {
        currentEtaSeconds = data.eta_to_scene_sec;
      }
    }

    if (data.hospital) {
      const nameEl = document.getElementById('hospital-name');
      if (nameEl) nameEl.textContent = data.hospital.name;
    }

    if (data.status === 'completed') {
      clearInterval(trackingInterval);
      clearInterval(etaCountdownInterval);
      trackingInterval = null;
      showCompletedReport(data);
    }

  } catch (err) {
    console.warn('Polling error:', err);
  }
}

function updateTrackingInfo(data) {
  // Ambulance name
  if (data.ambulance) {
    const ambEl = document.getElementById('ambulance-name');
    if (ambEl) ambEl.textContent = `${data.ambulance.name || data.ambulance_id}`;

    const ambTypeEl = document.getElementById('ambulance-type');
    if (ambTypeEl) ambTypeEl.textContent = data.ambulance.type || '';
  }

  // ETA
  if (data.eta_to_scene_sec != null) {
    currentEtaSeconds = data.eta_to_scene_sec;
    const etaEl = document.getElementById('eta-display');
    if (etaEl) etaEl.textContent = formatETA(data.eta_to_scene_sec);
  }

  // Status text
  const statusTextEl = document.getElementById('status-text');
  if (statusTextEl) {
    const labels = {
      pending: 'Locating nearest ambulance…',
      dispatched: 'Ambulance is on the way to you.',
      at_scene: 'Ambulance has arrived at your location.',
      en_route_hospital: 'Patient is being transported to hospital.',
      completed: 'Patient has been admitted to hospital.'
    };
    statusTextEl.textContent = labels[data.status] || data.status;
  }
}

function updateAmbulanceMarker(lat, lng, name) {
  if (!miniMap) return;

  if (!ambulanceMarker) {
    const icon = L.divIcon({
      className: '',
      html: `<div style="width:30px;height:30px;border-radius:50%;background:#e53e3e;display:flex;align-items:center;justify-content:center;font-size:16px;border:2px solid white;box-shadow:0 2px 8px rgba(0,0,0,0.4)">🚑</div>`,
      iconSize: [30, 30],
      iconAnchor: [15, 15]
    });
    ambulanceMarker = L.marker([lat, lng], { icon }).addTo(miniMap);
    ambulanceMarker.bindTooltip(name || 'Ambulance', { direction: 'top', offset: [0, -15] });
  } else {
    ambulanceMarker.setLatLng([lat, lng]);
  }

  // Auto-fit both markers
  if (emergencyMarker) {
    const bounds = L.latLngBounds(
      [lat, lng],
      [window._emergencyLat || lat, window._emergencyLng || lng]
    );
    miniMap.fitBounds(bounds, { padding: [30, 30], maxZoom: 15 });
  }
}

// ── Status Steps ─────────────────────────────────────
function updateStatusSteps(currentStatus) {
  const currentIdx = STATUS_ORDER[currentStatus] ?? 0;

  // Record timestamp for this status if not already recorded
  if (!statusTimestamps[currentStatus]) {
    statusTimestamps[currentStatus] = new Date();
  }

  STATUS_STEPS.forEach((step, i) => {
    const stepEl = document.getElementById(`step-${step.key}`);
    if (!stepEl) return;

    const circle = stepEl.querySelector('.status-step-circle');
    const timeEl = stepEl.querySelector('.status-step-time');

    if (i < currentIdx) {
      stepEl.className = 'status-step done';
      if (circle) circle.textContent = '✓';
      if (timeEl && statusTimestamps[step.key]) {
        timeEl.textContent = formatTime(statusTimestamps[step.key]);
      }
    } else if (i === currentIdx) {
      stepEl.className = 'status-step active';
      if (circle) circle.textContent = (i + 1).toString();
      if (timeEl) timeEl.textContent = 'Now';
    } else {
      stepEl.className = 'status-step';
      if (circle) circle.textContent = (i + 1).toString();
      if (timeEl) timeEl.textContent = '';
    }
  });
}

function formatTime(date) {
  return date.toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit', hour12: true });
}

// ── Completed Report ─────────────────────────────────
function showCompletedReport(data) {
  const report = document.getElementById('completed-report');
  if (!report) return;

  const dispatched = statusTimestamps['dispatched'];
  const arrived = statusTimestamps['at_scene'];
  const now = new Date();

  const responseTime = dispatched ? Math.round((now - dispatched) / 1000) : null;

  let html = `<div class="completed-title">📋 Emergency Response Report</div>`;

  if (data.id) {
    html += `<div class="completed-row"><span>Emergency ID</span><strong>${data.id}</strong></div>`;
  }
  if (dispatched) {
    html += `<div class="completed-row"><span>Dispatched At</span><strong>${formatTime(dispatched)}</strong></div>`;
  }
  if (arrived) {
    html += `<div class="completed-row"><span>Arrived At Scene</span><strong>${formatTime(arrived)}</strong></div>`;
  }
  if (responseTime) {
    html += `<div class="completed-row"><span>Total Response Time</span><strong>${formatETA(responseTime)}</strong></div>`;
  }
  if (data.hospital) {
    html += `<div class="completed-row"><span>Hospital</span><strong>${data.hospital.name}</strong></div>`;
  }
  if (data.ambulance) {
    html += `<div class="completed-row"><span>Ambulance</span><strong>${data.ambulance.name}</strong></div>`;
  }

  html += `<div class="completed-row"><span>Status</span><strong style="color:#22543d">✅ COMPLETED</strong></div>`;

  report.innerHTML = html;
  report.classList.add('visible');

  // Update ETA display
  const etaEl = document.getElementById('eta-display');
  if (etaEl) etaEl.textContent = 'Arrived';

  const calmEl = document.getElementById('calm-message');
  if (calmEl) {
    calmEl.innerHTML = '✅ <strong>Patient has been successfully transported.</strong><br>Thank you for using the Hyderabad Emergency Medical Service.';
    calmEl.style.background = '#f0fff4';
    calmEl.style.borderColor = '#9ae6b4';
    calmEl.style.color = '#22543d';
  }
}

// ── Utilities ────────────────────────────────────────
function formatETA(seconds) {
  if (!seconds || seconds <= 0) return '0:00';
  const m = Math.floor(seconds / 60);
  const s = Math.floor(seconds % 60);
  return `${m}:${s.toString().padStart(2, '0')}`;
}

function showCitizenToast(msg, isError = false) {
  const toast = document.getElementById('citizen-toast');
  if (!toast) return;
  toast.textContent = msg;
  toast.className = `citizen-toast${isError ? ' error' : ''} visible`;
  setTimeout(() => {
    toast.classList.remove('visible');
  }, 3500);
}

// ── Init ─────────────────────────────────────────────
document.addEventListener('DOMContentLoaded', () => {
  // Auto-detect location
  tryGeolocate();

  // Form submit
  const form = document.getElementById('emergency-form');
  if (form) form.addEventListener('submit', submitEmergency);

  // Locate button
  const locateBtn = document.getElementById('locate-btn');
  if (locateBtn) locateBtn.addEventListener('click', manualLocate);

  // Set defaults just in case geolocation fails
  const latEl = document.getElementById('lat');
  const lngEl = document.getElementById('lng');
  if (latEl && !latEl.value) latEl.value = '17.38500';
  if (lngEl && !lngEl.value) lngEl.value = '78.48670';
});
