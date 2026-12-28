#!/usr/bin/env python
"""Import des auditeurs Master 1 Big Data Analytics (M1-MBDA) — demande de Hassimiou DIALLO du 28/12/2026, mot de passe « passer ».
Formation 214 M1-MBDA (pôle STN). Chaque auditeur est inscrit aux UE de SON semestre (colonne SEMESTRE du fichier) :
  Semestre 1 (id 412) → UE 1734 OMS2101, 1735 DMS2102, 1736 POO2103, 1737 HUM2105
  Semestre 2 (id 413) → UE 1738 OMS2201, 1739 APA2201, 1740 BGA2202, 1741 IBD2203, 1742 EDD2204, 1743 HUM2205
Compte déjà existant (même e-mail) : jamais modifié, inscrit aux UE seulement s'il est STUDENT.

    python scripts/import_auditeurs_m1_mbda.py            # simulation (lecture seule)
    python scripts/import_auditeurs_m1_mbda.py --apply    # écrit (une seule transaction)

Comptes marqués created_via='import_m1_mbda' (retour arrière : supprimer ces comptes et leurs inscriptions)."""
import os, sys, json, datetime
sys.path.insert(0, os.getcwd())
from dotenv import load_dotenv
load_dotenv('.env')
import bcrypt, psycopg2

APPLY = '--apply' in sys.argv
FORMATION_ID, FORMATION_CODE = 214, 'M1-MBDA'
SEM = {1: (412, {1734: 'OMS2101', 1735: 'DMS2102', 1736: 'POO2103', 1737: 'HUM2105'}),
       2: (413, {1738: 'OMS2201', 1739: 'APA2201', 1740: 'BGA2202', 1741: 'IBD2203', 1742: 'EDD2204', 1743: 'HUM2205'})}
PASSWORD = 'passer'
ROWS = [  # (semestre, prénoms, NOM, e-mail) — fichier collé par l'utilisateur
 (1,'Sory Ibrahima','DANSOKHO','soryibrahima.dansokho@unchk.edu.sn'),
 (1,'Marième Dieng','FALL','mariemedieng.fall1@unchk.edu.sn'),
 (1,'Alpha amadou','DIALLO','alphaamadou.diallo2@unchk.edu.sn'),
 (1,'PARA','SOGA','para.soga@unchk.edu.sn'),
 (1,'Libasse','DIOP','libasse.diop1@unchk.edu.sn'),
 (1,'AHMADOU BAMBA','NDIAYE','ahmadoubamba.ndiaye4@unchk.edu.sn'),
 (1,'Ousmane','BA','ousmane.ba49@unchk.edu.sn'),
 (1,'Mor','NDIAYE','mor.ndiaye28@unchk.edu.sn'),
 (1,'Khadim','Diokhane','khadim.diokhane@unchk.edu.sn'),
 (1,'Alassane','Ba','alassane.ba18@unchk.edu.sn'),
 (1,'Pégué Judicaël','OUEDRAOGO','peguejudicael.ouedraogo@unchk.edu.sn'),
 (1,'abou','sow','abou.sow11@unchk.edu.sn'),
 (1,'Kampari Diomède','OUOBA','kamparidiomede.ouoba@unchk.edu.sn'),
 (1,'Mame Cheikh Ibrahima Khalil','SOW','mamecheikhibrahimakhalil.sow@unchk.edu.sn'),
 (1,'Mamadou Aliou','Bah','mamadoualiou.bah1@unchk.edu.sn'),
 (1,'Cheikh','HANE','cheikh.hane1@unchk.edu.sn'),
 (1,'Ramatoulaye','Ndiaye','ramatoulaye.ndiaye21@unchk.edu.sn'),
 (1,'Soda','Ndiaye','soda.ndiaye9@unchk.edu.sn'),
 (1,'Oumou kadija','Goudiaby','oumoukadija.goudiaby@unchk.edu.sn'),
 (1,'Delwendé Serge Lebian Wilfried','NIKIEMA','delwendesergelebianwilfried.nikiema@unchk.edu.sn'),
 (1,'Ornice Benoît','ENIANLOKO HOUSSOU','ornicebenoit.enianlokohoussou@unchk.edu.sn'),
 (1,'Olouwashegun Sylvère','AKAMBI','olouwashegunsylvere.akambi@unchk.edu.sn'),
 (1,'Cheikh','MBENGUE','cheikh.mbengue5@unchk.edu.sn'),
 (1,'Madjitoloum Laokein','AMEDEE NDJIBO','madjitoloumlaokein.amedeendjibo@unchk.edu.sn'),
 (1,'Cira Mamy','SOW','ciramamy.sow1@unchk.edu.sn'),
 (1,'Jacques','Gnibga','jacques.gnibga@unchk.edu.sn'),
 (1,'Esso-Lizam','ASSOTI','essolizam.assoti@unchk.edu.sn'),
 (1,'Jacques','ESWA','jacques.eswa@unchk.edu.sn'),
 (1,'Mouhamed Abdallah','BATHILY','mouhamedabdallah.bathily@unchk.edu.sn'),
 (1,'Papa Ibrahima Sory','Marega','papaibrahimasory.marega@unchk.edu.sn'),
 (2,'Ibrahima','DIALLO','ibrahima.diallo95@unchk.edu.sn'),
 (2,'ousmane','Balde','ousmane.balde17@unchk.edu.sn'),
 (2,'Aliou','Makalou','aliou.makalou@unchk.edu.sn'),
 (2,'Abdou','KARE','abdou.kare1@unchk.edu.sn'),
 (2,'Lamine','KANE','lamine.kane4@unchk.edu.sn'),
 (2,'Moussa','Sarr','moussa.sarr18@unchk.edu.sn'),
 (2,'Saliou Lamane','NGOM','salioulamane.ngom@unchk.edu.sn'),
 (2,'Abdel-aziz Harane','Abounounou','abdelaziz.haraneabounounou@unchk.edu.sn'),
 (2,'Moustapha','SOKHNA','moustapha.sokhna@unchk.edu.sn'),
 (2,'Boubacar','DEME','boubacar.deme1@unchk.edu.sn'),
 (2,'Sonagnon Boris Constantin','DANMITONDE','sonagnonborisconstantin.danmitonde@unchk.edu.sn'),
 (2,'Ganda','Magassa','ganda.magassa1@unchk.edu.sn'),
]
def norm_prenom(p): return p.title() if (p.isupper() or p.islower()) else p
def norm_nom(n): return n.upper()
ROWS = [(s, norm_prenom(p), norm_nom(n), m.strip().lower()) for s, p, n, m in ROWS]
assert len(ROWS) == 42 and sum(1 for r in ROWS if r[0] == 1) == 30 and sum(1 for r in ROWS if r[0] == 2) == 12
assert len({r[3] for r in ROWS}) == 42 and all(r[3].endswith('@unchk.edu.sn') for r in ROWS)
conn = psycopg2.connect((os.environ.get('DATABASE_URL') or os.environ['SQLALCHEMY_DATABASE_URI']).replace('postgresql+psycopg2', 'postgresql'))
cur = conn.cursor()
cur.execute("select id, code from formations where id=%s", (FORMATION_ID,)); f = cur.fetchone()
if not f or f[1] != FORMATION_CODE: sys.exit(f"ARRÊT : la formation {FORMATION_ID} n'est pas {FORMATION_CODE} ({f})")
for s, (sem_id, ues) in SEM.items():
    cur.execute("select formation_id, name from semesters where id=%s", (sem_id,)); r = cur.fetchone()
    if not r or r[0] != FORMATION_ID or r[1] != f'Semestre {s}': sys.exit(f"ARRÊT : le semestre {sem_id} n'est pas le Semestre {s} de {FORMATION_CODE} ({r})")
    for ue_id, code in ues.items():
        cur.execute("select code, semester_id from ues where id=%s", (ue_id,)); u = cur.fetchone()
        if not u or u[0] != code or u[1] != sem_id: sys.exit(f"ARRÊT : l'UE {ue_id} n'est pas {code} du semestre {sem_id} ({u})")
