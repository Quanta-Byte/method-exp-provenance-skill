# -*- coding: utf-8 -*-
"""Deterministic evidence harvesting.

Turns config files, logs, shell scripts, source code, CSV tables and text notes into an
evidence ledger: one item per (file, line, key, value). The model never copies numbers
from raw files; it cites evidence ids, and the alignment check verifies the numbers.
"""
import csv
import io
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from skilllib import read_text, write_json, write_text  # noqa: E402

NUM = r'[-+]?\d[\d_,]*(?:\.\d+)?(?:[eE][-+]?\d+)?'
UNIT = (r'(?:%|mm|cm|km|nm|um|µm|ms|s|min|h|hours?|minutes?|seconds?|GB/s|MB/s|GiB|MiB|GB|MB|TB|'
        r'fps|FPS|img/s|it/s|samples?|images?|tokens?|steps?|epochs?|iterations?|params?|pixels?|px|'
        r'dpi|PPI|°C|dB|Hz|kHz|MHz|GHz|J|N|W|V|A|kW|kg|g|mg|ml|L|M|K|B|x)')
IDENT = r'[A-Za-z_][A-Za-z0-9_\-\./]{0,60}'
KEYPHRASE = r'(?<![A-Za-z0-9_])[A-Za-z][A-Za-z0-9_\+]*(?:[ \t](?![\d])[A-Za-z0-9_\+/\-\.]{1,16}){0,3}'

STOP_KEYS = set("""in on at of the a an and or to from with by for as is was were be been are this that
these those it its we our their his her they he she you i not no if then than so such per via et al fig
fig figure figures table tables section sections sec eq eqs ref refs eqn chapter
page pages pp date jan feb mar apr may jun jul aug sep oct nov dec january february march april june july
august september october november december monday tuesday wednesday thursday friday
saturday sunday cur current http https doi arxiv url pdf vol issue""".split())

FUNCTION_WORDS = set("""in on at of the a an and or to from with by for as is was were be been are this that
these those it its we our their his her they he she you i not no if then than so such per via et al""".split())


def clean_key(key):
    """Drop leading/trailing function words from a phrase key: 'We trained for' -> 'trained'."""
    # 'Epoch 1/100 loss' arrives as 'epoch_1_100_loss': keep the trailing word(s)
    m = re.match(r'^[A-Za-z]+(?:[ _]+\d+(?:[ /]\d+)?)+[ _]+([A-Za-z][A-Za-z0-9_ ]*)$', key)
    if m:
        key = m.group(1)
    toks = key.replace('_', ' ').split()
    while toks and toks[0].lower() in FUNCTION_WORDS:
        toks.pop(0)
    while toks and toks[-1].lower() in FUNCTION_WORDS:
        toks.pop()
    return ' '.join(toks)

# keys whose value legitimately changes over the run (loss, accuracy, ...): differences are not conflicts
TIME_VARYING = re.compile(r'^(loss|train_loss|val_loss|test_loss|acc|accuracy|acc@|acc5|top1|top5|map|miou|iou|'
                          r'psnr|ssim|lpips|fid|bleu|rouge|cer|wer|eer|dice|precision|recall|f1|lr|learning_rate|'
                          r'eta|time|iter_time|elapsed|mem|memory|gpu_mem|gpu_util|util|throughput|speed|fps|'
                          r'epoch|step|iter|iteration|global_step|warmup|grad_norm|gn|tflops|samples_per_sec)')
VERSION_RE = re.compile(r'^(version|ver|python|cuda|cudnn|torch|pytorch|numpy|scipy|tensorflow|tf|jax|ubuntu|'
                        r'centos|windows|macos|gcc|nvcc|driver|java|jdk|maven|node|npm|cmake|gcc_version|onnx|'
                        r'onnxruntime|tensorrt|opencv|timm|transformers|ultralytics|mmcv|mmdet|detectron2)$')

