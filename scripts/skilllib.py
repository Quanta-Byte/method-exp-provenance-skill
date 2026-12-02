# -*- coding: utf-8 -*-
"""Shared helpers for methods-experiments-provenance (stdlib only, Python 3.8+)."""
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone

SKILL_VERSION = '1.0.0'

# 六类要素（题目要求必须写到的内容）及其在正文中的常见归属
ELEMENTS = [
    ('steps', '方法步骤', 'Steps'),
    ('settings', '实验设置', 'Experimental settings'),
    ('parameters', '参数', 'Parameters'),
    ('datasets', '数据集与划分', 'Datasets and splits'),
    ('baselines', '对照实验', 'Baselines and comparison'),
    ('repro_limits', '复现与限制', 'Reproducibility and limitations'),
]
# 允许出现但不计入六类要素的附加要素
EXTRA_ELEMENTS = ['results', 'other']
ALL_ELEMENTS = [e[0] for e in ELEMENTS] + EXTRA_ELEMENTS

SOURCE_TYPES = ['config', 'log', 'code', 'script', 'env', 'data_doc', 'table', 'draft', 'task',
                'author_confirm', 'assumption', 'material_gap']
MATERIAL_SOURCE_TYPES = ['config', 'log', 'code', 'script', 'env', 'data_doc', 'table', 'draft']

TEXT_EXTS = {'.txt', '.md', '.markdown', '.rst', '.log', '.out', '.err', '.json', '.jsonl', '.yaml',
             '.yml', '.toml', '.ini', '.cfg', '.conf', '.config', '.env', '.csv', '.tsv', '.py', '.sh',
             '.bash', '.zsh', '.ps1', '.tex', '.bib', '.xml', '.html', '.ini', '.gitignore', '.lock',
             '.pth.txt', '.m', '.r', '.jl', '.c', '.cpp', '.h', '.java', '.sql', '.dot', '.yml.yaml'}


# ---------------------------------------------------------------- io helpers
def read_text(path, max_bytes=None):
    """Return (text, encoding). Tries common encodings; never raises on decode errors."""
    raw = open(path, 'rb').read()
    if max_bytes and len(raw) > max_bytes:
        raw = raw[:max_bytes]
    if raw[:2] in (b'\xff\xfe', b'\xfe\xff') or raw[:1000].count(b'\x00') > 10:
        try:
            return raw.decode('utf-16'), 'utf-16'
        except UnicodeError:
            pass
    for enc in ('utf-8-sig', 'gb18030', 'utf-16', 'latin-1'):
        try:
            return raw.decode(enc), enc
        except (UnicodeDecodeError, UnicodeError):
            continue
    return raw.decode('utf-8', errors='replace'), 'utf-8(replace)'


def write_text(path, text):
    d = os.path.dirname(os.path.abspath(path))
    if d:
        os.makedirs(d, exist_ok=True)
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write(text)


def write_json(path, obj):
    write_text(path, json.dumps(obj, ensure_ascii=False, indent=2))


def read_json(path):
    with open(path, 'r', encoding='utf-8-sig') as f:
        return json.load(f)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 16), b''):
            h.update(chunk)
    return h.hexdigest()


def now_iso():
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def norm_ws(s):
    return re.sub(r'\s+', ' ', s or '').strip()


def relpath(path, root):
    try:
        return os.path.relpath(path, root).replace(os.sep, '/')
    except ValueError:
        return path.replace(os.sep, '/')


# ---------------------------------------------------------------- contract
def contract_field_names(contract):
    """Normalise case.json['output_contract'] into a list of top-level field names.

    Accepts: None, list[str], list[dict(name|key|field|id)], dict{field: spec}, {'fields': [...]}.
    Returns (names, shape_note).
    """
    if contract is None:
        return [], 'absent'
    names = []

    def add(x):
        if isinstance(x, dict):
            for k in ('name', 'key', 'field', 'id'):
                if isinstance(x.get(k), str) and x[k].strip():
                    names.append(x[k].strip())
                    return
            names.extend(str(k) for k in x.keys())
        elif isinstance(x, str) and x.strip():
            names.append(x.strip())

    if isinstance(contract, dict):
        if 'fields' in contract and isinstance(contract['fields'], (list, dict)):
            sub, note = contract_field_names(contract['fields'])
            return sub, 'dict{fields}'
        for k, v in contract.items():
            if isinstance(v, dict) or v is None or isinstance(v, (str, int, float, bool, list)):
                names.append(str(k))
        return names, 'dict'
    if isinstance(contract, (list, tuple)):
        for item in contract:
            add(item)
        return names, 'list'
    return [], 'unknown'


# ---------------------------------------------------------------- text units
CJK_RE = re.compile(r'[\u3400-\u4dbf\u4e00-\u9fff\u3040-\u30ff]')


def detect_lang(text):
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return 'en'
    cjk = sum(1 for c in letters if CJK_RE.match(c))
    return 'zh' if cjk / len(letters) > 0.15 else 'en'


