#!/usr/bin/env python
"""Formation CEI du 22/12/2026 (PER du Pôle STN) : enrôlement dans le Pôle de Test + UE/EC de test pour la journée.
 - un enseignant déjà PROFESSOR n'est JAMAIS modifié (seulement rattaché comme responsable des EC de test) ;
 - un compte d'un autre rôle (ex. SURVEILLANT) n'est JAMAIS modifié : listé, décision à prendre ;
 - un compte absent est créé PROFESSOR, mot de passe « passer », aucun e-mail envoyé ;
 - UE « TST122 » (+ 4 EC) créée dans L1-TEST S2 en copiant les valeurs de TST121 / TST1111 (idempotent).

    python scripts/formation_22dec.py            # simulation (lecture seule)
    python scripts/formation_22dec.py --apply    # écrit (une seule transaction) + sauvegarde JSON"""
import os, sys, json, datetime
sys.path.insert(0, os.getcwd())
from dotenv import load_dotenv
load_dotenv('.env')
import bcrypt, psycopg2

APPLY = '--apply' in sys.argv
D = 'unchk.edu.sn'
PEOPLE = [  # (prénoms NOM, e-mail)
    ('Christian OUDANG', f'chritian.oudang@{D}'), ('Aboubekr THIAM', f'aboubekr.thiam@{D}'),
    ('Massamba MBAYE', f'massamba1.mbaye@{D}'), ('Moustapha CISSE', f'moustapha1.cisse@{D}'),
    ('Mouhamed LOME', f'mouhamed.lome@{D}'), ('Ousmane SALL', f'ousmane1.sall@{D}'),
    ('Oumy NIASS', f'oumy.niass@{D}'), ('Baidy THIONGANE', f'baidy.thiongane@{D}'),
    ('Guy MBATCHOU', f'guy.mbatchou@{D}'), ('Maurice Djibril FAYE', f'mauricedjibril.faye@{D}'),
    ('Marie Hélène W MBALLO', f'mariehelenewassa.mballo@{D}'), ('Oumar DIOP', f'oumar.diop@{D}'),
    ('Khalifa SYLLA', f'khalifa.sylla@{D}'),
    ('Abou SENE', f'abou1.sene@{D}'), ('Bernard Ousmane SANE', f'bernardousmane.sane@{D}'),
    ('Madiop DIOUF', f'madiop.diouf@{D}'), ('Papa Momar FALL', f'papamomar2.fall@{D}'),
    ('Abdoul Aziz FALL', f'abdoulaziz1.fall@{D}'),
]
UE = ('TST122', 'Formation CEI du 22 décembre (test)')
ECS = [('TST1221', 'Création de sujet et de barème (test)'), ('TST1222', "Planification et lancement d'un examen (test)"),
       ('TST1223', 'Surveillance en direct (test)'), ('TST1224', 'Correction et publication des notes (test)')]
mails = [e.lower() for _, e in PEOPLE]
assert len(PEOPLE) == 18 and len(set(mails)) == 18
conn = psycopg2.connect((os.environ.get('DATABASE_URL') or os.environ['SQLALCHEMY_DATABASE_URI']).replace('postgresql+psycopg2', 'postgresql'))
cur = conn.cursor()

cur.execute("select id, lower(email), full_name, role::text, is_active from users where lower(email) = any(%s)", (mails,))
exist = {r[1]: r for r in cur.fetchall()}
prof, autre, creer = [], [], []
for name, mail in PEOPLE:
    u = exist.get(mail.lower())
    if not u: creer.append((name, mail.lower()))
    elif u[3].upper() == 'PROFESSOR': prof.append(u)
    else: autre.append(u)
print(f"Déjà PROFESSOR : {len(prof)} | rôle différent (NON modifiés) : {len(autre)} | à créer : {len(creer)}")
for u in autre: print(f"  RÔLE DIFFÉRENT : {u[1]} → id {u[0]}, {u[2]}, rôle {u[3]}, actif={u[4]}")
for u in prof:
    if not u[4]: print(f"  INACTIF : {u[1]} (id {u[0]})")