SYNONYMS = {
    'lr': 'learning_rate', 'lrate': 'learning_rate', 'learn_rate': 'learning_rate', 'learningrate': 'learning_rate',
    'base_lr': 'learning_rate', 'initial_lr': 'learning_rate', 'lr0': 'learning_rate',
    'bs': 'batch_size', 'batchsize': 'batch_size', 'batch': 'batch_size', 'batchsize_per_gpu': 'batch_size',
    'n_epochs': 'epochs', 'num_epochs': 'epochs', 'nepoch': 'epochs', 'max_epochs': 'epochs', 'epoch_num': 'epochs',
    'num_workers': 'workers', 'nworkers': 'workers', 'worker_num': 'workers', 'threads': 'workers',
    'random_seed': 'seed', 'manual_seed': 'seed', 'np_seed': 'seed', 'torch_seed': 'seed', 'rng_seed': 'seed',
    'wd': 'weight_decay', 'momentum': 'momentum', 'img_size': 'image_size', 'input_size': 'image_size',
    'resolution': 'image_size', 'input_resolution': 'image_size', 'crop_size': 'image_size',
    'optim': 'optimizer', 'optimzer': 'optimizer', 'device': 'device', 'gpu': 'gpu', 'gpus': 'gpu',
    'dataset': 'dataset', 'data_set': 'dataset', 'train_set': 'train_set', 'val_set': 'val_set',
    'validation_set': 'val_set', 'test_set': 'test_set', 'split': 'split', 'train_split': 'train_split',
    'val_split': 'val_split', 'test_split': 'test_split', 'dropout': 'dropout', 'drop_rate': 'dropout',
    'temperature': 'temperature', 'alpha': 'alpha', 'beta': 'beta', 'gamma': 'gamma', 'lambda': 'lambda',
    'eps': 'eps', 'epsilon': 'eps', 'warmup_epochs': 'warmup_epochs', 'warm_up': 'warmup_epochs',
    'accumulate': 'grad_accum', 'accum_steps': 'grad_accum', 'grad_accumulation_steps': 'grad_accum',
    'amp': 'amp', 'fp16': 'fp16', 'mixed_precision': 'fp16', 'precision': 'precision', 'deterministic': 'deterministic',
    'cudnn_benchmark': 'cudnn_benchmark', 'num_classes': 'num_classes', 'nc': 'num_classes', 'n_classes': 'num_classes',
    'channels': 'channels', 'depth': 'depth', 'hidden': 'hidden_dim', 'hidden_size': 'hidden_dim',
    'dim': 'hidden_dim', 'layers': 'layers', 'n_layers': 'layers', 'num_layers': 'layers', 'heads': 'heads',
    'num_heads': 'heads', 'weight': 'loss_weight', 'w': 'weight', 'loss_w': 'loss_weight', 'lambda_': 'weight',
    'k': 'k', 'n': 'n', 'topk': 'topk', 'top_k': 'topk', 'iou_thres': 'iou_threshold', 'conf_thres': 'conf_threshold',
    'nms_thres': 'nms_threshold', 'threshold': 'threshold', 'thres': 'threshold', 'thresh': 'threshold',
    'commit': 'commit', 'git_commit': 'commit', 'revision': 'commit', 'rev': 'commit', 'hash': 'commit',
    'checkpoint': 'checkpoint', 'ckpt': 'checkpoint', 'pretrained': 'pretrained', 'weights': 'pretrained',
    'model': 'model', 'model_name': 'model', 'backbone': 'backbone', 'arch': 'arch', 'network': 'model',
    'aug': 'augmentation', 'flip': 'flip', 'rotate': 'rotate', 'scale': 'scale', 'mean': 'mean', 'std': 'std',
    'normalize': 'normalize', 'shuffle': 'shuffle', 'pin_memory': 'pin_memory', 'scheduler': 'scheduler',
    'sched': 'scheduler', 'lr_scheduler': 'scheduler', 'milestones': 'milestones', 'gamma_lr': 'gamma',
    'patience': 'patience', 'early_stop': 'early_stop', 'max_steps': 'max_steps', 'max_iter': 'max_steps',
    'test_interval': 'test_interval', 'val_interval': 'val_interval', 'log_interval': 'log_interval',
    'save_interval': 'save_interval', 'seed_all': 'seed', 'dataloader_seed': 'seed',
}
# prefer canonical display names
CANON = {'lr': 'learning_rate', 'bs': 'batch_size', 'nc': 'num_classes', 'wd': 'weight_decay',
         'img_size': 'image_size', 'lrate': 'learning_rate', 'n_epochs': 'epochs'}


