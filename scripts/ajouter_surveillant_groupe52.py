"""Ajoute un surveillant au groupe 52 (examen 283) : crée le compte s'il n'existe pas (mdp « passer »), sinon
passe un compte NON étudiant en SURVEILLANT (jamais un étudiant). Usage : python - EMAIL "Nom" [--apply]"""
import os, sys
sys.path.insert(0, os.getcwd())
from dotenv import load_dotenv; load_dotenv('.env')
import bcrypt
args = [a for a in sys.argv[1:] if not a.startswith('--')]; APPLY = '--apply' in sys.argv
MAIL, NAME = args[0].lower(), args[1]; GID, EXAM_ID = 52, 283
from models import get_session, User, UserRole, ProctorGroup, ProctorGroupMember, OnlineExam, ExamProctor, ECAssignment
from services.proctor_service import sync_exam_proctors
s = get_session()
assert s.get(ProctorGroup, GID).name.startswith('Surveillance Examen Test P9S1')
u = s.query(User).filter(User.email.ilike(MAIL)).first()
if u:
    nb = s.query(ECAssignment).filter_by(professor_id=u.id).count()
    print('EXISTANT', u.id, u.full_name, u.role.name, 'actif', u.is_active, 'EC assignés', nb)
    if u.role == UserRole.STUDENT: sys.exit('ÉTUDIANT : non modifié')
else: print('À CRÉER', MAIL, NAME)
if not APPLY: sys.exit('SIMULATION (rien écrit)')
if u:
    if u.role != UserRole.SURVEILLANT: print('rôle', u.role.name, '-> SURVEILLANT'); u.role = UserRole.SURVEILLANT
else:
    h = bcrypt.hashpw(b'passer', bcrypt.gensalt(rounds=10)).decode()
    u = User(email=MAIL, password_hash=h, full_name=NAME, role=UserRole.SURVEILLANT, is_active=True, email_verified=True, has_email=True, created_via='ajout_groupe52_11dec')
    s.add(u); s.flush()
if not s.query(ProctorGroupMember).filter_by(group_id=GID, proctor_id=u.id).first(): s.add(ProctorGroupMember(group_id=GID, proctor_id=u.id))
s.commit(); print('compte', u.id)
exam = s.get(OnlineExam, EXAM_ID); notifs = sync_exam_proctors(s, exam); s.commit()
from notif_bus import notify_user
for n in notifs:
    try: notify_user(n['user_id'], n['event'], n['title'], n['message'], priority=n.get('priority'), tags=n.get('tags'))
    except Exception as e: print('notif KO', e)
print('surveillants de l\'examen:', sorted(ep.proctor_id for ep in s.query(ExamProctor).filter_by(exam_id=EXAM_ID)))
