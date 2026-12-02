"""Vérification de FOND des réponses du barème : une seconde lecture indépendante.

Les contrôles de forme (generation_check, subject_check) garantissent qu'une question a ses propositions et une clé lisible ; ils
ne disent pas si la clé est JUSTE. Examen 170 (12/11/2026) : « activer les {1} du {2} » avait pour clé 1-A, 2-C (« sauvegardes
manuelles ») alors que la bonne réponse est 2-B (« système d'exploitation »).

Ici, l'IA répond à chaque question fermée SANS voir le barème ; une divergence avec la clé n'est retenue que si une seconde lecture
indépendante, plus soigneuse, la confirme. La route de génération refait alors la question (puis la retire si elle reste contestée) ;
« à relire » ne sert plus que pour les sujets importés. Jamais bloquant : si la vérification échoue (IA indisponible, réponse
illisible), aucune alerte n'est produite.
"""
import re

_Q_RE = re.compile(r'(?ms)^[ \t]*Question\s+(\d{1,3})\s*[—\-–:.](.*?)(?=^[ \t]*Question\s+\d{1,3}\s*[—\-–:.]|^[ \t]*Partie\s+[—\-–]|^[ \t]*[═=─]{5,}|\Z)')
_MARK_RE = re.compile(r'\[(QCM_MULTI|QCM|VF|TROUS|ASSOCIATION|TRI|ORDRE|NUMERIQUE|COURT)\]', re.I)
_ANS_RE = re.compile(r'(?m)^[^\d\n]*?(\d{1,3})\s*[:=]\s*([^»\n]+?)\s*»?\s*$')      # tolère « [QCM] « 12: B » »
MAX_QUESTIONS = 80


def _closed_questions(content: str) -> list:
    out = []
    for m in _Q_RE.finditer(content or ''):
        body = m.group(2)
        mk = _MARK_RE.search(body.split('\n', 1)[0])
        if mk:
            out.append((m.group(1), mk.group(1).upper(), ('Question ' + m.group(1) + ' —' + body).strip()))
    return out[:MAX_QUESTIONS]


def _norm_key(marker: str, key: dict):
    """Clé du barème sous une forme comparable (ou None si absente / illisible)."""
    if not key:
        return None
    if marker in ('QCM', 'QCM_MULTI') and key.get('type') == 'qcm':
        return frozenset(str(x).upper() for x in key.get('letters') or [])
    if marker == 'VF' and key.get('type') == 'vf':
        return str(key.get('value', '')).strip().lower()
    if marker in ('TROUS', 'ASSOCIATION', 'TRI') and key.get('pairs'):
        return tuple(sorted((int(k), str(v).upper()) for k, v in key['pairs'].items()))
    if marker == 'ORDRE' and key.get('order'):
        return tuple(str(x).upper() for x in key['order'])                          # lettres du premier au dernier
    if marker == 'NUMERIQUE' and key.get('number'):
        n = key['number']
        return ('num', float(n['value']), float(n.get('tol') or 0.0), bool(n.get('percent')))
    if marker == 'COURT' and key.get('accepted'):
        from services.question_types import norm_text
        return frozenset(norm_text(a) for a in key['accepted'] if norm_text(a))
    return None


def _norm_answer(marker: str, raw: str):
    raw = (raw or '').strip()
    if not raw or '?' in raw:
        return None
    if marker in ('QCM', 'QCM_MULTI'):
        letters = re.findall(r'\b([A-H])\b', raw.upper())
        return frozenset(letters) if letters else None
    if marker == 'VF':
        m = re.search(r'\b(vrai|faux)\b', raw, re.I)
        return m.group(1).lower() if m else None
    if marker == 'ORDRE':
        letters = tuple(re.findall(r'\b([A-H])\b', raw.upper()))
        return letters if len(letters) >= 2 else None
    if marker == 'NUMERIQUE':
        return _eval_number(raw)
    if marker == 'COURT':
        from services.question_types import norm_text
        return norm_text(raw) or None
    pairs = re.findall(r'(\d{1,2})\s*[-–—=:]\s*([A-Ha-h])\b', raw)
    return tuple(sorted((int(a), b.upper()) for a, b in pairs)) if pairs else None


