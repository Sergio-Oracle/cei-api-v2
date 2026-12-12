"""Lecture fidèle des formules d'un PDF, par la GÉOMÉTRIE du texte (aucune IA, donc rien d'inventé).

Pourquoi : `pdfplumber.extract_text()` aplatit les exposants, indices, fractions, sommes à bornes et racines : « ∑ nᵅ rⁿ » devient « ∑︁nαrn » avec des lignes isolées « n n ».
Un PDF produit par LaTeX / Word porte pourtant, pour chaque caractère, sa police, sa taille, sa ligne de base exacte et ses barres de fraction / de racine (traits).
On reconstruit donc le LaTeX à partir de là :

  * ligne de base de la ligne  = mode des lignes de base des caractères de taille normale ;
  * indice / exposant           = caractère plus petit, décalé vers le bas / le haut de la ligne de base, juste après son atome ;
  * fraction                    = trait horizontal avec du texte au-dessus (numérateur) et au-dessous (dénominateur) ;
  * racine                      = glyphe « √ » dont le trait de racine commence au bord droit du glyphe, indice de racine = petit caractère sur le glyphe ;
  * ∑ ∏ ∫ avec bornes           = petits caractères au-dessus / au-dessous du grand glyphe.

Invariant de sûreté : chaque caractère visible est consommé exactement une fois. S'il en reste un (structure inconnue), la page est déclarée « incertaine »
(`Report.uncertain`) et l'appelant se rabat sur l'image de la question : on n'affiche jamais une formule devinée.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# ── Polices et symboles ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
_MATH_FONT_RE = re.compile(r'Math|MSBM|MSAM|CMMI|CMSY|CMEX|STIX|Euler|Cambria', re.I)
_BIGOPS = {'∑': r'\sum', '∏': r'\prod', '∫': r'\int', '∮': r'\oint', '⋃': r'\bigcup', '⋂': r'\bigcap', '⨁': r'\bigoplus'}
_FUNCS = {'sin', 'cos', 'tan', 'cot', 'sec', 'csc', 'arcsin', 'arccos', 'arctan', 'sinh', 'cosh', 'tanh', 'ln', 'log', 'exp', 'lim', 'liminf', 'limsup',
          'max', 'min', 'sup', 'inf', 'det', 'dim', 'ker', 'deg', 'gcd', 'arg', 'Re', 'Im', 'Pr', 'sgn'}
_SYMBOLS = {
    'α': r'\alpha', 'β': r'\beta', 'γ': r'\gamma', 'δ': r'\delta', 'ε': r'\varepsilon', 'ϵ': r'\epsilon', 'ζ': r'\zeta', 'η': r'\eta', 'θ': r'\theta', 'ϑ': r'\vartheta',
    'ι': r'\iota', 'κ': r'\kappa', 'λ': r'\lambda', 'μ': r'\mu', 'ν': r'\nu', 'ξ': r'\xi', 'π': r'\pi', 'ϖ': r'\varpi', 'ρ': r'\rho', 'ϱ': r'\varrho', 'σ': r'\sigma',
    'ς': r'\varsigma', 'τ': r'\tau', 'υ': r'\upsilon', 'φ': r'\varphi', 'ϕ': r'\phi', 'χ': r'\chi', 'ψ': r'\psi', 'ω': r'\omega',
    'Γ': r'\Gamma', 'Δ': r'\Delta', 'Θ': r'\Theta', 'Λ': r'\Lambda', 'Ξ': r'\Xi', 'Π': r'\Pi', 'Σ': r'\Sigma', 'Υ': r'\Upsilon', 'Φ': r'\Phi', 'Ψ': r'\Psi', 'Ω': r'\Omega',
    '∈': r'\in', '∉': r'\notin', '∋': r'\ni', '⊂': r'\subset', '⊃': r'\supset', '⊆': r'\subseteq', '⊇': r'\supseteq', '∪': r'\cup', '∩': r'\cap', '∅': r'\emptyset',
    '∀': r'\forall', '∃': r'\exists', '∞': r'\infty', '≤': r'\le', '≥': r'\ge', '≠': r'\ne', '≈': r'\approx', '≡': r'\equiv', '∼': r'\sim', '≃': r'\simeq', '∝': r'\propto',
    '→': r'\to', '←': r'\leftarrow', '⇒': r'\Rightarrow', '⇐': r'\Leftarrow', '⇔': r'\Leftrightarrow', '↦': r'\mapsto', '↔': r'\leftrightarrow',
    '×': r'\times', '·': r'\cdot', '⋅': r'\cdot', '÷': r'\div', '±': r'\pm', '∓': r'\mp', '∂': r'\partial', '∇': r'\nabla', '∘': r'\circ', '⊕': r'\oplus', '⊗': r'\otimes',
    '∧': r'\wedge', '∨': r'\vee', '¬': r'\neg', '⟨': r'\langle', '⟩': r'\rangle', '‖': r'\|', '⌊': r'\lfloor', '⌋': r'\rfloor', '⌈': r'\lceil', '⌉': r'\rceil',
    '′': "'", '″': "''", '−': '-', '–': '-', '∕': '/', '⁄': '/', '∖': r'\setminus', '∣': r'\mid', '⊥': r'\perp', '∠': r'\angle', '°': r'^\circ', 'ℓ': r'\ell', 'ℏ': r'\hbar',
    '…': r'\ldots', '⋯': r'\cdots', '⋮': r'\vdots', '⋱': r'\ddots', '⋰': r'\iddots', '∑': r'\sum', '∏': r'\prod', '∫': r'\int', '∮': r'\oint', '≪': r'\ll', '≫': r'\gg', '∥': r'\parallel',
    '\u0338': r'\not', '{': r'\{', '}': r'\}', '%': r'\%', '&': r'\&', '#': r'\#', '$': r'\$', '_': r'\_', '\\': r'\backslash',
}
_BLACKBOARD = {'N': 'N', 'R': 'R', 'Z': 'Z', 'Q': 'Q', 'C': 'C', 'P': 'P', 'K': 'K', 'H': 'H', 'F': 'F'}
_STRONG_MATH_RE = re.compile('[∑∏∫√∈∉≤≥≠≈∞∂∇∪∩⊂⊃⇒⇔→αβγδεζηθικλμνξπρστυφχψωΓΔΘΛΞΠΣΦΨΩ\u239b-\u23a6\uf8eb-\uf8fb⋮⋱⋯]')

# Grands crochets / parenthèses d'une matrice (LaTeX pmatrix / bmatrix) : pièces haut / extension / bas → (côté, type) ; type p = parenthèses, b = crochets
_MBR = {}
for _cs, _side, _typ in (('\u239b\u239c\u239d\uf8eb\uf8ec\uf8ed', 'L', 'p'), ('\u23a1\u23a2\u23a3\uf8ee\uf8ef\uf8f0', 'L', 'b'),
                         ('\u239e\u239f\u23a0\uf8f6\uf8f7\uf8f8', 'R', 'p'), ('\u23a4\u23a5\u23a6\uf8f9\uf8fa\uf8fb', 'R', 'b')):
    for _c in _cs:
        _MBR[_c] = (_side, _typ)
# Polices de symboles (CMSY / Latin Modern) dont le texte extrait est le code brut du glyphe
_SYMBOL_CODES = {'6': '\u0338', '0': '′'}
# Accents isolés (police OT1 de LaTeX : l'accent est un glyphe à part, posé sur la lettre) → accent combinant Unicode
_ACCENTS = {'´': '\u0301', '\u02ca': '\u0301', '`': '\u0300', '\u02cb': '\u0300', 'ˆ': '\u0302', '¨': '\u0308', '˜': '\u0303',
            'ˇ': '\u030c', '˘': '\u0306', '¸': '\u0327', '˚': '\u030a'}
_PUNCT_END = ',;.:'
_DELIMS = {'(': r'\left(', ')': r'\right)', '[': r'\left[', ']': r'\right]', '{': r'\left\{', '}': r'\right\}'}


# ── Structures ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
@dataclass(eq=False)
class Tok:
    t: str                      # texte brut (caractère) — vide pour un composite
    x0: float
    x1: float
    size: float
    bl: float                   # ligne de base (en haut→bas)
    font: str = ''
    math: bool = False          # police mathématique ou structure
    kind: str = 'char'          # char | frac | rad | op
    latex: str = ''             # pour les composites
    blo: float = 0.0            # ligne de base la plus basse (dénominateur) d'un composite
    bhi: float = 0.0            # ligne de base la plus haute (numérateur)
    top: float = 0.0
    bot: float = 0.0
    side: str = ''              # grand crochet de matrice : côté « L » / « R »
    annot: bool = False         # texte annexe (autre famille de police, plus petit) : « Réponse : D, E »
    used: bool = False

    @property
    def cx(self) -> float:
        return (self.x0 + self.x1) / 2


@dataclass
class Report:
    pages_math: list = field(default_factory=list)       # pages reconstruites par géométrie
    uncertain: list = field(default_factory=list)        # [(page, [texte des caractères non consommés])]
    structures: dict = field(default_factory=dict)       # fractions / racines / sommes reconnues
    images: dict = field(default_factory=dict)           # {nom de fichier: PNG} des lignes qu'on n'a pas pu lire avec certitude (repli : image fidèle)
    ocr: bool = False                                    # PDF scanné : texte lu par OCR (les formules n'y sont PAS fiables)
    scan_images: bool = False                            # PDF scanné lu par services/scan_math_reader : les zones douteuses sont des images fidèles du scan
    scan_notes: dict = field(default_factory=dict)
    consigne_text: str = ''                              # scan : consigne du préambule (points par question, « tout ou rien »), lue par OCR et confirmée par 2 lectures sur 3 — pour le barème seulement, jamais affichée
    zone_text: dict = field(default_factory=dict)        # {nom d'image: texte lu par OCR de la zone} — donnée INTERNE, jamais affichée à l'étudiant

    @property
    def ok(self) -> bool:
        return not self.uncertain


def _family(fontname: str) -> str:
    n = (fontname or '').split('+')[-1]
    n = re.split(r'[-,]', n)[0]
    return re.sub(r'\d+$', '', n)


def is_math_font(fontname: str) -> bool:
    return bool(_MATH_FONT_RE.search(fontname or ''))


def page_has_math(page) -> bool:
    """Au moins quelques caractères dans une police mathématique, dont un symbole « fort » ou une taille d'indice."""
    n = strong = 0
    for c in page.chars:
        if is_math_font(c.get('fontname')) and c['text'].strip():
            n += 1
            if _STRONG_MATH_RE.search(c['text']):
                strong += 1
    return n >= 3 and strong >= 1


