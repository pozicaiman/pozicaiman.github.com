/**
 * Hexo 技术专栏独立目录方案
 * ---------------------------------------------
 * 目录结构（物理隔离）：
 *   source/_posts/xxx.md        → 笔记 / 博客文章（有时间线，参与首页/归档/分类）
 *   source/series/<slug>/xxx.md → 专栏章节（独立文档，只在 /series/ 展示）
 *   source/series/<slug>/index.md → 系列 Page（layout=series，自动生成）
 *   source/series/index.md        → 总览 Page（layout=series-index）
 *
 * 注意：每次生成（含 hexo server 监听刷新）都会在 before_generate 中重新扫描
 * source/series/ 并与 Post 模型同步，保证新增/删除/修改章节后统计实时更新。
 */

'use strict';

const path = require('path');
const fs = require('fs');
const fm = require('hexo-front-matter');

const SERIES_DIR = 'series';

// source → 文件 mtimeMs，用于判断章节是否需要重新加载
const seriesFileCache = new Map();

// ---- 注册 EJS helper：判断是否为专栏文章 ----
// 专栏章节只存在于 source/series/<slug>/，_posts 下的文章均为日常笔记
hexo.extend.helper.register('is_series_post', function(post) {
  if (!post || !post.source) return false;
  return String(post.source).startsWith(SERIES_DIR + '/');
});

function slugify(name) {
  return String(name)
    .toLowerCase()
    .replace(/[\s_]+/g, '-')
    .replace(/[^\w\u4e00-\u9fa5-]/g, '')
    .slice(0, 60);
}

// ---- 扫描 source/series/<slug>/*.md，返回 source → 文件信息 ----
function collectSeriesFiles() {
  const seriesRoot = path.join(hexo.source_dir, SERIES_DIR);
  const files = new Map();
  if (!fs.existsSync(seriesRoot)) return files;

  fs.readdirSync(seriesRoot).forEach(function(slug) {
    const dirPath = path.join(seriesRoot, slug);
    if (!fs.statSync(dirPath).isDirectory()) return;

    fs.readdirSync(dirPath).forEach(function(mdFile) {
      if (!mdFile.endsWith('.md') || mdFile === 'index.md') return;
      const filePath = path.join(dirPath, mdFile);
      try {
        const stat = fs.statSync(filePath);
        files.set(SERIES_DIR + '/' + slug + '/' + mdFile, {
          filePath: filePath,
          mtimeMs: stat.mtimeMs,
          birthtime: stat.birthtime,
        });
      } catch (err) {
        console.error('[series] 读取 %s 失败: %s', mdFile, err.message);
      }
    });
  });

  return files;
}

// ---- 由 Markdown 文件构造 Post 数据 ----
function buildSeriesPostData(source, fileInfo) {
  const raw = fs.readFileSync(fileInfo.filePath, 'utf-8');
  const parsed = fm.parse(raw);
  const data = parsed.data || {};
  const content = parsed._content || parsed.content || '';
  const basename = path.basename(fileInfo.filePath, '.md');

  const postData = {
    source: source,
    slug: basename,
    title: data.title || basename,
    date: data.date ? new Date(data.date) : fileInfo.birthtime,
    updated: data.updated ? new Date(data.updated) : undefined,
    _content: content,
    // 章节页直接使用系列布局，保证任何章节 URL 都带左侧章节树并支持单页切换
    layout: data.layout || 'series',
    series: source.split('/')[1],
    order: data.order || data.chapter,
    chapter: data.chapter,
    comments: data.comments !== undefined ? data.comments : true,
    mathjax: data.mathjax !== undefined ? data.mathjax : true,
    mermaid: data.mermaid !== undefined ? data.mermaid : true,
    hide: data.hide || false,
    published: data.published !== undefined ? data.published : true,
  };

  const tags = data.tags ? (Array.isArray(data.tags) ? data.tags : [data.tags]) : [];
  const categories = data.categories
    ? (Array.isArray(data.categories) ? data.categories : [data.categories])
    : [];

  return { postData: postData, tags: tags, categories: categories };
}

