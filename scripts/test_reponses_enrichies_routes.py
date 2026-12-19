#!/usr/bin/env python
"""Réponses à mise en forme — vraies routes, vraie base (données temporaires supprimées en fin de test).

    cd cei-api-v2 && .venv-base/bin/python scripts/test_reponses_enrichies_routes.py"""
import os, sys, json, uuid
from datetime import datetime, timedelta
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app as A
from models import get_session, User, UserRole, Subject, OnlineExam, ExamStatus, ExamAttempt, AttemptStatus
from auth_paseto import create_access_token
from sqlalchemy import text

RESULTS = []
def check(nom, ok, detail=''):
    RESULTS.append((nom, bool(ok)))
    print(('  ✔ ' if ok else '  ✘ ') + nom + (f'  — {detail!r}' if not ok else ''))

tag = uuid.uuid4().hex[:6]
s = get_session(); made = {'users': [], 'sub': None, 'exams': []}
c = A.app.test_client()
def H(u): return {'Authorization': 'Bearer ' + create_access_token(u.id, u.role.value, u.email)}
TABLE = '<table><tbody><tr><th><p>Actif</p></th><th><p>Passif</p></th></tr><tr><td><p>100</p></td><td><p>100</p></td></tr></tbody></table>'
try:
    adm = User(email=f'rich.{tag}.adm@test.invalid', full_name='Rich Adm', role=UserRole.ADMIN, is_active=True, email_verified=True, has_email=True, password_hash='x')
    st = User(email=f'rich.{tag}.etu@test.invalid', full_name='Rich Etu', role=UserRole.STUDENT, is_active=True, email_verified=True, has_email=True, password_hash='x')
    s.add_all([adm, st]); s.commit(); made['users'] = [adm.id, st.id]
    sub = Subject(title='rich', content='Question 1 (5 pts) : Tracez le bilan.', rubric='Question 1 : bilan', creator_id=adm.id); s.add(sub); s.commit(); made['sub'] = sub.id
    now = datetime.utcnow()
    ex = OnlineExam(subject_id=sub.id, title='Réponses enrichies', duration_minutes=60, start_time=now - timedelta(minutes=10), end_time=now + timedelta(hours=1),
                    status=ExamStatus.ACTIVE, created_by_id=adm.id, enable_rich_answers=True); s.add(ex); s.commit(); made['exams'].append(ex.id)
    at = ExamAttempt(exam_id=ex.id, student_id=st.id, status=AttemptStatus.IN_PROGRESS, answers='{}'); s.add(at); s.commit()

    print('== Réglage d\'examen ==')
    check('colonne exposée dans l\'examen', ex.to_dict()['enable_rich_answers'] is True)
    old = OnlineExam(subject_id=sub.id, title='Ancien', duration_minutes=60, start_time=now, end_time=now + timedelta(hours=1), status=ExamStatus.SCHEDULED, created_by_id=adm.id)
    s.add(old); s.commit(); made['exams'].append(old.id)
    check('examen sans réglage (existant) : zone de texte simple', old.to_dict()['enable_rich_answers'] is False)

    print('\n== Enregistrement ==')
    payload = {'pq_1': 'faux', 'pq_1__rich': '<p>Bilan au <strong>31/12</strong></p>' + TABLE + '<script>alert(1)</script>', 'pq_2': 'B'}
    r = c.post(f'/api/exam_attempts/{at.id}/save', json={'answers': json.dumps(payload)}, headers=H(st))
    check('enregistrement accepté', r.status_code == 200, r.get_json())
    s.expire_all(); saved = json.loads(s.get(ExamAttempt, at.id).answers)
    check('script supprimé', '<script' not in saved['pq_1__rich'] and 'alert' not in saved['pq_1__rich'], saved)
    check('tableau conservé', '<table>' in saved['pq_1__rich'] and '<th><p>Actif</p></th>' in saved['pq_1__rich'])
    check('texte brut recalculé : tableau en | a | b |', saved['pq_1'] == 'Bilan au 31/12\n| Actif | Passif |\n| 100 | 100 |', saved['pq_1'])
    check('autre réponse intacte', saved['pq_2'] == 'B')

    print('\n== Reprise après rechargement ==')
    s.expire_all(); d = s.get(ExamAttempt, at.id).to_dict()
    check('la version mise en forme est restituée (pour rouvrir l\'éditeur)', 'pq_1__rich' in json.dumps(d.get('answers')), str(d.get('answers'))[:120])

    print('\n== Un envoi vide n\'efface rien ==')
    c.post(f'/api/exam_attempts/{at.id}/save', json={'answers': json.dumps({'pq_1': '', 'pq_1__rich': '<p></p>'})}, headers=H(st)); s.expire_all()
    check('réponses précédentes conservées', 'pq_1__rich' in json.loads(s.get(ExamAttempt, at.id).answers))

    print('\n== Remise de la copie ==')
    final = {'pq_1': 'x', 'pq_1__rich': '<p>Version <u>finale</u></p><img src=x onerror=1>'}
    r = c.post(f'/api/exam_attempts/{at.id}/submit', json={'answers': json.dumps(final)}, headers=H(st))
    s.expire_all(); fin = json.loads(s.get(ExamAttempt, at.id).answers)
    check('remise acceptée', r.status_code == 200, (r.status_code, r.get_json()))
    check('remise : HTML assaini + texte recalculé', fin.get('pq_1') == 'Version finale' and '<img' not in fin.get('pq_1__rich', ''), fin)

    print('\n== Réglage modifiable par l\'enseignant ==')
    r = c.put(f'/api/admin/online_exams/{old.id}', json={'enable_rich_answers': True}, headers=H(adm))
    check('réglage « mise en forme » accepté', r.status_code == 200, (r.status_code, r.get_json()))
    s.expire_all(); check('enregistré', s.get(OnlineExam, old.id).enable_rich_answers is True)

    print('\n== Exports PDF et Word avec vrais tableaux et formules ==')
    import io, zipfile, re as _re
    F = '<span data-latex="\\frac{a+b}{c}">x</span>'
    rich_ans = {'pq_1': 'x', 'pq_1__rich': '<p>Bilan <strong>équilibré</strong> et <u>sain</u> ' + F + '</p>' + TABLE + '<ul><li><p>point un</p></li></ul>'}
    from services.rich_answers import normalize_answers
    s.get(ExamAttempt, at.id).answers = json.dumps(normalize_answers(rich_ans)); s.commit()
    prof = User(email=f'rich.{tag}.prof@test.invalid', full_name='Rich Prof', role=UserRole.ADMIN, is_active=True, email_verified=True, has_email=True, password_hash='x')
    s.add(prof); s.commit(); made['users'].append(prof.id)
    r = c.get(f'/api/exam_attempts/{at.id}/report/pdf', headers=H(adm))
    check('PDF : généré', r.status_code == 200 and r.data[:4] == b'%PDF', (r.status_code, r.data[:80]))
    pdf_plain = r.data
    r = c.get(f'/api/exam_attempts/{at.id}/report/docx', headers=H(adm))
    check('Word : généré', r.status_code == 200 and r.data[:2] == b'PK', (r.status_code, r.data[:80]))
    z = zipfile.ZipFile(io.BytesIO(r.data)); xml = z.read('word/document.xml').decode('utf8')
    check('Word : vrai tableau (2 en-têtes + cellules)', xml.count('<w:tbl>') >= 2 and 'Actif' in xml and 'Passif' in xml and '>100<' in xml)
    check('Word : gras et souligné', '<w:b/>' in xml and '<w:u ' in xml)
    check('Word : liste à puces', 'ListBullet' in xml or 'List Bullet' in xml)
    try:
        import matplotlib  # noqa
        check('Word : formule insérée en image', '<pic:pic' in xml)
    except ImportError:
        check('Word : formule en texte lisible (matplotlib absent)', '(a+b)/(c)' in xml)
    check('Word : texte brut « | a | b | » non répété', '| Actif |' not in xml)
    r = c.get(f'/api/exam_attempts/{at.id}/report/docx', headers=H(st))
    check('Word : refusé à un étudiant', r.status_code == 403)
    r = c.get('/api/exam_attempts/99999999/report/docx', headers=H(adm))
    check('Word : tentative inconnue = 404', r.status_code == 404)
    s.get(ExamAttempt, at.id).answers = json.dumps({'pq_1': 'texte simple'}); s.commit()
    r = c.get(f'/api/exam_attempts/{at.id}/report/docx', headers=H(adm))
    check('Word : copie sans mise en forme toujours exportable', r.status_code == 200 and b'texte simple' in zipfile.ZipFile(io.BytesIO(r.data)).read('word/document.xml'))
    r = c.get(f'/api/exam_attempts/{at.id}/report/pdf', headers=H(adm))
    check('PDF : copie sans mise en forme toujours exportable', r.status_code == 200 and r.data[:4] == b'%PDF')
finally:
    s.rollback()
    for eid in made['exams']:
        s.execute(text('delete from exam_attempts where exam_id=:i'), {'i': eid}); s.execute(text('delete from online_exams where id=:i'), {'i': eid})
    if made['sub']: s.execute(text('delete from subjects where id=:i'), {'i': made['sub']})
    for uid in made['users']: s.execute(text('delete from users where id=:i'), {'i': uid})
    s.commit(); s.close()
bad = [n for n, ok in RESULTS if not ok]
print(f"\n{len(RESULTS) - len(bad)}/{len(RESULTS)} contrôles OK")
sys.exit(1 if bad else 0)
