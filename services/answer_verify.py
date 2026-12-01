"""Vérification de FOND des réponses du barème : une seconde lecture indépendante.

Les contrôles de forme (generation_check, subject_check) garantissent qu'une question a ses propositions et une clé lisible ; ils
ne disent pas si la clé est JUSTE. Examen 170 (12/11/2026) : « activer les {1} du {2} » avait pour clé 1-A, 2-C (« sauvegardes
manuelles ») alors que la bonne réponse est 2-B (« système d'exploitation »).

Ici, l'IA répond à chaque question fermée SANS voir le barème ; toute divergence avec la clé est signalée à l'enseignant
(« à relire »). Rien n'est modifié automatiquement : en cas de désaccord, c'est l'enseignant qui tranche. Jamais bloquant : si
la vérification échoue (IA indisponible, réponse illisible), aucune alerte n'est produite.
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
        from services.question_types import parse_number
        v = parse_number(raw)
        return v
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


def disagreements(content: str, rubric: str, ask=None, only_nums=None) -> list:
    """[(numéro, marqueur, clé du barème, réponse de la seconde lecture)] pour chaque question dont la seconde lecture diverge.
    Liste vide si tout concorde ou si la vérification n'a pas pu se faire (jamais d'exception)."""
    try:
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
        prompt = (
            "Tu es un enseignant universitaire rigoureux. Réponds à chaque question ci-dessous, sans commentaire.\n"
            "FORMAT STRICT : une ligne par question, dans l'ordre, sous la forme NUMÉRO: RÉPONSE — sans guillemets ni crochets.\n"
            "Exemples de lignes :\n"
            "12: B\n"
            "13: A, C\n"
            "14: Vrai\n"
            "15: 1-A, 2-C\n"
            "16: C, A, D, B\n"
            "17: 110\n"
            "18: SEP\n"
            "(question à choix : la lettre ; à choix multiples : les lettres ; Vrai/Faux : Vrai ou Faux ; texte à trous ou association : "
            "numéro du trou ou de l'élément, tiret, lettre de la proposition ; classement en catégories : numéro de l'élément dans l'ordre où ils "
            "sont listés (le premier est 1), tiret, lettre de la catégorie (A = la première) ; remise en ordre : les lettres des éléments du premier "
            "au dernier, séparées par des virgules ; réponse numérique : le nombre seul ; réponse courte : le mot ou le nombre attendu.)\n"
            "Si tu n'es pas certain d'une réponse, écris par exemple « 16: ? ». N'écris rien d'autre.\n\n"
            + '\n\n'.join(txt for _, _, txt in todo))
        raw = ask(prompt) or ''
        given = {m.group(1): m.group(2) for m in _ANS_RE.finditer(raw)}
        out = []
        for n, mk, _ in todo:
            a = _norm_answer(mk, given.get(n))
            k = _norm_key(mk, keys.get(n))
            if a is None or k is None or _same(mk, a, k):
                continue
            out.append((n, mk, k, a))
        return out
    except Exception as e:
        print(f"[answer_verify] vérification non faite : {e}")
        return []


def verify_keys(content: str, rubric: str, ask=None, only_nums=None) -> list:
    """Phrases d'alerte pour l'enseignant (liste vide si tout concorde ou si la vérification n'a pas pu se faire)."""
    return [f"Question {n} : à relire — le barème indique « {_show(mk, k)} », une seconde vérification trouve « {_show(mk, a)} ». "
            "Vérifiez la bonne réponse avant d'enregistrer."
            for n, mk, k, a in disagreements(content, rubric, ask=ask, only_nums=only_nums)]
