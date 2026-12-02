# -*- coding: utf-8 -*-
"""Step 2 - validate the facts / draft against the evidence ledger, then assemble every artifact.

    python3 build_result.py --input-dir /input --work-dir /app/work --out-dir /app/output \
        [--base-draft /input/draft.md] [--format md|docx|tex] [--check-only]

Checks (severity high = must fix before claiming success):
  fact_unknown_evidence          a fact cites an evidence id that does not exist
  fact_without_evidence          a fact claims a material source but cites nothing
  fact_value_not_in_evidence     numbers in the fact value are absent from the cited evidence
  unknown_marker                 draft cites an unknown F### / G### id
  unsourced_number               a number in the prose has no sourced fact in the same sentence
  element_missing / element_covered_but_no_sourced_facts
  gap_without_question           a gap has no concrete question or impact
  unaddressed_conflict           a high-severity evidence conflict is neither resolved nor asked about
"""
import argparse
import csv
import difflib
import io
import json
import os
import re
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from skilllib import (read_text, write_json, write_text, read_json, sha256_file, now_iso,  # noqa: E402
                      contract_field_names, norm_ws, split_sentences, heading_text, strip_markers,
                      mask_non_numbers, number_tokens, num_eq, numbers_match, detect_lang,
                      ELEMENTS, ALL_ELEMENTS, MATERIAL_SOURCE_TYPES, SOURCE_TYPES, SKILL_VERSION)
import prepare_case  # noqa: E402
import autodraft  # noqa: E402

MARKER = re.compile(r'\{\{([^{}]+)\}\}')
HIGH, MED, LOW = 'high', 'medium', 'low'


class Report(object):
    def __init__(self):
        self.items = []

    def add(self, code, severity, msg, **ctx):
        self.items.append(dict(code=code, severity=severity, message=msg, **ctx))
        return self.items[-1]

    def high(self, code, msg, **ctx):
        return self.add(code, HIGH, msg, **ctx)

    def medium(self, code, msg, **ctx):
        return self.add(code, MED, msg, **ctx)

    def low(self, code, msg, **ctx):
        return self.add(code, LOW, msg, **ctx)

    def by(self, severity):
        return [x for x in self.items if x['severity'] == severity]

    def summary(self):
        return {'high': len(self.by(HIGH)), 'medium': len(self.by(MED)), 'low': len(self.by(LOW))}


# ------------------------------------------------------------------ loading model-written files
def load_list_or_dict(path, key):
    if not os.path.isfile(path):
        return None
    try:
        data = read_json(path)
    except Exception as ex:  # noqa
        return {'__error__': 'unreadable JSON: %s' % ex}
    if isinstance(data, dict):
        if key in data and isinstance(data[key], list):
            return data[key]
        return [data]
    if isinstance(data, list):
        return data
    return {'__error__': 'unexpected JSON shape'}


def as_list(x):
    if x is None:
        return []
    if isinstance(x, str):
        return [t.strip() for t in re.split(r'[,\s;]+', x) if t.strip()]
    if isinstance(x, (list, tuple)):
        out = []
        for i in x:
            if isinstance(i, str):
                out.extend(t.strip() for t in re.split(r'[,\s;]+', i) if t.strip())
            elif isinstance(i, dict):
                out.append(str(i.get('id') or i.get('evidence') or ''))
        return out
    return [str(x)]


def load_facts(work_dir, rep, evidence):
    ev_ids = {e['id']: e for e in evidence}
    raw = load_list_or_dict(os.path.join(work_dir, 'facts.json'), 'facts')
    facts = []
    if raw is None:
        rep.high('facts_missing', 'work/facts.json not found: no fact table to align the prose against')
        return facts
    if isinstance(raw, dict):
        rep.high('facts_unreadable', str(raw.get('__error__')))
        return facts
    seen = set()
    n_auto = 0
    for idx, f in enumerate(autodraft.norm_fact_rows(raw), 1):
        if not isinstance(f, dict):
            rep.high('fact_malformed', 'facts[%d] is not an object' % (idx - 1))
            continue
        fid = str(f.get('id') or '').strip()
        if not fid:
            n_auto += 1
            fid = 'F%03d' % (len(facts) + 1)
        if fid in seen:
            rep.high('duplicate_fact_id', 'duplicate fact id %s (first one wins)' % fid, fact_id=fid)
            continue
        seen.add(fid)
        element = str(f.get('element') or '').strip().lower()
        if element not in ALL_ELEMENTS:
            rep.medium('fact_bad_element', 'fact %s element %r not in %s' % (fid, element, ALL_ELEMENTS), fact_id=fid)
        evid = as_list(f.get('evidence') or f.get('evidence_ids') or f.get('eids'))
        source_type = str(f.get('source_type') or '').strip().lower()
        if source_type not in SOURCE_TYPES:
            if source_type:
                rep.medium('fact_bad_source_type', 'fact %s source_type %r not recognised (taken from the cited evidence)'
                           % (fid, source_type), fact_id=fid)
            source_type = autodraft.infer_source_type(evid, ev_ids) if evid else 'author_confirm'
        bad = [x for x in evid if x not in ev_ids]
        if bad:
            rep.high('fact_unknown_evidence', 'fact %s cites unknown evidence %s' % (fid, ','.join(bad[:5])),
                      fact_id=fid, evidence=bad)
        evid = [x for x in evid if x in ev_ids]
        value = '' if f.get('value') is None else str(f.get('value')).strip()
        in_table = f.get('in_table')
        if in_table is None:
            in_table = element in ('parameters', 'settings', 'datasets', 'baselines') and bool(
                number_tokens(mask_non_numbers(value)))
        fact = dict(id=fid, element=element, name=str(f.get('name') or f.get('statement') or '').strip(), value=value,
                    unit=str(f.get('unit') or '').strip(), applies_to=str(f.get('applies_to') or f.get('scope') or '').strip(),
                    source_type=source_type, evidence=evid, in_table=bool(in_table),
                    note=str(f.get('note') or '').strip(), text=str(f.get('text') or '').strip(),
                    resolves_conflict=bool(f.get('resolves_conflict')), _n=f)
        # evidence consistency (identifier-like tokens such as CIFAR-10 / ResNet-18 are not numbers)
        fnums = number_tokens(mask_non_numbers(value))
        if source_type in MATERIAL_SOURCE_TYPES:
            if not evid:
                rep.high('fact_without_evidence', 'fact %s (%s) claims source %s but cites no evidence id'
                          % (fid, fact['name'] or value, source_type), fact_id=fid)
            elif fnums:
                joined = ' '.join(ev_ids[x]['raw'] + ' ' + ev_ids[x]['value'] for x in evid)
                if not numbers_match(value, joined):
                    rep.high('fact_value_not_in_evidence',
                             'fact %s value "%s" is not found in cited evidence (%s)' % (
                                 fid, value, '; '.join('%s:%s' % (ev_ids[x]['file'], ev_ids[x]['line']) for x in evid[:3])),
                             fact_id=fid, value=value)
        if source_type in ('author_confirm', 'assumption') and not (fact['note'] or fact['text']) and not f.get('_auto'):
            rep.medium('confirm_without_note', 'fact %s is %s but has no note stating what to confirm' % (fid, source_type),
                       fact_id=fid)
        facts.append(fact)
    if n_auto:
        rep.low('fact_ids_auto_assigned', '%d facts had no id; assigned automatically' % n_auto)
    return facts


