#!/usr/bin/env python
"""Test du rôle « Responsable d'examen » par les VRAIES routes (client de test Flask).

    cd cei-api-v2 && .venv-base/bin/python scripts/test_responsable_examen.py

Vérifie : création du compte par l'administrateur, connexion, tout ce que fait l'administrateur
(sujets, examens, vagues, publication... y compris sur les examens d'un professeur et sur un EC sans
affectation), refus de la gestion des utilisateurs, et absence de régression pour professeur/admin.
Crée des comptes, un sujet et des examens de test (sur un EC sans groupe de surveillants), puis supprime tout.
"""
import os, sys, uuid
from datetime import timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app as A
import services.moodle_sync as _ms
_ms.is_enabled = lambda: False
import services.exam_waves as _ew
_ew._send_notices = lambda notices: None
import services.exam_health as _health
_health.notify_anomalies = lambda: None
from models import (get_session, User, UserRole, OnlineExam, ExamAttempt, EC, ProctorGroupEC, ECAssignment,
                    ExamWave, ExamWaveStudent, ProctorAssignment, Subject, StudentUEEnrollment, UE)
from auth_paseto import create_access_token
from helpers import utcnow
from werkzeug.security import generate_password_hash

RESULTS = []
def check(nom, ok, detail=''):
    RESULTS.append((nom, bool(ok)))
    print(('  ✔ ' if ok else '  ✘ ') + nom + (f'  — {detail}' if detail and not ok else ''))

c = A.app.test_client()
s = get_session()
tag = uuid.uuid4().hex[:6]
made = {'users': [], 'subjects': [], 'exams': []}
Z = lambda dt: dt.strftime('%Y-%m-%dT%H:%M:%S.000Z')
def H(u): return {'Authorization': 'Bearer ' + create_access_token(u.id, u.role.value, u.email)}
def mk(role, name):
    u = User(email=f'resp.{tag}.{name}@test.invalid', full_name=f'Resp Test {name}', role=role, is_active=True,
             email_verified=True, has_email=True, password_hash=generate_password_hash('MotDePasse-Test-1'))
    s.add(u); s.commit(); made['users'].append(u.id); return u