def pdf_has_math(path: str) -> bool:
    import pdfplumber
    with pdfplumber.open(path) as pdf:
        return any(page_has_math(p) for p in pdf.pages)


# ── Lecture d'une page ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def _tok_latex(tk: Tok) -> str:
    """LaTeX d'un caractère isolé (hors fonctions : géré par `_atoms_latex`)."""
    ch = tk.t[:1] if tk.t else ''
    if tk.kind != 'char':
        return tk.latex
    if tk.math and tk.font and 'MSBM' in tk.font.upper() and ch in _BLACKBOARD:
        return r'\mathbb{%s}' % _BLACKBOARD[ch]
    if ch in _SYMBOLS:
        return _SYMBOLS[ch]
    return ch


class _PageReader:
    def __init__(self, page, report: Report, pno: int):
        self.page, self.rep, self.pno = page, report, pno
        self.H = float(page.height)
        self.toks: list[Tok] = []
        self._load()

    # -- chargement ----------------------------------------------------------------------------------------------------------------------------------
    def _load(self):
        chars = [c for c in self.page.chars if c['text'] and (c['text'].strip() or c['size'] < 11)]
        msz = [round(c['size'], 1) for c in chars if is_math_font(c['fontname']) and c['text'].strip() and 'Extension' not in c['fontname'] and 'CMEX' not in c['fontname'].upper()]
        top = max(msz) if msz else 12.0
        sizes = {}
        for z in msz:
            if z >= 0.75 * top:
                sizes[z] = sizes.get(z, 0) + 1
        self.base = max(sizes, key=sizes.get) if sizes else 12.0
        # familles de police du texte courant (taille normale, hors police mathématique)
        fam = {}
        for c in chars:
            if c['size'] >= 0.9 * self.base and not is_math_font(c['fontname']) and c['text'].strip():
                f = _family(c['fontname']); fam[f] = fam.get(f, 0) + 1
        main_fams = {f for f, n in fam.items() if n >= 0.1 * max(fam.values())} if fam else set()
        big_fams = {_family(c['fontname']) for c in chars if c['size'] >= 0.9 * self.base and c['text'].strip()}   # police aussi employée en taille normale (chiffres de fraction / d'indice : pas du texte annexe)
        chars = self._compose_accents(chars)
        for c in chars:
            ch = c['text']
            if ch.startswith('(cid:') and 'MSAM' in (c['fontname'] or '').upper():
                continue                                   # case à cocher □ (police MSAM) : sans valeur pour la lecture du sujet
            fam_name = _family(c['fontname'])
            if fam_name in ('LMMathSymbols', 'CMSY') and ch in _SYMBOL_CODES:
                ch = c['text'] = _SYMBOL_CODES[ch]          # « 6 » = ≠ (barre oblique sur =), « 0 » = prime : codes bruts de la police de symboles
            elif fam_name in ('LMMathExtension', 'CMEX') and ch in 'pqrs':
                ch = c['text'] = '√'                        # signe radical agrandi (tailles 1 à 4)
            m = c.get('matrix')
            bl = self.H - m[5] if m else c['bottom'] - 0.2 * c['size']
            f = c['fontname']
            ismath = is_math_font(f)
            tk = Tok(ch, c['x0'], c['x1'], c['size'], bl, f, ismath, top=c['top'], bot=c['bottom'])
            if c['size'] < 0.9 * self.base and not ismath and _family(f) not in main_fams and _family(f) not in big_fams:
                tk.annot = True
            if ismath and ch in _MBR:
                tk.kind = 'mbr'; tk.side, tk.latex = _MBR[ch]
            elif ch[:1] in _BIGOPS and ismath:
                tk.kind = 'bigop'
            elif ismath and ch[:1] in _DELIMS and (len(ch) > 1 or 'Extension' in f or 'CMEX' in f.upper()):
                tk.kind = 'delim'; tk.latex = _DELIMS[ch[:1]]
            self.toks.append(tk)

    @staticmethod
    def _compose_accents(chars):
        """« ´ » puis « e » (ou l'inverse) superposés → « é » : l'accent isolé se pose sur la lettre qu'il recouvre (même ligne, même police)."""
        import unicodedata
        acc = [c for c in chars if c['text'] in _ACCENTS and not is_math_font(c['fontname'])]
        if not acc:
            return chars
        drop = set()
        for a in acc:
            cx = (a['x0'] + a['x1']) / 2
            best = None
            for c in chars:
                if c is a or id(c) in drop or len(c['text']) != 1 or not c['text'].isalpha() or c['fontname'] != a['fontname']:
                    continue
                if not (c['x0'] - 0.4 <= cx <= c['x1'] + 0.4):
                    continue
                if not (-0.7 * c['size'] <= a['top'] - c['top'] <= 0.3 * c['size']):
                    continue
                if best is None or abs((c['x0'] + c['x1']) / 2 - cx) < abs((best['x0'] + best['x1']) / 2 - cx):
                    best = c
            if best is None:
                continue
            comp = unicodedata.normalize('NFC', best['text'] + _ACCENTS[a['text']])
            if len(comp) == 1:
                best['text'] = comp
                drop.add(id(a))
        return [c for c in chars if id(c) not in drop]

    # -- matrices (pmatrix / bmatrix) ------------------------------------------------------------------------------------------------------------------
    def _bracket_stacks(self, side):
        ts = sorted([t for t in self.toks if t.kind == 'mbr' and t.side == side and not t.used], key=lambda t: (t.x0, t.top))
        stacks = []
        for t in ts:
            for st in stacks:
                last = st[-1]
                if abs(last.x0 - t.x0) <= 1.0 and last.latex == t.latex and t.top - max(x.bot for x in st) <= 1.2 * t.size and t.bot >= last.top:
                    st.append(t); break
            else:
                stacks.append([t])
        return [st for st in stacks if len(st) >= 2]

    def _matrices(self):
        S = self.base
        rights = self._bracket_stacks('R')
        for ls in self._bracket_stacks('L'):
            top, bot, x1 = min(t.top for t in ls), max(t.bot for t in ls), max(t.x1 for t in ls)
            ink = 0.75 * ls[0].size       # la boîte des pièces de crochet (police d'extension) est décalée vers le haut par rapport à l'encre : les lignes du bas sont plus bas que `bot`
            cand = [r for r in rights if r[0].latex == ls[0].latex and min(t.x0 for t in r) > x1
                    and abs(min(t.top for t in r) - top) <= 3.0 and abs(max(t.bot for t in r) - bot) <= 3.0]
            if not cand:
                continue
            rs = min(cand, key=lambda r: min(t.x0 for t in r))
            rights.remove(rs)
            rx0 = min(t.x0 for t in rs)
            content = [t for t in self.toks if not t.used and t.kind not in ('mbr', 'bigop') and not t.annot and x1 - 0.5 <= t.cx <= rx0 + 0.5
                       and top - 2.0 <= (t.top + t.bot) / 2 <= bot + ink + 2.0]
            for t in ls + rs:
                t.used = True
            if not content:
                self._lost = getattr(self, '_lost', []) + ls + rs
                continue
            for t in content:
                t.used = True
            size = max([t.size for t in content if t.kind == 'char'] + [S])
            rows = self._rows(content, size)
            cells_by_row = []
            for _, atoms in rows:
                atoms = sorted(atoms, key=lambda a: a['x0'])
                cells = []
                for a in atoms:
                    if cells and a['x0'] - cells[-1][-1]['x1'] <= 0.5 * size:
                        cells[-1].append(a)
                    else:
                        cells.append([a])
                cells_by_row.append([_fix_delims(_atoms_latex(c, True)) for c in cells])
            ncol = {len(r) for r in cells_by_row}
            if not cells_by_row or len(ncol) != 1 or '' in {x for r in cells_by_row for x in r}:
                # lignes de longueurs différentes : structure non fiable → image fidèle de la zone, jamais une matrice devinée
                self._lost = getattr(self, '_lost', []) + [t for t in content if t.kind == 'char'][:1] + ls[:1]
                continue
            env = 'pmatrix' if ls[0].latex == 'p' else 'bmatrix'
            lat = r'\begin{%s} %s \end{%s}' % (env, r' \\ '.join(' & '.join(r) for r in cells_by_row), env)
            row_bls = [bl for bl, _ in rows]
            # ligne de base du texte voisin (« A = » … « est décomposable ») : la matrice s'y accroche
            near = [t.bl for t in self.toks if not t.used and t.kind == 'char' and not t.annot and t.size >= 0.85 * S
                    and top - 2.0 <= (t.top + t.bot) / 2 <= bot + ink + 2.0 and min(row_bls) - 1.5 <= t.bl <= max(row_bls) + 1.5]
            bl = (sorted(near, key=lambda b: abs(b - sum(row_bls) / len(row_bls)))[0] if near else sum(row_bls) / len(row_bls))
            comp = Tok('', ls[0].x0, max(t.x1 for t in rs), S, bl, '', True, 'mat', lat, blo=max(row_bls), bhi=min(row_bls), top=top, bot=bot + ink)
            self.toks.append(comp)
            self.rep.structures['mat'] = self.rep.structures.get('mat', 0) + 1

    # -- barres (fractions, racines) -----------------------------------------------------------------------------------------------------------------
    def _bars(self):
        bars = []
        try:
            tables = [t.bbox for t in self.page.find_tables() if len(t.rows) >= 2 and len(t.rows[0].cells) >= 2]
        except Exception:
            tables = []
        for l in list(self.page.lines) + list(self.page.rects):
            if abs(l['bottom'] - l['top']) > 1.3 or (l['x1'] - l['x0']) < 3 or (l['x1'] - l['x0']) > 0.6 * self.page.width:
                continue
            y = (l['top'] + l['bottom']) / 2
            if any(b[0] - 2 <= l['x0'] and l['x1'] <= b[2] + 2 and b[1] - 2 <= y <= b[3] + 2 for b in tables):
                continue
            bars.append({'x0': l['x0'], 'x1': l['x1'], 'y': y})
        return bars

    # -- réduction des structures : du plus étroit au plus large ---------------------------------------------------------------------------------
    def _reduce(self):
        bars = sorted(self._bars(), key=lambda b: (b['x1'] - b['x0']))
        S = self.base
        for b in bars:
            pool = [t for t in self.toks if not t.used and not t.annot]
            rad = None
            for g in pool:
                if g.t[:1] == '√' and abs(g.x1 - b['x0']) <= 3.0 and g.top - 1.5 <= b['y'] <= g.bot + 1.5:
                    rad = g
                    break
            if rad is not None:
                inner = [t for t in pool if t is not rad and b['x0'] - 0.3 <= t.cx <= b['x1'] + 0.3 and b['y'] + 1.5 <= self._hi(t) <= b['y'] + 13.0 * S / 12.0 + 1.0]
                idx = [t for t in pool if t is not rad and t.kind == 'char' and t.size < 0.8 * S and rad.x0 - 1.0 <= t.cx <= rad.x1 and b['y'] - 7 <= t.bl <= self._rad_base(inner, b['y']) + 1.0]
                if not inner:
                    continue
                lim = max(t.bl for t in inner) + 6.0
                inner += [t for t in pool if t.kind == 'delim' and b['x0'] - 0.3 <= t.cx <= b['x1'] + 0.3 and b['y'] - 2.0 <= (t.top + t.bot) / 2 <= lim]
                for t in inner + idx + [rad]:
                    t.used = True
                body = self._inline(inner)
                index = self._inline(idx) if idx else ''
                base_bl = self._mode_bl(inner)
                lat = (r'\sqrt[%s]{%s}' % (index, body)) if index else (r'\sqrt{%s}' % body)
                comp = Tok('', min([rad.x0] + [t.x0 for t in idx]), b['x1'], S, base_bl, '', True, 'rad', lat,
                           blo=max(t.bl for t in inner), bhi=min(t.bl for t in inner), top=rad.top, bot=rad.bot)
                self.toks.append(comp)
                self.rep.structures['rad'] = self.rep.structures.get('rad', 0) + 1
                continue
            num = [t for t in pool if b['x0'] - 0.5 <= t.cx <= b['x1'] + 0.5 and b['y'] - 17.0 * S / 12.0 <= self._lo(t) <= b['y'] - 0.5]
            den = [t for t in pool if b['x0'] - 0.5 <= t.cx <= b['x1'] + 0.5 and b['y'] + 0.5 <= self._hi(t) <= b['y'] + 17.0 * S / 12.0]
            num = self._contiguous(num, b['y'], up=True)
            den = self._contiguous(den, b['y'], up=False)
            if not num or not den:
                continue
            for t in num + den:
                t.used = True
            lat = r'\dfrac{%s}{%s}' % (self._inline(num), self._inline(den))
            comp = Tok('', b['x0'], b['x1'], S, b['y'] + 0.25 * S, '', True, 'frac', lat,
                       blo=max(self._lo(t) for t in den), bhi=min(self._hi(t) for t in num), top=min(t.top for t in num), bot=max(t.bot for t in den))
            self.toks.append(comp)
            self.rep.structures['frac'] = self.rep.structures.get('frac', 0) + 1

    @staticmethod
    def _lo(t: Tok) -> float:
        return t.blo if t.kind in ('frac', 'rad', 'mat') else t.bl

    @staticmethod
    def _hi(t: Tok) -> float:
        return t.bhi if t.kind in ('frac', 'rad', 'mat') else t.bl

    @staticmethod
    def _rad_base(inner, y):
        return max([t.bl for t in inner] + [y])

    @staticmethod
    def _mode_bl(toks):
        cnt = {}
        big = max(t.size for t in toks)
        for t in toks:
            if t.size >= 0.85 * big:
                k = round(t.bl, 1); cnt[k] = cnt.get(k, 0) + 1
        return max(cnt, key=cnt.get) if cnt else toks[0].bl

    def _contiguous(self, cand, y, up):
        """Numérateur / dénominateur : la rangée de plus grands caractères la plus proche du trait, plus ses indices / exposants (fenêtre de ligne de base)."""
        if not cand:
            return []
        big = max(t.size for t in cand if t.kind == 'char') if any(t.kind == 'char' for t in cand) else self.base
        mains = [t for t in cand if t.kind != 'char' or t.size >= 0.85 * big]
        if not mains:
            return []
        rows = {}
        for t in mains:                      # une fraction imbriquée est rangée selon sa ligne de base (axe), pas selon son dénominateur
            rows.setdefault(round(t.bl / 1.5), []).append(t)
        near = min(rows, key=lambda r: abs(r * 1.5 - y))
        keep = list(rows[near])
        bl = sum(t.bl for t in keep) / len(keep)
        for t in cand:
            if t in keep or t in mains:
                continue
            off = t.bl - bl
            if -0.8 * big <= off <= 0.45 * big:
                keep.append(t)
        return keep

    # -- sommes, produits, intégrales avec bornes ------------------------------------------------------------------------------------------------
    def _bigops(self):
        row_bls = sorted({round(t.bl, 1) for t in self.toks if not t.used and not t.annot and t.kind == 'char' and t.size >= 0.9 * self.base})
        win = lambda t: any(-0.8 * self.base <= t.bl - r <= 0.45 * self.base for r in row_bls)
        for g in [t for t in self.toks if t.kind == 'bigop' and not t.used]:
            pool = [t for t in self.toks if not t.used and t is not g and not t.annot and t.size < 0.85 * self.base and t.kind == 'char' and not win(t)]
            up = [t for t in pool if g.x0 - 3.0 <= t.cx <= g.x1 + 1.0 and g.bl - 16 <= t.bl <= g.bl - 1.0]
            lo = [t for t in pool if g.x0 - 3.0 <= t.cx <= g.x1 + 1.0 and g.bl + 10 <= t.bl <= g.bl + 30]
            g.used = True
            for t in up + lo:
                t.used = True
            lat = _BIGOPS[g.t[:1]]
            if lo:
                lat += '_{%s}' % self._inline(lo)
            if up:
                lat += '^{%s}' % self._inline(up)
            xs = [g.x0, g.x1] + [t.x0 for t in up + lo] + [t.x1 for t in up + lo]
            comp = Tok('', min(xs), max(xs), g.size, g.bl + 0.85 * g.size, '', True, 'op', lat, blo=g.bl, bhi=g.bl, top=g.top, bot=g.bot)
            self.toks.append(comp)
            self.rep.structures['op'] = self.rep.structures.get('op', 0) + 1

    # -- lignes ----------------------------------------------------------------------------------------------------------------------------------------
    def _rows(self, toks, level_size, tol=1.5):
        """Regroupe `toks` en lignes ; renvoie [(bl, [atomes])] où chaque atome porte ses indices / exposants (déjà convertis en LaTeX)."""
        main = [t for t in toks if (t.kind != 'char' or t.size >= 0.85 * level_size) and not t.annot]
        small = [t for t in toks if t not in main and not t.annot]
        rows: list[dict] = []
        for t in sorted([m for m in main if m.kind == 'char'], key=lambda m: m.bl):
            for r in rows:
                if abs(r['bl'] - t.bl) <= tol:
                    r['toks'].append(t); break
            else:
                rows.append({'bl': t.bl, 'toks': [t]})
        for t in sorted([m for m in main if m.kind not in ('char', 'delim')], key=lambda m: m.bl):
            for r in rows:
                if abs(r['bl'] - t.bl) <= 3.5:
                    r['toks'].append(t); break
            else:
                rows.append({'bl': t.bl, 'toks': [t]})
        # délimiteurs agrandis : leur ligne de base ne dit rien (glyphe haut) ; ils entourent le contenu situé entre l'ouvrant et le fermant
        dl = sorted([m for m in main if m.kind == 'delim'], key=lambda m: m.x0)
        stack = []
        pair = {}
        for d in dl:
            if d.t[:1] in '([{':
                stack.append(d)
            elif stack:
                pair[id(d)] = stack.pop(); pair[id(pair[id(d)])] = d
        for d in dl:
            mate = pair.get(id(d))
            lo_x, hi_x = (d.x1, mate.x0) if (mate is not None and mate.x0 > d.x0) else ((mate.x1, d.x0) if mate is not None else (d.x1, d.x1 + 60))
            # le glyphe agrandi est toujours posé 4 à 20 pt AU-DESSUS de la ligne de base de son contenu (jamais en dessous)
            cands = [r for r in rows if 4.0 <= r['bl'] - d.bl <= 20.0]
            best, cnt = None, 0
            for r in cands:
                c = sum(1 for t in r['toks'] if t.kind != 'delim' and lo_x - 0.5 <= t.cx <= hi_x + 0.5)
                if c > cnt:
                    best, cnt = r, c
            if best is None and cands:
                best = min(cands, key=lambda r: abs(r['bl'] - d.bl - 10.0))
            if best is not None:
                best['toks'].append(d)
            else:
                self._lost = getattr(self, '_lost', []) + [d]
        if not rows and small:
            # niveau d'indices uniquement (ex. « n+1 ») : la ligne de base est celle des plus grands caractères
            big = max(t.size for t in small)
            return self._rows(small, big, tol)
        # indices / exposants → ligne la plus proche
        scripts = {id(r): [] for r in rows}
        lost = []
        for s in small:
            best = None
            for r in rows:
                off = s.bl - r['bl']
                if -0.8 * level_size <= off <= 0.45 * level_size:
                    if best is None or abs(off) < abs(s.bl - best['bl']):
                        best = r
            (scripts[id(best)].append(s) if best else lost.append(s))
        out = []
        for r in sorted(rows, key=lambda r: r['bl']):
            atoms = self._atoms(sorted(r['toks'], key=lambda t: t.x0), scripts[id(r)], r['bl'], level_size)
            out.append((r['bl'], atoms))
        self._lost = getattr(self, '_lost', []) + lost
        return out

    def _atoms(self, mains, scripts, bl, level_size):
        atoms = []
        scripts = sorted(scripts, key=lambda s: s.x0)
        for i, m in enumerate(mains):
            nxt = mains[i + 1].x0 if i + 1 < len(mains) else 1e9
            mine = [s for s in scripts if m.x0 <= s.x0 < nxt - 0.3]
            # un indice ne commence jamais avant la fin de l'atome (sinon il appartient à l'atome précédent)
            for s in mine:
                s.used = True   # consommé
            sup = [s for s in mine if s.bl - bl <= -0.17 * level_size]
            sub = [s for s in mine if s.bl - bl >= 0.065 * level_size]
            rest = [s for s in mine if s not in sup and s not in sub]
            if rest:
                self._lost = getattr(self, '_lost', []) + rest
            lat = _tok_latex(m)
            right = max([m.x1] + [s.x1 for s in mine])
            ismath = m.math or bool(mine)
            suffix = ''
            if sub:
                suffix += '_' + self._group(sub)
            if sup:
                g = self._inline(sup)
                suffix += g if g in ("'", "''") else '^' + (g if (len(g) == 1 or re.fullmatch(r'\\[A-Za-z]+', g)) else '{%s}' % g)      # prime : b' (jamais b^')
            atoms.append({'tok': m, 'latex': lat + suffix, 'x0': m.x0, 'x1': right, 'math': ismath, 'raw': m.t if m.kind == 'char' else None, 'suffix': suffix,
                          'top': min([m.top] + [s.top for s in mine]), 'bot': max([m.bot] + [s.bot for s in mine])})
        return atoms

    def _group(self, toks):
        s = self._inline(toks)
        return s if (len(s) == 1 or re.fullmatch(r'\\[A-Za-z]+', s)) else '{%s}' % s

    def _inline(self, toks) -> str:
        """LaTeX d'un groupe (numérateur, indice, radicande…) : une seule ligne attendue."""
        toks = list(toks)
        for t in toks:
            t.used = True
        size = max((t.size for t in toks if t.kind == 'char'), default=self.base)
        rows = self._rows(toks, size)
        if len(rows) > 1:
            self._lost = getattr(self, '_lost', []) + [t for t in toks if t.kind == 'char']
        parts = []
        for _, atoms in rows:
            parts.append(_atoms_latex(atoms, math=True))
        return _fix_delims(' '.join(p for p in parts if p).strip())

    # -- propositions disposées en colonnes ------------------------------------------------------------------------------------------------------------
    _LABEL_RE = re.compile(r'^(?:\d{1,2}|[A-Ha-h])[.)]$')

    @classmethod
    def _words(cls, atoms):
        words = []
        for a in atoms:
            if words and a['x0'] - words[-1][-1]['x1'] <= 2.5:
                words[-1].append(a)
            else:
                words.append([a])
        return words

    @classmethod
    def _label_of(cls, word):
        raw = ''.join(a['raw'] or '' for a in word)
        return raw if cls._LABEL_RE.match(raw) else None

    def _columns(self, out):
        """Propositions rangées en colonnes (LaTeX multicols) : une ligne d'étiquettes « 1. 2. 3. » puis, dessous, le contenu de chacune (une ou
        deux lignes, avec parfois « 5. Pas de bonne réponse » au milieu). On rend une ligne par proposition, « 1. contenu » : l'étiquette d'une
        colonne s'attache au contenu situé SOUS elle, jamais à un voisin."""
        def lab_row(o):
            ws = self._words(sorted(o['atoms'], key=lambda a: a['x0'])) if o.get('atoms') else []
            labs = [self._label_of(w) for w in ws]
            return (ws, labs) if ws and all(labs) else (None, None)
        res, i = [], 0
        while i < len(out):
            o = out[i]
            words, labels = lab_row(o)
            if words:
                xs = [w[0]['x0'] for w in words]
                body = []
                j = i + 1
                while (j < len(out) and out[j].get('atoms') and out[j]['bl'] - o['bl'] <= 3.5 * self.base
                       and min(a['x0'] for a in out[j]['atoms']) >= xs[0] - 8.0 and lab_row(out[j])[0] is None):
                    body.append(out[j]); j += 1
                if body:
                    nums = re.sub(r'\D', '', labels[-1])
                    last_num = int(nums) if nums else None
                    cols = [[] for _ in xs]                  # par colonne : une liste d'atomes par ligne
                    extra = []
                    for r in body:
                        rowcols = [[] for _ in xs]
                        cur_extra = None
                        for w in self._words(sorted(r['atoms'], key=lambda a: a['x0'])):
                            lab = self._label_of(w)
                            nl = re.sub(r'\D', '', lab) if lab else ''
                            if cur_extra is None and lab and last_num is not None and nl == str(last_num + len(extra) + 1) and w[0]['x0'] > xs[-1]:
                                cur_extra = []; extra.append(cur_extra)
                            if cur_extra is not None:
                                cur_extra.extend(w); continue
                            k = max([jj for jj, x in enumerate(xs) if w[0]['x0'] >= x - 8.0] or [0])
                            rowcols[k].extend(w)
                        for k in range(len(xs)):
                            if rowcols[k]:
                                cols[k].append(rowcols[k])
                    items = [[list(w)] + cols[k] for k, w in enumerate(words)] + [[e] for e in extra]
                    for n, rows_k in enumerate(items):
                        text = ' '.join(t for t in (_row_text(r) for r in rows_k) if t)
                        res.append({'bl': o['bl'] + 0.01 * n, 'flag': 0, 'text': text, 'top': o['top'], 'bot': body[-1]['bot'],
                                    'atoms': [a for r in rows_k for a in r]})
                    i = j
                    continue
            res.append(o)
            i += 1
        return res

    # -- page entière ----------------------------------------------------------------------------------------------------------------------------------
    def lines(self) -> list[str]:
        self._lost = []
        self._reduce()
        self._matrices()
        self._bigops()
        pool = [t for t in self.toks if not t.used]
        annot = [t for t in pool if t.annot]
        for t in annot:
            t.used = True
        body = [t for t in pool if not t.annot]
        rows = self._rows(body, self.base)
        for t in body:
            t.used = True
        out = []
        for bl, atoms in rows:
            top = min([a['top'] for a in atoms] + [bl - 0.8 * self.base]) if atoms else bl
            bot = max([a['bot'] for a in atoms] + [bl + 0.3 * self.base]) if atoms else bl
            out.append({'bl': bl, 'flag': 0, 'text': _row_text(atoms), 'top': top, 'bot': bot, 'atoms': atoms})
        out = self._columns(out)
        # lignes dont un caractère n'a pas pu être placé avec certitude → image fidèle de la ligne (jamais une formule devinée)
        bad_rows = set()
        for t in self._lost:
            cy = (t.top + t.bot) / 2
            hit = [i for i, o in enumerate(out) if o['top'] - 2 <= cy <= o['bot'] + 2]
            bad_rows.add(hit[0] if hit else min(range(len(out)), key=lambda i: abs(out[i]['bl'] - t.bl)) if out else None)
        bad_rows.discard(None)
        for i in sorted(bad_rows):
            o = out[i]
            o['image'] = self._crop(o['top'], o['bot'], i)
            lab = re.match(r'^(\(?[A-Ha-h][.)]\s)', o['text'])
            o['text'] = (lab.group(1).strip() + ' ' if lab else '') + "(voir l'image)" + ('\n[IMAGE:%s]' % o['image'] if o['image'] else '')
        arows: list[dict] = []
        for t in sorted(annot, key=lambda t: (round(t.bl, 0), t.x0)):
            for r in arows:
                if abs(r['bl'] - t.bl) <= 1.2:
                    r['t'].append(t); break
            else:
                arows.append({'bl': t.bl, 't': [t]})
        for r in arows:
            ts = sorted(r['t'], key=lambda t: t.x0)
            txt = ''
            for i, t in enumerate(ts):
                if i and t.x0 - ts[i - 1].x1 > 1.5 and not txt.endswith(' ') and t.t != ' ':
                    txt += ' '
                txt += t.t
            out.append({'bl': r['bl'], 'flag': 1, 'text': re.sub(r'\s+', ' ', txt).strip(), 'top': r['bl'], 'bot': r['bl']})
        out.sort(key=lambda o: (o['bl'], o['flag']))
        # pied de page : un numéro de page seul, en bas, n'est pas du sujet
        out = [o for o in out if not (o['flag'] == 0 and re.fullmatch(r'\d{1,3}', o['text']) and o['bl'] > 0.9 * self.H)]
        # le texte annexe (« Réponse : D, E ») se range APRÈS les lignes de suite de l'énoncé, juste avant la première proposition
        label = re.compile(r'^(?:[A-Ha-h][.)]\s|Question\s+\d|Exercice\b|Partie\b|\d{1,2}[.)]\s)')
        i = 0
        moved = set()      # chaque ligne annexe n'est déplacée qu'UNE fois : deux lignes annexes voisines se renvoyaient sans fin la balle (boucle infinie, 11/12)
        while i < len(out):
            if out[i]['flag'] == 1 and id(out[i]) not in moved:
                j = i + 1
                while j < len(out) and j <= i + 3 and not (out[j]['flag'] == 0 and label.match(out[j]['text'])):
                    j += 1
                if j < len(out) and j <= i + 3 and j > i + 1:
                    moved.add(id(out[i]))
                    out.insert(j - 1, out.pop(i))
                    continue
            i += 1
        if bad_rows:
            self.rep.uncertain.append((self.pno, sorted({t.t for t in self._lost})[:12]))
        return [_fix_text(o['text']) for o in out if o['text']]

    def _crop(self, top, bot, idx):
        """PNG (200 dpi) de la bande [top, bot] de la page ; renvoie le nom de fichier (stocké dans Report.images) ou '' si le rendu est impossible."""
        try:
            import io
            box = (0, max(0.0, top - 3.0), float(self.page.width), min(self.H, bot + 3.0))
            im = self.page.crop(box).to_image(resolution=200).original
            buf = io.BytesIO(); im.save(buf, format='PNG')
            name = 'cei_pdf_p%d_%d.png' % (self.pno, len(self.rep.images) + 1)
            self.rep.images[name] = buf.getvalue()
            return name
        except Exception:
            return ''


