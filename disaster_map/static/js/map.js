// Community Safety & Hazard Dashboard map
// Incidents are clustered by PostGIS (/api/incidents/clusters/)
// Everytime the map is panned or zoomed, it send its viewport (bbox) and zoom level, and draws the clusters and single incidents it gets back

const DUBLIN_COORDS = [53.3498, -6.2603];
const DEFAULT_ZOOM = 10;

console.log('Dashboard Incident Map loading...');

// Initialize Leaflet map centered on Dublin
const map = L.map('map').setView(DUBLIN_COORDS, DEFAULT_ZOOM);

// Add OpenStreetMap tile layer
L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
    attribution: '© OpenStreetMap contributors',
    maxZoom: 19,
    minZoom: 2
}).addTo(map);

let incidentsLayer = L.layerGroup().addTo(map);
let hazardZonesLayer = L.layerGroup().addTo(map);
let searchMarker = null;
let radiusCircle = null;
let heatLayer = null;

let currentFilters = {};
let currentHazardZones = [];
let incidentMarkers = {}; // incident id -> { marker, inc } for the single incidents on the map
let popupToReopen = null; // id of the incident whose popup should open after the next reload
let reloadTimer = null; // waits until the map stops moving before reloading
let latestRequestId = 0; // used to ignore old responses that arrive late
let lastSearch = null; // { lat, lng } of the latest proximity search, re-run when the filters change

// Severity colors
function getSeverityColor(severity) {
    const colorMap = {
        low: '#28a745', 
        medium: '#ffc107', 
        high: '#fd7e14', 
        critical: '#dc3545' 
    };
    return colorMap[severity] || '#007bff';
}

// Utility functions
function showLoading(show) {
    const loading = document.getElementById('loading');
    if (loading) loading.style.display = show ? 'block' : 'none';
}

function capitalize(text) {
    if (!text) return '';
    return text.charAt(0).toUpperCase() + text.slice(1);
}

// Stops user-typed titles from being run as HTML inside popups
function escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text || '';
    return div.innerHTML;
}

// Django needs the csrftoken cookie sent back as a header on POST requests
function getCookie(name) {
    const cookies = document.cookie.split('; ');
    for (const cookie of cookies) {
        const [key, value] = cookie.split('=');
        if (key === name) return decodeURIComponent(value);
    }
    return '';
}

// Small Bootstrap pop-up message in the bottom-right corner
function showToast(message, color = 'dark') {
    const container = document.getElementById('toast-container');
    if (!container) return;

    const toastEl = document.createElement('div');
    toastEl.className = `toast align-items-center text-bg-${color} border-0`;
    toastEl.innerHTML = `
        <div class="d-flex">
            <div class="toast-body">${message}</div>
            <button type="button" class="btn-close btn-close-white me-2 m-auto" data-bs-dismiss="toast"></button>
        </div>
    `;
    container.append(toastEl);
    toastEl.addEventListener('hidden.bs.toast', () => toastEl.remove());
    new bootstrap.Toast(toastEl, { delay: 4000 }).show();
}

// Load clustered incidents for the current map view from the Backend API
async function loadClusters() {
    latestRequestId++;
    const requestId = latestRequestId;

    const params = new URLSearchParams(currentFilters);
    params.set('zoom', map.getZoom());
    params.set('bbox', map.getBounds().toBBoxString());
    const url = `/api/incidents/clusters/?${params}`;
    console.log('Fetching:', url);

    showLoading(true);
    try {
        const res = await fetch(url);
        if (!res.ok) throw new Error(`HTTP ${res.status}: ${res.statusText}`);
        const data = await res.json();

        // The map moved again while waiting: a newer request will draw the map instead
        if (requestId !== latestRequestId) return;

        displayClusters(data.features);
        renderHeatMap(data.features);
        updateResultsSummary(data.summary);
    } catch (error) {
        console.error(' Error loading clusters:', error);
        // Only tell the user about the latest request (older ones were superseded anyway)
        if (requestId === latestRequestId) {
            showToast('Could not load incidents. Showing the last loaded data.', 'secondary');
        }
    } finally {
        if (requestId === latestRequestId) showLoading(false);
    }
}

// Reload 250ms after the map stops moving, instead of on every small movement
function scheduleReload() {
    clearTimeout(reloadTimer);
    reloadTimer = setTimeout(loadClusters, 250);
}

