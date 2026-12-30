#!/usr/bin/env python
"""Complément d'auditeurs M1-MBDA (Semestre 2, rattrapage) — demande de Hassimiou DIALLO du 29/12/2026, mot de passe « passer ».
Formation 214 M1-MBDA (pôle STN), Semestre 2 (id 413). Les 4 EC demandés se trouvent dans 3 UE (l'inscription se fait à l'UE) :
  Projet Big Data (1IBD2203)                     → UE 1741 IBD2203
  Gestion de projet informatique (2RCE2303)       → UE 1742 EDD2204
  Anglais II (1HUM2205) + Droit, Ethique… (3HUM2205) → UE 1743 HUM2205
Compte déjà existant (même e-mail) : jamais modifié, inscrit aux UE seulement s'il est STUDENT.

    python scripts/import_auditeurs_m1_mbda_s2_complement.py            # simulation (lecture seule)
    python scripts/import_auditeurs_m1_mbda_s2_complement.py --apply    # écrit (une seule transaction)

Comptes marqués created_via='import_m1_mbda_s2' (retour arrière : supprimer ces comptes et leurs inscriptions)."""
import os, sys, json, datetime
sys.path.insert(0, os.getcwd())
from dotenv import load_dotenv
load_dotenv('.env')
import bcrypt, psycopg2

APPLY = '--apply' in sys.argv
FORMATION_ID, FORMATION_CODE, SEM_ID = 214, 'M1-MBDA', 413
UES = {1741: 'IBD2203', 1742: 'EDD2204', 1743: 'HUM2205'}
ECS = {4222: '1IBD2203', 4226: '2RCE2303', 4227: '1HUM2205', 4228: '3HUM2205'}
PASSWORD = 'passer'
ROWS = [  # (prénoms, NOM, e-mail) — liste collée par l'utilisateur
 ('Badara', 'MBAYE', 'badara.mbaye1@unchk.edu.sn'),
 ('Komivi', 'FOOVI', 'komivi.foovi@unchk.edu.sn'),
 ('Ibrahima', 'WADE', 'ibrahima.wade16@unchk.edu.sn'),
 ('Cheikh Ahmet Tidiane', 'BOUSSO', 'cheikhahmettidiane.bousso@unchk.edu.sn'),
 ('Rodrigue', 'TCHAMDJA', 'rodrigue.tchamdja@unchk.edu.sn'),
 ('Papa Mbacke', 'MBENGUE', 'papambacke.mbengue@unchk.edu.sn'),
 ('Papa Alassane', 'SECK', 'papaalassane.seck@unchk.edu.sn'),
 ('Coumba Amidou', 'BA', 'coumbaamidou.ba@unchk.edu.sn'),
 ('Ibrahima', 'DIOP', 'ibrahima.diop74@unchk.edu.sn'),
 ('Ousmane', 'DIOUF', 'ousmane.diouf55@unchk.edu.sn'),
]
ROWS = [(p, n, m.strip().lower()) for p, n, m in ROWS]
assert len(ROWS) == 10 and len({r[2] for r in ROWS}) == 10 and all(r[2].endswith('@unchk.edu.sn') for r in ROWS)
conn = psycopg2.connect((os.environ.get('DATABASE_URL') or os.environ['SQLALCHEMY_DATABASE_URI']).replace('postgresql+psycopg2', 'postgresql'))
cur = conn.cursor()
cur.execute("select id, code from formations where id=%s", (FORMATION_ID,)); f = cur.fetchone()
if not f or f[1] != FORMATION_CODE: sys.exit(f"ARRÊT : la formation {FORMATION_ID} n'est pas {FORMATION_CODE} ({f})")
cur.execute("select formation_id, name from semesters where id=%s", (SEM_ID,)); r = cur.fetchone()
if not r or r[0] != FORMATION_ID or r[1] != 'Semestre 2': sys.exit(f"ARRÊT : le semestre {SEM_ID} n'est pas le Semestre 2 de {FORMATION_CODE} ({r})")
for ue_id, code in UES.items():
    cur.execute("select code, semester_id from ues where id=%s", (ue_id,)); u = cur.fetchone()
    if not u or u[0] != code or u[1] != SEM_ID: sys.exit(f"ARRÊT : l'UE {ue_id} n'est pas {code} du semestre {SEM_ID} ({u})")
