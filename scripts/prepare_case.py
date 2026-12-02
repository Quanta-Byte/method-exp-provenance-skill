# -*- coding: utf-8 -*-
"""Step 1 - read the case, inventory the materials, write an early honest result, harvest evidence.

    python3 prepare_case.py --input-dir /input --work-dir /app/work --out-dir /app/output

Prints a compact briefing (contract fields, file roles, conflicts, evidence volume) so the model
does not need to re-read every raw file before planning.
"""
import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from skilllib import (read_text, write_json, write_text, read_json, sha256_file, now_iso,  # noqa: E402
                      contract_field_names, TEXT_EXTS, SKILL_VERSION)
import extract_evidence as ev  # noqa: E402

MAX_TEXT_BYTES = 40 * 1024 * 1024
# Never decoded as text even if they happen to be valid UTF-8; the model extracts them to work/extracted/*.md
NON_TEXT_EXT = ('.pdf', '.doc', '.docx', '.ppt', '.pptx', '.xls', '.xlsx', '.odt', '.png', '.jpg', '.jpeg', '.gif',
                '.bmp', '.tif', '.tiff', '.webp', '.svgz', '.zip', '.tar', '.gz', '.tgz', '.7z', '.rar', '.npy', '.npz',
                '.pt', '.pth', '.ckpt', '.safetensors', '.h5', '.hdf5', '.parquet', '.pkl', '.bin', '.mp4', '.mov',
                '.avi', '.wav', '.mp3', '.onnx', '.so', '.dll', '.exe')
NON_TEXT_MAGIC = (b'%PDF-', b'PK\x03\x04', b'\xd0\xcf\x11\xe0', b'\x89PNG', b'\xff\xd8\xff', b'GIF8', b'\x7fELF',
                  b'\x00\x01\x00\x00', b'\x80\x04\x00\x00')


def find_first(candidates):
    for c in candidates:
        if c and os.path.isfile(c):
            return os.path.abspath(c)
    return None


def load_case(input_dir, cwd=None):
    """Locate case.json and task.md. Returns dict(case, case_path, task_md, task_path, case_id, notes)."""
    cwd = cwd or os.getcwd()
    notes = []
    case_path = find_first([os.path.join(input_dir, 'case.json'), os.path.join(cwd, 'case.json'),
                            os.path.join(cwd, 'input', 'case.json'),
                            os.path.join(os.path.dirname(input_dir.rstrip('/\\') or '.'), 'case.json')])
    case = None
    if case_path:
        try:
            case = read_json(case_path)
            if not isinstance(case, dict):
                notes.append('case.json is not a JSON object')
                case = {}
        except Exception as ex:  # noqa
            notes.append('case.json unreadable: %s' % ex)
    else:
        notes.append('case.json not found')
    task_path = find_first([os.path.join(input_dir, 'task.md'), os.path.join(cwd, 'task.md'),
                            os.path.join(cwd, 'input', 'task.md'), '/input/task.md', '/app/task.md',
                            os.path.join(os.path.dirname(input_dir.rstrip('/\\') or '.'), 'task.md')])
    task_md = ''
    if task_path:
        task_md, enc = read_text(task_path)
    else:
        notes.append('task.md not found: requirements must be taken from case.json')
    case = case or {}
    case_id = case.get('case_id') or case.get('id') or case.get('name') or \
        os.path.basename(os.path.normpath(input_dir)) or 'unknown'
    return dict(case=case, case_path=case_path, task_md=task_md, task_path=task_path,
                case_id=str(case_id), notes=notes)


