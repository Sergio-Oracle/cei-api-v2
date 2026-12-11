#!/usr/bin/env python
"""Lecture des formules d'un PDF par la géométrie (services/pdf_math_reader) — aucune IA, donc rien d'inventé.
    cd cei-api-v2 && .venv-base/bin/python scripts/test_pdf_math_reader.py   (aucune écriture)

1. PDF réel d'un enseignant (épreuve d'analyse, 10 questions × 5 propositions, 50 formules) : chaque proposition est comparée à la
   transcription de référence, une par une (fichier privé hors dépôt : /root/cei-fixtures-prives/, test ignoré s'il est absent).
2. Pages synthétiques : fraction imbriquée, racine n-ième, intégrale à bornes, indice+exposant, nom de fonction, délimiteurs agrandis.
3. Sûreté : un caractère impossible à placer n'est JAMAIS deviné — la ligne devient « (voir l'image) » (+ image) et la page est signalée."""
import os, re, sys
sys.path.insert(0, '.')
from services import pdf_math_reader as M

RES = []
def chk(n, ok, d=''):
    RES.append(bool(ok)); print(('  ✔ ' if ok else '  ✘ ') + n + (f'  — {str(d)[:300]}' if d and not ok else ''))


def norm(s):
    s = s.replace('\\(', '').replace('\\)', '').replace('\\left', '').replace('\\right', '').replace('\\dfrac', '\\frac').replace('\\!', '')
    s = re.sub(r'\\(sin|cos|tan|ln|arctan|exp|log|lim)\b', r'\1', s)
    s = re.sub(r'([\^_])(\\[A-Za-z]+|[^{\\\s])', r'\1{\2}', s)
    return re.sub(r'\s+', '', s)


def options(txt):
    d, q = {}, None
    for l in txt.split('\n'):
        m = re.match(r'^Question\s+(\d+)', l)
        if m:
            q = int(m.group(1)); continue
        m = re.match(r'^([A-E])[.)]\s*(.*)$', l)
        if m and q:
            d[(q, m.group(1))] = m.group(2)
    return d


# ── 1. PDF réel ───────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
FIX = '/root/cei-fixtures-prives'
pdf, truth = FIX + '/epreuve_maths_series_qcm.pdf', FIX + '/epreuve_maths_series_qcm_verite.txt'
if os.path.exists(pdf) and os.path.exists(truth):
    print('== PDF réel : 50 formules ==')
    txt, rep = M.read_pdf(pdf)
    gt, got = options(open(truth, encoding='utf-8').read()), options(txt)
    bad = [k for k in gt if norm(gt[k]) != norm(got.get(k, ''))]
    chk(f"les {len(gt)} propositions sont identiques à la transcription de référence", not bad, [(k, gt[k], got.get(k)) for k in bad[:3]])
    chk("aucune ligne douteuse (aucun repli en image)", rep.ok and not rep.images, rep.uncertain)
    chk("structures lues : fractions, racines, sommes à bornes", rep.structures.get('frac', 0) >= 25 and rep.structures.get('rad', 0) >= 8 and rep.structures.get('op', 0) >= 50, rep.structures)
    chk("les « Réponse : D, E » restent après l'énoncé complet (jamais au milieu)", re.search(r'pro-\nposée converge\.\nRéponse : D, E\nA\.', txt) is not None, txt[:0])
    chk("les numéros de page ne polluent pas le texte", not re.search(r'^\d{1,2}$', txt, re.M))
    import utils
    chk("extract_text_from_pdf (utilisé par l'import, le chat, le comptage) passe par ce lecteur", '\\sum_{n=2}^{+\\infty}' in (utils.extract_text_from_pdf(pdf) or ''))
else:
    print('== PDF réel absent : section ignorée ==')


# ── 2. Pages synthétiques ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
H = 800.0
ROM, ITA, SYM, EXT, SM = 'LMRoman12-Regular', 'LMMathItalic12-Regular', 'LMMathSymbols10-Regular', 'LMMathExtension10-Regular', 'LMRoman8-Regular'


class Page:
    width, height = 600.0, H

    def __init__(self):
        self.chars, self.lines, self.rects = [], [], []

    def ch(self, t, x, bl, size=12.0, font=ROM, w=None):
        w = w if w is not None else size * 0.55
        self.chars.append({'text': t, 'x0': x, 'x1': x + w, 'size': size, 'fontname': font, 'top': bl - 0.8 * size, 'bottom': bl + 0.2 * size, 'matrix': (1, 0, 0, 1, x, H - bl)})
        return x + w

    def run(self, s, x, bl, size=12.0, font=ROM):
        for c in s:
            x = self.ch(c, x, bl, size, font)
        return x

    def bar(self, x0, x1, y):
        self.lines.append({'x0': x0, 'x1': x1, 'top': y, 'bottom': y})

    def find_tables(self):
        return []


def read(pg):
    rep = M.Report()
    return M._PageReader(pg, rep, 1).lines(), rep


