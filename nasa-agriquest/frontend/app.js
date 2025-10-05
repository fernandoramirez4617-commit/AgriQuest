// ==== Config ====
const API = window.__API_BASE__ || "http://127.0.0.1:8000";

let map, marker, session = null, chart;

// ==== Mapa ====
function initMap(){
  map = L.map('map').setView([19.4326, -99.1332], 6);

  // NASA GIBS (True Color) + OSM
  L.tileLayer('https://gibs.earthdata.nasa.gov/wmts/epsg3857/best/VIIRS_SNPP_CorrectedReflectance_TrueColor/default/{time}/{tilematrixset}/{z}/{y}/{x}.jpg', {
    tilematrixset: 'GoogleMapsCompatible_Level9',
    time: new Date().toISOString().slice(0,10).replace(/-/g,''),
    attribution: 'Imagery © NASA GIBS'
  }).addTo(map);
  L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',{attribution:'© OSM'}).addTo(map);

  marker = L.marker([19.4326, -99.1332], {draggable:true}).addTo(map);
  marker.on('dragend', () => {
    const {lat, lng} = marker.getLatLng();
    document.getElementById('lat').value = lat.toFixed(6);
    document.getElementById('lon').value = lng.toFixed(6);
  });
  map.on('click', (e)=>{
    marker.setLatLng(e.latlng);
    document.getElementById('lat').value = e.latlng.lat.toFixed(6);
    document.getElementById('lon').value = e.latlng.lng.toFixed(6);
  });
}

// ==== Utilidades ====
async function api(path, opts={}){
  const res = await fetch(API + path, {headers:{'Content-Type':'application/json'}, ...opts});
  if(!res.ok) throw new Error('HTTP '+res.status);
  return res.json();
}

// Mensaje suelto como tarjeta
function log(msg){
  const el = document.getElementById('log');
  if(!el) return;
  const today = new Date().toISOString().slice(0,10);
  el.insertAdjacentHTML('afterbegin', `
    <div class="log-item">
      <div class="log-head">
        <span class="log-date">${today}</span>
        <span class="chip">Info</span>
      </div>
      <div class="log-note">${msg}</div>
    </div>
  `);
}

// ==== Timeline / Historial bonito ====
function renderHistory(state){
  const el = document.getElementById('log');
  if(!el) return;

  const items = (state.history || []).slice(-50).reverse().map(h => {
    const actionLabel =
      h.action === 'irrigate'  ? 'Irrigar'   :
      h.action === 'fertilize' ? 'Fertilizar':
      h.action === 'graze'     ? 'Pastoreo'  : 'Descanso';

    return `
      <div class="log-item">
        <div class="log-head">
          <span class="log-date">${h.date}</span>
          <span class="chip action">${actionLabel}</span>
        </div>
        <div class="log-chips">
          <span class="chip">ETo ${h.eto_mm}mm</span>
          <span class="chip rain">Lluvia ${h.rain_mm}mm</span>
          <span class="chip soil">Suelo ${h.soil_mm}mm</span>
          <span class="chip health">Salud ${h.biomass_idx}%</span>
          ${h.n_kg_ha !== undefined ? `<span class="chip">N ${h.n_kg_ha} kg/ha</span>` : ''}
        </div>
        <div class="log-note">${h.notes || ''}</div>
      </div>`;
  });

  el.innerHTML = items.join('') || `
    <div class="log-item">
      <div class="log-note">Aún no hay eventos. Pulsa <strong>Siguiente día</strong> o realiza una acción.</div>
    </div>`;
}

// ==== Clima (POWER) del día ====
function renderClimate(state){
  if(!state || !state.climate || state.climate.length === 0) return;

  const idx = Math.min(state.day_index ?? 0, state.climate.length - 1);
  const c = state.climate[idx] || state.climate[state.climate.length - 1];

  const set = (id, val) => {
    const el = document.getElementById(id);
    if(el) el.textContent = val;
  };

  set('c-date', c?.date ?? '—');
  set('c-tmax', Number.isFinite(c?.tmax)     ? c.tmax.toFixed(1)    : '—');
  set('c-tmin', Number.isFinite(c?.tmin)     ? c.tmin.toFixed(1)    : '—');
  set('c-rain', Number.isFinite(c?.rain_mm)  ? c.rain_mm.toFixed(2) : '—');
  set('c-eto',  Number.isFinite(c?.eto_mm)   ? c.eto_mm.toFixed(2)  : '—');
}

