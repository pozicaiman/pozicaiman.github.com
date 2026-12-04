---
title: Demo · 第 3 章 · 章节树与交互
date: 2026-12-01 10:02:00
categories: [Demo]
tags: [Demo, 交互, 前端]
order: 3
---

# 第 3 章 · 章节树与交互

这是用户最核心的交互场景：**左侧树 → 右侧内容切换**。

## 3.1 交互模式对比

| 模式 | 体验 | 实现复杂度 |
|:---|:---|:---|
| 整页跳转 | 每次刷新、滚动位置重置 | 最低 |
| SPA 局部切换 | 平滑过渡、无刷新 | 中 |
| 标签页切换 | 预加载、最快 | 中高 |

技术专栏选择 **SPA 局部切换** + **URL 同步** 模式：

- 点击章节节点 → fetch 对应路径 HTML
- 抽取 `<article class="post-article">` 片段
- 替换右侧容器
- `history.pushState()` 更新 URL
- 浏览器前进/后退触发 `popstate` 事件 → 重新 fetch 并渲染

## 3.2 核心代码片段

```javascript
async function loadChapter(path) {
  const res = await fetch(path);
  const html = await res.text();
  const parser = new DOMParser();
  const doc = parser.parseFromString(html, 'text/html');

  const article = doc.querySelector('.post-article');
  const title = doc.querySelector('title')?.textContent;

  if (article && title) {
    document.getElementById('series-main').innerHTML = article.outerHTML;
    document.title = title;
    window.history.pushState({ path }, '', path);
    updateActiveNav(path);
  }
}
```

## 3.3 进度高亮

当前阅读章节在左侧章节树中会高亮：

- 背景色：`@primaryColor`（深蓝）
- 文字颜色：白色
- 序号圆标：白底 + 主色圆

滚动当前章节到可视区域中央，让长章节列表也能快速定位。
