"""Types de questions demandés et répartition des points pour la génération d'un sujet complet.

Incident du 01/12/2026 (sujet à 7 types cochés, noté sur 20) : le sujet généré annonçait « 22 points » et contenait une 8e partie
(« Texte à trous ») que l'enseignant n'avait pas choisie.
  • « Champs à compléter (cloze) » était lu AUSSI comme « Texte à trous » (mot-clé commun) : une partie en trop, aucune part de points
    prévue par l'enseignant → le serveur lui en ajoutait une et recalculait le total comme la SOMME de ses parts (22) ;
  • « QCM (plusieurs réponses) » n'était pas reconnu comme à choix multiples : il générait des QCM à une seule réponse.

Ici : un type est reconnu par son libellé EXACT (jamais par un mot partagé avec un autre) et la note demandée par l'enseignant est la seule
référence : la somme des parts par type vaut TOUJOURS cette note.
"""
import re

TYPE_KEYS = ('qcm', 'qcm_multi', 'vf', 'appariement', 'association', 'tri', 'ordre', 'trous', 'court', 'numerique', 'cloze', 'calculee',
             'code', 'open', 'subopen')


def detect_flags(exam_type: str) -> dict:
    """{clé de type: bool} lu dans le texte des types choisis (libellés de la page de génération, ou texte libre de l'IA)."""
    t = (exam_type or '').lower()
    f = {}
    f['qcm_multi'] = any(k in t for k in ['réponses multiples', 'qcm multi', 'choix multiples multiples', 'plusieurs réponses', 'plusieurs bonnes'])
    f['qcm'] = any(k in t for k in ['qcm', 'choix multiple', 'mcq']) and not f['qcm_multi']
    f['vf'] = any(k in t for k in ['vrai', 'faux', 'vrai/faux', 'v/f'])
    f['appariement'] = any(k in t for k in ['appariement', 'matching'])
    f['association'] = 'associat' in t
    f['tri'] = bool(re.search(r'\btri\b|classement|catégori', t))
    f['ordre'] = bool(re.search(r'\bordre\b|remise en ordre|ordonn', t))
    f['trous'] = bool(re.search(r'\btrous\b|gapselect', t))                          # PAS « à compléter » ni « cloze » : c'est le type « Champs à compléter »
    f['court'] = bool(re.search(r'r[ée]ponses? courtes?|shortanswer', t))
    f['numerique'] = bool(re.search(r'num[ée]rique|numerical', t))
    f['cloze'] = bool(re.search(r'cloze|champs [àa] compl|multianswer', t))
    f['calculee'] = bool(re.search(r'calcul [àa] variables|calcul[ée]e?s? |calculated', t))
    f['code'] = any(k in t for k in ['code', 'programmation', 'algorithme'])
    f['subopen'] = any(k in t for k in ['sous-question', 'sous question', 'question dépendante', 'liée', 'liees'])
    # « ouvert » / « open » : libellé sans ambiguïté ; les mots vagues (exercice, problème…) ne comptent pas quand des sous-questions sont demandées.
    unambiguous = any(k in t for k in ['ouvert', 'open'])
    rest = re.sub(r'r[ée]ponses? courtes?|classement|catégori|remise en ordre|calcul [àa] variables|champs [àa] compl[ée]ter', '', t)
    ambiguous = any(k in rest for k in ['développ', 'court', 'dissertation', 'synthèse', 'problème', 'cas', 'exercice', 'commentaire', 'calcul'])
    f['open'] = unambiguous or (ambiguous and not f['subopen'])
    return f


def split_points(selected, raw_by_type, total):
    """Points par type (clé → nombre) dont la somme vaut EXACTEMENT `total` (la note demandée).

    Les parts choisies par l'enseignant sont gardées quand elles totalisent déjà `total` ; sinon (type sans part, parts qui ne font pas le
    total) elles servent de PROPORTIONS : répartition au plus fort reste, en nombres entiers, au moins 1 point par type quand le total le permet.
    Total inférieur au nombre de types : parts égales à 2 décimales (la dernière absorbe l'arrondi)."""
    selected = list(selected)
    n = len(selected)
    if n == 0:
        return {}
    total = float(total)
    raw = {}
    for k in selected:
        v = (raw_by_type or {}).get(k)
        if v is None and k == 'qcm_multi':
            v = (raw_by_type or {}).get('qcm')          # la page envoie la même clé « qcm » pour un QCM à une ou à plusieurs réponses
        try:
            v = float(v)
        except (TypeError, ValueError):
            v = 0.0
        raw[k] = v if v > 0 else 0.0
    if total == int(total) and all(raw[k] == int(raw[k]) and raw[k] > 0 for k in selected) and round(sum(raw.values()), 6) == total:
        return {k: int(raw[k]) for k in selected}                                    # déjà exact : rien n'est touché
    if total < n:
        each = round(total / n, 2)
        out = {k: each for k in selected}
        out[selected[-1]] = round(total - each * (n - 1), 2)
        return out
    given = [raw[k] for k in selected if raw[k] > 0]
    default_w = (sum(given) / len(given)) if given else 1.0
    weights = {k: (raw[k] if raw[k] > 0 else default_w) for k in selected}
    whole = int(total)
    base = {k: 1 for k in selected}                                                  # au moins 1 point par type
    left = whole - n
    wsum = sum(weights.values())
    quota = {k: left * weights[k] / wsum for k in selected}
    out = {k: base[k] + int(quota[k]) for k in selected}
    rest = whole - sum(out.values())
    for k in sorted(selected, key=lambda k: (-(quota[k] - int(quota[k])), selected.index(k)))[:rest]:
        out[k] += 1
    if total != whole:                                                               # total non entier (ex. 12,5) : le reste va au dernier type
        out[selected[-1]] = round(out[selected[-1]] + (total - whole), 2)
    return out
