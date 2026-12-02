# -*- coding: utf-8 -*-
"""Script-side fallbacks so a usable, traceable chapter exists even when the model writes little.

- parse_authoring(): one file `work/authoring.md` holding facts, gaps, coverage and the marked-up draft.
- auto_facts():    a fact table straight from the evidence ledger (no model input needed).
- auto_gaps():     concrete author questions for unresolved value conflicts and missing reproduction items.
- auto_chapter():  a marked-up chapter assembled from facts (every number carries its fact marker).
- completion():     parameter table / conflict paragraph appended to a model draft that lacks them.

All text produced here goes through the same alignment checks as model-written text.
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import extract_evidence as ev  # noqa: E402
from skilllib import mask_non_numbers, number_tokens  # noqa: E402

HEAD = re.compile(r'(?im)^\s{0,3}#{1,6}\s*(facts?|fact table|事实表|事实|gaps?(?:\s+and\s+questions?)?|questions?|缺口|追问|'
                  r'coverage|覆盖|自评|draft|chapter|正文|章节|extra(?:\s*_?fields)?|契约补充)\s*#*\s*$')
LABEL = {'facts': 'facts', 'fact': 'facts', 'fact table': 'facts', '事实表': 'facts', '事实': 'facts',
         'gap': 'gaps', 'gaps': 'gaps', 'gaps and questions': 'gaps', 'question': 'gaps', 'questions': 'gaps',
         '缺口': 'gaps', '追问': 'gaps',
         'coverage': 'coverage', '覆盖': 'coverage', '自评': 'coverage',
         'draft': 'draft', 'chapter': 'draft', '正文': 'draft', '章节': 'draft',
         'extra': 'extra', 'extra fields': 'extra', 'extra_fields': 'extra', '契约补充': 'extra'}
FENCE = re.compile(r'```[a-zA-Z]*\s*\n(.*?)\n\s*```', re.S)
XSRC = '{{X:value taken from the evidence ledger; see fact_source_map.json and conflicts}}'

ZH = {'learning_rate': '学习率', 'batch_size': '批量大小', 'epochs': '训练轮数', 'optimizer': '优化器', 'momentum': '动量',
      'weight_decay': '权重衰减', 'dropout': 'dropout', 'seed': '随机种子', 'image_size': '输入分辨率', 'warmup_ratio': '预热比例',
      'warmup_epochs': '预热轮数', 'scheduler': '学习率调度', 'max_seq_length': '最大序列长度', 'max_length': '最大长度',
      'grad_accum': '梯度累积步数', 'gradient_accumulation_steps': '梯度累积步数', 'fp16': '混合精度（fp16）', 'amp': '混合精度',
      'precision': '数值精度', 'workers': '数据加载线程数', 'num_workers': '数据加载线程数', 'deterministic': '确定性模式',
      'num_classes': '类别数', 'layers': '层数', 'hidden_dim': '隐藏层维度', 'heads': '注意力头数', 'model': '模型',
      'backbone': '骨干网络', 'arch': '网络结构', 'pretrained': '预训练权重', 'checkpoint': '检查点', 'commit': '代码版本',
      'dataset': '数据集', 'train_set': '训练集', 'val_set': '验证集', 'test_set': '测试集', 'split': '数据划分',
      'gpu': 'GPU', 'cuda': 'CUDA 版本', 'cudnn': 'cuDNN 版本', 'torch': 'PyTorch 版本', 'pytorch': 'PyTorch 版本',
      'python': 'Python 版本', 'numpy': 'NumPy 版本', 'tensorflow': 'TensorFlow 版本', 'ubuntu': '操作系统',
      'augmentation': '数据增强', 'flip': '随机翻转', 'rotate': '随机旋转', 'normalize': '归一化', 'early_stop': '早停',
      'patience': '早停耐心值', 'max_steps': '最大训练步数', 'temperature': '温度系数', 'topk': 'Top-K', 'alpha': 'alpha',
      'beta': 'beta', 'gamma': 'gamma', 'eps': 'eps', 'iou_threshold': 'IoU 阈值', 'conf_threshold': '置信度阈值',
      'nms_threshold': 'NMS 阈值', 'threshold': '阈值'}
EN = {'cuda': 'CUDA', 'cudnn': 'cuDNN', 'torch': 'PyTorch', 'pytorch': 'PyTorch', 'fp16': 'mixed-precision training (fp16)',
      'amp': 'mixed-precision training', 'ubuntu': 'OS', 'grad_accum': 'gradient accumulation steps',
      'gradient_accumulation_steps': 'gradient accumulation steps', 'warmup_ratio': 'warm-up ratio',
      'max_seq_length': 'max sequence length', 'workers': 'data-loading workers', 'num_workers': 'data-loading workers',
      'iou_threshold': 'IoU threshold', 'conf_threshold': 'confidence threshold', 'nms_threshold': 'NMS threshold',
      'max_seq_len': 'max sequence length'}

SETTINGS_KEYS = ('gpu', 'cuda', 'cudnn', 'torch', 'pytorch', 'python', 'numpy', 'tensorflow', 'ubuntu', 'seed',
                 'precision', 'fp16', 'amp', 'deterministic', 'cudnn_benchmark', 'workers', 'num_workers')
RESULTS_KEYS = re.compile(r'(acc|accuracy|f1|precision|recall|miou|map|bleu|rouge|wer|cer|eer|psnr|ssim|fid|dice|iou|score|'
                          r'auroc|auc|edit_distance|loss$|mae|rmse)')
OTHER_KEYS = re.compile(r'^(run|exp|exp_name|experiment|output_dir|output|checkpoint|best_checkpoint|ckpt|save_dir|log_dir|name|'
                        r'project|wandb|mode)$')
LOG_LIKE = ('log', 'kv', 'time', 'text', 'note')


def label_of(key, zh):
    k = ev.norm_key(key)
    if k in ('geforce', 'gpu_name', 'gpu_device', 'device_name'):
        return 'GPU'
    if zh and k in ZH:
        return ZH[k]
    if k in EN:
        return EN[k]
    return k.replace('_', ' ')


def guard(line):
    """Kept for callers that append free text to a line: numbers without a fact marker get an explicit exemption."""
    bare = re.sub(r'\{\{[^{}]*\}\}', ' ', line)
    if number_tokens(mask_non_numbers(bare)):
        return line.rstrip() + XSRC
    return line


# ------------------------------------------------------------------ authoring.md
def _loads_tolerant(s):
    s = s.strip()
    if not s:
        return None
    for cand in (s, re.sub(r',\s*([\]}])', r'\1', s)):
        try:
            return json.loads(cand)
        except Exception:  # noqa
            continue
    raise ValueError('not valid JSON: ' + s[:80].replace('\n', ' '))


def parse_authoring(text):
    """Return {'facts': list|None, 'gaps': list|None, 'coverage': list|None, 'draft': str, 'errors': [str]}."""
    out = {'facts': None, 'gaps': None, 'coverage': None, 'extra': None, 'draft': '', 'errors': []}
    heads = list(HEAD.finditer(text))
    if heads:
        for i, m in enumerate(heads):
            body = text[m.end(): heads[i + 1].start() if i + 1 < len(heads) else len(text)]
            name = LABEL[m.group(1).strip().lower()]
            if name == 'draft':
                out['draft'] += (FENCE.sub(lambda x: x.group(1), body).strip() + '\n\n')
                continue
            fm = FENCE.search(body)
            try:
                out[name] = _loads_tolerant(fm.group(1) if fm else body)
            except ValueError as ex:
                out['errors'].append('%s: %s' % (name, ex))
        return out
    parsed = []
    for m in FENCE.finditer(text):
        try:
            parsed.append(_loads_tolerant(m.group(1)))
        except ValueError as ex:
            out['errors'].append(str(ex))
    for name, obj in zip(('facts', 'gaps', 'coverage'), parsed):
        out[name] = obj
    if len(parsed) >= 4 and isinstance(parsed[3], dict):
        out['extra'] = parsed[3]
    if FENCE.search(text):
        tail = text[list(FENCE.finditer(text))[-1].end():]
        head = text[:FENCE.search(text).start()]
        out['draft'] = (tail if tail.strip() else head).strip()
    return out


def norm_fact_rows(raw):
    """Accept dict rows or compact rows [element, name, value, unit, applies_to, source_type, evidence, note]."""
    rows = []
    if isinstance(raw, dict):
        raw = raw.get('facts') if isinstance(raw.get('facts'), list) else [raw]
    if not isinstance(raw, list):
        return rows
    for r in raw:
        if isinstance(r, dict):
            rows.append(r)
        elif isinstance(r, (list, tuple)) and len(r) >= 3:
            d = dict(element=r[0], name=r[1], value=r[2])
            for i, k in enumerate(('unit', 'applies_to', 'source_type', 'evidence', 'note'), 3):
                if len(r) > i and r[i] not in (None, ''):
                    d[k] = r[i]
            rows.append(d)
    return rows


def infer_source_type(evid, evid_map):
    """When the model gives no source_type, take it from the cited evidence."""
    if not evid:
        return 'author_confirm'
    k = evid_map[evid[0]].get('kind')
    fname = evid_map[evid[0]].get('file', '').lower()
    if k in ('config', 'code', 'script', 'table', 'draft', 'task', 'env', 'data_doc', 'log'):
        return k
    if re.search(r'(log|output|nohup|stdout|stderr)', fname):
        return 'log'
    return 'data_doc'


# ------------------------------------------------------------------ facts straight from evidence
SKIP_VALUE = re.compile(r'(/|\\\\|\.(py|txt|json|csv|ya?ml|sh|pt|pth|ckpt)$)', re.I)
# keys taken from running text are kept only when they read like a quantity a chapter would report
PROSE_KEYS = re.compile(r'(image|images|sample|samples|example|examples|class|classes|instance|object|objects|video|videos|'
                        r'frame|frames|pair|pairs|size|count|num|number|total|split|splits|dimension|resolution|dim|width|height|'
                        r'channel|channels|epoch|epochs|iteration|step|steps|acc|accuracy|f1|miou|map|precision|recall|'
                        r'iou|psnr|ssim|bleu|rouge|wer|cer|eer|dice|score|loss|crop|flip|augment|padding|rotat|normal|seed|'
                        r'参数|数量|张|个|类|幅|分辨率|维度|通道|准确率|精度|召回|轮|步|比例|占比|种子|大小|裁剪|翻转|增强|归一化)', re.I)
TRANSIENT = ('acc', 'loss', 'val_acc', 'train_acc', 'accuracy', 'val_loss', 'train_loss', 'lr', 'learning_rate', 'fps',
             'eta', 'time', 'iter_time', 'mem', 'gpu_mem', 'epoch', 'step', 'iter')
PRIORITY = {'config': 0, 'env': 0, 'script': 1, 'code': 2, 'version': 3, 'hardware': 4, 'kv': 5, 'log': 6, 'data_doc': 7,
            'table': 8, 'text': 9}


def element_of(key):
    k = ev.norm_key(key)
    toks = set(k.split('_'))
    if toks & {'batch', 'batchsize', 'batchsize'} or 'batch' in k or k in ('lr', 'learning_rate', 'epochs', 'optimizer'):
        return 'parameters'
    if toks & {'acc', 'accuracy', 'f1', 'precision', 'recall', 'miou', 'map', 'bleu', 'rouge', 'wer', 'cer', 'eer', 'psnr',
               'ssim', 'fid', 'dice', 'iou', 'score', 'auroc', 'auc', 'mae', 'rmse', 'top1', 'top5'} or \
            any(t in ('acc', 'accuracy') or t.endswith('_accuracy') or t.startswith('acc@') for t in toks):
        return 'results'
    if OTHER_KEYS.match(k):
        return 'other'
    if k in SETTINGS_KEYS or ev.VERSION_RE.match(k) or re.search(r'(gpu|a100|h100|v100|rtx|tesla|cpu|a6000|t4|orin|nvidia|'
                                                                 r'hardware|device)', k):
        return 'settings'
    if toks & {'dataset', 'datasets', 'split', 'splits', 'images', 'samples', 'examples', 'augmentation', 'flip', 'rotate',
               'crop', 'normalize', 'resize', 'shuffle', 'subset', 'num_classes', 'classes'} or \
            toks & {'train', 'val', 'test', 'validation'} and (
                toks & {'set', 'sets', 'split', 'size', 'num', 'n', 'count', 'images', 'samples', 'examples'} or
                k.split('_')[-1] in ('train', 'training', 'val', 'validation', 'test', 'testing')):
        return 'datasets'
    if re.search(r'(baseline|yolo|ssd|faster|mask_|retinanet|swin|beit|deit|competitor|sota|compare)', k):
        return 'baselines'
    if re.search(r'(commit|requirement|docker|image|env$)', k):
        return 'repro_limits'
    return 'parameters'


def auto_facts(items, limit=70):
    """Fact table from the ledger: one fact per normalised key, config/script evidence preferred."""
    best, order = {}, []
    for it in items:
        k = ev.norm_key(it['key'])
        v = str(it['value']).strip()
        if not k or k in ev.STOP_KEYS or (ev.TIME_VARYING.match(k) and it['kind'] in LOG_LIKE):
            continue
        if len(v) > 48 or not v or SKIP_VALUE.search(v):
            continue
        prose = it['kind'] in ('data_doc', 'text', 'note', 'draft')
        if prose and not PROSE_KEYS.search(k):
            continue
        if it['kind'] in LOG_LIKE and k in TRANSIENT:
            continue
        run_level = bool(re.search(r'(test_|eval_|best_|final_|cuda|cudnn|torch|pytorch|python|gpu|driver)', k))
        # per-epoch log lines, CSV rows and column statistics repeat what config and the run-level facts hold
        if it['kind'] in ('log', 'version', 'table', 'derived') and not run_level and (
                ev.TIME_VARYING.match(k) or k in TRANSIENT or k in ('runs', 'mean', 'std', 'average', 'epoch', 'val_acc',
                                                                       'train_acc') or
                re.search(r'(_loss|col_epoch|_loss_)', k)):
            continue
        # the chapter being revised is not evidence of the experiment: use its values only when nothing else has them
        if it['kind'] == 'draft':
            continue
        p = PRIORITY.get(it['kind'], 5)
        if k not in best:
            best[k] = [p, [it]]
            order.append(k)
        elif p < best[k][0]:
            best[k] = [p, [it]]
        elif p == best[k][0] and len(best[k][1]) < 3 and not any(x['value'] == v for x in best[k][1]):
            best[k][1].append(it)
    facts = []
    for k in order[:limit]:
        its = best[k][1]
        base = its[0]
        same = [x for x in its if x['value'] == base['value']]
        k2 = base.get('kind')
        st = ('config' if k2 == 'config' else 'code' if k2 == 'code' else 'script' if k2 == 'script'
              else 'env' if k2 == 'env' else 'table' if k2 == 'table'
              else 'log' if k2 in ('log', 'version', 'hardware', 'time') else 'data_doc')
        el = element_of(k)
        f = dict(id='F%03d' % (len(facts) + 1), element=el, name=k, value=base['value'], unit=base.get('unit') or '',
                 applies_to='', source_type=st, evidence=[x['id'] for x in same], in_table=el not in ('results', 'other', 'steps'),
                 note='', text='', resolves_conflict=False, _auto=True)
        if len(its) > len(same):
            f['note'] = 'other values in the materials: ' + ', '.join(
                '%s (%s)' % (x['value'], os.path.basename(x['file'])) for x in its if x['value'] != base['value'])
        f['_n'] = dict(f)
        facts.append(f)
    # a table column summarised as last/min/max: report "last" only
    last = set(f['name'] for f in facts if f['name'].endswith('_last'))
    facts = [f for f in facts if not (f['name'].endswith(('_min', '_max')) and
                                      (f['name'][:-4] + '_last' in last or f['name'][:-4] in last))]
    # a value that is contained in another fact's value (RTX 3090 inside "NVIDIA GeForce RTX 3090") adds nothing
    vals = [f['value'] for f in facts]
    facts = [f for f in facts if not any(f['value'] != o and f['value'] in o for o in vals)]
    for f in facts:
        if re.search(r'(^col_)?(loss|acc|accuracy|f1|miou)', f['name']):
            f['element'], f['in_table'] = 'results', False
        elif re.search(r'(^col_)?(epoch|step|iter)', f['name']):
            f['element'], f['in_table'] = 'other', False
    return facts


# ------------------------------------------------------------------ questions the script can ask
def _already_asked(gaps, words):
    blob = ' '.join((g.get('question') or '') + ' ' + (g.get('impact') or '') for g in gaps).lower()
    return any(w in blob for w in words)


def auto_gaps(conflicts, items, zh, existing, facts):
    """Questions for (a) value conflicts nobody has asked about, (b) reproduction items absent from the ledger."""
    gaps = []
    used = set()
    for g in existing:
        used.update(g.get('evidence') or [])
    for c in conflicts:
        if c.get('severity') != 'high' or set(e['id'] for e in c['evidence']) & used:
            continue
        evs = c['evidence']
        if zh:
            where = '、'.join('%s 为 %s' % (os.path.basename(e['file']), e['value']) for e in evs)
            q = '参数“%s”在不同材料中取值不一致（%s）。实验实际运行时使用的是哪个值？是否在命令行覆盖了配置？' % (
                c['key'].replace('_', ' '), where)
            imp = '该参数决定训练与评测条件，写错会使结果无法复现，也会让读者按错误的设置重做实验。'
        else:
            where = '; '.join('%s has %s' % (os.path.basename(e['file']), e['value']) for e in evs)
            q = 'Parameter "%s" has different values in the materials (%s). Which one was actually used at run time, ' \
                'and was the config overridden on the command line?' % (c['key'].replace('_', ' '), where)
            imp = 'This parameter sets the training or evaluation condition; a wrong value makes the result ' \
                  'impossible to reproduce.'
        gaps.append(dict(id='GA%03d' % (len(gaps) + 1), element='parameters', kind='conflict', question=q, impact=imp,
                         evidence=[e['id'] for e in evs], placeholder='', status='open', _auto=True))
    keys = set(ev.norm_key(it['key']) for it in items)
    raws = ' '.join(str(it.get('raw') or '') for it in items).lower()
    has_script = any(it.get('kind') == 'script' for it in items)
    checks = [
        ('commit', ['commit', 'revision', '代码版本', '提交', '哈希', 'hash', 'version control'],
         any(k in keys for k in ('commit', 'git_commit', 'revision', 'rev')) or re.search(r'\b[0-9a-f]{7,40}\b', raws) is not None,
         '代码版本（仓库提交哈希）是多少？', 'What is the code revision (repository commit hash)?',
         '没有代码版本，读者无法确定应运行哪一版实现。', 'Without the revision a reader cannot tell which implementation to run.'),
        ('dependencies', ['依赖', '环境', 'requirement', 'dependenc', 'environment', 'conda', 'pip', '软件版本', 'library version'],
         bool(re.search(r'(requirements|pip install|conda (install|env)|environment\.yml|setup\.py|pyproject)', raws)),
         '能否提供依赖清单或环境导出文件（如 requirements.txt、environment.yml）？',
         'Can you provide the dependency list or an exported environment (requirements.txt, environment.yml)?',
         '缺少依赖版本，软件环境无法还原，结果可能因库版本不同而变化。',
         'Without dependency versions the software environment cannot be rebuilt.'),
        ('command', ['启动命令', 'command', 'run the experiment', '运行命令', '复现命令', 'how to run'],
         has_script or bool(re.search(r'(python[\d.]* -m|python[\d.]* [\w/]+\.py|torchrun|accelerate launch)', raws)),
         '完整的训练与评测启动命令是什么？', 'What are the exact commands for training and evaluation?',
         '没有启动命令，读者无法确定配置文件、GPU 数量等运行参数如何传入。',
         'Without the launch commands a reader cannot tell which config and hardware settings were applied.'),
        ('baseline', ['基线', '对照方法', 'baseline', 'comparison method', 'compared with'],
         any(re.search(r'(baseline|yolo|ssd|faster|retinanet|swin|beit|deit|competitor|sota)', k) for k in keys),
         '是否有对照方法？若有，请给出名称、版本、是否使用相同的数据划分与训练预算，以及评价指标的统计方式。',
         'Are there baseline methods? If so, give their names and versions, whether they used the same data splits and '
         'training budget, and how the metrics were aggregated.',
         '没有基线信息，正文不能出现“优于基线”一类的结论，结果也无法与已有工作比较。',
         'Without baseline information the chapter cannot claim improvements, and the result cannot be positioned.'),
    ]
    for tag, words, found, qz, qe, iz, ie in checks:
        if found or _already_asked(existing, words) or _already_asked(gaps, words):
            continue
        gaps.append(dict(id='GA%03d' % (len(gaps) + 1), element='baselines' if tag == 'baseline' else 'repro_limits',
                         kind='missing', question=qz if zh else qe, impact=iz if zh else ie, evidence=[], placeholder='',
                         status='open', _auto=True))
    return gaps


# ------------------------------------------------------------------ chapter from facts
def _nm(f, zh):
    return label_of(f['name'], zh) if f.get('_auto') else (f['name'] or f['value'])


def _unit(f, zh):
    return (' ' + f['unit']) if f['unit'] and not zh else (f['unit'] if f['unit'] else '')


def auto_chapter(facts, conflicts, gaps, lang):
    zh = lang == 'zh'
    out = []
    by = {}
    for f in facts:
        by.setdefault(f['element'], []).append(f)

    def val(f):
        return '%s{{%s}}' % (f['value'], f['id'])

    st = by.get('settings', [])
    if st:
        out += ['## ' + ('实验设置' if zh else 'Experimental setup'), '']
        parts, rest = [], []
        for f in st:
            nm = _nm(f, zh)
            if len(f['value']) <= 24 and not re.search(r'[\n;]', f['value']):
                parts.append(('%s为 %s%s' if zh else '%s is %s%s') % (nm if zh else nm[:1].upper() + nm[1:], val(f), _unit(f, zh)))
            else:
                rest.append('- %s%s%s%s' % (nm, '：' if zh else ': ', val(f), _unit(f, zh)))
        if parts:
            out.append(('本节列出材料中记录的运行条件：' + '，'.join(parts) + '。各项来源见随稿参数表。') if zh else
                       ('This section lists the run conditions recorded in the materials: ' + '; '.join(parts) +
                        '. Sources are given in the parameter table that accompanies the chapter.'))
        out += rest + ['']
    for el, hz, he in (('datasets', '数据集与划分', 'Datasets and splits'), ('results', '材料中记录的结果', 'Results recorded in the materials')):
        fl = by.get(el, [])
        if fl:
            out += ['## ' + (hz if zh else he), '']
            for f in fl:
                out.append('- %s%s%s%s' % (_nm(f, zh), '：' if zh else ': ', val(f), _unit(f, zh)))
            out.append('')
    pr = [f for f in by.get('parameters', []) + by.get('baselines', []) + by.get('other', []) + by.get('repro_limits', [])
          if f.get('in_table', True)]
    if pr:
        out += ['## ' + ('参数' if zh else 'Parameters'), '',
                '| %s | %s | %s |' % ('参数' if zh else 'Parameter', '取值' if zh else 'Value', '单位' if zh else 'Unit'),
                '|---|---|---|']
        for f in pr:
            out.append('| %s | %s | %s |' % (_nm(f, zh), val(f), _unit(f, zh)))
        out.append('')
    hi = [c for c in conflicts if c.get('severity') == 'high']
    if hi:
        out += conflict_lines(hi, gaps, zh)
    return '\n'.join(out).strip() + '\n'


def conflict_lines(conflicts, gaps, zh):
    out = ['## ' + ('取值不一致的参数' if zh else 'Parameters with inconsistent values'), '']
    for c in conflicts:
        g = next((x for x in gaps if set(x.get('evidence') or []) & set(e['id'] for e in c['evidence'])), None)
        if zh:
            where = '、'.join('%s 为 %s' % (os.path.basename(e['file']), e['value']) for e in c['evidence'])
            s = '“%s”在不同材料中的取值不一致（%s）。' % (c['key'].replace('_', ' '), where)
            tail = '正文中未替作者裁决，需确认后统一取值。'
        else:
            where = '; '.join('%s has %s' % (os.path.basename(e['file']), e['value']) for e in c['evidence'])
            s = '"%s" is recorded with different values in the materials (%s). ' % (c['key'].replace('_', ' '), where)
            tail = 'The chapter does not decide for the author; the value needs to be confirmed.'
        s += XSRC + (('{{%s}} ' % g['id']) if g else '') + tail
        out.append('- ' + s)
    out.append('')
    return out


def completion(draft, facts, conflicts, gaps, lang):
    """What a model draft lacks: a parameter table, a paragraph on conflicting values."""
    add = []
    zh = lang == 'zh'
    has_table = sum(1 for ln in draft.split('\n') if ln.strip().startswith('|')) >= 4
    cited = set(re.findall(r'\{\{\s*(F\d+)\s*\}\}', draft))
    rows = [f for f in facts if f.get('in_table', True) and f['id'] not in cited
            and f['source_type'] not in ('material_gap',)]
    if not has_table and len(rows) >= 3:
        add += ['## ' + ('参数' if zh else 'Parameters'), '',
                '| %s | %s | %s | %s |' % (('参数', '取值', '单位', '作用对象') if zh else
                                          ('Parameter', 'Value', 'Unit', 'Applies to')),
                '|---|---|---|---|']
        for f in rows:
            add.append('| %s | %s{{%s}} | %s | %s |' % (f['name'] or f['value'], f['value'], f['id'], _unit(f, zh),
                                                        f.get('applies_to') or ''))
        add.append('')
    text = re.sub(r'\{\{[^{}]*\}\}', '', draft)
    miss = [c for c in conflicts if c.get('severity') == 'high' and not all(v in text for v in c['values'][:2])]
    if miss:
        add += conflict_lines(miss, gaps, zh)
    return ('\n' + '\n'.join(add)) if add else ''


def confirm_list_md(gaps, lang):
    zh = lang == 'zh'
    if not gaps:
        return ''
    out = ['---', '', '## ' + ('作者待确认项（非正文，定稿前删除）' if zh else
                               'For the author to confirm (not part of the chapter; delete before submission)'), '']
    for g in gaps:
        out.append('- **%s** %s' % (g['id'], g['question']))
    return '\n'.join(out) + '\n'
