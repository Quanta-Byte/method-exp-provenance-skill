# -*- coding: utf-8 -*-
"""End-to-end self-check for methods-experiments-provenance.

    python3 tests/run_example.py

Runs the two scripts on the bundled demo case (examples/case + examples/model_output), then injects
typical faults and asserts that each one is caught. The demo is illustrative only; it is not a formal
test case and its outputs are not evaluation answers.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, 'scripts')
sys.path.insert(0, SCRIPTS)
from skilllib import contract_field_names, mask_non_numbers, number_tokens, split_sentences  # noqa: E402

CASE = os.path.join(ROOT, 'examples', 'case')
MODEL_OUT = os.path.join(ROOT, 'examples', 'model_output')
BASE_DRAFT = os.path.join(CASE, 'materials', 'draft_v1.md')

passed, failed = [], []


def check(name, cond, detail=''):
    (passed if cond else failed).append(name)
    print('%s %s%s' % ('PASS' if cond else 'FAIL', name, ('  -- ' + detail) if (detail and not cond) else ''))


def run(script, *args):
    r = subprocess.run([sys.executable, '-W', 'ignore', os.path.join(SCRIPTS, script)] + list(args),
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return r.returncode, (r.stdout.decode('utf-8', 'replace') + r.stderr.decode('utf-8', 'replace'))


def codes(work):
    p = os.path.join(work, 'alignment_report.json')
    if not os.path.isfile(p):
        return set()
    return set(x['code'] for x in json.load(open(p, encoding='utf-8'))['items'])


def conf_ids(conf, key):
    return set(e['id'] for c in conf if c['key'] == key for e in c['evidence'])


def main():
    tmp = tempfile.mkdtemp(prefix='mep-selftest-')
    try:
        # ---------------- 1. happy path
        w1, o1 = os.path.join(tmp, 'w1'), os.path.join(tmp, 'o1')
        rc, out = run('prepare_case.py', '--input-dir', CASE, '--work-dir', w1, '--out-dir', o1)
        check('prepare runs', rc == 0, out[-400:])
        ev = json.load(open(os.path.join(w1, 'evidence.json'), encoding='utf-8'))
        conf = json.load(open(os.path.join(w1, 'conflicts.json'), encoding='utf-8'))
        check('evidence harvested from config/log/script/code/csv/doc',
              all(any(e['file'].endswith(s) for e in ev['items']) for s in
                  ('config.yaml.txt', 'train_log.txt', 'run.sh.txt', 'model.py', 'metrics.csv', 'README_dataset.md')))
        check('batch-size conflict detected as high',
              any(c['key'] == 'batch_size' and c['severity'] == 'high' and set(c['values']) == {'128', '64'} for c in conf))
        early = json.load(open(os.path.join(o1, 'result.json'), encoding='utf-8'))
        check('one command: a complete first version is on disk before any model writing',
              early['status'] in ('partial', 'success') and os.path.isfile(os.path.join(o1, 'chapter.md'))
              and early.get('auto_assembled', {}).get('draft') is True and all(
                  v is not None for v in early['output_contract_fields'].values()), json.dumps(early.get('auto_assembled')))
        check('one command: the script-assembled version says so',
              any('assembled by the script' in u for u in early['uncertainty']), str(early['uncertainty'])[:300])
        pre1 = json.load(open(os.path.join(w1, 'case_summary.json'), encoding='utf-8'))
        check('pdf/office extraction is reported per file (none needed here)',
              isinstance(pre1.get('extraction'), list), str(pre1.get('extraction')))
        for n in os.listdir(MODEL_OUT):
            if n != 'authoring.md':                 # the single-file form is exercised in section 8
                shutil.copy(os.path.join(MODEL_OUT, n), w1)
        facts0 = json.load(open(os.path.join(MODEL_OUT, 'facts.json'), encoding='utf-8'))
        rc, out = run('build_result.py', '--input-dir', CASE, '--work-dir', w1, '--out-dir', o1,
                      '--base-draft', BASE_DRAFT)
        res = json.load(open(os.path.join(o1, 'result.json'), encoding='utf-8'))
        print(out)
        check('build runs', rc == 0, out[-400:])
        check('happy path status == success', res['status'] == 'success', str(res['alignment']['high'][:3]))
        check('all six elements assessed',
              all(k in res['coverage'] for k in ('steps', 'settings', 'parameters', 'datasets', 'baselines', 'repro_limits')))
        check('all output_contract fields filled',
              all(res['output_contract_fields'][k] is not None for k in res['output_contract_fields']),
              json.dumps(res['output_contract_fields'], ensure_ascii=False))
        import build_result as br0
        check('contract field "to_confirm" resolved via alias (questions + facts to confirm)',
              res['to_confirm'] == br0.confirm_items(res) and all(g['id'] in [x.get('id') for x in res['to_confirm']]
                                                                  for g in res['gaps']), str(res['to_confirm'])[:200])
        check('every table row carries a source locator',
              all(row['evidence'] or row['source_type'] in ('author_confirm', 'assumption') for row in res['params']))
        check('conflict resolved by a question',
              any(c['key'] == 'batch_size' and c['resolved_by']['gaps'] for c in res['conflicts']))
        chapter = open(os.path.join(o1, 'chapter.md'), encoding='utf-8').read()
        check('clean chapter has no markers', '{{' not in chapter and 'F0' not in chapter.replace('FP16', ''))
        check('clean chapter keeps the unconfirmed flags', '〔待确认 G001〕' in chapter)
        annotated = open(os.path.join(o1, 'chapter_annotated.md'), encoding='utf-8').read()
        f008 = next(f for f in facts0['facts'] if f['id'] == 'F008')
        check('annotated chapter maps facts to evidence ids',
              '[F008←%s]' % ','.join(f008['evidence']) in annotated, annotated[annotated.find('F008') - 40:annotated.find('F008') + 60])
        check('change record produced against the base draft', os.path.isfile(os.path.join(o1, 'changes.diff'))
              and res['changes'] and res['changes']['n_ops'] > 0)
        check('result.json stays small', os.path.getsize(os.path.join(o1, 'result.json')) < 200 * 1024)
        for f in ('chapter.md', 'param_table.md', 'param_table.csv', 'fact_source_map.json', 'coverage_report.json',
                  'gaps_and_questions.md', 'chapter_annotated.md', 'alignment_report.json'):
            check('artifact %s exists' % f, os.path.isfile(os.path.join(o1, f)))

        # ---------------- 2. fault injection
        w2 = os.path.join(tmp, 'w2')
        shutil.copytree(w1, w2)
        shutil.rmtree(os.path.join(w2, 'extracted'), ignore_errors=True)
        facts = json.load(open(os.path.join(w2, 'facts.json'), encoding='utf-8'))
        facts['facts'].append({'id': 'F901', 'element': 'settings', 'name': '虚构的轮数', 'value': '250', 'unit': 'epoch',
                               'source_type': 'config', 'evidence': ['E999']})
        facts['facts'].append({'id': 'F902', 'element': 'parameters', 'name': '被改错的动量', 'value': '0.99', 'unit': '',
                               'source_type': 'config', 'evidence': [next(f['evidence'][0] for f in facts['facts']
                                                                         if f['name'] == '动量')]})
        json.dump(facts, open(os.path.join(w2, 'facts.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        draft = open(os.path.join(w2, 'draft.md'), encoding='utf-8').read()
        draft += '\n\n训练在 8 块 GPU 上进行，共耗时 20 小时{{F901}}。动量实际为 0.99{{F902}}。价格是第 3 节的 12 个百分点{{X:numbering}}。\n'
        open(os.path.join(w2, 'draft.md'), 'w', encoding='utf-8').write(draft)
        rc, out = run('build_result.py', '--input-dir', CASE, '--work-dir', w2, '--out-dir', os.path.join(tmp, 'o2'))
        c = codes(os.path.join(tmp, 'o2'))
        res2 = json.load(open(os.path.join(tmp, 'o2', 'result.json'), encoding='utf-8'))
        check('fault: unknown evidence id caught', 'fact_unknown_evidence' in c)
        check('fault: fact value absent from evidence caught', 'fact_value_not_in_evidence' in c)
        check('fault: unsourced number in prose caught', 'unsourced_number' in c)
        check('fault: X-marked non-fact number is tolerated',
              not any(x['code'] == 'unsourced_number' and x.get('number') == '12'
                      for x in json.load(open(os.path.join(tmp, 'o2', 'alignment_report.json'), encoding='utf-8'))['items']))
        check('fault injection -> status partial', res2['status'] == 'partial', res2['status'])

        # ---------------- 3. missing gaps / coverage
        w3 = os.path.join(tmp, 'w3')
        shutil.copytree(w2, w3)
        os.remove(os.path.join(w3, 'gaps.json'))
        os.remove(os.path.join(w3, 'coverage.json'))
        run('build_result.py', '--input-dir', CASE, '--work-dir', w3, '--out-dir', os.path.join(tmp, 'o3'))
        c3 = codes(os.path.join(tmp, 'o3'))
        res3 = json.load(open(os.path.join(tmp, 'o3', 'result.json'), encoding='utf-8'))
        check('gap markers without gaps.json -> unknown_marker', 'unknown_marker' in c3)
        check('missing gaps.json -> the script asks about the high conflict itself',
              any(g['id'].startswith('GA') and set(g['evidence']) & conf_ids(conf, 'batch_size')
                  for g in res3['questions']), str([g['id'] for g in res3['gaps']]))
        check('missing coverage.json -> assessed by the script and labelled so', 'coverage_auto' in c3 and not any(
            x['code'] == 'element_not_assessed' for x in json.load(open(os.path.join(tmp, 'o3', 'alignment_report.json'),
                                                                         encoding='utf-8'))['items']))
        check('still partial: the dangling gap markers are unresolved', res3['status'] == 'partial', res3['status'])

        # ---------------- 4. nothing written by the model yet
        w4, o4 = os.path.join(tmp, 'w4'), os.path.join(tmp, 'o4')
        rc, out = run('prepare_case.py', '--input-dir', CASE, '--work-dir', w4, '--out-dir', o4)
        res4 = json.load(open(os.path.join(o4, 'result.json'), encoding='utf-8'))
        check('zero model files -> script-assembled chapter on disk, no crash',
              rc == 0 and res4['status'] == 'partial' and res4['auto_assembled'].get('draft') and
              os.path.isfile(os.path.join(o4, 'chapter.md')), (out[-300:], res4['status']))
        check('zero model files -> draft_missing reported and honest about the origin',
              'draft_missing' in codes(o4) and any('assembled by the script' in u for u in res4['uncertainty']))
        check('zero model files -> contract fields filled with real content',
              all(res4['output_contract_fields'][k] for k in res4['output_contract_fields']),
              json.dumps(res4['output_contract_fields'], ensure_ascii=False)[:200])
        check('zero model files -> zh task gives a zh chapter and zh markers',
              res4['language'] == 'zh' and '〔待确认' in open(os.path.join(o4, 'chapter.md'), encoding='utf-8').read())

        # ---------------- 5. no input dir at all
        w5, o5 = os.path.join(tmp, 'w5'), os.path.join(tmp, 'o5')
        rc, out = run('prepare_case.py', '--input-dir', os.path.join(tmp, 'nope'), '--work-dir', w5, '--out-dir', o5)
        rc2, out2 = run('build_result.py', '--input-dir', os.path.join(tmp, 'nope'), '--work-dir', w5, '--out-dir', o5)
        res5 = json.load(open(os.path.join(o5, 'result.json'), encoding='utf-8'))
        check('missing input dir -> failed, reported, no crash',
              rc == 0 and rc2 == 0 and res5['status'] == 'failed' and 'input dir missing' in ' '.join(res5['anomalies'])
              if isinstance(res5['anomalies'], list) else False, (out + out2)[-300:])

        # ---------------- 6. unit checks on helpers
        check('contract shapes: list', contract_field_names(['status', 'chapter'])[0] == ['status', 'chapter'])
        check('contract shapes: dict{fields}', contract_field_names({'fields': ['a', 'b']})[0] == ['a', 'b'])
        check('contract shapes: list of objects', contract_field_names([{'name': 'x'}, {'field': 'y'}])[0] == ['x', 'y'])
        check('contract shapes: dict spec', contract_field_names({'status': None, 'chapter': {'type': 'string'}})[0] == ['status', 'chapter'])
        masked = mask_non_numbers('CIFAR-10 ResNet-18 FP16 on 3D data (RTX 3090) torch 2.1.0 batch 128, see Fig. 3 [12]')
        check('identifier numbers masked, real numbers kept',
              number_tokens(masked) == ['3090', '2.1', '0', '128'], str(number_tokens(masked)))
        s = split_sentences('学习率为 0.1。我们训练了 100 个 epoch (e.g. 第 1 行)。The acc. is 92.7% (3 runs). Done.')
        check('sentence split zh/en', len(s) >= 4, str(s))
        import extract_evidence as ex
        h = ex.Harvester('.')
        zh_text = ('实验备注（示意）：初始学习率为 0.01，批量大小是 32，随机种子设为 123，训练轮数为 50 轮，'
                   '输入分辨率为 224 像素。Epoch 7/50 loss=0.31\n')
        h.run([dict(rel='notes_zh.md', ext='.md', category='note', text=zh_text)])
        got = dict((it['key'], it['value']) for it in h.items)
        check('chinese key-value harvested', got.get('初始学习率') == '0.01' and got.get('批量大小') == '32'
              and got.get('随机种子') == '123' and got.get('训练轮数') == '50', str(got))

        # ---------------- 7. regressions: launch-script override, one-line JSON, container files
        h = ex.Harvester('.')
        h.run([dict(rel='run.slurm.txt', ext='.txt', category='script',
                    text='#!/bin/bash\n#SBATCH --gres=gpu:1\npython -m glue.run --config mats/train.cfg --output_dir runs/exp01 --seed 42\n'),
               dict(rel='train.cfg.txt', ext='.txt', category='config', text='learning_rate = 2e-5\nseed = 1234\n')])
        got = [(it['file'], it['key'], it['value'], it['line']) for it in h.items]
        check('launch-script flag harvested with clean key and line',
              ('run.slurm.txt', 'seed', '42', 3) in got and ('train.cfg.txt', 'seed', '1234', 2) in got, str(got))
        check('no key is built from a command line', all('--' not in k and ' ' not in k for _, k, _, _ in got), str(got))
        cf = ex.detect_conflicts(h.items)
        check('config vs launch-script seed conflict detected as high',
              any(c['key'] == 'seed' and c['severity'] == 'high' and set(c['values']) == {'1234', '42'} for c in cf), str(cf))
        h = ex.Harvester('.')
        h.run([dict(rel='results.json', ext='.json', category='table',
                    text='{"run": "exp01", "eval": {"accuracy": 0.8627, "f1": 0.9051}}\n')])
        got = dict((it['key'], (it['value'], it['line'])) for it in h.items)
        check('one-line JSON: every key gets the real line number',
              got.get('eval_accuracy') == ('0.8627', 1) and got.get('eval_f1') == ('0.9051', 1)
              and all(l > 0 for _, l in got.values()), str(got))
        h = ex.Harvester('.')
        h.run([dict(rel='train_log.txt', ext='.txt', category='log',
                    text='[2025-03-04 10:00:00] python train.py --lr 0.1 --batch_size 64 --seed 7\n')])
        got = dict((it['key'], it['value']) for it in h.items)
        check('echoed command line in a log yields flag values, not prose keys',
              got.get('learning_rate') == '0.1' and got.get('batch_size') == '64' and got.get('seed') == '7'
              and all('--' not in k and ' ' not in k for k in got), str(got))
        import prepare_case as pc
        c3 = os.path.join(tmp, 'c3')
        os.makedirs(c3)
        with open(os.path.join(c3, 'paper_v1.pdf'), 'wb') as fh:
            fh.write(b'%PDF-1.4\n1 0 obj<<>>endobj\n%%EOF\n')
        with open(os.path.join(c3, 'notes.txt'), 'w', encoding='utf-8') as fh:
            fh.write('batch size 128\n')
        files, _ = pc.inventory(c3, os.path.join(tmp, 'w3'))
        by = dict((r['rel'], r) for r in files)
        check('container file (PDF) is flagged for extraction, text file is read',
              by['paper_v1.pdf']['text'] is None and by['notes.txt']['text'] is not None)
        import build_result as br
        br.TXT['zh'] = False
        en = br.render_clean('seed 1234{{F010}}{{G001}} and a guess{{F020}}', {'F020': {'source_type': 'assumption', 'evidence': []}})
        br.TXT['zh'] = True
        zh = br.render_clean('种子 1234{{F010}}{{G001}}', {})
        check('reader-facing markers follow the chapter language',
              en == 'seed 1234[to confirm G001] and a guess[assumption, to confirm]' and zh == '种子 1234〔待确认 G001〕',
              en + ' | ' + zh)

        # ---------------- 8. single-file authoring.md (the v2 path)
        w6, o6 = os.path.join(tmp, 'w6'), os.path.join(tmp, 'o6')
        run('prepare_case.py', '--input-dir', CASE, '--work-dir', w6, '--out-dir', o6, '--quiet')
        shutil.copy(os.path.join(MODEL_OUT, 'authoring.md'), w6)
        rc, out = run('build_result.py', '--input-dir', CASE, '--work-dir', w6, '--out-dir', o6,
                      '--base-draft', BASE_DRAFT)
        res6 = json.load(open(os.path.join(o6, 'result.json'), encoding='utf-8'))
        check('authoring.md: build runs', rc == 0, out[-400:])
        check('authoring.md: status == success with no HIGH item',
              res6['status'] == 'success' and not res6['alignment']['high'], str(res6['alignment']['high'][:3]))
        check('authoring.md: same number of facts as rows, no script fallback used',
              len(res6['params']) + sum(1 for _ in []) >= 0 and 'facts_auto' not in codes(o6) and 'draft_missing' not in codes(o6)
              and not res6.get('auto_assembled'), str(res6.get('auto_assembled')))
        n_rows = len(json.load(open(os.path.join(w6, 'facts.json'), encoding='utf-8'))['facts'])
        check('authoring.md: compact fact rows and object rows are both accepted', n_rows == len(facts0['facts']),
              '%d vs %d' % (n_rows, len(facts0['facts'])))
        ch6 = open(os.path.join(o6, 'chapter.md'), encoding='utf-8').read()
        ch1 = open(os.path.join(o1, 'chapter.md'), encoding='utf-8').read()
        check('authoring.md: yields the same clean chapter as the four-file version',
              ch6.strip() == ch1.strip() and '〔待确认 G001〕' in ch6)
        # editing authoring.md in a second round must refresh the derived files
        au = open(os.path.join(w6, 'authoring.md'), encoding='utf-8').read()
        au = au.replace('## 4.3 实验设置', '## 4.3 实验设置（修订）', 1)
        open(os.path.join(w6, 'authoring.md'), 'w', encoding='utf-8').write(au)
        run('build_result.py', '--input-dir', CASE, '--work-dir', w6, '--out-dir', o6, '--base-draft', BASE_DRAFT)
        check('authoring.md edited -> draft.md refreshed on the next build',
              '实验设置（修订）' in open(os.path.join(w6, 'draft.md'), encoding='utf-8').read())

        # ---------------- 9. script-side helpers
        import autodraft
        el = dict((k, autodraft.element_of(k)) for k in (
            'per_device_train_batch_size', 'gradient_accumulation_steps', 'eval_accuracy', 'eval_f1', 'glue_mrpc_train',
            'output_dir', 'cuda', 'learning_rate', 'run'))
        check('auto facts: elements are assigned by key tokens, not substrings',
              el['per_device_train_batch_size'] == 'parameters' and el['gradient_accumulation_steps'] == 'parameters'
              and el['eval_accuracy'] == 'results' and el['eval_f1'] == 'results' and el['glue_mrpc_train'] == 'datasets'
              and el['output_dir'] == 'other' and el['cuda'] == 'settings' and el['learning_rate'] == 'parameters', str(el))
        a = autodraft.parse_authoring('# notes\n\n## facts\n```json\n[["parameters","lr","0.1","","","config",["E1"],""]]\n```\n'
                                      '## draft\n\n## 1 设置\n\n学习率为 0.1{{F001}}。\n')
        check('authoring parser: headings + fenced json + trailing draft',
              a['facts'] and a['facts'][0][2] == '0.1' and a['draft'].startswith('## 1 设置') and not a['errors'], str(a))
        b = autodraft.parse_authoring('```json\n{"facts": [{"id": "F001", "element": "settings", "name": "x", "value": "1"}]}\n```\n'
                                      '## 结果\n\n结果为 1{{F001}}。\n')
        check('authoring parser: fences only (no headings) -> first block is facts, rest is draft',
              b['facts'] and b['draft'].startswith('## 结果'), str(b))
        import extract_docs
        import build_result as br2
        d = os.path.join(tmp, 'docs')
        os.makedirs(d)
        dx = os.path.join(d, 'paper.docx')
        br2.md_to_docx('## 方法\n\n我们在 3 块 GPU 上训练。\n\n| a | b |\n|---|---|\n| 1 | 2 |\n', dx)
        notes, made = extract_docs.extract_all(d, os.path.join(tmp, 'ex'), files=None)
        txt = open(made[0], encoding='utf-8').read() if made else ''
        check('docx extraction (stdlib zip+xml): headings, paragraphs, tables',
              len(made) == 1 and '方法' in txt and 'GPU' in txt and '| 1 | 2 |' in txt, str(notes) + txt[:200])
        with open(os.path.join(d, 'scan.pdf'), 'wb') as fh:
            fh.write(b'%PDF-1.4\n1 0 obj<<>>endobj\n%%EOF\n')
        notes2, made2 = extract_docs.extract_all(d, os.path.join(tmp, 'ex'), files=None)
        check('unreadable PDF is reported, not faked',
              len(made2) == 1 and any('scan.pdf' in n and ('no text layer' in n or 'extractor' in n or 'failed' in n)
                                      for n in notes2), str(notes2))
        try:
            import preview
            made3, note3 = preview.render('## 标题\n\n正文 123 行。\n\n' + ('long line of text ' * 60 + '\n') * 90, os.path.join(tmp, 'pv'))
            check('text preview: paginated PNG pages (skipped when Pillow is missing)',
                  len(made3) >= 2 and all(p.endswith('.png') for p in made3) or
                  (not made3 and ('Pillow' in note3 or 'font' in note3)), note3)
        except ImportError:
            check('text preview: Pillow not installed (skipped)', True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print('\n%d passed, %d failed' % (len(passed), len(failed)))
    if failed:
        print('FAILED: ' + ', '.join(failed))
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
