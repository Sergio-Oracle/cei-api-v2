#!/usr/bin/env python
"""Import des 16 étudiants M1-MMCS (Promo 9, fichier DITSI/Dr Mouhamed LOME du 08/12/2026), mot de passe « passer ».
Session d'examen blanc : EC 3149 MMCS4112 « Equations différentielles et algorithme sur les matricielles »,
UE 1308 MMCS411 « Méthodes Numériques », formation 161 M1-MMCS (pôle STN).

    python scripts/import_etudiants_m1_mmcs_p9.py            # simulation (lecture seule)
    python scripts/import_etudiants_m1_mmcs_p9.py --apply    # écrit (une seule transaction)

Comptes marqués created_via='import_mmcs_p9' (retour arrière : supprimer ces comptes et leurs inscriptions). Inscrits à l'UE de l'EC (MMCS411)
SEULEMENT (accès à l'examen = inscription à l'UE). Un compte déjà existant (même e-mail) n'est ni modifié ni créé : il est inscrit à l'UE
seulement s'il est déjà STUDENT, sinon seulement signalé. Identifiant = e-mail institutionnel."""
import os, sys, json, datetime
sys.path.insert(0, os.getcwd())
from dotenv import load_dotenv
load_dotenv('.env')
import bcrypt, psycopg2

APPLY = '--apply' in sys.argv
FORMATION_ID, FORMATION_CODE = 161, 'M1-MMCS'
UE_ID, UE_CODE = 1308, 'MMCS411'
EC_ID, EC_CODE = 3149, 'MMCS4112'
PASSWORD = 'passer'
ROWS = [  # (prénoms, NOM, e-mail institutionnel, e-mail personnel) — fichier collé par l'utilisateur (16 lignes)
 ('Sokhna Asta Walo', 'NDIAYE', 'sokhnaastawalo.ndiaye@unchk.edu.sn', 'astafalilou@gmail.com'),
 ('Abdou', 'SOW', 'abdou.sow3@unchk.edu.sn', 'abdou.sow3@unchk.edu.sn'),
 ('Adama', 'GUEYE', 'adama.gueye22@unchk.edu.sn', 'gueyeadama15062003@gmail.com'),
 ('Mamadou Moustapha', 'NIANG', 'mamadoumoustapha.niang@unchk.edu.sn', 'niasap22@gmail.com'),
 ('Mouhamed', 'MAR', 'mouhamed.mar@unchk.edu.sn', 'marmouhamed96@gmail.com'),
 ('Fatou', 'LAKHONE', 'fatou.lakhone@unchk.edu.sn', 'fatou.lakhone99@gmail.com'),
 ('Moda', 'CISSE', 'moda.cisse@unchk.edu.sn', 'moda.cisse10@gmail.com'),
 ('Dethié', 'DIOUF', 'dethie.diouf1@unchk.edu.sn', 'dioufdethie438@gmail.com'),
 ('Mouhamadou Moustapha', 'DIENE', 'mouhamadoumoustapha.diene1@unchk.edu.sn', 'ogtapha47@gmail.com'),
 ('Nouhou', 'KONARE', 'nouhou.konare@unchk.edu.sn', 'nouhouko968@gmail.com'),
 ('Code', 'MBENGUE', 'code.mbengue1@unchk.edu.sn', 'mbenguecode53@gmail.com'),
 ('Aliou', 'SOW', 'aliou.sow24@unchk.edu.sn', 'aliousow7468@gmail.com'),
 ('Amadou', 'FALL', 'amadou.fall13@unchk.edu.sn', 'amadoufall1303@gmail.com'),
 ('Ibrahima', 'GUEYE', 'ibrahima.gueye56@unchk.edu.sn', 'gueyeive123@gmail.com'),
 ('Mariama', 'DIALLO', 'mariama.diallo69@unchk.edu.sn', 'mariadiallo78130@gmail.com'),
 ('Ndèye Maleine', 'SARR', 'ndeyemaleine.sarr@unchk.edu.sn', 'sarrmado52@gmail.com'),
]
assert len(ROWS) == 16 and len({r[2].lower() for r in ROWS}) == 16 and all(r[2].endswith('@unchk.edu.sn') for r in ROWS)
conn = psycopg2.connect((os.environ.get('DATABASE_URL') or os.environ['SQLALCHEMY_DATABASE_URI']).replace('postgresql+psycopg2', 'postgresql'))
cur = conn.cursor()
cur.execute("select id, code from formations where id=%s", (FORMATION_ID,)); f = cur.fetchone()
if not f or f[1] != FORMATION_CODE: sys.exit(f"ARRÊT : la formation {FORMATION_ID} n'est pas {FORMATION_CODE} ({f})")
cur.execute("select u.id, u.code, s.formation_id from ues u join semesters s on s.id=u.semester_id where u.id=%s", (UE_ID,)); u = cur.fetchone()
if not u or u[1] != UE_CODE or u[2] != FORMATION_ID: sys.exit(f"ARRÊT : l'UE {UE_ID} n'est pas {UE_CODE} de la formation {FORMATION_ID} ({u})")
cur.execute("select id, code, ue_id from ecs where id=%s", (EC_ID,)); e = cur.fetchone()
if not e or e[1] != EC_CODE or e[2] != UE_ID: sys.exit(f"ARRÊT : l'EC {EC_ID} n'est pas {EC_CODE} de l'UE {UE_ID} ({e})")
cur.execute("select id, lower(email), role, formation_id, is_active from users where lower(email) = any(%s)", ([r[2].lower() for r in ROWS],))
exist = {r[1]: r for r in cur.fetchall()}
new = [r for r in ROWS if r[2].lower() not in exist]
cur.execute("select count(*) from student_ue_enrollments where ue_id=%s", (UE_ID,)); n_ue = cur.fetchone()[0]
cur.execute("select distinct niveau from users where formation_id in (select id from formations where code like 'M1-%') and role='STUDENT'"); niv = [x[0] for x in cur.fetchall()]
print(f"{FORMATION_CODE} → UE {UE_CODE} (id {UE_ID}) → EC {EC_CODE} (id {EC_ID})")
print(f"  UE : {n_ue} inscrits actuellement ; valeurs de niveau des M1 existants : {niv}")
print(f"  {len(new)} comptes à créer ; {len(exist)} déjà existants : {[(v[1], v[2], v[3]) for v in exist.values()]}")
# homonymes (même prénom+nom, autre e-mail) : signalés, jamais fusionnés
for pre, nom, mail, perso in ROWS:
    cur.execute("select email, role from users where lower(full_name) in (lower(%s), lower(%s)) and lower(email)<>lower(%s)", (f"{pre} {nom}", f"{nom} {pre}", mail))
    for h in cur.fetchall(): print("  HOMONYME", f"{pre} {nom}", '->', h)
