"""Avancement RÉEL de la création d'un sujet (upload) : extraction → analyse → barème (lot n sur N) → fin.

L'upload est une seule requête HTTP longue ; l'écran de l'enseignant interroge cette route toutes les 2 s pour afficher où en est le
travail, au lieu d'étapes décoratives minutées. Stocké dans Redis (partagé entre les processus de l'API), 15 min, jamais bloquant :
si Redis est indisponible, l'upload se déroule normalement et l'écran retombe sur son affichage minuté."""
from __future__ import annotations
import re

_ID_RE = re.compile(r'^[A-Za-z0-9_-]{8,64}$')
_TTL = 900


def valid_id(pid) -> bool:
    return isinstance(pid, str) and bool(_ID_RE.match(pid))


def _key(user_id: int, pid: str) -> str:
    return f"cei:subj_upload:{int(user_id)}:{pid}"


def set_progress(user_id, pid, stage: str, done: int = 0, total: int = 0) -> None:
    """stage : 'extract' | 'analyse' | 'rubric' | 'finalize'. Jamais d'exception."""
    try:
        if not (pid and valid_id(pid) and user_id):
            return
        from cache import cache_set
        cache_set(_key(user_id, pid), {'stage': stage, 'done': int(done), 'total': int(total)}, _TTL)
    except Exception:
        pass


def get_progress(user_id, pid):
    try:
        if not (valid_id(pid) and user_id):
            return None
        from cache import cache_get
        return cache_get(_key(user_id, pid))
    except Exception:
        return None