try:
    print('\n== Création du compte ==')
    # Administrateur TEMPORAIRE (jamais un vrai compte : ses actions laissent des traces dans le journal d'activité)
    admin = User(email=f'smoke.{tag}.adm@test.invalid', full_name='Smoke Test Admin', role=UserRole.ADMIN, is_active=True,
                 email_verified=True, has_email=True, password_hash=generate_password_hash('x'))
    s.add(admin); s.commit(); made['users'].append(admin.id)
    ha = H(admin)
    r = c.post('/api/admin/users', headers=ha, json={'email': f'resp.{tag}.mgr@test.invalid', 'full_name': 'Resp Test mgr',
               'name': 'Resp Test mgr', 'password': 'MotDePasse-Test-1', 'role': 'responsable_examen'})
    check("l'administrateur crée un responsable d'examen", r.status_code in (200, 201), r.get_data(as_text=True)[:200])
    mgr = s.query(User).filter_by(email=f'resp.{tag}.mgr@test.invalid').first()
    if mgr: made['users'].append(mgr.id)
    check("le rôle est enregistré", mgr is not None and mgr.role == UserRole.RESPONSABLE_EXAMEN)
    r = c.post('/api/auth/login', json={'email': f'resp.{tag}.mgr@test.invalid', 'password': 'MotDePasse-Test-1'})
    check("il peut se connecter", r.status_code == 200, r.get_data(as_text=True)[:160])
    body = r.get_json() or {}
    check("la réponse porte le rôle responsable_examen", (body.get('user') or body).get('role') == 'responsable_examen', body.get('user') or body)

    prof = mk(UserRole.PROFESSOR, 'prof'); hp = H(prof)
    hm = H(mgr)
    stud = mk(UserRole.STUDENT, 'etu')
    other = mk(UserRole.PROFESSOR, 'autre')
    tut = mk(UserRole.PROFESSOR, 'tuteur')

    print('\n== Gestion des utilisateurs : ouverte au responsable, SAUF les comptes administrateurs (06/12/2026) ==')
    r = c.get('/api/admin/users?role=professor', headers=hm)
    check("liste des enseignants (lecture, pour les affectations)", r.status_code == 200, r.status_code)
    check("liste complète des comptes (sans filtre) en lecture", c.get('/api/admin/users', headers=hm).status_code == 200)
    check("liste des étudiants en lecture", c.get('/api/admin/users?role=student', headers=hm).status_code == 200)
    check("compteurs par rôle", c.get('/api/admin/users/role-counts', headers=hm).status_code == 200)
    from io import BytesIO
    mkuser = lambda nm, role: c.post('/api/admin/users', headers=hm, json={'email': f'resp.{tag}.{nm}@test.invalid', 'full_name': f'Resp Test {nm}', 'password': 'MotDePasse-Test-1', 'role': role})
    def track(nm):
        u = s.query(User).filter_by(email=f'resp.{tag}.{nm}@test.invalid').first()
        if u and u.id not in made['users']: made['users'].append(u.id)
        return u
    for nm, role in (('cr_etu', 'student'), ('cr_prof', 'professor'), ('cr_surv', 'surveillant'), ('cr_resp', 'responsable_examen')):
        r = mkuser(nm, role); track(nm)
        check(f"il crée un compte « {role} »", r.status_code in (200, 201), r.get_data(as_text=True)[:140])
    r = mkuser('cr_adm', 'admin'); u = track('cr_adm'); s.expire_all()
    check("il NE PEUT PAS créer un compte administrateur (403, rien de créé)", r.status_code == 403 and u is None, (r.status_code, r.get_data(as_text=True)[:140]))
    etu = s.query(User).filter_by(email=f'resp.{tag}.cr_etu@test.invalid').first()
    r = c.put(f'/api/admin/users/{etu.id}', headers=hm, json={'full_name': 'Nom modifié'}); s.expire_all()
    check("il modifie un compte non administrateur", r.status_code == 200 and s.get(User, etu.id).full_name == 'Nom modifié', r.get_data(as_text=True)[:140])
    r = c.put(f'/api/admin/users/{etu.id}', headers=hm, json={'role': 'admin'}); s.expire_all()
    check("il NE PEUT PAS promouvoir un compte en administrateur", r.status_code == 403 and s.get(User, etu.id).role == UserRole.STUDENT, r.status_code)
    r = c.put(f'/api/admin/users/{mgr.id}', headers=hm, json={'role': 'admin'}); s.expire_all()
    check("… ni se promouvoir lui-même", r.status_code == 403 and s.get(User, mgr.id).role == UserRole.RESPONSABLE_EXAMEN, r.status_code)
    for champ, val in (('full_name', 'Piraté'), ('email', f'pirate.{tag}@test.invalid'), ('password', 'Pirate-Mdp-12345'), ('is_active', False), ('role', 'student')):
        r = c.put(f'/api/admin/users/{admin.id}', headers=hm, json={champ: val}); s.expire_all()
        a_ = s.get(User, admin.id)
        check(f"il NE PEUT PAS modifier un administrateur ({champ})", r.status_code == 403 and a_.full_name == 'Smoke Test Admin' and a_.is_active and a_.role == UserRole.ADMIN and a_.email == f'smoke.{tag}.adm@test.invalid', r.status_code)
    r = c.delete(f'/api/admin/users/{admin.id}', headers=hm); s.expire_all()
    check("il NE PEUT PAS supprimer un administrateur (403, compte intact)", r.status_code == 403 and s.get(User, admin.id) is not None, r.status_code)
    check("il ne peut pas supprimer son propre compte", c.delete(f'/api/admin/users/{mgr.id}', headers=hm).status_code == 400)
    cr_prof = s.query(User).filter_by(email=f'resp.{tag}.cr_prof@test.invalid').first(); cid = cr_prof.id
    r = c.delete(f'/api/admin/users/{cid}', headers=hm); s.expire_all()
    check("il supprime un compte non administrateur", r.status_code == 200 and s.get(User, cid) is None, r.get_data(as_text=True)[:140])
    r = c.post('/api/admin/users/student-no-email', headers=hm, json={'full_name': f'Sans Mail {tag}'})
    check("il crée un étudiant sans e-mail institutionnel", r.status_code == 201, r.get_data(as_text=True)[:140])
    sne = (r.get_json() or {}).get('user') or {}
    if sne.get('id'): made['users'].append(sne['id'])
    check("il télécharge le modèle d'import de comptes", c.get('/api/admin/users/csv-template', headers=hm).status_code == 200)
    csv_txt = ('full_name,email,password,role\n' f'Imp Etu,resp.{tag}.imp_etu@test.invalid,MotDePasse-Test-1,STUDENT\n' f'Imp Adm,resp.{tag}.imp_adm@test.invalid,MotDePasse-Test-1,ADMIN\n')
    r = c.post('/api/admin/users/import-csv', headers=hm, data={'file': (BytesIO(csv_txt.encode()), 'u.csv')}, content_type='multipart/form-data')
    s.expire_all(); i_e = track('imp_etu'); i_a = track('imp_adm')
    check("import de comptes : la ligne étudiant est créée, la ligne administrateur est refusée", r.status_code in (200, 201) and i_e is not None and i_a is None, (r.status_code, r.get_data(as_text=True)[:200]))
    # L'administrateur garde tous ses droits
    r = c.post('/api/admin/users', headers=ha, json={'email': f'resp.{tag}.adm2@test.invalid', 'full_name': 'Adm2', 'password': 'MotDePasse-Test-1', 'role': 'admin'}); track('adm2')
    check("l'administrateur peut toujours créer un administrateur", r.status_code in (200, 201), r.status_code)
    adm2 = s.query(User).filter_by(email=f'resp.{tag}.adm2@test.invalid').first()
    check("l'administrateur peut toujours modifier et supprimer", adm2 is not None and c.put(f'/api/admin/users/{adm2.id}', headers=ha, json={'full_name': 'Adm2 bis'}).status_code == 200 and c.delete(f'/api/admin/users/{adm2.id}', headers=ha).status_code == 200)
    print('\n== Affectations : enseignants aux EC, étudiants aux UE (ouvertes au responsable) ==')
    ec_t = s.query(EC).filter(EC.ue_id.isnot(None)).first(); ue_t = s.get(UE, ec_t.ue_id)
    check("aperçu des affectations d'EC", c.get('/api/admin/ec_assignments/overview', headers=hm).status_code == 200)
    r = c.post('/api/admin/ec_assignments', headers=hm, json={'ec_id': ec_t.id, 'professor_id': other.id})
    asg = s.query(ECAssignment).filter_by(ec_id=ec_t.id, professor_id=other.id).first()
    check("il affecte un enseignant à un EC", r.status_code == 201 and asg is not None, (r.status_code, r.get_data(as_text=True)[:140]))
    r = c.delete(f'/api/admin/ec_assignments/{asg.id}', headers=hm); s.expire_all()
    check("il retire l'affectation", r.status_code == 200 and s.query(ECAssignment).filter_by(ec_id=ec_t.id, professor_id=other.id).first() is None, r.status_code)
    r = c.post('/api/admin/ec_assignments', headers=hm, json={'ec_id': ec_t.id, 'professor_id': admin.id})
    check("un compte administrateur ne peut pas être affecté comme enseignant (404)", r.status_code == 404, r.status_code)
    r = c.post('/api/admin/student_enrollments', headers=hm, json={'student_id': stud.id, 'ue_id': ue_t.id})
    enr = s.query(StudentUEEnrollment).filter_by(student_id=stud.id, ue_id=ue_t.id).first()
    check("il inscrit un étudiant à une UE", r.status_code == 201 and enr is not None, (r.status_code, r.get_data(as_text=True)[:160]))
    r = c.delete(f'/api/admin/student_enrollments/{enr.id}', headers=hm); s.expire_all()
    check("il retire l'inscription", r.status_code == 200 and s.query(StudentUEEnrollment).filter_by(student_id=stud.id, ue_id=ue_t.id).first() is None, r.status_code)
    check("un enseignant reste refusé sur ces affectations", c.post('/api/admin/ec_assignments', headers=hp, json={'ec_id': ec_t.id, 'professor_id': other.id}).status_code == 403
          and c.post('/api/admin/student_enrollments', headers=hp, json={'student_id': stud.id, 'ue_id': ue_t.id}).status_code == 403)
    print('\n== Configuration (Moodle, moteur RAG, LTI, clés API) : administrateur seul ; journal d\'activité : propriétaire seul ==')
    for url in ('/api/admin/api-clients', '/api/admin/moodle/instances', '/api/admin/rag/engines', '/api/admin/moodle/lti/tool-config'):
        r = c.get(url, headers=hm)
        check(f"le responsable est refusé sur {url}", r.status_code == 403, r.status_code)
    check("clés API : l'administrateur y accède toujours", c.get('/api/admin/api-clients', headers=ha).status_code == 200)
    r = c.post('/api/admin/api-clients', headers=hm, json={'name': f'x{tag}', 'allowed_roles': ['professor']})
    check("le responsable ne peut pas créer de clé API", r.status_code == 403, r.status_code)
    r = c.get('/api/audit/access', headers=hm)
    check("le journal d'activité reste invisible pour le responsable", r.status_code == 404 or not ((r.get_json() or {}).get('allowed', False)), (r.status_code, r.get_data(as_text=True)[:100]))
    check("le professeur reste refusé sur l'administration", c.get('/api/admin/dashboard', headers=hp).status_code == 403)

    print('\n== Droits de l\'administrateur ==')
    check("tableau de bord administrateur", c.get('/api/admin/dashboard', headers=hm).status_code == 200)
    check("historique des examens", c.get('/api/admin/exams_history', headers=hm).status_code == 200)
    check("modèle d'import de la maquette", c.get('/api/admin/maquette/csv-template', headers=hm).status_code == 200)
    check("liste des EC", c.get('/api/ecs', headers=hm).status_code == 200)
    check("statistiques d'inscriptions", c.get('/api/admin/enrollments/stats', headers=hm).status_code == 200)
    check("réclamations", c.get('/api/reclamations', headers=hm).status_code == 200)
    check("analytique", c.get('/api/professor/analytics', headers=hm).status_code == 200)
    check("notifications du personnel", c.get('/api/notifications', headers=hm).status_code == 200)

    print('\n== Il agit à la place d\'un enseignant ==')
    ec = (s.query(EC).filter(EC.ue_id.isnot(None), ~EC.id.in_(s.query(ProctorGroupEC.ec_id)),
                             ~EC.ue_id.in_(s.query(StudentUEEnrollment.ue_id)),
                             ~EC.id.in_(s.query(ECAssignment.ec_id))).order_by(EC.id).first())
    assert ec, "aucun EC libre (sans groupe, sans inscrit, sans affectation)"
    content = '\n\n'.join(f"Question {n} — Question de test {n}\nA) Choix A\nB) Choix B" for n in range(1, 3))
    rubric = '=== BARÈME DE NOTATION ===\n' + '\n\n'.join(f"Question {n} (4 pts) :\n  Bonne réponse : B)" for n in range(1, 3)) + '\n\nTOTAL : 8 pts'
    r = c.post('/api/subjects', json={'title': f'Resp {tag}', 'content': content, 'rubric': rubric, 'ec_id': ec.id}, headers=hm)
    check("il crée un sujet sur un EC où personne n'est affecté", r.status_code == 201, r.get_data(as_text=True)[:160])
    sid_mgr = r.get_json()['subject']['id'] if r.status_code == 201 else None
    if sid_mgr: made['subjects'].append(sid_mgr)
    # Création : un enseignant ne crée que sur un EC dont il est RESPONSABLE
    body = {'title': f'Prof {tag}', 'content': content, 'rubric': rubric, 'ec_id': ec.id}
    r = c.post('/api/subjects', json=body, headers=hp)
    check("enseignant NON affecté : création de sujet refusée", r.status_code == 403, r.get_data(as_text=True)[:140])
    r = c.post('/api/subjects', json={**body, 'ec_id': None}, headers=hp)
    check("enseignant : sujet sans EC refusé", r.status_code in (403, 422), r.status_code)
    s.add(ECAssignment(ec_id=ec.id, professor_id=tut.id, kind='tuteur')); s.commit()
    r = c.post('/api/subjects', json=body, headers=H(tut))
    check("tuteur : création de sujet refusée", r.status_code == 403, r.get_data(as_text=True)[:140])
    s.add(ECAssignment(ec_id=ec.id, professor_id=prof.id, kind='responsable')); s.commit()
    r = c.post('/api/subjects', json=body, headers=hp)
    check("responsable de l'EC : création de sujet acceptée", r.status_code == 201, r.get_data(as_text=True)[:160])
    sid_prof = r.get_json()['subject']['id']; made['subjects'].append(sid_prof)
    now = utcnow().replace(tzinfo=None)
    ex_body = {'subject_id': sid_prof, 'title': f'Examen prof {tag}',
               'start_time': Z(now + timedelta(minutes=30)), 'end_time': Z(now + timedelta(minutes=90))}
    r = c.post('/api/online_exams', headers=H(other), json=ex_body)
    check("enseignant non affecté : création d'examen refusée", r.status_code == 403, r.get_data(as_text=True)[:140])
    r = c.post('/api/online_exams', headers=H(tut), json=ex_body)
    check("tuteur : création d'examen refusée", r.status_code == 403 and (r.get_json() or {}).get('tutor'), r.get_data(as_text=True)[:140])
    r = c.post('/api/online_exams', headers=hp, json=ex_body)
    eid = (r.get_json().get('exam') or r.get_json()).get('id'); made['exams'].append(eid)
    check("responsable de l'EC : examen créé", r.status_code in (200, 201), r.get_data(as_text=True)[:140])
    check("le responsable d'examen voit les sujets de tous", any(x['id'] == sid_prof for x in c.get('/api/subjects', headers=hm).get_json()))
    check("le responsable d'examen voit l'examen du professeur", any(e['id'] == eid for e in c.get('/api/online_exams', headers=hm).get_json()))
    r = c.put(f'/api/admin/online_exams/{eid}', headers=hm, json={'title': f'Examen prof {tag} (modifié)'})
    check("il modifie l'examen du professeur", r.status_code == 200, r.get_data(as_text=True)[:140])
    r = c.post(f'/api/online_exams/{eid}/waves/plan', headers=hm, json={'count': 2, 'first_start': Z(now + timedelta(minutes=30))})
    check("il organise des vagues (aucun inscrit → refus attendu, mais accès accordé)", r.status_code in (201, 400) and r.status_code != 403, r.get_data(as_text=True)[:140])
    r = c.post(f'/api/online_exams/{eid}/activate', headers=hm)
    check("il active l'examen du professeur", r.status_code == 200, r.get_data(as_text=True)[:140])
    check("le professeur voit toujours son examen", any(e['id'] == eid for e in c.get('/api/online_exams', headers=hp).get_json()))
    r = c.get(f'/api/online_exams/{eid}/active_proctoring', headers=hm)
    check("il consulte la surveillance", r.status_code == 200, r.get_data(as_text=True)[:140])
    r = c.post(f'/api/online_exams/{eid}/extend', headers=hm, json={'extra_minutes': 10})
    check("il prolonge l'examen", r.status_code == 200, r.get_data(as_text=True)[:140])
    r = c.post(f'/api/online_exams/{eid}/close', headers=hm)
    check("il clôture l'examen", r.status_code == 200, r.get_data(as_text=True)[:140])
    r = c.put(f'/api/online_exams/{eid}/publish-results', headers=hm, json={'published': True})
    check("il publie les résultats", r.status_code == 200, r.get_data(as_text=True)[:140])

    # examen créé par le responsable : un autre professeur ne peut pas y toucher
    r = c.post('/api/online_exams', headers=hm, json={'subject_id': sid_mgr, 'title': f'Examen resp {tag}',
               'start_time': Z(now + timedelta(minutes=300)), 'end_time': Z(now + timedelta(minutes=360))})
    eid2 = (r.get_json().get('exam') or r.get_json()).get('id'); made['exams'].append(eid2)
    check("il crée un examen", r.status_code in (200, 201), r.get_data(as_text=True)[:140])
    check("un professeur d'un autre EC ne voit pas cet examen", not any(e['id'] == eid2 for e in c.get('/api/online_exams', headers=H(other)).get_json()))
    check("… et ne peut pas l'ouvrir", c.get(f'/api/online_exams/{eid2}/details', headers=H(other)).status_code == 403)
    check("… ni l'activer", c.post(f'/api/online_exams/{eid2}/activate', headers=H(other)).status_code == 403)
    check("le professeur de l'EC voit l'examen créé par le responsable", any(e['id'] == eid2 for e in c.get('/api/online_exams', headers=hp).get_json()))
    check("… peut l'ouvrir", c.get(f'/api/online_exams/{eid2}/details', headers=hp).status_code == 200)
    check("… et voit le sujet créé à sa place", any(x['id'] == sid_mgr for x in c.get('/api/subjects', headers=hp).get_json()))
    check("le tuteur de l'EC voit aussi l'examen", any(e['id'] == eid2 for e in c.get('/api/online_exams', headers=H(tut)).get_json()))
    check("… mais ne peut pas l'activer", c.post(f'/api/online_exams/{eid2}/activate', headers=H(tut)).status_code == 403)
    check("… ni publier les résultats", c.put(f'/api/online_exams/{eid2}/publish-results', headers=H(tut), json={'published': True}).status_code == 403)
    check("le responsable de l'EC peut modifier l'examen du responsable d'examen", c.put(f'/api/admin/online_exams/{eid2}', headers=hp, json={'title': f'Examen resp {tag} (relu)'}).status_code == 200)
    check("… et l'activer", c.post(f'/api/online_exams/{eid2}/activate', headers=hp).status_code == 200)

    print('\n== Notifications examen par examen ==')
    from notif_bus import _exam_staff_ids
    staff = _exam_staff_ids(eid2)
    check("le responsable d'examen est prévenu", mgr.id in staff)
    check("le professeur et le tuteur de l'EC sont prévenus", prof.id in staff and tut.id in staff)
    check("un professeur d'un autre EC ne l'est pas", other.id not in staff)

    print('\n== Flux des incidents (cloche et page Notifications) ==')
    ra = c.get('/api/professor/recent_incidents', headers=H(mgr))
    check("le responsable d'examen lit le flux des incidents", ra.status_code == 200, ra.status_code)
    check("l'administrateur aussi", c.get('/api/professor/recent_incidents', headers=H(admin)).status_code == 200)
    check("le professeur de l'EC aussi (examen créé à sa place)", c.get('/api/professor/recent_incidents', headers=hp).status_code == 200)
    check("un étudiant n'y a pas accès", c.get('/api/professor/recent_incidents', headers=H(stud)).status_code == 403)
    check("le responsable peut marquer un item comme lu", c.post('/api/professor/recent_incidents/dismiss', headers=H(mgr), json={'item_id': 'x'}).status_code in (200, 400))

    print('\n== Administrateur : aucune régression ==')
    check("tableau de bord", c.get('/api/admin/dashboard', headers=ha).status_code == 200)
    check("liste des comptes", c.get('/api/admin/users', headers=ha).status_code == 200)
    r = c.get('/api/admin/users/role-counts', headers=ha)
    check("compteurs par rôle (avec le nouveau rôle)", r.status_code == 200 and 'responsable_examen' in ((r.get_json() or {}).get('roles') or {}), r.get_data(as_text=True)[:200])
