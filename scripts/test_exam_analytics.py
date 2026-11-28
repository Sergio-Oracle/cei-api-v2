"""Tests des calculs d'analyse d'un examen (services/exam_analytics.py) — python3 scripts/test_exam_analytics.py"""
import json, sys
sys.path.insert(0, __file__.rsplit('/scripts/', 1)[0])
from services import exam_analytics as EA

ok = 0
def check(name, cond):
    global ok
    if not cond:
        print('ECHEC', name); sys.exit(1)
    ok += 1

copies = [
    json.dumps([{'num': '1', 'type': 'qcm', 'max': 1, 'score': 1, 'given': 'C'}, {'num': '2', 'type': 'qcm', 'max': 1, 'score': 0, 'given': ''}, {'num': '10', 'type': 'open', 'max': 4, 'score': 3, 'given': 'texte'}]),
    json.dumps([{'num': '1', 'type': 'qcm', 'max': 1, 'score': 0, 'given': 'A'}, {'num': '2', 'type': 'qcm', 'max': 1, 'score': 1, 'given': 'B'}, {'num': '10', 'type': 'open', 'max': 4, 'score': 4, 'given': 'texte'}]),
    None, '', 'pas du json', json.dumps({'num': 1}), json.dumps([{'num': None, 'max': 1}, {'num': '3', 'max': 0, 'score': 0}, 'x']),
]
qs = EA.question_stats(copies)
check('3 questions retenues', [q['num'] for q in qs] == ['1', '2', '10'])          # tri numérique : 10 après 2
q1, q2, q10 = qs
check('q1 50 %', q1['avg_pct'] == 50.0 and q1['full_pct'] == 50.0 and q1['answered'] == 2)
check('q2 sans réponse 50 %', q2['blank_pct'] == 50.0)
check('q10 87,5 %', q10['avg_pct'] == 87.5 and q10['full_pct'] == 50.0 and q10['max'] == 4)
check('question de barème 0 ignorée', all(q['num'] != '3' for q in qs))
check('aucune copie', EA.question_stats([]) == [])
check('quartiles', EA.quartile([], .5) is None and EA.quartile([10], .25) == 10 and EA.quartile([0, 10, 20], .5) == 10 and EA.quartile([0, 10, 20, 30], .25) == 7.5)
check('histogramme', EA.histogram_2pts([0, 1.99, 2, 9.99, 10, 19.99, 20]) == [2, 1, 0, 0, 1, 1, 0, 0, 0, 2])
check('histogramme vide', EA.histogram_2pts([]) == [0] * 10)
from datetime import datetime, timedelta
t0 = datetime(2026, 11, 1, 10, 0)
m = lambda n: t0 + timedelta(minutes=n)
check('durée depuis l\'affichage', EA.duration_minutes(m(0), m(2), m(32)) == 30)
check('affichage reconstitué : le démarrage fait foi', EA.duration_minutes(m(0), m(60), m(60) + timedelta(seconds=12)) == 60)
check('remise très rapide réelle conservée', EA.duration_minutes(m(0), m(0), m(0) + timedelta(seconds=30)) == 0)
check('remise avant affichage et démarrage : inconnu', EA.duration_minutes(m(10), m(10), m(5)) is None)
check('sans remise : inconnu', EA.duration_minutes(m(0), m(1), None) is None)
check('sans affichage : démarrage', EA.duration_minutes(m(0), None, m(25)) == 25)
check('numéros 0 / zéro initial ignorés', [q['num'] for q in EA.question_stats([json.dumps([{'num': '0', 'max': 1, 'score': 1}, {'num': '037', 'max': 1, 'score': 1}, {'num': '2a', 'max': 1, 'score': 1}, {'num': '5', 'max': 1, 'score': 0}])])] == ['5', '2a'])
# analyse par question : fiable seulement si le numéro identifie une question
good = [json.dumps([{'num': '1', 'max': 1, 'score': 1}, {'num': '2', 'max': 1, 'score': 0}]) for _ in range(10)]
bad = json.dumps([{'num': '1', 'max': 1, 'score': 1}, {'num': '1', 'max': 1, 'score': 0}])          # partie B qui repart de 1
r = EA.question_analysis(good)
check('copies cohérentes : analyse fournie', r['available'] and len(r['questions']) == 2 and r['questions'][0]['answered'] == 10)
r = EA.question_analysis(good + [bad])                                                               # 1 copie sur 11 : écartée
check('une copie ambiguë écartée', r['available'] and r['copies_ambiguous'] == 1 and r['questions'][0]['answered'] == 10)
r = EA.question_analysis([bad] * 8 + good[:2])                                                       # 80 % ambiguës : indisponible
check('numérotation répétée : pas d\'analyse', not r['available'] and r['questions'] == [] and r['copies_ambiguous'] == 8)
check('aucune copie', EA.question_analysis([])['available'] is False)
check('« answered » ne dépasse jamais le nombre de copies', all(q['answered'] <= 10 for q in EA.question_analysis(good + [bad])['questions']))
import datetime
check('coupure du recalibrage du risque', EA.RISK_RECALIBRATED_AT == datetime.datetime(2026, 11, 18, 14, 30))
# participation : étudiants distincts, jamais des copies contre des inscrits
po = EA.participation_one({1, 2, 3, 4}, {1, 2, 9})
check('un examen : présents parmi les inscrits', po['enrolled'] == 4 and po['present'] == 2 and po['not_enrolled'] == 1 and po['absent'] == 2 and po['rate'] == 50.0)
check('un examen sans inscrit', EA.participation_one(set(), {1})['rate'] is None)
pm = EA.participation_multi([({1, 2, 3, 4}, {1, 2}), ({1, 2, 3, 4}, {1, 3, 7})])       # les étudiants 1 passent les deux examens
check('plusieurs examens : 4 inscrits distincts, pas 8', pm['enrolled'] == 4)
check('plusieurs examens : étudiants distincts présents', pm['present'] == 3 and pm['students'] == 4 and pm['not_enrolled'] == 1 and pm['rate'] == 75.0)
check('aucun examen', EA.participation_multi([])['rate'] is None)
check('étudiants hors UE : ensemble fourni', po['outside_ids'] == {9} and pm['outside_ids'] == {7})
bf = EA.outside_by_formation({1: [('L1-DIL', 6), ('L1-AES', 1)], 2: [('L1-DIL', 5)], 3: [('L1-AES', 4)], 4: []})
check('répartition par filière (une seule fois chacun)', bf == [{'formation': 'L1-DIL', 'count': 2}, {'formation': 'L1-AES', 'count': 1}, {'formation': 'Sans inscription', 'count': 1}])
check('répartition : total conservé', sum(x['count'] for x in bf) == 4 and bf[0]['formation'] == 'L1-DIL' and bf[0]['count'] == 2)
# origine des étudiants : chacun une seule fois, le total égale toujours le nombre d'étudiants distincts
check('origine d\'un examen : total = ont composé', sum(r['count'] for r in EA.origin_one('L1-SJ', 1088, ['L1-DIL'] * 279 + ['L1-AES'] * 16)) == 1383)
o1 = EA.origin_one('L1-SJ', 1088, ['L1-DIL'] * 279 + ['L1-AES'] * 16)
check('origine : filière de l\'examen en tête puis les autres', [r['formation'] for r in o1] == ['L1-SJ', 'L1-DIL', 'L1-AES'] and o1[0]['count'] == 1088)
check('origine : examen sans présent inscrit', EA.origin_one('L1-SJ', 0, ['L1-DIL']) == [{'formation': 'L1-DIL', 'count': 1}])
rows, total = EA.origin_multi([('L1-SJ', {1, 2, 3}), ('L1-SJ', {2, 3, 4}), ('L1-SIMAC', {10, 11})], {20: 'L1-DIL', 21: 'L1-DIL', 3: 'L1-DIL'})   # l'étudiant 3 est déjà rangé en L1-SJ
check('origine multi : étudiants distincts', total == 8 and sum(r['count'] for r in rows) == 8)
check('origine multi : pas de double compte', {r['formation']: r['count'] for r in rows} == {'L1-SJ': 4, 'L1-SIMAC': 2, 'L1-DIL': 2})
check('filière principale', EA.main_formation([('A', 2), ('B', 5)]) == 'B' and EA.main_formation([]) == 'Sans inscription' and EA.main_formation([('B', 1), ('A', 1)]) == 'A')
print(f'{ok}/{ok} vérifications réussies')