for ec_id, code in ECS.items():
    cur.execute("select code, ue_id from ecs where id=%s", (ec_id,)); e = cur.fetchone()
    if not e or e[0] != code or e[1] not in UES: sys.exit(f"ARRÊT : l'EC {ec_id} n'est pas {code} d'une UE visée ({e})")
cur.execute("select id, lower(email), role, is_active from users where lower(email)=any(%s)", ([r[2] for r in ROWS],))
exist = {r[1]: r for r in cur.fetchall()}
new = [r for r in ROWS if r[2] not in exist]
print(f"{FORMATION_CODE} S2 : {len(ROWS)} auditeurs ; {len(new)} comptes à créer ; {len(exist)} déjà existants : {[(v[1], v[2], v[3]) for v in exist.values()]}")
for pre, nom, mail in ROWS:
    cur.execute("select email, role from users where lower(full_name) in (lower(%s), lower(%s)) and lower(email)<>lower(%s)", (f"{pre} {nom}", f"{nom} {pre}", mail))
    for h in cur.fetchall(): print("  HOMONYME", f"{pre} {nom}", '->', h)
todo = 0
for pre, nom, mail in ROWS:
    uid = exist[mail][0] if mail in exist else None
    for ue_id in UES:
        if uid is None: todo += 1; continue
        cur.execute("select 1 from student_ue_enrollments where student_id=%s and ue_id=%s", (uid, ue_id))
        if not cur.fetchone(): todo += 1
print(f"  inscriptions à ajouter : {todo} (10×3 = 30 si tout est neuf)")
if not APPLY: sys.exit("Simulation : rien n'a été écrit.")
h = bcrypt.hashpw(PASSWORD.encode(), bcrypt.gensalt(rounds=10)).decode()
assert bcrypt.checkpw(PASSWORD.encode(), h.encode())
ids, enrolled = [], []
def enrol(uid):
    for ue_id in UES:
        cur.execute("select 1 from student_ue_enrollments where student_id=%s and ue_id=%s", (uid, ue_id))
        if not cur.fetchone():
            cur.execute("insert into student_ue_enrollments (student_id,ue_id,enrolled_at) values (%s,%s,now() at time zone 'utc')", (uid, ue_id)); enrolled.append((uid, ue_id))
try:
    for pre, nom, mail in ROWS:
        if mail in exist:
            if exist[mail][2] == 'STUDENT': enrol(exist[mail][0])
            continue
        cur.execute("""insert into users (email,password_hash,full_name,role,niveau,is_active,email_verified,has_email,formation_id,created_via,created_at)
                       values (%s,%s,%s,'STUDENT','M1',true,true,true,%s,'import_m1_mbda_s2',now() at time zone 'utc') returning id""",
                    (mail, h, f"{pre} {nom}", FORMATION_ID))
        uid = cur.fetchone()[0]; ids.append(uid); enrol(uid)
    assert len(enrolled) >= 3 * len(new)
    conn.commit()
except Exception as ex:
    conn.rollback(); sys.exit(f"ANNULÉ : {ex}")
os.makedirs('backups', exist_ok=True)
p = f"backups/import_m1_mbda_s2_{datetime.datetime.utcnow():%Y%m%d_%H%M%S}.json"
json.dump({'user_ids': ids, 'created_via': 'import_m1_mbda_s2', 'inscriptions': enrolled}, open(p, 'w'))
print(f"OK : {len(ids)} comptes créés, {len(enrolled)} inscriptions. Retour arrière : {p}")
