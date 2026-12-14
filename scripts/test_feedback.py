"""Messages à l'équipe : envoi, validation, limite, boîte de réception admin, réponse, droits.
    cd cei-api-v2 && .venv-base/bin/python scripts/test_feedback.py"""
import os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); os.chdir(ROOT)
from dotenv import load_dotenv; load_dotenv('.env')
import auth_paseto; auth_paseto.init_paseto()
from auth_paseto import create_access_token
from models import get_session, User, UserRole, PlatformFeedback
import app as A
A.app.config['RATELIMIT_ENABLED'] = False
try:
    from extensions import limiter; limiter.enabled = False
except Exception: pass
s = get_session()
admin = s.query(User).filter(User.role == UserRole.ADMIN).first()
stud = s.query(User).filter(User.role == UserRole.STUDENT).first()
prof = s.query(User).filter(User.role == UserRole.PROFESSOR).first()
before = s.query(PlatformFeedback).count()
c = A.app.test_client()
def H(u): return {'Authorization': 'Bearer ' + create_access_token(u.id, u.role.value, u.email or 'x@x.sn')}
ok = bad = 0
def check(n, cond):
    global ok, bad
    if cond: ok += 1; print('  ✔', n)
    else: bad += 1; print('  ✘', n)
r = c.post('/api/feedback', json={'message': 'court'}, headers=H(stud)); check('message trop court refusé (400)', r.status_code == 400)
r = c.post('/api/feedback', json={'message': 'x' * 3001}, headers=H(stud)); check('message trop long refusé (400)', r.status_code == 400)
r = c.post('/api/feedback', json={'message': 'Ce message est valide'}); check('sans connexion refusé (401)', r.status_code == 401)
r = c.post('/api/feedback', json={'category': 'inconnue', 'subject': '  Test   suite  ', 'message': 'Pourriez-vous ajouter un mode sombre ?', 'page': '/dashboard'}, headers=H(stud))
check('message enregistré (201) avec nom/e-mail du compte', r.status_code == 201)
fid = r.get_json()['feedback']['id']
row = s.get(PlatformFeedback, fid); s.refresh(row)
check('catégorie inconnue → autre, sujet nettoyé, statut new', row.category == 'autre' and row.subject == 'Test suite' and row.status == 'new' and row.name == stud.full_name)
r = c.get('/api/feedback/mine', headers=H(stud)); check('« mes messages » contient le message', any(i['id'] == fid for i in r.get_json()['items']))
r = c.get('/api/feedback/mine', headers=H(prof)); check('un autre compte ne voit pas ce message', all(i['id'] != fid for i in r.get_json()['items']))
r = c.get('/api/admin/feedback', headers=H(stud)); check('boîte de réception interdite à un étudiant (403)', r.status_code == 403)
r = c.put(f'/api/admin/feedback/{fid}', json={'status': 'done'}, headers=H(prof)); check('réponse interdite à un enseignant (403)', r.status_code == 403)
r = c.get('/api/admin/feedback?q=mode+sombre', headers=H(admin)); j = r.get_json()
check('admin : recherche trouve le message, compteurs présents', r.status_code == 200 and any(i['id'] == fid for i in j['items']) and j['counts']['new'] >= 1 and j['unread'] >= 1)
r = c.put(f'/api/admin/feedback/{fid}', json={'status': 'bidon'}, headers=H(admin)); check('statut invalide refusé (400)', r.status_code == 400)
r = c.put(f'/api/admin/feedback/{fid}', json={'status': 'in_progress', 'response': 'Bien noté, prévu au prochain lot.'}, headers=H(admin))
check('admin : statut + réponse enregistrés', r.status_code == 200 and r.get_json()['feedback']['status'] == 'in_progress')
r = c.get('/api/feedback/mine', headers=H(stud)); it = [i for i in r.get_json()['items'] if i['id'] == fid][0]
check('l\'auteur voit la réponse et le statut, pas de données admin', it['response'].startswith('Bien noté') and it['status'] == 'in_progress' and 'email' not in it)
s.refresh(row); check('message marqué lu', row.read_at is not None)
r = c.delete(f'/api/admin/feedback/{fid}', headers=H(admin)); check('admin : suppression', r.status_code == 200 and s.query(PlatformFeedback).count() == before)
s.close()
print(f'{ok}/{ok + bad} vérifications réussies'); sys.exit(1 if bad else 0)
