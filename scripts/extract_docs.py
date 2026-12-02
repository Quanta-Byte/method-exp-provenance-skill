# -*- coding: utf-8 -*-
"""Turn container documents (PDF / Word / PowerPoint / Excel) into text under work/extracted/.

Standard library first: .docx / .pptx / .xlsx are read as zip + XML. PDF text needs one of
pdftotext (poppler), PyMuPDF, pypdf / PyPDF2 or pdfminer; when none is installed the file is left for the
environment's PDF/OCR tools and reported as such. Nothing is guessed: a file that could not be read is listed.

    python3 extract_docs.py --input-dir /input --out-dir /app/work/extracted
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import zipfile
from xml.etree import ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from skilllib import read_text, write_text  # noqa: E402

MAX_CHARS = 400000
DOC_EXT = ('.docx', '.pptx', '.xlsx', '.xlsm')
PDF_EXT = ('.pdf',)


def _unescape(s):
    return (s.replace('&lt;', '<').replace('&gt;', '>').replace('&quot;', '"').replace('&apos;', "'")
            .replace('&amp;', '&').replace('<w:br/>', '\n').replace('<w:tab/>', '\t'))


# ------------------------------------------------------------------ Office (zip + xml)
def docx_text(path):
    with zipfile.ZipFile(path) as z:
        xml = z.read('word/document.xml').decode('utf-8', 'replace')
    out = []
    for m in re.finditer(r'<w:tbl\b[^>]*>.*?</w:tbl>|<w:p\b[^>]*>.*?</w:p>', xml, re.S):
        block = m.group(0)
        if re.match(r'<w:tbl\b', block):
            for row in re.findall(r'<w:tr\b[^>]*>.*?</w:tr>', block, re.S):
                cells = [' '.join(re.findall(r'<w:t(?:\s[^>]*)?>(.*?)</w:t>', c, re.S)) for c in re.findall(r'<w:tc\b[^>]*>.*?</w:tc>', row, re.S)]
                out.append('| ' + ' | '.join(_unescape(c).strip() for c in cells) + ' |')
            out.append('')
        else:
            texts = re.findall(r'<w:t(?:\s[^>]*)?>(.*?)</w:t>', block, re.S)
            line = ''.join(texts)
            if line.strip():
                out.append(_unescape(line))
    return '\n'.join(out)


def pptx_text(path):
    with zipfile.ZipFile(path) as z:
        slides = sorted([n for n in z.namelist() if re.match(r'ppt/slides/slide\d+\.xml$', n)],
                        key=lambda n: int(re.search(r'(\d+)', n).group(1)))
        out = []
        for n in slides:
            xml = z.read(n).decode('utf-8', 'replace')
            out.append('## ' + n.split('/')[-1])
            for para in re.findall(r'<a:p>.*?</a:p>', xml, re.S):
                line = ''.join(re.findall(r'<a:t>(.*?)</a:t>', para, re.S))
                if line.strip():
                    out.append(_unescape(line))
            out.append('')
    return '\n'.join(out)


def xlsx_text(path):
    out = []
    with zipfile.ZipFile(path) as z:
        shared = []
        if 'xl/sharedStrings.xml' in z.namelist():
            root = ET.fromstring(z.read('xl/sharedStrings.xml'))
            for si in root.iter():
                if si.tag.endswith('}si'):
                    shared.append(''.join(t.text or '' for t in si.iter() if t.tag.endswith('}t')))
        ns = {'m': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
        sheets = sorted([n for n in z.namelist() if re.match(r'xl/worksheets/sheet\d+\.xml$', n)])
        for n in sheets:
            out.append('## ' + n.split('/')[-1])
            root = ET.fromstring(z.read(n))
            for row in root.iter('{%s}row' % ns['m']):
                cells = []
                for c in row.iter('{%s}c' % ns['m']):
                    v = c.find('{%s}v' % ns['m'])
                    t = c.get('t')
                    if v is None:
                        isn = c.find('{%s}is' % ns['m'])
                        cells.append(''.join(x.text or '' for x in isn.iter()) if isn is not None else '')
                    elif t == 's':
                        try:
                            cells.append(shared[int(v.text)])
                        except (ValueError, IndexError):
                            cells.append(v.text or '')
                    else:
                        cells.append(v.text or '')
                out.append('\t'.join(cells))
            out.append('')
    return '\n'.join(out)


# ------------------------------------------------------------------ PDF
def pdf_text(path):
    """Return (text, tool). Several independent routes; the first that works is used."""
    exe = shutil.which('pdftotext')
    if exe:
        try:
            r = subprocess.run([exe, '-layout', '-enc', 'UTF-8', path, '-'], stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, timeout=180)
            txt = r.stdout.decode('utf-8', 'replace')
            if r.returncode == 0 and txt.strip():
                return txt, 'pdftotext'
        except Exception:  # noqa
            pass
    try:
        import fitz  # PyMuPDF
        doc = fitz.open(path)
        txt = '\n'.join(page.get_text() for page in doc)
        if txt.strip():
            return txt, 'pymupdf'
    except Exception:  # noqa
        pass
    for mod in ('pypdf', 'PyPDF2'):
        try:
            m = __import__(mod)
            reader = m.PdfReader(path)
            txt = '\n'.join((p.extract_text() or '') for p in reader.pages)
            if txt.strip():
                return txt, mod
        except Exception:  # noqa
            pass
    try:
        from pdfminer.high_level import extract_text
        txt = extract_text(path)
        if txt.strip():
            return txt, 'pdfminer'
    except Exception:  # noqa
        pass
    return None, None


# ------------------------------------------------------------------ driver
def extract_one(src, dst):
    """Extract one file. Returns (ok, note)."""
    ext = os.path.splitext(src)[1].lower()
    try:
        if ext == '.docx':
            txt, tool = docx_text(src), 'python(zip+xml)'
        elif ext == '.pptx':
            txt, tool = pptx_text(src), 'python(zip+xml)'
        elif ext in ('.xlsx', '.xlsm'):
            txt, tool = xlsx_text(src), 'python(zip+xml)'
        else:
            txt, tool = pdf_text(src)
            if txt is None:
                return False, ("no PDF text extractor available (pdftotext / PyMuPDF / pypdf / pdfminer): use the "
                              "environment PDF or OCR tool and save the text under work/extracted/")
    except Exception as ex:  # noqa
        return False, 'extraction failed: %s' % ex
    if not txt or not txt.strip():
        return False, 'no text layer found (scanned or image-only): needs OCR (ocr-tool); save output under work/extracted/'
    note = 'extracted with %s' % tool
    if len(txt) > MAX_CHARS:
        txt, note = txt[:MAX_CHARS], note + '; truncated at %d characters' % MAX_CHARS
    body = '# Extracted from %s\n\n<!-- %s -->\n\n' % (os.path.basename(src), note)
    write_text(dst, body + txt.replace('\r\n', '\n') + '\n')
    return True, note


def extract_all(input_dir, out_dir, files=None):
    """Extract every container document found under input_dir. Returns (notes, made)."""
    notes, made = [], []
    targets = []
    if files:
        targets = [f for f in files if f.get('text') is None and f.get('category') not in ('binary', 'empty')
                   and os.path.splitext(f['name'])[1].lower() in DOC_EXT + PDF_EXT and os.path.isfile(f['path'])]
    else:
        for dp, dns, fns in os.walk(input_dir):
            for fn in sorted(fns):
                if os.path.splitext(fn)[1].lower() in DOC_EXT + PDF_EXT:
                    targets.append(dict(path=os.path.join(dp, fn), name=fn, rel=fn))
    seen = set()
    for t in targets:
        if t['path'] in seen:
            continue
        seen.add(t['path'])
        base = re.sub(r'[\\/]', '__', t.get('rel') or t['name']) + '.md'
        dst = os.path.join(out_dir, base)
        ok, note = extract_one(t['path'], dst)
        notes.append('%s: %s' % (t.get('rel') or t['name'], note))
        if ok:
            made.append(dst)
    return notes, made


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--input-dir', default='/input')
    ap.add_argument('--out-dir', default='/app/work/extracted')
    a = ap.parse_args()
    notes, made = extract_all(a.input_dir, a.out_dir)
    for n in notes:
        print(('  ok   ' if n.split(': ', 1)[1].startswith('extracted') else '  !    ') + n)
    if not notes:
        print('no PDF / Office documents found under %s' % a.input_dir)
    print('written: %d file(s) under %s' % (len(made), a.out_dir))


if __name__ == '__main__':
    main()
