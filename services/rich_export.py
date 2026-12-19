"""Export des réponses à mise en forme (tableaux, gras, souligné, listes, formules) vers PDF (reportlab) et Word (python-docx).

Entrée : le HTML DÉJÀ assaini par services.rich_answers (liste fermée de balises) — on le ré-assainit par prudence.
Formules : rendues en images par matplotlib (mathtext) si le module est installé ; sinon (ou si la formule n'est pas
comprise, ex. matrices) la formule est écrite sous forme de texte linéaire lisible. Aucune dépendance n'est obligatoire.
"""
import io
import re
import threading
from functools import lru_cache
from html import escape, unescape
from html.parser import HTMLParser

from services.rich_answers import sanitize_html, rich_key

_INLINE_FMT = {'strong': 'b', 'em': 'i', 'u': 'u', 's': 's', 'sub': 'sub', 'sup': 'sup', 'code': 'code'}
_MATH_LOCK = threading.Lock()
MATH_DPI = 220


# ───────────────────────── Formules ─────────────────────────

_UNICODE = {
    r'\alpha': 'α', r'\beta': 'β', r'\gamma': 'γ', r'\delta': 'δ', r'\epsilon': 'ε', r'\theta': 'θ', r'\lambda': 'λ', r'\mu': 'μ',
    r'\pi': 'π', r'\rho': 'ρ', r'\sigma': 'σ', r'\tau': 'τ', r'\phi': 'φ', r'\omega': 'ω', r'\Delta': 'Δ', r'\Sigma': 'Σ', r'\Omega': 'Ω',
    r'\leq': '≤', r'\le': '≤', r'\geq': '≥', r'\ge': '≥', r'\neq': '≠', r'\approx': '≈', r'\times': '×', r'\cdot': '·', r'\pm': '±',
    r'\infty': '∞', r'\sum': 'Σ', r'\int': '∫', r'\prod': 'Π', r'\to': '→', r'\rightarrow': '→', r'\Rightarrow': '⇒', r'\in': '∈',
    r'\cup': '∪', r'\cap': '∩', r'\forall': '∀', r'\exists': '∃', r'\partial': '∂', r'\nabla': '∇', r'\ldots': '…', r'\dots': '…',
}
_SUP = str.maketrans('0123456789+-=()n', '⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿ')
_SUB = str.maketrans('0123456789+-=()', '₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎')


def latex_to_text(latex: str) -> str:
    """Repli lisible (texte linéaire) quand la formule ne peut pas être dessinée."""
    t = latex or ''
    for _ in range(4):
        t = re.sub(r'\\d?frac\{([^{}]*)\}\{([^{}]*)\}', r'(\1)/(\2)', t)
        t = re.sub(r'\\sqrt\{([^{}]*)\}', r'√(\1)', t)
    for k in sorted(_UNICODE, key=len, reverse=True):
        t = t.replace(k, _UNICODE[k])
    t = re.sub(r'\^\{([^{}]*)\}', lambda m: m.group(1).translate(_SUP) if len(m.group(1)) < 6 else '^(' + m.group(1) + ')', t)
    t = re.sub(r'\^(\w)', lambda m: m.group(1).translate(_SUP), t)
    t = re.sub(r'_\{([^{}]*)\}', lambda m: m.group(1).translate(_SUB) if len(m.group(1)) < 6 else '_(' + m.group(1) + ')', t)
    t = re.sub(r'_(\w)', lambda m: m.group(1).translate(_SUB), t)
    t = re.sub(r'\\(left|right|,|;|!|quad|qquad)', ' ', t)
    t = re.sub(r'\\begin\{[a-z]*matrix\}|\\end\{[a-z]*matrix\}', ' ', t)
    t = t.replace('\\\\', ' ; ').replace('&', ', ').replace('{', '').replace('}', '').replace('\\', '')
    return re.sub(r'\s+', ' ', t).strip()


