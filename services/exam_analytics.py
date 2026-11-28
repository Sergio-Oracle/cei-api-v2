"""Calculs de l'analyse statistique d'un examen (fonctions pures, testées dans scripts/test_exam_analytics.py)."""
import json


def question_stats(raw_question_scores):
    """Analyse question par question à partir des notes enregistrées à la correction (colonne question_scores de chaque copie rendue).
    raw_question_scores : liste de chaînes JSON (une par copie). Retourne une liste triée par numéro de question."""
    qstats = {}
    for raw in raw_question_scores:
        if not raw:
            continue
        try:
            items = json.loads(raw)
        except Exception:
            continue
        if not isinstance(items, list):
            continue
        for q in items:
            if not isinstance(q, dict) or q.get('num') is None:
                continue
            try:
                mx = float(q.get('max') or 0)
                sc = float(q.get('score') or 0)
            except (TypeError, ValueError):
                continue
            if mx <= 0:
                continue
            num = str(q['num'])
            if num.isdigit() and num.startswith('0'):
                continue        # numéros « 0 », « 02 », « 037 » : restes d'anciennes corrections, pas de vraies questions
            d = qstats.setdefault(num, {'type': q.get('type'), 'max': mx, 'n': 0, 'got': 0.0, 'tot': 0.0, 'full': 0, 'blank': 0})
            d['n'] += 1; d['got'] += sc; d['tot'] += mx
            if sc >= mx - 1e-9:
                d['full'] += 1
            if str(q.get('given') if q.get('given') is not None else '').strip() in ('', '—', '-'):
                d['blank'] += 1
    out = [{
        'num': num, 'type': d['type'], 'max': round(d['max'], 2), 'answered': d['n'],
        'avg_pct':   round(d['got'] / d['tot'] * 100, 1) if d['tot'] else None,
        'full_pct':  round(d['full'] / d['n'] * 100, 1),
        'blank_pct': round(d['blank'] / d['n'] * 100, 1),
    } for num, d in qstats.items()]
    out.sort(key=lambda x: (0, int(x['num']), '') if x['num'].isdigit() else (1, 0, x['num']))
    return out


def quartile(sorted_scores, p):
    """Quantile p (0..1) par interpolation linéaire d'une liste déjà triée ; None si vide."""
    if not sorted_scores:
        return None
    k = (len(sorted_scores) - 1) * p
    f = int(k); c = min(f + 1, len(sorted_scores) - 1)
    return round(sorted_scores[f] + (sorted_scores[c] - sorted_scores[f]) * (k - f), 2)