def split_sentences(text):
    """Split a paragraph into sentence-ish units (zh/en). Returns list of strings."""
    units = []
    buf = []

    def flush():
        s = ''.join(buf).strip()
        if s:
            units.append(s)
        del buf[:]

    i, n = 0, len(text)
    while i < n:
        c = text[i]
        buf.append(c)
        if c in '\n':
            flush()
        elif c in '。！？；':
            j = i + 1
            while j < n and text[j] in '”’」』）)》':
                buf.append(text[j])
                j += 1
            i = j
            flush()
            continue
        elif c in '.!?':
            j = i + 1
            while j < n and text[j] in '"\')]}':
                buf.append(text[j])
                j += 1
            if j < n and text[j] in '\n':
                i = j
                flush()
                continue
            if j < n and text[j].isspace():
                k = j
                while k < n and text[k].isspace():
                    k += 1
                nxt = text[k] if k < n else ''
                # abbreviation / decimal guard
                back = i - 1
                while back >= 0 and (text[back].isalnum() or text[back] in '.-_'):
                    back -= 1
                tok = text[back + 1:i]
                if len(tok) <= 1 and tok.isalpha():
                    i = j
                    continue
                if tok.lower() in ABBREV:
                    i = j
                    continue
                if i + 1 < n and text[i + 1].isdigit():
                    i = j
                    continue
                if re.fullmatch(r'v?\d+(\.\d+)*', tok):
                    i = j
                    continue
                if nxt and not (nxt.isupper() or nxt.isdigit() or nxt in '"\'([‘“'):
                    i = j
                    continue
                i = j
                flush()
                continue
        i += 1
    flush()
    # merge tiny fragments produced by abbreviations the guard missed
    merged = []
    for u in units:
        if merged and len(merged[-1]) < 12 and not merged[-1].endswith(('。', '！', '？', '；')):
            merged[-1] = merged[-1] + ' ' + u
        else:
            merged.append(u)
    return merged


ABBREV = set("""e.g i.e et al etc vs cf fig figs eq eqs ref refs tab sec secs approx ca mr ms jr sr st inc
ltd co ph.d phd i.i.d w.r.t resp est min max avg al no nos ibid idem s.t n.b viz cf. fig."""
              .split())


def heading_text(line):
    m = re.match(r'^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$', line)
    if m:
        return m.group(2).strip(), len(m.group(1))
    return None, 0


def strip_markers(text):
    return re.sub(r'\{\{[^{}]*\}\}', '', text)


# spans that contain digits but are identifiers / references rather than facts to be sourced
NON_FACT_NUMBER_MASKS = [
    re.compile(r'[A-Za-z]+[-_.]?\d+(?:\.\d+)*[-_.]?[A-Za-z0-9]*(?![\w])'),   # CIFAR-10, ResNet-50, FP16, BERT-base
    re.compile(r'(?<![\w.])\d+(?![eE][-+]?\d)[A-Za-z]+[A-Za-z0-9\-_]*'),    # 3D, 2D, 4K, 6DoF
    re.compile(r'\b[0-9a-f]{7,40}\b'),                                       # git hashes (has a letter in practice)
    re.compile(r'\b(?:v|V)\d+(?:\.\d+)+\b'),                                 # v2.1
    re.compile(r'\S*://\S+|\b10\.\d{4,9}/\S+|\bdoi:\s*\S+', re.I),           # URLs, DOIs
    re.compile(r'\b\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?)?\b'),      # dates / timestamps
    re.compile(r'\b\d{1,2}:\d{2}(?::\d{2})?\b'),                              # clock times
    re.compile(r'\b0x[0-9A-Fa-f]+\b'),
    re.compile(r'\[(?:\d+)(?:\s*[-,–]\s*\d+)*\]'),                            # citation brackets [12], [1-3]
    re.compile(r'(?:Fig(?:ure)?s?\.?|Figs?\.?|Table|Tab\.|Eq(?:uation)?s?\.?|Section|Sec\.|Algorithm|Alg\.|'
               r'Chapter|Appendix|Supplementary|Layer|Stage|Phase|Step)\s*\(?[A-Z]?\d+[a-z]?\)?(?:\.\d+)*',
               re.I),
    re.compile(r'(?:图|表|式|第)\s*[一二三四五六七八九十百\d]+(?:\.\d+)*\s*[章节页步层条款.a-z]?'),
]


def mask_non_numbers(text):
    """Blank out identifier-like spans so they are not treated as facts to be sourced.
    Version strings (torch 2.1.0, Python 3.10) stay unmasked on purpose: they are facts."""
    out = text
    for pat in NON_FACT_NUMBER_MASKS:
        out = pat.sub(lambda m: ' ' * len(m.group(0)), out)
    return out


def number_tokens(text):
    """Numeric tokens (normalised to float-comparable strings where possible)."""
    toks = re.findall(r'(?<![A-Za-z_])[-+]?\d[\d_,]*(?:\.\d+)?(?:[eE][-+]?\d+)?', text)
    out = []
    for t in toks:
        s = t.replace(',', '').rstrip('.,')
        if s in ('', '-', '+'):
            continue
        out.append(s)
    return out


def num_eq(a, b):
    """Compare two numeric strings as floats; returns None if either is not numeric."""
    try:
        fa, fb = float(str(a).replace(',', '')), float(str(b).replace(',', ''))
    except ValueError:
        return None
    if fa == fb:
        return True
    den = max(abs(fa), abs(fb), 1e-12)
    return abs(fa - fb) / den < 1e-9


def numbers_match(value, raw):
    """True when every numeric token of `value` occurs (numerically) in `raw`."""
    v = number_tokens(value)
    if not v:
        return True
    r = number_tokens(raw)
    for x in v:
        if not any(num_eq(x, y) for y in r):
            return False
    return True


def eprint(*a):
    sys.stderr.write(' '.join(str(x) for x in a) + '\n')