def _show(marker: str, v) -> str:
    if marker in ('QCM', 'QCM_MULTI'):
        return ', '.join(sorted(v))
    if marker == 'VF':
        return v.capitalize()
    if marker == 'ORDRE':
        return ', '.join(v)
    if marker == 'NUMERIQUE':
        x = v[1] if isinstance(v, tuple) else v
        return f"{x:g}".replace('.', ',')
    if marker == 'COURT':
        return ' | '.join(sorted(v)) if isinstance(v, (set, frozenset)) else str(v)
    return ', '.join(f"{a}-{b}" for a, b in v)


def _same(marker: str, a, k) -> bool:
    """La réponse de la seconde lecture `a` correspond-elle à la clé `k` ?"""
    if marker == 'NUMERIQUE':
        _, value, tol, percent = k
        allowed = abs(value) * tol / 100.0 if percent else tol
        allowed = max(allowed, abs(value) * 0.005, 1e-9)                              # tolérance de lecture : arrondi de la seconde lecture
        return abs(a - value) <= allowed
    if marker == 'COURT':
        # la réponse trouvée doit figurer parmi les réponses acceptées ; une réponse plus longue qui CONTIENT une réponse acceptée (ou l'inverse) est la même
        # réponse formulée autrement : ce n'est pas une divergence de clé (« concaténation et projection » pour « concaténation »)
        return a in k or any(x and (x in a or a in x) for x in k)
    return a == k


def _for_reader(marker: str, txt: str) -> str:
    """Texte de la question tel que le lit la seconde lecture : éléments à classer / associer NUMÉROTÉS 1, 2, 3… et catégories LETTRÉES.
    Sans cela le lecteur devine la numérotation (« 1-A, 2-B, 3-C, 4-D » par défaut) et contredit à tort une clé juste (constat du 02/12/2026)."""
    if marker not in ('TRI', 'ASSOCIATION'):
        return txt
    out, n = [], 0
    for line in txt.split('\n'):
        m = re.match(r'^(\s*)Cat[ée]gories\s*:\s*(.+)$', line, re.I)
        if m and marker == 'TRI':
            cats = [c.strip() for c in m.group(2).split('|') if c.strip()]
            line = f"{m.group(1)}Catégories : " + ' ; '.join(f"{chr(65 + i)} = {c}" for i, c in enumerate(cats))
        elif re.match(r'^\s*[-•*]\s+\S', line):
            n += 1
            line = re.sub(r'^(\s*)[-•*]\s+', lambda mm: f"{mm.group(1)}{n}. ", line, count=1)
        out.append(line)
    return '\n'.join(out)


_FORMATS = (
    "Exemples de lignes :\n"
    "12: B\n"
    "13: A, C\n"
    "14: Vrai\n"
    "15: 1-A, 2-C\n"
    "16: C, A, D, B\n"
    "17: 8*(512*512+512)\n"
    "18: SEP\n"
    "(question à choix : la lettre ; à choix multiples : les lettres ; Vrai/Faux : Vrai ou Faux ; texte à trous ou association : "
    "numéro du trou ou de l'élément, tiret, lettre de la proposition ; classement en catégories : numéro de l'élément, tiret, lettre de la "
    "catégorie ; remise en ordre : les lettres des éléments du premier au dernier, séparées par des virgules ; réponse numérique : une "
    "EXPRESSION arithmétique (chiffres, + - * / ** et parenthèses) que l'on évaluera — ne calcule JAMAIS de tête, écris l'expression ; "
    "réponse courte : le mot ou le nombre attendu.)\n")


