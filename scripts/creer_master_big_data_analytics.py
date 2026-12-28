#!/usr/bin/env python
"""Création de la maquette « Master Big Data Analytics » (UVS-CNCS-CFS-Master-BigDataAnalytics.pdf, reçue le 28/12/2026).
Pôle STN (Sciences et Technologies du Numérique) → Master 1 (S1+S2) = M1-MBDA, Master 2 (S3+S4) = M2-MBDA, comme M1/M2-MIL.
16 UE, 43 EC, 30 crédits et 30 de coefficients par semestre.

Codes absents du PDF (attribués dans la logique des codes voisins) : voir CODES_ATTRIBUES ci-dessous ; erreurs du PDF corrigées : « 20MS2101 » → 2OMS2101,
« 1EDD2204 » utilisé deux fois (S1 et S2) → le second devient 3EDD2204, « Introduction au bases de données » → « aux ».
Heures : CM/TD/TP lus à gauche, Proj/TPE lus à droite (VHT = CM+TD+TP+Proj+TPE). Les lignes du S1 et du S3 retombent sur les totaux imprimés ; le total imprimé du S2
(374 / 246 / 620) ne correspond pas à ses lignes (440 / 286 / 726) : on suit les lignes. CC/EX = 40/60 (0/100 pour le stage du S4, aucun enseignement, comme M2-MIL).

    python scripts/creer_master_big_data_analytics.py            # simulation (lecture seule)
    python scripts/creer_master_big_data_analytics.py --apply    # écrit (une seule transaction)
Retour arrière : backups/master_big_data_analytics_*.json (ids créés)."""
import os, sys, json, datetime
sys.path.insert(0, os.getcwd())
from dotenv import load_dotenv
load_dotenv('.env')
import psycopg2

APPLY = '--apply' in sys.argv
NAME = 'Master Big Data Analytics'
DESC = 'Maquette officielle (UVS-CNCS-CFS-Master-BigDataAnalytics.pdf) : Master Big Data Analytics.'
FORMATIONS = {'M1-MBDA': ('Master 1', 'M1-MIL', (1, 2)), 'M2-MBDA': ('Master 2', 'M2-MIL', (3, 4))}