finally:
    s.rollback()
    try:
        for e_ in made['exams']:
            ids = [a.id for a in s.query(ExamAttempt.id).filter_by(exam_id=e_)]
            s.query(ProctorAssignment).filter_by(exam_id=e_).delete(synchronize_session=False)
            if ids: s.query(ExamAttempt).filter(ExamAttempt.id.in_(ids)).delete(synchronize_session=False)
            s.query(ExamWaveStudent).filter_by(exam_id=e_).delete(synchronize_session=False)
            s.query(ExamWave).filter_by(exam_id=e_).delete(synchronize_session=False)
            ex = s.get(OnlineExam, e_)
            if ex: s.delete(ex)
        s.commit()
        for uid in made['users']:
            s.query(ECAssignment).filter_by(professor_id=uid).delete(synchronize_session=False)
        s.commit()
        s.query(Subject).filter(Subject.creator_id.in_(made['users'])).delete(synchronize_session=False)
        s.commit()
        from models import IncidentDismissal as _ID
        s.query(_ID).filter(_ID.user_id.in_(made['users'])).delete(synchronize_session=False); s.commit()
        for uid in made['users']:
            u = s.get(User, uid)
            if u: s.delete(u)
        s.commit()
        from models import StaffAuditLog as _SAL
        s.query(_SAL).filter(_SAL.user_email.like('%@test.invalid')).delete(synchronize_session=False); s.commit()   # traces d'audit des comptes de test
        print('\n(nettoyage terminé)')
    except Exception as e:
        s.rollback(); print('Nettoyage incomplet :', e)

ok = sum(1 for _, r in RESULTS if r)
print(f'\n{ok}/{len(RESULTS)} points réussis')
for n, r in RESULTS:
    if not r: print('  ÉCHEC :', n)
sys.exit(0 if ok == len(RESULTS) else 1)