def inventory(input_dir, work_dir):
    """Walk the input directory; decode text files; classify roles."""
    files, skipped = [], []
    input_dir = os.path.abspath(input_dir)
    if not os.path.isdir(input_dir):
        return files, ['input dir missing: %s' % input_dir]
    for dp, dns, fns in os.walk(input_dir):
        dns[:] = sorted(d for d in dns if d != '.git')
        for fn in sorted(fns):
            p = os.path.join(dp, fn)
            if os.path.islink(p):
                skipped.append('symlink not followed: %s' % p)
                continue
            rel = os.path.relpath(p, input_dir).replace(os.sep, '/')
            size = os.path.getsize(p)
            ext = os.path.splitext(fn)[1] or ''
            category = ev.classify(rel, ext, '')
            rec = dict(path=p, rel=rel, name=fn, ext=ext, size=size, category=category, text=None,
                       encoding='', lines=0, sha256=(sha256_file(p) if size <= 200 * 1024 * 1024 else ''),
                       binary=True)
            magic = b''
            with open(p, 'rb') as fh:
                magic = fh.read(8)
            container = os.path.splitext(fn)[1].lower() in NON_TEXT_EXT or magic.startswith(NON_TEXT_MAGIC)
            if fn.startswith('.'):
                skipped.append('hidden file: %s' % rel)
            if size == 0:
                rec['category'] = 'empty'
            elif container:
                rec['category'] = 'binary' if rec['category'] in ('note', 'other', 'text', '') else rec['category']
            elif size <= MAX_TEXT_BYTES and category != 'binary':
                text, enc = read_text(p)
                sample = text[:4000]
                ctrl = sum(1 for c in sample if ord(c) < 32 and c not in '\t\n\r\f\v')
                if sample and ctrl / max(len(sample), 1) < 0.05:
                    rec.update(text=text, encoding=enc, binary=False,
                               lines=text.count('\n') + (0 if text.endswith('\n') or not text else 1))
            files.append(rec)
    # text extracted by the model from PDF/Office (work/extracted/*.md) joins the inventory
    ex_dir = os.path.join(work_dir, 'extracted')
    if os.path.isdir(ex_dir):
        for fn in sorted(os.listdir(ex_dir)):
            if fn.lower().endswith(('.md', '.txt')) and not fn.startswith('.'):
                p = os.path.join(ex_dir, fn)
                text, enc = read_text(p)
                files.append(dict(path=p, rel='extracted/' + fn, name=fn, ext=os.path.splitext(fn)[1],
                                  size=os.path.getsize(p), category='extracted', text=text, encoding=enc,
                                  lines=text.count('\n') + 1, sha256=sha256_file(p), binary=False))
    return files, skipped


