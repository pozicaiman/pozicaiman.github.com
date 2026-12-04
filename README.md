# 技术概要

![Hexo](https://img.shields.io/badge/Hexo-8.1.2-blue)
![Theme](https://img.shields.io/badge/theme-indigo-7b68ee)
![Language](https://img.shields.io/badge/lang-zh--CN-red)
![Deploy](https://img.shields.io/badge/deploy-Gitee_Pages-orange)

站点地址：https://pozicaiman.github.io

## 快速开始

前置要求：Node.js ≥ 18、Git。

```bash
# 克隆仓库
git clone https://github.com/pozicaiman/pozicaiman.github.com.git
cd pozicaiman

# 安装依赖
npm install

# 本地预览（默认 http://localhost:4000）
npm run server
```

> **Windows 提示**：PowerShell 5 执行 `npx` 第一次可能触发脚本执行策略提示，允许即可。若端口 4000 被占用，先 `netstat -ano | findstr :4000` 查 PID 再 `taskkill /PID <id> /F`。

## 生成与部署

```bash
# 全量重建（清缓存 + 生成）
npm run clean
npm run build     # 等价于 hexo generate

# 部署到 Gitee Pages
npm run deploy    # 等价于 hexo deploy
```

部署流程由 `_config.yml` 的 `deploy` 段控制，当前配置：

```yaml
deploy:
  type: git
  repo: https://gitee.com/pozicaiman/pozicaiman.git
  branch: master
```

推送后 Gitee Pages 自动构建，约 1 分钟生效。

## 文档体系（核心约定）

本站有两类**物理独立、互不混用**的文档目录：

| 目录 | 定位 | 首页/归档/分类/标签 | 技术专栏 `/series/` |
|---|---|---|---|
| `source/_posts/` | 日常笔记（单篇文章） | ✅ 参与 | ❌ 不参与 |
| `source/series/<系列名>/` | 技术专栏（章节连载） | ❌ 不参与 | ✅ 展示与统计 |

- **`source/_posts/` 是日常笔记目录**：支持用子目录按专题组织，但每一篇都是独立笔记，正常进入首页、归档、分类、标签与时间线。
- **`source/series/` 是专栏目录**：只放“系列 + 章节”的连载文档，只在技术专栏页面展示和统计；`_posts` 下无论嵌套多深都不会计入专栏。
- 专栏系列按 `source/series/` 下的**子目录名**自动识别，目录名即系列名，无需额外注册或配置。
- 专栏文章不会出现在首页、归档、分类、标签中；日常笔记也不会出现在专栏统计中。

## 新增日常笔记

在 `source/_posts/` 下（可继续建子目录）新建 Markdown，front-matter 模板：

```yaml
---
title: 文章标题
date: 2026-09-24 15:00:00
categories: [分类A, 分类B]
tags: [标签1, 标签2]
---

正文……
```

Hexo 每次 generate 会自动重新计算所有分类和标签索引页，**不需要手动维护**：

- `/categories/<分类名>/index.html` — 自动生成
- `/tags/<标签名>/index.html` — 自动生成
- `/categories/`、`/tags/` — 聚合索引，来自 `source/categories/index.md` 和 `source/tags/index.md` 的 layout 路由（见“定制与踩坑”章节）

删除一个文档，它的分类/标签条目自动消失；改 front-matter，下次 generate 自动同步。

## 技术专栏

### 目录结构

```
source/series/
├── index.md                    # 专栏总览页（layout: series-index，缺失时自动补全）
└── <系列名>/                   # 目录名即系列名
    ├── index.md                # 系列详情页（layout: series，缺失时自动补全）
    ├── 第1章-xxx.md
    └── 第2章-xxx.md
```

章节 front-matter：

```yaml
---
title: 第1章 · 项目背景与架构
date: 2026-12-03 10:00:00
order: 1          # 章节序号，越小越靠前；也可用 chapter 字段
categories: [Demo]
tags: [测试]
---
```

排序规则：优先 `order`（或 `chapter`），未配置时按发布日期升序。

### 功能需求

**专栏总览页 `/series/`**

- 以树形结构展示全部系列，**默认闭合**
- 点击行空白处展开/折叠章节列表；点击系列标题文字进入系列详情页
- 每个系列显示章节数量统计

**系列详情页 `/series/<系列名>/`**

- 左侧章节树，点击章节在右侧异步加载正文，URL 同步，**全程单页无整页刷新**
- 支持多系列切换（下拉框）
- 上一章 / 下一章导航根据当前章节位置**动态计算**，首尾章节显示禁用态
- 加载遮罩带超时与异常兜底，任何失败场景都不会卡死页面

**统计实时性**

- 每次生成前重新扫描 `source/series/`，与 Post 模型同步新增、修改、删除的章节
- 开发模式（`hexo server`）下保存/删除章节文件后统计自动更新，**无需重启服务**
- 按文件 mtime 增量同步，并自动清理历史重复/失效记录
- 统计只读取 `source/series/`，`source/_posts/` 不计入任何专栏数量

### 实现位置

| 位置 | 作用 |
|---|---|
| `scripts/series.js` | 章节扫描与实时同步、系列 `index.md` 自动补全、`theme.series` 元数据注入、`is_series_post` 隔离判断 |
| `themes/indigo/layout/series-index.ejs` | 专栏总览页（树形统计） |
| `themes/indigo/layout/series.ejs` | 系列详情页（章节树 + SPA 切换 + 上下章导航） |
| `themes/indigo/source/css/_partial/series.less` | 专栏页面样式 |

## 目录结构速查

```
.
├── _config.yml                      # Hexo 站点级配置（URL、theme、deploy 等）
├── package.json                     # Hexo 8.1.2 + 生成器依赖
├── scripts/
│   ├── protect-math.js              # 自定义 filter：LaTeX 公式保护
│   └── series.js                    # 技术专栏：加载、同步、隔离、元数据注入
├── source/
│   ├── _posts/                      # 日常笔记（可建子目录，参与首页/归档/分类/标签）
│   ├── series/                      # 技术专栏（<系列名>/章节.md，只在 /series/ 展示）
│   ├── categories/index.md          # 分类聚合索引页（layout: categories）
│   └── tags/index.md                # 标签聚合索引页（layout: tags）
└── themes/
    └── indigo/
        ├── layout/series.ejs        # 系列详情页
        ├── layout/series-index.ejs  # 专栏总览页
        ├── source/css/_partial/series.less
        └── source/js/main.js        # 已定制 TOC 中文 slug 兼容
```

## 定制与踩坑

> [!WARNING]
> 以下各项是本项目**独有的定制**，不是 Hexo/indigo 开箱即用的行为。clone 下来的新环境如果跑不起来，**先看这里**。

### 1. LaTeX 公式保护

| | |
|---|---|
| **位置** | `scripts/protect-math.js` |
| **做了什么** | `before_post_render` 把 `$...$` / `$$...$$` 整段替换成 `@@MJX:<hex>:@@` 无状态占位符，`after_post_render` 再解回 |
| **为什么** | Hexo 的 `hexo-renderer-marked` 遵循 CommonMark，会吞掉公式里的 `\{` `\}` `\;` `\_` 等反斜杠（如 `$\{x\}$` → `${x}$`），MathJax 收到的是残缺 LaTeX |
| **调试** | generate 时控制台会打印 `[protect] _posts/DL.md tokens=20`，如果有残留 token 会打印 `[restore] ... left_tokens=N` |

### 2. TOC 中文 slug 兼容

| | |
|---|---|
| **位置** | `themes/indigo/source/js/main.js` + 压缩后的 `main.min.js` |
| **做了什么** | 新增 `tocAnchorById(id)` 辅助函数，把标题 id 做 `encodeURIComponent` 编码后再去匹配 TOC href；三处 anchor 查找加 null-safety 跳过 |
| **为什么** | Hexo 渲染 TOC 时把中文 slug URL encode（如 `#1-%E5%BC%95%E8%A8%80...`），main.js 用未编码的原始中文 ID 去拼 `querySelector('a[href="#..."]')` → 匹配不上返回 `null` → `.parentNode` 崩溃 → 后续 `load` / `DOMContentLoaded` 监听器都没注册 → `#loading` 遮罩永远不消失 |

### 3. categories / tags 索引页 layout 路由

| | |
|---|---|
| **位置** | `source/categories/index.md`、`source/tags/index.md` 的 front-matter |
| **做了什么** | 写 `layout: categories` / `layout: tags`（不是 `type:` 字段） |
| **为什么** | `type: "categories"` 只是自定义元数据，Hexo **不会**用它选 layout；没设 layout 就走 `default_layout: page`，渲染成空壳 `page-article`，整个分类列表不出现 |

### 4. db.json stale 缓存

| | |
|---|---|
| **位置** | 全局 |
| **做了什么** | 遇到 front-matter 改了但页面没更新的情况，先 `hexo clean` 再 generate |
| **为什么** | `hexo server` 模式会写 `db.json` 持久化缓存，改完 front-matter 后可能仍返回旧 HTML。本项目首次迁移到 indigo 主题时 DL 页公式被修复后 server 仍返回旧破损版本，就是 stale cache 在作怪 |

### 5. 专栏章节必须在 `before_generate` 注入

| | |
|---|---|
| **位置** | `scripts/series.js` |
| **做了什么** | 用 priority 5 的 `before_generate` 过滤器扫描 `source/series/` 并同步 Post 模型 |
| **为什么** | `after_init` 只在进程启动时执行一次；`hexo server` 监听文件变化触发的重新生成不会再次执行，导致新增/删除章节后统计不更新。必须放到每次生成都会执行的 `before_generate` |

### 6. 专栏章节内容写入 `_content` 而不是 `content`

| | |
|---|---|
| **位置** | `scripts/series.js` 的 `buildSeriesPostData` |
| **做了什么** | 章节 Markdown 写入 `_content`，交给 Hexo 的渲染流程 |
| **为什么** | Hexo 的 `render_post` 只渲染 `content` 为空的文章；手动把 Markdown 塞进 `content` 会被跳过渲染，章节正文显示为空 |

### 7. 专栏统计只认 `source/series/`

| | |
|---|---|
| **位置** | `themes/indigo/layout/series-index.ejs`、`series.ejs`、`scripts/series.js` |
| **做了什么** | 只按 `series/<系列名>/` 分组统计，移除旧版把 `_posts/<子目录>` 当系列的兼容分支；`is_series_post` 也只判断 `series/` 前缀 |
| **为什么** | `_posts` 是日常笔记目录，子目录只是分类组织方式，不应计入专栏数量，也不应被当作专栏文章从首页/归档中过滤掉 |

### 8. 专栏页面交互兜底

| | |
|---|---|
| **位置** | `themes/indigo/layout/series.ejs`、`themes/indigo/source/css/_partial/series.less` |
| **做了什么** | ① 系列导航必须放在 SPA 正文替换区域之外；② 上下章按钮根据当前索引动态计算，不能硬编码首尾；③ 带 `[hidden]` 的元素显式声明 `display: none !important`；④ 章节加载加 try-catch + 10 秒超时兜底，异常时回退整页跳转 |
| **为什么** | 否则会被动态内容清除、首尾导航错乱、遮罩无法隐藏，最终导致专栏无法正常阅读 |

## License

MIT
