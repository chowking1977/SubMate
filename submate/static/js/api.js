/* 极简 fetch 封装，无框架依赖 */
(function () {
  'use strict';

  async function request(method, url, body) {
    const opts = { method, headers: {} };
    if (body !== undefined) {
      opts.headers['Content-Type'] = 'application/json';
      opts.body = JSON.stringify(body);
    }
    const resp = await fetch(url, opts);
    let data = null;
    const text = await resp.text();
    if (text) {
      try { data = JSON.parse(text); } catch (e) { data = { raw: text }; }
    }
    if (!resp.ok) {
      const err = new Error((data && data.error) || ('HTTP ' + resp.status));
      err.status = resp.status;
      err.payload = data || {};
      throw err;
    }
    return data || {};
  }

  window.API = {
    health: () => request('GET', '/api/health'),
    settings: () => request('GET', '/api/settings'),
    saveSettings: (body) => request('PUT', '/api/settings', body),
    channels: () => request('GET', '/api/channels'),
    setupOpus: (step, direction) => request('POST', '/api/translate/setup',
      { step: step || 'all', direction: direction || 'en-zh' }),
    opusStatus: () => request('GET', '/api/translate/setup'),

    projects: () => request('GET', '/api/projects'),
    project: (id) => request('GET', '/api/projects/' + id),
    patchProject: (id, body) => request('PATCH', '/api/projects/' + id, body),
    createProject: (body) => request('POST', '/api/projects', body),
    deleteProject: (id) => request('DELETE', '/api/projects/' + id),
    transcribe: (id, body) => request('POST', '/api/projects/' + id + '/transcribe', body || {}),
    translate: (id, channel) => request('POST', '/api/projects/' + id + '/translate', { channel }),
    exportSub: (id, body) => request('POST', '/api/projects/' + id + '/export', body),

    jobs: (limit) => request('GET', '/api/jobs?limit=' + (limit || 40)),
    job: (id) => request('GET', '/api/jobs/' + id),
    cancelJob: (id) => request('POST', '/api/jobs/' + id + '/cancel'),
    retryJob: (id) => request('POST', '/api/jobs/' + id + '/retry'),

    batch: (paths, model) => request('POST', '/api/batch', { paths, model_size: model }),
    batchState: () => request('GET', '/api/batch'),
    batchCancel: () => request('POST', '/api/batch/cancel', {}),

    patchSegment: (pid, sid, body) => request('PATCH', '/api/projects/' + pid + '/segments/' + sid, body),
    deleteSegment: (pid, sid) => request('DELETE', '/api/projects/' + pid + '/segments/' + sid),
    insertSegment: (pid, body) => request('POST', '/api/projects/' + pid + '/segments/insert', body),
    mergeSegments: (pid, ids) => request('POST', '/api/projects/' + pid + '/segments/merge', { ids }),
    splitSegment: (pid, id, charIndex) =>
      request('POST', '/api/projects/' + pid + '/segments/split', { id, char_index: charIndex }),
    nudge: (pid, body) => request('POST', '/api/projects/' + pid + '/segments/nudge', body),
    offset: (pid, deltaMs) => request('POST', '/api/projects/' + pid + '/offset', { delta_ms: deltaMs }),

    glossary: () => request('GET', '/api/glossary'),
    addGlossary: (body) => request('POST', '/api/glossary', body),
    delGlossary: (id) => request('DELETE', '/api/glossary/' + id),

    pickFile: () => request('POST', '/api/system/pick-file', {}),
    info: () => request('GET', '/api/system/info'),
  };
})();
