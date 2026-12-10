#!/usr/bin/env python
"""Import des 12 auditeurs Master 2 Finance Comptabilité (Promo 7), Semestre 3 — demande de Hassimiou Diallo du 10/12/2026, mot de passe « passer ».
Formation 183 M2-MFC (pôle SEJA), Semestre 3 (id 353). ECs demandés → UE (accès = inscription à l'UE) :
  Normes IFRS (3643) + Comptabilité des assurances (3644) → UE 1498 MGFC533
  Droit des entreprises en difficulté (3646)              → UE 1499 MGFC534
  Modèles d'organisation et CG (3648) + Choix stratégiques (3649) → UE 1500 MGFC535
Les UE MGFC531 (Outils financiers) et MGFC532 (Finance 3) ne sont PAS demandées : pas d'inscription.

    python scripts/import_auditeurs_m2_mfc_s3.py            # simulation (lecture seule)
    python scripts/import_auditeurs_m2_mfc_s3.py --apply    # écrit (une seule transaction)

Comptes marqués created_via='import_m2mfc_s3' (retour arrière : supprimer ces comptes et leurs inscriptions). Compte déjà existant (même e-mail) : jamais modifié,
inscrit aux UE seulement s'il est STUDENT. Identifiant = e-mail institutionnel."""
import os, sys, json, datetime
sys.path.insert(0, os.getcwd())
from dotenv import load_dotenv
load_dotenv('.env')
import bcrypt, psycopg2

APPLY = '--apply' in sys.argv
FORMATION_ID, FORMATION_CODE, SEMESTER_ID = 183, 'M2-MFC', 353
UES = {1498: 'MGFC533', 1499: 'MGFC534', 1500: 'MGFC535'}
ECS = {3643: ('MGFC5332', 1498), 3644: ('MGFC5333', 1498), 3646: ('MGFC5342', 1499), 3648: ('MGFC5351', 1500), 3649: ('MGFC5352', 1500)}
PASSWORD = 'passer'
ROWS = [  # (prénoms, NOM, e-mail institutionnel) — fichier collé par l'utilisateur (12 lignes)
 ('Ramatoulaye', 'SY', 'ramatoulaye.sy5@unchk.edu.sn'),
 ('ALICE NGONE', 'THIAW', 'alicengone.thiaw@unchk.edu.sn'),
 ('Cheikh Abdou Khadre Lambaré', 'BADIANE', 'cheikhabdoukhadrelambare.badiane@unchk.edu.sn'),
 ('Awa cheikh', 'DAFFE', 'awacheikh.daffe1@unchk.edu.sn'),
 ('Ousmane', 'FALL', 'ousmane.fall21@unchk.edu.sn'),
 ('durnel stephen', 'OKANA', 'durnelstephen.okana@unchk.edu.sn'),
 ('Oumar Sarr', 'DIOP', 'oumarsarr.diop@unchk.edu.sn'),
 ('IBRAHIMA COLY SAMB', 'DIONE', 'ibrahimacolysamb.dione@unchk.edu.sn'),
 ('Serigne Falilou', 'DIAW', 'serignefalilou.diaw@unchk.edu.sn'),
 ('DJIBRIL', 'SENGHOR', 'djibril.senghor1@unchk.edu.sn'),
 ('Sada', 'DIALLO', 'sada.diallo@unchk.edu.sn'),
 ('Gado Alfred', 'YOTTO', 'gadoalfred.yotto@unchk.edu.sn'),
]
ROWS = [(p.title() if (p.isupper() or p.islower() or ' ' in p) else p, n, m) for p, n, m in ROWS]   # prénoms en casse normale
assert len(ROWS) == 12 and len({r[2].lower() for r in ROWS}) == 12 and all(r[2].endswith('@unchk.edu.sn') for r in ROWS)
conn = psycopg2.connect((os.environ.get('DATABASE_URL') or os.environ['SQLALCHEMY_DATABASE_URI']).replace('postgresql+psycopg2', 'postgresql'))
cur = conn.cursor()
cur.execute("select id, code from formations where id=%s", (FORMATION_ID,)); f = cur.fetchone()
if not f or f[1] != FORMATION_CODE: sys.exit(f"ARRÊT : la formation {FORMATION_ID} n'est pas {FORMATION_CODE} ({f})")
for ue_id, ue_code in UES.items():
    cur.execute("select u.code, u.semester_id, s.formation_id from ues u join semesters s on s.id=u.semester_id where u.id=%s", (ue_id,)); u = cur.fetchone()
    if not u or u[0] != ue_code or u[1] != SEMESTER_ID or u[2] != FORMATION_ID: sys.exit(f"ARRÊT : l'UE {ue_id} n'est pas {ue_code} du semestre {SEMESTER_ID} de {FORMATION_CODE} ({u})")
