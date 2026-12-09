/**
 * Hexo 操作手册（manuals）目录发现
 * ---------------------------------------------
 * 扫描 source/manuals/<topic>/index.html（Sphinx 构建产物），
 * 将手册元信息注入模板 locals，供 manuals-index 布局渲染总览页。
 *
 * 总览页只展示手册目录（卡片），不展示具体章节内容；
 * 点击卡片进入 /manuals/<topic>/（Sphinx 内容页，新页面展示）。
 */

'use strict';

const path = require('path');
const fs = require('fs');

const MANUALS_DIR = 'manuals';

function scanManuals(baseDir) {
  const dir = path.join(baseDir, 'source', MANUALS_DIR);
  let topics = [];
  try {
    topics = fs.readdirSync(dir, { withFileTypes: true })
      .filter(d => d.isDirectory() && !d.name.startsWith('_'))
      .map(d => d.name);
  } catch (e) {
    return [];
  }

  const manuals = [];
  for (const topic of topics) {
    const indexFile = path.join(dir, topic, 'index.html');
    if (!fs.existsSync(indexFile)) continue; // 未构建的手册不展示

    let title = topic;
    let description = '';
    try {
      const html = fs.readFileSync(indexFile, 'utf8');
      // Sphinx 标题形如 "项目名 — 项目名 1.0.0 文档"，取第一段
      const t = html.match(/<title>([^<]+)<\/title>/i);
      if (t) {
        title = t[1].split('—')[0].trim() || topic;
      }
      const meta = html.match(/<meta name="description" content="([^"]*)"/i);
      if (meta && meta[1].trim()) {
        description = meta[1].trim();
      } else {
        // 取正文第一个普通 <p> 作为简介（跳过带 class 的 caption 等段落）
        const m = html.match(/<p>([\s\S]*?)<\/p>/i);
        if (m) {
          description = m[1].replace(/<[^>]+>/g, '').replace(/\s+/g, ' ').trim().slice(0, 100);
        }
      }
    } catch (e) {
      // 解析失败时回退目录名
    }

    let updated = '';
    try {
      updated = fs.statSync(indexFile).mtime.toISOString().slice(0, 10);
    } catch (e) {}

    manuals.push({
      topic: topic,
      title: title,
      description: description,
      path: '/' + MANUALS_DIR + '/' + topic + '/',
      updated: updated
    });
  }

  return manuals.sort((a, b) => a.topic.localeCompare(b.topic, 'zh-CN'));
}

// template_locals：让 manuals 变量在所有模板中可用（总览页布局使用）
hexo.extend.filter.register('template_locals', function (locals) {
  locals.manuals = scanManuals(hexo.base_dir);
});
