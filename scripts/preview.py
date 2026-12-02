# -*- coding: utf-8 -*-
"""Page previews when LibreOffice is not installed: render the chapter text to PNG with Pillow.

This is a preview of the *content* (headings, paragraphs, tables as aligned text), not of the Word page layout.
A font that covers the chapter's script is required; without one, nothing is rendered and the caller is told so.

    python3 preview.py --text chapter.md --out-dir /app/output
"""
import argparse
import glob
import os
import re
import subprocess
import sys

W, H, MARGIN, DPI = 1240, 1754, 110, 150          # A4 at 150 dpi
FONT_CANDIDATES = [
    os.environ.get('PREVIEW_FONT', ''),
    '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc',
    '/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc',
    '/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc',
    '/usr/share/fonts/truetype/wqy/wqy-microhei.ttc',
    '/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc',
    '/usr/share/fonts/truetype/arphic/uming.ttc',
    '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
    '/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf',
    'C:\\Windows\\Fonts\\msyh.ttc', 'C:\\Windows\\Fonts\\msyhbd.ttc', 'C:\\Windows\\Fonts\\simsun.ttc',
    'C:\\Windows\\Fonts\\simhei.ttf', 'C:\\Windows\\Fonts\\arial.ttf',
    '/System/Library/Fonts/PingFang.ttc', '/System/Library/Fonts/Supplemental/Arial Unicode.ttf',
    '/System/Library/Fonts/Helvetica.ttc',
]
CJK_DIRS = ['/usr/share/fonts', os.path.expanduser('~/.fonts'), os.path.expanduser('~/.local/share/fonts')]


def needs_cjk(text):
    return any('\U00002e80' <= ch <= '\U00009fff' or '\U0000ac00' <= ch <= '\U0000d7af' or '\U0000f900' <= ch <= '\U0000faff'
               or '\U00013000' <= ch <= '\U000163ff' for ch in text)


def find_font(text):
    """First available font that covers the script of the text. Returns (path|None, how|reason)."""
    cjk = needs_cjk(text)
    cands = [c for c in FONT_CANDIDATES if c]
    # fontconfig (most Linux images): ask for a file that covers the script
    try:
        r = subprocess.run(['fc-list', ':lang=zh', 'file'] if cjk else ['fc-list', ':spacing=proportional', 'file'],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=20)
        for line in r.stdout.decode('utf-8', 'replace').splitlines():
            cands.append(line.split(':')[0].strip())
    except Exception:  # noqa
        pass
    if cjk:
        for d in CJK_DIRS:
            for pat in ('**/*CJK*.tt[cf]', '**/*cjk*.tt[cf]', '**/*wqy*.tt[cf]', '**/*Hei*.tt[cf]', '**/*han*.tt[cf]'):
                cands.extend(sorted(glob.glob(os.path.join(d, pat), recursive=True)))
    for c in cands:
        if c and os.path.isfile(c):
            return c, 'found directly'
    # matplotlib's font cache knows every installed font
    try:
        from matplotlib import font_manager  # noqa
        for f in font_manager.findSystemFonts():
            if os.path.isfile(f):
                return f, 'found through matplotlib'
    except Exception:  # noqa
        pass
    if not cjk:
        return None, 'no usable font file found for the preview'
    return None, 'no font covering Chinese/Japanese/Korean found for the preview (install Noto CJK or set PREVIEW_FONT)'


def wrap(text, font, draw, width):
    """Wrap by measured width: keeps Latin words whole, breaks CJK anywhere."""
    lines = []
    for para in text.split('\n'):
        if not para:
            lines.append('')
            continue
        cur = ''
        for tok in re.findall(r'[A-Za-z0-9_\-./%]+|\s+|.', para):
            if tok == '\t':
                tok = '    '
            if draw.textlength(cur + tok, font=font) <= width or not cur:
                cur += tok
                continue
            lines.append(cur.rstrip())
            cur = tok.lstrip() if tok.strip() else ''
        lines.append(cur.rstrip())
    return lines


def render(text, out_dir, base='chapter_preview'):
    """Render text to one or more PNG pages. Returns (paths, note)."""
    try:
        from PIL import Image, ImageDraw, ImageFont
    except Exception:  # noqa
        return [], 'Pillow is not installed; text preview not rendered'
    path, why = find_font(text)
    if not path:
        return [], why
    try:
        body = ImageFont.truetype(path, 26)
        head = ImageFont.truetype(path, 40)
        small = ImageFont.truetype(path, 21)
    except Exception as ex:  # noqa
        return [], 'font %s could not be loaded (%s)' % (path, ex)
    width = W - 2 * MARGIN
    pages = []
    probe = ImageDraw.Draw(Image.new('RGB', (10, 10)))
    st = [None, None, H]                 # [image, draw, y]

    def new_page():
        img = Image.new('RGB', (W, H), 'white')
        st[0], st[1], st[2] = img, ImageDraw.Draw(img), MARGIN

    def emit(block_lines, font, gap):
        for ln in block_lines:
            if st[2] + font.size + gap > H - MARGIN:
                if st[0] is not None:
                    pages.append(st[0])
                new_page()
            st[1].text((MARGIN, st[2]), ln, font=font, fill=(25, 25, 25))
            st[2] += font.size + gap

    def extra(px):
        st[2] += px

    in_table = False
    for raw in text.split('\n'):
        s = raw.rstrip()
        if not s:
            extra(14)
            continue
        m = re.match(r'^(#{1,6})\s+(.*)', s)
        if m:
            font = head if len(m.group(1)) <= 2 else body
            extra(16)
            emit(wrap(m.group(2), font, probe, width), font, 6)
            extra(8)
            continue
        if s.startswith('|'):
            cells = [c.strip().strip('*') for c in s.strip().strip('|').split('|')]
            if all(re.fullmatch(r':?-{2,}:?', c) for c in cells if c):
                in_table = True
                extra(6)
                continue
            if in_table:
                extra(4)
            in_table = True
            s = '   '.join(cells)
        s = s.replace('**', '')
        font = head if False else (small if len(s) > 150 else body)
        emit(wrap(s, font, probe, width), font, 8)
    if st[0] is not None:
        pages.append(st[0])
    made = []
    os.makedirs(out_dir, exist_ok=True)
    for n, img in enumerate(pages[:30]):
        p = os.path.join(out_dir, '%s_p%02d.png' % (base, n + 1))
        img.save(p, dpi=(DPI, DPI))
        made.append(p)
    return made, 'rendered from the chapter text with Pillow using %s (content preview; not the Word page layout)' % \
        os.path.basename(path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--text', required=True, help='utf-8 text or markdown file')
    ap.add_argument('--out-dir', required=True)
    ap.add_argument('--base', default='chapter_preview')
    a = ap.parse_args()
    with open(a.text, encoding='utf-8') as fh:
        text = fh.read()
    os.makedirs(a.out_dir, exist_ok=True)
    made, note = render(text, a.out_dir, a.base)
    print(note)
    for p in made:
        print(p)
    sys.exit(0 if made else 1)


if __name__ == '__main__':
    main()
