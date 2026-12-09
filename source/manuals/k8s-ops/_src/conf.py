# -*- coding: utf-8 -*-
"""Kubernetes 集群运维操作手册 —— Sphinx 配置。"""

project = 'Kubernetes 集群运维操作手册'
author = 'CaiJianfeng'
copyright = '2026, CaiJianfeng'
release = '1.0.0'

language = 'zh_CN'
root_doc = 'index'
extensions = []

exclude_patterns = ['_build', 'Thumbs.db', '.DS_Store']

# Read the Docs 主题
html_theme = 'sphinx_rtd_theme'
html_theme_options = {
    'collapse_navigation': False,
    'sticky_navigation': True,
    'navigation_depth': 3,
    'includehidden': True,
    'titles_only': False,
}

html_static_path = ['../../../../tools/sphinx_assets']
html_js_files = ['image-loader.js']
html_copy_source = False
html_show_sourcelink = False
html_last_updated_fmt = '%Y-%m-%d'
# 产物最终由 Hexo 发布到该路径
html_baseurl = 'https://pozicaiman.github.io/manuals/k8s-ops/'