def _eval_number(raw):
    """Nombre ou expression arithmétique (« 3*(512*512+512)+512*512 ») → float, sinon None. Évaluation sûre : aucun appel, aucun nom."""
    import ast
    t = str(raw or '').strip().strip('=').strip()
    t = t.replace('×', '*').replace('·', '*').replace('÷', '/').replace('−', '-').replace('^', '**')
    t = re.sub(r'(?<=\d)[\s\u00a0\u202f](?=\d{3}(?!\d))', '', t)           # séparateur de milliers
    t = re.sub(r'(?<=\d),(?=\d)', '.', t)
    if not t or not re.fullmatch(r'[\d\s.+\-*/()eE]+', t):
        from services.question_types import parse_number
        return parse_number(raw)

    def ev(node):
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return float(node.value)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            v = ev(node.operand)
            return v if isinstance(node.op, ast.UAdd) else -v
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow)):
            x, y = ev(node.left), ev(node.right)
            if isinstance(node.op, ast.Add): return x + y
            if isinstance(node.op, ast.Sub): return x - y
            if isinstance(node.op, ast.Mult): return x * y
            if isinstance(node.op, ast.Div): return x / y
            if abs(y) > 64 or abs(x) > 1e9:
                raise ValueError('puissance trop grande')
            return x ** y
        raise ValueError('expression non autorisée')
    try:
        v = ev(ast.parse(t, mode='eval'))
        return v if v == v and abs(v) != float('inf') else None
    except Exception:
        return None


def _read(content: str, rubric: str, ask, only_nums, careful: bool) -> list:
    """Une lecture : [(numéro, marqueur, clé du barème, réponse du lecteur)] pour chaque question où le lecteur diverge de la clé."""
    from routes.exams import _extract_correct_answers
    questions = _closed_questions(content)
    if only_nums is not None:
        only = {str(n) for n in only_nums}
        questions = [q for q in questions if q[0] in only]
    keys = _extract_correct_answers(rubric or '')
    todo = [(n, mk, txt) for n, mk, txt in questions if _norm_key(mk, keys.get(n)) is not None]
    if not todo:
        return []
    if ask is None:
        from services.ai_service import call_ai_simple as ask
    body = '\n\n'.join(_for_reader(mk, txt) for _, mk, txt in todo)
    if careful:
        prompt = ("Tu es un enseignant universitaire rigoureux et soigneux qui corrige un sujet. Réponds à chaque question ci-dessous en raisonnant soigneusement étape par étape "
                  "(vérifie chaque élément, chaque proposition, chaque opération) mais de façon CONCISE : quelques lignes par question, sans recopier l'énoncé ; puis donne ta réponse.\n"
                  "Termine par une section commençant par la ligne « RÉPONSES FINALES » puis UNE ligne par question, sous la forme NUMÉRO: RÉPONSE "
                  "— sans guillemets ni crochets.\n" + _FORMATS +
                  "Si tu n'es pas certain d'une réponse, écris par exemple « 16: ? ».\n\n" + body)
    else:
        prompt = ("Tu es un enseignant universitaire rigoureux. Réponds à chaque question ci-dessous, sans commentaire.\n"
                  "FORMAT STRICT : une ligne par question, dans l'ordre, sous la forme NUMÉRO: RÉPONSE — sans guillemets ni crochets.\n" + _FORMATS +
                  "Si tu n'es pas certain d'une réponse, écris par exemple « 16: ? ». N'écris rien d'autre.\n\n" + body)
    raw = ask(prompt) or ''
    if careful:
        parts = re.split(r'R[ÉE]PONSES?\s+FINALES?', raw, flags=re.I)
        raw = parts[-1] if len(parts) > 1 else raw
    given = {m.group(1): m.group(2) for m in _ANS_RE.finditer(raw)}
    out = []
    for n, mk, _ in todo:
        a = _norm_answer(mk, given.get(n))
        k = _norm_key(mk, keys.get(n))
        if a is None or k is None or _same(mk, a, k):
            continue
        out.append((n, mk, k, a))
    return out


STRICT_TYPES = ('ORDRE', 'TRI')       # réponses discutables par nature : les DEUX lectures doivent retrouver la clé


