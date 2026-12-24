'use strict';
const $ = id => document.getElementById(id);
const esc = s => String(s).replace(/[&<>"']/g, c => ({ '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;' }[c]));
const num = (n, dec = 0) => Number(n).toLocaleString('he-IL', { maximumFractionDigits:dec });
const people = n => n === null ? 'אין נתון אוכלוסייה' : `כ-${num(n < 100 ? n : Math.round(n / 10) * 10)}`;
const pct = s => s > 0 && s < 0.01 ? 'פחות מ-1%' : `${Math.round(s * 100)}%`;

const LEVELS = {   // drawn in this order, the most urgent on top
  not_covered: { text:'מחוץ לתחום המודל (ים סוף)', style:{ radius:5, color:'#374151', weight:1, fillColor:'#9ca3af' } },
  safe:        { text:'בטוח', style:{ radius:3.5, color:'#fff', weight:1, fillColor:'#15803d' } },
  standby:     { text:'המתנה', style:{ radius:7, color:'#854d0e', weight:1.5, fillColor:'#facc15' } },
  partial:     { text:'פינוי חלקי', style:{ radius:7, color:'#d92d20', weight:4, fillColor:'#fff' } },
  evacuate_now:{ text:'פינוי מיידי', style:{ radius:9, color:'#fff', weight:2, fillColor:'#d92d20' } },
};
const PRIORITY = { critical:'קריטית', high:'גבוהה', medium:'בינונית', low:'נמוכה' };
const THREAT = {
  none:       ['אין איום צונאמי', 'לפי המיקום, העומק והעוצמה לא צפוי צונאמי.'],
  information:['לידיעה בלבד', 'לא צפוי צונאמי מסוכן בחוף הישראלי.'],
  advisory:   ['התרעה: להתרחק מקו המים', 'ייתכנו זרמים חזקים ועליית מים מקומית בחוף.'],
  watch:      ['אזהרה: סכנת צונאמי', 'ייתכן גל שיציף את החוף. יש להיערך לפינוי.'],
};
const EXAMPLES = [
  { name:'קשת קפריסין, 7.5 (היפותטי)', lat:34.4, lon:32.3, magnitude:7.5, depth_km:20 },
  { name:'כרתים, 8.5 (בדומה לשנת 365)', lat:35.0, lon:23.3, magnitude:8.5, depth_km:20 },
  { name:'הים האגאי, 7.7 (בדומה ל-1956)', lat:36.7, lon:25.8, magnitude:7.7, depth_km:25 },
  { name:'מול חוף חיפה, 6.3 (היפותטי)', lat:33.2, lon:34.3, magnitude:6.3, depth_km:10 },
];

// ---- Map
const map = L.map('map', { zoomControl:false, preferCanvas:false }).fitBounds([[31.5, 34.3], [33.15, 35.4]]);
L.control.zoom({ position:'bottomright', zoomInTitle:'הגדלה', zoomOutTitle:'הקטנה' }).addTo(map);
L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png',
  { maxZoom:18, className:'base-tiles', attribution:'&copy; OpenStreetMap contributors' }).addTo(map);
map.createPane('roads').style.zIndex = 410;
map.createPane('settle').style.zIndex = 420;

// Elevation relief: AWS Terrarium tiles decoded in the browser. Gray-brown, so it never competes with risk colours
const Relief = L.GridLayer.extend({
  createTile(c, done) {
    const tile = document.createElement('canvas'); tile.width = tile.height = 256;
    const img = new Image(); img.crossOrigin = 'anonymous';
    img.onload = () => {
      const ctx = tile.getContext('2d'); ctx.drawImage(img, 0, 0);
      const d = ctx.getImageData(0, 0, 256, 256), p = d.data;
      for (let i = 0; i < p.length; i += 4) {
        const e = p[i] * 256 + p[i+1] + p[i+2] / 256 - 32768;
        p[i] = 84; p[i+1] = 66; p[i+2] = 48;
        p[i+3] = e <= 0 ? 0 : Math.min(150, 12 + Math.sqrt(e) * 5);
      }
      ctx.putImageData(d, 0, 0); done(null, tile);
    };
    img.onerror = () => done(null, tile);
    img.src = `https://s3.amazonaws.com/elevation-tiles-prod/terrarium/${c.z}/${c.x}/${c.y}.png`;
    return tile;
  }
});
const groups = { heat:new Relief({ maxNativeZoom:12 }), settlements:L.layerGroup(), flooded:L.layerGroup(),
                 corridors:L.layerGroup(), cutoff:L.layerGroup(), blocks:L.layerGroup() };
document.querySelectorAll('[data-layer]').forEach(cb => {
  const sync = () => cb.checked ? groups[cb.dataset.layer].addTo(map) : map.removeLayer(groups[cb.dataset.layer]);
  cb.onchange = sync; sync();
});
const legend = L.control({ position:'bottomleft' });
legend.onAdd = () => {
  const d = L.DomUtil.create('div', 'legend');
  d.innerHTML = `<div><i class="dot red"></i>פינוי מיידי</div><div><i class="dot part"></i>פינוי חלקי</div>
    <div><i class="dot yellow"></i>המתנה</div><div><i class="dot green"></i>בטוח</div>
    <div><i class="line red"></i>כביש מוצף</div><div><i class="line green"></i>ציר פינוי פתוח</div>
    <div><i class="stop mini"></i>נקודת חסימה</div>`;
  return d;
};
legend.addTo(map);

// ---- State
const state = { tab:'evacuate_now', data:null, markers:{}, pins:[], quake:null };

function setStatus(ok, text) {
  $('pill').className = 'pill ' + (ok ? 'ok' : 'err'); $('pillText').textContent = ok ? 'מחובר' : 'שגיאה';
  $('error').hidden = ok; $('errorText').textContent = ok ? '' : text;
}
function clearResults() {   // never leave an old scenario on screen after a failure
  state.data = null; state.pins = []; state.markers = {};
  for (const k of ['settlements', 'flooded', 'corridors', 'cutoff', 'blocks']) groups[k].clearLayers();
  for (const id of ['cPeople', 'cE', 'cP', 'cS', 'cF', 'cKm', 'cB']) $(id).textContent = '-';
  $('cPeopleNote').textContent = ''; renderList();
}

// ---- Settlements
function arrivalOf(id) {
  const a = state.quake && state.quake.arrivals.find(x => x.id === id);
  return a ? state.quake.origin + a.minutes * 60000 : null;
}
const clock = ms => new Date(ms).toLocaleTimeString('he-IL', { hour:'2-digit', minute:'2-digit' });

function settlementPopup(s, lvl) {
  const rows = [`<b>${esc(s.name)}</b> · ${LEVELS[lvl].text}`];
  if (lvl === 'evacuate_now' || lvl === 'partial') {
    rows.push(`<span class="pop">${people(s.evacuees)}</span>${s.evacuees === null ? '' : 'תושבים לפינוי (הערכה)'}`);
    rows.push(`שטח בנוי מוצף: ${pct(s.flooded_share)}`);
  }
  rows.push(`תושבים ביישוב: ${s.population === null ? 'אין נתון' : num(s.population)}`);
  if (lvl !== 'not_covered') rows.push(`גובה במרכז היישוב: ${num(s.elevation_m)} מ׳`);
  if (s.flood_level_m > 0) rows.push(`מפלס מים מרבי משוער: ${num(s.flood_level_m, 1)} מ׳`);
  const t = arrivalOf(s.id);
  if (t) rows.push(`<b>הגעת הגל: לא לפני ${clock(t)}</b>`);
  return rows.join('<br>');
}
function renderSettlements(d) {
  groups.settlements.clearLayers(); state.markers = {};
  for (const [lvl, def] of Object.entries(LEVELS)) for (const s of d[lvl]) {
    state.markers[s.id] = L.circleMarker([s.lat, s.lon], { pane:'settle', fillOpacity:1, ...def.style })
      .bindPopup(() => settlementPopup(s, lvl)).bindTooltip(esc(s.name)).addTo(groups.settlements);
  }
  $('cPeople').textContent = num(Math.round(d.evacuees_total / 100) * 100);
  $('cPeopleNote').textContent = !d.unknown_population ? ''
    : `לא כולל ${d.unknown_population === 1 ? 'יישוב אחד' : `${d.unknown_population} יישובים`} ללא נתון אוכלוסייה`;
  $('cE').textContent = num(d.evacuate_now.length); $('cP').textContent = num(d.partial.length);
  $('cS').textContent = num(d.standby.length); $('cF').textContent = num(d.safe.length);
}

// ---- Roads
const nearText = p => p.near ? `ליד ${p.near.name} (${num(p.near.km, 1)} ק״מ)` : '';
function renderRoads(r) {
  for (const k of ['flooded', 'corridors', 'cutoff', 'blocks']) groups[k].clearLayers();
  state.pins = [];
  if (!r) { $('cKm').textContent = $('cB').textContent = '-'; return; }
  const draw = (fc, group, style, text) => L.geoJSON(fc, { pane:'roads', style,
    onEachFeature:(f, l) => l.bindTooltip(`${esc(f.properties.name)} (${text})`, { sticky:true }) }).addTo(groups[group]);
  draw(r.cut_off_roads, 'cutoff', { color:'#6b7280', weight:3, dashArray:'5 5' }, 'יבש, אך מנותק');
  draw(r.open_corridors, 'corridors', { color:'#15803d', weight:3.5, opacity:.85 }, 'פתוח לפינוי');
  draw(r.flooded_roads, 'flooded', { color:'#d92d20', weight:5, opacity:.9 }, 'סגור');
  for (const f of r.block_points.features) {
    const [lon, lat] = f.geometry.coordinates, p = f.properties;
    const mk = L.marker([lat, lon], { alt:'נקודת חסימה', icon:L.divIcon({ className:'', html:'<i class="stop"></i>', iconSize:[22, 22] }) })
      .bindPopup(`<b>נקודת חסימה למשטרה</b><br>${p.roads.map(esc).join('<br>')}<br>${esc(nearText(p))}<br>עדיפות: ${PRIORITY[p.priority]}`)
      .bindTooltip(esc(p.roads.join(' / '))).addTo(groups.blocks);
    state.pins.push({ lat, lon, p, mk });
  }
  $('cKm').textContent = num(r.summary.closed_road_km); $('cB').textContent = num(r.summary.block_points_total);
}

// ---- List
function renderList() {
  const el = $('list'), d = state.data; el.innerHTML = '';
  document.querySelectorAll('[data-tab]').forEach(b => {
    b.classList.toggle('active', b.dataset.tab === state.tab); b.setAttribute('aria-pressed', b.dataset.tab === state.tab); });
  if (!d) return;
  const add = (html, go) => {
    const b = document.createElement('button'); b.className = 'item'; b.innerHTML = html; b.onclick = go; el.appendChild(b); };
  if (state.tab === 'police') {
    for (const pin of state.pins) add(
      `<b><span class="badge ${esc(pin.p.priority)}">${PRIORITY[pin.p.priority]}</span>${esc(pin.p.roads.join(' / '))}</b>
       <small>${esc(nearText(pin.p))}${pin.p.merged > 1 ? ` · ${pin.p.merged} כניסות סמוכות` : ''}</small>`,
      () => { map.setView([pin.lat, pin.lon], 14); pin.mk.openPopup(); });
  } else {
    const items = [...d[state.tab]].sort((a, b) => (b.evacuees || 0) - (a.evacuees || 0) || b.flooded_share - a.flooded_share);
    for (const s of items) {
      const t = arrivalOf(s.id);
      const sub = state.tab === 'standby' ? 'יבש, אך קרוב למפלס המים'
        : `${s.evacuees === null ? 'אין נתון אוכלוסייה' : people(s.evacuees) + ' תושבים לפינוי'} · ${pct(s.flooded_share)} מהשטח מוצף`;
      add(`<b>${esc(s.name)}</b><small>${sub}${t ? ` · הגעה: ${clock(t)}` : ''}</small>`,
        () => { map.setView([s.lat, s.lon], 13); state.markers[s.id].openPopup(); });
    }
  }
  if (!el.children.length) el.innerHTML = '<div class="empty">אין פריטים בתרחיש הזה.</div>';
}

// ---- Requests
async function api(path, body) {
  let res;
  try {
    res = await fetch(path, body && { method:'POST', headers:{ 'Content-Type':'application/json' }, body:JSON.stringify(body) });
  } catch { throw new Error('אין חיבור לשרת. התוצאות נמחקו כדי שלא יוצג מידע ישן.'); }
  if (!res.ok) { const e = new Error(`השרת החזיר שגיאה (${res.status})`); e.status = res.status; throw e; }
  return res.json();
}
let seq = 0, timer;
async function run() {
  clearTimeout(timer);
  const my = ++seq, h = parseFloat($('h').value);
  $('hVal').textContent = h.toFixed(1);
  document.querySelectorAll('[data-h]').forEach(b => b.classList.toggle('active', parseFloat(b.dataset.h) === h));
  const [s, r] = await Promise.allSettled([api('/scenarios/analyze', { wave_height_m:h }), api('/scenarios/roads', { wave_height_m:h })]);
  if (my !== seq) return;   // a newer request superseded this one
  const noRoads = r.status === 'rejected' && r.reason.status === 404;
  const failed = s.status === 'rejected' ? s : r.status === 'rejected' && !noRoads ? r : null;
  if (failed) { clearResults(); setStatus(false, failed.reason.message); return; }
  setStatus(true);
  $('notice').hidden = !noRoads;
  state.data = s.value; renderSettlements(s.value); renderRoads(noRoads ? null : r.value); renderList();
}

// ---- Earthquake mode
let epicentre = null, tick = null;
function showEpicentre(lat, lon) {
  if (epicentre) epicentre.remove();
  epicentre = L.marker([lat, lon], { alt:'מוקד הרעידה', icon:L.divIcon({ className:'', html:'<div class="epi"></div>', iconSize:[26, 26] }) })
    .bindTooltip('מוקד הרעידה').addTo(map);
}
function resetQuake() {
  state.quake = null; clearInterval(tick); $('quakeResult').innerHTML = '';
  if (epicentre) { epicentre.remove(); epicentre = null; }
}
function fillQuake(q) {
  resetQuake();
  $('qMag').value = q.magnitude; $('qDepth').value = Math.round(q.depth_km);
  $('qLat').value = q.lat.toFixed(2); $('qLon').value = q.lon.toFixed(2);
  originTime = q.time_ms || null; showEpicentre(q.lat, q.lon);
}
let originTime = null;   // real quakes have one; a what-if scenario starts "now"
const FIELDS = ['qMag', 'qDepth', 'qLat', 'qLon'];

function countdown() {
  const el = $('count'), q = state.quake;
  if (!el || !q) return;
  const min = Math.floor((q.origin + q.arrivals[0].minutes * 60000 - Date.now()) / 60000);
  el.textContent = min >= 0 ? `${min} דקות ${q.threat === 'watch' ? 'לפינוי' : 'עד הגל הראשון'}` : 'זמן ההגעה המוערך כבר עבר';
}
async function calcQuake() {
  if (FIELDS.some(id => !$(id).value || !$(id).checkValidity())) {
    $('quakeResult').innerHTML = '<div class="notice err">יש למלא ערכים תקינים: עוצמה עד 9.5, עומק עד 700 ק״מ, ומוקד במזרח הים התיכון (רוחב 30.8 עד 38, אורך 19 עד 36.25).</div>';
    return;
  }
  const [magnitude, depth_km, lat, lon] = FIELDS.map(id => parseFloat($(id).value));
  let q;
  $('calc').disabled = true;
  try { q = await api('/scenarios/earthquake', { lat, lon, magnitude, depth_km }); }
  catch (e) { resetQuake(); $('quakeResult').innerHTML = `<div class="notice err">${esc(e.message)}</div>`; return; }
  finally { $('calc').disabled = false; }
  resetQuake(); showEpicentre(lat, lon);
  q.origin = originTime || Date.now();
  if (q.threat === 'information') q.arrivals = [];   // no dangerous wave: a countdown would mislead
  state.quake = q.arrivals.length ? q : null;
  const [title, text] = THREAT[q.threat];
  let html = `<div class="result ${q.threat}"><h3>${title}</h3><p>${text}</p>`;
  if (q.arrivals.length) {
    const seen = new Set();   // first arrival, then a sample of larger towns along the coast
    const main = ['נהריה', 'עכו', 'חיפה', 'נתניה', 'תל אביב–יפו', 'אשדוד'];
    const rows = q.arrivals.filter((a, i) => (i === 0 || main.includes(a.name)) && !seen.has(a.name) && seen.add(a.name));
    html += `<p>גובה גל משוער בחוף: <b>${num(q.wave_low_m, 1)} עד ${num(q.wave_high_m, 1)} מ׳</b> (סדר גודל בלבד)</p>
      <p>${originTime ? 'זמן עד הגל הראשון:' : 'אם הרעידה קרתה עכשיו:'}<br><span class="count" id="count"></span></p>
      <table><tr><th>יישוב</th><th>דקות מהרעידה</th><th>שעת הגעה</th></tr>
      ${rows.map(a => `<tr><td>${esc(a.name)}</td><td>${Math.floor(a.minutes)}</td><td>${clock(q.origin + a.minutes * 60000)}</td></tr>`).join('')}</table>
      <p>${q.threat === 'watch' ? 'המפה מציגה את הקצה הגבוה של הטווח.' : 'בדרגה זו מתרחקים מהמים, ואין פינוי יישובים.'}</p>`;
  }
  html += '<p class="warn">לא מכוסה: צונאמי ממפולת תת-ימית, שיכול להגיע תוך דקות. רעידה חזקה בחוף או נסיגת מים: מתפנים מיד, בלי לחכות להתרעה.</p></div>';
  $('quakeResult').innerHTML = html;
  countdown(); if (state.quake) tick = setInterval(countdown, 10000);
  // evacuation map only for a "watch": high end of the range, rounded up to the slider step
  $('h').value = q.threat === 'watch' ? Math.min(30, Math.ceil(q.wave_high_m * 2) / 2) : 0;
  await run();
  map.fitBounds([[Math.min(lat, 31.5), Math.min(lon, 34.3)], [Math.max(lat, 33.1), Math.max(lon, 35.3)]], { padding:[30, 30] });
}
async function loadRecent() {
  const sel = $('recent');
  try {
    const list = await api('/earthquakes/recent');
    sel.innerHTML = `<option value="">${list.length ? `${list.length} רעידות ב-30 הימים האחרונים` : 'לא נרשמו רעידות מעל 4 ב-30 הימים האחרונים'}</option>`;
    list.forEach((q, i) => sel.add(new Option(`${q.magnitude.toFixed(1)} · ${new Date(q.time_ms).toLocaleDateString('he-IL')} · ${q.place}`, i)));
    sel.onchange = () => { if (sel.value !== '') { $('examples').value = ''; fillQuake(list[sel.value]); calcQuake(); } };
  } catch { sel.innerHTML = '<option value="">השירות של USGS לא זמין, אפשר להזין ידנית</option>'; }
}
EXAMPLES.forEach((q, i) => $('examples').add(new Option(q.name, i)));
$('examples').onchange = e => { if (e.target.value !== '') { $('recent').value = ''; fillQuake(EXAMPLES[e.target.value]); calcQuake(); } };
FIELDS.forEach(id => $(id).oninput = () => { originTime = null; $('recent').value = $('examples').value = ''; });
$('calc').onclick = calcQuake;

function setPicking(on) {
  $('map').classList.toggle('picking', on); $('pick').setAttribute('aria-pressed', on); $('pick').classList.toggle('active', on);
  $('pick').textContent = on ? 'לחצו על המפה במקום המוקד' : 'בחירת מוקד על המפה';
}
$('pick').onclick = () => {
  const on = $('pick').getAttribute('aria-pressed') !== 'true'; setPicking(on);
  if (on) map.fitBounds([[31, 22], [37, 36]]);
};
// capture phase: the click must pick a point even when it lands on a settlement or a road
$('map').addEventListener('click', e => {
  if ($('pick').getAttribute('aria-pressed') !== 'true' || e.target.closest('.leaflet-control')) return;
  e.stopPropagation(); setPicking(false);
  const p = map.mouseEventToLatLng(e);
  $('qLat').value = p.lat.toFixed(2); $('qLon').value = p.lng.toFixed(2);
  originTime = null; $('recent').value = $('examples').value = ''; calcQuake();
}, true);

let recentLoaded = false;
document.querySelectorAll('[data-mode]').forEach(b => b.onclick = () => {
  const quake = b.dataset.mode === 'quake';
  document.querySelectorAll('[data-mode]').forEach(x => { x.classList.toggle('active', x === b); x.setAttribute('aria-pressed', x === b); });
  $('modeQuake').hidden = !quake; $('modeWave').hidden = quake;
  if (quake) { if (!recentLoaded) { recentLoaded = true; loadRecent(); } }
  else { resetQuake(); setPicking(false); $('examples').value = $('recent').value = ''; renderList(); }
});

// ---- Wave mode
$('h').oninput = () => { $('hVal').textContent = parseFloat($('h').value).toFixed(1); clearTimeout(timer); timer = setTimeout(run, 200); };
document.querySelectorAll('[data-h]').forEach(b => b.onclick = () => { $('h').value = b.dataset.h; run(); });
document.querySelectorAll('[data-tab]').forEach(b => b.onclick = () => { state.tab = b.dataset.tab; renderList(); });
$('retry').onclick = run;
run();

// ---- Help window (the browser handles Esc and keeps focus inside)
const helpBox = $('helpBox'), helpVideo = $('helpVideo');
$('help').onclick = () => { helpVideo.preload = 'metadata'; helpBox.showModal(); };
const closeHelp = () => { helpVideo.pause(); helpBox.close(); };   // pause first: the close event can come late
$('helpClose').onclick = closeHelp;
helpBox.addEventListener('mousedown', e => {   // a press on the dark area, not inside the window
  const r = helpBox.getBoundingClientRect();
  if (e.target === helpBox && (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom)) closeHelp();
});
for (const ev of ['cancel', 'close']) helpBox.addEventListener(ev, () => helpVideo.pause());   // Esc
helpVideo.addEventListener('error', () => { helpVideo.hidden = true; $('helpError').hidden = false; });
