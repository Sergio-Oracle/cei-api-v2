"""Messages à l'équipe : envoi, validation, limite, boîte de réception admin, réponse, droits.
    cd cei-api-v2 && .venv-base/bin/python scripts/test_feedback.py"""
import os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); os.chdir(ROOT)
from dotenv import load_dotenv; load_dotenv('.env')
import auth_paseto; auth_paseto.init_paseto()
from auth_paseto import create_access_token
from models import get_session, User, UserRole, PlatformFeedback, PlatformFeedbackAttachment
import app as A
A.app.config['RATELIMIT_ENABLED'] = False
try:
    from extensions import limiter; limiter.enabled = False
except Exception: pass
import utils as _u
_sent = []
_u.send_email = lambda to, subj, html, *a, **k: _sent.append((to, subj, html)) or True      # jamais de vrai e-mail depuis un essai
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
# ── captures d'écran jointes ──
import io
from PIL import Image
def png(w=300, h=200, color=(200, 30, 30)):
    b = io.BytesIO(); Image.new('RGB', (w, h), color).save(b, 'PNG'); b.seek(0); return b
def up(files, msg='Voici mon problème avec capture jointe.'):
    return c.post('/api/feedback', data={'category': 'probleme', 'message': msg, 'files': files}, headers=H(stud), content_type='multipart/form-data')
n_att = s.query(PlatformFeedbackAttachment).count()
r = up([(png(), 'capture.png')]); j = r.get_json()
check('envoi avec 1 image (201), pièce jointe dans la réponse', r.status_code == 201 and len(j['feedback']['attachments']) == 1)
att = j['feedback']['attachments'][0]; afid = j['feedback']['id']
r = c.get(f"/api/feedback/attachments/{att['id']}", headers=H(stud))
check('l\'auteur relit son image (PNG valide, bon type, nosniff)', r.status_code == 200 and r.mimetype == 'image/png' and Image.open(io.BytesIO(r.data)).size == (300, 200) and r.headers.get('X-Content-Type-Options') == 'nosniff')
r = c.get(f"/api/feedback/attachments/{att['id']}", headers=H(admin)); check('l\'administrateur voit l\'image', r.status_code == 200)
r = c.get(f"/api/feedback/attachments/{att['id']}", headers=H(prof)); check('un autre compte ne peut pas la lire (404)', r.status_code == 404)
r = c.get(f"/api/feedback/attachments/{att['id']}"); check('sans connexion refusé (401)', r.status_code == 401)
r = c.get('/api/admin/feedback', headers=H(admin)); it = [i for i in r.get_json()['items'] if i['id'] == afid][0]
check('la boîte admin liste la pièce jointe sans le contenu', it['attachments'][0]['id'] == att['id'] and 'data' not in it['attachments'][0])
r = up([(io.BytesIO(b'<script>alert(1)</script>'), 'evil.png')]); check('faux fichier .png (du texte) refusé (400)', r.status_code == 400)
r = up([(io.BytesIO(b'%PDF-1.4 test'), 'doc.pdf')]); check('PDF refusé (400)', r.status_code == 400)
r = up([(png(), f'{i}.png') for i in range(4)]); check('plus de 3 images refusé (400)', r.status_code == 400)
big = io.BytesIO(b'\x89PNG' + b'0' * (9 * 1024 * 1024)); r = up([(big, 'gros.png')]); check('image de plus de 8 Mo refusée (400)', r.status_code == 400)
ex = Image.new('RGB', (100, 100), (0, 0, 255)); eb = io.BytesIO(); exif = Image.Exif(); exif[0x010E] = 'secret-gps'; ex.save(eb, 'JPEG', exif=exif); eb.seek(0)
r = up([(eb, 'photo.jpg')]); a2 = r.get_json()['feedback']['attachments'][0]
r2 = c.get(f"/api/feedback/attachments/{a2['id']}", headers=H(stud)); check('métadonnées EXIF retirées à l\'enregistrement', b'secret-gps' not in r2.data)
r = up([(png(4000, 3000), 'enorme.png')]); a3 = r.get_json()['feedback']['attachments'][0]
check('grande image réduite à 1920 px', r.status_code == 201 and max(a3['width'], a3['height']) == 1920)
r = c.post('/api/feedback', json={'message': 'Un message simple, sans image.'}, headers=H(stud)); check('envoi JSON sans image toujours accepté', r.status_code == 201 and r.get_json()['feedback']['attachments'] == [])
s.expire_all()
for fb in s.query(PlatformFeedback).filter(PlatformFeedback.user_id == stud.id, PlatformFeedback.created_at > __import__('datetime').datetime.utcnow() - __import__('datetime').timedelta(minutes=10)).all():
    c.delete(f'/api/admin/feedback/{fb.id}', headers=H(admin))
s.expire_all(); check('suppression du message : images supprimées avec lui', s.query(PlatformFeedbackAttachment).count() == n_att)
# ── suppression par l'auteur + pagination « mes messages » ──
ids = []
for i in range(7):
    r = c.post('/api/feedback', json={'message': f'Message de pagination numéro {i}.'}, headers=H(stud)); ids.append(r.get_json()['feedback']['id'])