# ── Mise en mots / en maths ────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
_LIGATURES = {'ﬁ': 'fi', 'ﬂ': 'fl', 'ﬀ': 'ff', 'ﬃ': 'ffi', 'ﬄ': 'ffl', 'ﬅ': 'st', 'ﬆ': 'st', '\u00ad': ''}
_ACC_TEXT = {k: v for k, v in _ACCENTS.items() if k not in ('`', '\u02cb')}


def fix_text(t: str) -> str:
    """Texte ordinaire d'un PDF LaTeX : ligatures (ﬁ ﬂ…) défaites ; accent isolé qui suit sa lettre (« e´ » → « é »), sauf si le résultat n'est pas une lettre."""
    import unicodedata
    for k, v in _LIGATURES.items():
        t = t.replace(k, v)
    if any(a in t for a in _ACC_TEXT):
        out = []
        for ch in t:
            if ch in _ACC_TEXT and out and out[-1].isalpha():
                comp = unicodedata.normalize('NFC', out[-1] + _ACC_TEXT[ch])
                if len(comp) == 1:
                    out[-1] = comp
                    continue
            out.append(ch)
        t = ''.join(out)
    return t


_fix_text = fix_text


def _push(out: list, piece: str) -> None:
    """Ajoute `piece` ; une commande LaTeX (\\sum, \\alpha…) ne doit jamais être collée à la lettre ou au chiffre qui suit."""
    if out and piece and re.search(r'\\[A-Za-z]+$', out[-1]) and re.match(r'[A-Za-z0-9]', piece):
        out.append(' ')
    out.append(piece)


