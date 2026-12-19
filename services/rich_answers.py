"""Réponses à mise en forme (gras, italique, souligné, listes, tableaux) aux questions ouvertes.

Conception — la réponse reste UNE chaîne de texte brut sous sa clé habituelle (« pq_3 »), lue telle quelle par la correction IA, le
compteur de mots, la détection de similarité et les exports. La version mise en forme est stockée À CÔTÉ, sous « pq_3__rich »
(HTML assaini). Le serveur fait foi : à chaque enregistrement il assainit le HTML reçu et RECALCULE le texte brut à partir de lui.

Assainissement par liste fermée (aucune bibliothèque) : seules les balises ci-dessous survivent, SANS aucun attribut (hors colspan /
rowspan bornés sur les cellules). Script, style, iframe, liens, images, gestionnaires d'événements : supprimés avec leur contenu.
Les balises sont rééquilibrées et placées dans un contexte valide (td dans tr dans table, li dans ul/ol), la taille est bornée."""
import json
import re
from html import escape, unescape
from html.parser import HTMLParser

RICH_SUFFIX = '__rich'
MAX_HTML_CHARS = 60000        # par réponse
MAX_TEXT_CHARS = 30000
MAX_ROWS = 60
MAX_COLS = 12
MAX_DEPTH = 12
MAX_FORMULAS = 200            # par réponse
MAX_LATEX = 500               # caractères par formule

_ALIASES = {'b': 'strong', 'i': 'em', 'ins': 'u', 'strike': 's', 'del': 's'}
_INLINE = {'strong', 'em', 'u', 's', 'sub', 'sup', 'code'}
_BLOCK = {'p', 'ul', 'ol', 'li', 'table', 'thead', 'tbody', 'tr', 'th', 'td'}
_VOID = {'br'}
_ALLOWED = _INLINE | _BLOCK | _VOID
_DROP_WITH_CONTENT = {'script', 'style', 'iframe', 'object', 'embed', 'noscript', 'template', 'svg', 'math', 'head', 'title',
                      'textarea', 'select', 'button', 'form', 'video', 'audio', 'canvas'}
# parent obligatoire (le plus proche ancêtre « structurel ») de chaque balise structurelle
_PARENT = {'li': {'ul', 'ol'}, 'tr': {'table', 'thead', 'tbody'}, 'td': {'tr'}, 'th': {'tr'},
           'thead': {'table'}, 'tbody': {'table'}}
_CELL_CONTAINER = {'td', 'th', 'li'}


def rich_key(key: str) -> str:
    return f'{key}{RICH_SUFFIX}'


def is_rich_key(key) -> bool:
    return isinstance(key, str) and key.endswith(RICH_SUFFIX)


def _clean_latex(v) -> str:
    """LaTeX d'une formule : sans caractères de contrôle, sans délimiteurs (\\( \\) \\[ \\] $$) qui casseraient l'affichage, borné. '' si inutilisable."""
    if not isinstance(v, str):
        return ''
    v = re.sub(r'[\x00-\x1f\x7f]+', ' ', v)
    for d in ('\\(', '\\)', '\\[', '\\]', '$$'):
        v = v.replace(d, '')
    v = v.strip()
    return v if 0 < len(v) <= MAX_LATEX else ''