print('\n== Pages synthétiques ==')
# a) A. u_n^2 : indice et exposant sur la même lettre, texte autour
p = Page(); x = p.run('A. Soit ', 100, 300); x = p.ch('u', x + 3, 300, 12, ITA); p.ch('n', x, 302, 8, SM if False else 'LMMathItalic8-Regular', w=4.5); p.ch('2', x, 295.7, 8, SM, w=4.5)
lines, rep = read(p)
chk("indice et exposant d'une même lettre : u_n^2", lines == [r'A. Soit \(u_n^2\)'] or lines == [r'A. Soit \(u^2_n\)'], lines)

# b) fraction imbriquée  (1 + 1/n) / 2   (trait principal à y=300, axe : ligne de base de la ligne = 303,5)
p = Page(); p.run('B. ', 100, 303.5); x0 = 140
p.bar(x0, x0 + 40, 300.0)
nx = p.ch('1', x0 + 4, 288.5, 12); nx = p.ch('+', nx, 288.5, 12)
p.bar(nx + 1, nx + 9, 285.0)                                    # fraction du numérateur : 1 / n
p.ch('1', nx + 2, 278.0, 12, w=6); p.ch('n', nx + 2, 295.0, 12, ITA, w=6)
p.ch('2', x0 + 17, 311.0, 12, w=6)
lines, rep = read(p)
chk("fraction imbriquée : \\dfrac{1 + \\dfrac{1}{n}}{2}", len(lines) == 1 and norm(lines[0]) == norm(r'B. \(\dfrac{1+\dfrac{1}{n}}{2}\)'), lines)
chk("fraction imbriquée : 2 fractions reconnues, rien d'oublié", rep.structures.get('frac') == 2 and rep.ok, (rep.structures, rep.uncertain))

# c) racine n-ième : \sqrt[3]{x}
p = Page(); p.run('C. ', 100, 300); gx = 140
p.ch('√', gx, 292.3, 12, SYM, w=10)
p.bar(gx + 10, gx + 17, 292.0)
p.ch('x', gx + 10, 300, 12, ITA, w=7)
p.ch('3', gx + 2, 297, 6, 'LMRoman6-Regular', w=3.5)
lines, rep = read(p)
chk("racine d'indice 3 : \\sqrt[3]{x}", len(lines) == 1 and norm(lines[0]) == norm(r'C. \(\sqrt[3]{x}\)'), lines)

# d) somme à bornes empilées (glyphe d'affichage) + nom de fonction avec exposant : \sum_{n=1}^{+\infty} \sin^2(n)
p = Page(); p.run('D. ', 100, 300); gx = 140
p.ch('∑︂', gx, 290, 10, EXT, w=14.4)
p.ch('+', gx + 2, 283, 8, SM, w=6); p.ch('∞', gx + 8, 283, 8, 'LMMathSymbols8-Regular', w=6)
p.ch('n', gx + 1, 311.7, 8, 'LMMathItalic8-Regular', w=5); p.ch('=', gx + 6, 311.7, 8, SM, w=6); p.ch('1', gx + 12, 311.7, 8, SM, w=4)
x = p.run('sin', gx + 18, 300); x2 = p.ch('2', x, 295.7, 8, SM, w=4.5); x = p.ch('(', x2 + 0.5, 300); x = p.ch('n', x, 300, 12, ITA); p.ch(')', x, 300)
lines, rep = read(p)
chk("somme à bornes empilées + sin² : \\sum_{n=1}^{+\\infty}\\sin^2(n)", len(lines) == 1 and norm(lines[0]) == norm(r'D. \(\sum_{n=1}^{+\infty}\sin^2(n)\)'), lines)

# e) la ligne voisine ne vole pas les indices : deux lignes à 16 pt d'écart
p = Page(); p.run('E. ', 100, 300); x = p.ch('a', 140, 300, 12, ITA); p.ch('2', x, 295.7, 8, SM, w=4.5)
p.run('F. ', 100, 316); x = p.ch('b', 140, 316, 12, ITA); p.ch('3', x, 311.7, 8, SM, w=4.5)
lines, rep = read(p)
chk("deux lignes voisines : chaque exposant reste sur sa ligne", [norm(l) for l in lines] == [norm(r'E. \(a^2\)'), norm(r'F. \(b^3\)')], lines)

# f) délimiteurs agrandis : \ln\left(\sqrt{x}\right)
p = Page(); x = p.run('G. ln', 100, 300)
p.ch('(︃', x, 286, 10, EXT, w=7.3)
gx = x + 7.3
p.ch('√︂', gx, 287, 10, EXT, w=10); p.bar(gx + 10, gx + 17, 286.8); p.ch('x', gx + 10, 300, 12, ITA, w=7)
p.ch(')︃', gx + 17, 286, 10, EXT, w=7.3)
lines, rep = read(p)
chk("parenthèses agrandies autour d'une racine : \\ln\\left(\\sqrt{x}\\right)", len(lines) == 1 and norm(lines[0]) == norm(r'G. \(\ln\left(\sqrt{x}\right)\)'), lines)

