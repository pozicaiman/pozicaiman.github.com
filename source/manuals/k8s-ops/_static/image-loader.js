/**
 * 手册图片友好加载（Sphinx / Read the Docs 页面通用）
 * - 正文图片懒加载
 * - 加载中显示占位动画
 * - 加载失败显示友好提示卡（保留 alt 与来源地址）
 * 零依赖，可注入任意 Sphinx 主题页面。
 */
(function () {
  'use strict';

  var STYLE_ID = 'manual-image-style';
  var CSS = [
    '.manual-image { margin: 1em 0; text-align: center; }',
    '.manual-image img { max-width: 100%; height: auto; border-radius: 4px;',
    '  box-shadow: 0 1px 4px rgba(0,0,0,.08); opacity: 0; transition: opacity .25s ease; }',
    '.manual-image.is-loaded img { opacity: 1; }',
    '.manual-image-loading { display: flex; align-items: center; justify-content: center;',
    '  min-height: 120px; background: #f5f6f8; border-radius: 4px; color: #999; font-size: 13px; }',
    '.manual-image.is-loaded .manual-image-loading, .manual-image.is-error .manual-image-loading { display: none; }',
    '.manual-image-spinner { width: 20px; height: 20px; margin-right: 10px;',
    '  border: 3px solid #d0d4dc; border-top-color: #3f51b5; border-radius: 50%;',
    '  animation: manual-image-spin .8s linear infinite; }',
    '@keyframes manual-image-spin { to { transform: rotate(360deg); } }',
    '.manual-image-fallback { display: flex; flex-direction: column; align-items: center;',
    '  gap: 6px; min-height: 120px; justify-content: center; background: #f8f9fa;',
    '  border: 1px dashed #cfd4dc; border-radius: 4px; padding: 16px; color: #888; font-size: 13px; }',
    '.manual-image-fallback .manual-image-title { color: #666; font-weight: 500; }',
    '.manual-image-fallback .manual-image-url { max-width: 90%; overflow: hidden;',
    '  text-overflow: ellipsis; white-space: nowrap; color: #aaa; font-size: 11px; }',
    '.manual-image-fallback .manual-image-hint { color: #b0b6bf; font-size: 12px; }',
    '/* 行内模式：与文字混排的图片不换行 */',
    '.manual-image--inline { display: inline-block; margin: 0 .3em; vertical-align: middle; }',
    '.manual-image--inline .manual-image-loading { min-height: 24px; padding: 2px 8px; }',
    '.manual-image--inline .manual-image-spinner { width: 12px; height: 12px; margin-right: 6px; border-width: 2px; }',
    '.manual-image--inline img { box-shadow: none; }',
    '.manual-image--inline .manual-image-fallback { min-height: 0; padding: 6px 10px; font-size: 12px; }'
  ].join('\n');

  function injectStyle() {
    if (document.getElementById(STYLE_ID)) return;
    var s = document.createElement('style');
    s.id = STYLE_ID;
    s.textContent = CSS;
    document.head.appendChild(s);
  }

  /* 只处理正文图片，跳过侧边栏与主题控件里的图标 */
  function isContentImage(img) {
    return !!img.closest('.body, .document, section, [role="main"]') &&
      !img.closest('.wy-nav-side, .wy-breadcrumbs, .rst-versions, .wy-dropdown-menu');
  }

  function escapeHtml(t) {
    return String(t).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  function enhance(img) {
    if (img.dataset.manualImage) return;
    img.dataset.manualImage = '1';
    img.setAttribute('loading', 'lazy');

    var wrap = document.createElement('div');
    /* 行内上下文（段落/表格单元格/列表项等）采用 inline-block 包裹，保持与文字混排 */
    if (img.closest('p, li, dd, dt, td, th, h1, h2, h3, h4, h5, h6')) {
      wrap.classList.add('manual-image--inline');
    }
    wrap.classList.add('manual-image', 'is-loading');
    var loading = document.createElement('div');
    loading.className = 'manual-image-loading';
    loading.innerHTML = '<div class="manual-image-spinner"></div><span>图片加载中…</span>';

    img.parentNode.insertBefore(wrap, img);
    wrap.appendChild(loading);
    wrap.appendChild(img);

    function done() {
      wrap.classList.remove('is-loading');
      wrap.classList.add('is-loaded');
    }

    function fail() {
      wrap.classList.remove('is-loading');
      wrap.classList.add('is-error');
      var alt = img.getAttribute('alt') || '';
      var src = img.getAttribute('src') || '';
      img.remove();
      loading.remove();
      var fb = document.createElement('div');
      fb.className = 'manual-image-fallback';
      fb.innerHTML =
        '<span class="manual-image-title">图片暂时无法显示</span>' +
        (alt ? '<span>' + escapeHtml(alt) + '</span>' : '') +
        '<span class="manual-image-url">' + escapeHtml(src) + '</span>' +
        '<span class="manual-image-hint">外部图片受网络环境或防盗链限制，可在来源页面查看</span>';
      wrap.appendChild(fb);
    }

    if (img.complete) {
      if (img.naturalWidth > 0) { done(); } else { fail(); }
    } else {
      img.addEventListener('load', done);
      img.addEventListener('error', fail);
    }
  }

  function init() {
    injectStyle();
    var imgs = document.querySelectorAll('img');
    for (var i = 0; i < imgs.length; i++) {
      if (isContentImage(imgs[i])) enhance(imgs[i]);
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