for name, mail in creer:
    cur.execute("select email, role::text from users where lower(full_name)=lower(%s)", (name,))
    for h in cur.fetchall(): print("  HOMONYME", name, '->', h)

cur.execute("select id, semester_id from ues where code=%s", ('TST121',)); tst121 = cur.fetchone()
cur.execute("select id from ecs where code=%s", ('TST1111',)); tst1111 = cur.fetchone()
cur.execute("select id from ues where code=%s", (UE[0],)); ue_exist = cur.fetchone()
cur.execute("select code from ecs where code = any(%s)", ([c for c, _ in ECS],)); ec_exist = {r[0] for r in cur.fetchall()}
cur.execute("select e.id, e.code from ecs e join ues u on u.id=e.ue_id join semesters s on s.id=u.semester_id join formations f on f.id=s.formation_id join poles p on p.id=f.pole_id where p.code='TEST' order by e.id")
test_ecs = cur.fetchall()
print(f"EC du Pôle de Test existants : {len(test_ecs)} ; UE {UE[0]} existe déjà : {bool(ue_exist)} ; EC déjà présents : {sorted(ec_exist)}")
print(f"À créer : UE {UE[0]} + {len([c for c, _ in ECS if c not in ec_exist])} EC ; rattachements responsables prévus : "
      f"{len(prof) + len(creer)} enseignants × {len(test_ecs) + len(ECS)} EC (hors déjà existants)")
if not APPLY: sys.exit("Simulation : rien n'a été écrit.")

def clone(table, src_id, overrides):
    cur.execute("select column_name from information_schema.columns where table_name=%s and column_name<>'id' order by ordinal_position", (table,))
    cols = [r[0] for r in cur.fetchall()]
    sel = ', '.join('%s' if c in overrides else c for c in cols)
    cur.execute(f"insert into {table} ({', '.join(cols)}) select {sel} from {table} where id=%s returning id",
                [overrides[c] for c in cols if c in overrides] + [src_id])
    return cur.fetchone()[0]

h = bcrypt.hashpw(b'passer', bcrypt.gensalt(rounds=10)).decode(); assert bcrypt.checkpw(b'passer', h.encode())
rec = {'users': [], 'ue': None, 'ecs': [], 'assignments': []}
try:
    for name, mail in creer:
        cur.execute("""insert into users (email,password_hash,full_name,role,is_active,email_verified,has_email,created_via,created_at)
                       values (%s,%s,%s,'PROFESSOR',true,true,true,'import_formation_22dec',now() at time zone 'utc') returning id""", (mail, h, name))
        rec['users'].append(cur.fetchone()[0])
    ue_id = ue_exist[0] if ue_exist else clone('ues', tst121[0], {'code': UE[0], 'name': UE[1]})
    if not ue_exist: rec['ue'] = ue_id
    ec_ids = [r[0] for r in test_ecs]
    for code, name in ECS:
        if code in ec_exist: continue
        i = clone('ecs', tst1111[0], {'code': code, 'name': name, 'ue_id': ue_id}); rec['ecs'].append(i); ec_ids.append(i)
    cur.execute("select id from users where lower(email) = any(%s) and role::text='PROFESSOR'", (mails,))
    pids = [r[0] for r in cur.fetchall()]
    for p in pids:
        for e in ec_ids:
            cur.execute("select 1 from ec_assignments where ec_id=%s and professor_id=%s", (e, p))
            if cur.fetchone(): continue
            cur.execute("insert into ec_assignments (ec_id, professor_id, assigned_at, kind) values (%s,%s,now() at time zone 'utc','responsable') returning id", (e, p))
            rec['assignments'].append(cur.fetchone()[0])
    conn.commit()
except Exception as ex:
    conn.rollback(); sys.exit(f"ANNULÉ : {ex}")
os.makedirs('backups', exist_ok=True)
p = f"backups/formation_22dec_{datetime.datetime.utcnow():%Y%m%d_%H%M%S}.json"
json.dump(rec, open(p, 'w'))
print(f"OK : {len(rec['users'])} comptes, UE {rec['ue']}, {len(rec['ecs'])} EC, {len(rec['assignments'])} rattachements. Annulation : {p}")
