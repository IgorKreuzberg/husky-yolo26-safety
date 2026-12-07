const state = {
  incidents: [],
  selectedId: null,
  connected: false,
  soundEnabled: false,
  stats: { total: 0, pending: 0, critical: 0, last_patrol: null },
};

const $ = (id) => document.getElementById(id);
const statusLabels = {
  fallen: 'Pessoa caída',
  missing_both: 'Sem capacete e colete',
  missing_helmet: 'Sem capacete',
  missing_vest: 'Sem colete',
  compliant: 'EPIs em conformidade',
};

function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>'"]/g, (character) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;',
  }[character]));
}

function formatNumber(value, digits = 2, suffix = '') {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return '—';
  return `${Number(value).toFixed(digits)}${suffix}`;
}
function formatDate(timestamp) {
  if (!timestamp) return '—';
  return new Intl.DateTimeFormat('pt-BR', { dateStyle: 'short', timeStyle: 'medium' }).format(new Date(timestamp * 1000));
}
function shortTime(timestamp) {
  if (!timestamp) return '—';
  return new Intl.DateTimeFormat('pt-BR', { hour: '2-digit', minute: '2-digit' }).format(new Date(timestamp * 1000));
}

function updateConnection(connected, brokerConnected = connected) {
  state.connected = connected;
  $('connectionBadge').classList.toggle('online', connected);
  $('connectionBadge').classList.toggle('offline', !connected);
  $('connectionText').textContent = connected
    ? 'Husky conectado'
    : (brokerConnected ? 'MQTT conectado · Husky offline' : 'MQTT desconectado');
}

function updateStats(data = {}) {
  state.stats = { ...state.stats, ...data };
  $('pendingCount').textContent = state.stats.pending ?? 0;
  $('criticalCount').textContent = state.stats.critical ?? 0;
  $('totalCount').textContent = state.stats.total ?? 0;
  const patrol = state.stats.last_patrol;
  $('patrolCycle').textContent = patrol?.cycle ? `Ciclo ${patrol.cycle}` : '—';
  $('patrolStatus').textContent = patrol?.returned_to_start ? 'retornou ao ponto inicial' : 'aguardando retorno';
}

function filteredIncidents() {
  const filter = $('historyFilter').value;
  return state.incidents.filter((incident) => {
    if (filter === 'pending') return !incident.acknowledged;
    if (filter === 'critical') return incident.level === 'critical';
    if (filter === 'ppe') return incident.event === 'ppe_violation';
    return true;
  });
}

function renderHistory() {
  const list = $('historyList');
  const incidents = filteredIncidents();
  if (!incidents.length) {
    list.innerHTML = '<p class="history-empty">Nenhuma ocorrência neste filtro.</p>';
    return;
  }
  list.innerHTML = incidents.map((incident) => `
    <button class="history-item ${incident.level === 'critical' ? 'critical' : ''} ${incident.acknowledged ? 'acknowledged' : ''} ${incident.delivery_id === state.selectedId ? 'active' : ''}"
      type="button" data-id="${incident.delivery_id}">
      <span class="history-indicator"></span>
      <span>
        <span class="history-title">${escapeHtml(statusLabels[incident.safety_status] || incident.message || 'Ocorrência')}</span>
        <span class="history-meta">Pessoa ${escapeHtml(incident.person_id ?? '—')} · ${formatNumber(incident.distance_m, 1, ' m')} · X ${formatNumber(incident.x)} / Y ${formatNumber(incident.y)}</span>
      </span>
      <span class="history-time">${shortTime(incident.received_at)}</span>
    </button>
  `).join('');
  list.querySelectorAll('[data-id]').forEach((button) => button.addEventListener('click', () => selectIncident(button.dataset.id)));
}

function ppeChip(element, label, present) {
  const known = typeof present === 'boolean';
  element.textContent = `${label} ${known ? (present ? 'OK' : 'AUSENTE') : 'NÃO AVALIADO'}`;
  element.className = `ppe-chip ${known ? (present ? 'ok' : 'missing') : ''}`;
}