def norm_key(k):
    k = (k or '').strip().strip('\'"').lower()
    k = re.sub(r'[\s\-\./\[\]:]+', '_', k).strip('_')
    # drop config path prefixes so data.train.batch_size == batch_size == --batch-size
    k = re.sub(r'^(?:data|train|training|model|exp|opt|optim|optimizer|loss|hparams|hyperparams|args|options)_', '', k)
    k = SYNONYMS.get(k, k)
    return k


def display_key(k):
    nk = norm_key(k)
    return CANON.get(k.lower(), nk)


class Harvester(object):
    def __init__(self, input_dir, max_per_file=320, max_total=4000):
        self.input_dir = input_dir
        self.max_per_file = max_per_file
        self.max_total = max_total
        self.items = []
        self.seen = set()
        self.per_file = {}
        self.stats = {}

    # ------------------------------------------------------------ bookkeeping
    def add(self, f, line_no, key, value, unit, raw, kind):
        if not key or value is None:
            return False
        value = str(value).strip().strip(',;:')
        if value == '':
            return False
        line_no = line_no or 1
        if self.per_file.get(f, 0) >= self.max_per_file or len(self.items) >= self.max_total:
            return False
        sig = (f, line_no, norm_key(key), str(value))
        if sig in self.seen:              # same line, same key, same value (unit variant) -> keep the first
            return False
        self.seen.add(sig)
        self.per_file[f] = self.per_file.get(f, 0) + 1
        self.items.append({'id': 'E%03d' % (len(self.items) + 1), 'file': f, 'line': line_no,
                           'key': display_key(key), 'value': str(value), 'unit': unit or '',
                           'raw': (raw or '').strip()[:240], 'kind': kind})
        return True

    # ------------------------------------------------------------ scalar value helpers
    @staticmethod
    def scalar(text):
        """Return (value, unit) if text is a short scalar (number, bool, version, short string)."""
        t = text.strip().strip(',;').strip()
        t = t.strip('\'"')
        if t == '' or len(t) > 60:
            return None, ''
        if t.lower() in ('true', 'false', 'none', 'null', 'yes', 'no'):
            return t.lower(), ''
        m = re.fullmatch(r'(' + NUM + r')\s*(' + UNIT + r')?', t)
        if m:
            return m.group(1).replace(',', ''), (m.group(2) or '')
        if re.fullmatch(r'v?\d+(\.\d+){1,3}([a-zA-Z0-9\.]*)', t):      # versions
            return t, ''
        if re.fullmatch(r'[0-9a-f]{7,40}', t) and any(c in 'abcdef' for c in t.lower()):  # commit hash
            return t, ''
        if re.fullmatch(r'[A-Za-z0-9_\-\+/\.:]{1,40}', t):                 # short identifier/name
            return t, ''
        return None, ''

    @staticmethod
    def path_key(stack, key):
        parts = [p for p in stack if p]
        parts.append(key)
        return '.'.join(parts)

    # ------------------------------------------------------------ parsers
    def parse_kv_lines(self, f, lines, kinds):
        """YAML / INI / TOML / .env / cfg: key: value or key = value, with indentation paths."""
        stack = []   # list of (indent, key)
        for i, line in enumerate(lines, 1):
            s = line.rstrip('\n')
            if not s.strip() or s.strip().startswith(('#', '//', '--', '!', ';')):
                continue
            indent = len(s) - len(s.lstrip())
            body = s.strip()
            # strip YAML list dash
            body = re.sub(r'^-\s+', '', body)
            m = re.match(r'^(' + IDENT + r')\s*(?::|=(?!=))\s*(.*)$', body)
            if not m:
                continue
            key, rest = m.group(1), m.group(2)
            if rest.count('#') and not re.match(r'^\s*[\'"]', rest):
                rest = re.split(r'\s+#', rest)[0]
            # keep path stack
            while stack and stack[-1][0] >= indent:
                stack.pop()
            val, unit = self.scalar(rest)
            if val is None:
                # nested block or list opener
                if rest.strip() in ('', '|', '>', '-', '[', '{') or rest.strip() == '':
                    stack.append((indent, key))
                    continue
                # inline list / long string: record verbatim as text evidence (no numbers verified)
                self.add(f, i, self.path_key([k for _, k in stack], key), rest.strip()[:80], '',
                        s.strip(), 'text')
                continue
            self.add(f, i, self.path_key([k for _, k in stack], key), val, unit, s.strip(), kinds)

    def parse_json(self, f, text, lines):
        try:
            data = json.loads(text)
        except Exception:
            try:
                # jsonl: take the last few objects' numeric fields
                items = []
                for i, ln in enumerate(lines, 1):
                    ln = ln.strip()
                    if not ln:
                        continue
                    try:
                        obj = json.loads(ln)
                    except Exception:
                        continue
                    items.append((i, obj))
                sel = items[:40] + (items[-80:] if len(items) > 120 else items[40:])
                for i, obj in sel:
                    if isinstance(obj, dict):
                        for k, v in obj.items():
                            val, unit = (self.scalar(str(v)) if isinstance(v, (int, float, str, bool)) else (None, ''))
                            if val is not None:
                                self.add(f, i, k, val, unit, lines[i - 1].strip()[:240], 'log')
                return
            except Exception:
                return
            return
        used = [False] * len(lines)

        def find_line(key, value):
            vs = json.dumps(value, ensure_ascii=False)
            vs = ('"' + re.escape(value) + '"') if isinstance(value, str) else re.escape(vs)
            pat = re.compile(r'"' + re.escape(str(key)) + r'"\s*:\s*' + vs + r'(?![\d\.A-Za-z])')
            for idx in range(len(lines)):          # several keys may share one line
                if pat.search(lines[idx]):
                    return idx + 1
            pat2 = re.compile(r'"' + re.escape(str(key)) + r'"\s*:')
            for idx in range(len(lines)):
                if pat2.search(lines[idx]):
                    return idx + 1
            return 0

        def walk(obj, path):
            if isinstance(obj, dict):
                for k, v in obj.items():
                    walk(v, path + [str(k)])
            elif isinstance(obj, list):
                if len(obj) <= 12:
                    for n, v in enumerate(obj):
                        if isinstance(v, (dict, list)):
                            walk(v, path + ['[%d]' % n])
                        else:
                            val, unit = self.scalar(str(v))
                            if val is not None:
                                ln = find_line(path[-1] if path else 'item', v)
                                self.add(f, ln, '.'.join(path), val, unit, lines[ln - 1].strip()[:240] if ln else '', 'config')
                else:
                    nums = [v for v in obj if isinstance(v, (int, float)) and not isinstance(v, bool)]
                    if nums:
                        self.add(f, find_line(path[-1], nums[0]) if path else 0, '.'.join(path + ['len']), len(obj), '', '', 'derived')
                        self.add(f, 0, '.'.join(path + ['min']), '%g' % min(nums), '', '', 'derived')
                        self.add(f, 0, '.'.join(path + ['max']), '%g' % max(nums), '', '', 'derived')
            else:
                val, unit = self.scalar(str(obj)) if obj is not None else (None, '')
                if val is not None:
                    ln = find_line(path[-1] if path else 'item', obj)
                    self.add(f, ln, '.'.join(path), val, unit, lines[ln - 1].strip()[:240] if ln else '', 'config')

        walk(data, [])

    def parse_csv(self, f, lines):
        rows = list(csv.reader(io.StringIO(''.join(lines))))
        rows = [r for r in rows if r and any(c.strip() for c in r)]
        if len(rows) < 2:
            return
        header = [h.strip() for h in rows[0]]
        body = rows[1:]
        sel = list(enumerate(body, start=2))
        sel = sel[:30] + (sel[-30:] if len(sel) > 60 else sel[30:])
        for ln, r in sel:
            for c, cell in enumerate(r):
                if c >= len(header):
                    break
                val, unit = self.scalar(cell)
                if val is not None and re.search(r'\d', val):
                    self.add(f, ln, header[c], val, unit, ','.join(r)[:240], 'table')
        # column summaries (derived): last / min / max
        for c, h in enumerate(header):
            col = []
            for r in body:
                if c < len(r):
                    try:
                        col.append(float(r[c].replace(',', '')))
                    except ValueError:
                        pass
            if len(col) >= 2:
                tag = 'col:' + h
                self.add(f, len(lines), tag + '.last', '%g' % col[-1], '', '', 'derived')
                self.add(f, len(lines), tag + '.min', '%g' % min(col), '', '', 'derived')
                self.add(f, len(lines), tag + '.max', '%g' % max(col), '', '', 'derived')

    def parse_code(self, f, lines):
        pats = [
            (re.compile(r'add_argument\(\s*[\(["\']+(--)?(?P<key>' + IDENT + r')["\']?\s*[,)]'
                         r'(?:(?!\)).)*?default\s*=\s*(?P<val>[^,\)\n]+)'), 'argparse'),
            (re.compile(r'^\s*(?P<key>[A-Z][A-Z0-9_]{2,})\s*=\s*(?P<val>[^#\n]+)'), 'constant'),
            (re.compile(r'\b(?:manual_seed|random\.seed|np\.random\.seed|random\.seed)\(\s*(?P<val>\d+)\s*\)'), 'seed'),
            (re.compile(r'^\s*export\s+(?P<key>[A-Z][A-Z0-9_]{2,})\s*=\s*(?P<val>[^#\n]+)'), 'export'),
        ]
        for i, line in enumerate(lines, 1):
            s = line.strip()
            if not s or s.startswith('#'):
                continue
            for pat, kind in pats:
                for m in pat.finditer(line):
                    key = m.groupdict().get('key') or 'seed'
                    if kind == 'seed':
                        key = 'seed'
                    val, unit = self.scalar(m.group('val').split('#')[0])
                    if val is not None:
                        self.add(f, i, key, val, unit, s[:240], 'code')

    def shell_line(self, f, i, s, kind):
        """`--flag value`, `--flag=value`, `KEY=value` (also mid-line, e.g. after a command)."""
        for m in re.finditer(r'--(?P<key>' + IDENT + r')[ \t]*=[ \t]*(?P<val>[^\s\\]+)|--(?P<key2>' + IDENT + r')[ \t]+(?P<val2>[^\s\\]+)', s):
            key, val = m.group('key') or m.group('key2'), m.group('val') or m.group('val2')
            if '/' in val or re.search(r'\.(cfg|ya?ml|py|json|txt|sh|pt|pth|ckpt|csv|npy|log)$', val, re.I):
                continue                       # paths and file names are not settings
            v, unit = self.scalar(val)
            if v is not None:
                self.add(f, i, key, v, unit, s[:240], kind)
        for m in re.finditer(r'(?:(?<=^)|(?<=\s))(?:export\s+)?(?P<key>[A-Z][A-Z0-9_]{2,})=(?P<val>[^\s;]+)', s):
            v, unit = self.scalar(m.group('val'))
            if v is not None:
                self.add(f, i, m.group('key'), v, unit, s[:240], kind)
        for m in re.finditer(r'(?P<key>python3?|pip3?|conda|docker|git|cuda|nvcc)\s+(?:install\s+)?'
                             r'(?P<val>[\w\.\-]*(?:==|>=|=|@)?[\w\.]*)', s):
            if re.search(r'\d', m.group('val')):
                self.add(f, i, m.group('key') + '_version', m.group('val'), '', s[:240], kind)

    def parse_shell(self, f, lines):
        for i, line in enumerate(lines, 1):
            s = line.strip()
            if not s or s.startswith('#'):
                continue
            self.shell_line(f, i, s, 'script')

    SHELL_LIKE = re.compile(r'(?<![\w])--[\w.-]+\s|^\$|^(\S*/)?(python[\d.]*|bash|sh|zsh|torchrun|accelerate|deepspeed|'
                            r'srun|sbatch|mpirun|conda|pip[\d.]*|docker|export|nvidia-smi|wget|curl|git|make|java)\s')

    def parse_prose(self, f, lines, kinds):
        """Logs / notes / README: key <sep> number, version strings, hardware, commit hashes."""
        kv = re.compile(r'(?P<key>' + KEYPHRASE + r')[ \t]*(?:=|:|\bis\b|\bwas\b|\bwere\b|\bof\b|\bhas\b|\bwith\b|'
                       r'[ \t])' + r'[ \t\)\]]*(?P<val>' + NUM + r')(?P<unit>' + UNIT + r')?(?![A-Za-z0-9_])')
        ver = re.compile(r'(?P<key>' + KEYPHRASE + r')[ \t]*(?:==|~=|>=|<=|=|:|\bis\b|\bversion\b)[ \t]*'
                         r'(?:v)?(?P<val>\d+(?:\.\d+){1,3})' + r'(?![A-Za-z0-9_])')
        ver2 = re.compile(r'(?P<key>(?:[Pp]ython|[Cc][Uu][Dd][Aa]|[Cc]uDNN|[Pp]y[Tt]orch|[Tt]ensor[Ff]low|'
                          r'[Nn]umpy|[Oo]penCV|[Tt]ensorRT|[Uu]buntu|[Ww]indows|[Jj]ava|[Mm]aven|[Nn]ode|[Tt]orch|'
                          r'[Uu]ltralytics|[Tt]ransformers|[Cc]onda))\s+(?P<val>\d+(?:\.\d+){1,3})')
        hardware = re.compile(r'(?P<key>GPU|CPU|NVIDIA|GeForce|Intel|AMD|Apple|Xeon|Ryzen|EPYC|Tesla|Jetson)[ \t]*'
                              r'(?P<val>(?:RTX|GTX|Tesla|A100|H100|V100|A6000|T4|Orin|Nano|Ryzen|Xeon|Core|EPYC|'
                              r'M[1-4]|i[3579][- ]?\d{3,5}[A-Za-z0-9]*|Ultra)[ \t]*[A-Za-z0-9\- ]{0,24})')
        commit = re.compile(r'\b(?P<key>commit|revision|rev|checkout|git)[ \t:=]*(?P<val>[0-9a-f]{7,40})', re.I)
        time_pat = re.compile(r'(?P<key>[A-Za-z ]{0,24}(?:time|elapsed|took|duration|latency)[A-Za-z ]{0,12})'
                              r'[ \t:=]*(?P<val>\d[\d_]*(?:\.\d+)?)\s*(?P<unit>ms|s|min|h|hours?|minutes?|seconds?)\b', re.I)
        zh = re.compile(r'(?P<key>[\u4e00-\u9fff]{1,10}(?:率|数|量|度|大小|种子|轮|次数|版本|比例|尺寸|分辨率|阈值|步数|'
                        r'周期|权重|系数|精度|线程|卡|块|张|样本|类别|通道|层数|头数|维度|填充|裁剪|翻转))'
                        r'\s*(?:为|是|设为|设置为|等于|=|:|：)\s*'
                        r'(?P<val>' + NUM + r')\s*(?P<unit>%|张|个|条|次|轮|秒|毫秒|分钟|小时|像素|层|块|维|亿|万|千|s|ms|min|h)?')
        for i, line in enumerate(lines, 1):
            s = line.rstrip('\n')
            if not s.strip():
                continue
            body = s.strip()
            if body.startswith(('#', '//')):
                continue
            if self.SHELL_LIKE.search(body):        # echoed command line in a log: parse flags, not prose
                self.shell_line(f, i, body, 'script')
                if not re.match(r'^(\S*/)?(python|bash|sh|torchrun|accelerate|deepspeed|srun|mpirun)\b', body):
                    continue                       # pure command line: nothing else to harvest
            hw_spans = [m.span() for m in hardware.finditer(body)]
            for pat, kind in ((ver, 'version'), (ver2, 'version'), (kv, 'kv'), (hardware, 'hardware'),
                              (commit, 'commit'), (time_pat, 'time'), (zh, 'kv')):
                for m in pat.finditer(body):
                    if pat is kv and any(not (m.end() <= s or m.start() >= e) for s, e in hw_spans):
                        continue          # already captured as a hardware item
                    key = clean_key((m.groupdict().get('key') or '').strip().strip('=:.').strip())
                    if not key or norm_key(key) in STOP_KEYS:
                        continue
                    val = m.group('val').strip().strip(',;:')
                    if kind == 'hardware':
                        val = re.sub(r'\s+', ' ', val).strip()
                        self.add(f, i, key, val, '', body[:240], 'hardware')
                        continue
                    if pat is zh and not re.search(r'[\u4e00-\u9fff]', key):
                        continue
                    if kind == 'time' and not re.search(r'time|elapsed|took|duration|latency', key, re.I):
                        continue
                    # skip timestamps / dates
                    if re.match(r'^\d{4}-\d{2}-\d{2}', val) or re.match(r'^\d{2}:\d{2}', val):
                        continue
                    if pat is kv:
                        tail = body[m.end():m.end() + 1]
                        if tail and tail not in ' \t,;)]%/':
                            continue
                    self.add(f, i, key, val, (m.groupdict().get('unit') or ''), body[:240], kind if kind != 'kv' else kinds)

    # ------------------------------------------------------------ driver
    def run(self, files):
        """files: list of dicts with path, rel, ext, category, text, encoding."""
        for fdesc in files:
            f, ext = fdesc['rel'], fdesc['ext'].lower()
            ext = base_ext(f) or ext
            text = fdesc.get('text')
            if text is None or fdesc.get('category') == 'case':
                continue
            lines = text.splitlines(True)
            if ext in ('.yaml', '.yml', '.toml', '.ini', '.cfg', '.conf', '.config', '.env'):
                self.parse_kv_lines(f, lines, 'config')
            elif ext == '.json':
                self.parse_json(f, text, lines)
            elif ext in ('.csv', '.tsv'):
                self.parse_csv(f, lines)
            elif ext in ('.py', '.m', '.r', '.jl', '.c', '.cpp', '.h', '.java', '.sql'):
                self.parse_code(f, lines)
                if ext == '.py':
                    self.parse_kv_lines(f, lines, 'code')
            elif ext in ('.sh', '.bash', '.zsh', '.ps1', '.slurm', '.sbatch', '.bat', '.cmd'):
                self.parse_shell(f, lines)
                self.parse_kv_lines(f, lines, 'script')
            elif ext == '.jsonl':
                self.parse_json(f, text, lines)
            else:
                kind = {'log': 'log', 'data_doc': 'data_doc', 'draft': 'draft', 'note': 'note'}.get(fdesc['category'], 'text')
                self.parse_prose(f, lines, kind)
        # trim noise: drop items with bare year-like values and generic keys
        self.postprocess()
        return self.items

    def postprocess(self):
        keep = []
        for it in self.items:
            k = norm_key(it['key'])
            if k in STOP_KEYS:
                continue
            if re.fullmatch(r'(19|20)\d\d', it['value']) and k not in ('year',):
                continue
            if it['kind'] == 'hardware' and not re.search(r'[A-Za-z]', it['value']):
                continue
            keep.append(it)
        self.items = keep
        for n, it in enumerate(self.items, 1):
            it['id'] = 'E%03d' % n
        self.per_file = {}
        for it in self.items:
            self.per_file[it['file']] = self.per_file.get(it['file'], 0) + 1