# g) bornes vides, texte pur → rien de mathématique inventé
p = Page(); p.run('H. Le texte seul reste du texte, 1/2 aussi.', 100, 300); p.ch('n', 400, 300, 12, ITA)
lines, rep = read(p)
chk("texte courant : aucune formule inventée autour des chiffres", lines and r'\(' in lines[0] and 'Le texte seul reste du texte, 1/2 aussi.' in lines[0], lines)

# ── 3. Sûreté : un caractère impossible à placer → image, jamais une formule devinée ─────────────────────────────────────────────────────────────
print('\n== Sûreté ==')
p = Page(); p.run('A. Voici ', 100, 300); x = p.ch('u', 160, 300, 12, ITA)
p.ch('k', 400, 270, 8, 'LMMathItalic8-Regular', w=5)          # petit caractère isolé, à 30 pt de toute ligne : aucun hôte possible
lines, rep = read(p)
chk("caractère sans hôte : la ligne est signalée (jamais devinée)", not rep.ok and rep.uncertain, (lines, rep.uncertain))

p = Page(); p.run('B. ', 100, 300); x = p.ch('u', 140, 300, 12, ITA); p.ch('k', x + 40, 300, 8, 'LMMathItalic8-Regular', w=5)   # exposant sans atome à gauche proche
p.ch('z', 400, 340, 8, 'LMMathItalic8-Regular', w=5)
lines, rep = read(p)
chk("aucune formule fausse n'est écrite pour une ligne douteuse : « (voir l'image) »", all(("voir l'image" in l) or ('z' not in l) for l in lines), lines)

# ── 4. Détection : une page de texte ordinaire n'est pas lue comme des maths ──────────────────────────────────────────────────────────────────────
p = Page(); p.run('Question 1. Le droit est une science.', 100, 300)
chk("page sans police mathématique : lecteur non utilisé", not M.page_has_math(p))
p = Page(); x = p.ch('α', 100, 300, 12, SYM); x = p.ch('n', x, 300, 12, ITA); x = p.ch('∑︁', x, 300, 10, EXT)
chk("page avec symboles et polices mathématiques : lecteur utilisé", M.page_has_math(p))

# ── 5. PDF scanné : texte lu par OCR → les formules ne sont pas fiables, l'enseignant est prévenu (jamais bloqué) ───────────────────────────────────
print('\n== PDF scanné ==')
chk("texte de maths reconnu comme tel", M.looks_mathematical("Soit f(x) = x^2\nSoit la suite u_n\nLa série converge"))
chk("texte de droit : pas d'avertissement de formules", not M.looks_mathematical("Le droit civil est une branche.\nArticle 1\nArticle 2"))
import shutil, subprocess, tempfile
if os.path.exists(pdf) and shutil.which('pdftoppm') and shutil.which('tesseract'):
    from PIL import Image
    d = tempfile.mkdtemp()
    subprocess.run(['pdftoppm', '-r', '120', '-f', '1', '-l', '1', '-png', pdf, d + '/pg'], check=True, capture_output=True)
    png = [f for f in os.listdir(d) if f.endswith('.png')][0]
    Image.open(os.path.join(d, png)).convert('RGB').save(d + '/scan.pdf', resolution=120)
    import utils
    rep = []
    txt = utils.extract_text_from_pdf(d + '/scan.pdf', math_report=rep)
    chk("PDF sans couche texte : lu par OCR, signalé (Report.ocr ou zones en image fidèle)", bool(txt) and any(r.ocr or r.scan_images for r in rep), rep)
    chk("… les formules sont gardées en image fidèle : aucun texte de formule abîmé (voir test_scan_math_reader)", "(voir l'image)" in (txt or '') and not re.search(r'Yu|€', txt or ''))
    shutil.rmtree(d, ignore_errors=True)
else:
    print('  (scan : pdftoppm/tesseract/PDF réel absents, section ignorée)')

# Régression 11/12/2026 : un PDF dont la dernière page est un tableau « Q1 | R1 », « Q2 | R3 »… (lignes annexes voisines, sans intitulé de
# question après elles) faisait boucler sans fin la mise en ordre des lignes annexes : l'envoi du sujet restait bloqué puis finissait en 504.
import signal as _sg
def _boucle(*_): raise TimeoutError('boucle infinie')
_pdf_p9 = os.path.join(os.path.dirname(__file__), 'fixtures', 'examen_p9s1_matrices_annexes.pdf')
if os.path.exists(_pdf_p9):
    _sg.signal(_sg.SIGALRM, _boucle); _sg.alarm(60)
    try:
        import utils as _u, time as _tm
        _t0 = _tm.time()
        _t = _u.extract_text_from_pdf(_pdf_p9, math_report=[])      # (extract_text_from_pdf avale l'exception et se replie : on mesure donc la durée)
        chk("PDF à lignes annexes voisines (réponses en tableau) : lu en moins de 10 s, sans boucle", bool(_t) and 'Question 10' in _t and _tm.time() - _t0 < 10)
    except TimeoutError:
        chk("PDF à lignes annexes voisines (réponses en tableau) : lu en moins de 10 s, sans boucle", False)
    finally:
        _sg.alarm(0)

print(f"\n{sum(RES)}/{len(RES)} vérifications réussies")
sys.exit(0 if all(RES) else 1)