def materialize_authoring(work_dir, rep):
    """`work/authoring.md` (one file) is split into facts/gaps/coverage/draft files when those are absent."""
    p = os.path.join(work_dir, 'authoring.md')
    if not os.path.isfile(p):
        return
    text, _ = read_text(p)
    digest = sha256_file(p)
    hpath = os.path.join(work_dir, 'authoring.hash')
    if os.path.isfile(hpath) and read_text(hpath)[0].strip() == digest:
        return                                     # same authoring.md as last time: derived files are current
    a = autodraft.parse_authoring(text)
    for e in a['errors']:
        rep.high('authoring_unreadable', 'work/authoring.md %s' % e)
    files = {'facts': ('facts.json', 'facts'), 'gaps': ('gaps.json', 'gaps'), 'coverage': ('coverage.json', 'coverage')}
    for key, (fn, wrap) in files.items():
        if a[key] is not None:                      # always refreshed: the derived files are script output
            body = a[key]
            if isinstance(body, list):
                body = {wrap: body}
            write_json(os.path.join(work_dir, fn), body)
    if a['draft'].strip():
        write_text(os.path.join(work_dir, 'draft.md'), a['draft'].strip() + '\n')
    if isinstance(a['extra'], dict) and a['extra']:
        merged = dict(read_json(os.path.join(work_dir, 'extra_fields.json')) if
                      os.path.isfile(os.path.join(work_dir, 'extra_fields.json')) else {})
        merged.update(a['extra'])
        write_json(os.path.join(work_dir, 'extra_fields.json'), merged)
    write_text(hpath, digest + '\n')


def load_gaps(work_dir, rep):
    raw = load_list_or_dict(os.path.join(work_dir, 'gaps.json'), 'gaps')
    gaps = []
    if raw is None:
        rep.low('gaps_file_missing', 'work/gaps.json absent: recorded as "no gaps declared" (not proof of none)')
        return gaps
    if isinstance(raw, dict):
        rep.high('gaps_unreadable', str(raw.get('__error__')))
        return gaps
    seen = set()
    for g in raw:
        if not isinstance(g, dict):
            continue
        gid = str(g.get('id') or '').strip() or 'G%03d' % (len(gaps) + 1)
        if gid in seen:
            rep.medium('duplicate_gap_id', 'duplicate gap id %s' % gid, gap_id=gid)
            continue
        seen.add(gid)
        q = norm_ws(str(g.get('question') or g.get('ask') or ''))
        impact = norm_ws(str(g.get('impact') or ''))
        if not q:
            rep.high('gap_without_question', 'gap %s has no concrete question for the author' % gid, gap_id=gid)
        if not impact:
            rep.medium('gap_without_impact', 'gap %s does not say what breaks if it is left unconfirmed' % gid, gap_id=gid)
        gaps.append(dict(id=gid, element=str(g.get('element') or '').strip().lower(),
                         kind=str(g.get('kind') or 'missing').strip().lower(), question=q, impact=impact,
                         evidence=as_list(g.get('evidence')), placeholder=str(g.get('placeholder') or '').strip(),
                         status='open'))
    return gaps


def load_coverage(work_dir, rep, draft_lines, facts, cited):
    raw = load_list_or_dict(os.path.join(work_dir, 'coverage.json'), 'coverage')
    if raw is None:
        rep.high('coverage_missing', 'work/coverage.json absent: the six required elements were not assessed')
        for el, _, _ in ELEMENTS:
            rep.high('element_not_assessed', 'required element %s has no entry in coverage.json' % el, element=el)
        return {}
    if isinstance(raw, dict):
        rep.high('coverage_unreadable', str(raw.get('__error__')))
        return {}
    cov = {}
    headings = {}
    for ln in draft_lines:
        h, level = heading_text(ln)
        if h:
            headings[re.sub(r'\s+', ' ', h.strip().lower())] = ln.strip()
    for c in raw:
        if not isinstance(c, dict):
            continue
        el = str(c.get('element') or '').strip().lower()
        if el not in ALL_ELEMENTS:
            rep.medium('coverage_bad_element', 'coverage entry has unknown element %r' % el)
            continue
        status = str(c.get('status') or '').strip().lower()
        if status not in ('covered', 'partial', 'gap'):
            rep.medium('coverage_bad_status', 'element %s status %r (expected covered|partial|gap)' % (el, status))
            status = 'partial'
        secs = [str(s) for s in (c.get('sections') or [])]
        missing = []
        for s in secs:
            key = re.sub(r'^#+\s*', '', s.strip()).lower()
            key = re.sub(r'\s+', ' ', key)
            if key and not any(key in h or h in key for h in headings):
                missing.append(s)
        if missing and status != 'gap':
            rep.medium('coverage_section_not_found', 'element %s points to sections not in draft: %s' % (el, ', '.join(missing)),
                       element=el)
        gids = as_list(c.get('gap_ids') or c.get('gaps'))
        n_facts = sum(1 for f in facts if f['element'] == el and f['id'] in cited)
        if status == 'covered' and n_facts == 0:
            rep.high('element_covered_but_no_sourced_facts',
                     'element %s is marked covered but no cited fact of this element appears in the draft; cite at least one '
                     'fact whose element is "%s", or set the status to partial/gap and link a gap id' % (el, el), element=el)
        if not gids and el in [e[0] for e in ELEMENTS]:
            if status == 'partial':
                rep.medium('element_partial_without_gap',
                           'element %s is partial but declares no gap id; add a gap with a concrete question and its impact' % el,
                           element=el)
            elif status == 'gap':
                rep.low('element_gap_without_question',
                        'element %s is gap but no question is asked; if the element is outside the task scope say so in the note, '
                        'otherwise add a gap' % el, element=el)
        cov[el] = dict(element=el, status=status, sections=secs, note=norm_ws(str(c.get('note') or '')),
                        gap_ids=gids, n_facts_cited=n_facts, required=el in [e[0] for e in ELEMENTS])
    for el, _, _ in ELEMENTS:
        if el not in cov:
            rep.high('element_not_assessed', 'required element %s has no entry in coverage.json' % el, element=el)
    return cov


# ------------------------------------------------------------------ draft analysis
LIST_PREFIX = re.compile(r'^\s*(?:\d+[.)]|[-*+]\s+|#{1,6}\s+)')