def detect_conflicts(items):
    """Same normalised key, different values. Returns list of conflict dicts with severity."""
    by_key = {}
    for it in items:
        if it['kind'] == 'derived':
            continue
        by_key.setdefault(norm_key(it['key']), []).append(it)
    conflicts = []
    for k, group in by_key.items():
        vals = []
        for it in group:
            v = it['value']
            if not any(num_eq_local(v, x) for x in vals):
                vals.append(v)
        if len(vals) <= 1:
            continue
        time_varying = bool(TIME_VARYING.match(re.sub(r'^(train|val|valid|validation|test|eval|dev)_', '', k)))
        files = sorted(set(it['file'] for it in group))
        # a time series inside a single file (training log / metrics.csv) is not a conflict
        if time_varying and len(files) == 1:
            continue
        severity = 'info' if time_varying else 'high'
        if k == 'learning_rate':
            cfg_vals = set(it['value'] for it in group if it['kind'] in ('config', 'script', 'code'))
            log_vals = set(it['value'] for it in group if it['kind'] in ('log', 'kv'))
            if cfg_vals and not any(num_eq_local(c, l) for c in cfg_vals for l in log_vals):
                severity = 'high'
            else:
                severity = 'info'
        conflicts.append({'key': display_key(k), 'values': sorted(set(it['value'] for it in group)),
                          'severity': severity,
                          'evidence': [{'id': it['id'], 'file': it['file'], 'line': it['line'], 'value': it['value'],
                                        'raw': it['raw']} for it in group[:12]],
                          'n_items': len(group)})
    conflicts.sort(key=lambda c: (c['severity'] != 'high', c['key']))
    return conflicts


