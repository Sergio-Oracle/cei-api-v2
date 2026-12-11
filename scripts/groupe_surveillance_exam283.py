"""Passe 7 comptes en SURVEILLANT, les met dans un groupe et rattache le groupe à l'examen 283 (déjà actif).
Simulation par défaut ; --apply pour écrire (sauvegarde JSON des anciens rôles avant)."""
import os, sys, json, datetime
sys.path.insert(0, os.getcwd())
from dotenv import load_dotenv; load_dotenv('.env')
APPLY = '--apply' in sys.argv
EMAILS = ['abdoulaye1.diamanka@unchk.edu.sn','elhadjiyoussoupha.badji@unchk.edu.sn','ousmane1.sall@unchk.edu.sn',
          'mauricedjibril.faye@unchk.edu.sn','mouhamed.lome@unchk.edu.sn','mouhamadou.ndiaye2@unchk.edu.sn',
          'ndiaga1.gueye@unchk.edu.sn','samba2.fall@unchk.edu.sn']
EXAM_ID, CREATOR_ID, GROUP_NAME = 283, 99, 'Surveillance Examen Test P9S1 (DITSI)'

from models import get_session, User, UserRole, ProctorGroup, ProctorGroupMember, ProctorGroupExam, OnlineExam
from services.proctor_service import sync_exam_proctors
s = get_session()
exam = s.get(OnlineExam, EXAM_ID); print('Examen', exam.id, exam.title, exam.status)
users = s.query(User).filter(User.email.in_(EMAILS)).all()
print('trouvés', len(users), 'manquants', sorted(set(EMAILS) - {u.email for u in users}))
backup = [{'id': u.id, 'email': u.email, 'role_avant': u.role.name} for u in users]
if s.query(ProctorGroup).filter_by(name=GROUP_NAME).first(): sys.exit('groupe déjà créé')
for u in users: print(' ', u.id, u.email, u.role.name, '-> SURVEILLANT')
if not APPLY: print('SIMULATION (rien écrit)'); sys.exit(0)
os.makedirs('backups', exist_ok=True)
bk = f"backups/groupe_surv_exam283_{datetime.datetime.utcnow():%Y%m%d_%H%M%S}.json"
json.dump(backup, open(bk, 'w'), ensure_ascii=False, indent=1); print('sauvegarde', bk)
for u in users: u.role = UserRole.SURVEILLANT
g = ProctorGroup(name=GROUP_NAME, created_by_id=CREATOR_ID); s.add(g); s.flush()
for u in users: s.add(ProctorGroupMember(group_id=g.id, proctor_id=u.id))
s.add(ProctorGroupExam(group_id=g.id, exam_id=EXAM_ID)); s.commit()
print('groupe', g.id)
notifs = sync_exam_proctors(s, exam); s.commit()
from notif_bus import notify_user
for n in notifs:
    try: notify_user(n['user_id'], n['event'], n['title'], n['message'], priority=n.get('priority'), tags=n.get('tags'))
    except Exception as e: print('notif KO', n['user_id'], e)
from models import ExamProctor
print('surveillants de l\'examen:', [ep.proctor_id for ep in s.query(ExamProctor).filter_by(exam_id=EXAM_ID)])
