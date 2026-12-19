#!/usr/bin/env python
"""Export PDF/Word des réponses à mise en forme — service seul (sans base).

    cd cei-api-v2 && .venv-base/bin/python scripts/test_rich_export.py"""
import os, sys, io, zipfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from services.rich_export import parse_blocks, split_answer_text, latex_to_text, formula_png, to_flowables, add_to_docx, fallback_text

R = []
def check(n, ok, d=''):
    R.append(bool(ok)); print(('  ✔ ' if ok else '  ✘ ') + n + (f'  — {d!r}' if not ok else ''))

T = '<table><tbody><tr><th colspan="2"><p>Bilan</p></th></tr><tr><td><p>100</p></td><td><p><strong>200</strong></p></td></tr></tbody></table>'
b = parse_blocks('<p>a <strong>b</strong> <u>c</u></p><ul><li><p>x</p></li></ul>' + T + '<script>alert(1)</script>')
check('paragraphe, liste, tableau reconnus', [x['k'] for x in b] == ['p', 'list', 'table'], [x['k'] for x in b])
check('gras et souligné conservés', {'b'} in [r.get('fmt') for r in b[0]['runs']] and {'u'} in [r.get('fmt') for r in b[0]['runs']])
check('colspan lu', b[2]['rows'][0][0]['colspan'] == 2)
check('script jamais exporté', 'alert' not in str(b))
check('HTML vide / invalide sans erreur', parse_blocks('') == [] and isinstance(parse_blocks('<table><td>x'), list))
check('formule : repli texte lisible', latex_to_text(r'\frac{a+b}{c}') == '(a+b)/(c)' and latex_to_text(r'x^2+\alpha') == 'x²+α', latex_to_text(r'x^2+\alpha'))
try:
    import matplotlib  # noqa
    p = formula_png(r'\frac{a+b}{c}')
    check('formule : image PNG générée', p and p[0][:4] == b'\x89PNG' and p[1] > 0 and p[2] > 0)
    check('formule non comprise (matrice) : repli sans erreur', formula_png(r'\begin{pmatrix}1&2\\3&4\end{pmatrix}') is None)
except ImportError:
    check('matplotlib absent : pas d\'image, pas d\'erreur', formula_png('a') is None)

segs = split_answer_text('Question 1 (T) — Réponse : un\ndeux\n\nQuestion 2 (U) — Réponse : B',
                         {'pq_1': 'un\ndeux', 'pq_1__rich': '<p>un</p><p>deux</p>', 'pq_2': 'B'})
check('découpage : texte, réponse enrichie, texte', [k for k, _ in segs][:3] == ['text', 'rich', 'text'], segs)
check('découpage : la réponse brute n\'est pas répétée', 'un\ndeux' not in ''.join(v for k, v in segs if k == 'text'))
check('copie sans mise en forme inchangée', split_answer_text('Question 1 — Réponse : a', {'pq_1': 'a'}) == [('text', 'Question 1 — Réponse : a')])
check('zone de repli (answer)', split_answer_text('abc', {'answer': 'abc', 'answer__rich': '<p><b>abc</b></p>'})[0][0] == 'rich')
check('texte de repli pq_N', fallback_text({'pq_2': 'b', 'pq_1': 'a', 'pq_1__rich': '<p>a</p>'}) == 'Question 1 — Réponse : a\n\nQuestion 2 — Réponse : b')

from reportlab.platypus import SimpleDocTemplate
from reportlab.lib.styles import getSampleStyleSheet
html = '<p>x <span data-latex="\\frac{1}{2}">z</span></p>' + T
tmp = []
fl = to_flowables(html, getSampleStyleSheet()['Normal'], 480, tmp)
n_fl = len(fl)
out = io.BytesIO(); SimpleDocTemplate(out).build(fl)
check('PDF construit (tableau + formule)', out.getvalue()[:4] == b'%PDF' and n_fl >= 3)
for f in tmp:
    os.remove(f)
import docx
d = docx.Document(); add_to_docx(d, d, html)
check('Word : vrai tableau avec cellule fusionnée', len(d.tables) == 1 and 'gridSpan' in d.tables[0]._tbl.xml)
check('Word : texte des cellules', 'Bilan' in d.tables[0]._tbl.xml and '200' in d.tables[0]._tbl.xml)
bad = R.count(False)
print(f"\n{len(R) - bad}/{len(R)} contrôles OK")
sys.exit(1 if bad else 0)