// ==== Render de métricas + gráfica ====
function render(state){
  // KPIs
  document.getElementById('m-soil').textContent = state.soil_mm.toFixed(1);
  document.getElementById('m-n').textContent    = state.n_kg_ha.toFixed(1);
  document.getElementById('m-bio').textContent  = state.biomass_idx.toFixed(0);

  // Series (si no hay historial, usa punto del día actual)
  let labels = [], soil = [], bio = [], rain = [];
  if(state.history && state.history.length){
    labels = state.history.map(h=>h.date);
    soil   = state.history.map(h=>h.soil_mm);
    bio    = state.history.map(h=>h.biomass_idx);
    rain   = state.history.map(h=>h.rain_mm);
  }else{
    const i = state.day_index;
    const c = state.climate[i] || state.climate[state.climate.length-1];
    labels = [c.date];
    soil   = [state.soil_mm];
    bio    = [state.biomass_idx];
    rain   = [c.rain_mm];
  }

  const canvas = document.getElementById('chart');
  const ctx = canvas.getContext('2d');
  if(chart) chart.destroy();

  const gSoil = ctx.createLinearGradient(0,0,0,ctx.canvas.height);
  gSoil.addColorStop(0,'rgba(59,130,246,0.35)');
  gSoil.addColorStop(1,'rgba(59,130,246,0)');

  const gBio = ctx.createLinearGradient(0,0,0,ctx.canvas.height);
  gBio.addColorStop(0,'rgba(34,197,94,0.35)');
  gBio.addColorStop(1,'rgba(34,197,94,0)');

  chart = new Chart(ctx, {
    data: {
      labels,
      datasets: [
        { label:'Suelo (mm)', data:soil, yAxisID:'y', type:'line', tension:.35,
          fill:true, backgroundColor:gSoil, borderColor:'rgba(59,130,246,1)',
          borderWidth:2, pointRadius:0, pointHoverRadius:3 },
        { label:'Salud (%)', data:bio, yAxisID:'y', type:'line', tension:.35,
          fill:true, backgroundColor:gBio, borderColor:'rgba(34,197,94,1)',
          borderWidth:2, pointRadius:0, pointHoverRadius:3 },
        { label:'Lluvia (mm)', data:rain, yAxisID:'y1', type:'bar',
          backgroundColor:'rgba(99,102,241,0.40)', borderWidth:0 }
      ]
    },
    options: {
      responsive:true, maintainAspectRatio:false,
      interaction:{ mode:'index', intersect:false },
      plugins:{
        legend:{ position:'top', labels:{ boxWidth:12 } },
        tooltip:{ callbacks:{ label:ctx => `${ctx.dataset.label}: ${(+ctx.parsed.y).toFixed(1)}` } }
      },
      scales:{
        x:{ grid:{ display:false }, ticks:{ color:'#cbd5e1', maxRotation:0 } },
        y:{ beginAtZero:true, grid:{ color:'rgba(255,255,255,0.08)' }, ticks:{ color:'#cbd5e1' } },
        y1:{ beginAtZero:true, position:'right', grid:{ drawOnChartArea:false }, ticks:{ color:'#cbd5e1' } }
      },
      animation:{ duration:600, easing:'easeOutQuart' }
    }
  });

  // Timeline + Clima
  renderHistory(state);
  renderClimate(state);
}

// ==== Flujo de juego ====
async function startGame(){
  const lat = parseFloat(document.getElementById('lat').value);
  const lon = parseFloat(document.getElementById('lon').value);
  const area = parseFloat(document.getElementById('area').value);
  const crop = document.getElementById('crop').value;
  try{
    const res = await api('/api/init', {method:'POST', body: JSON.stringify({lat,lon,area_m2:area,crop})});
    session = res.session;
    log('Partida iniciada. Día base: ' + session.climate[session.day_index].date);
    render(session);
  }catch(e){
    alert('No se pudo iniciar. ¿Backend en http://127.0.0.1:8000 y con Internet?');
    console.error(e);
  }
}

async function doAction(action){
  if(!session) return alert('Primero inicia la partida.');
  const amount = (action==='irrigate')? parseFloat(document.getElementById('val-irrigate').value||'0')
    : (action==='fertilize')? parseFloat(document.getElementById('val-fertilize').value||'0')
    : (action==='graze')? parseFloat(document.getElementById('val-graze').value||'0')
    : null;
  try{
    const res = await api('/api/step', {method:'POST', body: JSON.stringify({session_id: session.id, action, amount})});
    session = res.session;
    render(session);
  }catch(e){
    alert('Acción falló.');
    console.error(e);
  }
}

// ==== Inicio ====
document.addEventListener('DOMContentLoaded', () => {
  initMap();
  document.getElementById('btn-start').addEventListener('click', startGame);
  document.querySelectorAll('.actions button[data-action]').forEach(b => {
    b.addEventListener('click', () => doAction(b.dataset.action));
  });
  document.getElementById('btn-next').addEventListener('click', ()=> doAction('rest'));
});