def disagreements(content: str, rubric: str, ask=None, only_nums=None, adjudicate=True) -> list:
    """[(numéro, marqueur, clé du barème, réponse de la seconde lecture)] pour chaque question dont la clé est CONTESTÉE.

    Une lecture isolée se trompe elle-même (02/12/2026 : deux clés justes contestées, une association et un calcul de paramètres) : une
    divergence n'est donc retenue que si une SECONDE lecture indépendante, plus soigneuse (raisonnement détaillé), la confirme.
    Exception, les remises en ordre et classements (ordre et catégories sont discutables par nature) : les deux lectures doivent retrouver
    la clé, la moindre divergence de l'une ou de l'autre suffit à contester la question.
    Liste vide si tout concorde ou si la vérification n'a pas pu se faire (jamais d'exception)."""
    try:
        first = _read(content, rubric, ask, only_nums, careful=False)
        if not adjudicate:
            return first
        strict = {q[0] for q in _closed_questions(content) if q[1] in STRICT_TYPES and (only_nums is None or q[0] in {str(n) for n in only_nums})}
        nums = sorted({n for n, *_ in first} | strict, key=int)
        if not nums:
            return []
        second = _read(content, rubric, ask, nums, careful=True)
        by_second = {x[0]: x for x in second}
        by_first = {x[0]: x for x in first}
        out = []
        for n in nums:
            if n in strict:
                hit = by_second.get(n) or by_first.get(n)             # l'une OU l'autre lecture diverge
            else:
                hit = by_second.get(n)                                # divergence confirmée par la lecture soignée
            if hit:
                out.append(hit)
        return out
    except Exception as e:
        print(f"[answer_verify] vérification non faite : {e}")
        return []


def _filled_text(question: str, key_block: str) -> str:
    """Texte à trous / à champs COMPLÉTÉ avec la bonne réponse du barème (« » si le type n'est pas un texte à compléter ou si la clé est illisible).
    Sert au contrôle factuel : une phrase incohérente une fois complétée (« le mécanisme d'attention 512 est intrinsèquement permuté ») est une question à refaire."""
    try:
        from services.question_types import extract_keys_from_block
        head = question.split('\n', 1)[0]
        body = question.split('\n', 1)[1] if '\n' in question else ''
        k = extract_keys_from_block(key_block or '')
        if re.search(r'\[CLOZE\]', head, re.I) and k.get('fields'):
            opts = {int(m.group(1)): [o.strip().strip('[]').strip() for o in m.group(2).split('|')]
                    for m in re.finditer(r'(?m)^\s*-\s*(\d+)\s+CHOIX\s*:\s*(.+)$', body)}
            text = re.sub(r'(?m)^\s*-\s*\d+\s+(?:COURT|NUM|CHOIX).*$', '', body).strip()

            def val(n):
                v = k['fields'].get(n, '?')
                if n in opts:
                    m = re.match(r'\s*([A-Za-z])\b', v)
                    if m and 0 <= ord(m.group(1).upper()) - 65 < len(opts[n]):
                        return opts[n][ord(m.group(1).upper()) - 65]
                return re.split(r'\s*\|\s*', re.sub(r'\(\s*[±+].*?\)', '', v))[0].strip()
            return re.sub(r'\{(\d+)\}', lambda m: f"[{val(int(m.group(1)))}]", text)
        if re.search(r'\[TROUS\]', head, re.I) and k.get('pairs'):
            opts = {m.group(1).upper(): m.group(2).strip() for m in re.finditer(r'(?m)^\s*([A-H])\s*[\).]\s+(.+)$', body)}
            text = re.sub(r'(?m)^\s*[A-H]\s*[\).]\s+.+$', '', body).strip()
            return re.sub(r'\{(\d+)\}', lambda m: f"[{opts.get(k['pairs'].get(int(m.group(1)), ''), '?')}]", text)
    except Exception:
        pass
    return ''