// ---- 确保每个系列目录都有 index.md ----
function ensureSeriesPages() {
  const seriesRoot = path.join(hexo.source_dir, SERIES_DIR);
  if (!fs.existsSync(seriesRoot)) fs.mkdirSync(seriesRoot, { recursive: true });

  const now = new Date().toISOString();

  const indexPath = path.join(seriesRoot, 'index.md');
  if (!fs.existsSync(indexPath)) {
    const indexMd = [
      '---',
      'title: 技术专栏',
      'date: ' + now,
      'layout: series-index',
      '---',
      '',
      '收录本博客全部技术专题，按领域分类浏览章节。',
      '',
    ].join('\n');
    fs.writeFileSync(indexPath, indexMd, 'utf-8');
  }

  let createdCount = 0;
  fs.readdirSync(seriesRoot).forEach(function(entry) {
    const full = path.join(seriesRoot, entry);
    if (!fs.statSync(full).isDirectory()) return;
    if (entry === SERIES_DIR) return;
    const indexMd = path.join(full, 'index.md');
    if (!fs.existsSync(indexMd)) {
      const md = [
        '---',
        'title: ' + entry,
        'date: ' + now,
        'layout: series',
        'series: ' + slugify(entry),
        '---',
        '',
        '「' + entry + '」系列。',
        '',
      ].join('\n');
      fs.writeFileSync(indexMd, md, 'utf-8');
      createdCount++;
    }
  });

  if (createdCount > 0) {
    console.log('[series] 补全 %d 个缺失的系列 Page (source/series/<slug>/index.md)', createdCount);
  }
}

ensureSeriesPages();

// ---- 与文件系统同步 Post 模型（新增 / 修改 / 删除） ----
function syncSeriesPosts() {
  const Post = hexo.model('Post');
  if (!Post) return Promise.resolve();

  const files = collectSeriesFiles();
  const tasks = [];
  let added = 0;
  let updated = 0;
  let removed = 0;

  // 删除已不存在的章节
  Post.toArray().forEach(function(doc) {
    const src = String(doc.source || '');
    if (!src.startsWith(SERIES_DIR + '/')) return;
    if (files.has(src)) return;
    tasks.push(Promise.resolve(doc.remove()).then(function() {
      seriesFileCache.delete(src);
      removed++;
    }));
  });

  // 新增 / 更新章节
  files.forEach(function(fileInfo, source) {
    const existingList = Post.find({ source: source }).toArray();
    // 已同步且无重复时跳过
    if (existingList.length === 1 && seriesFileCache.get(source) === fileInfo.mtimeMs) return;

    let built;
    try {
      built = buildSeriesPostData(source, fileInfo);
    } catch (err) {
      console.error('[series] 解析 %s 失败: %s', source, err.message);
      return;
    }

    const hadExisting = existingList.length > 0;
    // 先移除该 source 下的全部旧记录（含历史重复数据），再插入新记录
    const action = Promise.all(existingList.map(function(doc) {
      return Promise.resolve(doc.remove());
    }));
    tasks.push(action.then(function() {
      // warehouse 的 insert 返回 Promise<Document>
      return Post.insert(built.postData).then(function(post) {
        post.is_series = true;
        post.series_slug = source.split('/')[1];
        return Promise.all([
          post.setTags(built.tags),
          post.setCategories(built.categories),
        ]);
      });
    }).then(function() {
      seriesFileCache.set(source, fileInfo.mtimeMs);
      if (hadExisting) updated++;
      else added++;
    }).catch(function(err) {
      console.error('[series] 同步 %s 失败: %s', source, err.message);
    }));
  });

  if (!tasks.length) return Promise.resolve();

  return Promise.all(tasks).then(function() {
    if (added || updated || removed) {
      console.log('[series] 章节同步：新增 %d，更新 %d，删除 %d', added, updated, removed);
    }
  });
}

// ---- 1. 每次生成前同步专栏章节（priority 5：先于正文渲染与元数据注入） ----
hexo.extend.filter.register('before_generate', function() {
  return syncSeriesPosts();
}, 5);

// ---- 2. before_generate 注入 theme.series 配置供 EJS 使用 ----
hexo.extend.filter.register('before_generate', function() {
  const site = hexo.locals.get('site');
  if (!site || !site.posts) return;

  const seriesRoot = path.join(hexo.source_dir, SERIES_DIR);
  let seriesDirs = [];
  try {
    if (fs.existsSync(seriesRoot)) {
      seriesDirs = fs.readdirSync(seriesRoot).filter(function(name) {
        const full = path.join(seriesRoot, name);
        return fs.statSync(full).isDirectory();
      });
    }
  } catch (_) {}

  const seriesMeta = seriesDirs.map(function(slug) {
    const dirPath = path.join(seriesRoot, slug);
    const mdPath = path.join(dirPath, 'index.md');
    let title = slug, description = '';
    try {
      const content = fs.readFileSync(mdPath, 'utf-8');
      const tm = content.match(/title:\s*(.+)/);
      const dm = content.match(/description:\s*(.+)/);
      if (tm) title = tm[1].trim();
      if (dm) description = dm[1].trim();
    } catch (_) {}

    const posts = site.posts.filter(function(post) {
      return String(post.source || '').startsWith(SERIES_DIR + '/' + slug + '/');
    }).sort(function(p1, p2) {
      const o1 = Number(p1.order || p1.chapter || 0);
      const o2 = Number(p2.order || p2.chapter || 0);
      if (o1 && o2 && o1 !== o2) return o1 - o2;
      if (p1.date && p2.date) return p1.date - p2.date;
      return 0;
    });

    return {
      slug: slug,
      name: title,
      description: description,
      count: posts.length,
      posts: posts.map(function(p) {
        return {
          title: p.title,
          path: p.path,
          date: p.date ? p.date.format('YYYY-MM-DD') : '',
          excerpt: p.excerpt || '',
        };
      }),
    };
  });

  if (!hexo.theme.config) hexo.theme.config = {};
  hexo.theme.config.series = seriesMeta.sort(function(a, b) {
    return a.name.localeCompare(b.name, 'zh-CN');
  });
  hexo.theme.config.series_index = {};
  seriesMeta.forEach(function(s) {
    hexo.theme.config.series_index[s.slug] = s.name;
  });

  console.log('[series] theme.series 已注入，共 %d 个系列', seriesMeta.length);
});

