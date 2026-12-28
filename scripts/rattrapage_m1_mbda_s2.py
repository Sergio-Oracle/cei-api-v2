#!/usr/bin/env python
"""Rattrapage M1-MBDA (réponse de Hassimiou DIALLO du 28/12/2026) : les 42 auditeurs sont inscrits UNIQUEMENT aux 6 UE du Semestre 2 (413).
Les 30 auditeurs initialement inscrits au S1 (UE 1734-1737) : ajout aux UE S2, retrait des UE S1 (seulement si aucun sujet/examen/note n'y est lié).
    python scripts/rattrapage_m1_mbda_s2.py            # simulation
    python scripts/rattrapage_m1_mbda_s2.py --apply"""
import os, sys, json, datetime
sys.path.insert(0, os.getcwd())
from dotenv import load_dotenv; load_dotenv('.env')
import psycopg2
APPLY = '--apply' in sys.argv
S1 = [1734, 1735, 1736, 1737]; S2 = [1738, 1739, 1740, 1741, 1742, 1743]
conn = psycopg2.connect((os.environ.get('DATABASE_URL') or os.environ['SQLALCHEMY_DATABASE_URI']).replace('postgresql+psycopg2', 'postgresql')); cur = conn.cursor()
cur.execute("select id from users where created_via='import_m1_mbda' and role='STUDENT' and formation_id=214"); ids = [r[0] for r in cur.fetchall()]
assert len(ids) == 42, len(ids)
cur.execute("select id, code, semester_id from ues where id = any(%s)", (S1 + S2,)); u = {r[0]: r for r in cur.fetchall()}
assert all(u[i][2] == 412 for i in S1) and all(u[i][2] == 413 for i in S2)
cur.execute("select count(*) from subjects s join ecs e on e.id=s.ec_id where e.ue_id = any(%s)", (S1,)); print('sujets sur UE S1 :', cur.fetchone()[0])
cur.execute("select count(*) from ecs where ue_id = any(%s) and id in (select ec_id from ec_assignments)", (S1,)); print('EC S1 avec enseignant :', cur.fetchone()[0])
cur.execute("select count(*) from student_ue_enrollments where ue_id = any(%s) and student_id = any(%s)", (S1, ids)); n1 = cur.fetchone()[0]
cur.execute("select count(*) from student_ue_enrollments where ue_id = any(%s) and student_id = any(%s)", (S2, ids)); n2 = cur.fetchone()[0]
print(f"inscriptions actuelles : S1={n1} (attendu 120), S2={n2} (attendu 72) ; à ajouter S2 : {42*6-n2} (attendu 180) ; à retirer S1 : {n1}")
if not APPLY: sys.exit("Simulation : rien n'a été écrit.")
cur.execute("select count(*) from subjects s join ecs e on e.id=s.ec_id where e.ue_id = any(%s)", (S1,))
if cur.fetchone()[0]: sys.exit("ARRÊT : des sujets existent sur les UE du S1, pas de retrait.")
cur.execute("select student_id, ue_id from student_ue_enrollments where ue_id = any(%s) and student_id = any(%s)", (S1, ids)); retirees = cur.fetchall()
added = []
try:
    for uid in ids:
        for ue in S2:
            cur.execute("select 1 from student_ue_enrollments where student_id=%s and ue_id=%s", (uid, ue))
            if not cur.fetchone():
                cur.execute("insert into student_ue_enrollments (student_id,ue_id,enrolled_at) values (%s,%s,now() at time zone 'utc')", (uid, ue)); added.append((uid, ue))
    cur.execute("delete from student_ue_enrollments where ue_id = any(%s) and student_id = any(%s)", (S1, ids))
    cur.execute("select count(*) from student_ue_enrollments where ue_id = any(%s)", (S2,)); assert cur.fetchone()[0] == 252
    cur.execute("select count(*) from student_ue_enrollments where ue_id = any(%s)", (S1,)); assert cur.fetchone()[0] == 0
    conn.commit()
except Exception as ex:
    conn.rollback(); sys.exit(f"ANNULÉ : {ex}")
os.makedirs('backups', exist_ok=True)
p = f"backups/rattrapage_m1_mbda_s2_{datetime.datetime.utcnow():%Y%m%d_%H%M%S}.json"
json.dump({'ajoutees': added, 'retirees': retirees}, open(p, 'w'))
print(f"OK : {len(added)} inscriptions S2 ajoutées, {len(retirees)} inscriptions S1 retirées. Retour arrière : {p}")