def analyse_draft(draft, facts, gaps, rep):
    fmap = {f['id']: f for f in facts}
    gmap = {g['id']: g for g in gaps}
    lines = draft.split('\n')
    units = []          # dict(line, text, kind)
    in_code = False
    in_refs = False
    for i, ln in enumerate(lines, 1):
        s = ln.strip()
        if s.startswith('```'):
            in_code = not in_code
            continue
        if in_code:
            continue
        h, _ = heading_text(ln)
        if h:
            in_refs = bool(re.match(r'(references|bibliography|参考文献)\s*$', h, re.I))
            continue
        if in_refs or not s or s.startswith(('<!--',)):
            continue
        kind = 'table' if s.startswith('|') else 'text'
        if kind == 'table' and set(s) <= set('|-: '):
            continue
        body = LIST_PREFIX.sub('', ln) if kind == 'text' else ln
        if kind == 'text':
            # one sentence = one unit: an {{X:..}} marker on one sentence must not exempt its neighbours
            for sent in split_sentences(body):
                if norm_ws(sent):
                    units.append(dict(line=i, text=sent, kind='text'))
        else:
            units.append(dict(line=i, text=body, kind='table'))
    # markers
    used = {}
    annotated = {}
    for u in units:
        text = u['text']
        marks = MARKER.findall(text)
        ids = []
        for m in marks:
            for tok in [t.strip() for t in m.split(',') if t.strip()]:
                mm = re.match(r'^([FG])A?\d+$', tok)
                if tok.startswith('X:'):
                    continue
                if not mm:
                    rep.high('unknown_marker', 'line %d: marker token %r is not F###, G### or X:reason' % (u['line'], tok),
                             line=u['line'])
                    continue
                if mm.group(1) == 'F':
                    if tok not in fmap:
                        rep.high('unknown_marker', 'line %d: draft cites unknown fact %s' % (u['line'], tok), line=u['line'])
                    else:
                        ids.append(tok)
                        used.setdefault(tok, []).append(u['line'])
                else:
                    if tok not in gmap:
                        rep.high('unknown_marker', 'line %d: draft cites unknown gap %s' % (u['line'], tok), line=u['line'])
                    else:
                        gmap[tok]['_cited'] = True
        u['facts'] = sorted(set(ids))
        u['has_x'] = any(t.strip().startswith('X:') for m in marks for t in m.split(','))
        u['gaps'] = [t for m in marks for t in m.split(',') if re.match(r'^GA?\d+$', t.strip())]
    # numbers
    for u in units:
        plain = strip_markers(u['text'])
        masked = mask_non_numbers(plain)
        nums = number_tokens(masked)
        if u['has_x'] or not nums:
            continue
        covered = []
        for fid in u['facts']:
            covered.extend(number_tokens(mask_non_numbers(fmap[fid]['value'])))
        for n in nums:
            if not any(num_eq(n, c) for c in covered):
                rep.high('unsourced_number',
                         'line %d: number "%s" has no sourced fact in the same sentence; cite a fact {{F###}} '
                         'whose value contains it, or mark {{X:<reason>}} if it is not a factual value'
                         % (u['line'], n), line=u['line'], number=n, excerpt=norm_ws(plain)[:160])
    # marker placement
    for u in units:
        plain = mask_non_numbers(strip_markers(u['text']))
        nums = number_tokens(plain)
        for fid in u['facts']:
            f = fmap[fid]
            fv = number_tokens(mask_non_numbers(f['value']))
            if fv and not any(any(num_eq(a, b) for b in nums) for a in fv):
                rep.medium('marker_value_not_in_sentence',
                           'line %d: fact %s (value "%s") is cited but its value does not appear in that sentence'
                           % (u['line'], fid, f['value']), line=u['line'], fact_id=fid)
    for fid, f in fmap.items():
        f['used_lines'] = sorted(set(used.get(fid, [])))
        if not f['used_lines'] and f['source_type'] not in ('material_gap',):
            rep.low('fact_not_cited', 'fact %s (%s) is in the fact table but never cited in the draft' % (fid, f['name'] or f['value']),
                    fact_id=fid)
    for gid, g in gmap.items():
        if not g.get('_cited'):
            rep.low('gap_not_marked_in_text', 'gap %s is declared but the draft does not flag it with {{%s}}' % (gid, gid), gap_id=gid)
    return units, fmap


COMMENT_LINE = re.compile(r'^\s*<!--.*?-->\s*$')


def drop_comment_lines(text):
    return '\n'.join(ln for ln in text.split('\n') if not COMMENT_LINE.match(ln))


TXT = {'zh': True}       # reader-facing strings follow the chapter language (set after language detection)


def tr(zh, en):
    return zh if TXT['zh'] else en


def render_annotations(text, fmap, gmap):
    def sub(m):
        out = []
        for tok in [t.strip() for t in m.group(1).split(',') if t.strip()]:
            if tok.startswith('X:'):
                continue
            mm = re.match(r'^([FG])A?\d+$', tok)
            if not mm:
                continue
            if mm.group(1) == 'F' and tok in fmap:
                f = fmap[tok]
                if f['evidence']:
                    out.append('[%s←%s]' % (tok, ','.join(f['evidence'])))
                else:
                    out.append('[%s←%s]' % (tok, {'author_confirm': tr('待作者确认', 'author_confirm'),
                                                    'assumption': tr('假设,待确认', 'assumption')}.get(
                        f['source_type'], f['source_type'])))
            elif mm.group(1) == 'G':
                out.append(tr('〔待确认 %s〕', '[to confirm %s]') % tok)
        return ' '.join(out)
    return MARKER.sub(sub, text)


def render_clean(text, fmap):
    def sub(m):
        out = []
        for tok in [t.strip() for t in m.group(1).split(',') if t.strip()]:
            mm = re.match(r'^([FG])A?\d+$', tok)
            if not mm:
                continue
            if mm.group(1) == 'F' and tok in fmap:
                st = fmap[tok]['source_type']
                if st == 'author_confirm':
                    out.append(tr('〔待作者确认〕', '[author to confirm]'))
                elif st == 'assumption':
                    out.append(tr('〔假设，待确认〕', '[assumption, to confirm]'))
            elif mm.group(1) == 'G':
                out.append(tr('〔待确认 %s〕', '[to confirm %s]') % tok)
        return ''.join(out)
    t = MARKER.sub(sub, text)
    t = re.sub(r'[ \t]+([,.;:!?，。；：、）》\]])', r'\1', t)
    t = re.sub(r'([（《\[])[ \t]+', r'\1', t)
    t = re.sub(r'[ \t]{2,}', ' ', t)
    t = re.sub(r'〔待作者确认〕〔待作者确认〕', '〔待作者确认〕', t)
    return t


# ------------------------------------------------------------------ conflicts
def check_conflicts(conflicts, facts, gaps, rep):
    out = []
    for c in conflicts:
        ids = set(e['id'] for e in c['evidence'])
        hit_gaps = [g['id'] for g in gaps if ids & set(g['evidence'])]
        hit_facts = [f['id'] for f in facts if f['resolves_conflict'] and (ids & set(f['evidence']))]
        resolved = bool(hit_gaps or hit_facts)
        c = dict(c)
        c['resolved_by'] = {'gaps': hit_gaps, 'facts': hit_facts}
        if c['severity'] == 'high' and not resolved:
            rep.high('unaddressed_conflict',
                     'key "%s" has conflicting values %s across %s: write a gap that asks the author, or cite one value '
                     'with a fact marked resolves_conflict and explain why' % (
                         c['key'], ' vs '.join(c['values'][:4]), ','.join(sorted(set(e['file'] for e in c['evidence']))[:3])),
                     key=c['key'], values=c['values'])
        out.append(c)
    return out


# ------------------------------------------------------------------ tables / maps
ELEM_LABEL = dict((e[0], e[1]) for e in ELEMENTS)


def locator(ev_ids, evid):
    locs = []
    for x in ev_ids:
        e = evid[x]
        locs.append('%s:L%s' % (e['file'], e['line']) if e['line'] else e['file'])
    return locs