// ---- 3. 覆盖首页/归档生成器：分页前剔除专栏章节，避免首屏被专栏占满 ----
const pagination = require('hexo-pagination');

function visiblePostArray(posts) {
  return posts.toArray().filter(function(post) {
    return !String(post.source || '').startsWith(SERIES_DIR + '/');
  });
}

hexo.extend.generator.register('index', function(locals) {
  const config = this.config;
  const indexConfig = config.index_generator || {};
  const Query = this.model('Post').Query;
  const posts = new Query(visiblePostArray(locals.posts));

  posts.sort(indexConfig.order_by || '-date');
  posts.data.sort(function(a, b) {
    return (b.sticky || 0) - (a.sticky || 0);
  });

  const paginationDir = indexConfig.pagination_dir || config.pagination_dir || 'page';
  const basePath = indexConfig.path || '';

  return pagination(basePath, posts, {
    perPage: indexConfig.per_page,
    layout: indexConfig.layout || ['index', 'archive'],
    format: paginationDir + '/%d/',
    data: { __index: true }
  });
});

hexo.extend.generator.register('archive', function(locals) {
  const config = this.config;
  const archiveConfig = config.archive_generator || {};
  const paginationDir = config.pagination_dir || 'page';
  const Query = this.model('Post').Query;
  const allPosts = new Query(visiblePostArray(locals.posts));

  allPosts.sort(archiveConfig.order_by || '-date');

  const perPage = archiveConfig.per_page;
  const result = [];
  if (!allPosts.length) return result;

  let archiveDir = config.archive_dir || 'archives';
  if (archiveDir[archiveDir.length - 1] !== '/') archiveDir += '/';

  function pad2(num) {
    return num.toString().padStart(2, '0');
  }

  function generate(pathname, posts, options) {
    options = options || {};
    options.archive = true;
    result.push.apply(result, pagination(pathname, posts, {
      perPage: perPage,
      layout: ['archive', 'index'],
      format: paginationDir + '/%d/',
      data: options
    }));
  }

  generate(archiveDir, allPosts);

  if (!archiveConfig.yearly) return result;

  // 按年/月/日组织（专栏章节已在前面剔除）
  const postsByYear = {};
  allPosts.forEach(function(post) {
    const date = post.date;
    const year = date.year();
    const month = date.month() + 1;

    if (!postsByYear[year]) {
      postsByYear[year] = Array.from({ length: 13 }, function() { return []; });
    }
    postsByYear[year][0].push(post);
    postsByYear[year][month].push(post);

    if (archiveConfig.daily) {
      const day = date.date();
      if (!postsByYear[year][month].day) postsByYear[year][month].day = {};
      (postsByYear[year][month].day[day] || (postsByYear[year][month].day[day] = [])).push(post);
    }
  });

  Object.keys(postsByYear).forEach(function(yearKey) {
    const year = +yearKey;
    const data = postsByYear[yearKey];
    const url = archiveDir + year + '/';
    if (!data[0].length) return;

    generate(url, new Query(data[0]), { year: year });

    if (!archiveConfig.monthly && !archiveConfig.daily) return;

    for (let month = 1; month <= 12; month++) {
      const monthData = data[month];
      if (!monthData.length) continue;

      if (archiveConfig.monthly) {
        generate(url + pad2(month) + '/', new Query(monthData), {
          year: year,
          month: month
        });
      }

      if (!archiveConfig.daily) continue;

      for (let day = 1; day <= 31; day++) {
        const dayData = monthData.day && monthData.day[day];
        if (!dayData || !dayData.length) continue;
        generate(url + pad2(month) + '/' + pad2(day) + '/', new Query(dayData), {
          year: year,
          month: month,
          day: day
        });
      }
    }
  });

  return result;
});