def _is_letter(a) -> bool:
    return a['raw'] is not None and a['raw'].isascii() and a['raw'].isalpha() and not a['tok'].math


def _atoms_latex(atoms, math: bool = True) -> str:
    """Concatène des atomes en LaTeX (mode maths) en reconnaissant les noms de fonction (sin, ln…) écrits en romain."""
    out = []
    i = 0
    n = len(atoms)
    while i < n:
        a = atoms[i]
        if _is_letter(a):
            j = i
            word = ''
            while j < n and _is_letter(atoms[j]) and (j == i or atoms[j]['x0'] - atoms[j - 1]['x1'] < 1.6):
                word += atoms[j]['raw']; j += 1
                if atoms[j - 1]['suffix']:
                    break                       # un exposant ferme la suite de lettres : « sin² »
            last_suffix = atoms[j - 1]['suffix']
            core = word
            if word in _FUNCS:
                _push(out, '\\' + word + (last_suffix if last_suffix else ' '))
            else:
                # texte romain dans une formule : on ne devine pas, on le garde tel quel en \mathrm
                _push(out, r'\mathrm{%s}%s' % (core, last_suffix))
            i = j
            continue
        gap = a['x0'] - atoms[i - 1]['x1'] if i else 0
        if out and gap > 2.6 and not out[-1].endswith(' '):
            out.append(' ')
        _push(out, a['latex'])
        i += 1
    return re.sub(r'\\not\s*=', r'\\neq', re.sub(r'\s+', ' ', ''.join(out)).strip())