def build_tables(facts, evid, lang):
    rows = [f for f in facts if f['in_table'] and f['source_type'] != 'material_gap']
    order = dict((e, i) for i, e in enumerate(ALL_ELEMENTS))
    rows.sort(key=lambda f: (order.get(f['element'], 99), f['id']))
    hdr = (['参数', '取值', '单位', '作用对象', '来源类型', '来源定位', '事实ID'] if lang == 'zh' else
           ['Parameter', 'Value', 'Unit', 'Applies to', 'Source type', 'Source location', 'Fact'])
    md = ['| ' + ' | '.join(hdr) + ' |', '|' + '---|' * len(hdr)]
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(hdr)
    for f in rows:
        locs = locator(f['evidence'], evid) or [{'author_confirm': '作者确认(待)', 'assumption': '假设(待确认)'}.get(
            f['source_type'], f['source_type'] or '-')]
        cells = [f['name'], f['value'] or f['text'], f['unit'], f['applies_to'], f['source_type'], '; '.join(locs), f['id']]
        cells = [str(c).replace('|', '/').replace('\n', ' ') for c in cells]
        md.append('| ' + ' | '.join(cells) + ' |')
        w.writerow(cells)
    if not rows:
        md.append('| (none) | | | | | | |')
    return '\n'.join(md) + '\n', buf.getvalue(), rows


def build_source_map(facts, evid):
    out = []
    for f in facts:
        locs = []
        for x in f['evidence']:
            e = evid[x]
            locs.append({'evidence': x, 'file': e['file'], 'line': e['line'], 'raw': e['raw'][:200]})
        out.append({'fact': f['id'], 'element': f['element'], 'name': f['name'], 'value': f['value'], 'unit': f['unit'],
                    'applies_to': f['applies_to'], 'source_type': f['source_type'], 'locations': locs,
                    'used_in_draft_lines': f['used_lines'], 'in_table': f['in_table'], 'note': f['note']})
    return out


# ------------------------------------------------------------------ changes vs. base draft
def build_changes(base_text, clean_text, change_notes, rep):
    a = [norm_ws(x) for x in re.split(r'\n\s*\n', base_text) if norm_ws(x)]
    b = [norm_ws(x) for x in re.split(r'\n\s*\n', clean_text) if norm_ws(x)]
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    ops = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == 'equal':
            continue
        ops.append({'op': tag, 'base_paragraphs': [i + 1 for i in range(i1, i2)],
                    'new_paragraphs': [j + 1 for j in range(j1, j2)],
                    'removed': a[i1:i2][:6], 'added': b[j1:j2][:6]})
    diff = difflib.unified_diff(base_text.splitlines(), clean_text.splitlines(), fromfile='base', tofile='revised', lineterm='', n=1)
    notes = []
    if change_notes is not None:
        if isinstance(change_notes, dict):
            rep.medium('change_notes_unreadable', str(change_notes.get('__error__')))
        else:
            for n in change_notes:
                if isinstance(n, dict):
                    notes.append({k: (str(v) if not isinstance(v, (list, dict)) else v) for k, v in n.items()
                                  if k in ('location', 'change', 'reason', 'fact_ids', 'evidence', 'type')})
    return ops, '\n'.join(diff) + '\n', notes


# ------------------------------------------------------------------ office / preview rendering
def md_to_docx(md_text, path):
    import docx  # python-docx
    from docx.shared import Pt
    d = docx.Document()
    lines = md_text.split('\n')
    i = 0
    in_code = False
    code_buf = []
    while i < len(lines):
        ln = lines[i]
        s = ln.strip()
        if s.startswith('```'):
            if in_code:
                p = d.add_paragraph('\n'.join(code_buf))
                for r in p.runs:
                    r.font.size = Pt(9)
                code_buf = []
            in_code = not in_code
            i += 1
            continue
        if in_code:
            code_buf.append(ln)
            i += 1
            continue
        h, level = heading_text(ln)
        if h:
            try:
                d.add_heading(h, level=min(level, 4))
            except Exception:  # noqa
                d.add_paragraph(h)
            i += 1
            continue
        if s.startswith('|') and i + 1 < len(lines) and set(lines[i + 1].strip()) <= set('|-: '):
            rows = []
            j = i
            while j < len(lines) and lines[j].strip().startswith('|'):
                if not set(lines[j].strip()) <= set('|-: '):
                    rows.append([c.strip() for c in lines[j].strip().strip('|').split('|')])
                j += 1
            if rows:
                ncol = max(len(r) for r in rows)
                t = d.add_table(rows=len(rows), cols=ncol)
                t.style = 'Table Grid'
                for ri, r in enumerate(rows):
                    for ci, c in enumerate(r):
                        t.cell(ri, ci).text = re.sub(r'\*\*|`', '', c)
            i = j
            continue
        m = re.match(r'^\s*(\d+)[.)]\s+(.*)$', ln)
        if m:
            d.add_paragraph(m.group(2), style='List Number')
        elif re.match(r'^\s*[-*+]\s+', ln):
            d.add_paragraph(re.sub(r'^\s*[-*+]\s+', '', ln), style='List Bullet')
        elif s:
            d.add_paragraph(re.sub(r'\*\*([^*]+)\*\*', r'\1', ln))
        i += 1
    d.save(path)


def try_render_preview(docx_path, out_dir, rep_anoms):
    """Render docx -> pdf -> png with whatever is installed. Never fakes a preview."""
    made = []
    soffice = shutil.which('soffice') or shutil.which('libreoffice')
    if not soffice:
        cand = [r'C:\Program Files\LibreOffice\program\soffice.exe', r'C:\Program Files (x86)\LibreOffice\program\soffice.exe',
                '/usr/bin/soffice', '/opt/libreoffice/program/soffice', '/Applications/LibreOffice.app/Contents/MacOS/soffice']
        soffice = next((c for c in cand if os.path.exists(c)), None)
    if not soffice:
        rep_anoms.append('preview: no LibreOffice/soffice found; PDF/PNG preview not rendered')
        return made
    try:
        r = subprocess.run([soffice, '--headless', '--convert-to', 'pdf', '--outdir', out_dir, docx_path],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=180)
    except Exception as ex:  # noqa
        rep_anoms.append('preview: soffice failed to run: %s' % ex)
        return made
    pdf = os.path.splitext(docx_path)[0] + '.pdf'
    if not os.path.exists(pdf):
        rep_anoms.append('preview: soffice produced no PDF (rc=%s)' % r.returncode)
        return made
    made.append(pdf)
    try:
        import fitz  # PyMuPDF
        doc = fitz.open(pdf)
        for n, page in enumerate(doc):
            if n >= 12:
                break
            pix = page.get_pixmap(dpi=110)
            png = os.path.join(out_dir, 'chapter_preview_p%02d.png' % (n + 1))
            pix.save(png)
            made.append(png)
        doc.close()
    except Exception as ex:  # noqa
        rep_anoms.append('preview: PDF rendered but PNG pages not produced (%s)' % ex)
    return made