# EC : (code, nom, CM, TD, TP, Proj, TPE, coef)
S = {
 1: [
  ('OMS2101', 'Outils mathématiques et statistiques', 8, [
    ('1OMS2101', 'Optimisation continue', 20, 16, 0, 0, 24, 3),
    ('3OMS2101', 'Calcul matriciel numérique', 12, 6, 6, 0, 16, 2),
    ('2OMS2101', 'Probabilités et Statistiques', 20, 10, 6, 0, 24, 3)]),
  ('DMS2102', 'Introduction aux bases de données', 8, [
    ('2DMS2102', 'UML', 20, 12, 0, 4, 24, 3),
    ('1DMS2102', 'Bases de données relationnelles', 24, 16, 16, 4, 40, 5)]),
  ('POO2103', 'Algorithmique et Programmation avancées', 8, [
    ('1POO2103', 'POO et Python', 12, 0, 8, 4, 16, 2),
    ('1EDD2204', 'Programmation fonctionnelle avancée (Scala, MapReduce, Hadoop)', 16, 0, 16, 4, 24, 3),
    ('3LIN2103', 'R', 6, 0, 6, 0, 8, 1),
    ('1ALG2104', 'Algorithmique, graphes et complexité', 14, 4, 6, 0, 16, 2)]),
  ('HUM2105', 'Humanités 1', 6, [
    ('1HUM2105', 'Anglais I', 24, 0, 0, 0, 16, 2),
    ('2HUM2105', "Technique d'Expression et de Communication / digitale", 20, 0, 0, 4, 16, 2),
    ('3HUM2105', 'Leadership et Développement personnel', 24, 0, 0, 0, 16, 2)]),
 ],
 2: [
  ('OMS2201', 'Outils mathématiques', 5, [
    ('1OMS2201', 'Optimisation combinatoire', 30, 10, 0, 0, 24, 3),
    ('2OMS2201', 'Introduction au traitement des données', 16, 0, 10, 0, 16, 2)]),
  ('APA2201', 'Apprentissage automatique I', 6, [
    ('1APA2201', 'Apprentissage supervisée (methodes ensemblistes, selection modele, selection variable, regression, svm, large scale)', 20, 0, 14, 0, 24, 2),
    ('2APA2201', 'Apprentissage non supervisée (clustering, methodes non lineaires de visualisation de données)', 16, 0, 14, 0, 23, 2),
    ('3APA2201', 'Apprentissage par renforcement', 16, 0, 14, 0, 24, 2)]),
  ('BGA2202', 'Données massives II', 6, [
    ('1DMS2202', 'Bases de données réparties / Systèmes distribués', 24, 0, 16, 8, 24, 3),
    ('3EDD2204', 'Bases de données multidimensionnelles / Analyse et reporting (visualisation inside)', 16, 0, 16, 8, 24, 2),
    ('2DMS2202', 'Bases de données NoSQL', 8, 0, 12, 4, 24, 1)]),
  ('IBD2203', 'Infrastructures Big data', 6, [
    ('1IBD2203', 'Projet Big Data', 2, 0, 0, 22, 16, 2),
    ('3IBD2203', 'Virtualisation / Cloud / Plateforme Big data', 16, 0, 14, 6, 15, 2),
    ('2EDD2204', 'Programmation parallèle', 16, 0, 12, 8, 24, 2)]),
  ('EDD2204', "Culture d'entreprise", 3, [
    ('4EDD2204', "Architecture d'entreprise", 0, 0, 0, 0, 0, 1),
    ('2RCE2303', 'Gestion de projet informatique (cycle de vie, agile)', 12, 0, 8, 4, 16, 2)]),
  ('HUM2205', 'Humanités', 4, [
    ('1HUM2205', 'Anglais II', 24, 0, 0, 0, 16, 2),
    ('3HUM2205', 'Droit, Ethique et déontologie', 24, 0, 0, 0, 16, 2)]),
 ],
 3: [
  ('BGD2301', 'Données massives III', 4, [
    ('1DMS2301', 'Big data analytique', 24, 0, 12, 8, 24, 3),
    ('3DMS2301', 'Protection des données', 12, 0, 6, 0, 8, 1)]),
  ('EXC2302', 'Apprentissage automatique II', 8, [
    ('1EXC2302', 'Data mining / Text Mining / Web Mining', 14, 6, 10, 4, 24, 3),
    ('1AAU2302', 'Réseau de Neurones Artificiels et Deep Learning', 12, 6, 10, 4, 0, 3),
    ('3AAU2302', 'Projet Machine Learning', 2, 0, 0, 22, 16, 2)]),
  ('RCE2303', 'Big Data et Applications', 6, [
    ('2VAP2304', 'Analyse des Réseaux sociaux', 16, 0, 14, 6, 16, 2),
    ('3VAP2304', 'Bio-informatique', 16, 0, 14, 6, 17, 2),
    ('4VAP2304', "Cas d'étude industriel", 24, 0, 0, 0, 16, 2)]),
  ('RCE2304', 'Mise en pratique', 6, [
    ('1RCE2304', 'Stage M1 (3 mois)', 0, 0, 0, 0, 0, 4),
    ('1VAP2304', 'Projet tutoré', 2, 0, 0, 22, 16, 2)]),
  ('HUM2305', 'Humanités', 6, [
    ('1HUM2305', 'Anglais III', 24, 0, 0, 0, 16, 2),
    ('1RCE2303', 'Initiation à la recherche / Veille technologique', 14, 10, 0, 0, 16, 2),
    ('2HUM2305', 'Culture d\'entreprise, Entrepreneuriat et innovation', 12, 0, 0, 12, 16, 2)]),
 ],
 4: [
  ('STG2401', 'Stage', 30, [
    ('1STG2401', 'Suivi-évaluation du stage', 0, 0, 0, 0, 160, 8),
    ('2STG2401', 'Rapport de stage', 0, 0, 0, 0, 320, 16),
    ('3STG2401', 'Soutenance', 0, 0, 0, 0, 120, 6)]),
 ],
}
# (CM, TD, TP, Proj, TPE, VHT) imprimés ; S2 : total des lignes (le total imprimé 374/246/620 du PDF est faux)
TOTAUX = {1: (212, 64, 64, 20, 240, 600), 2: (240, 10, 130, 60, 286, 726), 3: (172, 22, 66, 84, 185, 529), 4: (0, 0, 0, 0, 600, 600)}

# --- contrôles internes avant toute base
all_codes = []
for n, ues in S.items():
    assert sum(u[2] for u in ues) == 30, f'crédits S{n}'
    ecs = [e for u in ues for e in u[3]]
    assert sum(e[7] for e in ecs) == 30, f'coefficients S{n}'
    tot = [sum(e[i] for e in ecs) for i in (2, 3, 4, 5, 6)]
    vht = sum(tot)
    assert tuple(tot + [vht]) == TOTAUX[n], f'heures S{n} : {tot + [vht]} != {TOTAUX[n]}'
    all_codes += [u[0] for u in ues] + [e[0] for e in ecs]