// Display functions
function displayClusters(features) {
    // If a popup is open, open it again after redrawing (opening a popup can move the map)
    Object.values(incidentMarkers).forEach(entry => {
        if (entry.marker.isPopupOpen() && popupToReopen === null) {
            popupToReopen = entry.inc.id;
        }
    });

    incidentsLayer.clearLayers();
    incidentMarkers = {};

    features.forEach(feature => {
        const lng = feature.geometry.coordinates[0];
        const lat = feature.geometry.coordinates[1];
        const props = feature.properties;

        if (props.cluster) {
            incidentsLayer.addLayer(createClusterMarker(lat, lng, props));
        } else {
            incidentsLayer.addLayer(createIncidentMarker(lat, lng, props));
        }
    });

    if (popupToReopen !== null && incidentMarkers[popupToReopen]) {
        incidentMarkers[popupToReopen].marker.openPopup();
    }
    popupToReopen = null;

    console.log(` Displayed ${features.length} clusters and incidents`);
}

// Circle with the number of incidents, coloured by the worst severity inside it
function createClusterMarker(lat, lng, cluster) {
    // Bigger clusters get bigger circles, but not too big
    const size = Math.round(30 + Math.min(30, Math.log2(cluster.count) * 5));

    const icon = L.divIcon({
        className: '',
        html: `<div class="cluster-bubble" style="--sev-color: ${getSeverityColor(cluster.max_severity)}; width: ${size}px; height: ${size}px;">${cluster.count}</div>`,
        iconSize: [size, size]
    });

    const marker = L.marker([lat, lng], { icon: icon });

    marker.bindTooltip(`
        <strong>${cluster.count} incidents</strong><br>
        Most severe: ${capitalize(cluster.max_severity)}<br>
        ${cluster.critical_count} critical, ${cluster.total_upvotes} upvotes
    `, { direction: 'top' });

    marker.on('click', () => zoomToCluster(cluster.bbox));
    return marker;
}

// Zoom in until the cluster splits apart
function zoomToCluster(bbox) {
    const bounds = L.latLngBounds([bbox[1], bbox[0]], [bbox[3], bbox[2]]);
    const targetZoom = map.getBoundsZoom(bounds.pad(0.2));

    if (targetZoom <= map.getZoom()) {
        // All points are almost on top of each other: just zoom in 2 levels
        map.setView(bounds.getCenter(), map.getZoom() + 2);
    } else {
        map.fitBounds(bounds, { padding: [40, 40] });
    }
}

function createIncidentMarker(lat, lng, inc) {
    const marker = L.circleMarker([lat, lng], {
        radius: 8,
        fillColor: getSeverityColor(inc.severity),
        color: '#000000',
        weight: inc.escalated ? 3 : 1, // thicker border when the community escalated it
        fillOpacity: 0.9,
        bubblingMouseEvents: false // clicking a marker should not start a proximity search
    });

    marker.bindPopup(createPopupHtml(inc));
    incidentMarkers[inc.id] = { marker: marker, inc: inc };
    return marker;
}

function createPopupHtml(inc) {
    let escalatedNote = '';
    if (inc.escalated) {
        escalatedNote = `<div class="escalated-note">⬆ Escalated by the community from ${capitalize(inc.reported_severity)}</div>`;
    }

    // Progress bar towards the next severity level
    let progress = '<p class="small text-muted mb-0">Maximum severity reached.</p>';
    const next = inc.next_escalation;
    if (next) {
        const percent = Math.min(100, Math.round(inc.upvotes / next.threshold * 100));
        progress = `
            <p class="small mb-0">${next.upvotes_needed} more upvote(s) to escalate to <strong>${capitalize(next.severity)}</strong></p>
            <div class="progress escalation-progress">
                <div class="progress-bar" style="width: ${percent}%; background: ${getSeverityColor(next.severity)};"></div>
            </div>
        `;
    }

    return `
        <div class="incident-popup">
            <h6 style="margin: 0 0 5px 0;">${escapeHtml(inc.title)}</h6>
            ${inc.description ? `<p class="small text-muted" style="margin:2px 0;">${escapeHtml(inc.description)}</p>` : ''}
            <p style="margin:2px 0;"><strong>Category:</strong> ${escapeHtml(inc.category)}</p>
            <p style="margin:2px 0;"><strong>Severity:</strong>
                <span class="badge" style="background: ${getSeverityColor(inc.severity)};">${capitalize(inc.severity)}</span>
            </p>
            ${escalatedNote}
            <p style="margin:2px 0;"><strong>Upvotes:</strong> ${inc.upvotes}</p>
            ${progress}
            <button onclick="upvoteIncident(${inc.id})" class="btn btn-sm btn-outline-danger mt-2">👍 Upvote</button>
        </div>
    `;
}