_FACT_RE = re.compile(r'(?m)^[^\d\n]*?(\d{1,3})\s*[:=]\s*ERREUR\b\s*[—\-–:]*\s*(.*?)\s*$', re.I)


def factual_flags(content: str, rubric: str, ask=None, only_nums=None) -> dict:
    """{numéro: raison} des questions dont le CONTENU est techniquement faux (définition, chiffre, formule ou affirmation fausse, confusion de deux notions).

    La relecture des clés ne le voit pas : la bonne réponse reste la seule possible alors que sa définition est fausse (02/12/2026 : « l'architecture Transformer est
    intrinsèquement récurrente », « LayerNorm … écart type du batch »). Un relecteur reçoit l'énoncé ET la bonne réponse ; il ne signale que les erreurs CERTAINES.
    Vide si tout va bien ou si la vérification n'a pas pu se faire (jamais d'exception)."""
    try:
        from routes.exams import _extract_correct_answers  # noqa: F401  (même contexte d'import que les autres contrôles)
        qs = {m.group(1): m.group(2) for m in _Q_RE.finditer(content or '')}
        rs = {m.group(1): m.group(2) for m in _Q_RE.finditer(rubric or '')}
        nums = [n for n in qs if (only_nums is None or n in {str(x) for x in only_nums})][:MAX_QUESTIONS]
        if not nums:
            return {}
        if ask is None:
            from services.ai_service import call_ai_simple as ask
        def _entry(n):
            e = f"Question {n} —{qs[n].rstrip()}\nBARÈME (bonne réponse) :{rs.get(n, '').rstrip()}"
            filled = _filled_text(f"Question {n} —{qs[n]}", rs.get(n, ''))
            return e + (f"\nTEXTE COMPLÉTÉ AVEC LA BONNE RÉPONSE : {filled}" if filled else '')
        body = '\n\n'.join(_entry(n) for n in nums)
        prompt = ("Tu es un expert reviseur de sujets d'examen universitaires. Pour CHAQUE question ci-dessous, l'énoncé ET la bonne réponse (barème) sont donnés.\n"
                  "Vérifie la justesse TECHNIQUE du contenu : une définition, un chiffre, une formule ou une affirmation placée dans la bonne réponse (ou dans un élément à "
                  "associer, classer ou ordonner) est-elle FAUSSE, ou confond-elle deux notions (ex. BatchNorm pour LayerNorm, Transformer « récurrent ») ?\n"
                  "Pour un texte à trous ou à champs, le TEXTE COMPLÉTÉ est fourni : s'il n'est pas une phrase grammaticale, cohérente et vraie (ex. un nombre à la place d'un nom, un sens absurde), réponds ERREUR.\n"
                  "Ne signale QUE les erreurs CERTAINES : en cas de doute raisonnable, réponds OK. Ne signale PAS les propositions volontairement fausses d'un Vrai/Faux, ni les "
                  "leurres d'une association (ils doivent seulement ne correspondre à aucune notion), ni les imprécisions de style.\n"
                  "Réponds en une ligne par question : « NUMÉRO: OK » ou « NUMÉRO: ERREUR — la phrase fausse et pourquoi, en 15 mots ». Rien d'autre.\n\n" + body)
        raw = ask(prompt) or ''
        return {m.group(1): (m.group(2) or 'contenu techniquement faux').strip() for m in _FACT_RE.finditer(raw) if m.group(1) in qs}
    except Exception as e:
        print(f"[answer_verify] contrôle factuel non fait : {e}")
        return {}


def verify_keys(content: str, rubric: str, ask=None, only_nums=None) -> list:
    """Phrases d'alerte pour l'enseignant (liste vide si tout concorde ou si la vérification n'a pas pu se faire)."""
    return [f"Question {n} : à relire — le barème indique « {_show(mk, k)} », une seconde vérification trouve « {_show(mk, a)} ». "
            "Vérifiez la bonne réponse avant d'enregistrer."
            for n, mk, k, a in disagreements(content, rubric, ask=ask, only_nums=only_nums)]