r = c.get('/api/feedback/mine?per_page=3&page=1', headers=H(stud)); j = r.get_json()
check('« mes messages » paginé : 3 par page, total exact', len(j['items']) == 3 and j['total'] >= 7 and j['per_page'] == 3 and j['items'][0]['id'] == ids[-1])
r = c.get('/api/feedback/mine?per_page=3&page=2', headers=H(stud)); j2 = r.get_json()
check('page 2 différente de la page 1', len(j2['items']) == 3 and not {i['id'] for i in j2['items']} & {i['id'] for i in j['items']})
r = c.get('/api/feedback/mine?per_page=abc&page=x', headers=H(stud)); check('paramètres invalides : valeurs par défaut', r.status_code == 200 and r.get_json()['per_page'] == 10)
r = c.delete(f'/api/feedback/{ids[0]}', headers=H(prof)); check('un autre compte ne peut pas supprimer mon message (404)', r.status_code == 404)
r = c.delete(f'/api/feedback/{ids[0]}'); check('suppression sans connexion refusée (401)', r.status_code == 401)
r = c.delete(f'/api/feedback/{ids[0]}', headers=H(stud)); s.expire_all(); check('l\'auteur supprime son message', r.status_code == 200 and s.get(PlatformFeedback, ids[0]) is None)
r = up([(png(), 'a.png')]); mid = r.get_json()['feedback']['id']; aid2 = r.get_json()['feedback']['attachments'][0]['id']
r = c.delete(f'/api/feedback/{mid}', headers=H(stud)); s.expire_all(); check('ses images partent avec le message', r.status_code == 200 and s.get(PlatformFeedbackAttachment, aid2) is None)
for i in ids[1:]: c.delete(f'/api/feedback/{i}', headers=H(stud))
# ── visiteur sans compte ──
import time
P = '/api/feedback/public'
good = {'name': 'Awa Diop', 'email': 'awa.diop@example.com', 'subject': 'Besoin', 'message': 'Pouvez-vous organiser une formation pour notre école ?', 'elapsed_ms': 9000}
n0 = s.query(PlatformFeedback).count()
r = c.post(P, json={**good, 'name': ''}); check('visiteur : nom manquant refusé (400)', r.status_code == 400)
r = c.post(P, json={**good, 'email': 'pas-un-mail'}); check('visiteur : e-mail invalide refusé (400)', r.status_code == 400)
r = c.post(P, json={**good, 'message': 'court'}); check('visiteur : message trop court refusé (400)', r.status_code == 400)
r = c.post(P, json={**good, 'website': 'http://spam'}); check('robot (champ piège) : succès apparent, rien enregistré', r.status_code == 201 and s.query(PlatformFeedback).count() == n0)
r = c.post(P, json={**good, 'elapsed_ms': 500}); check('robot (trop rapide) : succès apparent, rien enregistré', r.status_code == 201 and s.query(PlatformFeedback).count() == n0)
r = c.post(P, json=good); s.expire_all()
check('visiteur : message enregistré (201) sans compte', r.status_code == 201 and s.query(PlatformFeedback).count() == n0 + 1)
r = c.post(P, json=good); s.expire_all(); check('même message du même e-mail : une seule ligne', r.status_code == 201 and s.query(PlatformFeedback).count() == n0 + 1)
vrow = s.query(PlatformFeedback).filter(PlatformFeedback.email == 'awa.diop@example.com').order_by(PlatformFeedback.id.desc()).first()
check('ligne visiteur : rôle visiteur, pas de compte, statut new, type par défaut « demande »', vrow.role == 'visiteur' and vrow.user_id is None and vrow.status == 'new' and vrow.category == 'demande')
r = c.post(P, json={**good, 'message': 'Un problème de connexion sur la page de login.', 'category': 'probleme'}); s.expire_all()
v2 = s.query(PlatformFeedback).filter(PlatformFeedback.message.like('Un problème de connexion%')).first()
check('visiteur : le type choisi (problème) est enregistré', v2 is not None and v2.category == 'probleme')
r = c.post(P, json={**good, 'message': 'Message avec un type inconnu envoyé.', 'category': 'zzz'}); s.expire_all()
v3 = s.query(PlatformFeedback).filter(PlatformFeedback.message.like('Message avec un type inconnu%')).first()
check('visiteur : type inconnu → demande', v3 is not None and v3.category == 'demande')
s.delete(v2); s.delete(v3); s.commit()
r = c.put(f'/api/admin/feedback/{vrow.id}', json={'status': 'done', 'response': 'Oui, écrivez-nous pour fixer une date.'}, headers=H(admin))
time.sleep(0.5)
check('réponse à un visiteur : e-mail envoyé à son adresse', r.status_code == 200 and len(_sent) == 1 and _sent[0][0] == 'awa.diop@example.com' and 'fixer une date' in _sent[0][2])
s.delete(vrow); s.commit()
s.close()
print(f'{ok}/{ok + bad} vérifications réussies'); sys.exit(1 if bad else 0)
