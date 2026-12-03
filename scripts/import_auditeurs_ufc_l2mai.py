#!/usr/bin/env python
"""Import des 15 auditeurs UFC de la Licence 2 MAI (demande de Hassimiou Diallo du 03/12/2026), mot de passe « passer ».
Examen 256 « Analyse III UFC » le 05/12/2026 : EC 3078 MAI2311 « Analyse III », UE 1275 MAI231, formation 158 L2-MAI.

    python scripts/import_auditeurs_ufc_l2mai.py            # simulation
    python scripts/import_auditeurs_ufc_l2mai.py --apply    # écrit (une seule transaction)

Comptes marqués created_via='import_ufc' (retour arrière : supprimer ces comptes et leurs inscriptions). Inscrits à l'UE de l'EC demandée (MAI231) SEULEMENT
(l'accès à l'examen = inscription à l'UE). Un compte déjà existant (même e-mail) n'est ni modifié ni inscrit : il est seulement signalé."""
import os, sys, json, datetime
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), '.env'))
import bcrypt, psycopg2

APPLY = '--apply' in sys.argv
FORMATION_ID, FORMATION_CODE = 158, 'L2-MAI'
UE_ID, UE_CODE = 1275, 'MAI231'
EC_ID, EC_CODE, EC_NAME = 3078, 'MAI2311', 'Analyse III'
EXAM_ID = 256
PASSWORD = 'passer'
ROWS = [  # (prénoms, NOM, e-mail institutionnel) — lus sur la capture du fichier de l'UFC (15 lignes)
 ('Ismaila', 'CISS', 'ismaila.ciss2@unchk.edu.sn'), ('Adama', 'NIANG', 'adama.niang19@unchk.edu.sn'),
 ('Ababacar Sidikou', 'SANE', 'ababacarsidikou.sane@unchk.edu.sn'), ('Mbayang', 'WADE', 'mbayang.wade1@unchk.edu.sn'),
 ('Allé', 'DIOKH', 'alle.diokh@unchk.edu.sn'), ('Abdoul Aziz', 'BÉYE', 'abdoulaziz.beye1@unchk.edu.sn'),
 ('Adama', 'DIAW', 'adama.diaw10@unchk.edu.sn'), ('Youssouf', 'FAYE', 'youssouf.faye1@unchk.edu.sn'),
 ('Binetou', 'GUEYE', 'binetou.gueye10@unchk.edu.sn'), ('Mouhamadou', 'DIAITÉ', 'mouhamadou.diaite2@unchk.edu.sn'),
 ('Hervé Camille Paul', 'NDIAYE', 'hervecamillepaul.ndiaye@unchk.edu.sn'), ('Mamadou Lamine', 'GASSAMA', 'mamadoulamine.gassama3@unchk.edu.sn'),
 ('Samba', 'MASSALY', 'samba.massaly@unchk.edu.sn'), ('Adama', 'FAYE', 'adama.faye66@unchk.edu.sn'),
 ('Moustapha', 'FAYE', 'moustapha.faye30@unchk.edu.sn'),
]
assert len(ROWS) == 15 and len({r[2] for r in ROWS}) == 15 and all(r[2].endswith('@unchk.edu.sn') for r in ROWS)
conn = psycopg2.connect(os.environ['DATABASE_URL'].replace('postgresql+psycopg2', 'postgresql'))
cur = conn.cursor()
cur.execute("select f.id, f.code from formations f where f.id=%s", (FORMATION_ID,)); f = cur.fetchone()
if not f or f[1] != FORMATION_CODE:
    sys.exit(f"ARRÊT : la formation {FORMATION_ID} n'est pas {FORMATION_CODE} ({f})")
cur.execute("select u.id, u.code, s.formation_id from ues u join semesters s on s.id=u.semester_id where u.id=%s", (UE_ID,)); u = cur.fetchone()
if not u or u[1] != UE_CODE or u[2] != FORMATION_ID:
    sys.exit(f"ARRÊT : l'UE {UE_ID} n'est pas {UE_CODE} de la formation {FORMATION_ID} ({u})")
cur.execute("select id, code, name, ue_id from ecs where id=%s", (EC_ID,)); e = cur.fetchone()
if not e or e[1] != EC_CODE or e[2] != EC_NAME or e[3] != UE_ID:
    sys.exit(f"ARRÊT : l'EC {EC_ID} n'est pas « {EC_NAME} » ({EC_CODE}) de l'UE {UE_ID} ({e})")
cur.execute("select o.id, sb.ec_id from online_exams o join subjects sb on sb.id=o.subject_id where o.id=%s", (EXAM_ID,)); x = cur.fetchone()
if not x or x[1] != EC_ID:
    sys.exit(f"ARRÊT : l'examen {EXAM_ID} n'est pas rattaché à l'EC {EC_ID} ({x})")
cur.execute("select lower(email) from users where lower(email) = any(%s)", ([r[2].lower() for r in ROWS],))
exist = {r[0] for r in cur.fetchall()}
new = [r for r in ROWS if r[2].lower() not in exist]
print(f"{FORMATION_CODE} → UE {UE_CODE} (id {UE_ID}) → EC {EC_CODE} « {EC_NAME} » → examen {EXAM_ID} : {len(new)} comptes à créer, {len(exist)} déjà existants {sorted(exist)}")
if not APPLY:
    for r in new[:3]: print("  ex.", f"{r[0]} {r[1]}", r[2])
    sys.exit("Simulation : rien n'a été écrit.")
h = bcrypt.hashpw(PASSWORD.encode(), bcrypt.gensalt(rounds=10)).decode()
assert bcrypt.checkpw(PASSWORD.encode(), h.encode())
ids = []
try:
    for pre, nom, mail in new:
        cur.execute("""insert into users (email,password_hash,full_name,role,niveau,is_active,email_verified,has_email,formation_id,created_via,created_at)
                       values (%s,%s,%s,'STUDENT','L2',true,true,true,%s,'import_ufc',now() at time zone 'utc') returning id""",
                    (mail, h, f"{pre} {nom}", FORMATION_ID))
        uid = cur.fetchone()[0]; ids.append(uid)
        cur.execute("insert into student_ue_enrollments (student_id,ue_id,enrolled_at) values (%s,%s,now() at time zone 'utc')", (uid, UE_ID))
    cur.execute("select count(*) from student_ue_enrollments where ue_id=%s", (UE_ID,)); assert cur.fetchone()[0] == len(new)       # l'UE ne contenait personne : exactement les nouveaux
    cur.execute("select count(*) from student_ue_enrollments where student_id = any(%s)", (ids,)); assert cur.fetchone()[0] == len(new)
    conn.commit()
except Exception as ex:
    conn.rollback(); sys.exit(f"ANNULÉ : {ex}")
os.makedirs('backups', exist_ok=True)
p = f"backups/import_ufc_l2mai_{datetime.datetime.utcnow():%Y%m%d_%H%M%S}.json"
json.dump({'user_ids': ids, 'created_via': 'import_ufc', 'ue_id': UE_ID}, open(p, 'w'))
print(f"OK : {len(ids)} comptes créés, {len(ids)} inscriptions. Liste des identifiants : {p}")
