#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Markdown → Sphinx 手册源码 自动转换与校验工具。

子命令：
    init    <topic>                 初始化标准 Sphinx 工程骨架（conf.py + index.rst）
    check   <md...>                 校验 Markdown，输出错误/警告与修正建议（不写文件）
    convert <topic> <md|目录>       校验并转换为 RST，复制图片，重建 index.rst
    build   <topic>                 Sphinx 编译 + hexo generate
    all     <topic> <md|目录>       一键流水线：init → convert → build

约定：
    - Sphinx 源：source/manuals/<topic>/_src/
    - 构建产物：source/manuals/<topic>/（随站点发布到 /manuals/<topic>/）
    - 总览页入口由 scripts/manuals.js 自动发现，无需手工登记
"""

import argparse
import hashlib
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE_DIR = ROOT / 'source'
MANUALS_DIR = SOURCE_DIR / 'manuals'
TOOLS_DIR = ROOT / 'tools'

# ---------------------------------------------------------------------------
# 常量
# ---------------------------------------------------------------------------

# Pygments 常用 lexer 白名单；白名单外一律按 text 处理，避免编译告警
KNOWN_LEXERS = {
    'python', 'py', 'javascript', 'js', 'typescript', 'ts', 'bash', 'sh',
    'shell', 'yaml', 'yml', 'json', 'sql', 'go', 'java', 'c', 'cpp',
    'rust', 'html', 'css', 'xml', 'ini', 'toml', 'diff', 'http', 'rst',
    'text', 'console', 'powershell', 'ps1', 'dockerfile', 'makefile',
    'protobuf', 'nginx', 'apache',
}
LANG_ALIAS = {'py': 'python', 'js': 'javascript', 'ts': 'typescript',
              'sh': 'bash', 'shell': 'bash', 'yml': 'yaml', 'ps1': 'powershell'}

# RST 下划线层级：md H1..H6 → RST =, -, ~, ^, +, "
SECTION_CHARS = ['=', '-', '~', '^', '+', '"']

HEADING_RE = re.compile(r'^(#{1,6})\s+(.*?)\s*#*\s*$')
FENCE_RE = re.compile(r'^( {0,12})(```+|~~~+)\s*([\w#+.\-]*)\s*$')
SETEXT_EQ_RE = re.compile(r'^ {0,3}=+\s*$')
SETEXT_DASH_RE = re.compile(r'^ {0,3}-+\s*$')
HR_RE = re.compile(r'^ {0,3}([-*_=])\1{2,}\s*$')
LIST_RE = re.compile(r'^(\s*)([-*+])\s+(.*)$')
OLIST_RE = re.compile(r'^(\s*)(\d+)[.)]\s+(.*)$')
QUOTE_RE = re.compile(r'^\s*((?:>\s?)+)(.*)$')
LINK_RE = re.compile(r'\[([^\]]*)\]\(([^)\s]+)(?:\s+"[^"]*")?\)')
IMAGE_RE = re.compile(r'!\[([^\]]*)\]\(([^)\s]+)(?:\s+"[^"]*")?\)')
REF_LINK_RE = re.compile(r'\[([^\]]+)\]\[([^\]]*)\]')
REF_DEF_RE = re.compile(r'^ {0,3}\[([^\]]+)\]:\s*(\S+)')
TABLE_SEP_RE = re.compile(r'^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$')
CODE_SPAN_RE = re.compile(r'`([^`]+)`')


class Issue:
    def __init__(self, level, line, msg, fix):
        self.level = level      # 'ERROR' / 'WARN'
        self.line = line        # 行号或 '-'
        self.msg = msg
        self.fix = fix

    def __str__(self):
        return '[%-5s] L%-4s %s\n         建议: %s' % (self.level, self.line, self.msg, self.fix)


# ---------------------------------------------------------------------------
# 校验（check）
# ---------------------------------------------------------------------------

def validate_md(md_path: Path):
    """内置格式校验规则，返回 Issue 列表。"""
    issues = []
    try:
        lines = md_path.read_text(encoding='utf-8').splitlines()
    except UnicodeDecodeError:
        issues.append(Issue('ERROR', '-', '文件不是 UTF-8 编码', '将文件另存为 UTF-8 后重试'))
        return issues

    text = '\n'.join(lines)
    text, _fm = strip_front_matter(text)
    lines = text.splitlines()

    in_code = False
    fence_char = ''
    prev_heading_level = 0
    h1_count = 0
    headings_seen = {}
    ref_defs = {m.group(1): m.group(2)
                for m in (REF_DEF_RE.match(l) for l in lines) if m}
    warned_lines = 0

    for i, line in enumerate(lines, 1):
        stripped = line.strip()

        fm = FENCE_RE.match(line)
        if fm:
            char = fm.group(2)[:1]
            if not in_code:
                in_code, fence_char = True, char
                if not fm.group(3).strip():
                    issues.append(Issue('WARN', i, '代码块缺少语言标注',
                                        '补齐语言标签，如 ```python / ```bash，否则按纯文本渲染'))
                    if fm.group(3).strip().lower() == 'mermaid':
                        issues.append(Issue('WARN', i, 'mermaid 图 Sphinx 原生不支持',
                                            '改为图片导出，或移到博客文章（Hexo 支持客户端渲染）'))
                elif normalize_lang(fm.group(3)) not in KNOWN_LEXERS:
                    issues.append(Issue('WARN', i, '代码块语言 %r 不在支持列表' % fm.group(3),
                                        '改用支持的 lexer，如 python/bash/yaml/json/go/sql'))
            elif char == fence_char:
                in_code = False
            continue

        if in_code:
            continue

        m = HEADING_RE.match(line)
        if m:
            level = len(m.group(1))
            title = re.sub(r'[*`]', '', m.group(2)).strip()
            if level == 1:
                h1_count += 1
                if h1_count > 1:
                    issues.append(Issue('ERROR', i, '文档出现第 %d 个 H1 标题' % h1_count,
                                        '每个文档只保留一个 H1，其余降级为 H2'))
            if prev_heading_level and level > prev_heading_level + 1:
                issues.append(Issue('ERROR', i, '标题层级跳跃（H%d → H%d）' % (prev_heading_level, level),
                                    '补齐中间层级，或将该标题改为 H%d' % (prev_heading_level + 1)))
            if title in headings_seen:
                issues.append(Issue('WARN', i, '标题重复：%r（锚点链接将产生歧义）' % title,
                                    '调整标题措辞使其唯一'))
            headings_seen[title] = i
            prev_heading_level = level
            continue

        for rm in REF_LINK_RE.finditer(line):
            ref = rm.group(2) or rm.group(1)
            if ref not in ref_defs:
                issues.append(Issue('ERROR', i, '引用式链接 [%s] 缺少定义' % ref,
                                    '在文档末尾补充定义行 [%s]: https://...' % ref))

        for lm in LINK_RE.finditer(line):
            url, txt = lm.group(2), lm.group(1)
            if not txt.strip():
                issues.append(Issue('WARN', i, '链接文字为空 [](%s)' % url,
                                    '补写链接文字，便于无障碍阅读与搜索引擎索引'))
            if url.endswith('.md') or '.md#' in url:
                # 同目录 md 文件若存在则后续转换处理，这里不校验存在性
                continue

        for im in IMAGE_RE.finditer(line):
            src = im.group(2)
            if src.startswith(('http://', 'https://')):
                continue
            resolved = resolve_image_path(md_path, src)
            if not resolved or not resolved.exists():
                issues.append(Issue('ERROR', i, '图片不存在：%s' % src,
                                    '修正相对路径，或将图片放到 Markdown 同目录'))

        if stripped.startswith('|') and stripped.endswith('|') and len(stripped) > 1:
            cells = [c for c in stripped.strip('|').split('|')]
            if i < len(lines) and TABLE_SEP_RE.match(lines[i]):
                issues.append(Issue('WARN', i, '检测到表格，列数一致性将在转换阶段校验', ''))

        if re.search(r'<[a-zA-Z/][^>]*>', stripped) and not stripped.startswith(('http://', 'https://')):
            issues.append(Issue('WARN', i, '包含内联 HTML 标签（RST 转换保真度低）',
                                '改用 Markdown 语法表达，或移到博客文章'))

        if line != line.rstrip() and warned_lines < 5:
            issues.append(Issue('WARN', i, '行尾多余空白', '删除行尾空格（编辑器保存时自动去除）'))
            warned_lines += 1

    if in_code:
        issues.append(Issue('ERROR', '-', '代码块围栏未闭合',
                            '检查 ``` 数量是否成对，确认最后一块代码有结束围栏'))
    if not headings_seen:
        issues.append(Issue('WARN', '-', '文档没有任何标题', '至少添加一个 H1 作为文档标题'))
    return issues


def report(md_path: Path, issues, quiet_clean=False):
    print('== 检查 %s ==' % md_path)
    if not issues:
        if not quiet_clean:
            print('   通过，未发现问题')
        return 0, 0
    err = warn = 0
    for it in issues:
        print('   ' + str(it))
        if it.level == 'ERROR':
            err += 1
        else:
            warn += 1
    print('   合计：%d 个错误，%d 个警告' % (err, warn))
    return err, warn


# ---------------------------------------------------------------------------
# 转换（convert）
# ---------------------------------------------------------------------------

def strip_front_matter(text):
    m = re.match(r'^---\s*\n(.*?)\n---\s*\n?', text, re.DOTALL)
    if not m:
        return text, {}
    meta = {}
    for line in m.group(1).splitlines():
        km = re.match(r'^(\w[\w-]*):\s*(.*)$', line)
        if km:
            meta[km.group(1)] = km.group(2).strip().strip('"\'')
    return text[m.end():], meta


def normalize_lang(lang):
    lang = (lang or '').strip().lower()
    return LANG_ALIAS.get(lang, lang)


def slugify(stem, used=None):
    slug = re.sub(r'[^a-z0-9_-]+', '-', stem.lower()).strip('-') or ''
    slug = re.sub(r'-{2,}', '-', slug)
    if not slug:
        slug = 'doc'
    if used is not None:
        base, n = slug, 2
        while slug in used:
            slug = '%s-%d' % (base, n)
            n += 1
        used.add(slug)
    return slug


def anchor_slug(s):
    return re.sub(r'[\s]+', '-', s.strip().lower())


def split_md_row(line):
    """拆分 GFM 表格行：只按未转义的 | 分列，\\| 还原为字面竖线。"""
    body = line.strip().strip('|')
    cells = re.split(r'(?<!\\)\|', body)
    return [c.replace('\\|', '|').strip() for c in cells]


def resolve_image_path(md_path: Path, src: str):
    if src.startswith('/'):
        return SOURCE_DIR / src.lstrip('/')
    return (md_path.parent / src.split('#')[0]).resolve()


def collect_headings(text):
    """解析 md 标题（跳过代码块），返回按文档顺序的标题文本列表。"""
    out = []
    in_code = False
    fence_char = ''
    for line in text.splitlines():
        fm = FENCE_RE.match(line)
        if fm:
            char = fm.group(2)[:1]
            if not in_code:
                in_code, fence_char = True, char
            elif char == fence_char:
                in_code = False
            continue
        if in_code:
            continue
        m = HEADING_RE.match(line)
        if m:
            out.append(re.sub(r'[*`]', '', m.group(2)).strip())
    return out


def inline_to_rst(s, docname, anchor_map, md_path, topic_src, images, issues, line_no):
    """行内元素转换：图片（外部/本地均支持行内渲染）、链接、代码片段、强调。"""
    # 代码片段先摘出，避免其中的链接语法被误转换
    spans = []
    def _stash(m):
        content = m.group(1)
        spans.append(content)
        return '\x00%d\x00' % (len(spans) - 1)
    s = CODE_SPAN_RE.sub(_stash, s)

    def _register_subst(alt, src):
        """注册行内图片 substitution，文档末尾统一定义。"""
        lst = images.setdefault('_subst__' + docname, [])
        name = 'img%d' % len(lst)
        lst.append((name, alt, src))
        return '|%s|' % name

    def _image(m):
        alt, src = m.group(1), m.group(2)
        if src.startswith(('http://', 'https://')):
            return _register_subst(alt or '图片', src)
        rst_path = copy_image(md_path, src, topic_src, images, issues)
        if not rst_path:
            return alt or '*图*'
        return _register_subst(alt or '', rst_path)

    s = IMAGE_RE.sub(_image, s)

    def _link(m):
        txt, url = m.group(1), m.group(2)
        txt = txt.replace('`', "'")
        if url.startswith(('http://', 'https://', 'mailto:')):
            return '`%s <%s>`_' % (txt, url)
        if url.startswith('#'):
            return _anchor_link(txt, url[1:], docname)
        if url.endswith('.md') or '.md#' in url:
            target, _, anchor = url.partition('#')
            target_doc = slugify(Path(target).stem)
            if anchor:
                return _anchor_link(txt, anchor, target_doc)
            return ':doc:`%s <%s>`' % (txt, target_doc)
        issues.append(Issue('WARN', line_no, '未识别的链接地址 %r，按普通外链输出' % url,
                            '确认链接格式：http(s)://、同目录 xxx.md、或 #锚点'))
        return '`%s <%s>`_' % (txt, url)

    def _anchor_link(txt, anchor, target_doc):
        labels = anchor_map.get(target_doc, set())
        target_title = anchor if anchor in labels else None
        if not target_title:
            for t in labels:
                if anchor_slug(t) == anchor_slug(anchor):
                    target_title = t
                    break
        if target_title:
            return ':ref:`%s <%s:%s>`' % (txt, target_doc, target_title)
        issues.append(Issue('WARN', line_no,
                            '锚点 #%s 在 %s 中不存在，已降级为文档链接' % (anchor, target_doc),
                            '核对目标文档的标题文字，锚点与标题文本一致'))
        if target_doc != docname:
            return ':doc:`%s <%s>`' % (txt, target_doc)
        return txt

    s = LINK_RE.sub(_link, s)

    # 还原代码片段（反引号成对时保持单反引号，含反引号时用双）
    def _restore(m):
        content = spans[int(m.group(1))]
        if '`' in content:
            pad = ' ' if content.endswith('`') else ''
            return '`` %s%s``' % (content, pad)
        return '`%s`' % content
    s = re.sub(r'\x00(\d+)\x00', _restore, s)
    return s


def md_to_rst(md_path: Path, docname: str, anchor_map, topic_src: Path, images: dict, issues):
    """核心转换：Markdown 行序列 → RST 块序列。"""
    text = md_path.read_text(encoding='utf-8')
    text, _fm = strip_front_matter(text)
    raw_lines = text.splitlines()

    # 预处理：setext 标题（下划线式）→ ATX
    lines = []
    i = 0
    while i < len(raw_lines):
        cur = raw_lines[i]
        nxt = raw_lines[i + 1] if i + 1 < len(raw_lines) else ''
        is_text = (cur.strip() and not FENCE_RE.match(cur)
                   and not cur.lstrip().startswith('|')
                   and not HR_RE.match(cur)
                   and not HEADING_RE.match(cur) and not LIST_RE.match(cur)
                   and not OLIST_RE.match(cur))
        if is_text and SETEXT_EQ_RE.match(nxt):
            lines.append('# ' + cur.strip())
            i += 2
            continue
        if is_text and SETEXT_DASH_RE.match(nxt):
            lines.append('## ' + cur.strip())
            i += 2
            continue
        lines.append(cur)
        i += 1

    out = []
    in_code = False
    fence_char = ''
    code_lang = ''
    code_buf = []
    code_indent = 0
    pending_para = []
    in_table = False
    table_rows = []
    last_list_kind = None

    def ensure_blank():
        """保证块级元素（标题/指令/表格）前有空行，避免被前一个列表项吞掉。"""
        if out and out[-1] != '':
            out.append('')

    def flush_para():
        if pending_para:
            body = [inline_to_rst(p, docname, anchor_map, md_path, topic_src, images, issues, 0)
                    for p in pending_para]
            # 独立成段的图片 → image 指令
            imgs = list(IMAGE_RE.finditer(' '.join(pending_para)))
            if len(pending_para) == 1 and imgs and imgs[0].span() == (0, len(pending_para[0].strip())):
                alt, src = imgs[0].group(1), imgs[0].group(2)
                if src.startswith(('http://', 'https://')):
                    out.append('.. image:: %s' % src)
                    out.append('   :alt: %s' % (alt or ''))
                else:
                    rst_img = copy_image(md_path, src, topic_src, images, issues)
                    if rst_img:
                        out.append('.. image:: %s' % rst_img)
                        out.append('   :alt: %s' % (alt or ''))
            else:
                out.extend(body)
            out.append('')
            pending_para.clear()

    def flush_code():
        nonlocal in_code, code_buf, code_lang, code_indent
        flush_para()
        if code_buf:
            lang = normalize_lang(code_lang)
            if lang not in KNOWN_LEXERS:
                lang = 'text'
            indent = ' ' * code_indent
            out.append('%s.. code-block:: %s' % (indent, lang))
            out.append('')
            for cl in code_buf:
                out.append((indent + '   ' + cl).rstrip())
            out.append('')
        code_buf = []
        in_code = False

    def flush_table():
        nonlocal in_table, table_rows
        flush_para()
        if table_rows:
            cols = len(table_rows[0])
            bad = [r for r in table_rows if len(r) != cols]
            if bad:
                issues.append(Issue('ERROR', '-', '表格列数不一致（%d 列表头，存在 %s 列的行）'
                                    % (cols, '/'.join(str(len(r)) for r in bad)),
                                    '补齐或删除单元格的 | 分隔符，保持每行列数一致'))
            cols = max(len(r) for r in table_rows)
            out.append('.. list-table::')
            out.append('   :header-rows: 1')
            out.append('')
            for r in table_rows:
                r = [inline_to_rst(c.strip(), docname, anchor_map, md_path, topic_src, images, issues, 0) for c in r]
                r += [''] * (cols - len(r))
                out.append('   * - ' + r[0])
                for c in r[1:]:
                    out.append('     - ' + c)
            out.append('')
        table_rows = []
        in_table = False

    for line_no, line in enumerate(lines, 1):
        fm = FENCE_RE.match(line)
        if fm or in_code:
            if not in_code:
                flush_para()
                flush_table()
                in_code, fence_char = True, fm.group(2)[:1]
                code_lang = fm.group(3)
                code_indent = min(len(fm.group(1)) // 2 * 2, 12)
                continue
            if fm and fm.group(2)[:1] == fence_char:
                flush_code()
                continue
            code_buf.append(line[code_indent:] if line.startswith(' ' * code_indent) else line)
            continue

        if in_table:
            if line.strip().startswith('|'):
                if TABLE_SEP_RE.match(line):
                    continue  # 分隔行
                table_rows.append(split_md_row(line))
                continue
            flush_table()

        m = HEADING_RE.match(line)
        if m:
            flush_para()
            flush_table()
            ensure_blank()
            level = min(len(m.group(1)), 6)
            title = inline_to_rst(m.group(2).strip(), docname, anchor_map, md_path, topic_src, images, issues, line_no)
            out.append(title)
            out.append(SECTION_CHARS[level - 1] * max(len(title) * 2, 4))
            out.append('')
            continue

        if HR_RE.match(line):
            flush_para()
            flush_table()
            ensure_blank()
            out.append('.. raw:: html')
            out.append('')
            out.append('   <hr/>')
            out.append('')
            continue

        lm = LIST_RE.match(line)
        om = OLIST_RE.match(line)
        qm = QUOTE_RE.match(line)
        if lm or om:
            flush_table()
            kind = 'ul' if lm else 'ol'
            if kind != last_list_kind:
                ensure_blank()
            last_list_kind = kind
            indent = len((lm or om).group(1))
            level = indent // 2 + 1 if indent else 1
            content = (lm or om).group(3)
            marker = '- ' if lm else '#. '
            task = re.match(r'^\[( |x|X)\]\s*(.*)$', content)
            if task:
                box = '\u2611' if task.group(1).lower() == 'x' else '\u2610'
                content = box + ' ' + task.group(2)
            pad = '  ' * (level - 1)
            out.append(pad + marker + inline_to_rst(content, docname, anchor_map, md_path, topic_src, images, issues, line_no))
            continue

        if qm:
            flush_table()
            ensure_blank()
            last_list_kind = None
            depth = qm.group(1).count('>')
            content = inline_to_rst(qm.group(2).strip(), docname, anchor_map, md_path, topic_src, images, issues, line_no)
            out.append(' ' * (4 * depth) + content)
            out.append('')
            continue

        stripped = line.strip()
        if stripped.startswith('|') and stripped.endswith('|'):
            flush_para()
            in_table = True
            table_rows.append(split_md_row(stripped))
            continue

        if not stripped:
            flush_para()
            flush_table()
            continue

        # 普通段落行（防 RST 指令/注释误判：以 .. 开头的文本做转义）
        if stripped.startswith('..'):
            stripped = '\\.' + stripped[1:]
        pending_para.append(stripped)

    flush_para()
    flush_table()
    flush_code()

    # 文档末尾统一输出行内图片的 substitution 定义
    substs = images.pop('_subst__' + docname, [])
    if substs:
        out.append('')
        for name, alt, src in substs:
            out.append('.. |%s| image:: %s' % (name, src))
            if alt:
                out.append('   :alt: %s' % alt)
            out.append('')
    return '\n'.join(out).rstrip() + '\n'


def copy_image(md_path: Path, src: str, topic_src: Path, images: dict, issues):
    """复制图片到 _src/_images/，返回 RST 中的相对路径。"""
    src_file = resolve_image_path(md_path, src)
    if not src_file.exists():
        issues.append(Issue('ERROR', '-', '图片不存在：%s' % src, '修正路径后重试'))
        return ''
    img_dir = topic_src / '_images'
    img_dir.mkdir(exist_ok=True)
    name = src_file.name
    if name in images and images[name] != src_file:
        h = hashlib.md5(str(src_file).encode()).hexdigest()[:6]
        name = '%s-%s' % (src_file.stem, h) + src_file.suffix
    images[name] = src_file
    target = img_dir / name
    if not target.exists() or target.stat().st_mtime < src_file.stat().st_mtime:
        shutil_copy(src_file, target)
    return '_images/' + name


def shutil_copy(src: Path, dst: Path):
    import shutil
    shutil.copy2(src, dst)


# ---------------------------------------------------------------------------
# 工程骨架（init / index / conf）
# ---------------------------------------------------------------------------

CONF_TEMPLATE = '''# -*- coding: utf-8 -*-
"""{title} —— Sphinx 配置（由 tools/md2manual.py 生成）。"""

project = '{title}'
author = 'CaiJianfeng'
copyright = '2026, CaiJianfeng'
release = '1.0.0'

language = 'zh_CN'
root_doc = 'index'
extensions = ['sphinx.ext.autosectionlabel']
autosectionlabel_prefix_document = True

exclude_patterns = ['_build', 'Thumbs.db', '.DS_Store']

html_theme = 'sphinx_rtd_theme'
html_theme_options = {{
    'collapse_navigation': False,
    'sticky_navigation': True,
    'navigation_depth': 3,
    'includehidden': True,
    'titles_only': False,
}}

# 共享静态资源（图片加载器等）位于仓库 tools/sphinx_assets/，
# 不能放 _src/_static/：构建输出目录与 _src 同级，Sphinx 拒绝从输出目录内的
# static 路径拷贝（WARNING: html_static_path entry inside output directory）
html_static_path = ['../../../../tools/sphinx_assets']
html_js_files = ['image-loader.js']
html_copy_source = False
html_show_sourcelink = False
html_last_updated_fmt = '%Y-%m-%d'
html_baseurl = 'https://pozicaiman.github.io/manuals/{topic}/'
'''

INDEX_TEMPLATE = '''{title}
{underline}

本手册由 Markdown 文档自动转换生成（tools/md2manual.py），修改 Markdown 源后重新执行流水线即可更新。

.. toctree::
   :maxdepth: 2
   :caption: 目录
{entries}
'''


def topic_paths(topic):
    topic_dir = MANUALS_DIR / topic
    return topic_dir, topic_dir / '_src'


def init_topic(topic, title=None):
    topic_dir, src = topic_paths(topic)
    src.mkdir(parents=True, exist_ok=True)
    conf = src / 'conf.py'
    if not conf.exists():
        title = title or topic
        conf.write_text(CONF_TEMPLATE.format(title=title, topic=topic), encoding='utf-8')
        print('[init] 生成 conf.py：', conf)
    else:
        print('[init] conf.py 已存在，跳过')
    index = src / 'index.rst'
    if not index.exists():
        write_index(topic, title or topic, [])
        print('[init] 生成 index.rst：', index)
    return topic_dir, src


def write_index(topic, title, docnames):
    _, src = topic_paths(topic)
    entries = ''.join('\n   ' + d for d in docnames) or '\n   （转换后自动填充）'
    (src / 'index.rst').write_text(
        INDEX_TEMPLATE.format(title=title, underline='=' * max(len(title) * 2, 4), entries=entries),
        encoding='utf-8')


def collect_md_files(inp: Path):
    if inp.is_dir():
        return sorted(p for p in inp.glob('*.md') if not p.name.startswith('_'))
    return [inp]


# ---------------------------------------------------------------------------
# 流水线
# ---------------------------------------------------------------------------

def run_convert(topic, inputs, force=False):
    topic_dir, src = topic_paths(topic)
    if not (src / 'conf.py').exists():
        init_topic(topic)

    md_files = []
    for inp in inputs:
        md_files.extend(collect_md_files(Path(inp)))
    if not md_files:
        print('未找到 Markdown 文件')
        return 1

    # 全部错误先收集，任何 ERROR 都中断（--force 跳过）
    total_err = 0
    all_issues = {}
    for f in md_files:
        issues = validate_md(f)
        all_issues[f] = issues
        err, warn = report(f, issues, quiet_clean=(not issues))
        total_err += err
    if total_err and not force:
        print('\n存在 %d 个校验错误，已中止转换。修正后重试，或使用 --force 忽略。' % total_err)
        return 1

    # pass1：锚点表（docname → 标题集合）
    used = set()
    docmap = []  # (md_path, docname)
    for f in md_files:
        docmap.append((f, slugify(f.stem, used)))
    anchor_map = {}
    for f, dn in docmap:
        text, _ = strip_front_matter(f.read_text(encoding='utf-8'))
        anchor_map[dn] = set(collect_headings(text))

    # pass2：逐文件转换
    images = {}
    for f, dn in docmap:
        issues = all_issues[f]
        rst = md_to_rst(f, dn, anchor_map, src, images, issues)
        out = src / (dn + '.rst')
        out.write_text(rst, encoding='utf-8')
        err = sum(1 for it in issues if it.level == 'ERROR')
        print('[convert] %s → %s%s' % (f.name, out.relative_to(ROOT), '（含错误，--force 模式）' if err else ''))
    write_index(topic, topic, [dn for _, dn in docmap])
    print('[convert] 重建 index.rst，共 %d 篇文档' % len(docmap))
    return 0


def run_build(topic):
    r = subprocess.run([sys.executable, str(TOOLS_DIR / 'build_manuals.py'), topic])
    if r.returncode != 0:
        print('Sphinx 编译失败')
        return 1
    print('[build] Sphinx 编译成功，开始 hexo generate ...')
    r2 = subprocess.run('npx hexo generate', shell=True, cwd=str(ROOT))
    if r2.returncode != 0:
        print('hexo generate 失败')
        return 1
    print('[build] 站点产物已更新，发布路径 /manuals/%s/' % topic)
    return 0


def main():
    ap = argparse.ArgumentParser(description='Markdown → Sphinx 手册转换与校验')
    sub = ap.add_subparsers(dest='cmd', required=True)

    p = sub.add_parser('init', help='初始化 Sphinx 工程骨架')
    p.add_argument('topic')
    p.add_argument('--title', default=None)

    p = sub.add_parser('check', help='校验 Markdown 格式')
    p.add_argument('files', nargs='+')

    p = sub.add_parser('convert', help='校验并转换为 RST')
    p.add_argument('topic')
    p.add_argument('inputs', nargs='+')
    p.add_argument('--force', action='store_true')

    p = sub.add_parser('build', help='Sphinx 编译 + hexo generate')
    p.add_argument('topic')

    p = sub.add_parser('all', help='一键流水线 init→convert→build')
    p.add_argument('topic')
    p.add_argument('inputs', nargs='+')
    p.add_argument('--force', action='store_true')

    args = ap.parse_args()

    if args.cmd == 'init':
        init_topic(args.topic, args.title)
    elif args.cmd == 'check':
        err = 0
        for f in args.files:
            issues = validate_md(Path(f))
            e, _ = report(Path(f), issues)
            err += e
        sys.exit(1 if err else 0)
    elif args.cmd == 'convert':
        sys.exit(run_convert(args.topic, args.inputs, args.force))
    elif args.cmd == 'build':
        sys.exit(run_build(args.topic))
    elif args.cmd == 'all':
        if run_convert(args.topic, args.inputs, args.force) != 0:
            sys.exit(1)
        sys.exit(run_build(args.topic))


if __name__ == '__main__':
    main()
