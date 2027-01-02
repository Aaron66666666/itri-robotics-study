// The foreman's page: shows /state about once a second and sends what is pressed. Texts from outside only ever become text, never HTML.
'use strict';

const $ = id => document.getElementById(id);
const CHIP = {waiting: '等待', running: '進行中', ask: '等人確認', done: '完成', failed: '沒有做成', cancelled: '取消'};
const SVG = 'http://www.w3.org/2000/svg';
let site = null, state = null, thing, seen = '', alarm = '', sound = null;

function el(tag, more = {}, ...children) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(more)) k === 'onclick' ? e.addEventListener('click', v) : v === true ? e.setAttribute(k, '') : v !== false && e.setAttribute(k, v);
  e.append(...children.filter(c => c !== null && c !== ''));
  return e;
}

function icon(name) {
  const s = document.createElementNS(SVG, 'svg'), u = document.createElementNS(SVG, 'use');
  u.setAttribute('href', '#i-' + name);
  s.append(u);
  return s;
}

const both = (zh, en) => el('span', {}, zh + ' ', el('small', {lang: 'en'}, en || ''));

// ---------- asking the foreman ----------
// A browser opens six connections to one page. 停 ends all other questions, so that one is free
let others = new AbortController();

async function ask(path, body, seconds = 5) {
  const r = await fetch(path, {
    signal: AbortSignal.any([AbortSignal.timeout(seconds * 1000), others.signal]),
    ...(body ? {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({by: $('name').value.trim(), via: 'page', ...body})} : {})
  });
  const d = await r.json();
  if (!r.ok) throw Object.assign(new Error(d.error), {told: true});
  return d;
}

// false: nobody knows whether it has arrived. AbortError: somebody has pressed 停 meanwhile, and that is what the page shows
async function send(path, body, done, seconds = 5) {
  try {
    const d = await ask(path, body, seconds);
    toast(typeof done === 'function' ? done(d) : done);
    look();
  } catch (e) {
    if (e.name === 'AbortError') return false;
    toast(e.told ? e.message : e.name === 'TimeoutError' ? '工頭還沒有回答。請先看上面現在在做什麼，再決定要不要再按。' : '沒有送到，工頭沒有回應。請再按一次。', true);
    return Boolean(e.told);
  }
  return true;
}

// Every order gets a number of its own. When no answer came, the same order pressed again gets the same number: it is not written twice
const unsure = {};
async function give(body) {
  const same = JSON.stringify(body);
  unsure[same] = unsure[same] || `page ${Date.now()} ${Math.random()}`;
  if (await send('/orders', {...body, ref: unsure[same]}, o => `收到第 ${o.id} 張：${o.text}`)) delete unsure[same];
}

let hide;
function toast(text, bad = false, ms = bad ? 8000 : 4000) {
  $('toast').textContent = text;
  $('toast').className = bad ? 'show bad' : 'show';
  clearTimeout(hide);
  hide = setTimeout(() => $('toast').className = '', ms);
}

const act = (kind, text, en, what) => el('button', {type: 'button', onclick: what}, icon(kind), both(text, en));
let pressed = false;
const press = (what, done) => async () => {           // first the last step has to end, and the arm needs about 10 s to go back
  if (pressed) return;
  pressed = true;
  toast('請稍等…', false, 60000);
  await send('/do', {do: what}, done, 60);
  pressed = false;
};
const change = (id, what, done) => () => send('/orders/' + id, {do: what}, done);

// ---------- what a person has to do ----------
const NEED = {
  arm: () => [act('open', '放開', 'Open gripper', press('let_go', '夾爪打開了')), act('yes', '看過了', 'Checked', press('looked_at', '手臂回到等待的位置了'))],
  lost: () => [act('charge', '放回充電站了', 'Back at the charger', press('at_charger', '位置對了'))],
  order: n => [act('go', '繼續', 'Go on', press('go_on', '繼續做')), act('yes', '算完成', 'Count as done', change(n.id, 'finished', `第 ${n.id} 張算完成。其他的要做請按「繼續」`)),
    act('no', '取消這張', 'Cancel it', change(n.id, 'cancel', `第 ${n.id} 張取消了。其他的要做請按「繼續」`))],
  paused: () => [act('go', '繼續', 'Go on', press('go_on', '繼續做'))]
};