// Render Heatmap Layer (from the clusters: each cluster counts as many points as it holds)
function renderHeatMap(features) {
    if (heatLayer) map.removeLayer(heatLayer);
    heatLayer = null;

    const showHeatmap = document.getElementById('show-heatmap')?.checked;
    if (!showHeatmap || features.length === 0) return;

    let maxCount = 1;
    const heatData = features.map(feature => {
        const lng = feature.geometry.coordinates[0];
        const lat = feature.geometry.coordinates[1];
        const count = feature.properties.cluster ? feature.properties.count : 1;
        if (count > maxCount) maxCount = count;
        return [lat, lng, count];
    });

    heatLayer = L.heatLayer(heatData, { radius: 25, blur: 15, max: maxCount}).addTo(map);
}

// Load municipal boundaries / hazard zones (polygons)
async function loadHazardZones() {
    try {
        const res = await fetch('/api/incidents/boundaries/');
        if (!res.ok) throw new Error(`HTTP ${res.status}`);

        const data = await res.json();
        currentHazardZones = data.features || [];
        renderHazardZones(currentHazardZones);
    } catch (error) {
        console.warn('Could not load hazard zones:', error);
    }
}

// Render hazard risk polygons on map
function renderHazardZones(zones) {
    hazardZonesLayer.clearLayers();

    const showZones = document.getElementById('show-hazard-zones')?.checked;
    if (!showZones || !zones || zones.length === 0) return;

    const geoJsonLayer = L.geoJSON({ type: 'FeatureCollection', features: zones }, {
        style: function() {
            return {
                color: '#ff0000',   
                weight: 4,             
                opacity: 1.0,          
                fillColor: '#ff0000',  
                fillOpacity: 0.3
            };
        },
        onEachFeature: (feature, layer) => {
            const zoneName = feature.properties?.name || 'Active Risk Area';

            // Name shows on hover (follows the mouse), so a click can still run the proximity search
            layer.bindTooltip(`
                <strong class="text-danger">⚠️ Hazard Risk Zone</strong><br>
                ${escapeHtml(zoneName)}
            `, { sticky: true, direction: 'top' });
        }
    });

    hazardZonesLayer.addLayer(geoJsonLayer);
    console.log("Hazard polygons successfully rendered to Leaflet layer.");
}

// Short description of the active filters for the results heading, e.g. "Flooding / Medium "
function describeFilters() {
    const parts = [];
    if (currentFilters.category) parts.push(currentFilters.category);
    if (currentFilters.severity) parts.push(capitalize(currentFilters.severity));
    return parts.length ? `${parts.join(' / ')} ` : '';
}

// Spatial radius alert query (ST_DWithin) plus risk zone check (ST_Contains), both done by PostGIS
// The active category/severity filters are sent too, so the results match what the map shows
async function runSpatialAlertCheck(lat, lng) {
    const radiusInput = document.getElementById('radius-input');
    let radiusKm = radiusInput ? parseFloat(radiusInput.value) : 1;
    if (!Number.isFinite(radiusKm) || radiusKm <= 0) radiusKm = 1.0;

    lastSearch = { lat, lng };
    clearProximityResults();

    try {
        const res = await fetch('/api/incidents/alerts/', {
            method: 'POST',
            headers: { 
                'Content-Type': 'application/json',
                'X-CSRFToken': getCookie('csrftoken')
            },
            body: JSON.stringify({ lat, lng, radius_km: radiusKm, ...currentFilters })
        });

        if (!res.ok) throw new Error(`Status ${res.status}`);
        const data = await res.json();

        searchMarker = L.marker([lat, lng]).addTo(map).bindPopup("Your Search Location").openPopup();
        radiusCircle = L.circle([lat, lng], {
            radius: radiusKm * 1000, 
            color: '#dc3545', 
            fillColor: '#dc3545', 
            fillOpacity: 0.1,
            interactive: false // let clicks pass through to the risk zones and map underneath
        }).addTo(map);

        map.fitBounds(radiusCircle.getBounds(), { padding: [30, 30], animate: true });

        const results = document.getElementById('proximity-results');
        results.innerHTML = '';

        // Geofence warning from PostGIS (ST_Contains): risk zones containing the searched point
        const insideZones = data.risk_zones || [];
        if (insideZones.length > 0) {
            const zoneAlert = document.createElement('div');
            zoneAlert.className = 'alert alert-danger py-2 mb-2';
            zoneAlert.textContent = `⚠️ This location is inside a risk zone: ${insideZones.join(', ')}`;
            results.append(zoneAlert);
        }

        const alerts = data.incidents || [];
        results.insertAdjacentHTML('beforeend', `<h6>Found <strong>${alerts.length}</strong> active ${escapeHtml(describeFilters())}hazards within ${radiusKm} km:</h6>`);

        if (alerts.length === 0) {
            results.insertAdjacentHTML('beforeend', `<p class="text-muted mb-0">No matching hazards detected in this radius zone.</p>`);
            return;
        }

        const list = document.createElement('ol');
        list.className = "mb-0 proximity-list";

        alerts.forEach(inc => {
            const item = document.createElement('li');

            // Title, then category, a severity badge in the map's colours, and the distance.
            // Text is inserted with escapeHtml so user-typed titles can't run as HTML.
            item.innerHTML = `
                <strong>${escapeHtml(inc.title)}</strong>
                <span class="text-muted small">· ${escapeHtml(inc.category)}</span>
                <span class="badge ms-1" style="background: ${getSeverityColor(inc.severity)};">${capitalize(inc.severity)}</span>
                <span class="text-muted small ms-1">${inc.distance_km} km away</span>
            `;

            // Zoom in far enough that clustering stops, then open this incident's popup
            item.onclick = () => {
                popupToReopen = inc.id;
                map.setView([inc.latitude, inc.longitude], 16);
            };
            if (inc.escalated) item.insertAdjacentHTML('beforeend', ' <span class="small text-danger">⬆ escalated</span>');
            list.append(item);
        });
        results.append(list);
    } catch (error) {
        console.error('Alert query error:', error);
        showToast('Hazard search failed. Please check your connection and try again.', 'secondary');
    }
}