def write_inventory_md(files, path, skipped):
    out = ['# Material inventory', '',
           '| file | role | size | lines | text? |', '|---|---|---:|---:|---|']
    for r in files:
        role = r['category'] if r['text'] is not None else r['category'] + ' (needs extraction)'
        out.append('| %s | %s | %d | %s | %s |' % (r['rel'], role, r['size'], r.get('lines', '-'),
                                                  'yes' if r['text'] is not None else 'no'))
    if skipped:
        out += ['', '## Skipped / unreadable', ''] + ['- ' + s for s in skipped]
    write_text(path, '\n'.join(out) + '\n')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--input-dir', default='/input')
    ap.add_argument('--work-dir', default='/app/work')
    ap.add_argument('--out-dir', default='/app/output')
    ap.add_argument('--task-md', default=None, help='override path of task.md')
    ap.add_argument('--no-extract', action='store_true')
    ap.add_argument('--no-build', action='store_true', help='do not assemble a first version of the deliverables')
    ap.add_argument('--quiet', action='store_true', help='briefing without the material/evidence lists')
    a = ap.parse_args()
    os.makedirs(a.work_dir, exist_ok=True)
    os.makedirs(a.out_dir, exist_ok=True)

    info = load_case(a.input_dir)
    if a.task_md and os.path.isfile(a.task_md):
        info['task_md'], _ = read_text(a.task_md)
        info['task_path'] = os.path.abspath(a.task_md)
    case = info['case']
    names, shape = contract_field_names(case.get('output_contract'))

    files, skipped = inventory(a.input_dir, a.work_dir)
    extracted_notes = []
    if not a.no_extract:
        import extract_docs  # noqa: E402
        extracted_notes, made = extract_docs.extract_all(a.input_dir, os.path.join(a.work_dir, 'extracted'), files)
        if made:
            files, skipped = inventory(a.input_dir, a.work_dir)   # picked up under work/extracted/
            for m in made:
                print('extracted: %s' % os.path.basename(m))
    write_inventory_md(files, os.path.join(a.work_dir, 'inventory.md'), skipped)

    # material text pointers inside case.json (paths mentioned in the case definition)
    pointers = []
    for k in ('materials', 'files', 'inputs', 'attachments', 'draft', 'source', 'source_file', 'inputs_list'):
        v = case.get(k)
        if isinstance(v, str) and v:
            pointers.append((k, v))
        elif isinstance(v, list):
            pointers.extend((k, json_short(x)) for x in v[:30])
        elif isinstance(v, dict):
            pointers.extend((k, '%s: %s' % (kk, json_short(vv))) for kk, vv in list(v.items())[:30])

    items, conflicts, n_lines = [], [], 0
    if not a.no_extract:
        items, conflicts, n_lines = ev.main(a.input_dir, a.work_dir, files)

    summary = dict(prepared_at=now_iso(), skill_version=SKILL_VERSION, case_id=info['case_id'],
                   case_path=info['case_path'], task_path=info['task_path'], notes=info['notes'],
                   case_keys=sorted(case.keys()), contract_fields=names, contract_shape=shape,
                   contract_raw=case.get('output_contract'),
                   files=[dict(rel=r['rel'], category=r['category'], size=r['size'], lines=r.get('lines', 0),
                               sha256=r['sha256'], text=(r['text'] is not None)) for r in files],
                   skipped=skipped, material_pointers=pointers, extraction=extracted_notes,
                   evidence_items=len(items), evidence_index_lines=n_lines, conflicts=conflicts)
    write_json(os.path.join(a.work_dir, 'case_summary.json'), summary)

    # early honest result so /app/output always has something truthful
    early = dict(case_id=info['case_id'], status='partial', stage='prepared',
                note='Materials inventoried and evidence ledger built; chapter not written yet.',
                prepared_at=summary['prepared_at'], gaps=[], uncertainty=['chapter not written yet: only the evidence '
                                                                          'ledger has been built'])
    for n in names:
        if n in ('case_id', 'stage', 'note', 'prepared_at'):
            continue                      # contract names never overwrite bookkeeping keys
        early[n] = early.get(n) if n in early else None
    write_json(os.path.join(a.out_dir, 'result.json'), early)

    # a script-assembled first version of the deliverables, so /app/output is complete before any model writing
    built = ''
    if not a.no_build:
        try:
            import subprocess  # noqa: E402
            r = subprocess.run([sys.executable, '-W', 'ignore', os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                                             'build_result.py'),
                                '--input-dir', a.input_dir, '--work-dir', a.work_dir, '--out-dir', a.out_dir,
                                '--quiet'], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=240)
            built = r.stdout.decode('utf-8', 'replace')
        except Exception as ex:  # noqa
            built = 'auto build failed: %s' % ex

    # ---------------- briefing
    # ---------------- briefing (quiet: only what the next step needs)
    def say(s=''):
        print(s) if not a.quiet else None

    def show(s=''):
        print(s)

    show('case_id: %s' % info['case_id'])
    say('case.json: %s  (keys: %s)' % (info['case_path'], ', '.join(summary['case_keys']) or '-'))
    say('task.md: %s  (%d chars)' % (info['task_path'], len(info['task_md'])))
    if info['notes']:
        for n in info['notes']:
            show('note: ' + n)
    show('output_contract fields (%s): %s' % (shape, ', '.join(names) if names else '(none stated)'))
    if pointers:
        say('material pointers in case.json:')
        for k, v in pointers[:40]:
            say('  %s -> %s' % (k, v))
    say('\n== MATERIALS ==')
    for r in files:
        say('%-52s %-9s %9d B %7s lines %s' % (r['rel'][:52], r['category'], r['size'],
                                              r.get('lines', '-'), '' if r['text'] is not None else '[binary/needs extraction]'))
    say('\n== EVIDENCE ==')
    say('items: %d  (index: %s/evidence_index.md, %d lines; full: evidence.json)' % (len(items), a.work_dir, n_lines))
    per = {}
    for it in items:
        per[it['file']] = per.get(it['file'], 0) + 1
    say('per file: ' + ', '.join('%s=%d' % kv for kv in sorted(per.items())))
    say('evidence index: %s/evidence_index.md (%d lines)' % (a.work_dir, n_lines))
    show('conflicts: %d (high: %d)  -> %s/conflicts.json' % (
        len(conflicts), sum(1 for c in conflicts if c['severity'] == 'high'), a.work_dir))
    for c in conflicts[:12]:
        if c['severity'] == 'high' or not a.quiet:
            show('  [%s] %s : %s  (from %s)' % (c['severity'], c['key'], ' vs '.join(c['values'][:4]),
                                               ', '.join(sorted(set(e['file'] for e in c['evidence']))[:3])))
    for s in skipped:
        show('! ' + s)
    for n in extracted_notes:
        show('extract: ' + n)
    if built:
        show('\n== FIRST VERSION (script-assembled, already in %s) ==' % a.out_dir)
        show(built.strip()[:1800])
    show('\nNEXT: read task.md + evidence_index.md, write ONE file work/authoring.md (format in SKILL.md), run build_result.py again.')

def json_short(x):
    s = str(x)
    return s if len(s) <= 80 else s[:77] + '...'


if __name__ == '__main__':
    main()