function showNeeds(needs) {
  const now = JSON.stringify(needs);
  if (now === alarm) return;
  const grown = needs.length > (alarm ? JSON.parse(alarm).length : 0);
  alarm = now;
  $('needs').replaceChildren(...needs.map(n => el('div', {class: 'need'}, el('p', {}, '⚠ ' + n.text), el('div', {}, ...NEED[n.kind](n)))));
  document.title = needs.length ? '⚠ 需要人 - 工頭' : '工頭';
  if (grown) {
    beep();
    if (window.Notification && Notification.permission === 'granted') new Notification('工頭：需要人', {body: needs[0].text, tag: 'foreman'});
  }
}

function beep() {
  if (!sound) return;
  for (const [i, pitch] of [880, 660, 880].entries()) {
    const o = sound.createOscillator(), g = sound.createGain(), t = sound.currentTime + i * 0.25;
    o.frequency.value = pitch;
    g.gain.setValueAtTime(0.25, t);
    g.gain.exponentialRampToValueAtTime(0.001, t + 0.22);
    o.connect(g).connect(sound.destination);
    o.start(t);
    o.stop(t + 0.24);
  }
}

// ---------- the orders ----------
const at = text => text ? text.slice(11, 16) : '';
const picture = o => o.what === 'go' ? 'vehicle' : o.what === 'return' ? 'return' : o.thing;

function order(o, redone) {
  const waiting = o.state === 'waiting', ref = 'again-' + o.id, from = [o.by, at(o.ordered)].filter(Boolean).join(' ');
  return el('li', {}, el('span', {class: 'number'}, '#' + o.id), icon(picture(o)), el('span', {class: 'what'}, o.text),
    el('span', {class: 'chip ' + o.state}, CHIP[o.state]), o.urgent && o.what !== 'return' ? el('span', {class: 'chip urgent'}, '急件') : null,
    el('small', {}, o.ended ? `${from} → ${at(o.ended)}` : from),
    waiting ? el('span', {class: 'acts'}, act('up', '先做', 'First', change(o.id, 'first', `第 ${o.id} 張排到最前面了`)),
      act('no', '取消', 'Cancel', change(o.id, 'cancel', `第 ${o.id} 張取消了`))) : null,
    ['failed', 'cancelled'].includes(o.state) && o.what !== 'return' && !redone.has(ref) ? el('span', {class: 'acts'}, act('return', '再做一次', 'Again',
      () => send('/orders', {thing: o.thing, place: o.place, urgent: o.urgent, ref}, d => `第 ${d.id} 張：${o.text}`))) : null,         // the same ref twice is one order
    o.why && o.state !== 'waiting' ? el('span', {class: 'why'}, o.why) : null);
}

function showOrders(s) {
  const by = Object.fromEntries(s.orders.map(o => [o.id, o])), redone = new Set(s.orders.map(o => o.ref));
  const open = [...s.orders.filter(o => o.state === 'running' || o.state === 'ask'), ...s.waiting.map(i => by[i])];
  const closed = s.orders.filter(o => o.ended).sort((a, b) => a.ended < b.ended ? 1 : a.ended > b.ended ? -1 : b.id - a.id).slice(0, 12);
  $('open').replaceChildren(...open.length ? open.map(o => order(o, redone)) : [el('li', {class: 'none'}, '現在沒有單子要做')]);
  $('closed').replaceChildren(...closed.length ? closed.map(o => order(o, redone)) : [el('li', {class: 'none'}, '還沒有')]);
}

// ---------- the map, drawn in centimetres ----------
const svg = (tag, more = {}, text = '') => {
  const e = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(more)) e.setAttribute(k, v);
  e.textContent = text;
  return e;
};

function drawMap() {
  const m = site.map;
  if (!m) return $('where').hidden = true;
  const [x, y, w, h] = [m.x, -m.y - m.height, m.width, m.height].map(v => 100 * v);
  $('map').setAttribute('viewBox', `${x} ${y} ${w} ${h}`);
  $('map').append(svg('image', {href: m.url, x, y, width: w, height: h}));
  for (const p of site.places) {
    $('map').append(svg('circle', {id: 'spot-' + p.id, class: 'spot', cx: 100 * p.x, cy: -100 * p.y, r: 16}), svg('text', {x: 100 * p.x, y: -100 * p.y + 52}, p.name));
  }
  $('map').append(svg('path', {id: 'car', class: 'car', d: 'M-25-21H10L27 0 10 21H-25Z'}));
}

function showMap(v) {
  if (!site.map || v.x === null) return;
  $('car').setAttribute('transform', `translate(${100 * v.x} ${-100 * v.y}) rotate(${-v.yaw * 180 / Math.PI})`);
  for (const p of site.places) $('spot-' + p.id).setAttribute('class', p.id === v.moving_to ? 'spot goal' : 'spot');
}

