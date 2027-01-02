// Presses the buttons of the page like a person and writes what happened into <pre id="result">. Only test_page.py puts it into the page.
'use strict';
const wait = ms => new Promise(r => setTimeout(r, ms));
const until = async (what, say) => { for (let i = 0; i < 100; i++) { if (what()) return; await wait(50); } throw new Error('waited in vain: ' + say); };
const byText = (where, text) => [...document.querySelectorAll(where + ' button')].find(b => b.textContent.includes(text));
const orders = async () => (await (await fetch('/orders')).json()).map(o => [o.thing, o.place, o.urgent, o.by, o.state]);
const rows = where => [...document.querySelectorAll(where + ' li')].map(li => li.textContent);
const results = {};

const tests = {
  async two_presses_are_one_order() {
    await until(() => byText('#things', '杯子') && byText('#places', '貨架'), 'the buttons');
    byText('#things', '杯子').click();
    const pressed = byText('#things', '杯子').getAttribute('aria-pressed'), arm = byText('#places', '手臂').hidden;
    byText('#places', '貨架').click();
    byText('#places', '貨架').click();                     // pressed twice by mistake
    await until(() => rows('#open').some(t => t.includes('杯子 → 貨架')), 'the order in the list');
    return {orders: await orders(), pressed, arm};
  },
  async urgent_and_only_a_drive() {
    document.getElementById('name').value = '林';
    document.getElementById('urgent').click();
    byText('#things', '瓶子').click();
    byText('#places', '門口').click();
    await until(() => rows('#open').some(t => t.includes('瓶子 → 門口')), 'the urgent one');
    byText('#things', '只開車').click();
    const arm = byText('#places', '手臂').hidden;
    byText('#places', '手臂').click();
    await until(() => rows('#open').some(t => t.includes('車子 → 手臂')), 'the drive');
    return {orders: await orders(), arm, first: rows('#open')[0], ticked: document.getElementById('urgent').checked};
  },
  async first_and_cancel() {
    byText('#open li:nth-child(3)', '先做').click();
    await until(() => rows('#open')[0].includes('車子 → 手臂'), 'put first');
    byText('#open li:nth-child(1)', '取消').click();
    await until(() => !rows('#open').some(t => t.includes('車子 → 手臂')), 'cancelled');
    const closed = rows('#closed')[0];
    byText('#closed', '再做一次').click();                 // the wrong one was cancelled
    await until(() => rows('#open').some(t => t.includes('車子 → 手臂')), 'back again');
    return {orders: await orders(), closed};
  },
  async stop_and_go_on() {
    const link = document.getElementById('link');
    let lost = false;
    new MutationObserver(() => { lost = lost || link.className === 'lost'; }).observe(link, {attributes: true});
    look();                                                // the page asks how things stand at this very moment
    document.getElementById('stop').click();
    await until(() => byText('#needs', '繼續'), 'somebody is needed');
    const title = document.title, needs = document.getElementById('needs').textContent, doing = document.getElementById('doing').textContent;
    byText('#needs', '繼續').click();
    await until(() => !document.getElementById('needs').textContent, 'goes on');
    return {title, needs, doing, after: document.title, lost};
  },
  async a_failed_one_again() {
    await fetch('/test/fail');
    await until(() => byText('#closed', '再做一次'), 'the button');
    byText('#closed', '再做一次').click();
    byText('#closed', '再做一次').click();                 // pressed twice by mistake
    await until(() => rows('#open').some(t => t.includes('瓶子 → 包裝區')), 'the new order');
    await until(() => !byText('#closed', '再做一次'), 'no button any more');
    return {orders: await orders()};
  },
  async a_sentence() {
    document.getElementById('text').value = '杯子送門口';
    document.querySelector('#say button').click();
    await until(() => document.getElementById('answer').textContent.includes('聽到'), 'the answer');
    return {answer: document.getElementById('answer').textContent, left: document.getElementById('text').value};
  },
  async a_name_is_only_text() {
    await fetch('/orders', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({thing: 'cup', place: 'door', by: '<img src=x onerror=alert(1)>'})});
    await until(() => rows('#open').some(t => t.includes('<img')), 'the order');
    return {pictures: document.querySelectorAll('#open img, #log img').length};
  },
  async the_map_shows_the_vehicle() {
    return {car: document.getElementById('car').getAttribute('transform'), image: document.querySelector('#map image').getAttribute('href')};
  },
  async an_answer_that_gets_lost() {
    const real = window.fetch, before = (await orders()).length, said = () => document.getElementById('toast').textContent;
    const cup = async () => { byText('#things', '杯子').click(); byText('#places', '包裝區').click(); await wait(300); };
    window.fetch = async (path, more) => {
      const r = await real(path, more);
      if (path !== '/orders' || !more || !more.body) return r;
      window.fetch = real;
      throw new DOMException('too late', 'TimeoutError');             // the order was written, but nobody knows
    };
    await cup();
    const toast = said();
    await cup();
    const again = (await orders()).length - before;
    await cup();                                           // and one more on purpose
    return {toast, again, then: (await orders()).length - before, last: said()};
  },
  async buttons_may_take_their_time() {
    const real = window.fetch, timeout = AbortSignal.timeout, seconds = {};
    let last;
    AbortSignal.timeout = ms => { last = ms / 1000; return timeout.call(AbortSignal, ms); };
    window.fetch = (path, more) => { if (path === '/do') seconds[JSON.parse(more.body).do] = last; return real(path, more); };
    document.getElementById('stop').click();
    await until(() => byText('#needs', '繼續'), 'somebody is needed');
    byText('#needs', '繼續').click();
    const toast = document.getElementById('toast').textContent;
    await until(() => !document.getElementById('needs').textContent, 'goes on');
    window.fetch = real;
    AbortSignal.timeout = timeout;
    return {seconds, toast};
  },
  async the_stop_is_not_kept_waiting() {
    await fetch('/test/slow');
    document.getElementById('stop').click();
    await until(() => byText('#needs', '繼續'), 'somebody is needed');
    const button = byText('#needs', '繼續');
    for (let i = 0; i < 8; i++) button.click();
    for (let i = 0; i < 8; i++) ask('/test/hang' + i, {}).catch(() => 0);          // others that nobody answers for a while
    document.getElementById('stop').click();
    let times = [];
    for (let i = 0; i < 40 && times.filter(t => t[0] === 'stop').length < 2; i++) { await wait(200); times = await (await fetch('/test/times')).json(); }
    return times;
  },
  async nobody_answers() {
    await fetch('/test/end');
    await until(() => document.getElementById('link').textContent.includes('連不上'), 'the page notices');
    document.getElementById('stop').click();
    await until(() => document.getElementById('toast').textContent.includes('沒有送到'), 'the stop did not arrive');
    return {link: document.getElementById('link').textContent, doing: document.getElementById('doing').textContent, toast: document.getElementById('toast').textContent};
  }
};

(async () => {
  for (const [name, test] of Object.entries(tests)) {
    try { results[name] = await test(); } catch (e) { results[name] = {error: String(e)}; }
  }
  for (let i = 1; i < 10000; i++) { clearInterval(i); clearTimeout(i); }          // nothing more to ask: the browser can end
  const pre = document.createElement('pre');
  pre.id = 'result';
  pre.textContent = JSON.stringify(results);
  document.body.append(pre);
})();
