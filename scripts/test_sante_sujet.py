#!/usr/bin/env python
"""Santé des examens : un examen prévu dans les 72 h dont le SUJET comporte des erreurs est signalé aux administrateurs et à l'enseignant.

Examen 256 (UFC, samedi 05/12/2026) : sujet sans aucune clé lisible depuis le 19/11, vu seulement par un aperçu ouvert par hasard.

    cd cei-api-v2 && .venv-base/bin/python scripts/test_sante_sujet.py     (données temporaires, supprimées)"""
import os, sys, uuid
from datetime import datetime, timedelta
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app as A  # noqa: F401
from services import exam_health as H
from models import get_session, User, UserRole, Subject, OnlineExam, ExamStatus, EC

RESULTS = []
def check(nom, ok, detail=''):
    RESULTS.append((nom, bool(ok))); print(('  ✔ ' if ok else '  ✘ ') + nom + (f'  — {detail}' if detail and not ok else ''))

s = get_session(); tag = uuid.uuid4().hex[:6]; made = {'ex': [], 'sub': [], 'user': None}
try:
    adm = User(email=f'ss.{tag}@test.invalid', full_name='SS Adm', role=UserRole.ADMIN, is_active=True, email_verified=True, has_email=True, password_hash='x')
    s.add(adm); s.commit(); made['user'] = adm.id
    ec = s.query(EC).filter(EC.ue_id.isnot(None)).first()
    Q = ''.join(f"Question {i} — Séries ............. (2 pts) [QCM_MULTI]\nÉnoncé {i}.\nA) a\nB) b\nC) c\nD) d\nE) e\n\n" for i in (1, 2))
    GOOD_R = "Question 1 — T (2 pts)\n  • Bonnes réponses : D), E)\n\nQuestion 2 — T (2 pts)\n  • Bonnes réponses : A), C)\n"
    BAD_R = "Question 1 — T (2 pts)\n  • Réponse : voir le cours\n\nQuestion 2 — T (2 pts)\n  • Réponse : voir le cours\n"
    def exam(title, content, rubric, hours):
        sub = Subject(title=title, content=content, rubric=rubric, creator_id=adm.id, ec_id=ec.id); s.add(sub); s.commit(); made['sub'].append(sub.id)
        now = datetime.utcnow()
        e = OnlineExam(subject_id=sub.id, title=title, duration_minutes=60, start_time=now + timedelta(hours=hours), end_time=now + timedelta(hours=hours + 2),
                       status=ExamStatus.SCHEDULED, created_by_id=adm.id); s.add(e); s.commit(); made['ex'].append(e.id); return e
    bad, good, far, empty = exam(f'ZZ mauvais {tag}', Q, BAD_R, 48), exam(f'ZZ bon {tag}', Q, GOOD_R, 48), exam(f'ZZ lointain {tag}', Q, BAD_R, 24 * 6), exam(f'ZZ vide {tag}', '', '', 30)
    keys = {a['key']: a for a in H.collect_anomalies(s)}
    check("sujet sans bonne réponse lisible, examen dans 48 h : signalé", f'subject:{bad.id}' in keys, list(keys)[:6])
    a = keys.get(f'subject:{bad.id}', {})
    check("… à l'enseignant créateur, avec la raison et le chemin pour corriger", a.get('creator_id') == adm.id and 'Modifier le sujet' in a.get('message', '') and 'bonne réponse' in a.get('message', '').lower(), a.get('message'))
    check("sujet correct : aucune alerte", f'subject:{good.id}' not in keys)
    check("examen dans 6 jours : pas encore d'alerte (délai 72 h)", f'subject:{far.id}' not in keys)
    check("sujet vide : signalé", f'subject:{empty.id}' in keys)
finally:
    s.rollback()
    for eid in made['ex']: s.query(OnlineExam).filter_by(id=eid).delete()
    for sid in made['sub']: s.query(Subject).filter_by(id=sid).delete()
    s.commit()
    if made['user']:
        from models import StaffAuditLog as _SAL
        s.query(User).filter_by(id=made['user']).delete(); s.query(_SAL).filter(_SAL.user_email.like('%@test.invalid')).delete(synchronize_session=False); s.commit()
bad_ = [n for n, ok in RESULTS if not ok]
print(f"\n{len(RESULTS)-len(bad_)}/{len(RESULTS)} vérifications réussies")
sys.exit(1 if bad_ else 0)