// Upvote handler
async function upvoteIncident(incidentId) {
    try {
        const res = await fetch(`/api/incidents/${incidentId}/upvote/`, {
            method: 'POST',
            headers: { 'X-CSRFToken': getCookie('csrftoken') }
        });

        if (res.status === 409) {
            showToast('You have already upvoted this incident.', 'secondary');
            return;
        }
        if (!res.ok) throw new Error(`Status ${res.status}`);
        const data = await res.json();

        // Update the marker and its popup without reloading the map
        const entry = incidentMarkers[incidentId];
        if (entry) {
            entry.inc.upvotes = data.upvotes;
            entry.inc.severity = data.severity;
            entry.inc.escalated = data.severity !== data.reported_severity;
            entry.inc.next_escalation = data.next_escalation;

            entry.marker.setStyle({
                fillColor: getSeverityColor(data.severity),
                weight: entry.inc.escalated ? 3 : 1
            });
            entry.marker.setPopupContent(createPopupHtml(entry.inc));
        }

        // Update the sidebar numbers
        const upvotesEl = document.getElementById('total-upvotes');
        upvotesEl.textContent = parseInt(upvotesEl.textContent) + 1;

        if (data.escalated) {
            if (data.severity === 'critical') {
                const criticalEl = document.getElementById('critical-count');
                criticalEl.textContent = parseInt(criticalEl.textContent) + 1;
            }
            showToast(`⚠️ Community escalated this hazard to <strong>${capitalize(data.severity)}</strong>.`, 'danger');
        }
    } catch (error) {
        console.error('Upvote failed', error);
        showToast('Upvote failed. Please try again.', 'secondary');
    }
}

function clearProximityResults() {
    if (searchMarker) map.removeLayer(searchMarker);
    if (radiusCircle) map.removeLayer(radiusCircle);
    searchMarker = radiusCircle = null;
}

// Update summary (the numbers come from the database, for incidents in view)
function updateResultsSummary(summary) {
    console.log(' Updating summary...');
    const radius = document.getElementById('radius-input')?.value || '1.0';

    document.getElementById('total-incidents').textContent = summary.total_incidents;
    document.getElementById('incidents-count').textContent = summary.total_incidents;
    document.getElementById('critical-count').textContent = summary.critical_incidents;
    document.getElementById('total-upvotes').textContent = summary.total_upvotes;
    document.getElementById('active-radius').textContent = `${radius} km`;
}

