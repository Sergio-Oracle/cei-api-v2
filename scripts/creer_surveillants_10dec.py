#!/usr/bin/env python
"""Enrôlement de 11 surveillants (suite de la liste de Hassimiou DIALLO, 10/12/2026) : comptes SURVEILLANT, mot de passe « passer ».
Aucun e-mail ni notification, aucun groupe ni rattachement à un examen (fait ensuite à la main). Identifiant = l'adresse fournie
(institutionnelle ou personnelle, en minuscules). Un compte déjà existant n'est JAMAIS modifié (son rôle reste celui qu'il a).

    python scripts/creer_surveillants_10dec.py            # simulation (lecture seule)
    python scripts/creer_surveillants_10dec.py --apply    # écrit (une seule transaction)"""
import os, sys, json, datetime
sys.path.insert(0, os.getcwd())
from dotenv import load_dotenv
load_dotenv('.env')
import bcrypt, psycopg2

APPLY = '--apply' in sys.argv
PEOPLE = [  # (prénoms NOM, e-mail)
    ('Dior DIOP', 'adjadior03@gmail.com'),
    ('Khar NDIAYE', 'kharndiaye221@gmail.com'),
    ('Aly Samba GUEYE', 'sambaaly1993@gmail.com'),
    ('Mouhamadou Moustapha SARR', 'mouhamadoumoustapha.sarr@unchk.edu.sn'),
    ('Mariam Mamadou WANE', 'mariamm.wane@unchk.edu.sn'),
    ('Mouhamadou Dabo DIOUF', 'mouhammadoudabo.diouf@unchk.edu.sn'),
    ('Cheikhou KASSE', 'cheikhoukass.kasse@gmail.com'),
    ('Moustapha NDIAYE', 'mustafeuh123@gmail.com'),
    ('Mamadou Lamine NDIAYE', 'mamadoulamine057@gmail.com'),
    ('Oumoul Khairy NDIAYE', 'oumoulkhairyndiaye1@gmail.com'),
    ('Fatimata Amadou BA', 'fatimataamba@gmail.com'),
]
mails = [e.lower() for _, e in PEOPLE]
assert len(PEOPLE) == 11 and len(set(mails)) == 11
conn = psycopg2.connect((os.environ.get('DATABASE_URL') or os.environ['SQLALCHEMY_DATABASE_URI']).replace('postgresql+psycopg2', 'postgresql'))
cur = conn.cursor()
cur.execute("select id, email, full_name, role, is_active from users where lower(email) = any(%s)", (mails,))
exist = cur.fetchall()
for u in exist: print(f"  DÉJÀ PRÉSENT : {u[1]} → id {u[0]}, {u[2]}, rôle {u[3]}, actif={u[4]}")
cur.execute("select role, count(*) from users where role::text ilike 'SURVEILLANT' group by role"); print("rôle surveillant en base :", cur.fetchall())
cur.execute("select email, email_verified, has_email, created_via from users where role::text ilike 'SURVEILLANT' order by id desc limit 1"); print("modèle :", cur.fetchone())
for name, mail in PEOPLE:
    cur.execute("select email, role from users where lower(full_name)=lower(%s) and lower(email)<>%s", (name, mail.lower()))
    for h in cur.fetchall(): print("  HOMONYME", name, '->', h)
present = {u[1].lower() for u in exist}
todo = [(n, e) for n, e in PEOPLE if e.lower() not in present]
print(f"À créer : {len(todo)} comptes SURVEILLANT ; déjà présents (non modifiés) : {len(present)}")
if not APPLY: sys.exit("Simulation : rien n'a été écrit.")
h = bcrypt.hashpw(b'passer', bcrypt.gensalt(rounds=10)).decode(); assert bcrypt.checkpw(b'passer', h.encode())
ids = []
try:
    for name, mail in todo:
        cur.execute("""insert into users (email,password_hash,full_name,role,is_active,email_verified,has_email,created_via,created_at)
                       values (%s,%s,%s,'SURVEILLANT',true,true,true,'import_surveillants_10dec',now() at time zone 'utc') returning id""", (mail.lower(), h, name))
        ids.append(cur.fetchone()[0])
    conn.commit()
except Exception as ex:
    conn.rollback(); sys.exit(f"ANNULÉ : {ex}")
os.makedirs('backups', exist_ok=True)
p = f"backups/surveillants_10dec_{datetime.datetime.utcnow():%Y%m%d_%H%M%S}.json"
json.dump({'user_ids': ids, 'emails': [e.lower() for _, e in todo]}, open(p, 'w'))
print(f"OK : {len(ids)} comptes créés {ids}. Identifiants : {p}")