@lru_cache(maxsize=512)
def formula_png(latex: str, fontsize: float = 10.0):
    """(png_bytes, largeur_pt, hauteur_pt) ou None si matplotlib absent / formule non comprise."""
    try:
        import matplotlib
        matplotlib.use('Agg')
        from matplotlib.mathtext import math_to_image
        from PIL import Image
    except Exception:
        return None
    try:
        with _MATH_LOCK:
            buf = io.BytesIO()
            _render(latex, buf, fontsize)
        data = buf.getvalue()
        im = Image.open(io.BytesIO(data))
        return data, im.width * 72.0 / MATH_DPI, im.height * 72.0 / MATH_DPI
    except Exception:
        return None


def _render(latex, buf, fontsize):
    from matplotlib.mathtext import math_to_image
    from matplotlib.font_manager import FontProperties
    math_to_image('$' + latex + '$', buf, prop=FontProperties(size=fontsize), dpi=MATH_DPI, format='png')


# ───────────────────────── Modèle de blocs ─────────────────────────
# Run   : {'t': texte, 'fmt': set(...)}  ou {'math': latex}  ou {'br': True}
# Bloc  : {'k': 'p', 'runs': [...]} | {'k': 'list', 'ordered': bool, 'items': [[blocs]]} | {'k': 'table', 'rows': [[{'th': bool, 'blocks': [...], 'colspan': n, 'rowspan': n}]]}