// Initialise when DOM is ready
document.addEventListener('DOMContentLoaded', () => {
    console.log('DOM ready, setting up dashboard...');

    loadClusters();
    loadHazardZones();

    // Reload the clusters whenever the map is panned or zoomed
    map.on('moveend', scheduleReload);

    const modalEl = document.getElementById('reportModal');

    // Click the map: fill the report form's coordinates and run a proximity search there
    map.on('click', (e) => {
        if (modalEl && modalEl.classList.contains('show')) return;

        const lat = e.latlng.lat.toFixed(6);
        const lng = e.latlng.lng.toFixed(6);

        document.getElementById('hazardLat').value = lat;
        document.getElementById('hazardLng').value = lng;

        runSpatialAlertCheck(e.latlng.lat, e.latlng.lng);
    });

    // Location-aware alerts: search around the device's real GPS position (needs HTTPS or localhost)
    document.getElementById('useLocationBtn')?.addEventListener('click', () => {
        if (!navigator.geolocation) {
            showToast('Location is not supported by this browser.', 'secondary');
            return;
        }
        navigator.geolocation.getCurrentPosition(
            (pos) => {
                const { latitude, longitude } = pos.coords;
                // Pre-fill the report form so the user can report a hazard where they stand
                document.getElementById('hazardLat').value = latitude.toFixed(6);
                document.getElementById('hazardLng').value = longitude.toFixed(6);
                runSpatialAlertCheck(latitude, longitude);
            },
            (err) => showToast(
                err.code === err.PERMISSION_DENIED ? 'Location permission was denied.' : 'Could not get your location.',
                'secondary'
            ),
            { enableHighAccuracy: true, timeout: 10000 }
        );
    });

    // Filter handlers
    document.getElementById('apply-filters')?.addEventListener('click', () => {
        currentFilters = {};
        const cat = document.getElementById('category-filter')?.value;
        const sev = document.getElementById('severity-filter')?.value;

        if (cat) currentFilters.category = cat;
        if (sev) currentFilters.severity = sev;

        loadClusters();

        // Re-run the latest proximity search so its results match the new filters
        if (lastSearch) {
            runSpatialAlertCheck(lastSearch.lat, lastSearch.lng);
        }
    });

    document.getElementById('clear-filters')?.addEventListener('click', () => {
        document.getElementById('category-filter').value = '';
        document.getElementById('severity-filter').value = '';
        document.getElementById('radius-input').value = '1';
        currentFilters = {};
        lastSearch = null;
        clearProximityResults();
        document.getElementById('proximity-results').innerHTML = '<p class="text-muted mb-0">Click anywhere on the map to trigger a spatial hazard alert search.</p>';
        loadClusters();
    });

    // Layer toggles
    document.getElementById('show-incidents')?.addEventListener('change', (e) => {
        if (e.target.checked) map.addLayer(incidentsLayer);
        else map.removeLayer(incidentsLayer);
    });

    document.getElementById('show-heatmap')?.addEventListener('change', () => {
        loadClusters();
    });

    document.getElementById('show-hazard-zones')?.addEventListener('change', () => {
        renderHazardZones(currentHazardZones);
    });

    // Submit new hazard report form
    const form = document.getElementById('incidentForm');
    if (form) {
        form.addEventListener('submit', async (e) => {
            e.preventDefault();
            const payload = {
                title: document.getElementById('hazardTitle').value,
                description: document.getElementById('hazardDescription').value.trim(),
                category: document.getElementById('hazardCategory').value,
                severity: document.getElementById('hazardSeverity').value,
                latitude: parseFloat(document.getElementById('hazardLat').value),
                longitude: parseFloat(document.getElementById('hazardLng').value)
            };

            try {
                const res = await fetch('/api/incidents/', {
                    method: 'POST',
                    headers: {
                        'Content-Type': 'application/json',
                        'X-CSRFToken': getCookie('csrftoken')
                    },
                    body: JSON.stringify(payload)
                });

                if (res.ok) {
                    const modalInstance = bootstrap.Modal.getInstance(modalEl) || new bootstrap.Modal(modalEl);
                    modalInstance.hide();
                    form.reset();
                    showToast('Hazard reported. Thank you!', 'success');
                    loadClusters();
                } else {
                    // Show the serializer's validation messages (e.g. "latitude: Latitude must be between -90 and 90")
                    let message = 'Could not report hazard. Please check your inputs.';
                    try {
                        const errors = await res.json();
                        const details = Object.entries(errors)
                            .map(([field, msgs]) => `${escapeHtml(field)}: ${escapeHtml([].concat(msgs).join(' '))}`)
                            .join('<br>');
                        if (details) message += `<br>${details}`;
                    } catch (parseError) {
                        // Response wasn't JSON (e.g. a server error page): keep the generic message
                    }
                    showToast(message, 'danger');
                }
            } catch (error) {
                console.error('Error submitting hazard:', error);
                showToast('Could not submit report. Please check your connection.', 'secondary');
            }
        });
    }
});

console.log(' Dashboard script loaded');