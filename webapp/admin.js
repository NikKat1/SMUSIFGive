/* Админ-панель SmusifGive. Грузится только админам из index.html; все действия проверяются на сервере. */
(() => {
  'use strict';
  if (window.AdminPanel) return;

  const $ = s => document.querySelector(s);
  const E = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const host = () => document.querySelector('#app');
  const bz = t => { try { tg.HapticFeedback.notificationOccurred(t); } catch (e) {} };
  const who = u => (u.username ? '@' + u.username : (u.name || u.id));

  /* ---------- стили ---------- */
  const st = document.createElement('style');
  st.textContent = `
  [hidden]{display:none!important}
  .adm{flex:1;min-height:0;overflow-y:auto;overflow-x:hidden;display:flex;flex-direction:column;gap:10px;padding-bottom:8px;
    -webkit-overflow-scrolling:touch;overscroll-behavior:contain;animation:in .25s ease}
  .adm>*{flex-shrink:0}
  .ah{display:flex;align-items:center;gap:10px;padding:2px 2px 6px}
  .ah h2{font-size:22px;font-weight:800;flex:1;min-width:0;overflow-wrap:anywhere}
  .ab{flex:0 0 38px;width:38px;height:38px;border-radius:12px;background:var(--card);border:1px solid var(--line);font-size:22px;line-height:1}
  .tiles{display:grid;grid-template-columns:1fr 1fr;gap:10px}
  .tile{background:var(--card);border:1px solid var(--line);border-radius:18px;padding:16px 12px;text-align:left;font-weight:700;font-size:15px}
  .tile:active{transform:scale(.98);border-color:var(--ac)}
  .tile i{display:block;font-style:normal;font-size:26px;margin-bottom:6px}
  .box{background:var(--card);border:1px solid var(--line);border-radius:18px;padding:10px 14px}
  .gt{font-size:18px;font-weight:800;overflow-wrap:anywhere;padding:2px 0 6px}
  .kv{display:flex;justify-content:space-between;align-items:center;gap:12px;padding:7px 0;border-bottom:1px solid var(--line);font-size:14px}
  .kv:last-child{border-bottom:0}.kv span{color:var(--mut);min-width:0;overflow-wrap:anywhere}
  .kv b{text-align:right;overflow-wrap:anywhere;min-width:0}.kv small{color:var(--mut);font-size:11px}
  .sub2{font-weight:700;margin-bottom:4px}.mut{color:var(--mut);font-size:13px;overflow-wrap:anywhere}
  .win1{padding:4px 0;overflow-wrap:anywhere;font-size:14.5px}
  .grid2{display:grid;grid-template-columns:1fr 1fr;gap:8px}
  .abtn{width:100%;min-height:48px;padding:11px 12px;border-radius:15px;font-size:15px;font-weight:700;color:#fff;
    background:linear-gradient(135deg,var(--ac),var(--ac2));transition:transform .12s,opacity .12s}
  .abtn:active{transform:scale(.98)}.abtn:disabled{opacity:.5}
  .abtn.sec{background:var(--card);border:1px solid var(--line);color:var(--tx)}
  .abtn.red{background:rgba(255,107,122,.12);border:1px solid rgba(255,107,122,.45);color:var(--err)}
  .fld{display:flex;flex-direction:column;gap:5px}
  .fld label{font-size:12.5px;color:var(--mut);padding-left:2px}
  .in{width:100%;padding:12px;border-radius:14px;border:1px solid var(--line);background:var(--card2);color:var(--tx);
    font:inherit;font-size:16px;outline:none;-webkit-appearance:none;appearance:none;min-width:0}
  .in:focus{border-color:var(--ac)}textarea.in{resize:vertical;min-height:90px}
  .row2{display:grid;grid-template-columns:1fr 1fr;gap:8px}
  .prev{width:100%;max-height:180px;object-fit:cover;border-radius:14px;border:1px solid var(--line)}
  .x{flex:0 0 auto;width:34px;height:34px;border-radius:10px;background:rgba(255,107,122,.12);color:var(--err);font-size:15px}
  .un{flex:0 0 auto;padding:7px 11px;border-radius:10px;background:rgba(76,217,138,.12);color:var(--ok);font-size:13px;font-weight:700}
  .ov{position:fixed;inset:0;z-index:60;background:rgba(0,0,0,.6);display:flex;align-items:flex-end;justify-content:center;animation:in .2s ease}
  .sh{width:100%;max-width:520px;max-height:88vh;overflow-y:auto;background:var(--card);border:1px solid var(--line);
    border-radius:22px 22px 0 0;padding:16px 14px calc(var(--bot) + 16px);display:flex;flex-direction:column;gap:10px}
  .sh h3{font-size:18px;font-weight:800;overflow-wrap:anywhere}.sh p{color:var(--mut);font-size:14px;overflow-wrap:anywhere}
  .toast{position:fixed;left:50%;bottom:calc(var(--bot) + 84px);transform:translate(-50%,12px);z-index:80;max-width:92%;
    padding:11px 16px;border-radius:14px;background:#1d1d2b;border:1px solid var(--line);font-size:14px;text-align:center;
    opacity:0;pointer-events:none;transition:opacity .2s,transform .2s;overflow-wrap:anywhere}
  .toast.on{opacity:1;transform:translate(-50%,0)}.toast.err{border-color:rgba(255,107,122,.55);color:var(--err)}
  .toast.ok{border-color:rgba(76,217,138,.5)}`;
  document.head.appendChild(st);

  /* ---------- API / уведомления ---------- */
  let tt;
  function toast(t, k) {
    let el = $('#atoast');
    if (!el) { el = document.createElement('div'); el.id = 'atoast'; document.body.appendChild(el); }
    el.className = 'toast ' + (k || '') + ' on'; el.textContent = t;
    clearTimeout(tt); tt = setTimeout(() => el.classList.remove('on'), 3400);
  }
  async function A(path, body) {
    try {
      const r = await fetch('/api/admin/' + path, {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({initData: tg ? tg.initData : '', ...body})});
      if (r.status === 403) { toast('Нет доступа', 'err'); return null; }
      if (r.status === 401) { toast('Сессия устарела — откройте мини-приложение заново', 'err'); return null; }
      if (!r.ok) throw new Error(r.status);
      const j = await r.json();
      if (j.error) { bz('error'); toast(j.error, 'err'); return null; }
      return j;
    } catch (e) { toast('Ошибка сети, попробуйте снова', 'err'); return null; }
  }

  /* ---------- модальные окна ---------- */
  function modal(inner, setup) {
    return new Promise(res => {
      const o = document.createElement('div'); o.className = 'ov';
      o.innerHTML = `<div class="sh">${inner}</div>`; document.body.appendChild(o);
      const close = v => { o.remove(); res(v); };
      o.addEventListener('click', e => { if (e.target === o) close(null); });
      setup(o, close);
    });
  }
  const ask = (text, ok, danger) => modal(
    `<h3>${E(text)}</h3><div class="grid2"><button class="abtn sec" data-n>Отмена</button><button class="abtn ${danger ? 'red' : ''}" data-y>${E(ok || 'Да')}</button></div>`,
    (o, close) => { o.querySelector('[data-n]').onclick = () => close(false); o.querySelector('[data-y]').onclick = () => close(true); });
  const form = (title, fields, ok, hint) => modal(
    `<h3>${E(title)}</h3>${hint ? `<p>${E(hint)}</p>` : ''}` + fields.map(f => `<div class="fld"><label>${E(f.label)}</label>
      <input class="in" data-k="${f.k}" value="${E(f.value || '')}" placeholder="${E(f.ph || '')}" ${f.max ? `maxlength="${f.max}"` : ''}></div>`).join('') +
    `<div class="grid2"><button class="abtn sec" data-n>Отмена</button><button class="abtn" data-y>${E(ok || 'Готово')}</button></div>`,
    (o, close) => {
      o.querySelector('[data-n]').onclick = () => close(null);
      o.querySelector('[data-y]').onclick = () => { const v = {}; o.querySelectorAll('[data-k]').forEach(i => v[i.dataset.k] = i.value.trim()); close(v); };
      const f = o.querySelector('input'); if (f && !f.value) setTimeout(() => f.focus(), 50);
    });
  const choose = (title, hint, opts) => modal(
    `<h3>${E(title)}</h3>${hint ? `<p>${E(hint)}</p>` : ''}` + opts.map(o => `<button class="abtn sec" data-v="${E(o.v)}">${E(o.label)}</button>`).join('') +
    `<button class="abtn sec" data-n>Отмена</button>`,
    (o, close) => {
      o.querySelector('[data-n]').onclick = () => close(null);
      o.querySelectorAll('[data-v]').forEach(b => b.onclick = () => close(b.dataset.v));
    });

  /* ---------- навигация ---------- */
  let stack = [];
  function push(fn) { stack.push(fn); fn(); }
  function back() { if (stack.length > 1) { stack.pop(); stack[stack.length - 1](); } else exit(); }
  function exit() {
    stack = [];
    try { tg.BackButton.offClick(back); tg.BackButton.onClick(showList); } catch (e) {}
    showList();
  }
  function open() {
    try { tg.BackButton.offClick(back); tg.BackButton.offClick(showList); tg.BackButton.onClick(back); tg.BackButton.show(); } catch (e) {}
    stack = []; push(home);
  }
  function view(title, body) {
    host().innerHTML = `<div class="adm"><div class="ah"><button class="ab" id="aback">‹</button><h2>${title}</h2></div>${body}</div>`;
    $('#aback').onclick = back;
  }
  const skel = () => { host().innerHTML = '<div class="sk"></div>'; };

  /* ---------- картинки ---------- */
  function pickImage(input, prev, done) {
    input.onchange = () => {
      const f = input.files && input.files[0];
      if (!f) { done(''); prev.hidden = true; return; }
      const img = new Image(), url = URL.createObjectURL(f);
      img.onload = () => {
        const k = Math.min(1, 1280 / Math.max(img.width, img.height));
        const c = document.createElement('canvas'); c.width = Math.round(img.width * k); c.height = Math.round(img.height * k);
        c.getContext('2d').drawImage(img, 0, 0, c.width, c.height);
        const data = c.toDataURL('image/jpeg', 0.85);
        prev.src = data; prev.hidden = false; done(data); URL.revokeObjectURL(url);
      };
      img.onerror = () => { toast('Не удалось прочитать картинку', 'err'); done(''); };
      img.src = url;
    };
  }

  /* ---------- главная ---------- */
  function home() {
    view('⚙️ Админ-панель', `<div class="tiles">
      <button class="tile" data-go="stats"><i>📊</i>Статистика</button>
      <button class="tile" data-go="glist"><i>🎁</i>Розыгрыши</button>
      <button class="tile" data-go="create"><i>➕</i>Создать</button>
      <button class="tile" data-go="admins"><i>👮</i>Админы</button>
      <button class="tile" data-go="bc"><i>📣</i>Рассылка</button>
      <button class="tile" data-go="bans"><i>🚫</i>Баны</button></div>`);
    document.querySelectorAll('[data-go]').forEach(b => b.onclick = () => push(SCREENS[b.dataset.go]));
  }

  async function stats() {
    skel(); const s = await A('stats', {}); if (!s) return back();
    view('📊 Статистика', `<div class="box">
      <div class="kv"><span>👤 Пользователей</span><b>${s.users} (+${s.new} за 24ч)</b></div>
      <div class="kv"><span>🚫 В бане</span><b>${s.banned}</b></div>
      <div class="kv"><span>🟢 Активных розыгрышей</span><b>${s.active}</b></div>
      <div class="kv"><span>🏁 Завершённых</span><b>${s.finished}</b></div>
      <div class="kv"><span>🎟 Всего участий</span><b>${s.parts}</b></div>
      <div class="kv"><span>👮 Админов</span><b>${s.admins}</b></div></div>`);
  }

  /* ---------- розыгрыши ---------- */
  async function glist() {
    skel(); const r = await A('giveaways', {}); if (!r) return back();
    view('🎁 Розыгрыши', r.items.length ? r.items.map(g => `<button class="item" data-id="${g.id}"><div class="tx">
      <b>${g.status === 'active' ? '🟢' : '🏁'} #${g.id} ${E(g.title)}</b><div class="meta">👥 ${g.n} · до ${E(g.ends_text)}</div></div></button>`).join('')
      : '<div class="empty"><i>🎁</i>Розыгрышей пока нет</div><button class="abtn" id="gnew">➕ Создать</button>');
    document.querySelectorAll('.adm .item').forEach(b => b.onclick = () => { const id = b.dataset.id; push(() => gcard(id)); });
    const n = $('#gnew'); if (n) n.onclick = () => { stack.pop(); push(createForm); };
  }

  async function gcard(id) {
    skel(); const g = await A('giveaway', {id}); if (!g) return back();
    let h = `<div class="box"><div class="gt">${E(g.title)}</div>
      <div class="kv"><span>Статус</span><b>${g.active ? '🟢 активен' : '🏁 завершён'}</b></div>
      <div class="kv"><span>Режим</span><b>${g.mode === 'app' ? '📱 мини-приложение' : '🤖 бот'}</b></div>
      <div class="kv"><span>Условие</span><b>${g.req ? '📢 подписка на ' + E(g.req) : 'без условий'}</b></div>
      <div class="kv"><span>Приз</span><b>${E(g.prize)}</b></div>
      <div class="kv"><span>Победителей</span><b>${g.winners}</b></div>
      <div class="kv"><span>Итоги</span><b>${E(g.ends_text)} МСК</b></div>
      <div class="kv"><span>Участников</span><b>${g.participants}</b></div>
      <div class="kv"><span>Постов</span><b>${g.posts}</b></div></div>`;
    if (!g.active) h += `<div class="box"><div class="sub2">🏆 Победители</div>` + (g.winners_list.length
      ? g.winners_list.map(w => `<div class="win1">${w.place}. ${E(w.name || w.id)}${w.username ? ' (@' + E(w.username) + ')' : ''}</div>`).join('')
      : '<div class="mut">—</div>') + '</div>';
    h += `<div class="grid2">
      <button class="abtn sec" data-a="publish">📤 Опубликовать</button><button class="abtn sec" data-a="postme">📨 Пост мне</button>
      <button class="abtn sec" data-a="csv">👥 Участники CSV</button><button class="abtn sec" data-a="refresh">🔄 Обновить кнопки</button></div>
      <button class="abtn sec" data-a="btn">✏️ Текст и эмодзи кнопки</button>`;
    h += g.active ? '<button class="abtn" data-a="finish">🎲 Завершить сейчас</button>'
      : '<div class="grid2"><button class="abtn" data-a="reroll1">🎯 Переиграть место</button><button class="abtn sec" data-a="reroll">🔁 Реролл всех</button></div>';
    h += '<button class="abtn red" data-a="delete">🗑 Удалить</button>';
    view(`#${g.id}`, h);

    const run = async (action, extra) => {
      const r = await A('act', {id, action, ...extra});
      if (r) { bz('success'); toast(r.msg || 'Готово', 'ok'); }
      return r;
    };
    const acts = {
      publish: async () => {
        const v = await form('📤 Опубликовать', [{k: 'chat', label: '@username или ID канала/чата', ph: '@channel'}], 'Опубликовать',
          'Бот должен быть админом с правом публикации.');
        if (v && v.chat && await run('publish', {chat: v.chat})) gcard(id);
      },
      postme: () => run('postme'),
      csv: () => run('csv'),
      refresh: () => run('refresh'),
      btn: async () => {
        const v = await form('✏️ Кнопка розыгрыша', [
          {k: 'text', label: 'Текст кнопки (до 30 символов, пусто — «Участвовать»)', value: g.btn_text, max: 30},
          {k: 'emoji', label: 'ID премиум-эмодзи (число, можно пусто)', value: g.btn_emoji, ph: '5197562739203024650'}], 'Сохранить');
        if (v) await run('btn', v);
      },
      finish: async () => { if (await ask('Завершить розыгрыш и выбрать победителей?', 'Завершить') && await run('finish')) gcard(id); },
      reroll: async () => { if (await ask('Выбрать всех победителей заново?', 'Реролл', true) && await run('reroll')) gcard(id); },
      reroll1: async () => {
        if (!g.winners_list.length) return toast('Победителей нет', 'err');
        const p = await choose('🎯 Какое место переиграть?', 'Остальные победители останутся, пост в канале обновится.',
          g.winners_list.map(w => ({v: w.place, label: `${w.place}. ${w.name || w.id}${w.username ? ' (@' + w.username + ')' : ''}`})));
        if (p == null) return;
        if (await ask(`Переиграть место ${p}?`, 'Переиграть') && await run('reroll1', {place: Number(p)})) gcard(id);
      },
      delete: async () => { if (await ask(`Удалить розыгрыш #${id}?`, 'Удалить', true) && await run('delete')) back(); },
    };
    document.querySelectorAll('[data-a]').forEach(b => b.onclick = async () => {
      b.disabled = true; try { await acts[b.dataset.a](); } finally { b.disabled = false; }
    });
  }

  /* ---------- создание ---------- */
  function createForm() {
    let photoData = '';
    view('➕ Новый розыгрыш', `
      <div class="fld"><label>Название (до 100 символов)</label><input class="in" id="f_title" maxlength="100"></div>
      <div class="fld"><label>Описание (до 3000, можно пусто)</label><textarea class="in" id="f_desc" rows="4" maxlength="3000"></textarea></div>
      <div class="fld"><label>Приз (до 100 символов)</label><input class="in" id="f_prize" maxlength="100"></div>
      <div class="row2">
        <div class="fld"><label>Победителей (1–50)</label><input class="in" id="f_win" type="number" min="1" max="50" value="1" inputmode="numeric"></div>
        <div class="fld"><label>Итоги (МСК)</label><input class="in" id="f_ends" type="datetime-local"></div></div>
      <div class="fld"><label>Картинка (необязательно)</label><input class="in" id="f_photo" type="file" accept="image/*"><img class="prev" id="f_prev" alt="" hidden></div>
      <div class="fld"><label>Условие участия</label><select class="in" id="f_cond"><option value="none">Без условий</option><option value="sub">Подписка на канал</option></select></div>
      <div class="fld" id="f_chw" hidden><label>Канал (@username, ID или ссылка t.me)</label><input class="in" id="f_ch" placeholder="@channel" autocapitalize="off">
        <button class="abtn sec" id="f_chk">Проверить канал</button><div class="mut" id="f_chr">Бот должен быть админом канала.</div></div>
      <div class="fld"><label>Где проводить</label><select class="in" id="f_mode"><option value="app">📱 Мини-приложение</option><option value="bot">🤖 Бот</option></select></div>
      <button class="abtn" id="f_go">Создать розыгрыш</button>`);
    pickImage($('#f_photo'), $('#f_prev'), d => { photoData = d; });
    $('#f_cond').onchange = () => { $('#f_chw').hidden = $('#f_cond').value !== 'sub'; };
    $('#f_chk').onclick = async () => {
      const v = $('#f_ch').value.trim(); if (!v) return toast('Укажите канал', 'err');
      const b = $('#f_chk'); b.disabled = true;
      const r = await A('channel', {channel: v}); b.disabled = false;
      $('#f_chr').textContent = r ? '✅ ' + r.title : 'Канал не подошёл';
      if (r) bz('success');
    };
    $('#f_go').onclick = async () => {
      const v = id => $('#' + id).value.trim();
      const bad = t => { bz('error'); toast(t, 'err'); };
      if (!v('f_title')) return bad('Введите название');
      if (!v('f_prize')) return bad('Введите приз');
      const w = parseInt(v('f_win'), 10);
      if (!(w >= 1 && w <= 50)) return bad('Победителей должно быть от 1 до 50');
      if (!v('f_ends')) return bad('Укажите время итогов (МСК)');
      const sub = v('f_cond') === 'sub';
      if (sub && !v('f_ch')) return bad('Укажите канал для подписки');
      const go = $('#f_go'); go.disabled = true;
      let photo = '';
      if (photoData) { const p = await A('photo', {image: photoData}); if (!p) { go.disabled = false; return; } photo = p.file_id; }
      const r = await A('create', {title: v('f_title'), desc: v('f_desc'), prize: v('f_prize'), winners: w, ends: v('f_ends'),
        photo, mode: v('f_mode'), channel: sub ? v('f_ch') : ''});
      go.disabled = false; if (!r) return;
      bz('success'); toast('Розыгрыш создан', 'ok'); stack.pop(); push(() => gcard(r.id));
    };
  }

  /* ---------- админы ---------- */
  function drawAdmins(r) {
    view('👮 Админы', `<div class="box"><div class="kv"><span>👑 Владелец</span><b>${r.owner}</b></div>` +
      r.items.map(a => `<div class="kv"><span>👮 ${E(a.username ? '@' + a.username : (a.name || '—'))} <small>${a.id}</small></span>
        <button class="x" data-rm="${a.id}">✖</button></div>`).join('') + `</div><button class="abtn" id="addadm">➕ Добавить админа</button>`);
    document.querySelectorAll('[data-rm]').forEach(b => b.onclick = async () => {
      if (!await ask('Убрать этого админа?', 'Убрать', true)) return;
      const n = await A('admins', {op: 'remove', id: b.dataset.rm}); if (n) { toast('Убран', 'ok'); drawAdmins(n); }
    });
    $('#addadm').onclick = async () => {
      const v = await form('➕ Добавить админа', [{k: 'who', label: 'Числовой ID или @username', ph: '@username'}], 'Добавить',
        'Если указываете @username, человек должен был хотя бы раз запустить бота.');
      if (!v || !v.who) return;
      const n = await A('admins', {op: 'add', who: v.who}); if (n) { bz('success'); toast('Админ добавлен', 'ok'); drawAdmins(n); }
    };
  }
  async function admins() { skel(); const r = await A('admins', {op: 'list'}); if (!r) return back(); drawAdmins(r); }

  /* ---------- рассылка ---------- */
  async function bc() {
    skel(); const s = await A('stats', {}); if (!s) return back();
    let photoData = '';
    view('📣 Рассылка', `<div class="mut">Получат: ${s.active_users} пользователей (без забаненных). Итог придёт в чат с ботом.</div>
      <div class="fld"><label>Текст сообщения</label><textarea class="in" id="b_text" rows="6" maxlength="4000"></textarea></div>
      <div class="fld"><label>Картинка (необязательно)</label><input class="in" id="b_photo" type="file" accept="image/*"><img class="prev" id="b_prev" alt="" hidden></div>
      <button class="abtn" id="b_go">Отправить</button>`);
    pickImage($('#b_photo'), $('#b_prev'), d => { photoData = d; });
    $('#b_go').onclick = async () => {
      const text = $('#b_text').value.trim();
      if (!text && !photoData) { bz('error'); return toast('Введите текст или добавьте картинку', 'err'); }
      if (!await ask(`Отправить это ${s.active_users} пользователям?`, 'Отправить')) return;
      const go = $('#b_go'); go.disabled = true;
      let photo = '';
      if (photoData) { const p = await A('photo', {image: photoData}); if (!p) { go.disabled = false; return; } photo = p.file_id; }
      const r = await A('broadcast', {text, photo}); go.disabled = false;
      if (r) { bz('success'); toast(`Рассылка запущена (${r.count})`, 'ok'); back(); }
    };
  }

  /* ---------- баны ---------- */
  function drawBans(r) {
    view('🚫 Баны', `<div class="mut">В бане сейчас: ${r.items.length}. Введите ID или @username — статус бана переключится.</div>
      <div class="fld"><input class="in" id="ban_who" placeholder="ID или @username" autocapitalize="off"></div>
      <button class="abtn" id="ban_go">Переключить бан</button>` +
      (r.items.length ? `<div class="box">${r.items.map(u => `<div class="kv"><span>${E(who(u))} <small>${u.id}</small></span>
        <button class="un" data-ub="${u.id}">Разбанить</button></div>`).join('')}</div>` : ''));
    const toggle = async w => {
      const n = await A('bans', {op: 'toggle', who: w}); if (n) { bz('success'); toast(n.msg || 'Готово', 'ok'); drawBans(n); }
    };
    $('#ban_go').onclick = () => { const w = $('#ban_who').value.trim(); if (w) toggle(w); };
    document.querySelectorAll('[data-ub]').forEach(b => b.onclick = () => toggle(b.dataset.ub));
  }
  async function bans() { skel(); const r = await A('bans', {op: 'list'}); if (!r) return back(); drawBans(r); }

  const SCREENS = {stats, glist, create: createForm, admins, bc, bans};
  window.AdminPanel = {open};
})();
