"""PDF SCANNÉ (sans couche texte) contenant des formules : jamais de formule devinée.

Un OCR lit mal les formules (« Σu_n » devient « Yu, », « u_n ∈ ℕ » devient « u, € N ») et n'en dit rien. Les plateformes sérieuses (Mathpix…)
ne devinent pas quand elles doutent : elles gardent l'IMAGE de la zone. Même principe ici, avec la même convention que le lecteur de PDF
numériques (services/pdf_math_reader) :

  - le scan est lu par tesseract AVEC la position et la confiance de chaque mot ;
  - chaque question (« Question N. », repérée aussi par sa place au bord gauche : l'OCR lit parfois « uestion 7 ») forme une zone, qui peut
    continuer sur la page suivante ; une zone dont tous les mots sont lus avec certitude (confiance ≥ 85, aucun symbole de maths) reste du TEXTE ;
  - sinon la zone devient « Question N. (voir l'image) » + `[IMAGE:cei_scan_pP_N.png]` : l'image du scan lui-même, donc exacte ;
    les propositions « A. (voir l'image) »… sont comptées sur le scan et recoupées avec les autres questions ;
  - la réponse notée par l'enseignant dans la marge (« Réponse : D, E », souvent d'une autre COULEUR que le sujet) est une ANNEXE : sa couleur est
    apprise sur le document, ces pixels sont EFFACÉS des images (l'étudiant ne la voit jamais) et la réponse est lue à part, reprise en texte
    seulement si elle est lue avec certitude (sinon : signalée, jamais devinée).

`read_scanned_pdf(path)` renvoie None si le scan ne contient pas de maths (l'OCR habituel s'applique alors, inchangé)."""
import csv, glob, io, os, re, subprocess, tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from services.pdf_math_reader import Report

CONF_MIN = 85                                                          # un mot lu avec moins de certitude rend sa zone douteuse
_CUE_RE = re.compile(r'[=∑∫√≤≥∈Σπ^|<>€©°{}\[\]_~∞±×÷]|\b(?:lim|série|suite|intégrale|dérivée|fonction|converge|diverge|matrice|vecteur|polynôme|équation)\b', re.I)
_HEAD_STRICT = re.compile(r'^\s*Qu?estion\s*(\d{1,3})\b', re.I)
_HEAD_LOOSE = re.compile(r'^\W*[A-Za-z]{0,7}\W{0,2}\s*(\d{1,3})\s*[.:]')          # « uestion 7. », « ion 7. » : lu au bord gauche, avec son numéro
_LABEL_RE = re.compile(r'^\s*([A-H])(?:[.)]|\s|$)')
_KEY_START = re.compile(r'^R[ée]ponses?\s*:?', re.I)


def _tsv_lines(tsv_path):
    """Lignes d'une page : {words: [(texte, conf, x, y, w, h)], top, bot, left, right, text}."""
    rows = list(csv.DictReader(open(tsv_path, encoding='utf-8', errors='replace'), delimiter='\t', quoting=csv.QUOTE_NONE))
    by = {}
    for r in rows:
        if r.get('level') != '5' or not (r.get('text') or '').strip():
            continue
        by.setdefault((r['block_num'], r['par_num'], r['line_num']), []).append(
            (r['text'].strip(), float(r['conf']), int(r['left']), int(r['top']), int(r['width']), int(r['height'])))
    lines = []
    for ws in by.values():
        ws.sort(key=lambda w: w[2])
        lines.append({'words': ws, 'top': min(w[3] for w in ws), 'bot': max(w[3] + w[5] for w in ws),
                      'left': min(w[2] for w in ws), 'right': max(w[2] + w[4] for w in ws), 'text': ' '.join(w[0] for w in ws)})
    lines.sort(key=lambda l: (l['top'], l['left']))
    return lines


