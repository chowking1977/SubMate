/* 极简 i18n：字典 + data-i18n 扫描 + 语言切换广播 */
(function () {
  'use strict';

  const DICTS = { zh: window.SUBMATE_LANG_ZH || {}, en: window.SUBMATE_LANG_EN || {} };
  const listeners = [];
  let lang = 'zh';

  function normalize(value) {
    const text = String(value || '').toLowerCase();
    return text.indexOf('en') === 0 ? 'en' : 'zh';
  }

  function t(key, vars) {
    const dict = DICTS[lang] || {};
    let text = dict[key];
    if (text === undefined) {
      const zh = DICTS.zh || {};
      text = zh[key] !== undefined ? zh[key] : key;
    }
    if (vars) {
      text = String(text).replace(/\{(\w+)\}/g, function (all, name) {
        return vars[name] === undefined ? all : vars[name];
      });
    }
    return text;
  }

  function apply(root) {
    const scope = root || document;
    scope.querySelectorAll('[data-i18n]').forEach(function (el) {
      el.textContent = t(el.getAttribute('data-i18n'));
    });
    scope.querySelectorAll('[data-i18n-placeholder]').forEach(function (el) {
      el.setAttribute('placeholder', t(el.getAttribute('data-i18n-placeholder')));
    });
    scope.querySelectorAll('[data-i18n-title]').forEach(function (el) {
      el.setAttribute('title', t(el.getAttribute('data-i18n-title')));
    });
    document.documentElement.setAttribute('lang', lang === 'en' ? 'en' : 'zh-CN');
  }

  function setLang(next, options) {
    lang = normalize(next);
    try { localStorage.setItem('submate.ui_lang', lang); } catch (e) { /* 忽略隐私模式 */ }
    apply();
    listeners.forEach(function (fn) {
      try { fn(lang); } catch (e) { /* 单个订阅失败不影响其他 */ }
    });
    if (!(options && options.silent)) {
      const sel = document.getElementById('setUiLang');
      if (sel) { sel.value = lang; }
    }
  }

  function detect(fallback) {
    try {
      const saved = localStorage.getItem('submate.ui_lang');
      if (saved) { return normalize(saved); }
    } catch (e) { /* 忽略 */ }
    if (fallback) { return normalize(fallback); }
    const nav = (navigator.language || navigator.userLanguage || '');
    return nav ? normalize(nav) : 'zh';
  }

  window.I18N = {
    t: t,
    apply: apply,
    setLang: setLang,
    getLang: function () { return lang; },
    detect: detect,
    onChange: function (fn) { listeners.push(fn); return fn; }
  };
})();
