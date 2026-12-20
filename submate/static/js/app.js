/* SubMate 前端（M1）：导入 → 转写 → 导出，原生 JS 无框架 */
(function () {
  'use strict';

  const state = { pid: null, project: null, segments: [], settings: {}, job: null, pollTimer: null };
  const $ = (sel) => document.querySelector(sel);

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
    return [h, m, s].map((n) => String(n).padStart(2, '0')).join(':') + '.' +
      String(ms % 1000).padStart(3, '0');
  }

  function fmtDuration(sec) {
    sec = Number(sec) || 0;
    return Math.floor(sec / 60) + ':' + String(Math.round(sec % 60)).padStart(2, '0');
  }

  function esc(text) {
    return String(text == null ? '' : text)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  async function loadHealth() {
    const health = await API.health();
    const engine = health.engine || {};
    const chips = ['<span class="chip ok">服务 ' + esc(health.version) + '</span>'];
    chips.push(engine.model_present
      ? '<span class="chip ok">模型 ' + esc(engine.model) + '</span>'
      : '<span class="chip warn">模型 ' + esc(engine.model) + ' 未就绪</span>');
    chips.push(String(health.ffmpeg || '').indexOf('unavailable') === 0
      ? '<span class="chip warn">ffmpeg 缺失</span>'
      : '<span class="chip ok">ffmpeg 就绪</span>');
    $('#statusChips').innerHTML = chips.join('');
    const select = $('#modelSelect');
    select.innerHTML = (health.asr_models || []).map((m) =>
      '<option value="' + m + '">' + m + '</option>').join('');
    select.value = state.settings.asr_model || 'base.en';
  }

  async function loadProjects() {
    const data = await API.projects();
    const list = $('#projectList');
    if (!data.projects.length) {
      list.innerHTML = '<li class="meta" style="padding:6px">暂无项目</li>';
      return;
    }
    list.innerHTML = data.projects.map((p) =>
      '<li class="project-item' + (p.id === state.pid ? ' active' : '') + '" data-id="' + p.id + '">' +
      '<span class="name">' + esc(p.name) + '</span>' +
      '<span class="sub">' + esc(p.status) + ' · ' + p.segment_count + ' 条 · ' +
      fmtDuration(p.duration) + '</span></li>').join('');
    Array.from(document.querySelectorAll('#projectList .project-item')).forEach((el) => {
      el.addEventListener('click', () => openProject(Number(el.dataset.id)));
    });
  }

  async function openProject(pid) {
    state.pid = pid;
    const data = await API.project(pid);
    state.project = data.project;
    state.segments = data.segments;
    $('#editorEmpty').classList.add('hidden');
    $('#editorBody').classList.remove('hidden');
    $('#projectTitle').textContent = data.project.name;
    $('#projectMeta').textContent = [data.project.media_path,
      fmtDuration(data.project.duration), data.project.status, data.project.asr_model,
      data.project.error ? ('错误：' + data.project.error) : ''].filter(Boolean).join(' · ');
    $('#cueBody').innerHTML = data.segments.map((seg, i) =>
      '<tr><td class="col-idx">' + (i + 1) + '</td>' +
      '<td class="col-time">' + fmtTime(seg.start) + '</td>' +
      '<td class="col-time">' + fmtTime(seg.end) + '</td>' +
      '<td style="white-space:pre-wrap">' + esc(seg.text) + '</td></tr>').join('');
    await loadProjects();
  }

  function renderJob() {
    const job = state.job;
    if (!job) {
      $('#jobBar').style.width = '0%';
      $('#jobMessage').textContent = '空闲';
      $('#btnCancelJob').disabled = true;
      $('#btnTranscribe').disabled = false;
      return;
    }
    $('#jobBar').style.width = Math.round((job.progress || 0) * 100) + '%';
    const label = { queued: '排队中', running: '执行中', done: '已完成',
      failed: '失败', cancelled: '已取消' }[job.status] || job.status;
    $('#jobMessage').textContent = label + ' · ' + Math.round((job.progress || 0) * 100) +
      '% · ' + (job.error || job.message || '');
    const active = ['queued', 'running'].indexOf(job.status) >= 0;
    $('#btnCancelJob').disabled = !active;
    $('#btnTranscribe').disabled = active;
  }

  function pollJob(jid) {
    clearTimeout(state.pollTimer);
    const tick = async () => {
      try {
        state.job = (await API.job(jid)).job;
        renderJob();
        if (['queued', 'running'].indexOf(state.job.status) >= 0) {
          state.pollTimer = setTimeout(tick, 700);
        } else {
          await openProject(state.pid);
          if (state.job.status === 'failed') toast('任务失败：' + (state.job.error || ''), true);
          if (state.job.status === 'done') toast('任务完成');
        }
      } catch (e) {
        state.pollTimer = setTimeout(tick, 1500);
      }
    };
    tick();
  }

  async function startTranscribe() {
    if (!state.pid) return;
    try {
      const data = await API.transcribe(state.pid, { model_size: $('#modelSelect').value });
      state.job = data.job;
      renderJob();
      pollJob(data.job.id);
    } catch (e) {
      toast(e.message, true);
    }
  }

  async function doExport() {
    if (!state.pid) return;
    try {
      const info = (await API.exportSub(state.pid, { kind: $('#exportKind').value })).export;
      $('#exportLog').textContent = '已导出 ' + info.kind + ' · ' + info.cues + ' 条 · ' +
        (info.bytes / 1024).toFixed(1) + ' KB · ' + info.path;
      toast('导出成功');
    } catch (e) {
      toast(e.message, true);
    }
  }

  async function pickFile() {
    try {
      const data = await API.pickFile();
      if (data.ok && data.paths && data.paths.length) {
        $('#newPath').value = data.paths[0];
      } else {
        $('#pickHint').textContent = '当前环境无法打开文件对话框，请直接粘贴绝对路径。';
      }
    } catch (e) {
      $('#pickHint').textContent = '对话框不可用，请粘贴绝对路径。';
    }
  }

  async function confirmImport() {
    const path = $('#newPath').value.trim();
    if (!path) { toast('请填写文件路径', true); return; }
    try {
      const data = await API.createProject({
        media_path: path, name: $('#newName').value.trim() || undefined,
      });
      $('#modalNew').classList.add('hidden');
      $('#newPath').value = '';
      $('#newName').value = '';
      await loadProjects();
      await openProject(data.project.id);
      toast('已导入：' + data.project.name);
    } catch (e) {
      toast(e.message, true);
    }
  }

  function bindEvents() {
    $('#btnRefresh').addEventListener('click', async () => {
      await loadProjects();
      if (state.pid) await openProject(state.pid);
      toast('已刷新');
    });
    $('#btnNewProject').addEventListener('click', () => {
      $('#modalNew').classList.remove('hidden');
      $('#newPath').focus();
    });
    $('#btnNewCancel').addEventListener('click', () => $('#modalNew').classList.add('hidden'));
    $('#btnNewConfirm').addEventListener('click', confirmImport);
    $('#btnPickFile').addEventListener('click', pickFile);
    $('#newPath').addEventListener('keydown', (ev) => { if (ev.key === 'Enter') confirmImport(); });
    $('#btnTranscribe').addEventListener('click', startTranscribe);
    $('#btnCancelJob').addEventListener('click', async () => {
      if (state.job) {
        await API.cancelJob(state.job.id);
        toast('已发送取消请求');
      }
    });
    $('#btnExport').addEventListener('click', doExport);
  }

  window.addEventListener('DOMContentLoaded', async () => {
    bindEvents();
    try {
      state.settings = (await API.settings()).settings;
      await loadHealth();
      await loadProjects();
      const active = (await API.jobs(10)).jobs.find((j) =>
        ['queued', 'running'].indexOf(j.status) >= 0);
      if (active) {
        state.job = active;
        if (active.project_id) await openProject(active.project_id);
        renderJob();
        pollJob(active.id);
      }
    } catch (e) {
      toast('初始化失败：' + e.message, true);
    }
  });
})();