for ec_id, (ec_code, ue_id) in ECS.items():
    cur.execute("select code, ue_id from ecs where id=%s", (ec_id,)); e = cur.fetchone()
    if not e or e[0] != ec_code or e[1] != ue_id: sys.exit(f"ARRÊT : l'EC {ec_id} n'est pas {ec_code} de l'UE {ue_id} ({e})")
cur.execute("select id, lower(email), role from users where lower(email) = any(%s)", ([r[2].lower() for r in ROWS],))
exist = {r[1]: r for r in cur.fetchall()}
new = [r for r in ROWS if r[2].lower() not in exist]
before = {}
for ue_id in UES:
    cur.execute("select count(*) from student_ue_enrollments where ue_id=%s", (ue_id,)); before[ue_id] = cur.fetchone()[0]
cur.execute("select distinct niveau from users where formation_id in (select id from formations where code like 'M2-%') and role='STUDENT'"); niv = [x[0] for x in cur.fetchall()]
print(f"{FORMATION_CODE} semestre 3 → UE {sorted(UES.values())} ; inscrits actuels {before} ; niveaux M2 existants {niv}")
print(f"  {len(new)} comptes à créer ; {len(exist)} déjà existants : {[(v[1], v[2]) for v in exist.values()]}")
for pre, nom, mail in ROWS:
    cur.execute("select email, role from users where lower(full_name) in (lower(%s), lower(%s)) and lower(email)<>lower(%s)", (f"{pre} {nom}", f"{nom} {pre}", mail))
    for h in cur.fetchall(): print("  HOMONYME", f"{pre} {nom}", '->', h)
print("  noms retenus :", [f"{p} {n}" for p, n, _ in ROWS])
if not APPLY: sys.exit("Simulation : rien n'a été écrit.")
h = bcrypt.hashpw(PASSWORD.encode(), bcrypt.gensalt(rounds=10)).decode()
assert bcrypt.checkpw(PASSWORD.encode(), h.encode())
ids, enrolled = [], 0
def enrol(uid):
    global enrolled
    for ue_id in UES:
        cur.execute("select 1 from student_ue_enrollments where student_id=%s and ue_id=%s", (uid, ue_id))
        if not cur.fetchone():
            cur.execute("insert into student_ue_enrollments (student_id,ue_id,enrolled_at) values (%s,%s,now() at time zone 'utc')", (uid, ue_id)); enrolled += 1
try:
    for pre, nom, mail in new:
        cur.execute("""insert into users (email,password_hash,full_name,role,niveau,is_active,email_verified,has_email,formation_id,created_via,created_at)
                       values (%s,%s,%s,'STUDENT','M2',true,true,true,%s,'import_m2mfc_s3',now() at time zone 'utc') returning id""",
                    (mail, h, f"{pre} {nom}", FORMATION_ID))
        uid = cur.fetchone()[0]; ids.append(uid); enrol(uid)
    for v in exist.values():
        if v[2] == 'STUDENT': enrol(v[0])
    for ue_id in UES:
        cur.execute("select count(*) from student_ue_enrollments where ue_id=%s", (ue_id,)); assert cur.fetchone()[0] >= before[ue_id]
    assert enrolled >= 3 * len(new)
    conn.commit()
except Exception as ex:
    conn.rollback(); sys.exit(f"ANNULÉ : {ex}")
os.makedirs('backups', exist_ok=True)
p = f"backups/import_m2mfc_s3_{datetime.datetime.utcnow():%Y%m%d_%H%M%S}.json"
json.dump({'user_ids': ids, 'created_via': 'import_m2mfc_s3', 'ue_ids': list(UES)}, open(p, 'w'))
print(f"OK : {len(ids)} comptes créés, {enrolled} inscriptions (3 UE). Identifiants : {p}")