# ------------------------------------------------------------------ contract resolution
ALIASES = {
    'chapter': ['chapter', 'draft', 'manuscript', 'text', 'content', 'revised', 'revised_text', 'manuscript_text',
                'document', 'article', 'section', 'sections', '稿', '正文', '章节', '改稿', 'final_text', 'chapter_text',
                'chapter_content', 'body', 'full_text', 'written', 'writing', 'output_text'],
    'sources': ['source', 'sources', 'source_map', 'provenance', 'evidence', 'citation', 'citations', 'mapping',
                'fact_source_map', 'trace', '来源', '证据', '引用', 'fact_map', 'source_mapping', 'provenance_map'],
    'gaps': ['gap', 'gaps', 'missing', 'missing_information', 'material_gaps', '缺口', 'gaps_and_questions'],
    'questions': ['question', 'questions', 'clarification', 'clarifications', 'ask', 'asks', 'follow_up', 'follow_ups',
                  '追问', 'queries'],
    'human_confirm_items': ['confirm', 'human_confirm', 'human_confirm_items', 'to_confirm', 'manual', 'manual_review',
                            'needs_confirmation', '待人工确认', 'items_to_confirm', 'pending_confirmation'],
    'changes': ['change', 'changes', 'change_log', 'diff', 'revision', 'revisions', 'edit', 'edits', '修改记录', '差异',
                'change_records', 'edits_made'],
    'status': ['status', 'state', 'outcome', 'run_status'],
    'uncertainty': ['uncertainty', 'uncertainties', 'risks', 'limits', 'limitations', 'caveats', 'notes'],
    'anomalies': ['anomaly', 'anomalies', 'errors', 'warnings', 'issues', 'exceptions'],
    'coverage': ['coverage', 'elements', 'completeness', 'checklist', 'element_coverage'],
    'params': ['param', 'params', 'parameters', 'param_table', 'parameter_table', 'table', '参数表', 'parameter_list'],
    'main_result': ['main_result', 'result', 'output', '产物', '主结果', 'main_output', 'deliverable'],
    'alignment': ['alignment', 'alignment_report', 'checks', 'validation', 'verification'],
}
PATH_HINT = re.compile(r'(path|file|url|uri|location|href|link|name$|路径|文件名)', re.I)
# last-resort keyword hints for field names the alias lists do not know
KEY_HINTS = [
    ('chapter', r'(chapter|manuscript|text|content|body|section|article|paragraph|passage|write|writing|稿|正文|章节|成稿|段落)'),
    ('questions', r'(question|clarif|ask|follow|query|追问|问题)'),
    ('human_confirm_items', r'(confirm|uncertain|assum|pending|manual|review|todo|human|确认|待定)'),
    ('sources', r'(source|proven|evid|trace|cit|origin|refer|map|来源|证据|出处)'),
    ('changes', r'(change|diff|edit|revis|modif|update|delta|修改|差异|改动)'),
    ('gaps', r'(gap|missing|lack|absent|缺口|缺失)'),
    ('status', r'(status|state|outcome|ok$|success|状态)'),
    ('uncertainty', r'(uncertain|risk|limit|caveat|不确定|限制)'),
    ('params', r'(param|hyper|table|setting|配置|参数)'),
    ('coverage', r'(cover|element|complet|checklist|覆盖)'),
    ('anomalies', r'(anomal|error|warn|issue|exception|异常)'),
]
RESERVED = {'case_id', 'output_contract_fields', 'output_contract_raw', 'stage', 'built_at', 'skill', 'input', 'language',
            'main_result', 'chapter', 'alignment'}


def confirm_items(result):
    """Everything the author must confirm: open questions plus assumed / author-supplied facts."""
    items = [{'id': g['id'], 'kind': 'question', 'question': g['question'], 'impact': g['impact'], 'element': g['element'],
              'evidence': g.get('evidence', [])} for g in (result.get('questions') or result.get('gaps', []))]
    items += [{'kind': 'fact_to_confirm', 'fact': c['fact'], 'name': c['name'], 'value': c['value'],
               'source_type': c['source_type'], 'note': c['note']} for c in result.get('human_confirm_items', [])]
    return items


def resolve_contract(field, result, out_dir, extra, chapter_text):
    """Value for one output_contract field: explicit extra -> alias -> own key -> fuzzy -> keyword -> default."""
    key = re.sub(r'[^a-z0-9\u4e00-\u9fff]+', '_', field.strip().lower()).strip('_')
    if field in extra:
        return extra[field]
    if key in extra:
        return extra[key]
    chapter_value = ('chapter.md' if PATH_HINT.search(key) else (chapter_text or 'chapter.md'))

    def canon_value(canon):
        if canon == 'chapter':
            return chapter_value
        v = result.get(canon)
        if canon == 'human_confirm_items':
            v = confirm_items(result)
        return v

    for canon, names in ALIASES.items():
        if key in names:
            v = canon_value(canon)
            if v is not None:
                return v
    if key in result and key not in RESERVED:
        v = result[key]
        if v is not None:
            return v
        v = canon_value('changes') if key in ('changes',) else None
    # fuzzy: token overlap over alias names
    toks = set(t for t in re.split(r'[^a-z0-9\u4e00-\u9fff]+', key) if len(t) > 2)
    best, score = None, 0.0
    for canon, names in ALIASES.items():
        for n in names:
            nt = set(t for t in re.split(r'[^a-z0-9\u4e00-\u9fff]+', n) if len(t) > 2)
            s = len(toks & nt) / max(len(toks | nt), 1)
            if toks and s > score:
                best, score = canon, s
    if best and score >= 0.34:
        return canon_value(best)
    for canon, pat in KEY_HINTS:
        if re.search(pat, key):
            v = canon_value(canon)
            if v is not None:
                return v
    if re.search(r'(path|file)', key) and result.get('chapter'):
        return 'chapter.md'
    # unknown field: still give the reviewer the main deliverables instead of leaving it empty
    return {'value': (chapter_text or '')[:40000], 'main_result': result.get('main_result'),
            'status': result.get('status'), 'note': 'field not recognised by the skill; filled with the chapter text and '
                                                     'the main deliverables'}


def auto_coverage(facts, cited, gaps, draft_lines):
    """Script-side assessment used only when the model wrote no coverage.json (kept honest: marked as automatic)."""
    heads = [heading_text(l)[0] for l in draft_lines if heading_text(l)[0]]
    cov = {}
    for el, _, _ in ELEMENTS:
        n = sum(1 for f in facts if f['element'] == el and f['id'] in cited)
        gids = [g['id'] for g in gaps if g['element'] == el]
        status = 'partial' if n else 'gap'
        cov[el] = dict(element=el, status=status, sections=heads[:6] if n else [],
                       note=('assessed by the script from cited facts; not reviewed by the author' if n else
                             'no sourced content for this element in the materials'),
                       gap_ids=gids, n_facts_cited=n, required=True, automatic=True)
    return cov