def num_eq_local(a, b):
    try:
        return abs(float(str(a).replace(',', '')) - float(str(b).replace(',', ''))) < 1e-12
    except ValueError:
        return str(a) == str(b)


def base_ext(name):
    """Extension used for dispatch; `config.yaml.txt` / `run.sh.txt` keep their original type."""
    low = name.lower()
    if low.endswith('.txt'):
        low = low[:-4]
    return os.path.splitext(low)[1]


def classify(rel, ext, text):
    """Guess the role of a file from its name, extension and content."""
    low = rel.lower()
    name = os.path.basename(low)
    ext = base_ext(name) or ext
    if ext in ('.yaml', '.yml', '.toml', '.ini', '.cfg', '.conf', '.config', '.env') or name in (
            'requirements.txt', 'environment.yml', 'package.json', 'pom.xml', 'dockerfile', 'makefile'):
        return 'config'
    if name == 'case.json':
        return 'case'
    if ext in ('.log', '.out', '.err') or re.search(r'(log|output|nohup|stdout|stderr|history)', name):
        return 'log'
    if ext in ('.py', '.m', '.r', '.jl', '.c', '.cpp', '.h', '.java', '.sql', '.ipynb'):
        return 'code'
    if ext in ('.sh', '.bash', '.zsh', '.ps1', '.bat', '.cmd', '.slurm', '.sbatch', '.bsub') or name in ('makefile', 'dockerfile'):
        return 'script'
    if ext in ('.csv', '.tsv') or (ext == '.json' and re.search(r'(result|metric|history|log)', name)):
        return 'table'
    if ext == '.json':
        return 'config'
    if re.search(r'(readme|dataset|data_|split|data-|数据|说明|label|annotation|数据集)', name):
        return 'data_doc'
    if re.search(r'(draft|manuscript|method|section|chapter|章节|原稿|初稿|paper|revision|实验|方法|正文)', name) \
            or ext in ('.tex', '.doc', '.docx'):
        return 'draft'
    if ext in ('.pdf',):
        return 'paper'
    if ext in ('.md', '.txt', '.rst', '.markdown'):
        return 'note'
    if ext in ('.png', '.jpg', '.jpeg', '.gif', '.bmp', '.tif', '.tiff', '.svg', '.mp4', '.npy', '.npz', '.pt',
               '.pth', '.ckpt', '.zip', '.tar', '.gz', '.h5', '.parquet', '.pkl', '.bin'):
        return 'binary'
    return 'other'


