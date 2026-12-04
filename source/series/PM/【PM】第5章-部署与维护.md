---
title: Demo · 第 5 章 · 部署与维护
date: 2026-12-01 10:04:00
categories: [Demo]
tags: [Demo, 部署, Hexo]
order: 5
---

# 第 5 章 · 部署与维护

## 5.1 本地开发

```bash
# 启动开发服务器（带热更新）
hexo clean && hexo server -p 4000 -l

# 全量构建
hexo generate
```

`-l` 参数启用 **watch 模式**，修改模板和 Markdown 后自动重编译。

## 5.2 新增一个技术专栏

1. 在 `source/_posts/` 下新建子目录（目录名即系列名）
2. 放入带 front matter 的 `.md` 文章
3. 重新 `hexo generate` 或等 watch 模式自动重编译
4. 技术专栏页面自动出现新卡片

**无需手工编辑任何配置文件**——这就是"约定优于配置"。

## 5.3 新增/重排章节

在文章 front matter 里指定 `order` 字段：

```yaml
---
title: 进阶优化技巧
order: 7
---
```

然后重新 generate 即可看到章节顺序变化。
