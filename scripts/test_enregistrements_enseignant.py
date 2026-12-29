#!/usr/bin/env python
"""Enregistrements vidéo d'un examen : droits par rôle (administrateur, responsable d'examen, enseignant créateur / affecté / tuteur /
étranger à l'examen, étudiant) + trace de consultation. S3 simulé, base réelle (données temporaires supprimées en fin de test).

    cd cei-api-v2 && .venv-base/bin/python scripts/test_enregistrements_enseignant.py"""
import os, sys, uuid
from datetime import datetime, timedelta
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app as A
import proctoring_routes as PR
from models import get_session, User, UserRole, Subject, OnlineExam, ExamStatus, ExamAttempt, AttemptStatus, ECAssignment, StaffAuditLog, EC
from auth_paseto import create_access_token
from cache import cache_delete
from sqlalchemy import text

RESULTS = []
def check(nom, ok, detail=''):
    RESULTS.append((nom, bool(ok)))
    print(('  ✔ ' if ok else '  ✘ ') + nom + (f'  — {detail!r}' if not ok else ''))

class FakeS3:
    def __init__(self, keys): self.keys = keys
    def _objs(self, prefix=''): return [{'Key': k, 'Size': 5_000_000, 'LastModified': datetime(2026, 12, 29, 10, 0)} for k in self.keys if k.startswith(prefix)]
    def list_objects_v2(self, Bucket, Prefix='', **kw): return {'Contents': self._objs(Prefix)}
    def get_paginator(self, name):
        outer = self
        class P:
            def paginate(self, Bucket, Prefix='', **kw): yield {'Contents': outer._objs(Prefix)}
        return P()
    def generate_presigned_url(self, op, Params, ExpiresIn): return 'https://stockage.invalide/' + Params['Key'] + '?sig=x'

tag = uuid.uuid4().hex[:6]
s = get_session(); made = {'users': [], 'sub': None, 'exam': None, 'assign': []}
c = A.app.test_client()
def H(u): return {'Authorization': 'Bearer ' + create_access_token(u.id, u.role.value, u.email)}
def mk(role, nom):
    u = User(email=f'rec.{tag}.{nom}@test.invalid', full_name=f'Rec {nom}', role=role, is_active=True, email_verified=True, has_email=True, password_hash='x')
    s.add(u); s.commit(); made['users'].append(u.id); return u