# ------------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--input-dir', default='/input')
    ap.add_argument('--work-dir', default='/app/work')
    ap.add_argument('--out-dir', default='/app/output')
    ap.add_argument('--base-draft', default=None, help='original chapter being revised (for change records)')
    ap.add_argument('--format', default=None, help='md | docx | tex (default: md unless task asks Office/tex)')
    ap.add_argument('--check-only', action='store_true')
    ap.add_argument('--quiet', action='store_true', help='console briefing without the per-item lists (used by prepare_case.py)')
    a = ap.parse_args()
    wd, od = a.work_dir, a.out_dir
    os.makedirs(od, exist_ok=True)
    rep = Report()
    anoms, uncertainty = [], []

    info = prepare_case.load_case(a.input_dir)
    case_id = info['case_id']
    names, shape = contract_field_names(info['case'].get('output_contract'))
    evid = {}
    conflicts = []
    if os.path.isfile(os.path.join(wd, 'evidence.json')):
        data = read_json(os.path.join(wd, 'evidence.json'))
        evid = dict((e['id'], e) for e in data.get('items', []))
    else:
        anoms.append('work/evidence.json missing: prepare_case.py was not run or found no text materials')
    if os.path.isfile(os.path.join(wd, 'conflicts.json')):
        conflicts = read_json(os.path.join(wd, 'conflicts.json'))
    extra = {}
    if os.path.isfile(os.path.join(wd, 'extra_fields.json')):
        try:
            extra = read_json(os.path.join(wd, 'extra_fields.json'))
        except Exception as ex:  # noqa
            anoms.append('extra_fields.json unreadable: %s' % ex)
    # what prepare_case could not read (missing input dir, hidden files, binaries, unreadable case.json)
    summ_path = os.path.join(wd, 'case_summary.json')
    if os.path.isfile(summ_path):
        try:
            summ = read_json(summ_path)
            anoms.extend(summ.get('notes') or [])
            anoms.extend(summ.get('skipped') or [])
            if not summ.get('files'):
                anoms.append('no input files were found under %s' % summ.get('case_path', a.input_dir))
        except Exception as ex:  # noqa
            anoms.append('case_summary.json unreadable: %s' % ex)
    else:
        anoms.append('work/case_summary.json missing: prepare_case.py was not run for this case')
    anoms = sorted(set(anoms))

    # ---------------- draft, facts, gaps (model-written, with script-side fallbacks)
    materialize_authoring(wd, rep)
    if os.path.isfile(os.path.join(wd, 'extra_fields.json')):       # may just have been merged from authoring.md
        try:
            extra = read_json(os.path.join(wd, 'extra_fields.json'))
        except Exception as ex:  # noqa
            anoms.append('extra_fields.json unreadable: %s' % ex)
    lang0 = detect_lang(info['task_md'] or 'en')
    TXT['zh'] = lang0 == 'zh'
    draft_path = os.path.join(wd, 'draft.md')
    if not os.path.isfile(draft_path):
        alt = [n for n in ('draft.txt', 'chapter.md') if os.path.isfile(os.path.join(wd, n))]
        draft_path = os.path.join(wd, alt[0]) if alt else None
    draft = ''
    if draft_path:
        draft, _ = read_text(draft_path)
    model_drafted = bool(norm_ws(draft))
    if not model_drafted:
        rep.high('draft_missing', 'work/draft.md missing or empty: the model wrote no chapter text; a version assembled by '
                                   'the script from the evidence ledger is delivered instead')

    facts = load_facts(wd, rep, list(evid.values()))
    auto = {'facts': False, 'draft': False, 'completion': False, 'coverage': False}
    if not facts and evid:
        facts = autodraft.auto_facts(list(evid.values()))
        if facts:
            auto['facts'] = True
            rep.items = [x for x in rep.items if x['code'] != 'facts_missing']
            write_json(os.path.join(wd, 'facts_auto.json'), {'_note': 'fact table composed by the script from the evidence ledger',
                                                             'facts': facts})
            rep.low('facts_auto', 'no model fact table: %d facts composed by the script from the evidence ledger' % len(facts))
            uncertainty.append('the fact table was composed by the script from the evidence ledger and not screened by the author; '
                               'it may include parameters unrelated to the task')
    gaps_model = load_gaps(wd, rep)
    gaps_auto = autodraft.auto_gaps(conflicts, list(evid.values()), lang0 == 'zh', gaps_model, facts) if evid else []
    gaps = gaps_model + gaps_auto
    if gaps_auto:
        write_json(os.path.join(wd, 'gaps_auto.json'), {'_note': 'questions composed by the script (conflicts, missing reproduction items)',
                                                        'gaps': gaps_auto})
    lang = detect_lang(draft) if model_drafted else lang0
    TXT['zh'] = lang == 'zh'
    if not model_drafted:
        draft = autodraft.auto_chapter(facts, conflicts, gaps, lang)
        auto['draft'] = bool(draft.strip())
        if auto['draft']:
            write_text(os.path.join(wd, 'draft_auto.md'), draft)
            uncertainty.append('the chapter text was assembled by the script from the evidence ledger: no step-by-step description '
                               'of the method was written, and section wording has not been edited by the author')
    else:
        comp = autodraft.completion(draft, facts, conflicts, gaps, lang)
        if comp:
            draft = draft.rstrip() + '\n' + comp
            auto['completion'] = True

    units, fmap = ([], {}) if not draft else analyse_draft(draft, facts, gaps, rep)
    cited = set(f for u in units for f in u['facts'])
    coverage = load_coverage(wd, rep, draft.split('\n') if draft else [], facts, cited) if draft else {}
    if draft and not coverage:
        coverage = auto_coverage(facts, cited, gaps, draft.split('\n'))
        auto['coverage'] = True
        present = set(coverage)
        rep.items = [x for x in rep.items if not (x['code'] == 'coverage_missing' or
                                                  (x['code'] == 'element_not_assessed' and x.get('element') in present))]
        if present:
            rep.medium('coverage_auto', 'no coverage.json from the model: the six elements were assessed by the script '
                                        'from cited facts and linked gaps')
        uncertainty.append('the coverage self-assessment was produced by the script (not by the author) from cited facts '
                           'and linked gaps')
    conflicts = check_conflicts(conflicts, facts, gaps, rep)
    linked = set(x for c in coverage.values() for x in c['gap_ids'])
    for g in gaps:
        if g['id'] not in linked:
            rep.low('gap_not_in_coverage', 'gap %s is not linked from any coverage entry (add it to gap_ids)' % g['id'],
                    gap_id=g['id'])

    lang = detect_lang(draft) if model_drafted else lang0      # a script-assembled draft is mostly ids: trust the task
    TXT['zh'] = lang == 'zh'
    clean = drop_comment_lines(render_clean(draft, fmap)) if draft else ''
    annotated = drop_comment_lines(render_annotations(draft, fmap, {g['id']: g for g in gaps})) if draft else ''
    confirm_md = autodraft.confirm_list_md(gaps, lang)
    body = clean                                   # chapter proper (used for the change record)
    clean = (clean.rstrip() + '\n' + confirm_md) if (clean and confirm_md) else clean
    param_md, param_csv, table_rows = build_tables(facts, evid, lang)
    source_map = build_source_map(facts, evid)

    # table <-> prose alignment (informational)
    for f in table_rows:
        if not f['used_lines']:
            rep.low('table_param_not_in_prose', 'table parameter %s (%s) is never mentioned in the prose' % (f['id'], f['name']),
                     fact_id=f['id'])
    for f in facts:
        if f['used_lines'] and not f['in_table'] and f['element'] in ('parameters', 'settings', 'datasets', 'baselines') \
                and number_tokens(mask_non_numbers(f['value'])) and f['source_type'] not in ('author_confirm', 'assumption'):
            rep.low('prose_param_not_in_table', 'numeric fact %s (%s=%s) appears in prose but not in the parameter table'
                    % (f['id'], f['name'], f['value']), fact_id=f['id'])

    # ---------------- format decision
    task_l = (info['task_md'] + ' ' + json.dumps(info['case'], ensure_ascii=False)).lower()
    fmt = (a.format or '').lower() or ('docx' if re.search(r'docx|word|office|\.doc\b', task_l) else
                                        'tex' if re.search(r'latex|\.tex\b', task_l) else 'md')

    # ---------------- write artifacts
    base_ext = '.md'
    outs = []

    def record(path, kind):
        full = path if os.path.isabs(path) else os.path.join(od, path)
        outs.append({'path': os.path.relpath(full, od).replace(os.sep, '/'), 'kind': kind,
                     'sha256': sha256_file(full), 'bytes': os.path.getsize(full)})

    write_text(os.path.join(od, 'chapter_annotated.md'), annotated)
    record('chapter_annotated.md', 'annotated_chapter')
    write_text(os.path.join(od, 'param_table.md'), param_md)
    record('param_table.md', 'parameter_table')
    write_text(os.path.join(od, 'param_table.csv'), param_csv, )
    record('param_table.csv', 'parameter_table')
    write_json(os.path.join(od, 'fact_source_map.json'), source_map)
    record('fact_source_map.json', 'fact_source_map')
    write_json(os.path.join(od, 'coverage_report.json'), {'elements': list(coverage.values())})
    record('coverage_report.json', 'coverage')
    write_json(os.path.join(od, 'alignment_report.json'), {'summary': rep.summary(), 'items': rep.items[:400]})
    record('alignment_report.json', 'alignment')
    gaps_md = build_gaps_md(gaps, conflicts, lang)
    write_text(os.path.join(od, 'gaps_and_questions.md'), gaps_md)
    record('gaps_and_questions.md', 'questions')
    chapter_name = 'chapter.md'
    write_text(os.path.join(od, chapter_name), clean)
    record(chapter_name, 'chapter')
    docx_path = None
    if fmt == 'docx' or fmt == 'md':
        try:
            docx_path = os.path.join(od, 'chapter.docx')
            md_to_docx(clean, docx_path)
            record('chapter.docx', 'chapter_editable')
        except ImportError:
            docx_path = None
            if fmt == 'docx':
                anoms.append('python-docx not importable: .docx not produced; chapter.md is the editable artifact '
                             '(convert with the environment office renderer if available)')
        except Exception as ex:  # noqa
            docx_path = None
            anoms.append('docx generation failed: %s' % ex)
    if docx_path:
        made = try_render_preview(docx_path, od, anoms)
        if not made:
            # no LibreOffice: preview the chapter content instead of leaving the Office file without a preview
            try:
                import preview  # noqa: E402
                made, note = preview.render(clean, od)
                anoms.append('preview: ' + note)
            except Exception as ex:  # noqa
                anoms.append('preview: text preview not rendered (%s); use the environment office renderer or '
                             'font-discovery + PDF tool to produce a page image' % ex)
        for p in made:
            record(os.path.basename(p), 'preview')
    if fmt == 'tex':
        pandoc = shutil.which('pandoc')
        if pandoc:
            try:
                subprocess.run([pandoc, os.path.join(od, 'chapter.md'), '-o', os.path.join(od, 'chapter.tex')],
                               check=True, timeout=120)
                record('chapter.tex', 'chapter_editable')
            except Exception as ex:  # noqa
                anoms.append('pandoc to tex failed: %s' % ex)
        else:
            anoms.append('pandoc not found: .tex not produced; chapter.md is the editable artifact')
    # changes
    changes = None
    base = a.base_draft
    if not base:
        cands = [r for r in (info['case'].get('base_draft'), info['case'].get('draft'), info['case'].get('source_file')) if isinstance(r, str)]
        cands = [c if os.path.isabs(c) and os.path.isfile(c) else os.path.join(a.input_dir, c) for c in cands]
        base = next((c for c in cands if os.path.isfile(c)), None)
    if base and os.path.isfile(base):
        bt, _ = read_text(base)
        ops, diff_text, notes = build_changes(bt, body, load_list_or_dict(os.path.join(wd, 'change_notes.json'), 'notes'), rep)
        write_text(os.path.join(od, 'changes.diff'), diff_text)
        record('changes.diff', 'change_record')
        write_json(os.path.join(od, 'change_log.json'), {'base': os.path.basename(base), 'ops': ops, 'notes': notes,
                                                        'numbers_removed': numeric_diff(bt, body)[0],
                                                        'numbers_added': numeric_diff(bt, body)[1]})
        record('change_log.json', 'change_record')
        write_text(os.path.join(od, 'change_log.md'), build_change_md(ops, notes, lang, bt, body))
        record('change_log.md', 'change_record')
        changes = {'base': os.path.basename(base), 'n_ops': len(ops), 'ops': ops[:60], 'notes': notes,
                   'numbers_removed': numeric_diff(bt, body)[0], 'numbers_added': numeric_diff(bt, body)[1]}
    else:
        uncertainty.append('no base draft supplied: this is a newly written chapter, no change record applies')

    # ---------------- status
    highs = rep.by(HIGH)
    confirm_items = [{'fact': f['id'], 'name': f['name'] or f['value'], 'value': f['value'], 'source_type': f['source_type'],
                      'note': f['note'], 'draft_lines': f['used_lines']}
                     for f in facts if f['source_type'] in ('author_confirm', 'assumption')]
    questions = [{'id': g['id'], 'element': g['element'], 'kind': g['kind'], 'question': g['question'],
                  'impact': g['impact'], 'evidence': g['evidence']} for g in gaps]
    for el, c in coverage.items():
        if c['required'] and c['status'] != 'covered':
            uncertainty.append('element %s is %s: %s' % (el, c['status'], c['note'] or '; '.join(c['gap_ids']) or 'see gaps'))
    result = {
        'case_id': case_id,
        'status': 'partial',
        'stage': 'built',
        'built_at': now_iso(),
        'skill': {'name': 'methods-experiments-provenance', 'version': SKILL_VERSION, 'python': sys.version.split()[0]},
        'input': {'case_id': case_id, 'task_md': (os.path.basename(info['task_path']) if info['task_path'] else None),
                  'case_json': (os.path.basename(info['case_path']) if info['case_path'] else None),
                  'draft_source': os.path.relpath(draft_path, wd) if draft_path else None},
        'language': lang,
        'main_result': {'chapter': chapter_name, 'annotated_chapter': 'chapter_annotated.md',
                        'parameter_table': 'param_table.md', 'format': fmt, 'chars': len(clean),
                        'headings': [heading_text(l)[0] for l in clean.split('\n') if heading_text(l)[0]][:40]},
        'chapter': clean if len(clean) <= 60000 else clean[:60000],
        'sources': source_map if len(json.dumps(source_map)) < 120000 else source_map[:200],
        'evidence': {'n_items': len(evid), 'ledger': 'work/evidence.json', 'index': 'work/evidence_index.md'},
        'facts': {'n': len(facts), 'by_element': count_by(facts, 'element'), 'by_source_type': count_by(facts, 'source_type'),
                  'cited_in_draft': len(cited)},
        'params': [{'id': f['id'], 'name': f['name'], 'value': f['value'], 'unit': f['unit'], 'applies_to': f['applies_to'],
                    'source_type': f['source_type'], 'evidence': f['evidence']} for f in table_rows][:300],
        'coverage': {k: {'status': v['status'], 'sections': v['sections'], 'n_facts_cited': v['n_facts_cited'],
                         'gap_ids': v['gap_ids'], 'note': v['note']} for k, v in coverage.items()},
        'alignment': {'summary': rep.summary(), 'high': highs[:100], 'medium': rep.by(MED)[:100]},
        'conflicts': conflicts[:60],
        'human_confirm_items': confirm_items,
        'gaps': [{'id': g['id'], 'element': g['element'], 'kind': g['kind'], 'question': g['question'],
                  'impact': g['impact']} for g in gaps],
        'questions': questions,
        'changes': changes,
        'uncertainty': uncertainty,
        'anomalies': anoms,
        'auto_assembled': dict((k, v) for k, v in auto.items() if v),
        'outputs': [{'path': o['path'], 'kind': o['kind'], 'sha256': o['sha256'], 'bytes': o['bytes']} for o in outs],
        'output_contract_fields': dict((n, None) for n in names),
        'output_contract_raw': info['case'].get('output_contract'),
    }
    # contract fields at top level
    filled = []
    for n in names:
        v = resolve_contract(n, result, od, extra, clean)
        if v is None:
            rep.high('contract_field_unfilled', 'output_contract field "%s" is not filled (set it in work/extra_fields.json)'
                     % n, field=n)
            result[n] = None
        else:
            v_txt = json.dumps(v, ensure_ascii=False)
            result[n] = v if len(v_txt) <= 60000 else (v_txt[:60000] if isinstance(v, str) else '<see outputs>')
            filled.append(n)
        result['output_contract_fields'][n] = (v if (not isinstance(v, (list, dict, str)) or len(json.dumps(v, ensure_ascii=False)) < 400)
                                               else '<filled>')
    if not highs and not rep.by(HIGH) and (not names or len(filled) == len(names)) and norm_ws(clean) \
            and all(coverage.get(e[0], {}).get('status') in ('covered', 'partial', 'gap') for e in ELEMENTS):
        result['status'] = 'success'
    elif norm_ws(clean) or facts:
        result['status'] = 'partial'
    else:
        result['status'] = 'failed'
    result['alignment'] = {'summary': rep.summary(), 'high': rep.by(HIGH)[:100], 'medium': rep.by(MED)[:100]}
    if result['status'] != 'success':
        uncertainty.append('status is %s: see alignment.high and unfilled contract fields' % result['status'])
    write_json(os.path.join(od, 'result.json'), result)
    write_json(os.path.join(od, 'alignment_report.json'), {'summary': rep.summary(), 'items': rep.items[:400]})

    # ---------------- console briefing
    print('== RESULT ==')
    print('status: %s   format: %s   lang: %s   chapter chars: %d   facts: %d (cited %d)   table rows: %d' % (
        result['status'], fmt, lang, len(clean), len(facts), len(cited), len(table_rows)))
    print('alignment: high=%d medium=%d low=%d' % (rep.summary()['high'], rep.summary()['medium'], rep.summary()['low']))
    if auto['draft']:
        print('NOTE: the model wrote no chapter; this version was assembled by the script from the evidence ledger.')
    if not a.quiet:
        for x in rep.by(HIGH)[:25]:
            print('  [HIGH] %s: %s' % (x['code'], x['message'][:220]))
        for x in rep.by(MED)[:12]:
            print('  [MED ] %s: %s' % (x['code'], x['message'][:220]))
    print('coverage: ' + ', '.join('%s=%s' % (k, v['status']) for k, v in coverage.items()))
    print('conflicts: %d (high %d, unresolved %d)' % (len(conflicts), sum(1 for c in conflicts if c['severity'] == 'high'),
                                                     sum(1 for c in conflicts if c['severity'] == 'high' and not (
                                                         c['resolved_by']['gaps'] or c['resolved_by']['facts']))))
    print('gaps/questions: %d   human-confirm items: %d' % (len(gaps), len(confirm_items)))
    print('contract fields: %d filled / %d  (%s)' % (len(filled), len(names), ', '.join(names) or 'none stated'))
    unf = [n for n in names if n not in filled]
    if unf:
        print('UNFILLED contract fields -> write work/extra_fields.json with keys: %s' % ', '.join(unf))
    if not a.quiet:
        for x in anoms:
            print('note: ' + x)
    print('outputs: ' + ', '.join(os.path.basename(o['path']) for o in outs))
    if not a.check_only:
        print('NEXT: fix every [HIGH] item (cite facts / ask the gap / fill extra_fields), then re-run this command.')
    sys.exit(0)


