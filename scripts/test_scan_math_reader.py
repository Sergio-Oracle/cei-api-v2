#!/usr/bin/env python
"""PDF SCANNÉ avec formules (services/scan_math_reader) : jamais de formule devinée, jamais de réponse de la marge visible ni fausse.
    cd cei-api-v2 && .venv-base/bin/python scripts/test_scan_math_reader.py   (aucune écriture ; PDF réel privé hors dépôt : section ignorée s'il est absent)

1. PDF réel de l'examen 256 transformé en SCAN (images sans couche texte, 150 / 200 / 300 dpi, rotation, bruit) :
   10 questions retrouvées, chaque « Réponse : … » de la marge égale à la vérité ou ABSENTE (jamais fausse), 5 propositions, images attachées ;
   l'OCR ne retrouve ni « Réponse » ni « Remarque » dans aucune image (la réponse de l'enseignant n'est jamais visible de l'étudiant).
2. Annexe colorée chevauchant du texte noir : effacée, texte noir conservé.
3. Un scan sans maths n'est pas touché (None : l'OCR habituel s'applique)."""
import os, re, shutil, subprocess, sys, tempfile, random
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PIL import Image, ImageDraw, ImageFilter
from services import scan_math_reader as S

RES = []
def chk(n, ok, d=''):
    RES.append(bool(ok)); print(('  ✔ ' if ok else '  ✘ ') + n + (f'  — {str(d)[:300]}' if d and not ok else ''))

TRUTH = {1: 'D, E', 2: 'A seulement', 3: 'B, C', 4: 'A, C', 5: 'C, D', 6: 'D, E', 7: 'D, E', 8: 'A, B', 9: 'A, C', 10: 'B, D'}
SRC = '/root/cei-fixtures-prives/epreuve_maths_series_qcm.pdf'