def histogram_2pts(scores):
    """Dix tranches de 2 points (0–2 … 18–20) ; 20/20 compte dans la dernière."""
    h = [0] * 10
    for s in scores:
        h[max(0, min(int(s // 2), 9))] += 1
    return h


def duration_minutes(started_at, seen_at, submitted_at):
    """Temps passé sur la copie, en minutes (None si on ne peut pas le savoir).
    Depuis l'horloge à l'affichage, le temps compte à partir de l'affichage de la copie (exam_seen_at). Les examens antérieurs ont une date
    d'affichage reconstituée proche de la remise : si l'affichage précède la remise de moins d'une minute alors que le démarrage la précède
    de 5 minutes ou plus, c'est le démarrage qui fait foi."""
    if not submitted_at:
        return None
    d_seen = (submitted_at - seen_at).total_seconds() / 60 if seen_at and submitted_at >= seen_at else None
    d_start = (submitted_at - started_at).total_seconds() / 60 if started_at and submitted_at >= started_at else None
    if d_seen is not None and not (d_seen < 1 and d_start is not None and d_start >= 5):
        return round(d_seen)
    return round(d_start) if d_start is not None else None


# Le score de risque a été recalibré le 18/11/2026 (14:30 UTC, voir services/risk_score.py). Les copies commencées avant cette date portent l'ANCIEN score
# (cumul sans plafond : 89 % des étudiants de l'examen 192 à 81 ou plus) : il ne distingue plus personne, on ne l'affiche pas comme une mesure.
RISK_RECALIBRATED_AT = __import__('datetime').datetime(2026, 11, 18, 14, 30)


def question_analysis(raw_question_scores, max_ambiguous_share=0.10):
    """Analyse par question, SEULEMENT quand le numéro de question identifie une question.
    Une copie où le même numéro apparaît plusieurs fois (parties A/B/C qui repartent de 1, sujets tirés au hasard…) ne permet pas de dire de quelle
    question il s'agit : elle est écartée ; si plus de 10 % des copies sont dans ce cas, l'analyse par question n'est pas fiable et n'est pas fournie.
    Retourne {'questions': [...], 'available': bool, 'copies_used': int, 'copies_ambiguous': int}."""
    clean, ambiguous = [], 0
    for raw in raw_question_scores:
        if not raw:
            continue
        try:
            items = json.loads(raw)
        except Exception:
            continue
        if not isinstance(items, list):
            continue
        nums = [str(q.get('num')) for q in items if isinstance(q, dict) and q.get('num') is not None]
        if len(nums) != len(set(nums)):
            ambiguous += 1
        else:
            clean.append(raw)
    total = len(clean) + ambiguous
    if not total:
        return {'questions': [], 'available': False, 'copies_used': 0, 'copies_ambiguous': 0}
    if ambiguous / total > max_ambiguous_share:
        return {'questions': [], 'available': False, 'copies_used': len(clean), 'copies_ambiguous': ambiguous}
    return {'questions': question_stats(clean), 'available': True, 'copies_used': len(clean), 'copies_ambiguous': ambiguous}


def participation_one(enrolled_ids, seen_ids):
    """Participation d'UN examen : parmi les INSCRITS à l'UE, combien ont eu leur copie affichée. Un étudiant qui a composé sans être inscrit
    (examen passé avant la garde d'inscription du 03/11/2026) est compté à part : il n'est ni dans les présents ni dans le taux."""
    enrolled, seen = set(enrolled_ids), set(seen_ids)
    present = seen & enrolled
    return {'enrolled': len(enrolled), 'present': len(present), 'not_enrolled': len(seen - enrolled), 'outside_ids': seen - enrolled, 'absent': len(enrolled) - len(present),
            'rate': round(len(present) / len(enrolled) * 100, 1) if enrolled else None}


def participation_multi(pairs):
    """Participation sur PLUSIEURS examens, en étudiants DISTINCTS (jamais en copies : un étudiant qui passe 2 examens fait 2 copies mais reste 1 étudiant).
    pairs : liste de (ensemble des inscrits de l'UE de l'examen, ensemble des étudiants dont la copie a été affichée)."""
    all_enrolled, present, outside, seen_all = set(), set(), set(), set()
    for enrolled, seen in pairs:
        enrolled, seen = set(enrolled), set(seen)
        all_enrolled |= enrolled; present |= seen & enrolled; outside |= seen - enrolled; seen_all |= seen
    return {'enrolled': len(all_enrolled), 'present': len(present), 'not_enrolled': len(outside), 'outside_ids': outside, 'students': len(seen_all),
            'rate': round(len(present) / len(all_enrolled) * 100, 1) if all_enrolled else None}


def main_formation(enrollments):
    """Filière d'un étudiant d'après ses inscriptions UE [(code de filière, nombre d'inscriptions), …] : celle où il en a le plus (à égalité, ordre alphabétique) ;
    sans inscription : « Sans inscription »."""
    if not enrollments:
        return 'Sans inscription'
    return sorted(enrollments, key=lambda x: (-x[1], x[0]))[0][0]


def count_labels(labels):
    """[{'formation': étiquette, 'count': n}, …] trié par effectif décroissant puis par nom."""
    out = {}
    for lab in labels:
        out[lab] = out.get(lab, 0) + 1
    return [{'formation': k, 'count': v} for k, v in sorted(out.items(), key=lambda kv: (-kv[1], kv[0]))]


def outside_by_formation(formations_of):
    """Répartition des étudiants hors de l'UE de l'examen selon LEUR filière (chacun compté une seule fois). formations_of : {étudiant: [(filière, nb d'inscriptions)]}."""
    return count_labels([main_formation(lst) for lst in formations_of.values()])


def origin_one(exam_formation, present_count, outside_labels):
    """« D'où viennent les étudiants qui ont composé » pour UN examen : la filière de l'examen (inscrits présents) puis les filières des autres ; le total égale
    toujours le nombre d'étudiants ayant composé."""
    rows = [{'formation': exam_formation or 'Filière de l\'examen', 'count': present_count}] if present_count else []
    return rows + count_labels(outside_labels)


def origin_multi(inside_by_exam, outside_labels_by_student):
    """Même répartition sur plusieurs examens, en étudiants DISTINCTS (chacun une seule fois).
    inside_by_exam : liste ordonnée de (filière de l'examen, ensemble des étudiants inscrits à son UE qui ont composé) ;
    outside_labels_by_student : {étudiant hors UE : sa filière}. Un étudiant déjà rangé dans la filière d'un examen où il est inscrit n'est pas recompté."""
    assigned = {}
    for formation, ids in inside_by_exam:
        for sid in ids:
            assigned.setdefault(sid, formation or 'Filière de l\'examen')
    for sid, lab in outside_labels_by_student.items():
        assigned.setdefault(sid, lab)
    return count_labels(assigned.values()), len(assigned)
