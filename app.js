const $ = id => document.getElementById(id);
function sessionToken() {
  const prefix = '#session=';
  const fragment = window.location.hash;
  if (fragment.startsWith(prefix)) {
    const value = fragment.slice(prefix.length);
    window.history.replaceState(null, '', window.location.pathname + window.location.search);
    try { window.sessionStorage.setItem('iphone-location-session', value); } catch (error) {}
    return value;
  }
  try { return window.sessionStorage.getItem('iphone-location-session') || ''; } catch (error) { return ''; }
}
const token = sessionToken();
let status = {}, presets = [], favorites = [], devices = [];
let selected = {name: 'Abu Ghraib Prison', latitude: 33.2925, longitude: 44.065};
let center = {latitude: selected.latitude, longitude: selected.longitude}, zoom = 15;
let deviceBusy = false, toastTimer, lastPlaces = '';
const map = $('map');

function toast(message) { $('toast').textContent = message; $('toast').hidden = false; clearTimeout(toastTimer); toastTimer = setTimeout(() => $('toast').hidden = true, 6500); }
async function api(path, data) {
  const response = await fetch('/api/' + path, {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Session-Token': token}, body: JSON.stringify(data || {})});
  const result = await response.json();
  if (!response.ok) throw Error(result.error || 'The request failed.');
  return result;
}
function readLocation() {
  const latitude = Number($('latitude').value), longitude = Number($('longitude').value);
  if (!$('latitude').value.trim() || !$('longitude').value.trim() || !Number.isFinite(latitude) || !Number.isFinite(longitude) || latitude < -90 || latitude > 90 || longitude < -180 || longitude > 180) throw Error('Enter valid latitude (−90 to 90) and longitude (−180 to 180).');
  return {name: $('place-name').value.trim() || 'Custom location', latitude, longitude};
}
function choose(place, recenter = true) {
  selected = {name: place.name, latitude: Number(place.latitude), longitude: Number(place.longitude)};
  $('place-name').value = selected.name; $('latitude').value = selected.latitude; $('longitude').value = selected.longitude;
  $('map-title').textContent = selected.name;
  $('map-coordinates').textContent = selected.latitude.toFixed(5) + ', ' + selected.longitude.toFixed(5);
  if (recenter) center = {...selected};
  drawMap(); renderPlaces();
}
function placeButton(place, parent, index) {
  const button = document.createElement('button'); button.className = 'place';
  if (Math.abs(place.latitude - selected.latitude) < .00001 && Math.abs(place.longitude - selected.longitude) < .00001) button.classList.add('selected');
  const icon = document.createElement('span'); icon.className = 'place-icon'; icon.textContent = index === 0 ? '⌖' : '↗';
  const copy = document.createElement('span'), title = document.createElement('strong'), detail = document.createElement('small');
  title.textContent = place.name; detail.textContent = place.detail || `${Number(place.latitude).toFixed(4)}, ${Number(place.longitude).toFixed(4)}`;
  copy.append(title, detail); button.append(icon, copy); button.onclick = () => choose(place); parent.append(button);
}
function renderPlaces() { $('places').replaceChildren(); [...favorites.slice().reverse(), ...presets].forEach((place, index) => placeButton(place, $('places'), index)); }
async function refreshDevices() {
  if (deviceBusy) return; deviceBusy = true; $('refresh').disabled = true;
  const previous = $('device').value;
  try {
    devices = (await api('devices')).devices;
    $('device').replaceChildren();
    if (!devices.length) $('device').add(new Option('No iPhone found', ''));
    devices.forEach(device => $('device').add(new Option(device.name, device.udid)));
    if (devices.some(device => device.udid === previous)) $('device').value = previous;
    else if (status.device && devices.some(device => device.udid === status.device.udid)) $('device').value = status.device.udid;
    deviceDetail(); renderStatus();
  } catch (error) { $('device-detail').textContent = error.message; toast('Could not read connected devices. Unlock your iPhone and try Refresh.'); }
  finally {deviceBusy = false; $('refresh').disabled = false;}
}
function deviceDetail() { const device = devices.find(item => item.udid === $('device').value); $('device-detail').textContent = device ? `iOS ${device.ios} · ${device.connection === 'USB' ? 'USB connected' : 'Paired Wi-Fi connection'}` : 'Connect, unlock and trust this Mac, then refresh.'; }
const titles = {idle: 'Ready when you are', preparing: 'Preparing your iPhone', connecting: 'Connecting…', reconnecting: 'Reconnecting…', active: 'Location is holding', restoring: 'Restoring real location…', error: 'Connection needs attention'};
function renderStatus() {
  const phase = status.phase || 'idle'; $('status-title').textContent = titles[phase] || phase;
  $('status-message').textContent = status.message || '';
  $('status-badge').className = 'badge ' + phase;
  $('status-badge').textContent = ({active: 'Holding', idle: 'Idle', preparing: 'Preparing', connecting: 'Connecting', reconnecting: 'Reconnecting', restoring: 'Restoring', error: 'Check connection'})[phase] || phase;
  const busy = ['preparing', 'restoring'].includes(phase);
  $('apply').disabled = !$('device').value || busy;
  $('restore').disabled = !$('device').value || busy;
  $('active-location').hidden = !status.applied;
  if (status.applied) {
    const age = status.last_ack ? Math.max(0, Math.floor(Date.now()/1000 - status.last_ack)) : null;
    $('active-location').textContent = `${status.applied.name}\n${status.applied.latitude.toFixed(5)}, ${status.applied.longitude.toFixed(5)}` + (age !== null ? ` · acknowledged ${age}s ago` : '');
  }
  $('connection-log').textContent = (status.events || []).join('\n') || 'No session started.';
}
let initialized = false;
async function poll() {
  try {
    const response = await fetch('/api/status', {headers: {'X-Session-Token': token}}); if (!response.ok) throw Error('Server unavailable');
    status = await response.json(); presets = status.presets; favorites = status.favorites;
    const places = JSON.stringify([presets, favorites]); if (places !== lastPlaces) {lastPlaces = places; renderPlaces();}
    if (!initialized) {initialized = true; if (status.requested) choose(status.requested); await refreshDevices();}
    renderStatus();
  } catch (error) {
    $('status-title').textContent = 'App connection lost'; $('status-message').textContent = 'Reopen Start.command. The phone’s location has not been verified.';
    $('status-badge').className = 'badge error'; $('status-badge').textContent = 'Offline'; $('apply').disabled = $('restore').disabled = true;
  } finally {setTimeout(poll, 2000);}
}
$('refresh').onclick = refreshDevices;
$('device').onchange = () => {deviceDetail(); renderStatus();};
$('apply').onclick = async () => {
  try {const location = readLocation(); choose(location, false); $('apply').disabled = true; await api('start', {...location, udid: $('device').value}); status.phase = 'preparing'; status.message = 'Applying your selected location…'; renderStatus();}
  catch(error) {toast(error.message); renderStatus();}
};
$('restore').onclick = async () => { try {$('restore').disabled = true; await api('restore', {udid: $('device').value}); status.phase = 'restoring'; renderStatus();} catch(error) {toast(error.message); renderStatus();} };
$('save').onclick = async () => {try {favorites = (await api('favorite', readLocation())).favorites; renderPlaces(); toast('Place saved.');} catch(error) {toast(error.message);} };
['latitude', 'longitude', 'place-name'].forEach(id => $(id).addEventListener('change', () => {try {choose(readLocation());} catch(error) {toast(error.message);} }));
$('search-form').onsubmit = async event => {
  event.preventDefault(); $('search-button').disabled = true; $('search-note').textContent = 'Searching…'; $('search-results').replaceChildren();
  try {const results = (await api('search', {query: $('search').value.trim()})).results; results.forEach((place, index) => placeButton(place, $('search-results'), index)); $('search-note').textContent = results.length ? 'Select a result to preview it on the map.' : 'No results. Try another name or use coordinates.';}
  catch(error) {$('search-note').textContent = 'Search unavailable. Saved places, map pins and coordinates still work.'; toast('Could not search right now. Try again or use a saved place.');}
  finally {$('search-button').disabled = false;}
};
function project(latitude, longitude) {const size = 256 * 2 ** zoom, lat = Math.max(-85.0511, Math.min(85.0511, latitude)) * Math.PI / 180; return {x: (longitude + 180) / 360 * size, y: (1 - Math.log(Math.tan(lat) + 1 / Math.cos(lat)) / Math.PI) / 2 * size};}
function unproject(x, y) {const size = 256 * 2 ** zoom; return {latitude: Math.atan(Math.sinh(Math.PI * (1 - 2 * Math.max(0, Math.min(size,y)) / size))) * 180 / Math.PI, longitude: ((x / size * 360) % 360 + 360) % 360 - 180};}
function drawMap() {
  const point = project(center.latitude, center.longitude), width = map.clientWidth, height = map.clientHeight;
  const left = point.x - width/2, top = point.y - height/2, count = 2 ** zoom;
  if ($('online-map').checked) {
    const tiles = [], existing = new Map([...$('tiles').children].map(image => [image.dataset.key, image]));
    for (let y = Math.floor(top/256); y <= Math.floor((top+height)/256); y++) for (let x = Math.floor(left/256); x <= Math.floor((left+width)/256); x++) {
      if (y < 0 || y >= count) continue;
      const key = `${zoom}/${x}/${y}`;
      let image = existing.get(key);
      if (!image) {
        image = document.createElement('img'); image.alt = ''; image.draggable = false; image.dataset.key = key;
        image.src = `https://tile.openstreetmap.org/${zoom}/${((x%count)+count)%count}/${y}.png`;
        image.onerror = () => $('map-error').hidden = false;
        image.onload = () => $('map-error').hidden = true;
      }
      image.style.left = (x*256-left) + 'px'; image.style.top = (y*256-top) + 'px';
      tiles.push(image);
    }
    $('tiles').replaceChildren(...tiles);
  } else {
    $('tiles').replaceChildren();
    $('map-error').hidden = true;
  }
  const pin = project(selected.latitude, selected.longitude), size = 256 * count;
  let delta = pin.x - point.x; if (delta > size/2) delta -= size; if (delta < -size/2) delta += size;
  $('pin').style.left = (width/2 + delta) + 'px'; $('pin').style.top = (height/2 + pin.y-point.y) + 'px';
}
function changeZoom(amount) {zoom = Math.max(2, Math.min(19, zoom + amount)); drawMap();}
$('zoom-in').onclick = () => changeZoom(1); $('zoom-out').onclick = () => changeZoom(-1);
$('recenter').onclick = () => {center = {...selected}; drawMap();};
map.addEventListener('wheel', event => {event.preventDefault(); changeZoom(event.deltaY < 0 ? 1 : -1);}, {passive:false});
let drag;
map.addEventListener('pointerdown', event => {if (event.target.closest('button,a')) return; drag = {x:event.clientX,y:event.clientY,center:project(center.latitude,center.longitude)}; map.setPointerCapture(event.pointerId);});
map.addEventListener('pointermove', event => {if (!drag) return; const dx = event.clientX-drag.x,dy=event.clientY-drag.y; if (Math.abs(dx)+Math.abs(dy)>4) {drag.moved = true; center=unproject(drag.center.x-dx,drag.center.y-dy); drawMap();}});
map.addEventListener('pointerup', event => {if (!drag) return; if (!drag.moved) {const rect=map.getBoundingClientRect(),point=project(center.latitude,center.longitude); choose({name:'Custom location',...unproject(point.x+event.clientX-rect.left-map.clientWidth/2,point.y+event.clientY-rect.top-map.clientHeight/2)},false);} drag=null;});
map.addEventListener('pointercancel', () => drag=null);
map.addEventListener('keydown', event => {if(event.key==='+' || event.key==='=') changeZoom(1); if(event.key==='-') changeZoom(-1);});
new ResizeObserver(drawMap).observe(map);
$('online-map').onchange = drawMap;
drawMap(); poll();
