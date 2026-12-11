"""Crée le sujet « Examen TEST P9S1 master MCS » (EC MMCS4112) à partir de contenu+barème déjà normalisés.
Simulation par défaut ; --apply pour écrire. Le contenu est lu sur l'entrée standard (JSON {content, rubric})."""
import os, sys, json
sys.path.insert(0, os.getcwd())
from dotenv import load_dotenv; load_dotenv('.env')
import psycopg2
APPLY = '--apply' in sys.argv
EC_ID, CREATOR_ID = 3149, 99
TITLE = 'Examen TEST P9S1 master MCS — Équations différentielles et algorithmes sur les matriciels'
payload = json.loads(sys.stdin.read())
c = psycopg2.connect(os.environ['DATABASE_URL'].replace('postgresql+psycopg2', 'postgresql')); k = c.cursor()
k.execute("select code,name from ecs where id=%s", (EC_ID,)); ec = k.fetchone(); print('EC', ec)
assert ec and ec[0] == 'MMCS4112'
k.execute("select id from subjects where ec_id=%s and title=%s", (EC_ID, TITLE)); dup = k.fetchall()
print('doublon' if dup else 'pas de doublon', dup)
if dup: sys.exit('Déjà créé')
print('content', len(payload['content']), 'rubric', len(payload['rubric']))
if not APPLY: print('SIMULATION (rien écrit)'); sys.exit(0)
k.execute("insert into subjects (ec_id,title,content,rubric,filename,creator_id,is_active,rag_grounded,created_at) values (%s,%s,%s,%s,%s,%s,true,false,now()) returning id",
          (EC_ID, TITLE, payload['content'], payload['rubric'], 'Examen TEST P9S1 master MCS.pdf', CREATOR_ID))
sid = k.fetchone()[0]; c.commit(); print('CRÉÉ sujet', sid)