ue_codes = [u[0] for n in S for u in S[n]]; ec_codes = [e[0] for n in S for u in S[n] for e in u[3]]
assert len(ue_codes) == 16 and len(set(ue_codes)) == 16 and len(ec_codes) == 43 and len(set(ec_codes)) == 43
assert not set(ue_codes) & set(ec_codes)

conn = psycopg2.connect((os.environ.get('DATABASE_URL') or os.environ['SQLALCHEMY_DATABASE_URI']).replace('postgresql+psycopg2', 'postgresql'))
cur = conn.cursor()
cur.execute("select id from poles where code='STN'"); pole = cur.fetchone()
if not pole: sys.exit('ARRÊT : pôle STN introuvable')
niv = {}
for fcode, (level, model, _) in FORMATIONS.items():
    cur.execute('select niveau_id, pole_id from formations where code=%s', (model,)); r = cur.fetchone()
    if not r or r[0] is None or r[1] != pole[0]: sys.exit(f'ARRÊT : modèle {model} introuvable ou pas dans le pôle STN ({r})')
    niv[fcode] = r[0]
cur.execute('select code from formations where code = any(%s)', (list(FORMATIONS),)); ex = cur.fetchall()
cur.execute('select code from ues where code = any(%s)', (ue_codes,)); ex += cur.fetchall()
cur.execute('select code from ecs where code = any(%s)', (ec_codes,)); ex += cur.fetchall()
if ex: sys.exit(f'ARRÊT : codes déjà existants {ex}')
print('Pôle STN ; niveaux', niv)
for fcode, (level, model, sems) in FORMATIONS.items():
    nu = sum(len(S[s]) for s in sems); ne = sum(len(u[3]) for s in sems for u in S[s]); h = sum(TOTAUX[s][5] for s in sems)
    print(f'  {fcode} « {NAME} » {level} : semestres {sems}, {nu} UE, {ne} EC, {h} h')
if not APPLY: sys.exit("Simulation : rien n'a été écrit. Contrôles de crédits, coefficients et heures : OK.")

now = datetime.datetime.utcnow()
made = {'formations': [], 'semesters': [], 'ues': [], 'ecs': []}
try:
    for fcode, (level, model, sems) in FORMATIONS.items():
        cur.execute('insert into formations (code,name,level,department,description,is_active,created_at,pole_id,niveau_id) values (%s,%s,%s,%s,%s,true,%s,%s,%s) returning id',
                    (fcode, NAME, level, 'MBDA', DESC, now, pole[0], niv[fcode]))
        fid = cur.fetchone()[0]; made['formations'].append(fid)
        for n in sems:
            cur.execute('insert into semesters (formation_id,number,name,total_credits,is_active,created_at) values (%s,%s,%s,30,true,%s) returning id', (fid, n, f'Semestre {n}', now))
            sid = cur.fetchone()[0]; made['semesters'].append(sid)
            for ucode, uname, cred, ecs in S[n]:
                cur.execute("insert into ues (semester_id,code,name,credits,is_active,created_at,ue_type) values (%s,%s,%s,%s,true,%s,'obligatoire') returning id", (sid, ucode, uname, cred, now))
                uid = cur.fetchone()[0]; made['ues'].append(uid)
                for code, name, cm, td, tp, proj, tpe, coef in ecs:
                    cc, ex_ = (0, 100) if n == 4 else (40, 60)
                    semi, non = (None, float(tpe)) if n == 4 else (tpe / 2.0, tpe / 2.0)
                    cur.execute('''insert into ecs (ue_id,code,name,cm,td,tp,tpe,vht,coefficient,is_active,created_at,cc_percentage,ex_percentage,projets,tpe_semi_dirige,tpe_non_dirige)
                                   values (%s,%s,%s,%s,%s,%s,%s,%s,%s,true,%s,%s,%s,%s,%s,%s) returning id''',
                                (uid, code, name, float(cm), float(td), float(tp), float(tpe), float(cm + td + tp + proj + tpe), coef, now, cc, ex_, float(proj), semi, non))
                    made['ecs'].append(cur.fetchone()[0])
    assert (len(made['formations']), len(made['semesters']), len(made['ues']), len(made['ecs'])) == (2, 4, 16, 43)
    conn.commit()
except Exception as e:
    conn.rollback(); sys.exit(f'ANNULÉ : {e}')
os.makedirs('backups', exist_ok=True)
p = f"backups/master_big_data_analytics_{datetime.datetime.utcnow():%Y%m%d_%H%M%S}.json"
json.dump(made, open(p, 'w'))
print(f"OK : 2 formations, 4 semestres, 16 UE, 43 EC créés. Retour arrière : {p}")