def write_index(items, path, max_lines=900):
    """Compact, model-readable index grouped by file: `E012  L12  key = value unit`."""
    by_file = {}
    for it in items:
        by_file.setdefault(it['file'], []).append(it)
    out = ['# Evidence index (auto-extracted; cite ids as evidence; never copy numbers from raw files)', '']
    n = 0
    for f in sorted(by_file):
        grp = by_file[f]
        out.append('## %s  (%d items)' % (f, len(grp)))
        shown = grp[:260] if len(grp) > 300 else grp
        if len(grp) > len(shown):
            shown = shown[:260] + grp[-40:]
        for it in shown:
            out.append('%s  L%-4s %s = %s%s' % (it['id'], it['line'], it['key'], it['value'],
                                                  (' ' + it['unit']) if it['unit'] else ''))
            n += 1
        if len(grp) > len(shown):
            out.append('... (%d more in evidence.json)' % (len(grp) - len(shown)))
        out.append('')
        if n > max_lines:
            out.append('... index truncated, see evidence.json for remaining files')
            break
    write_text(path, '\n'.join(out) + '\n')
    return n


def main(input_dir, work_dir, files):
    h = Harvester(input_dir)
    items = h.run(files)
    conflicts = detect_conflicts(items)
    write_json(os.path.join(work_dir, 'evidence.json'), {'n_items': len(items), 'items': items})
    n = write_index(items, os.path.join(work_dir, 'evidence_index.md'))
    write_json(os.path.join(work_dir, 'conflicts.json'), conflicts)
    return items, conflicts, n