def count_by(items, key):
    out = {}
    for x in items:
        out[x[key]] = out.get(x[key], 0) + 1
    return out


def build_gaps_md(gaps, conflicts, lang):
    zh = lang == 'zh'
    out = ['# 需作者确认的事项与追问清单' if zh else '# Items needing author confirmation', '']
    out.append('## ' + ('材料缺口与追问' if zh else 'Material gaps and questions') + ' (%d)' % len(gaps))
    for g in gaps:
        out.append('- **%s** [%s/%s] %s' % (g['id'], g['element'] or '-', g['kind'], g['question'] or '(no question)'))
        if g['impact']:
            out.append('  - ' + ('影响：' if zh else 'Impact: ') + g['impact'])
        if g['evidence']:
            out.append('  - ' + ('依据：' if zh else 'Evidence: ') + ', '.join(g['evidence']))
    out.append('')
    out.append('## ' + ('证据间的取值冲突' if zh else 'Value conflicts between sources') + ' (%d)' % len(conflicts))
    if not conflicts:
        out.append('- ' + ('未发现同键异值' if zh else 'none detected'))
    for c in conflicts:
        who = ','.join(c['resolved_by']['gaps'] + c['resolved_by']['facts'])
        if who:
            st = ('已由 %s 处理' if zh else 'handled by %s') % who
        elif c['severity'] == 'info':
            st = '同一文件内随训练变化的量，不构成冲突' if zh else 'varies over the run inside one file; not a conflict'
        else:
            st = '未处理' if zh else 'not handled'
        out.append('- **%s**: %s  [%s] %s' % (c['key'], ' vs '.join(c['values'][:4]), c['severity'], st))
    return '\n'.join(out) + '\n'


