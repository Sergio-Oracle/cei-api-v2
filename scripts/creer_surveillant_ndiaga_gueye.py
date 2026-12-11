"""Crée le compte SURVEILLANT ndiaga1.gueye@unchk.edu.sn (mdp « passer »), l'ajoute au groupe 52 (examen 283 en cours).
Simulation par défaut ; --apply pour écrire."""
import os, sys
sys.path.insert(0, os.getcwd())
from dotenv import load_dotenv; load_dotenv('.env')
import bcrypt
APPLY = '--apply' in sys.argv
MAIL, NAME, GID, EXAM_ID = 'ndiaga1.gueye@unchk.edu.sn', 'Ndiaga GUEYE', 52, 283
from models import get_session, User, UserRole, ProctorGroup, ProctorGroupMember, OnlineExam, ExamProctor
from services.proctor_service import sync_exam_proctors
s = get_session()
assert s.get(ProctorGroup, GID).name.startswith('Surveillance Examen Test P9S1')
if s.query(User).filter(User.email.ilike(MAIL)).first(): sys.exit('compte déjà présent')
print('à créer', MAIL, NAME)
if not APPLY: sys.exit('SIMULATION (rien écrit)')
h = bcrypt.hashpw(b'passer', bcrypt.gensalt(rounds=10)).decode()
u = User(email=MAIL, password_hash=h, full_name=NAME, role=UserRole.SURVEILLANT, is_active=True, email_verified=True, has_email=True, created_via='import_ndiaga_gueye_11dec')
s.add(u); s.flush(); s.add(ProctorGroupMember(group_id=GID, proctor_id=u.id)); s.commit(); print('compte', u.id)
exam = s.get(OnlineExam, EXAM_ID)
notifs = sync_exam_proctors(s, exam); s.commit()
from notif_bus import notify_user
for n in notifs:
    try: notify_user(n['user_id'], n['event'], n['title'], n['message'], priority=n.get('priority'), tags=n.get('tags'))
    except Exception as e: print('notif KO', e)
print('surveillants de l\'examen:', sorted(ep.proctor_id for ep in s.query(ExamProctor).filter_by(exam_id=EXAM_ID)))
