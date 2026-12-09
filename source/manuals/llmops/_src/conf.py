# -*- coding: utf-8 -*-
"""llmops —— Sphinx 配置（由 tools/md2manual.py 生成）。"""

project = 'llmops'
author = 'CaiJianfeng'
copyright = '2026, CaiJianfeng'
release = '1.0.0'

language = 'zh_CN'
root_doc = 'index'
extensions = ['sphinx.ext.autosectionlabel']
autosectionlabel_prefix_document = True

exclude_patterns = ['_build', 'Thumbs.db', '.DS_Store']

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
html_baseurl = 'https://pozicaiman.github.io/manuals/llmops/'