class _Cleaner(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out = []
        self.stack = []          # balises ouvertes (déjà émises)
        self.skip = 0            # profondeur dans une balise à supprimer avec son contenu
        self.skip_tag = None
        self.rows = 0
        self.cols = 0
        self.table_depth = 0
        self.formulas = 0

    # -- contexte -------------------------------------------------------
    def _nearest_struct(self):
        for t in reversed(self.stack):
            if t in ('ul', 'ol', 'table', 'thead', 'tbody', 'tr', 'td', 'th', 'li'):
                return t
        return None

    def _close_until(self, tag):
        while self.stack:
            t = self.stack.pop()
            self.out.append(f'</{t}>')
            if t == tag:
                break

    def handle_starttag(self, tag, attrs):
        tag = _ALIASES.get(tag, tag)
        if self.skip:
            if tag == self.skip_tag:
                self.skip += 1
            return
        if tag in _DROP_WITH_CONTENT:
            self.skip, self.skip_tag = 1, tag
            return
        if tag == 'span':
            # Formule : <span data-latex="…">\(…\)</span>, seul <span> admis. Le LaTeX est re-généré par le serveur (contenu du span ignoré),
            # borné et débarrassé des délimiteurs ; le rendu (KaTeX, trust désactivé) se fait côté navigateur. Le texte brut en garde \(…\).
            latex = dict(attrs).get('data-latex')
            if latex is not None:
                clean = _clean_latex(latex)
                if clean and self.formulas < MAX_FORMULAS:
                    self.formulas += 1
                    self.out.append(f'<span data-latex="{escape(clean, quote=True)}">\\({escape(clean, quote=False)}\\)</span>')
                self.skip, self.skip_tag = 1, 'span'
            return
        if tag not in _ALLOWED or len(self.stack) >= MAX_DEPTH:
            return
        if tag in _VOID:
            self.out.append('<br>')
            return
        if tag == 'table' and self.table_depth:
            return                                            # pas de tableau imbriqué
        # fermetures implicites (HTML collé sans balises de fin) : <li>a<li>b, <td>a<td>b, <tr>…<tr>, <p>a<p>b
        if self.stack and self.stack[-1] == 'p' and tag in _BLOCK:
            self._close_until('p')
        near = self._nearest_struct()
        if (tag == 'li' and near == 'li') or (tag in ('td', 'th') and near in ('td', 'th')):
            self._close_until(near)
            near = self._nearest_struct()
        elif tag == 'tr' and near in ('td', 'th', 'tr'):
            self._close_until('tr')
            near = self._nearest_struct()
        need = _PARENT.get(tag)
        if need is not None and near not in need:
            return                                            # contexte invalide : balise ignorée (le texte reste)
        if tag == 'tr':
            self.rows += 1
            if self.rows > MAX_ROWS:
                return
            self.cols = 0
        if tag in ('td', 'th'):
            self.cols += 1
            if self.cols > MAX_COLS or self.rows > MAX_ROWS:
                return
        if tag == 'table':
            self.table_depth += 1
        extra = ''
        if tag in ('td', 'th'):
            for k, v in attrs:
                if k in ('colspan', 'rowspan') and v and v.strip().isdigit() and 1 < int(v) <= MAX_COLS:
                    extra += f' {k}="{int(v)}"'
        self.out.append(f'<{tag}{extra}>')
        self.stack.append(tag)

    def handle_endtag(self, tag):
        tag = _ALIASES.get(tag, tag)
        if self.skip:
            if tag == self.skip_tag:
                self.skip -= 1
                if not self.skip:
                    self.skip_tag = None
            return
        if tag in _VOID or tag not in self.stack:
            return
        if tag == 'table':
            self.table_depth = max(0, self.table_depth - 1)
        self._close_until(tag)

    def handle_data(self, data):
        if self.skip or not data:
            return
        self.out.append(escape(data, quote=False))

    def close(self):
        super().close()
        while self.stack:
            self.out.append(f'</{self.stack.pop()}>')


def sanitize_html(html) -> str:
    """HTML assaini (liste fermée). Chaîne vide si rien de visible ne reste (réponse vide)."""
    if not isinstance(html, str) or not html.strip():
        return ''
    html = html[:MAX_HTML_CHARS * 2]
    c = _Cleaner()
    try:
        c.feed(html)
        c.close()
    except Exception:
        return escape(re.sub(r'<[^>]*>', ' ', html)[:MAX_HTML_CHARS], quote=False)
    out = ''.join(c.out)
    out = re.sub(r'<p>(?:\s|<br>)*</p>', '', out)                     # paragraphes vides
    out = re.sub(r'<(td|th)>\s*</\1>', r'<\1><p></p></\1>', out)       # cellules vides conservées (structure du tableau)
    if len(out) > MAX_HTML_CHARS:
        out = out[:MAX_HTML_CHARS]
        out = re.sub(r'<[^>]*$', '', out)                              # ne coupe pas une balise en deux
        c2 = _Cleaner(); c2.feed(out); c2.close(); out = ''.join(c2.out)
    return out if re.search(r'[^\s|]', to_text(out)) else ''           # un tableau sans aucun texte n'est PAS une réponse (comme le client)


class _Texter(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.lines = []
        self.cur = ''
        self.lists = []          # pile ('ul'|'ol', compteur)
        self.row = None          # cellules de la ligne en cours
        self.cell = None
        self.in_table = 0

    def _flush(self):
        if self.cur.strip():
            self.lines.append(self.cur.rstrip())
        self.cur = ''

    def handle_starttag(self, tag, attrs):
        if tag == 'br':
            if self.cell is not None:
                self.cell.append(' ')
            else:
                self._flush()
        elif tag in ('ul', 'ol'):
            self._flush(); self.lists.append([tag, 0])
        elif tag == 'li':
            self._flush()
            if self.lists:
                self.lists[-1][1] += 1
                self.cur = ('- ' if self.lists[-1][0] == 'ul' else f'{self.lists[-1][1]}. ') if self.cell is None else ''
        elif tag == 'table':
            self._flush(); self.in_table += 1
        elif tag == 'tr':
            self.row = []
        elif tag in ('td', 'th'):
            self.cell = []
        elif tag == 'p' and self.cell is None and not re.fullmatch(r'(-|\d+\.)\s*', self.cur):
            self._flush()                                     # <li><p>… : le repère « - » / « 1. » reste collé au paragraphe

    def handle_endtag(self, tag):
        if tag in ('p', 'li') and self.cell is None:
            self._flush()
        elif tag in ('ul', 'ol'):
            self._flush()
            if self.lists:
                self.lists.pop()
        elif tag in ('td', 'th'):
            if self.row is not None and self.cell is not None:
                self.row.append(re.sub(r'\s+', ' ', ''.join(self.cell)).strip())
            self.cell = None
        elif tag == 'tr':
            if self.row is not None and any(self.row):                     # une ligne entièrement vide n'apporte rien au texte
                self.lines.append('| ' + ' | '.join(self.row) + ' |')
            self.row = None
        elif tag == 'table':
            self.in_table = max(0, self.in_table - 1)

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)
        else:
            self.cur += data


def to_text(html) -> str:
    """Version texte brut d'une réponse mise en forme : paragraphes → lignes, listes → « - » / « 1. », tableaux → « | a | b | »."""
    if not isinstance(html, str) or not html:
        return ''
    t = _Texter()
    try:
        t.feed(html); t.close()
    except Exception:
        return unescape(re.sub(r'<[^>]*>', ' ', html)).strip()[:MAX_TEXT_CHARS]
    t._flush()
    return '\n'.join(t.lines)[:MAX_TEXT_CHARS]


def normalize_answers(raw):
    """Applique l'assainissement à une charge de réponses (chaîne JSON ou dict) : chaque « X__rich » est assaini et « X » recalculé.
    Renvoie le même type que reçu. Toute charge illisible est rendue telle quelle (comportement historique)."""
    is_str = isinstance(raw, str)
    if is_str:
        if '__rich' not in raw:
            return raw                                    # chemin rapide : aucune mise en forme dans cette copie
        try:
            data = json.loads(raw)
        except Exception:
            return raw
    else:
        data = raw
    if not isinstance(data, dict):
        return raw
    changed = False
    for k in [k for k in data if is_rich_key(k)]:
        base = k[:-len(RICH_SUFFIX)]
        clean = sanitize_html(data[k]) if isinstance(data[k], str) else ''
        if clean:
            data[k] = clean
            data[base] = to_text(clean)
        else:
            data.pop(k, None)                             # réponse vidée : plus de version mise en forme
            if base in data and isinstance(data[base], str):
                data[base] = ''
        changed = True
    if not changed:
        return raw
    return json.dumps(data, ensure_ascii=False) if is_str else data


def plain_answers(data):
    """Copie d'un dict de réponses sans les clés « __rich » (pour les consommateurs qui itèrent sur toutes les clés)."""
    if not isinstance(data, dict):
        return data
    return {k: v for k, v in data.items() if not is_rich_key(k)}


def plain_raw(raw):
    """Charge de réponses brute (chaîne JSON) sans les clés « __rich » : pour les replis qui transmettent la copie telle quelle à l'IA ou à un rapport."""
    if isinstance(raw, str) and RICH_SUFFIX in raw:
        try:
            data = json.loads(raw)
            if isinstance(data, dict):
                return json.dumps(plain_answers(data), ensure_ascii=False)
        except Exception:
            pass
    return raw