cur.execute("select id, lower(email), role, is_active from users where lower(email)=any(%s)", ([r[3] for r in ROWS],))
exist = {r[1]: r for r in cur.fetchall()}
new = [r for r in ROWS if r[3] not in exist]
print(f"{FORMATION_CODE} : {len(ROWS)} auditeurs (30 S1 + 12 S2) ; {len(new)} comptes à créer ; {len(exist)} déjà existants : {[(v[1], v[2], v[3]) for v in exist.values()]}")
for s, pre, nom, mail in ROWS:
    cur.execute("select email, role from users where lower(full_name) in (lower(%s), lower(%s)) and lower(email)<>lower(%s)", (f"{pre} {nom}", f"{nom} {pre}", mail))
    for h in cur.fetchall(): print("  HOMONYME", f"{pre} {nom}", '->', h)
todo = 0
for s, pre, nom, mail in ROWS:
    uid = exist[mail][0] if mail in exist else None
    for ue_id in SEM[s][1]:
        if uid is None: todo += 1; continue
        cur.execute("select 1 from student_ue_enrollments where student_id=%s and ue_id=%s", (uid, ue_id))
        if not cur.fetchone(): todo += 1
print(f"  inscriptions à ajouter : {todo} (30×4 + 12×6 = 192 si tout est neuf)")
if not APPLY: sys.exit("Simulation : rien n'a été écrit.")
h = bcrypt.hashpw(PASSWORD.encode(), bcrypt.gensalt(rounds=10)).decode()
assert bcrypt.checkpw(PASSWORD.encode(), h.encode())
ids, enrolled = [], []
def enrol(uid, s):
    for ue_id in SEM[s][1]:
        cur.execute("select 1 from student_ue_enrollments where student_id=%s and ue_id=%s", (uid, ue_id))
        if not cur.fetchone():
            cur.execute("insert into student_ue_enrollments (student_id,ue_id,enrolled_at) values (%s,%s,now() at time zone 'utc')", (uid, ue_id)); enrolled.append((uid, ue_id))
try:
    for s, pre, nom, mail in ROWS:
        if mail in exist:
            if exist[mail][2] == 'STUDENT': enrol(exist[mail][0], s)
            continue
        cur.execute("""insert into users (email,password_hash,full_name,role,niveau,is_active,email_verified,has_email,formation_id,created_via,created_at)
                       values (%s,%s,%s,'STUDENT','M1',true,true,true,%s,'import_m1_mbda',now() at time zone 'utc') returning id""",
                    (mail, h, f"{pre} {nom}", FORMATION_ID))
        uid = cur.fetchone()[0]; ids.append(uid); enrol(uid, s)
    assert len(enrolled) >= 4 * sum(1 for r in new if r[0] == 1) + 6 * sum(1 for r in new if r[0] == 2)
    conn.commit()
except Exception as ex:
    conn.rollback(); sys.exit(f"ANNULÉ : {ex}")
os.makedirs('backups', exist_ok=True)
p = f"backups/import_m1_mbda_{datetime.datetime.utcnow():%Y%m%d_%H%M%S}.json"
json.dump({'user_ids': ids, 'created_via': 'import_m1_mbda', 'inscriptions': enrolled}, open(p, 'w'))
print(f"OK : {len(ids)} comptes créés, {len(enrolled)} inscriptions. Retour arrière : {p}")