function selectIncident(deliveryId) {
  const incident = state.incidents.find((item) => item.delivery_id === deliveryId);
  if (!incident) return;
  state.selectedId = deliveryId;
  $('emptyState').classList.add('hidden');
  $('incidentContent').classList.remove('hidden');
  $('incidentTitle').textContent = statusLabels[incident.safety_status] || 'Ocorrência detectada';
  $('severityBadge').textContent = incident.level === 'critical' ? 'CRÍTICO' : 'ATENÇÃO';
  $('severityBadge').className = `severity ${incident.level === 'critical' ? 'critical' : 'warning'}`;
  $('incidentMessage').textContent = incident.message || statusLabels[incident.safety_status] || 'Ocorrência detectada';
  $('incidentMeta').textContent = `Pessoa ${incident.person_id ?? '—'} · ${incident.acknowledged ? 'atendimento confirmado' : 'aguardando operador'}`;
  $('evidenceTimestamp').textContent = formatDate(incident.received_at);
  const image = $('evidenceImage');
  if (incident.has_evidence) {
    image.src = `/api/incidents/${encodeURIComponent(incident.delivery_id)}/image`;
    image.alt = `Evidência: ${statusLabels[incident.safety_status] || incident.message}`;
  } else {
    image.removeAttribute('src');
    image.alt = 'Imagem da ocorrência indisponível';
  }
  $('distanceValue').textContent = formatNumber(incident.distance_m, 2, ' m');
  $('confidenceValue').textContent = incident.confidence == null ? '—' : `${Math.round(incident.confidence * 100)}%`;
  $('xValue').textContent = formatNumber(incident.x, 3, ' m');
  $('yValue').textContent = formatNumber(incident.y, 3, ' m');
  $('angleValue').textContent = formatNumber(incident.angle_deg, 1, '°');
  $('frameValue').textContent = incident.map_frame || 'map';
  $('locationLabel').textContent = `X ${formatNumber(incident.x, 3)} · Y ${formatNumber(incident.y, 3)}`;
  ppeChip($('helmetState'), 'Capacete', incident.has_helmet);
  ppeChip($('vestState'), 'Colete', incident.has_vest);
  const ack = $('ackButton');
  ack.disabled = incident.acknowledged;
  ack.textContent = incident.acknowledged ? 'Atendimento confirmado' : 'Confirmar atendimento';
  renderHistory();
}

function showToast(message) {
  const toast = $('toast');
  toast.textContent = message;
  toast.classList.add('visible');
  clearTimeout(showToast.timer);
  showToast.timer = setTimeout(() => toast.classList.remove('visible'), 4200);
}

function playAlert(critical) {
  if (!state.soundEnabled) return;
  const context = new (window.AudioContext || window.webkitAudioContext)();
  const tones = critical ? [880, 660, 880] : [660, 660];
  tones.forEach((frequency, index) => {
    const oscillator = context.createOscillator();
    const gain = context.createGain();
    oscillator.frequency.value = frequency;
    gain.gain.setValueAtTime(0.0001, context.currentTime + index * .22);
    gain.gain.exponentialRampToValueAtTime(.13, context.currentTime + index * .22 + .02);
    gain.gain.exponentialRampToValueAtTime(.0001, context.currentTime + index * .22 + .17);
    oscillator.connect(gain).connect(context.destination);
    oscillator.start(context.currentTime + index * .22);
    oscillator.stop(context.currentTime + index * .22 + .2);
  });
}

function notifyIncident(incident) {
  const title = incident.level === 'critical' ? 'ALERTA CRÍTICO — HUSKY' : 'Ocorrência detectada — Husky';
  const body = `${statusLabels[incident.safety_status] || incident.message} · ${formatNumber(incident.distance_m, 1, ' m')}`;
  showToast(`${title}: ${body}`);
  playAlert(incident.level === 'critical');
  if (state.soundEnabled && Notification.permission === 'granted') new Notification(title, { body });
}

async function loadInitial() {
  try {
    const [incidentsResponse, statusResponse] = await Promise.all([fetch('/api/incidents'), fetch('/api/status')]);
    state.incidents = await incidentsResponse.json();
    const status = await statusResponse.json();
    updateConnection(status.connected, status.broker_connected);
    updateStats(status);
    renderHistory();
    if (state.incidents.length) selectIncident(state.incidents[0].delivery_id);
  } catch (error) {
    updateConnection(false);
    showToast('Não foi possível carregar o painel.');
  }
}

function connectEvents() {
  const events = new EventSource('/api/events');
  events.onmessage = ({ data }) => {
    const event = JSON.parse(data);
    if (typeof event.connected === 'boolean') updateConnection(event.connected, event.broker_connected);
    updateStats(event);
    if (event.kind === 'incident' && event.incident) {
      state.incidents.unshift(event.incident);
      selectIncident(event.incident.delivery_id);
      notifyIncident(event.incident);
    } else if (event.kind === 'acknowledged' && event.incident) {
      const index = state.incidents.findIndex((item) => item.delivery_id === event.incident.delivery_id);
      if (index >= 0) state.incidents[index] = event.incident;
      selectIncident(event.incident.delivery_id);
    }
    renderHistory();
  };
  events.onerror = () => updateConnection(false);
}

$('historyFilter').addEventListener('change', renderHistory);
$('ackButton').addEventListener('click', async () => {
  if (!state.selectedId) return;
  const response = await fetch(`/api/incidents/${encodeURIComponent(state.selectedId)}/ack`, { method: 'POST' });
  if (response.ok) showToast('Atendimento confirmado e registrado.');
});
$('soundButton').addEventListener('click', async () => {
  state.soundEnabled = !state.soundEnabled;
  if (state.soundEnabled && 'Notification' in window && Notification.permission === 'default') await Notification.requestPermission();
  $('soundButton').setAttribute('aria-pressed', String(state.soundEnabled));
  $('soundButton').innerHTML = `<span class="sound-icon">${state.soundEnabled ? '◕' : '◖'}</span> ${state.soundEnabled ? 'Alertas sonoros ativos' : 'Ativar alertas sonoros'}`;
  if (state.soundEnabled) playAlert(false);
});

loadInitial();
connectEvents();