try:
    ec = s.query(EC).order_by(EC.id).first()
    if not ec: sys.exit('ARRÊT : aucun EC en base pour le test')
    adm, resp = mk(UserRole.ADMIN, 'adm'), mk(UserRole.RESPONSABLE_EXAMEN, 'resp')
    owner, resp_ec, tutor, other = mk(UserRole.PROFESSOR, 'owner'), mk(UserRole.PROFESSOR, 'respec'), mk(UserRole.PROFESSOR, 'tutor'), mk(UserRole.PROFESSOR, 'other')
    stu = mk(UserRole.STUDENT, 'etu')
    for p, kind in ((resp_ec, None), (tutor, 'tuteur')):
        a = ECAssignment(ec_id=ec.id, professor_id=p.id, kind=kind); s.add(a); s.commit(); made['assign'].append(a.id)
    sub = Subject(title='rec', content='Question 1 (5 pts)', rubric='Q1', creator_id=adm.id, ec_id=ec.id); s.add(sub); s.commit(); made['sub'] = sub.id
    now = datetime.utcnow()
    ex = OnlineExam(subject_id=sub.id, title='Examen enregistré', duration_minutes=60, start_time=now - timedelta(hours=2), end_time=now - timedelta(hours=1),
                    status=ExamStatus.CLOSED, created_by_id=owner.id); s.add(ex); s.commit(); made['exam'] = ex.id
    at = ExamAttempt(exam_id=ex.id, student_id=stu.id, status=AttemptStatus.SUBMITTED, answers='{}'); s.add(at); s.commit()
    keys = [f'recordings/exam-{ex.id}/student-{stu.id}-attempt-{at.id}.mp4',
            f'recordings/exam-{ex.id}/grille-salle/grille-cam-p1sur1-20261229.mp4',
            f'recordings/exam-{ex.id + 7}/student-1-attempt-1.mp4']          # autre examen : ne doit jamais apparaître
    fake = FakeS3(keys)
    PR._get_s3_client = lambda: fake; PR._get_s3_public_client = lambda: fake
    url = f'/api/online_exams/{ex.id}/video_recordings'

    print('== Droits ==')
    for u, nom in ((adm, 'administrateur'), (resp, "responsable d'examen"), (owner, 'enseignant créateur'), (resp_ec, "enseignant responsable de l'EC"), (tutor, "tuteur de l'EC")):
        r = c.get(url, headers=H(u)); j = r.get_json() or {}
        names = [v['filename'] for v in j.get('videos', [])]
        check(f"{nom} : voit les vidéos de l'examen", r.status_code == 200 and len(names) == 2, (r.status_code, names))
    r = c.get(url, headers=H(owner)); j = r.get_json()
    check("aucune vidéo d'un autre examen", all(f'exam-{ex.id}/' in v['key'] for v in j['videos']))
    check('étudiant identifié sur la vidéo individuelle', any(v['rec_type'] == 'individuel' and v['student_name'] == 'Rec etu' for v in j['videos']), j['videos'])
    check('liens de lecture fournis', all(v['url'] for v in j['videos']))
    r = c.get(url, headers=H(other)); check("enseignant étranger à l'examen : refusé (403)", r.status_code == 403, r.status_code)
    r = c.get(url, headers=H(stu)); check('étudiant : refusé (403)', r.status_code == 403, r.status_code)
    r = c.get(url); check('sans connexion : refusé', r.status_code in (401, 403), r.status_code)
    r = c.get(f'/api/online_exams/{ex.id + 1000000}/video_recordings', headers=H(owner)); check('examen inexistant : 404', r.status_code == 404, r.status_code)

    print('\n== Traçabilité ==')
    for u in (owner, resp_ec, tutor): cache_delete(f'audit:rec_view:{u.id}:{ex.id}')
    cnt = lambda u: s.query(StaffAuditLog).filter_by(user_id=u.id, target_id=ex.id).count()
    s.expire_all(); b_owner, b_tutor = cnt(owner), cnt(tutor)
    c.get(url, headers=H(owner)); c.get(url, headers=H(owner)); c.get(url, headers=H(tutor)); s.expire_all()
    n_owner, n_tutor = cnt(owner) - b_owner, cnt(tutor) - b_tutor
    check("consultation par l'enseignant journalisée (1 seule ligne par minute)", n_owner == 1, n_owner)
    check('consultation par le tuteur journalisée', n_tutor == 1, n_tutor)
    row = s.query(StaffAuditLog).filter_by(user_id=owner.id, target_id=ex.id).first()
    check('ligne lisible (libellé + examen)', row and row.label == 'Consultation des enregistrements vidéo' and row.target_label == 'Examen enregistré', row and (row.label, row.target_label))
    c.get(url, headers=H(other)); s.expire_all()
    check("un refus n'est pas pris pour une consultation", s.query(StaffAuditLog).filter_by(user_id=other.id, label='Consultation des enregistrements vidéo').count() == 0)
    c.get(url, headers=H(adm)); s.expire_all()
    check('administrateur : tracé par le journal automatique', s.query(StaffAuditLog).filter(StaffAuditLog.user_id == adm.id, StaffAuditLog.path.like('%video_recordings%')).count() >= 1)
finally:
    s.rollback()
    try:
        if made['users']: s.execute(text('delete from staff_audit_log where user_id = any(:u)'), {'u': made['users']})
        if made['exam']:
            s.execute(text('delete from exam_attempts where exam_id=:e'), {'e': made['exam']}); s.execute(text('delete from online_exams where id=:e'), {'e': made['exam']})
        if made['assign']: s.execute(text('delete from ec_assignments where id = any(:a)'), {'a': made['assign']})
        if made['sub']: s.execute(text('delete from subjects where id=:s'), {'s': made['sub']})
        if made['users']: s.execute(text('delete from users where id = any(:u)'), {'u': made['users']})
        s.commit()
    except Exception as e:
        s.rollback(); print('NETTOYAGE INCOMPLET :', e)
    for u in made['users']:
        cache_delete(f'audit:rec_view:{u}:{made["exam"]}')
ok = sum(1 for _, v in RESULTS if v)
print(f'\n{ok}/{len(RESULTS)} vérifications réussies'); sys.exit(0 if ok == len(RESULTS) else 1)