def _page_is_math(lines):
    """Page de maths : au moins 3 lignes avec symbole ou vocabulaire mathématique, ou 2 de ces lignes ET 3 lignes lues avec très peu de certitude.
    Une faible confiance SEULE (scan de mauvaise qualité, texte de droit) ne suffit pas : l'OCR habituel s'applique alors."""
    cues = sum(1 for l in lines if _CUE_RE.search(l['text']))
    low = sum(1 for l in lines if min(w[1] for w in l['words']) < 60)
    return cues >= 3 or (cues >= 2 and low >= 3)


# ── Couleur de l'annexe (« Réponse : D, E ») ─────────────────────────────────────────────────────────────────────────────────────────────────────
def _chroma(px):
    return max(px) - min(px)


def _learn_annotation_colour(pages_lines, pngs):
    """Couleur des mots « Réponse : … » (s'ils sont colorés) : médiane des pixels colorés dans leur boîte ; None si l'annexe est noire."""
    from PIL import Image
    samples = []
    for ls, png in zip(pages_lines, pngs):
        im = None
        for l in ls:
            for i, w in enumerate(l['words']):
                if _KEY_START.match(w[0]) and w[1] >= 60:
                    im = im or Image.open(png).convert('RGB')
                    x, y, ww, hh = w[2], w[3], w[4], w[5]
                    for px in im.crop((x, y, x + ww, y + hh)).getdata():
                        if _chroma(px) > 60 and sum(px) < 600:
                            samples.append(px)
    if len(samples) < 20:
        return None
    return tuple(sorted(p[c] for p in samples)[len(samples) // 2] for c in range(3))


def _annot_mask_np(im, col):
    """Masque (numpy, booléen) des pixels de l'annexe : couleur de l'annexe, élargi de 3 px aux pixels teintés alentour (halos de l'anticrénelage)."""
    import numpy as np
    from PIL import Image, ImageFilter
    a = np.asarray(im.convert('RGB'), dtype=np.int16)
    chroma = a.max(axis=2) - a.min(axis=2)
    strict = (chroma > 22) & (np.abs(a - np.array(col, dtype=np.int16)).sum(axis=2) < 280)
    near = np.asarray(Image.fromarray((strict * 255).astype('uint8')).filter(ImageFilter.MaxFilter(7))) > 0
    bright = a.mean(axis=2) > 110                                       # un halo est clair ; un pixel sombre appartient au texte noir de l'énoncé (à préserver)
    return strict, near & (chroma > 8) & bright


def _annotation_mask(im, col):
    """Image « noir sur blanc » des seuls pixels de la couleur de l'annexe (pour la lire à part) ; None si aucun."""
    import numpy as np
    from PIL import Image
    strict, _ = _annot_mask_np(im, col)
    if strict.sum() <= 40:
        return None
    return Image.fromarray(np.where(strict, 0, 255).astype('uint8'), 'L')


def _erase_annotation(im, col):
    """L'annexe (et ses halos) devient blanche : l'étudiant ne doit jamais pouvoir la lire, même faiblement."""
    import numpy as np
    from PIL import Image
    strict, halo = _annot_mask_np(im, col)
    a = np.asarray(im.convert('RGB')).copy()
    a[strict | halo] = (255, 255, 255)
    a[a.min(axis=2) > 228] = (255, 255, 255)                           # résidus quasi blancs (bruit de compression) : blanc franc
    return Image.fromarray(a, 'RGB')


def _ocr_words(pil_img, env, scale=3, psm=6):
    from PIL import Image, ImageOps
    bb = ImageOps.invert(pil_img.convert('L')).getbbox()
    if bb:                                                             # annexe seule : rognée, agrandie, cadre blanc (l'OCR lit mieux une petite ligne isolée)
        pil_img = pil_img.crop(bb)
        pil_img = pil_img.resize((pil_img.width * scale, pil_img.height * scale), Image.LANCZOS)
        pil_img = ImageOps.expand(pil_img, border=30, fill=255)
    with tempfile.TemporaryDirectory() as tmp:
        p = os.path.join(tmp, 'm.png'); pil_img.save(p)
        subprocess.run(['tesseract', p, os.path.join(tmp, 'm'), '-l', 'fra+eng', '--psm', str(psm), 'tsv'], capture_output=True, timeout=60, env=env)
        t = os.path.join(tmp, 'm.tsv')
        return [w for l in _tsv_lines(t) for w in l['words']] if os.path.exists(t) else []


def _parse_key(words):
    """Lecture d'UNE tentative : (lettres, « seulement ») ou None si l'annexe contient autre chose que « Réponse : lettres »."""
    ws = [w for w in words if w[0].strip()]
    idx = next((i for i, w in enumerate(ws) if _KEY_START.match(w[0])), None)
    if idx is None:
        return None
    txt = ' '.join(w[0] for w in ws[idx:])
    txt = re.sub(r'^R[ée]ponses?\s*:?\s*', '', txt, flags=re.I).replace('À', 'A').replace('Â', 'A')
    alone = bool(re.search(r'seulement', txt, re.I))
    txt = re.sub(r'S?seulement', '', txt, flags=re.I)
    letters = re.findall(r'(?<![A-Za-zÀ-ÿ])([A-H])(?![A-Za-zà-ÿ])', txt)
    if not letters or re.search(r'[^A-H\s,.;:*]', txt):
        return None
    return tuple(letters), alone


def _read_key(attempts):
    """Réponse « Réponse : D, E » lue avec CERTITUDE : `attempts` = plusieurs lectures (échelles / modes différents) du même texte ;
    retenue seulement si au moins deux lectures donnent exactement les mêmes lettres. Sinon None (signalée, jamais devinée)."""
    parsed = [k for k in (_parse_key(a) for a in attempts) if k]
    if not parsed:
        return None
    key, n = Counter(parsed).most_common(1)[0]
    if n < 2:
        return None
    letters, alone = key
    return 'Réponse : ' + ', '.join(letters) + (' seulement' if alone else '')


def _read_key_image(mask, env):
    return _read_key([_ocr_words(mask, env, sc, ps) for sc, ps in ((3, 6), (4, 6), (4, 7), (5, 7), (3, 7))])


# ── Une page ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def _headers(lines):
    """Indices des lignes qui débutent une question : « Question N. » lu, ou (au bord gauche) un numéro suivi d'un point ; dédoublonné par numéro."""
    strict = [i for i, l in enumerate(lines) if _HEAD_STRICT.match(l['text'])]
    margin = Counter(round(lines[i]['left'] / 15) for i in strict).most_common(1)
    mx = margin[0][0] * 15 if margin else None
    heads = {}
    for i, l in enumerate(lines):
        m = _HEAD_STRICT.match(l['text'])
        if not m and mx is not None and abs(l['left'] - mx) <= 25:
            m = _HEAD_LOOSE.match(l['text'])
        if m:
            n = int(m.group(1))
            if n not in heads or (_HEAD_STRICT.match(l['text']) and not _HEAD_STRICT.match(lines[heads[n]]['text'])):
                if all(abs(lines[j]['top'] - l['top']) > 30 for j in heads.values() if j != heads.get(n)):
                    heads[n] = i
    return sorted(heads.values())


def _crop_png(im, top, bot, col):
    """PNG (octets) de la bande [top, bot], annexe colorée effacée, rognée à l'encre."""
    from PIL import Image, ImageChops
    top, bot = max(0, int(top)), min(im.height, int(bot))
    band = im.crop((0, top, im.width, bot)).copy()
    if col:
        band = _erase_annotation(band, col)
    bg = Image.new('RGB', band.size, (255, 255, 255))
    box = ImageChops.difference(band, bg).convert('L').point(lambda p: 255 if p > 60 else 0).getbbox()
    if box:
        pad = 12
        band = band.crop((max(0, box[0] - pad), max(0, box[1] - pad), min(band.width, box[2] + pad), min(band.height, box[3] + pad)))
    buf = io.BytesIO(); band.save(buf, format='PNG')
    return buf.getvalue()


def _split_inline_key(lines):
    """(lignes sans l'annexe, mots de l'annexe) quand l'annexe est NOIRE et inscrite en fin de ligne (« … Réponse : A, B »)."""
    ann, out = [], []
    for l in lines:
        ws = l['words']
        k = next((i for i, w in enumerate(ws) if _KEY_START.match(w[0])), None)
        if k is None:
            out.append(l); continue
        ann += ws[k:]
        main = ws[:k]
        if main:
            out.append({**l, 'words': main, 'text': ' '.join(w[0] for w in main), 'right': max(w[2] + w[4] for w in main)})
    return out, ann


def read_scanned_pdf(path, dpi=200):
    """(texte, Report) d'un PDF scanné qui contient des formules ; None si le scan n'en contient pas, si l'OCR est impossible ou si rien n'est lu."""
    try:
        if subprocess.run(['which', 'tesseract'], capture_output=True).returncode != 0:
            return None
        from PIL import Image
        with tempfile.TemporaryDirectory() as tmp:
            r = subprocess.run(['pdftoppm', '-r', str(dpi), '-png', path, os.path.join(tmp, 'page')], capture_output=True, timeout=300)
            pngs = sorted(glob.glob(os.path.join(tmp, '*.png')))
            if r.returncode != 0 or not pngs:
                return None
            env = {**os.environ, 'OMP_THREAD_LIMIT': '1'}

            def ocr(png):
                out = png[:-4]
                subprocess.run(['tesseract', png, out, '-l', 'fra+eng', '--psm', '6', 'tsv'], capture_output=True, timeout=90, env=env)
                return _tsv_lines(out + '.tsv') if os.path.exists(out + '.tsv') else []

            with ThreadPoolExecutor(max_workers=min(4, len(pngs))) as ex:
                per_page = list(ex.map(ocr, pngs))
            if not any(_page_is_math(ls) for ls in per_page if ls):
                return None
            col = _learn_annotation_colour(per_page, pngs)
            rep = Report(ocr=False)
            notes = {'key_unreadable': [], 'options_unsure': [], 'bad': 0}
            items = []                                                  # ('text', ligne) | ('q', {num, parts, key_words, key_line})
            for pno, (png, ls) in enumerate(zip(pngs, per_page), 1):
                if not ls:
                    continue
                im = Image.open(png).convert('RGB')
                ls = [l for l in ls if not (re.fullmatch(r'\d{1,3}', l['text']) and l['top'] > 0.9 * im.height)]       # pied de page
                if not _page_is_math(ls):
                    items += [('text', l['text']) for l in ls]
                    continue
                heads = _headers(ls)
                first = heads[0] if heads else len(ls)
                pre = ls[:first]
                if pno > 1 and any(it[0] == 'q' for it in items) and pre:        # suite de la question précédente (propositions reportées à la page suivante)
                    q = [it for it in items if it[0] == 'q'][-1][1]
                    q['parts'].append((pno, im, max(0, pre[0]['top'] - 8), (ls[first]['top'] - 8) if heads else min(im.height, max(l['bot'] for l in pre) + 10), pre))
                else:
                    for l in pre:
                        if min(w[1] for w in l['words']) >= CONF_MIN and not _CUE_RE.search(l['text']):
                            items.append(('text', l['text']))
                        else:
                            name = 'cei_scan_p%d_%d.png' % (pno, len(rep.images) + 1)
                            rep.images[name] = _crop_png(im, l['top'] - 6, l['bot'] + 6, col)
                            items += [('text', "(voir l'image)"), ('text', '[IMAGE:%s]' % name)]
                            notes['bad'] += 1
                for k, hi in enumerate(heads):
                    end = heads[k + 1] if k + 1 < len(heads) else len(ls)
                    reg = ls[hi:end]
                    num = int((_HEAD_STRICT.match(reg[0]['text']) or _HEAD_LOOSE.match(reg[0]['text'])).group(1))
                    bot = (ls[end]['top'] - 8) if end < len(ls) else min(im.height, max(l['bot'] for l in reg) + 10)
                    items.append(('q', {'num': num, 'parts': [(pno, im, reg[0]['top'] - 8, bot, reg)]}))

            # ── 2e passe : certitude, annexe, propositions ────────────────────────────────────────────────────────────────────────────────────
            qs = [it[1] for it in items if it[0] == 'q']
            for q in qs:
                body, ann_words, key_line = [], [], None
                for (pno, im, top, bot, reg) in q['parts']:
                    if col:                                              # annexe colorée : lue à part sur le masque de couleur
                        m = _annotation_mask(im.crop((0, int(top), im.width, int(bot))), col)
                        if m is not None:
                            key_line = key_line or _read_key_image(m, env)
                            ann_words.append(1)
                        lines = reg
                    else:
                        lines, aw = _split_inline_key(reg)
                        if aw:
                            ann_words.append(1)
                            key_line = key_line or (_read_key([aw, aw]) if all(w[1] >= CONF_MIN for w in aw if re.search(r'\w', w[0])) else None)
                    body += lines
                q['key_line'] = key_line
                if ann_words and not key_line:
                    notes['key_unreadable'].append(q['num'])
                words = [w for l in body for w in l['words']]
                # lignes de l'annexe colorée qui se lisent dans le texte (zones d'annexe) : ignorées pour la certitude
                q['certain'] = bool(words) and all(w[1] >= CONF_MIN for w in words) and not _CUE_RE.search(' '.join(w[0] for w in words))
                q['body'] = body
                letters = []
                for l in body[1:] if body else []:
                    m = _LABEL_RE.match(l['text'])
                    if m and m.group(1) not in letters:
                        letters.append(m.group(1))
                q['letters'] = letters

            def prefix_len(letters):
                n = 0
                while n < len(letters) and chr(65 + n) in letters:
                    n += 1
                return n if n == len(letters) else 0

            counts = [prefix_len(q['letters']) for q in qs if prefix_len(q['letters']) >= 2]
            mode = Counter(counts).most_common(1)[0][0] if counts else 0

            text = []
            for it in items:
                if it[0] == 'text':
                    text.append(it[1]); continue
                q = it[1]
                n_opts = prefix_len(q['letters'])
                if mode and n_opts != mode:
                    notes['options_unsure'].append(q['num']); n_opts = mode
                if q['certain']:
                    lines = [' '.join(w[0] for w in l['words']) for l in q['body']]
                    if q['key_line']:
                        j = next((j for j, t in enumerate(lines) if j and re.match(r'^[A-H][.)]\s', t)), len(lines))
                        lines.insert(j, q['key_line'])
                    text += lines
                    continue
                text.append("Question %d. (voir l'image)" % q['num'])
                for (pno, im, top, bot, reg) in q['parts']:
                    name = 'cei_scan_p%d_%d.png' % (pno, len(rep.images) + 1)
                    rep.images[name] = _crop_png(im, top, bot, col)
                    text.append('[IMAGE:%s]' % name)
                if q['key_line']:
                    text.append(q['key_line'])
                text += ['%s. (voir l\'image)' % chr(65 + i) for i in range(n_opts)]
                notes['bad'] += 1
            if notes['bad']:
                rep.scan_images = True
            if notes['key_unreadable']:
                rep.uncertain.append((0, ['réponse de la marge illisible, question(s) ' + ', '.join(map(str, notes['key_unreadable']))]))
            if notes['options_unsure']:
                rep.uncertain.append((0, ['nombre de propositions déduit des autres questions, question(s) ' + ', '.join(map(str, notes['options_unsure']))]))
            rep.scan_notes = notes
            return ('\n'.join(text), rep) if text else None
    except Exception as e:                                             # jamais une erreur : l'OCR habituel prend le relais
        print(f'[scan_math_reader] repli sur l\'OCR habituel : {e}')
        return None
