"""Correction automatique d'un sujet DÉJÀ enregistré (bouton « Corriger automatiquement » du contrôle du sujet).

Ce que le contrôle signale, ce module le répare sans rien inventer :
  - numérotation (doubles, reprises de 1, cas pratique sans numéro, titres « 1.Consignes ») : la remise en forme d'import (subject_normalizer) ;
  - points : le barème reprend les points écrits dans le document (services/points_total.align_rubric_to_document_points) ;
  - un QCM « à une réponse » dont le barème donne plusieurs bonnes réponses devient un QCM à réponses multiples ([QCM] → [QCM_MULTI]).
Retourne (contenu, barème, [changements lisibles]) ; rien n'est écrit ici.
"""
import re

_QCM_ONLY_RE = re.compile(r'\[QCM\]', re.I)


def autofix(content: str, rubric: str) -> tuple:
    from services.subject_normalizer import normalize, _question_numbers
    from services.points_total import align_rubric_to_document_points
    from routes.exams import _extract_correct_answers
    changes = []
    new_content, notes = normalize(content or '')
    changes += notes
    new_rubric = rubric or ''
    if new_rubric.strip():
        new_rubric, pts = align_rubric_to_document_points(new_content, new_rubric)
        if pts:
            changes.append(f"barème aligné sur les points du document pour {len(pts)} question(s) : " +
                           ', '.join(f"Q{n} ({a:g} → {b:g})" if a is not None else f"Q{n} ({b:g})" for n, (a, b) in sorted(pts.items(), key=lambda kv: int(kv[0]))))
        keys = _extract_correct_answers(new_rubric)
        lines = new_content.split('\n')
        fixed = []
        for idx, num in _question_numbers(lines):
            k = keys.get(str(num))
            if k and k.get('type') == 'qcm' and len(k.get('letters') or []) >= 2 and _QCM_ONLY_RE.search(lines[idx]) and not re.search(r'\[QCM_MULTI\]', lines[idx], re.I):
                lines[idx] = _QCM_ONLY_RE.sub('[QCM_MULTI]', lines[idx], count=1)
                fixed.append(str(num))
        if fixed:
            new_content = '\n'.join(lines)
            changes.append(f"question(s) {', '.join(fixed)} : le barème donne plusieurs bonnes réponses, elles sont passées en QCM à réponses multiples")
    return new_content, new_rubric, changes