// ---------- everything about once a second ----------
function show(s) {
  state = s;
  showNeeds(s.needs);
  $('doing').textContent = s.doing;
  $('now-icon').setAttribute('href', '#i-' + (s.paused || s.broken ? 'hand' : s.arm === 'moving' ? 'arm' : s.vehicle.moving_to ? 'vehicle' : s.running ? 'person' : 'wait'));
  $('tray').textContent = s.tray === null ? '車上的重量感測器或導航沒有回應' : s.tray ? `車上有${s.tray}` : '車上沒有東西';
  showMap(s.vehicle);
  const now = `${s.version} ${s.log.length && s.log[s.log.length - 1]}`;
  if (now === seen) return;
  seen = now;
  showOrders(s);
  $('log').replaceChildren(...s.log.slice(-40).reverse().map(([t, text]) => el('li', {}, el('time', {}, t), text)));
}

let asking = false;
async function look() {
  if (asking) return;
  asking = true;
  try {
    if (!site) { site = await ask('/site'); prepare(); }
    show(await ask('/state'));
    $('link').textContent = '連線中 ●';
    $('link').className = '';
  } catch (e) {
    if (e.name !== 'AbortError') {
      $('link').textContent = '連不上工頭';
      $('doing').textContent = '連不上工頭。下面是最後一次看到的樣子';
      $('link').className = 'lost';
    }
  }
  asking = false;
}

function choose(id) {
  thing = id;
  for (const b of $('things').children) b.setAttribute('aria-pressed', b.dataset.id === String(id));
  for (const b of $('places').children) b.hidden = b.dataset.id === 'arm' && id !== null && id !== undefined;
}

function prepare() {
  $('site').textContent = site.name;
  const zh = Object.fromEntries([...site.things, ...site.places].map(t => [t.id, t.name]));
  const kinds = [...site.things.map(t => [t.id, t.name, t.id, t.id]), [null, '只開車', 'Drive only', 'vehicle']];
  $('things').replaceChildren(...kinds.map(([id, name, en, pic]) => el('button', {type: 'button', 'data-id': String(id), 'aria-pressed': 'false', onclick: () => choose(id)}, icon(pic), both(name, en))));
  $('places').replaceChildren(...site.places.map(p => el('button', {type: 'button', 'data-id': p.id, onclick: () => {
    if (thing === undefined) return toast('先選要送什麼', true);
    const body = {thing: thing || undefined, place: p.id, urgent: $('urgent').checked};
    choose(undefined);                       // pressed twice by mistake is still one order
    $('urgent').checked = false;
    give(body);
  }}, both(p.name, p.en))));
  $('stock').hidden = !site.rules.refill.length;
  $('refill').replaceChildren(...site.rules.refill.map(r => el('button', {type: 'button', onclick: () =>
    send('/stock', {thing: r.thing, place: r.place, left: 0}, d => d.order ? `第 ${d.order} 張會補上` : '剛才沒有補成，過幾分鐘再試')}, icon('empty'), both(`${zh[r.place]}的${zh[r.thing]}`, ''))));
  drawMap();
}

$('stop').addEventListener('click', async () => {
  others.abort();
  others = new AbortController();
  try {
    await ask('/do', {do: 'stop'}, 2);
    toast('全部停下了');
  } catch (e) {
    toast('喊停沒有送到！請按機器上的緊急停止鈕', true);
  }
  look();
});

$('say').addEventListener('submit', async event => {
  event.preventDefault();
  const text = $('text').value.trim(), button = event.target.querySelector('button');
  if (!text) return;
  $('answer').textContent = '想一下…';
  button.disabled = true;
  try {
    $('answer').textContent = (await ask('/say', {text}, 90)).answer;
    $('text').value = '';
  } catch (e) {
    $('answer').textContent = e.told ? e.message : e.name === 'AbortError' ? '有人按了停，這句話不知道有沒有做。請看單子。' : '沒有回答。請先看單子有沒有多出來，再決定要不要再說一次。';
  }
  button.disabled = false;
  look();
});

try { $('name').value = localStorage.getItem('name') || ''; } catch (e) { /* private window */ }
$('name').addEventListener('change', () => { try { localStorage.setItem('name', $('name').value.trim()); } catch (e) { /* the same */ } });
$('bell').addEventListener('click', async () => {
  const yes = window.Notification && await Notification.requestPermission() === 'granted';
  toast(yes ? '需要人的時候會跳出通知' : '瀏覽器不允許通知，會用聲音和紅色提醒');
});
document.addEventListener('click', () => { sound = sound || new AudioContext(); sound.resume(); }, {capture: true});

look();
setInterval(look, 800);
