"""Barème d'un long sujet : généré par LOTS de questions, en parallèle, au lieu d'un seul appel IA séquentiel.

Constat du 11/12/2026 : le barème était rédigé en un seul appel ; le temps est proportionnel à sa longueur (≈ 80 jetons/s, soit ~40 s pour
10 questions et plusieurs minutes pour un long sujet). Les lots sont indépendants (chaque question a son propre barème) : le résultat est le
même, rédigé plus vite. Le total exact est ensuite imposé comme avant (services/points_total.enforce_total).

Prudence : seulement pour un long sujet SANS corrigé officiel ; au moindre doute (découpage douteux, un lot en échec) on renvoie None et
l'appelant fait l'ancien appel unique — jamais de barème incomplet."""
from __future__ import annotations
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

_Q_START = re.compile(r'^(Question\s+\d+|Q\.\s*\d+|Q\d+\b|Exercice\s+\d+|Problème\s+\d+)', re.I)
_PARTIE = re.compile(r'^Partie\s+[IVXivx]+', re.I)
_HEAD_RE = re.compile(r'^\s*=+\s*BAR[ÈE]ME[^=\n]*=+\s*$', re.I | re.M)
_TOTAL_RE = re.compile(r'^\s*(?:\*\*)?\s*Total\s*(?:g[ée]n[ée]ral)?\s*[:：].*$', re.I | re.M)

MIN_QUESTIONS = 11      # en dessous : un seul appel (≈ 40 s), comme avant
BATCH_SIZE = 8          # questions par lot


def split_batches(content: str, batch_size: int = BATCH_SIZE):
    """[(texte du lot, nombre de questions)] ou None si le document n'est pas découpable sûrement.
    Chaque lot reprend le préambule (consignes) du document ; une « Partie » ouvre le lot suivant."""
    lines = (content or '').split('\n')
    starts = [i for i, l in enumerate(lines) if _Q_START.match(l.strip()) or _PARTIE.match(l.strip())]
    if not starts:
        return None
    pre = '\n'.join(lines[:starts[0]]).strip()
    blocks = []
    for k, s in enumerate(starts):
        e = starts[k + 1] if k + 1 < len(starts) else len(lines)
        txt = '\n'.join(lines[s:e]).strip()
        blocks.append((txt, 0 if _PARTIE.match(lines[s].strip()) else 1))
    nq = sum(b[1] for b in blocks)
    if nq < MIN_QUESTIONS:
        return None
    batches, cur, cnt = [], [], 0
    for txt, q in blocks:
        if cnt >= batch_size and cur:
            batches.append(('\n\n'.join(cur), cnt)); cur, cnt = [], 0
        cur.append(txt); cnt += q
    if cur:
        if cnt == 0 and batches:                  # un lot final sans question (Partie seule) : rattaché au précédent
            batches[-1] = (batches[-1][0] + '\n\n' + '\n\n'.join(cur), batches[-1][1])
        else:
            batches.append(('\n\n'.join(cur), cnt))
    if len(batches) < 2:
        return None
    if pre:
        pre = pre[:2500]
        batches = [(pre + '\n\n' + t, n) for t, n in batches]
    return batches


def _clean(part: str) -> str:
    part = _HEAD_RE.sub('', part or '')
    part = _TOTAL_RE.sub('', part)
    return part.strip()


def _one(call_ai, system_prompt, text, tries=3):
    last = None
    for k in range(tries):
        try:
            out = call_ai(system_prompt, text, temperature=0.1)
            if out and out.strip():
                return out
            last = Exception('réponse vide')
        except Exception as e:                    # « Service IA surchargé » = tous les créneaux de ce processus sont pris : on patiente
            last = e
            time.sleep(2.5 * (k + 1) if 'surcharg' in str(e).lower() else 1.0)
    raise last or Exception('échec')


def generate(call_ai, build_prompt, annotated: str, total_points, question_types: str, workers: int = 2, on_progress=None):
    """Retourne le barème fusionné (même format que l'appel unique) ou None → l'appelant retombe sur l'appel unique."""
    batches = split_batches(annotated)
    if not batches:
        return None
    nq_all = sum(n for _, n in batches) or 1
    n = len(batches)
    done = 0

    def work(item):
        i, (text, nq) = item
        share = round(float(total_points) * nq / nq_all, 1)
        sysp, _ = build_prompt(question_types, share, text, False)
        sysp += ("\n\nIMPORTANT — ce texte n'est QU'UNE PARTIE du sujet (lot "
                 f"{i + 1} sur {n}) : rédige le barème de ces seules questions, avec LEURS numéros exacts du document, "
                 f"sans en-tête général ni total général. Les points de ce lot totalisent environ {share:g}.")
        return i, _one(call_ai, sysp, text)

    try:
        if on_progress:
            on_progress(0, n)
        results = {}
        with ThreadPoolExecutor(max_workers=max(1, min(workers, n))) as ex:
            futs = [ex.submit(work, it) for it in enumerate(batches)]
            for fu in as_completed(futs):
                i, out = fu.result()                  # un lot en échec lève ici → repli sur l'appel unique
                results[i] = out
                done += 1
                if on_progress:
                    on_progress(done, n)
        parts = [_clean(results[i]) for i in range(n)]
        if any(not p for p in parts):
            return None
        return '=== BARÈME DE NOTATION ===\n' + '\n\n'.join(parts) + f"\n\nTotal : {total_points:g} points"
    except Exception as e:
        print(f"[rubric_batches] repli sur l'appel unique : {e}")
        return None
