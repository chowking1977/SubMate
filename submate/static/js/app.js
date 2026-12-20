/* SubMate 前端：原生 JS，无框架、无构建 */
(function () {
  'use strict';

  const T = (window.I18N && window.I18N.t) || ((key) => key);

  const state = {
    pid: null,
    project: null,
    segments: [],
    issues: [],
    issueIndex: 0,
    settings: {},
    health: null,
    job: null,
    channels: [],
    saveTimers: {},
    pollTimer: null,
    queueTimer: null,
    tab: 'editor',
  };

  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.from(document.querySelectorAll(sel));

  // ------------------------------------------------------------ 工具
  function toast(msg, isErr) {
    const el = $('#toast');
    el.textContent = msg;
    el.className = 'toast show' + (isErr ? ' err' : '');
    clearTimeout(el._timer);
    el._timer = setTimeout(() => { el.className = 'toast'; }, 2600);
  }

  function fmtTime(sec) {
    sec = Math.max(0, Number(sec) || 0);
    const ms = Math.round(sec * 1000);
    const h = Math.floor(ms / 3600000);
    const m = Math.floor((ms % 3600000) / 60000);
    const s = Math.floor((ms % 60000) / 1000);
    const milli = ms % 1000;
    return [h, m, s].map((n) => String(n).padStart(2, '0')).join(':') + '.' + String(milli).padStart(3, '0');
  }

  function parseTime(text) {
    if (typeof text === 'number') return text;
    const raw = String(text || '').trim().replace(',', '.');
    if (!raw) return NaN;
    const parts = raw.split(':');
    let sec = 0;
    for (const part of parts) sec = sec * 60 + parseFloat(part || '0');
    return isNaN(sec) ? NaN : sec;
  }

  function fmtDuration(sec) {
    sec = Number(sec) || 0;
    const m = Math.floor(sec / 60);
    const s = Math.round(sec % 60);
    return m + ':' + String(s).padStart(2, '0');
  }

  function esc(text) {
    return String(text == null ? '' : text)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function debounceSave(key, fn, delay) {
    clearTimeout(state.saveTimers[key]);
    state.saveTimers[key] = setTimeout(fn, delay || 550);
  }

  // ------------------------------------------------------------ 顶部状态
  async function loadHealth() {
    try {
      state.health = await API.health();
      const engine = state.health.engine || {};
      const chips = [];
      chips.push(T('chip.service') + esc(state.health.version) + '</span>');
      chips.push(engine.model_present
        ? T('chip.model') + esc(engine.model) + '</span>'
        : T('chip.modelWarn') + esc(engine.model) + T('chip.notReadyTail'));
      const ff = String(state.health.ffmpeg || '');
      chips.push(ff.indexOf('unavailable') === 0
        ? T('chip.ffmpegMissing')
        : T('chip.ffmpegReady'));
      if (state.health.data_dir) chips.push('<span class="chip">' + esc(state.health.data_dir) + '</span>');
      $('#statusChips').innerHTML = chips.join('');
    } catch (e) {
      $('#statusChips').innerHTML = T('chip.noService');
    }
  }

  // ------------------------------------------------------------ 项目列表
  async function loadProjects() {
    const data = await API.projects();
    const list = $('#projectList');
    if (!data.projects.length) {
      list.innerHTML = T('list.empty');
      return;
    }
    list.innerHTML = data.projects.map((p) => {
      const active = p.id === state.pid ? ' active' : '';
      return '<li class="project-item' + active + '" data-id="' + p.id + '">' +
        '<span class="name">' + esc(p.name) + '</span>' +
        '<span class="sub">' + esc(p.status) + ' · ' + p.segment_count + T('list.cueMiddle') +
        fmtDuration(p.duration) + '</span></li>';
    }).join('');
    $$('#projectList .project-item').forEach((el) => {
      el.addEventListener('click', () => openProject(Number(el.dataset.id)));
    });
  }

  async function openProject(pid) {
    state.pid = pid;
    state.issueIndex = 0;
    await refreshProject();
    await loadProjects();
  }

  async function refreshProject() {
    if (!state.pid) return;
    const data = await API.project(state.pid);
    state.project = data.project;
    state.segments = data.segments;
    state.issues = data.validation.issues;
    state.settings.validation = data.validation;
    if (data.settings) state.project.settings = data.settings;
    $('#editorEmpty').classList.add('hidden');
    $('#editorBody').classList.remove('hidden');
    renderProjectHead();
    renderEditor();
    renderIssues();
    const source = (state.project.source_lang || 'en') === 'zh' ? 'zh' : 'en';
    if ($('#projectSource')) { $('#projectSource').value = source; }
    if ($('#projectDirection')) {
      $('#projectDirection').textContent = source === 'zh' ? T('direction.zhEn') : T('direction.enZh');
    }
  }

  function renderProjectHead() {
    const p = state.project;
    $('#projectTitle').textContent = p.name;
    $('#projectMeta').textContent = [
      p.media_path,
      fmtDuration(p.duration),
      p.status,
      p.asr_model,
      p.error ? (T('project.errorPrefix') + p.error) : '',
    ].filter(Boolean).join(' · ');
  }

  // ------------------------------------------------------------ 编辑器
  function issueMap() {
    const map = {};
    for (const issue of state.issues) {
      (map[issue.segment_id] = map[issue.segment_id] || []).push(issue);
    }
    return map;
  }

  function renderEditor() {
    const body = $('#cueBody');
    const map = issueMap();
    body.innerHTML = state.segments.map((seg, i) => {
      const issues = map[seg.id] || [];
      const level = issues.some((x) => x.severity === 'error') ? 'err'
        : (issues.length ? 'warn' : 'ok');
      const badge = issues.length
        ? '<span class="badge ' + level + '" title="' + esc(issues.map((x) => x.detail).join('\n')) + '">' +
          issues.length + T('issue.countTail')
        : '<span class="badge ok">OK</span>';
      return '<tr data-id="' + seg.id + '" data-idx="' + i + '">' +
        '<td class="col-idx">' + (i + 1) + '</td>' +
        '<td><input class="time" data-field="start" value="' + fmtTime(seg.start) + '"></td>' +
        '<td><input class="time" data-field="end" value="' + fmtTime(seg.end) + '"></td>' +
        '<td><textarea data-field="text" rows="2">' + esc(seg.text) + '</textarea></td>' +
        T('row.notTranslated') + esc(seg.translation) + '</textarea></td>' +
        '<td class="col-flag">' + badge + '</td>' +
        '<td class="col-act"><div class="cue-actions">' +
          T('row.split') +
          T('row.merge') +
          T('row.insert') +
          T('row.minus') +
          T('row.plus') +
          T('row.delete') +
        '</div></td></tr>';
    }).join('');
    bindEditorEvents();
  }

  function bindEditorEvents() {
    $$('#cueBody tr').forEach((row) => {
      const sid = Number(row.dataset.id);
      row.querySelectorAll('[data-field]').forEach((input) => {
        const field = input.dataset.field;
        input.addEventListener('input', () => {
          debounceSave(sid + field, () => saveField(sid, field, input.value));
        });
        input.addEventListener('blur', () => {
          clearTimeout(state.saveTimers[sid + field]);
          saveField(sid, field, input.value);
        });
        if (field === 'text' || field === 'translation') {
          input.addEventListener('keydown', (ev) => {
            if (ev.key === 'Enter' && (ev.ctrlKey || ev.metaKey)) {
              ev.preventDefault();
              input.blur();
            }
          });
        } else {
          input.addEventListener('keydown', (ev) => {
            if (ev.key === 'Enter') { ev.preventDefault(); input.blur(); }
          });
        }
      });
      row.querySelectorAll('[data-op]').forEach((btn) => {
        btn.addEventListener('click', () => rowAction(btn.dataset.op, sid));
      });
    });
  }

  async function saveField(sid, field, rawValue) {
    if (!state.pid) return;
    const body = {};
    if (field === 'start' || field === 'end') {
      const value = parseTime(rawValue);
      if (isNaN(value)) { toast(T('toast.badTime'), true); return; }
      body[field] = value;
    } else {
      body[field] = rawValue;
    }
    try {
      const data = await API.patchSegment(state.pid, sid, body);
      state.segments = data.segments;
      state.issues = data.validation.issues;
      applyValidation(data.validation);
      renderEditorBadges();
    } catch (e) {
      toast(e.message, true);
    }
  }

  function renderEditorBadges() {
    const map = issueMap();
    $$('#cueBody tr').forEach((row) => {
      const sid = Number(row.dataset.id);
      const cell = row.querySelector('.col-flag');
      const issues = map[sid] || [];
      const level = issues.some((x) => x.severity === 'error') ? 'err'
        : (issues.length ? 'warn' : 'ok');
      cell.innerHTML = issues.length
        ? '<span class="badge ' + level + '" title="' + esc(issues.map((x) => x.detail).join('\n')) + '">' +
          issues.length + T('issue.countTail')
        : '<span class="badge ok">OK</span>';
    });
  }

  function applyValidation(validation) {
    state.settings.validation = validation;
    renderIssues();
  }

  function renderIssues() {
    const validation = state.settings.validation;
    const el = $('#issueSummary');
    if (!validation) { el.className = 'badge ok'; el.textContent = T('issue.none'); return; }
    const s = validation.summary;
    el.className = 'badge ' + (s.errors ? 'err' : (s.warnings ? 'warn' : 'ok'));
    el.textContent = s.total ? (s.total + T('issue.totalPrefix') + s.errors + T('issue.warnMiddle') + s.warnings) : T('issue.none');
  }

  function jumpToSegment(sid) {
    const row = document.querySelector('#cueBody tr[data-id="' + sid + '"]');
    if (!row) return;
    row.scrollIntoView({ block: 'center', behavior: 'smooth' });
    row.classList.add('flash');
    setTimeout(() => row.classList.remove('flash'), 1200);
  }

  async function rowAction(op, sid) {
    if (!state.pid) return;
    const idx = state.segments.findIndex((s) => s.id === sid);
    const seg = state.segments[idx];
    try {
      if (op === 'split') {
        const text = (seg.text || '').replace(/\n/g, ' ');
        if (text.split(' ').length < 2) { toast(T('toast.singleWord'), true); return; }
        await API.splitSegment(state.pid, sid);
      } else if (op === 'merge') {
        if (idx <= 0) { toast(T('toast.firstItem'), true); return; }
        await API.mergeSegments(state.pid, [state.segments[idx - 1].id, sid]);
      } else if (op === 'insert') {
        await API.insertSegment(state.pid, {
          after_id: sid, start: seg.end, end: seg.end + 2.0, text: '',
        });
      } else if (op === 'delete') {
        await API.deleteSegment(state.pid, sid);
      } else if (op === 'minus') {
        await API.nudge(state.pid, { delta_ms: -50, target: 'both', ids: [sid] });
      } else if (op === 'plus') {
        await API.nudge(state.pid, { delta_ms: 50, target: 'both', ids: [sid] });
      }
      await refreshProject();
      await loadProjects();
    } catch (e) {
      toast(e.message, true);
    }
  }

  // ------------------------------------------------------------ 任务
  function currentJobId() {
    return state.job && ['queued', 'running'].indexOf(state.job.status) >= 0 ? state.job.id : null;
  }

  async function startTranscribe() {
    if (!state.pid) return;
    const model = $('#modelSelect').value;
    try {
      const data = await API.transcribe(state.pid, {
        model_size: model,
        source_lang: (state.project && state.project.source_lang) || 'en',
      });
      state.job = data.job;
      renderJob();
      pollJob(data.job.id);
    } catch (e) {
      toast(e.message, true);
    }
  }

  async function pollJob(jid) {
    clearTimeout(state.pollTimer);
    const tick = async () => {
      try {
        const data = await API.job(jid);
        state.job = data.job;
        renderJob();
        if (['queued', 'running'].indexOf(data.job.status) >= 0) {
          state.pollTimer = setTimeout(tick, 700);
        } else {
          await refreshProject();
          await loadProjects();
          await refreshOpus();
          if (data.job.status === 'failed') toast(T('toast.jobFailed') + (data.job.error || ''), true);
          if (data.job.status === 'done') toast(T('toast.jobDone'));
        }
      } catch (e) {
        state.pollTimer = setTimeout(tick, 1500);
      }
    };
    tick();
  }

  function renderJob() {
    const job = state.job;
    const bar = $('#jobBar');
    const msg = $('#jobMessage');
    const cancel = $('#btnCancelJob');
    const transcribe = $('#btnTranscribe');
    if (!job) {
      bar.style.width = '0%';
      msg.textContent = T('job.idle');
      cancel.disabled = true;
      transcribe.disabled = false;
      return;
    }
    bar.style.width = Math.round((job.progress || 0) * 100) + '%';
    const statusText = {
      queued: T('status.queued'), running: T('status.running'), done: T('status.done'),
      failed: T('status.failed'), cancelled: T('status.cancelled'),
    }[job.status] || job.status;
    msg.textContent = statusText + ' · ' + Math.round((job.progress || 0) * 100) + '% · ' +
      (job.error || job.message || '');
    const active = ['queued', 'running'].indexOf(job.status) >= 0;
    cancel.disabled = !active;
    transcribe.disabled = active;
  }

  async function cancelCurrentJob() {
    if (!currentJobId()) return;
    await API.cancelJob(state.job.id);
    toast(T('toast.cancelSent'));
  }

  async function startTranslate() {
    if (!state.pid) return;
    const channel = (state.settings.settings || {}).translate_channel || 'none';
    $('#translateHint').classList.add('hidden');
    try {
      const data = await API.translate(state.pid, channel);
      state.job = data.job;
      renderJob();
      pollJob(data.job.id);
    } catch (e) {
      const payload = e.payload || {};
      if (payload.needs_setup) {
        renderOpus(payload.setup);
        $('#translateHint').textContent = e.message;
        $('#translateHint').classList.remove('hidden');
        switchTab('settings');
        toast(T('toast.needSetup'), true);
        return;
      }
      toast(e.message, true);
    }
  }

  // ------------------------------------------------------------ 批量
  async function submitBatch() {
    const raw = $('#batchPaths').value.split('\n').map((s) => s.trim()).filter(Boolean);
    if (!raw.length) { toast(T('toast.needPath'), true); return; }
    try {
      const data = await API.batch(raw, $('#batchModel').value);
      $('#batchHint').textContent = T('toast.batchQueuedPrefix') + data.items.length + T('toast.batchQueuedSuffix') + data.batch_id + '）';
      refreshQueue();
    } catch (e) {
      toast(e.message, true);
    }
  }

  async function refreshQueue() {
    const data = await API.batchState();
    const body = $('#queueBody');
    if (!data.items.length) {
      body.innerHTML = T('queue.empty');
      return;
    }
    body.innerHTML = data.items.map((item, i) => {
      const pct = Math.round((item.progress || 0) * 100);
      const active = ['queued', 'running'].indexOf(item.status) >= 0;
      return '<tr data-job="' + item.job_id + '" data-project="' + (item.project_id || '') + '">' +
        '<td>' + (i + 1) + '</td>' +
        '<td><div>' + esc(item.name) + '</div><div class="meta">' + esc(item.media_path || '') + '</div></td>' +
        '<td><span class="status ' + item.status + '">' + item.status + '</span></td>' +
        '<td><div class="bar-mini"><i style="width:' + pct + '%"></i></div><span class="meta">' + pct + '%</span></td>' +
        '<td class="meta">' + esc(item.error || item.message || '') + '</td>' +
        '<td>' + (item.project_id ? '<button class="btn tiny ghost" data-open="' + item.project_id + T('queue.openButton') : '') +
        (item.status === 'failed' ? ' <button class="btn tiny" data-retry="' + item.job_id + T('queue.retryButton') : '') +
        (active ? ' <button class="btn tiny ghost" data-cancel="' + item.job_id + T('queue.cancelButton') : '') +
        '</td></tr>';
    }).join('');
    $$('#queueBody [data-open]').forEach((el) => el.addEventListener('click', async () => {
      await openProject(Number(el.dataset.open));
      switchTab('editor');
    }));
    $$('#queueBody [data-retry]').forEach((el) => el.addEventListener('click', async () => {
      try { await API.retryJob(Number(el.dataset.retry)); refreshQueue(); } catch (e) { toast(e.message, true); }
    }));
    $$('#queueBody [data-cancel]').forEach((el) => el.addEventListener('click', async () => {
      try { await API.cancelJob(Number(el.dataset.cancel)); refreshQueue(); } catch (e) { toast(e.message, true); }
    }));
  }

  function startQueuePolling() {
    clearInterval(state.queueTimer);
    state.queueTimer = setInterval(() => {
      if (state.tab === 'queue') refreshQueue().catch(() => {});
    }, 1200);
  }

  // ------------------------------------------------------------ 设置
  function fillSettings(data) {
    state.settings = data;
    const s = data.settings;
    $('#setModel').value = s.asr_model;
    $('#setLanguage').value = s.language;
    $('#setMaxChars').value = s.max_chars_per_line;
    $('#setMaxLines').value = s.max_lines;
    $('#setMaxCps').value = s.max_cps;
    $('#setPause').value = s.pause_threshold;
    $('#setChannel').value = s.translate_channel;
    $('#setBaseUrl').value = s.openai_base_url;
    $('#setOnlineModel').value = s.openai_model;
    $('#setApiKey').value = '';
    $('#setApiKey').placeholder = s.openai_api_key_set ? T('settings.apiKeySet') : T('settings.apiKeyEmpty');
    $('#exportOrder').value = s.translate_order || 'en_first';
    if ($('#setSourceLang')) { $('#setSourceLang').value = s.source_lang || 'en'; }
    if ($('#setUiLang')) { $('#setUiLang').value = (window.I18N && window.I18N.getLang()) || s.ui_lang || 'zh'; }
    renderChannels(data.channels || []);
    const asr = data.engine || {};
    $('#asrStatus').textContent = asr.model_present
      ? (T('asr.readyPrefix') + asr.model_path)
      : (T('asr.notReadyPrefix') + (asr.hint || ''));
    $('#modelSelect').value = s.asr_model;
    $('#batchModel').value = s.asr_model;
  }

  function renderChannels(channels) {
    state.channels = channels;
    const holder = $('#channelList');
    holder.innerHTML = channels.map((c) => {
      const cls = c.ready ? 'ok' : 'warn';
      let extra = ' · ' + (c.detail || '');
      if (c.channel === 'ct2-opus' && c.directions) {
        extra = [T('opus.enZh'), T('opus.zhEn')].map((label, i) => {
          const item = c.directions[i === 0 ? 'en-zh' : 'zh-en'] || {};
          return ' · ' + label + ' ' + (item.ready ? T('channel.ready') : T('channel.notReady'));
        }).join('');
      }
      return '<div class="channel-item"><b>' + esc(c.channel) + '</b> ' +
        '<span class="badge ' + cls + '">' + (c.ready ? T('channel.ready') : T('channel.notReady')) + '</span>' +
        '<div class="meta">' + esc(extra) + '</div></div>';
    }).join('');
    const opus = channels.find((c) => c.channel === 'ct2-opus');
    if (opus) { state.opusDetail = opus.detail || ''; }
    const online = state.settings.settings && state.settings.settings.translate_channel === 'openai-compatible';
    $('#onlineBox').style.display = ($('#setChannel').value === 'openai-compatible') ? '' : 'none';
    void online;
  }

  /* 离线翻译准备状态：两个方向各自展示缺什么、下一步点哪里 */
  function renderOpus(data) {
    const setups = (data && data.setups) || (data && data.setup ? { 'en-zh': data.setup } : null);
    state.opus = setups;
    if (!setups) { return; }
    const head = [];
    const lines = [];
    [['en-zh', 'opus.enZh', 'btnSetupOpus'], ['zh-en', 'opus.zhEn', 'btnSetupOpusZh']].forEach((row) => {
      const setup = setups[row[0]];
      if (!setup) { return; }
      const ready = !!setup.ready;
      head.push(T(row[1]) + ' ' + (ready ? T('channel.ready') : T('channel.notReady')));
      if (!ready) {
        if (setup.missing_files && setup.missing_files.length) {
          lines.push(T(row[1]) + ' ' + T('opus.missingFiles') + setup.missing_files.join('、'));
        }
        if (setup.missing_deps && setup.missing_deps.length) {
          lines.push(T('opus.missingDeps') + setup.missing_deps.join('、'));
        }
        if (setup.install_hint && (!setup.missing_deps || !setup.missing_deps.length)) {
          lines.push(T(row[1]) + ' ' + T('opus.depsReady') + (setup.size_hint || ''));
        }
        if (setup.manual_hint) { lines.push(T('opus.manualPrefix') + setup.manual_hint); }
      } else {
        lines.push(T(row[1]) + ' ' + T('opus.licensePrefix') + (setup.attribution || ''));
      }
      const btn = document.getElementById(row[2]);
      if (btn) { btn.textContent = ready ? T('opus.prepareAgain') : T(row[2] === 'btnSetupOpus' ? 'opus.prepareEnZh' : 'opus.prepareZh'); }
    });
    const first = setups['en-zh'] || setups['zh-en'];
    $('#opusStatus').textContent = head.join(' ｜ ') + ' · ' + (first.path || '');
    const uniq = [];
    lines.forEach((line) => { if (uniq.indexOf(line) < 0) { uniq.push(line); } });
    $('#opusDeps').textContent = uniq.join(' ｜ ');
  }

  async function refreshOpus() {
    try {
      const data = await API.opusStatus();
      renderOpus(data);
    } catch (e) {
      $('#opusDeps').textContent = T('opus.readFailed') + e.message;
    }
  }

  async function saveSettings() {
    const payload = {
      asr_model: $('#setModel').value,
      language: $('#setLanguage').value || 'en',
      max_chars_per_line: $('#setMaxChars').value,
      max_lines: $('#setMaxLines').value,
      max_cps: $('#setMaxCps').value,
      pause_threshold: $('#setPause').value,
      translate_channel: $('#setChannel').value,
      translate_order: $('#exportOrder').value,
      openai_base_url: $('#setBaseUrl').value,
      openai_model: $('#setOnlineModel').value,
      source_lang: $('#setSourceLang') ? $('#setSourceLang').value : 'en',
      ui_lang: $('#setUiLang') ? $('#setUiLang').value : (window.I18N ? window.I18N.getLang() : 'zh'),
    };
    const key = $('#setApiKey').value.trim();
    if (key) payload.openai_api_key = key;
    const targetChannel = payload.translate_channel;
    const wasOnline = state.settings.settings.translate_channel === 'openai-compatible';
    if (targetChannel === 'openai-compatible' && !wasOnline) {
      const ok = window.confirm(
        T('confirm.onlinePrefix') + payload.openai_base_url +
        T('confirm.onlineSuffix'));
      if (!ok) { toast(T('toast.onlineCancelled')); return; }
      payload.confirm_online = true;
    }
    try {
      const data = await API.saveSettings(payload);
      fillSettings(Object.assign({}, state.settings, {
        settings: data.settings, channels: data.channels,
      }));
      await refreshOpus();
      if (window.I18N && payload.ui_lang) { window.I18N.setLang(payload.ui_lang); }
      $('#settingsHint').textContent = T('settings.savedAtPrefix') + new Date().toLocaleTimeString();
      toast(T('toast.settingsSaved'));
      await loadHealth();
    } catch (e) {
      toast(e.message, true);
    }
  }

  // ------------------------------------------------------------ 术语表
  async function loadGlossary() {
    const data = await API.glossary();
    const body = $('#glossBody');
    if (!data.glossary.length) {
      body.innerHTML = T('glossary.empty');
      return;
    }
    body.innerHTML = data.glossary.map((g) =>
      '<tr><td>' + esc(g.source) + '</td><td>' + esc(g.target) + '</td>' +
      '<td class="meta">' + esc(g.note || '') + '</td>' +
      '<td><button class="btn tiny danger" data-del="' + g.id + T('glossary.delButton')
    ).join('');
    $$('#glossBody [data-del]').forEach((btn) => btn.addEventListener('click', async () => {
      await API.delGlossary(Number(btn.dataset.del));
      loadGlossary();
    }));
  }

  async function addGlossary() {
    const source = $('#glossSource').value.trim();
    const target = $('#glossTarget').value.trim();
    if (!source || !target) { toast(T('toast.glossaryBoth'), true); return; }
    try {
      await API.addGlossary({ source, target, note: $('#glossNote').value.trim() });
      $('#glossSource').value = '';
      $('#glossTarget').value = '';
      $('#glossNote').value = '';
      loadGlossary();
      toast(T('toast.glossaryAdded'));
    } catch (e) {
      toast(e.message, true);
    }
  }

  // ------------------------------------------------------------ 导入/导出
  function openImportModal() {
    $('#modalNew').classList.remove('hidden');
    $('#newPath').focus();
  }

  async function pickFile() {
    try {
      const data = await API.pickFile();
      if (data.ok && data.paths && data.paths.length) {
        $('#newPath').value = data.paths[0];
        $('#pickHint').textContent = T('pick.selectedPrefix') + data.paths.length + T('pick.selectedSuffix') +
          (data.paths.length > 1 ? T('pick.firstOnly') : '');
      } else {
        $('#pickHint').textContent = T('pick.noDialog');
      }
    } catch (e) {
      $('#pickHint').textContent = T('pick.dialogUnavailable');
    }
  }

  async function confirmImport() {
    const path = $('#newPath').value.trim();
    if (!path) { toast(T('toast.fillPath'), true); return; }
    try {
      const data = await API.createProject({ media_path: path, name: $('#newName').value.trim() || undefined });
      $('#modalNew').classList.add('hidden');
      $('#newPath').value = '';
      $('#newName').value = '';
      await loadProjects();
      await openProject(data.project.id);
      toast(T('toast.imported') + data.project.name);
    } catch (e) {
      toast(e.message, true);
    }
  }

  async function doExport() {
    if (!state.pid) return;
    const kind = $('#exportKind').value;
    try {
      const data = await API.exportSub(state.pid, {
        kind, order: $('#exportOrder').value,
      });
      const info = data.export;
      $('#exportLog').innerHTML = T('toast.exportedPrefix') + esc(info.kind) + ' · ' + info.cues + T('list.cueMiddle') +
        (info.bytes / 1024).toFixed(1) + ' KB · ' + esc(info.path) +
        (info.bom ? ' · UTF-8 BOM' : '');
      toast(T('toast.exportOk'));
    } catch (e) {
      toast(e.message, true);
    }
  }

  // ------------------------------------------------------------ 标签页
  function switchTab(name) {
    state.tab = name;
    $$('.tab').forEach((t) => t.classList.toggle('active', t.dataset.tab === name));
    $$('.tab-panel').forEach((p) => p.classList.toggle('active', p.id === 'panel-' + name));
    if (name === 'queue') refreshQueue().catch(() => {});
    if (name === 'glossary') loadGlossary().catch(() => {});
  }

  async function relocalize() {
    await loadHealth();
    await loadProjects();
    if (state.settings) { fillSettings(state.settings); }
    if (state.pid) { try { await refreshProject(); } catch (e) { /* 忽略 */ } }
    try { await refreshQueue(); } catch (e) { /* 忽略 */ }
    renderJob();
  }

  // ------------------------------------------------------------ 初始化
  function buildModelSelects() {
    const models = (state.health && state.health.asr_models) ||
      ['tiny.en', 'base.en', 'small.en', 'tiny', 'base', 'small'];
    for (const sel of [$('#modelSelect'), $('#batchModel'), $('#setModel')]) {
      if (!sel) continue;
      sel.innerHTML = models.map((m) =>
        '<option value="' + m + '">' + m + '</option>').join('');
    }
  }

  function buildChannelSelect() {
    const sel = $('#setChannel');
    sel.innerHTML = T('channel.optNone') +
      T('channel.optCt2') +
      T('channel.optOnline');
  }

  async function boot() {
    let settingsData = null;
    try { settingsData = await API.settings(); } catch (e) { settingsData = null; }
    if (window.I18N) {
      const saved = window.I18N.detect(settingsData && settingsData.settings
        ? settingsData.settings.ui_lang : null);
      window.I18N.setLang(saved, { silent: true });
      window.I18N.apply();
    }
    buildModelSelects();
    buildChannelSelect();
    await loadHealth();
    try {
      fillSettings(settingsData || await API.settings());
      await refreshOpus();
    } catch (e) {
      toast(T('toast.settingsReadFailed') + e.message, true);
    }
    await loadProjects();
    startQueuePolling();
    const jobs = await API.jobs(10);
    const active = jobs.jobs.find((j) => ['queued', 'running'].indexOf(j.status) >= 0);
    if (active) {
      state.job = active;
      if (active.project_id) await openProject(active.project_id);
      renderJob();
      pollJob(active.id);
    }
    if (!state.pid && (await API.projects()).projects.length) {
      await openProject((await API.projects()).projects[0].id);
    }
    const hashTab = (location.hash || '').replace('#', '');
    if (['editor', 'queue', 'settings', 'glossary'].indexOf(hashTab) >= 0) {
      switchTab(hashTab);
    }
  }

  function bindEvents() {
    $('#btnRefresh').addEventListener('click', async () => {
      await loadProjects();
      if (state.pid) await refreshProject();
      await loadHealth();
      toast(T('toast.refreshed'));
    });
    $('#btnNewProject').addEventListener('click', openImportModal);
    $('#btnNewCancel').addEventListener('click', () => $('#modalNew').classList.add('hidden'));
    $('#btnNewConfirm').addEventListener('click', confirmImport);
    $('#btnPickFile').addEventListener('click', pickFile);
    $('#newPath').addEventListener('keydown', (ev) => { if (ev.key === 'Enter') confirmImport(); });

    $('#btnTranscribe').addEventListener('click', startTranscribe);
    $('#btnCancelJob').addEventListener('click', cancelCurrentJob);
    $('#btnTranslate').addEventListener('click', startTranslate);
    $('#btnExport').addEventListener('click', doExport);
    $('#btnOffset').addEventListener('click', async () => {
      if (!state.pid) return;
      const delta = Number($('#offsetMs').value || 0);
      if (!delta) { toast(T('toast.offsetZero'), true); return; }
      try {
        await API.offset(state.pid, delta);
        await refreshProject();
        toast(T('toast.appliedPrefix') + delta + T('editor.offsetMs'));
      } catch (e) { toast(e.message, true); }
    });
    $('#btnAddCue').addEventListener('click', async () => {
      if (!state.pid) return;
      const last = state.segments[state.segments.length - 1];
      const after = last ? last.id : 0;
      const start = last ? last.end : 0;
      try {
        await API.insertSegment(state.pid, { after_id: after, start, end: start + 2, text: '' });
        await refreshProject();
      } catch (e) { toast(e.message, true); }
    });
    $('#btnAddGlossary').addEventListener('click', () => switchTab('glossary'));
    $('#btnNextIssue').addEventListener('click', () => {
      const ids = state.settings.validation ? state.settings.validation.summary.segment_ids : [];
      if (!ids.length) { toast(T('toast.noIssues')); return; }
      const sid = ids[state.issueIndex % ids.length];
      state.issueIndex += 1;
      jumpToSegment(sid);
    });

    $('#btnBatch').addEventListener('click', submitBatch);
    $('#btnQueueCancel').addEventListener('click', async () => {
      try { await API.batchCancel(); refreshQueue(); toast(T('toast.cancelRequested')); } catch (e) { toast(e.message, true); }
    });
    $('#btnQueueRetry').addEventListener('click', async () => {
      const failed = Array.from(document.querySelectorAll('#queueBody [data-retry]'));
      for (const btn of failed) {
        try { await API.retryJob(Number(btn.dataset.retry)); } catch (e) { /* 忽略单条失败 */ }
      }
      refreshQueue();
    });

    $('#btnSaveSettings').addEventListener('click', saveSettings);
    $('#setChannel').addEventListener('change', () => {
      const online = $('#setChannel').value === 'openai-compatible';
      $('#onlineBox').style.display = online ? '' : 'none';
      if (!online) {
        const confirmed = state.settings.settings.online_confirmed === '1';
        if (confirmed) toast(T('toast.offlineSwitched'));
      }
    });
    function bindSetup(selector, direction) {
      const btn = document.querySelector(selector);
      if (!btn) { return; }
      btn.addEventListener('click', async () => {
        try {
          const data = await API.setupOpus('all', direction);
          await refreshOpus();
          toast(T('toast.setupQueued'));
          pollJob(data.job.id);
        } catch (e) {
          await refreshOpus();
          toast(e.message, true);
        }
      });
    }
    bindSetup('#btnSetupOpus', 'en-zh');
    bindSetup('#btnSetupOpusZh', 'zh-en');
    $('#btnOpusCheck').addEventListener('click', async () => {
      await refreshOpus();
      toast(T('toast.opusRecheck'));
    });

    $('#btnGlossSave').addEventListener('click', addGlossary);

    const uiLang = document.querySelector('#setUiLang');
    if (uiLang) {
      uiLang.addEventListener('change', async () => {
        window.I18N.setLang(uiLang.value);
        await relocalize();
      });
    }
    const sourceSel = document.querySelector('#projectSource');
    if (sourceSel) {
      sourceSel.addEventListener('change', async () => {
        if (!state.pid) { return; }
        try {
          await API.patchProject(state.pid, { source_lang: sourceSel.value });
          await refreshProject();
        } catch (e) { toast(e.message, true); }
      });
    }

    $$('.tab').forEach((t) => t.addEventListener('click', () => switchTab(t.dataset.tab)));
    document.addEventListener('keydown', (ev) => {
      if (ev.key === 'Escape') $('#modalNew').classList.add('hidden');
    });
  }

  window.addEventListener('DOMContentLoaded', async () => {
    bindEvents();
    try {
      await boot();
    } catch (e) {
      toast(T('toast.initFailed') + e.message, true);
    }
  });
})();
