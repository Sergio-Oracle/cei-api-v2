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
            d = qstats.setdefault(str(q['num']), {'type': q.get('type'), 'max': mx, 'n': 0, 'got': 0.0, 'tot': 0.0, 'full': 0, 'blank': 0})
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