def _fix_delims(lat: str) -> str:
    """`\\left(` / `\\right)` doivent être appariés ; sinon on retombe sur des parenthèses ordinaires (jamais de LaTeX invalide)."""
    depth = 0
    for m in re.finditer(r'\\(left|right)', lat):
        depth += 1 if m.group(1) == 'left' else -1
        if depth < 0:
            break
    if depth == 0 and 'left' not in lat and 'right' not in lat:
        return lat
    if depth == 0 and lat.count('\\left') == lat.count('\\right'):
        return lat
    return re.sub(r'\\(?:left|right)\s*', '', lat)


def _row_text(atoms) -> str:
    """Une ligne de texte : mots séparés par les écarts, séquences mathématiques entourées de \\( … \\)."""
    if not atoms:
        return ''
    words = []   # [{atoms, math, x0, x1}]
    for a in atoms:
        if words and a['x0'] - words[-1]['x1'] <= 2.5:
            w = words[-1]
            w['atoms'].append(a); w['x1'] = max(w['x1'], a['x1']); w['math'] = w['math'] or a['math']
        else:
            words.append({'atoms': [a], 'math': a['math'], 'x0': a['x0'], 'x1': a['x1']})
    # mot « romain » fait seulement de chiffres / opérateurs, collé à du maths : il en fait partie (« r ≤ 1 »)
    def _plain(w):
        return not w['math'] and all((x['raw'] or '') and re.fullmatch(r"[0-9+\-=()/|<>\[\]!*.,']", x['raw']) for x in w['atoms'])
    for _ in range(2):
        for i, w in enumerate(words):
            if _plain(w):
                if (i > 0 and words[i - 1]['math'] and w['x0'] - words[i - 1]['x1'] <= 4.6) or (i + 1 < len(words) and words[i + 1]['math'] and words[i + 1]['x0'] - w['x1'] <= 4.6):
                    w['math'] = True
    out = []
    i = 0
    while i < len(words):
        w = words[i]
        if not w['math']:
            out.append(''.join(x['raw'] if x['raw'] is not None else x['latex'] for x in w['atoms']))
            i += 1
            continue
        run = [w]
        j = i + 1
        while j < len(words) and words[j]['math'] and words[j]['x0'] - run[-1]['x1'] <= 4.6:
            run.append(words[j]); j += 1
        lat = _fix_delims(' '.join(_atoms_latex(r['atoms'], True) for r in run).strip())
        tail = ''
        while lat and lat[-1] in _PUNCT_END:
            tail = lat[-1] + tail; lat = lat[:-1].rstrip()
        out.append(r'\(%s\)%s' % (lat, tail) if lat else tail)
        i = j
    s = ' '.join(out)
    return re.sub(r'\s+', ' ', s).strip()


