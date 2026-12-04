---
title: Demo · 第 4 章 · 样式与主题
date: 2026-12-01 10:03:00
categories: [Demo]
tags: [Demo, CSS, LESS]
order: 4
---

# 第 4 章 · 样式与主题

所有章节共享同一套主题样式，避免每篇文章重复定义容器。

## 4.1 左右分栏布局

```less
.series-layout {
  display: flex;
  gap: 24px;
  align-items: flex-start;
}

.series-sidebar {
  width: 280px;
  flex: 0 0 280px;
  position: sticky;
  top: 80px;
  max-height: calc(100vh - 100px);
  overflow-y: auto;
}

.series-main {
  flex: 1;
  min-width: 0;
}
```

## 4.2 响应式断点

| 断点 | 行为 |
|:---|:---|
| `≥ 960px` | 左固定 + 右自适应 |
| `< 960px` | 上下堆叠，章节树折叠成可展开面板 |
| `< 640px` | 正文内边距收紧为 18px |

## 4.3 卡片悬停效果

```less
.series-card {
  .transition(.3s);
  &:hover {
    box-shadow: 0 8px 24px rgba(0, 0, 0, 0.14);
    .series-card-head { background: linear-gradient(135deg, @primaryColor, @darkPrimaryColor); }
  }
}
```

悬停时卡片头部出现渐变背景，卡片轻微上浮 + 阴影加深。
