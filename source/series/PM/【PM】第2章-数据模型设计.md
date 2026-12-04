---
title: Demo · 第 2 章 · 数据模型设计
date: 2026-12-01 10:01:00
categories: [Demo]
tags: [Demo, 数据模型]
order: 2
---

# 第 2 章 · 数据模型设计

本章描述系列元数据如何在 Hexo 主题配置里组织，以及 EJS 如何消费。

## 2.1 系列元数据结构

```js
theme.series = [
  {
    slug: 'python',
    name: 'Python',
    description: 'Python 语言进阶与工程化体系',
    count: 11,
    posts: [
      { title: '基础知识', path: '.../1-基础知识/', date: '...' },
      { title: '系统编程', path: '.../2-系统编程/', date: '...' },
      // ...
    ]
  }
]
```

## 2.2 字段说明

- **slug**：URL 安全标识，中文目录名会被保留原字符（GB 路径）
- **posts[].path**：Hexo 生成的绝对路径，配合 `url_for()` 使用
- **order / chapter**：front matter 可选字段，用来控制章节顺序（数字越小越靠前）

## 2.3 排序算法

```js
const sorted = posts.sort((a, b) => {
  const o1 = Number(a.order || a.chapter || 0);
  const o2 = Number(b.order || b.chapter || 0);
  if (o1 && o2 && o1 !== o2) return o1 - o2;
  if (a.date && b.date) return a.date - b.date;
  return 0;
});
```

规则：**有 order/chapter → 按数字升序；否则按日期升序**。