# ── API ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def read_pdf(path: str, plain_page=None):
    """Texte du PDF avec formules en LaTeX. `plain_page(page)` lit les pages sans formules (par défaut : extract_text).
    Renvoie (texte, Report)."""
    import pdfplumber
    rep = Report()
    pages = []
    with pdfplumber.open(path) as pdf:
        for no, page in enumerate(pdf.pages, 1):
            if page_has_math(page):
                try:
                    rd = _PageReader(page, rep, no)
                    lines = rd.lines()
                    rep.pages_math.append(no)
                    pages.append('\n'.join(lines))
                except Exception as e:      # jamais d'import perdu : texte ordinaire de la page, signalé comme incertain
                    rep.uncertain.append((no, ['erreur : %s' % e]))
                    pages.append((plain_page(page) if plain_page else page.extract_text()) or '')
            else:
                pages.append(fix_text((plain_page(page) if plain_page else page.extract_text()) or ''))
    return '\n'.join(p for p in pages if p).strip(), rep


_MATH_CUE_RE = re.compile(r'[=∑∫√≤≥∈Σπ^]|\b(?:lim|série|suite|intégrale|dérivée|fonction|converge|diverge|matrice|vecteur|polynôme|équation)\b', re.I)


def looks_mathematical(text: str) -> bool:
    """Texte (lu par OCR) qui parle de maths : au moins 3 lignes avec symbole ou vocabulaire mathématique."""
    return sum(1 for l in (text or '').split('\n') if _MATH_CUE_RE.search(l)) >= 3