def numeric_diff(base_text, clean_text):
    """Numbers that disappeared from / appeared in the chapter (identifiers excluded)."""
    def nums(t):
        out = []
        for ln in t.split('\n'):
            s = ln.strip()
            if not s or heading_text(s)[0] or s.startswith('```'):
                continue
            for n in number_tokens(mask_non_numbers(s)):
                if n not in out:
                    out.append(n)
        return out
    b, c = nums(base_text), nums(clean_text)
    removed = [n for n in b if not any(num_eq(n, x) for x in c)]
    added = [n for n in c if not any(num_eq(n, x) for x in b)]
    return removed, added


def build_change_md(ops, notes, lang, base_text='', clean_text=''):
    zh = lang == 'zh'
    out = ['# 修改记录' if zh else '# Change record', '',
           ('段落级变更 %d 处' if zh else '%d paragraph-level changes') % len(ops), '']
    removed, added = numeric_diff(base_text, clean_text)
    if removed or added:
        out += [('## 数值变更' if zh else '## Numeric changes'), '',
                ('- 原稿中不再出现的数值：' if zh else '- Numbers no longer present: ') + (', '.join(removed) or '无'),
                ('- 新稿中新增的数值：' if zh else '- Numbers added: ') + (', '.join(added) or '无'),
                ('每个新增数值的出处见 fact_source_map.json；被删除的数值通常是材料无法支持的。' if zh else
                 'Sources for added numbers are in fact_source_map.json; removed numbers are typically unsupported by the materials.'),
                '']
    for o in ops:
        lab = {'replace': '修改' if zh else 'modified', 'delete': '删除' if zh else 'removed',
               'insert': '新增' if zh else 'added'}.get(o['op'], o['op'])
        out.append('- **%s** base¶%s -> new¶%s' % (lab, ','.join(str(x) for x in o['base_paragraphs']) or '-',
                                                 ','.join(str(x) for x in o['new_paragraphs']) or '-'))
        for r in o['removed'][:3]:
            out.append('  - - ' + r[:200])
        for r in o['added'][:3]:
            out.append('  - + ' + r[:200])
    if notes:
        out += ['', '## ' + ('逐条说明' if zh else 'Itemised notes')]
        for n in notes:
            out.append('- %s' % json.dumps(n, ensure_ascii=False)[:400])
    return '\n'.join(out) + '\n'


if __name__ == '__main__':
    main()