class _Model(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks = []
        self.stack = []          # conteneurs : listes de blocs
        self.stack.append(self.blocks)
        self.fmt = []            # formats ouverts
        self.cur = None          # paragraphe en cours : liste de runs
        self.lists = []          # {'ordered':, 'items': []}
        self.tables = []         # {'rows': [], 'row': None, 'cell': None}
        self.skip_math = 0

    # -- helpers
    def _open_par(self):
        if self.cur is None:
            self.cur = []
        return self.cur

    def _close_par(self):
        if self.cur is not None:
            if any(r.get('math') or r.get('br') or (r.get('t') or '').strip() for r in self.cur):
                self.stack[-1].append({'k': 'p', 'runs': self.cur})
            self.cur = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == 'span' and a.get('data-latex') is not None:
            self._open_par().append({'math': a['data-latex']})
            self.skip_math += 1
            return
        if self.skip_math:
            return
        if tag in _INLINE_FMT:
            self.fmt.append(_INLINE_FMT[tag])
        elif tag == 'br':
            self._open_par().append({'br': True})
        elif tag == 'p':
            self._close_par()
            self.cur = []
        elif tag in ('ul', 'ol'):
            self._close_par()
            self.lists.append({'ordered': tag == 'ol', 'items': []})
        elif tag == 'li':
            self._close_par()
            item = []
            self.lists[-1]['items'].append(item) if self.lists else None
            self.stack.append(item)
        elif tag == 'table':
            self._close_par()
            self.tables.append({'rows': []})
        elif tag == 'tr':
            if self.tables:
                self.tables[-1]['rows'].append([])
        elif tag in ('td', 'th'):
            self._close_par()
            if self.tables and self.tables[-1]['rows']:
                cell = {'th': tag == 'th', 'blocks': [], 'colspan': int(a.get('colspan') or 1), 'rowspan': int(a.get('rowspan') or 1)}
                self.tables[-1]['rows'][-1].append(cell)
                self.stack.append(cell['blocks'])

    def handle_endtag(self, tag):
        if tag == 'span' and self.skip_math:
            self.skip_math -= 1
            return
        if self.skip_math:
            return
        if tag in _INLINE_FMT:
            f = _INLINE_FMT[tag]
            if f in self.fmt:
                self.fmt.reverse(); self.fmt.remove(f); self.fmt.reverse()
        elif tag == 'p':
            self._close_par()
        elif tag == 'li':
            self._close_par()
            if len(self.stack) > 1:
                self.stack.pop()
        elif tag in ('ul', 'ol'):
            self._close_par()
            if self.lists:
                lst = self.lists.pop()
                self.stack[-1].append({'k': 'list', 'ordered': lst['ordered'], 'items': lst['items']})
        elif tag in ('td', 'th'):
            self._close_par()
            if len(self.stack) > 1:
                self.stack.pop()
        elif tag == 'table':
            self._close_par()
            if self.tables:
                t = self.tables.pop()
                self.stack[-1].append({'k': 'table', 'rows': t['rows']})

    def handle_data(self, data):
        if self.skip_math:
            return
        if not data.strip() and self.cur is None:
            return
        self._open_par().append({'t': data, 'fmt': set(self.fmt)})


def parse_blocks(html: str):
    m = _Model()
    m.feed(sanitize_html(html) or '')
    m.close()
    m._close_par()
    return m.blocks


# ───────────────────────── PDF (reportlab) ─────────────────────────

def _rl_runs(runs, fontsize):
    """Runs → balisage Paragraph reportlab (les images de formules sont des <img> en ligne)."""
    out = []
    files = []
    for r in runs:
        if r.get('br'):
            out.append('<br/>'); continue
        if 'math' in r:
            png = formula_png(r['math'], float(fontsize) + 2.0)
            if png:
                data, w, h = png
                out.append(('IMG', data, w, h))
            else:
                out.append('<i>' + escape(latex_to_text(r['math'])) + '</i>')
            continue
        t = escape(r['t'])
        f = r.get('fmt') or set()
        if 'code' in f: t = f'<font face="Courier">{t}</font>'
        for tag, name in (('b', 'b'), ('i', 'i'), ('u', 'u'), ('s', 'strike'), ('sub', 'sub'), ('sup', 'super')):
            if tag in f: t = f'<{name}>{t}</{name}>'
        out.append(t)
    return out


def _rl_paragraph(runs, style, tmpfiles, fontsize, bullet=None):
    from reportlab.platypus import Paragraph
    import os, tempfile
    parts = []
    for p in _rl_runs(runs, fontsize):
        if isinstance(p, tuple):
            _, data, w, h = p
            fd, path = tempfile.mkstemp(suffix='.png'); os.close(fd)
            with open(path, 'wb') as fh:
                fh.write(data)
            tmpfiles.append(path)
            parts.append(f'<img src="{path}" width="{w:.1f}" height="{h:.1f}" valign="middle"/>')
        else:
            parts.append(p)
    return Paragraph(''.join(parts) or '&nbsp;', style, bulletText=bullet)


def to_flowables(html, base_style, width_pt, tmpfiles, fontsize=8.5, bullet_indent=14):
    """HTML assaini → liste de flowables reportlab. `tmpfiles` reçoit les images temporaires à supprimer après doc.build()."""
    from reportlab.platypus import Table, TableStyle, Spacer
    from reportlab.lib import colors
    from reportlab.lib.styles import ParagraphStyle

    def render(blocks, width, level=0):
        flow = []
        for b in blocks:
            if b['k'] == 'p':
                flow.append(_rl_paragraph(b['runs'], base_style, tmpfiles, fontsize))
            elif b['k'] == 'list':
                for i, item in enumerate(b['items'], 1):
                    mark = f'{i}.' if b['ordered'] else '•'
                    st = ParagraphStyle('li', parent=base_style, leftIndent=bullet_indent * (level + 1),
                                        bulletIndent=bullet_indent * level, bulletFontSize=fontsize)
                    first = True
                    for sub in item:
                        if sub['k'] == 'p':
                            flow.append(_rl_paragraph(sub['runs'], st, tmpfiles, fontsize, bullet=mark if first else None))
                            first = False
                        else:
                            flow.extend(render([sub], width - bullet_indent, level + 1))
            elif b['k'] == 'table':
                flow.append(Spacer(1, 3))
                flow.append(_rl_table(b, width, render, colors, Table, TableStyle))
                flow.append(Spacer(1, 3))
        return flow

    return render(parse_blocks(html), width_pt)


def _bold(blocks):
    for b in blocks:
        if b['k'] == 'p':
            for r in b['runs']:
                if 't' in r:
                    r['fmt'] = set(r.get('fmt') or ()) | {'b'}
        elif b['k'] == 'list':
            for it in b['items']:
                _bold(it)


def _rl_table(b, width, render, colors, Table, TableStyle):
    rows = b['rows']
    ncols = max((sum(c['colspan'] for c in r) for r in rows), default=1) or 1
    data, spans, header_rows = [], [], []
    occupied = {}
    for ri, r in enumerate(rows):
        line = [''] * ncols
        ci = 0
        for c in r:
            while ci < ncols and occupied.get((ri, ci)):
                ci += 1
            if ci >= ncols:
                break
            if c['th']:
                _bold(c['blocks'])
            inner = render(c['blocks'], width / ncols - 8) or ['']
            line[ci] = inner
            if c['colspan'] > 1 or c['rowspan'] > 1:
                spans.append(('SPAN', (ci, ri), (min(ci + c['colspan'] - 1, ncols - 1), min(ri + c['rowspan'] - 1, len(rows) - 1))))
                for dr in range(c['rowspan']):
                    for dc in range(c['colspan']):
                        if dr or dc:
                            occupied[(ri + dr, ci + dc)] = True
            ci += c['colspan']
        data.append(line)
        if r and all(c['th'] for c in r):
            header_rows.append(ri)
    t = Table(data, colWidths=[width / ncols] * ncols, repeatRows=1 if header_rows[:1] == [0] else 0)
    style = [('GRID', (0, 0), (-1, -1), 0.6, colors.HexColor('#475569')), ('VALIGN', (0, 0), (-1, -1), 'TOP'),
             ('LEFTPADDING', (0, 0), (-1, -1), 4), ('RIGHTPADDING', (0, 0), (-1, -1), 4),
             ('TOPPADDING', (0, 0), (-1, -1), 3), ('BOTTOMPADDING', (0, 0), (-1, -1), 3)]
    for ri in header_rows:
        style.append(('BACKGROUND', (0, ri), (-1, ri), colors.HexColor('#e2e8f0')))
    t.setStyle(TableStyle(style + spans))
    return t


# ───────────────────────── Word (python-docx) ─────────────────────────

def _docx_runs(par, runs, fontsize=None):
    from docx.shared import Pt
    for r in runs:
        if r.get('br'):
            par.add_run().add_break(); continue
        if 'math' in r:
            png = formula_png(r['math'], float(fontsize or 11))
            if png:
                data, w, h = png
                par.add_run().add_picture(io.BytesIO(data), width=Pt(w), height=Pt(h))
            else:
                run = par.add_run(latex_to_text(r['math'])); run.italic = True
            continue
        run = par.add_run(r['t'])
        f = r.get('fmt') or set()
        run.bold = True if 'b' in f else None
        run.italic = True if 'i' in f else None
        run.underline = True if 'u' in f else None
        if 's' in f: run.font.strike = True
        if 'sub' in f: run.font.subscript = True
        if 'sup' in f: run.font.superscript = True
        if 'code' in f: run.font.name = 'Courier New'
        if fontsize: run.font.size = Pt(fontsize)


def add_to_docx(doc, container, html, fontsize=None):
    """Ajoute le HTML assaini à `container` (Document ou cellule python-docx) : vrais tableaux Word, listes, mise en forme, formules en images."""
    def put(blocks, cont, level=0):
        for b in blocks:
            if b['k'] == 'p':
                _docx_runs(cont.add_paragraph(), b['runs'], fontsize)
            elif b['k'] == 'list':
                style = 'List Number' if b['ordered'] else 'List Bullet'
                for item in b['items']:
                    first = True
                    for sub in item:
                        if sub['k'] == 'p':
                            try:
                                par = cont.add_paragraph(style=style if first else None)
                            except Exception:
                                par = cont.add_paragraph()
                            _docx_runs(par, sub['runs'], fontsize)
                            first = False
                        else:
                            put([sub], cont, level + 1)
            elif b['k'] == 'table':
                rows = b['rows']
                ncols = max((sum(c['colspan'] for c in r) for r in rows), default=1) or 1
                tbl = cont.add_table(rows=len(rows), cols=ncols)
                try:
                    tbl.style = 'Table Grid'
                except Exception:
                    pass
                occupied = set()
                for ri, r in enumerate(rows):
                    ci = 0
                    for c in r:
                        while ci < ncols and (ri, ci) in occupied:
                            ci += 1
                        if ci >= ncols:
                            break
                        cell = tbl.cell(ri, ci)
                        ce, re_ = min(ci + c['colspan'] - 1, ncols - 1), min(ri + c['rowspan'] - 1, len(rows) - 1)
                        if (ce, re_) != (ci, ri):
                            cell = cell.merge(tbl.cell(re_, ce))
                            for dr in range(re_ - ri + 1):
                                for dc in range(ce - ci + 1):
                                    if dr or dc:
                                        occupied.add((ri + dr, ci + dc))
                        # python-docx crée un paragraphe vide par cellule : on le réutilise pour le 1er bloc
                        inner = c['blocks'] or [{'k': 'p', 'runs': [{'t': '', 'fmt': set()}]}]
                        before = len(cell.paragraphs)
                        put(inner, cell, level + 1)
                        if before == 1 and len(cell.paragraphs) > 1 and not cell.paragraphs[0].text and not cell.paragraphs[0].runs:
                            el = cell.paragraphs[0]._element
                            el.getparent().remove(el)
                        if c['th']:
                            for par in cell.paragraphs:
                                for run in par.runs:
                                    run.bold = True
                            _shade(cell, 'E2E8F0')
                        ci += c['colspan']
                cont.add_paragraph()
    put(parse_blocks(html), container)


def _shade(cell, hex_fill):
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    tcPr = cell._element.get_or_add_tcPr()
    shd = OxmlElement('w:shd')
    shd.set(qn('w:val'), 'clear'); shd.set(qn('w:color'), 'auto'); shd.set(qn('w:fill'), hex_fill)
    tcPr.append(shd)


# ───────────────────────── Découpage d'une copie en blocs texte / mise en forme ─────────────────────────

def split_answer_text(student_text: str, answers) -> list:
    """Découpe le texte lisible d'une copie en segments : ('text', str) ou ('rich', html).
    Repère, dans chaque réponse, le texte brut `P` d'une clé `K` ayant une version `K__rich`, et le remplace par son HTML."""
    if not isinstance(answers, dict) or not student_text:
        return [('text', student_text or '')]
    rich = []
    for k, v in answers.items():
        if isinstance(k, str) and k.endswith('__rich') and isinstance(v, str) and v.strip():
            base = k[:-len('__rich')]
            plain = answers.get(base)
            if isinstance(plain, str) and plain.strip():
                rich.append((base, plain.strip(), v))
    if not rich:
        return [('text', student_text)]
    segments = []
    for block in student_text.split('\n\n'):
        hits = []
        for base, plain, html in rich:
            if block.strip() == plain:
                hits.append((0, 0, plain, html)); continue
            idx = block.find(' : ' + plain)
            if idx >= 0:
                hits.append((idx + 3, idx + 3, plain, html))
        if not hits:
            segments.append(('text', block + '\n\n')); continue
        hits.sort(key=lambda h: h[0])
        pos = 0
        for start, _, plain, html in hits:
            if start < pos:
                continue
            if start > pos:
                segments.append(('text', block[pos:start]))
            segments.append(('rich', html))
            pos = start + len(plain)
        if pos < len(block):
            segments.append(('text', block[pos:]))
        segments.append(('text', '\n\n'))
    return segments


def fallback_text(answers) -> str:
    """Texte lisible minimal quand le sujet ne peut pas être relu (format inattendu) : « Question N — Réponse : … » pour chaque clé pq_N."""
    if not isinstance(answers, dict):
        return ''
    items = []
    for k, v in answers.items():
        m = re.match(r'^pq_(\d+)$', str(k))
        if m and isinstance(v, str) and v.strip():
            items.append((int(m.group(1)), v.strip()))
    items.sort()
    return '\n\n'.join(f'Question {n} — Réponse : {v}' for n, v in items)