if not APPLY: sys.exit("Simulation : rien n'a été écrit.")
h = bcrypt.hashpw(PASSWORD.encode(), bcrypt.gensalt(rounds=10)).decode()
assert bcrypt.checkpw(PASSWORD.encode(), h.encode())
NIVEAU = os.environ.get('NIVEAU_M1', 'M1')
ids, enrolled = [], 0
try:
    for pre, nom, mail, perso in new:
        cur.execute("""insert into users (email,password_hash,full_name,role,niveau,is_active,email_verified,has_email,formation_id,created_via,created_at)
                       values (%s,%s,%s,'STUDENT',%s,true,true,true,%s,'import_mmcs_p9',now() at time zone 'utc') returning id""",
                    (mail, h, f"{pre} {nom}", NIVEAU, FORMATION_ID))
        uid = cur.fetchone()[0]; ids.append(uid)
        cur.execute("insert into student_ue_enrollments (student_id,ue_id,enrolled_at) values (%s,%s,now() at time zone 'utc')", (uid, UE_ID)); enrolled += 1
    for v in exist.values():   # compte déjà présent : jamais modifié ; inscrit à l'UE seulement s'il est étudiant et pas déjà inscrit
        if v[2] == 'STUDENT':
            cur.execute("select 1 from student_ue_enrollments where student_id=%s and ue_id=%s", (v[0], UE_ID))
            if not cur.fetchone():
                cur.execute("insert into student_ue_enrollments (student_id,ue_id,enrolled_at) values (%s,%s,now() at time zone 'utc')", (v[0], UE_ID)); enrolled += 1
    cur.execute("select count(*) from student_ue_enrollments where ue_id=%s", (UE_ID,)); assert cur.fetchone()[0] == n_ue + enrolled
    conn.commit()
except Exception as ex:
    conn.rollback(); sys.exit(f"ANNULÉ : {ex}")
os.makedirs('backups', exist_ok=True)
p = f"backups/import_mmcs_p9_{datetime.datetime.utcnow():%Y%m%d_%H%M%S}.json"
json.dump({'user_ids': ids, 'created_via': 'import_mmcs_p9', 'ue_id': UE_ID}, open(p, 'w'))
print(f"OK : {len(ids)} comptes créés, {enrolled} inscriptions à l'UE {UE_CODE}. Identifiants : {p}")
