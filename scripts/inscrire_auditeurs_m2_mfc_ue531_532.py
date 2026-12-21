#!/usr/bin/env python
"""Auditeurs Master 2 Finance Comptabilité (Promo 7) — suite de la demande de Hassimiou DIALLO du 21/12/2026.
Les 12 comptes existent déjà (import du 10/12, mot de passe « passer »). On les inscrit aux UE des trois EC demandés :
  Ingénierie Financière (3638)                     → UE 1496 MGFC531 « Outils financiers »
  Microfinance (3640) + Finance Internationale (3641) → UE 1497 MGFC532 « Finance 3 »
Chaîne : Pôle SEJA → Niveau Master 2 → Formation 183 M2-MFC → Semestre 3 (353) → UE → EC. Accès = inscription à l'UE (donne aussi l'EC 3639 « Diagnostic financier approfondi »).
Aucun compte créé, aucun mot de passe modifié.

    python scripts/inscrire_auditeurs_m2_mfc_ue531_532.py            # simulation (lecture seule)
    python scripts/inscrire_auditeurs_m2_mfc_ue531_532.py --apply    # écrit (une seule transaction)"""
import os, sys, json, datetime
sys.path.insert(0, os.getcwd())
from dotenv import load_dotenv
load_dotenv('.env')
import psycopg2

APPLY = '--apply' in sys.argv
FORMATION_ID, FORMATION_CODE, SEMESTER_ID = 183, 'M2-MFC', 353
UES = {1496: 'MGFC531', 1497: 'MGFC532'}
ECS = {3638: ('MGFC5311', 1496), 3640: ('MGFC5321', 1497), 3641: ('MGFC5322', 1497)}
MAILS = ['ramatoulaye.sy5', 'alicengone.thiaw', 'cheikhabdoukhadrelambare.badiane', 'awacheikh.daffe1', 'ousmane.fall21', 'durnelstephen.okana',
         'oumarsarr.diop', 'ibrahimacolysamb.dione', 'serignefalilou.diaw', 'djibril.senghor1', 'sada.diallo', 'gadoalfred.yotto']
MAILS = [m + '@unchk.edu.sn' for m in MAILS]
assert len(MAILS) == 12 and len(set(MAILS)) == 12
conn = psycopg2.connect((os.environ.get('DATABASE_URL') or os.environ['SQLALCHEMY_DATABASE_URI']).replace('postgresql+psycopg2', 'postgresql'))
cur = conn.cursor()
cur.execute("select id, code from formations where id=%s", (FORMATION_ID,)); f = cur.fetchone()
if not f or f[1] != FORMATION_CODE: sys.exit(f"ARRÊT : la formation {FORMATION_ID} n'est pas {FORMATION_CODE} ({f})")
for ue_id, code in UES.items():
    cur.execute("select u.code, u.semester_id, s.formation_id from ues u join semesters s on s.id=u.semester_id where u.id=%s", (ue_id,)); u = cur.fetchone()
    if not u or u[0] != code or u[1] != SEMESTER_ID or u[2] != FORMATION_ID: sys.exit(f"ARRÊT : l'UE {ue_id} n'est pas {code} du semestre {SEMESTER_ID} de {FORMATION_CODE} ({u})")
for ec_id, (code, ue_id) in ECS.items():
    cur.execute("select code, ue_id from ecs where id=%s", (ec_id,)); e = cur.fetchone()
    if not e or e[0] != code or e[1] != ue_id: sys.exit(f"ARRÊT : l'EC {ec_id} n'est pas {code} de l'UE {ue_id} ({e})")
cur.execute("select id, lower(email), role, formation_id, is_active from users where lower(email)=any(%s)", (MAILS,))
users = {r[1]: r for r in cur.fetchall()}
missing = [m for m in MAILS if m not in users]
if missing: sys.exit(f"ARRÊT : comptes introuvables {missing}")
bad = [(m, u[2], u[3]) for m, u in users.items() if u[2] != 'STUDENT' or u[3] != FORMATION_ID or not u[4]]
if bad: sys.exit(f"ARRÊT : comptes qui ne sont pas des étudiants actifs de {FORMATION_CODE} : {bad}")
todo = []
for m in MAILS:
    uid = users[m][0]
    for ue_id in UES:
        cur.execute("select 1 from student_ue_enrollments where student_id=%s and ue_id=%s", (uid, ue_id))
        if not cur.fetchone(): todo.append((uid, ue_id))
before = {}
for ue_id in UES:
    cur.execute("select count(*) from student_ue_enrollments where ue_id=%s", (ue_id,)); before[ue_id] = cur.fetchone()[0]
print(f"{FORMATION_CODE} semestre 3 : 12 étudiants vérifiés ; inscrits actuels {before} ; inscriptions à ajouter : {len(todo)} (attendu 24)")
if not APPLY: sys.exit("Simulation : rien n'a été écrit.")
try:
    for uid, ue_id in todo:
        cur.execute("insert into student_ue_enrollments (student_id,ue_id,enrolled_at) values (%s,%s,now() at time zone 'utc')", (uid, ue_id))
    for ue_id in UES:
        cur.execute("select count(*) from student_ue_enrollments where ue_id=%s", (ue_id,))
        assert cur.fetchone()[0] == before[ue_id] + sum(1 for _, u in todo if u == ue_id)
    conn.commit()
except Exception as ex:
    conn.rollback(); sys.exit(f"ANNULÉ : {ex}")
os.makedirs('backups', exist_ok=True)
p = f"backups/inscrire_m2mfc_ue531_532_{datetime.datetime.utcnow():%Y%m%d_%H%M%S}.json"
json.dump({'inscriptions_ajoutees': todo}, open(p, 'w'))
print(f"OK : {len(todo)} inscriptions ajoutées. Retour arrière : {p}")