def to_scan(dpi, rot, noise, blur, tmp, name):
    d = os.path.join(tmp, name); os.makedirs(d)
    subprocess.run(['pdftoppm', '-r', str(dpi), '-png', SRC, d + '/p'], check=True, capture_output=True)
    ims = []
    for f in sorted(os.listdir(d)):
        im = Image.open(os.path.join(d, f)).convert('RGB')
        if rot: im = im.rotate(rot, resample=Image.BICUBIC, fillcolor=(255, 255, 255))
        if blur: im = im.filter(ImageFilter.GaussianBlur(blur))
        if noise:
            px = im.load(); rnd = random.Random(1)
            for _ in range(im.width * im.height // noise):
                x, y = rnd.randrange(im.width), rnd.randrange(im.height); v = rnd.randrange(60, 200); px[x, y] = (v, v, v)
        ims.append(im)
    out = os.path.join(tmp, name + '.pdf'); ims[0].save(out, save_all=True, append_images=ims[1:], resolution=dpi)
    return out


if os.path.exists(SRC) and shutil.which('pdftoppm') and shutil.which('tesseract'):
    tmp = tempfile.mkdtemp()
    for name, (dpi, rot, noise, blur) in {'200 dpi': (200, 0, 0, 0), '150 dpi': (150, 0, 0, 0), '300 dpi': (300, 0, 0, 0), 'rotation 0,6°': (200, 0.6, 0, 0), 'bruit': (200, 0, 400, 0.6)}.items():
        print(f'== scan {name} ==')
        r = S.read_scanned_pdf(to_scan(dpi, rot, noise, blur, tmp, name.split()[0] + str(dpi)))
        chk("le scan est reconnu comme PDF de maths (pas d'OCR brut)", r is not None)
        if r is None:
            continue
        t, rep = r
        qs = [int(x) for x in re.findall(r'(?m)^Question (\d+)\.', t)]
        chk("les 10 questions sont retrouvées, dans l'ordre", qs == list(range(1, 11)), qs)
        keys, cur = {}, None
        for l in t.split('\n'):
            m = re.match(r'^Question (\d+)\.', l)
            if m: cur = int(m.group(1))
            k = re.match(r'^Réponse : (.*)$', l)
            if k and cur: keys[cur] = k.group(1)
        wrong = {q: (keys[q], TRUTH[q]) for q in keys if keys[q] != TRUTH[q]}
        chk("AUCUNE réponse de la marge fausse (lue juste ou absente, jamais devinée)", not wrong, wrong)
        chk("les réponses de la marge sont lues (10 sur 10 sur ce scan)", len(keys) == 10 or name in ('bruit',), sorted(set(TRUTH) - set(keys)))
        chk("chaque question a ses propositions A. à E.", all(len(re.findall(r'(?m)^[A-E]\. ', blk)) == 5 for blk in re.split(r'(?m)^Question \d+\.', t)[1:]))
        chk("les zones de formules sont des images fidèles du scan (rien de deviné)", len(rep.images) >= 10 and rep.scan_images and not re.search(r'Yu|Eu,|€', t), len(rep.images))
        if name == '200 dpi':
            leaks = 0
            for nm, png in rep.images.items():
                p = os.path.join(tmp, nm); open(p, 'wb').write(png)
                o = subprocess.run(['tesseract', p, '-', '-l', 'fra+eng', '--psm', '6'], capture_output=True, text=True).stdout
                leaks += len(re.findall(r'(?i)r[ée]ponse|remarque|seulement', o))
            chk("l'OCR ne retrouve « Réponse » / « Remarque » dans AUCUNE image (jamais visible de l'étudiant)", leaks == 0, leaks)
    shutil.rmtree(tmp, ignore_errors=True)
else:
    print('== PDF réel / pdftoppm / tesseract absents : section ignorée ==')

print('\n== Annexe colorée sur texte noir ==')
im = Image.new('RGB', (600, 120), (255, 255, 255)); d = ImageDraw.Draw(im)
d.text((20, 40), 'Le critère de convergence permet', fill=(0, 0, 0))
d.text((150, 42), 'Reponse D, E', fill=(44, 120, 80))
before = im.copy()
out = S._erase_annotation(im, (44, 120, 80))
import numpy as np
a = np.asarray(out).astype(int); b = np.asarray(before).astype(int)
chk("plus aucun pixel teinté de l'annexe", int(((a.max(2) - a.min(2)) > 10).sum()) < 5, int(((a.max(2) - a.min(2)) > 10).sum()))
black_before = int(((b.max(2) < 60)).sum()); black_after = int(((a.max(2) < 60)).sum())
chk("le texte noir est conservé", black_after >= 0.9 * black_before, (black_before, black_after))

print('\n== Lecture de la réponse : accord entre lectures ==')
w = lambda *t: [(x, 90.0, 0, 0, 10, 10) for x in t]
chk("deux lectures identiques → réponse retenue", S._read_key([w('Réponse', 'D,E'), w('Réponse', ':', 'D.E'), w('Réponse', 'A')]) == 'Réponse : D, E')
chk("lectures qui divergent → aucune réponse (jamais devinée)", S._read_key([w('Réponse', 'D,E'), w('Réponse', 'A,E'), w('Réponse', 'B')]) is None)
chk("« À seulement » : lettre accentuée et mot reconnus", S._read_key([w('Réponse', 'À', 'Sseulement*'), w('Réponse', 'A', 'seulement*')]) == 'Réponse : A seulement')
chk("texte inattendu dans l'annexe → refusé", S._read_key([w('Réponse', 'D,E', 'x1'), w('Réponse', 'D,E', 'x1')]) is None)

print('\n== Scan sans maths ==')
tmp = tempfile.mkdtemp()
pg = Image.new('RGB', (1654, 2339), (255, 255, 255)); dd = ImageDraw.Draw(pg)
for i, l in enumerate(["Le droit civil est une branche du droit privé.", "Article 1 : la personne est sujet de droit.", "Article 2 : le contrat est la loi des parties."]):
    dd.text((200, 300 + 60 * i), l, fill=(0, 0, 0))
pdf = os.path.join(tmp, 'droit.pdf'); pg.save(pdf, resolution=200)
chk("un scan de droit n'est pas pris pour des maths (OCR habituel conservé)", S.read_scanned_pdf(pdf) is None)
shutil.rmtree(tmp, ignore_errors=True)

print(f"\n{sum(RES)}/{len(RES)} vérifications réussies")
sys.exit(0 if all(RES) else 1)
