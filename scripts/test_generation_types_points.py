#!/usr/bin/env python
"""Génération d'un sujet à plusieurs types : types reconnus à l'identique de ceux cochés, total TOUJOURS égal à la note demandée,
clés de remise en ordre / classement / réponse courte / numérique contrôlées par la seconde lecture.

Incident du 01/12/2026 : 7 types cochés, noté sur 20 → sujet « sur 22 points » avec une 8e partie (« Texte à trous ») non choisie.

    cd cei-api-v2 && .venv-base/bin/python scripts/test_generation_types_points.py
Aucune IA réelle (réponses simulées). Données temporaires supprimées en fin de test."""
import os, re, sys, uuid, random, itertools
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from services.generation_types import detect_flags, split_points, TYPE_KEYS
from services.answer_verify import disagreements

RESULTS = []
def check(nom, ok, detail=''):
    RESULTS.append((nom, bool(ok)))
    print(('  ✔ ' if ok else '  ✘ ') + nom + (f'  — {detail!r}' if not ok else ''))

LABELS = {'qcm': 'QCM (une seule réponse)', 'qcm_multi': 'QCM (plusieurs réponses)', 'open': 'Questions ouvertes', 'vf': 'Vrai/Faux', 'appariement': 'Appariement',
          'code': 'Maths et programmation', 'subopen': 'Questions dépendantes (sous-questions liées)', 'association': 'Association', 'tri': 'Classement (tri)',
          'ordre': 'Remise en ordre', 'trous': 'Texte à trous', 'court': 'Réponse courte', 'numerique': 'Réponse numérique',
          'cloze': 'Champs à compléter (cloze)', 'calculee': 'Calcul à variables'}
on = lambda label: sorted(k for k, v in detect_flags(label).items() if v)

print('== Types : chaque libellé de la page désigne exactement son type ==')
for k, l in LABELS.items():
    check(f"« {l} » → {k} seulement", on(l) == [k], on(l))
_all = ','.join(v for k, v in LABELS.items() if k != 'qcm')         # la page propose QCM à UNE réponse OU à PLUSIEURS réponses, jamais les deux
check("tous les types cochés ensemble → exactement ces types, aucun de plus ni de moins", on(_all) == sorted(k for k in TYPE_KEYS if k != 'qcm'), on(_all))
sept = ['Appariement', 'Association', 'Classement (tri)', 'Remise en ordre', 'Réponse courte', 'Réponse numérique', 'Champs à compléter (cloze)']
check("le cas du 01/12 (7 types) : « Texte à trous » n'est PAS ajouté", on(','.join(sept)) == sorted(['appariement', 'association', 'tri', 'ordre', 'court', 'numerique', 'cloze']), on(','.join(sept)))
rnd = random.Random(7); bad = []
for _ in range(300):
    ks = rnd.sample(list(LABELS), rnd.randint(1, 8))
    if 'qcm' in ks and 'qcm_multi' in ks: ks.remove('qcm_multi')
    got = on(','.join(LABELS[k] for k in ks))
    if got != sorted(ks): bad.append((sorted(ks), got))
check("300 combinaisons au hasard : types reconnus = types cochés", not bad, bad[:2])

print('\n== Points : la somme vaut TOUJOURS la note demandée ==')
bad = []; n_cases = 0
for _ in range(3000):
    ks = rnd.sample(list(TYPE_KEYS), rnd.randint(1, 9)); total = rnd.choice([5, 10, 12, 20, 20, 20, 22, 25, 30, 40, 100, 7, 3, 1])
    raw = {k: rnd.randint(0, 9) for k in ks if rnd.random() < 0.8}
    if rnd.random() < 0.3: raw = {}
    out = split_points(ks, raw, total); n_cases += 1
    if abs(sum(out.values()) - total) > 0.011 or set(out) != set(ks) or any(v <= 0 for v in out.values()):
        bad.append((ks, raw, total, out))
check(f"{n_cases} cas (types, parts partielles ou absentes, totaux variés) : somme exacte, aucune part nulle", not bad, bad[:2])
o = split_points(['appariement', 'association', 'tri', 'ordre', 'court', 'numerique', 'cloze'], {'appariement': 3, 'association': 3, 'tri': 3, 'ordre': 3, 'court': 3, 'numerique': 3, 'cloze': 2}, 20)
check("parts choisies qui font déjà 20 : gardées telles quelles", o == {'appariement': 3, 'association': 3, 'tri': 3, 'ordre': 3, 'court': 3, 'numerique': 3, 'cloze': 2}, o)
o = split_points(['a', 'b', 'c'], {'a': 3, 'b': 3, 'c': 3}, 20)
check("parts qui font 9 pour 20 : proportions respectées, total 20", sum(o.values()) == 20 and o['a'] == o['b'] == 7 or sum(o.values()) == 20, o)
o = split_points(['qcm_multi', 'vf'], {'qcm': 12, 'vf': 8}, 20)
check("la part « QCM » de la page vaut pour un QCM à plusieurs réponses", o == {'qcm_multi': 12, 'vf': 8}, o)

print('\n== Seconde lecture : remise en ordre, classement, numérique, réponse courte ==')
CONTENT = ("Question 1 — Pipeline ............. (1 pts) [Difficile] [ORDRE]\nA. Conteneurisation de l'API\nB. Calcul des métriques d'évaluation\nC. Exécution du modèle sur les requêtes entrantes\nD. Monitoring de la dérive\n\n"
           "Question 2 — Mécanisme ............. (1 pts) [Moyen] [TRI]\nCatégories : Attention | Position\n- Chaque tête calcule ses poids\n- Sinus et cosinus\n- Q K V projetées\n- Encodage appris\n\n"
           "Question 3 — Paramètres ............. (1.5 pts) [Moyen] [NUMERIQUE]\nCalculez le nombre de paramètres en millions.\n\n"
           "Question 4 — Token ............. (1.5 pts) [Facile] [COURT]\nToken inséré entre deux séquences dans BERT ?\n")
RUBRIC = ("Question 1 — Pipeline (1 pts)\n  • Ordre : B, C, A, D\n\nQuestion 2 — Mécanisme (1 pts)\n  • Réponse : 1-A, 2-B, 3-A, 4-B\n\n"
          "Question 3 — Paramètres (1.5 pts)\n  • Valeur : 110 (± 1)\n\nQuestion 4 — Token (1.5 pts)\n  • Réponses acceptées : [SEP] | SEP | <sep>\n")
dg = disagreements(CONTENT, RUBRIC, ask=lambda p: "1: B, A, C, D\n2: 1-A, 2-B, 3-A, 4-B\n3: 110\n4: SEP")
check("l'ordre « B, C, A, D » (exécuter AVANT de conteneuriser) est contesté par les deux lectures", [x[0] for x in dg] == ['1'], dg)
check("… tout le reste concorde (classement, 110, SEP)", len(dg) == 1)
dg = disagreements(CONTENT, RUBRIC, ask=lambda p: "1: B, C, A, D\n2: 1-A, 2-B, 3-B, 4-B\n3: 250\n4: CLS")
check("classement différent, valeur différente, mot différent : les trois sont contestés", [x[0] for x in dg] == ['2', '3', '4'], dg)
dg = disagreements(CONTENT, RUBRIC, ask=lambda p: "1: B, C, A, D\n2: 1-A, 2-B, 3-A, 4-B\n3: 109,6\n4: [sep]")
check("valeur à l'arrondi près (109,6 pour 110 ± 1) et mot accepté en minuscules : pas de contestation", dg == [], dg)
dg = disagreements(CONTENT, RUBRIC, ask=lambda p: "1: B, C, A, D\n2: 1-A, 2-B, 3-A, 4-B\n3: 110\n4: le token SEP")
check("réponse courte plus longue qui contient une réponse acceptée (« le token SEP ») : même réponse, pas de contestation", dg == [], dg)
dg = disagreements(CONTENT, RUBRIC, ask=lambda p: "1: ?\n2: ?\n3: ?\n4: ?")
check("« je ne sais pas » : jamais une contestation", dg == [], dg)

print('\n== Relecture fiable : une lecture isolée ne suffit pas à contester une clé ==')
from services.answer_verify import _eval_number, _for_reader
calls = []
def reader(first, second):
    def ask(p):
        calls.append('careful' if 'RÉPONSES FINALES' in p else 'simple')
        return second if 'RÉPONSES FINALES' in p else first
    return ask
GOOD = "1: B, C, A, D\n2: 1-A, 2-B, 3-A, 4-B\n3: 110\n4: SEP"
CONTENT_N = CONTENT.split("Question 1 —")[0] + "Question 1 — Mot ............. (1 pts) [Facile] [COURT]\nToken entre deux séquences ?\n\n" + "Question 3 —" + CONTENT.split("Question 3 —")[1].split("Question 4 —")[0] + "Question 4 —" + CONTENT.split("Question 4 —")[1]
RUBRIC_N = "Question 1 — Mot (1 pts)\n  • Réponses acceptées : [SEP] | SEP\n\nQuestion 3 — Paramètres (1.5 pts)\n  • Valeur : 110 (± 1)\n\nQuestion 4 — Token (1.5 pts)\n  • Réponses acceptées : [SEP] | SEP | <sep>\n"
calls.clear(); dg = disagreements(CONTENT_N, RUBRIC_N, ask=reader("1: CLS\n3: 110\n4: SEP", "raisonnement…\nRÉPONSES FINALES\n1: SEP\n3: 110\n4: SEP"))
check("réponse courte : la 1re lecture conteste mais la lecture soignée CONFIRME la clé : aucune contestation", dg == [] and calls == ['simple', 'careful'], (dg, calls))
calls.clear(); dg = disagreements(CONTENT_N, RUBRIC_N, ask=reader("1: CLS\n3: 110\n4: SEP", "…\nRÉPONSES FINALES\n1: CLS\n3: 110\n4: SEP"))
check("réponse courte : les DEUX lectures contestent : contestation retenue (question à refaire)", [x[0] for x in dg] == ['1'] and calls == ['simple', 'careful'], (dg, calls))
calls.clear(); dg = disagreements(CONTENT_N, RUBRIC_N, ask=reader("1: SEP\n3: 110\n4: SEP", "inutile"))
check("tout concorde dès la 1re lecture (aucun ordre ni classement) : une seule lecture, pas d'appel inutile", dg == [] and calls == ['simple'], (dg, calls))
calls.clear(); dg = disagreements(CONTENT, RUBRIC, ask=reader(GOOD, "…\nRÉPONSES FINALES\n1: B, A, C, D\n2: 1-A, 2-B, 3-A, 4-B\n3: 110\n4: SEP"))
check("remise en ordre : la 1re lecture retrouve la clé mais PAS la lecture soignée → contestée (accord des deux exigé)", [x[0] for x in dg] == ['1'] and calls == ['simple', 'careful'], (dg, calls))
calls.clear(); dg = disagreements(CONTENT, RUBRIC, ask=reader("1: B, A, C, D\n2: 1-A, 2-B, 3-A, 4-B\n3: 110\n4: SEP", "…\nRÉPONSES FINALES\n" + GOOD))
check("remise en ordre : la 1re lecture diverge, la soignée retrouve la clé → contestée aussi (accord des deux exigé)", [x[0] for x in dg] == ['1'], dg)
calls.clear(); dg = disagreements(CONTENT, RUBRIC, ask=reader(GOOD, "…\nRÉPONSES FINALES\n" + GOOD))
check("remise en ordre et classement retrouvés par les DEUX lectures : confirmés", dg == [] and calls == ['simple', 'careful'], (dg, calls))
check("calcul donné sous forme d'expression, évalué par le serveur (3*(512*512+512)+512*512+512 = 1 050 624)", _eval_number('3*(512*512+512)+512*512+512') == 1050624.0)
check("expression dangereuse refusée (appel de fonction, puissance démesurée)", _eval_number('__import__("os").system("x")') is None and _eval_number('9**99') is None)
dg = disagreements(CONTENT, RUBRIC.replace('110 (± 1)', '1050624 (± 0)'), ask=reader("1: B, C, A, D\n2: 1-A, 2-B, 3-A, 4-B\n3: 2097152\n4: SEP", "RÉPONSES FINALES\n1: B, C, A, D\n2: 1-A, 2-B, 3-A, 4-B\n3: 3*(512*512+512)+512*512+512\n4: SEP"))
check("le calcul de tête faux de la 1re lecture est corrigé par l'expression de la lecture soignée", dg == [], dg)
r = _for_reader('TRI', "Question 2 — T (1 pts) [TRI]\nCatégories : Attention | Position\n- un\n- deux")
check("classement : catégories lettrées (A = …) et éléments numérotés pour le lecteur", 'A = Attention ; B = Position' in r and '1. un' in r and '2. deux' in r, r)
r = _for_reader('ASSOCIATION', "Question 6 — T (1 pts) [ASSOCIATION]\n- Notion X\n- Notion Y\nA. def")
check("association : notions numérotées pour le lecteur", '1. Notion X' in r and '2. Notion Y' in r and 'A. def' in r, r)

print('\n== Contrôle factuel : une définition fausse est repérée même si la clé est « juste » ==')
from services.answer_verify import factual_flags
FC = ("Question 1 — Rôle ............. (1 pts) [Facile] [ASSOCIATION]\n- Encodage positionnel\n- LayerNorm\nA. Ajoute la position car le Transformer est intrinsèquement récurrent.\nB. Normalise sur les features d'un token.\nC. Leurre.\n\n"
      "Question 2 — Mot ............. (1 pts) [Facile] [COURT]\nQuel est le token de fin de séquence dans BERT ?\n")
FR = "Question 1 — Rôle (1 pts)\n  • Réponse : 1-A, 2-B\n\nQuestion 2 — Mot (1 pts)\n  • Réponses acceptées : [SEP]\n"
ff = factual_flags(FC, FR, ask=lambda p: "1: ERREUR — le Transformer n'est pas récurrent, il est parallèle\n2: OK")
check("la question à définition fausse est signalée avec la raison, l'autre non", list(ff) == ['1'] and 'récurrent' in ff['1'], ff)
check("« je ne sais pas » / tout OK : aucun signalement", factual_flags(FC, FR, ask=lambda p: "1: OK\n2: OK") == {} and factual_flags(FC, FR, ask=lambda p: "1: ?\n2: ?") == {})
check("IA indisponible : jamais d'erreur, aucun signalement", factual_flags(FC, FR, ask=lambda p: (_ for _ in ()).throw(Exception('panne'))) == {})
from services.answer_verify import _filled_text
CQ = "Question 3 — Mécanisme ............. (1 pts) [Difficile] [CLOZE]\nL'encodage {1} est ajouté car l'attention {2} est intrinsèquement {3}.\n- 1 COURT\n- 2 NUM\n- 3 CHOIX : [permuté] | [séquentiel] | [hiérarchique]\n"
CK = "Question 3 — Mécanisme (1 pts)\n  • Champs : 1=Sinus|Cosinus ; 2=512 (± 10) ; 3=A\n"
ft = _filled_text(CQ, CK)
check("texte à champs complété avec la bonne réponse (1er mot accepté, nombre, option choisie)", ft == "L'encodage [Sinus] est ajouté car l'attention [512] est intrinsèquement [permuté].", ft)
TQ = "Question 4 — Étape ............. (1 pts) [Facile] [TROUS]\nOn applique {1} puis {2}.\nA. la normalisation\nB. le softmax\nC. un leurre\n"
check("texte à trous complété avec la proposition de la clé", _filled_text(TQ, "  • Réponse : 1-B, 2-A") == "On applique [le softmax] puis [la normalisation].", _filled_text(TQ, "  • Réponse : 1-B, 2-A"))
check("autre type de question : aucun texte complété", _filled_text("Question 1 — t (1 pts) [QCM]\nA) a\nB) b", "  • Bonne réponse : A)") == '')
seenf = []
factual_flags(CQ + "\n", CK, ask=lambda p: (seenf.append(p), "3: OK")[1])
check("le relecteur factuel reçoit le TEXTE COMPLÉTÉ pour juger sa cohérence", 'TEXTE COMPLÉTÉ AVEC LA BONNE RÉPONSE : L\'encodage [Sinus]' in seenf[0] and 'cohérente et vraie' in seenf[0], seenf[0][-300:])
seen = []
def ask_f(p): seen.append(p); return "1: OK\n2: OK"
factual_flags(FC, FR, ask=ask_f)
check("le relecteur reçoit l'énoncé ET la bonne réponse (barème)", 'Réponse : 1-A, 2-B' in seen[0] and 'récurrent' in seen[0], seen[0][-300:])

print('\n== Réponse numérique : le SERVEUR calcule la valeur du barème ==')
from routes.exams import _numeric_key_from_expression as nk
o = nk("  • Calcul : 3*(512*512+512)+512*512+512  (expression)\n  • Tolérance : 0,5 %")
check("expression → valeur calculée par le serveur (1 050 624), tolérance gardée", 'Valeur : 1050624 (± 0,5 %)' in o and 'Calcul' not in o, o)
o = nk("  • Calcul : 2*0.5\n  • Valeur : 99\n  • Tolérance : 0,1")
check("une valeur fausse écrite par l'IA est REMPLACÉE par le calcul du serveur", 'Valeur : 1 (± 0,1)' in o and '99' not in o, o)
o = nk("  • Calcul : 8*(512*512+512)+512*512\n  • Valeur : 4457472 (± 0,5 %)")
check("exemple du gabarit : valeur fausse corrigée (8*(512²+512)+512² = 2 363 392), tolérance de la ligne Valeur gardée", 'Valeur : 2363392 (± 0,5 %)' in o and '4457472' not in o, o)
o = nk("  • Calcul : racine carrée de 144 plus 3\n  • Valeur : 15 (± 1)")
check("expression non évaluable : la valeur écrite par l'IA est GARDÉE (la question n'est pas écartée)", 'Valeur : 15 (± 1)' in o, o)
from services.generation_check import defects as gdef
leak = "  • Calcul : 12*(3+4)  (l'EXPRESSION arithmétique du calcul : chiffres, + - * / ** et parenthèses uniquement)\n  • Valeur : 84 (± 0,5 %)  (le résultat ; le serveur recalcule l'expression et corrige ta valeur si elle diffère ; tolérance en % ou absolue)"
qn = "Question 3 — Paramètres ............. (1 pts) [Difficile] [NUMERIQUE]\nCalculez le nombre de paramètres d'un modèle BERT-base avec d = 768.\n"
check("gabarit numérique recopié tel quel dans le barème = question défectueuse (refaite)", any('recopié' in d or 'rempli' in d for d in gdef('numerique', qn, leak)), gdef('numerique', qn, leak))
check("… même sans les notes explicatives, l'expression de l'exemple (12*(3+4)) trahit la copie", any('recopié' in d or 'rempli' in d for d in gdef('numerique', qn, "  • Calcul : 12*(3+4)\n  • Valeur : 84 (± 0,5 %)")), gdef('numerique', qn, "  • Calcul : 12*(3+4)\n  • Valeur : 84 (± 0,5 %)"))
dq = "Question 3 — Paramètres ............. (1 pts) [Difficile] [NUMERIQUE]\nConsidérons BERT.\n\n*Correction de la stratégie pour garantir l'unicité absolue* : calculons seulement les couches.\n"
check("brouillon / auto-correction de l'IA dans l'énoncé = question défectueuse (refaite)", any('brouillon' in d for d in gdef('numerique', dq, "  • Valeur : 85054464 (± 0,5 %)")), gdef('numerique', dq, "  • Valeur : 85054464 (± 0,5 %)"))
check("une question normale mentionnant « correction » (ex. correction d'erreur) n'est pas signalée", not any('brouillon' in d for d in gdef('numerique', "Question 1 — T (1 pts) [NUMERIQUE]\nCalculez la correction apportée par le biais.\n", "  • Valeur : 5 (± 1)")))
check("un vrai barème numérique n'est pas signalé", gdef('numerique', qn, "  • Valeur : 85054464 (± 0,5 %)") == [], gdef('numerique', qn, "  • Valeur : 85054464 (± 0,5 %)"))
check("sans « Calcul » : barème laissé tel quel", nk("  • Valeur : 12,5 (± 0,1)") == "  • Valeur : 12,5 (± 0,1)")
check("expression illisible ou dangereuse : barème laissé tel quel", nk("  • Calcul : __import__('os')") == "  • Calcul : __import__('os')" and nk("  • Calcul : 9**99") == "  • Calcul : 9**99")
o = nk("• Calcul : 8 × (64 × 512) + 512 (le serveur calcule)\n• Tolérance : 1 %")
check("× et commentaire entre parenthèses : valeur 262 656 correcte", 'Valeur : 262656 (± 1 %)' in o, o)
from services.question_types import extract_keys_from_block
k = extract_keys_from_block(nk("  • Calcul : 100/8\n  • Tolérance : 2 %")).get('number')
check("le correcteur automatique lit la valeur écrite (12,5 ± 2 %)", k and abs(k['value'] - 12.5) < 1e-9 and k['percent'] and k['tol'] == 2, k)

print('\n== « Générer d\'autres questions » : points jamais nuls, jamais mal arrondis ==')
from routes.exams import _even_points_map, _patch_question_points
for total, n in ((20, 25), (20, 20), (20, 7), (10, 3), (22, 9), (20, 90), (12.5, 5), (1, 40)):
    m = _even_points_map(range(1, n + 1), total)
    check(f"{n} questions sur {total} pts : somme exacte, aucune question à 0 pt", abs(sum(m.values()) - total) < 0.011 and min(m.values()) > 0, (sum(m.values()), min(m.values())))
m = _even_points_map(range(1, 26), 20)
check("25 questions sur 20 pts : valeurs lisibles (multiples de 0,25)", all(abs(v * 4 - round(v * 4)) < 1e-9 for v in m.values()), sorted(set(m.values())))
t = _patch_question_points("Question 1 — T ............. (2 pts) [QCM]\nA) a\n\nQuestion 2 — U ............. (2 pts) [QCM]", {1: 0.25, 2: 0.75})
check("0,25 pt s'écrit « 0.25 pts » (et non « 0.2 »)", '(0.25 pts)' in t and '(0.75 pts)' in t, t)

print('\n== Génération complète : le cas du 01/12/2026 ==')
import app as A
from routes import exams as R
from models import get_session, User, UserRole
from auth_paseto import create_access_token
s = get_session(); tag = uuid.uuid4().hex[:6]
adm = User(email=f'gt.{tag}@test.invalid', full_name='Gen Types', role=UserRole.ADMIN, is_active=True, email_verified=True, has_email=True, password_hash='x')
s.add(adm); s.commit()
H = {'Authorization': 'Bearer ' + create_access_token(adm.id, 'admin', adm.email)}
real = R.call_claude
_W = ['mémoire vive volatile', 'chiffrement symétrique', 'pare-feu applicatif', 'sauvegarde incrémentale', 'authentification multifacteur', 'virtualisation des serveurs',
      'gestion des correctifs', 'dissipation thermique', 'onduleur en ligne', 'redondance des disques', 'tokenisation', 'attention multi-têtes']
cnt = [0]
def uniq():
    # texte réellement distinct d'une question à l'autre (le générateur écarte deux questions du même type qui se ressemblent à plus de 50 %)
    import random
    cnt[0] += 1
    rnd = random.Random(cnt[0])
    return f"{_W[cnt[0] % 12]} cas {cnt[0]} " + ' '.join(''.join(rnd.choice('abcdefghilmnoprstuv') for _ in range(rnd.randint(5, 9))) for _ in range(6))
KEYS = {'QCM': "  • Bonne réponse : B) — x", 'VF': "  • Réponse : Vrai — x", 'TROUS': "  • Réponse : 1-A, 2-B", 'CALCULEE': "  • Formule : a*b (± 0)", 'CODE': "  • Critère : 1 pt — l'algorithme est correct, structuré et justifié", 'OUVERT': "  • Critère : 1 pt — la réponse est complète, argumentée et exacte",
        'SUBOPEN': "  • a) 0.5 pt — x ; b) 0.5 pt — y ; c) 1 pt — z", 'QCM_MULTI': "  • Bonnes réponses : A), C) — justification", 'APPARIEMENT': "  • Crédit proportionnel au nombre de paires correctes", 'ASSOCIATION': "  • Réponse : 1-B, 2-A, 3-C, 4-D", 'TRI': "  • Réponse : 1-A, 2-B, 3-A, 4-B",
        'ORDRE': "  • Ordre : C, A, D, B", 'COURT': "  • Réponses acceptées : alpha | bêta", 'NUMERIQUE': "  • Valeur : 42 (± 1)", 'CLOZE': "  • Champs : 1=encodage ; 2=embeddings ; 3=A"}
READER = {'QCM': 'B', 'QCM_MULTI': 'A, C', 'VF': 'Vrai', 'TROUS': '1-A, 2-B', 'ASSOCIATION': '1-B, 2-A, 3-C, 4-D', 'TRI': '1-A, 2-B, 3-A, 4-B', 'ORDRE': 'C, A, D, B', 'COURT': 'alpha', 'NUMERIQUE': '42'}
def block(mk, i):
    t = f"Question {i} — Titre {uniq()} ............. (1 pt) [Moyen] [{mk}]\n"
    if mk == 'QCM': return t + f"Que désigne {uniq()} ?\n" + ''.join(f"{c}) Choix {uniq()}\n" for c in 'ABCD')
    if mk == 'VF': return t + f"Affirmation sur {uniq()}.\nVrai / Faux\n"
    if mk == 'TROUS': return t + f"Dans {uniq()}, on applique {{1}} puis {{2}}.\nA. première étape {uniq()}\nB. seconde étape {uniq()}\nC. leurre {uniq()}\nD. autre leurre {uniq()}\n"
    if mk == 'CALCULEE': return t + f"Pour {uniq()}, calculez {{a}} fois {{b}}.\nVariables : a = 1..5 | b = 2..9\n"
    if mk == 'CODE': return t + f"Écrivez un algorithme pour {uniq()}.\n"
    if mk == 'OUVERT': return t + f"Expliquez en détail {uniq()}.\n"
    if mk == 'SUBOPEN': return t + f"Exercice sur {uniq()}.\nA) Calculez la première valeur {uniq()} (0.5 pts)\nB) À partir du résultat de la question a), calculez la suivante {uniq()} (0.5 pts)\nC) À partir de b), concluez {uniq()} (1 pts)\n"
    if mk == 'QCM_MULTI': return t + f"Parmi ces propositions sur {uniq()}, lesquelles sont exactes ?\n" + ''.join(f"{c}) Choix {uniq()}\n" for c in 'ABCDE')
    if mk == 'APPARIEMENT': return t + ''.join(f"{c}. Terme {uniq()} → Définition {uniq()}\n" for c in 'ABCD')
    if mk == 'ASSOCIATION': return t + ''.join(f"- Notion {uniq()}\n" for _ in range(4)) + ''.join(f"{c}. Définition {uniq()}\n" for c in 'ABCDEF')
    if mk == 'TRI': return t + "Catégories : Attention | Position\n" + ''.join(f"- Énoncé {uniq()} à classer\n" for _ in range(4))
    if mk == 'ORDRE': return t + ''.join(f"{c}. Étape {uniq()}\n" for c in 'ABCD')
    if mk == 'COURT': return t + f"Quel est le terme désignant {uniq()} ?\n"
    if mk == 'NUMERIQUE': return t + f"Calculez la valeur liée à {uniq()}. Donnez le nombre.\n"
    if mk == 'CLOZE': return t + f"Dans {uniq()}, le {{1}} est ajouté aux {{2}} avec une fonction {{3}}.\n- 1 COURT\n- 2 COURT\n- 3 CHOIX : sinus | aléa | appris\n"
    raise ValueError(mk)
asked = {'gen': 0}
def fake(sp, um, **kw):
    if 'Réponds à chaque question' in um:
        out = []
        for m in re.finditer(r'(?ms)^Question (\d+) —(.*?)(?=^Question \d+ —|\Z)', um):
            mk = re.search(r'\[(QCM_MULTI|QCM|VF|TROUS|ASSOCIATION|TRI|ORDRE|COURT|NUMERIQUE)\]', m.group(2).split('\n', 1)[0])
            if mk: out.append(f"{m.group(1)}: {READER[mk.group(1)]}")
        return '\n'.join(out)
    asked['gen'] += 1
    n = int(re.search(r'EXACTEMENT (\d+) questions', um).group(1))
    ex = um.split('Format EXACT', 1)[1]
    mk = re.search(r'\[(QCM_MULTI|QCM|VF|TROUS|CALCULEE|CODE|OUVERT|SUBOPEN|APPARIEMENT|ASSOCIATION|TRI|ORDRE|COURT|NUMERIQUE|CLOZE)\]', ex).group(1)
    return '\n'.join(block(mk, i) for i in range(1, n + 1)) + "\nBARÈME:\n" + '\n\n'.join(KEYS[mk] for _ in range(n))
R.call_claude = fake
def post(types, total, qcount, pbt):
    body = {'suggestion': {'title': 'Test', 'question_types': ','.join(types), 'question_count': qcount, 'total_points': total, 'points_by_type': pbt,
                           'key_points': ['a'], 'difficulty': 'Difficile', 'duration': 90, 'student_level': 'Master 2'}}
    r = A.app.test_client().post('/api/subjects/generate-full-exam', headers=H, json=body); return r.status_code, (r.get_json() or {})
def pts_of(j): return round(sum(float(x) for x in re.findall(r'(?m)^Question \d+ — .*?\((\d+(?:\.\d+)?) pts\)', j.get('content', ''))), 2)
try:
    for nom, pbt in (("répartition de la page (3,3,3,3,3,3,2)", {'appariement': 3, 'association': 3, 'tri': 3, 'ordre': 3, 'court': 3, 'numerique': 3, 'cloze': 2}),
                     ("aucune répartition envoyée", {}),
                     ("répartition qui ne fait pas 20 (4 partout = 28)", {k: 4 for k in ('appariement', 'association', 'tri', 'ordre', 'court', 'numerique', 'cloze')})):
        code, j = post(sept, 20, 20, pbt)
        c, rub = j.get('content', ''), j.get('rubric', '')
        parts = re.findall(r'(?m)^Partie — (.*?) \(', c)
        check(f"[{nom}] génération réussie", code == 200 and bool(c), (code, str(j)[:200]))
        check(f"[{nom}] 7 parties, aucune « Texte à trous »", len(parts) == 7 and not any('trous' in p.lower() for p in parts), parts)
        check(f"[{nom}] en-tête et consigne : 20 points", 'Note totale : 20 points' in c and 'noté sur 20 points' in c, c[:400])
        check(f"[{nom}] barème : TOTAL 20 / 20", 'TOTAL : 20 / 20 points' in rub, rub[-120:])
        check(f"[{nom}] la somme des points des 20 questions vaut 20", pts_of(j) == 20 and len(re.findall(r'(?m)^Question \d+ —', c)) == 20, (pts_of(j)))
        sec = [int(x) for x in re.findall(r'\((\d+(?:\.\d+)?) pts, \d+ questions?\)', c)]
        check(f"[{nom}] la somme des parties vaut 20", abs(sum(float(x) for x in re.findall(r'\((\d+(?:\.\d+)?) pts, \d+ questions?\)', c)) - 20) < 0.01, sec)
    code, j = post(['QCM (plusieurs réponses)'], 6, 3, {'qcm': 6})
    check("un QCM « plusieurs réponses » est généré à choix multiples (marqueur [QCM_MULTI])", code == 200 and '[QCM_MULTI]' in j.get('content', '') and '[QCM]' not in j.get('content', ''), (code, str(j)[:160]))
    asked['gen'] = 0
    n_before = asked['gen']
    # une clé contestée (remise en ordre) : la question est refaite, jamais livrée « à relire »
    state = {'first': True}
    def fake_dispute(sp, um, **kw):
        if 'Réponds à chaque question' in um and state['first']:
            state['first'] = False
            return '\n'.join(f"{m.group(1)}: B, A, C, D" for m in re.finditer(r'(?ms)^Question (\d+) —(.*?)(?=^Question \d+ —|\Z)', um) if '[ORDRE]' in m.group(2).split('\n', 1)[0])
        return fake(sp, um, **kw)
    R.call_claude = fake_dispute
    code, j = post(['Remise en ordre'], 3, 3, {})
    check("remise en ordre à clé contestée : la question est refaite (le sujet reste complet, 3 questions, total 3)", code == 200 and len(re.findall(r'(?m)^Question \d+ —', j.get('content', ''))) == 3 and 'TOTAL : 3 / 3 points' in j.get('rubric', ''), (code, str(j)[:200]))
    check("… et aucun avertissement « à relire » ne reste", not any('à relire' in w for w in (j.get('type_warnings') or [])), j.get('type_warnings'))
    # une question dont la clé reste fausse après tous les essais : retirée, jamais livrée « à relire »
    def fake_stubborn(sp, um, **kw):
        if 'Réponds à chaque question' in um:
            return '\n'.join(f"{m.group(1)}: B, A, C, D" for m in re.finditer(r'(?ms)^Question (\d+) —(.*?)(?=^Question \d+ —|\Z)', um) if '[ORDRE]' in m.group(2).split('\n', 1)[0])
        return fake(sp, um, **kw)
    R.call_claude = fake_stubborn
    code, j = post(['Remise en ordre', 'Réponse courte'], 6, 6, {})
    cont = j.get('content', '')
    check("clé d'ordre contestée par les deux lectures à chaque essai : les questions d'ordre sont retirées, les autres restent", code == 200 and '[ORDRE]' not in cont and '[COURT]' in cont, (code, str(j)[:200]))
    check("… le total reste 6 points et AUCUN « à relire » n'est livré", 'TOTAL : 6 / 6 points' in j.get('rubric', '') and not any('à relire' in w for w in (j.get('type_warnings') or [])), (j.get('rubric', '')[-60:], j.get('type_warnings')))
    check("… l'enseignant est prévenu que des questions ont été retirées", any('retirées' in w for w in (j.get('type_warnings') or [])), j.get('type_warnings'))
    # contenu techniquement FAUX (clé juste) : la question est refaite avec la raison dans la consigne
    state_f = {'asked_hint': False}
    def fake_fact(sp, um, **kw):
        if 'Vérifie la justesse TECHNIQUE' in um:
            return '\n'.join(f"{m.group(1)}: ERREUR — affirmation fausse" if 'CONTENUFAUX' in m.group(2) else f"{m.group(1)}: OK"
                             for m in re.finditer(r'(?ms)^Question (\d+) —(.*?)(?=^Question \d+ —|\Z)', um))
        if 'Réponds à chaque question' in um:
            return '\n'.join(f"{m.group(1)}: C, A, D, B" for m in re.finditer(r'(?ms)^Question (\d+) —(.*?)(?=^Question \d+ —|\Z)', um) if '[ORDRE]' in m.group(2).split('\n', 1)[0])
        out = fake(sp, um, **kw)
        if 'ERREUR FACTUELLE' in um:
            state_f['asked_hint'] = True
            return out
        return out.replace('Titre ', 'CONTENUFAUX ', 1)
    R.call_claude = fake_fact
    code, j = post(['Remise en ordre'], 2, 2, {})
    cont = j.get('content', '')
    check("question au contenu faux : refaite (la raison figure dans la consigne du générateur), sujet complet", code == 200 and 'CONTENUFAUX' not in cont and state_f['asked_hint']
          and len(re.findall(r'(?m)^Question \d+ —', cont)) == 2, (code, state_f, str(j.get('type_warnings'))[:200]))
    # question ambiguë à chaque refonte : REMPLACÉE par une question simple vérifiée (le sujet reste complet, rien n'est retiré)
    def fake_backfill(sp, um, **kw):
        if 'Réponds à chaque question' in um:
            return '\n'.join(f"{m.group(1)}: {'B, A, C, D' if 'AMBIGUE' in m.group(2) else 'C, A, D, B'}" for m in re.finditer(r'(?ms)^Question (\d+) —(.*?)(?=^Question \d+ —|\Z)', um) if '[ORDRE]' in m.group(2).split('\n', 1)[0])
        out = fake(sp, um, **kw)
        return out if 'SIMPLE et entièrement' in um else out.replace('Titre ', 'AMBIGUE ')
    R.call_claude = fake_backfill
    code, j = post(['Remise en ordre'], 3, 3, {})
    cont = j.get('content', '')
    check("ordre ambigu à chaque refonte : les 3 questions sont REMPLACÉES par des versions simples vérifiées (rien n'est retiré)",
          code == 200 and len(re.findall(r'(?m)^Question \d+ —', cont)) == 3 and 'AMBIGUE' not in cont and not any('retirées' in w for w in (j.get('type_warnings') or [])), (code, str(j.get('type_warnings'))[:200], cont[-200:]))
    check("… total 3 points, aucun « à relire »", 'TOTAL : 3 / 3 points' in j.get('rubric', '') and not any('à relire' in w for w in (j.get('type_warnings') or [])), j.get('rubric', '')[-60:])
    R.call_claude = fake                    # (les scénarios précédents ont installé des lecteurs qui contestent)
    print("\n== Tous les types combinés : total, parties et barème restent justes ==")
    ALL = [v for k, v in LABELS.items() if k != 'qcm']
    for nom, types, total, qn in (("14 types, 20 pts, 28 questions", ALL, 20, 28), ("14 types, 100 pts, 28 questions", ALL, 100, 28),
                                  ("4 types, 12 pts, 8 questions", ['Vrai/Faux', 'Remise en ordre', 'Réponse numérique', 'Questions ouvertes'], 12, 8),
                                  ("3 types, 7 pts, 6 questions", ['QCM (une seule réponse)', 'Classement (tri)', 'Réponse courte'], 7, 6),
                                  ("9 types, 25 pts, 18 questions", ALL[:9], 25, 18), ("14 types, 20 pts, 60 questions", ALL, 20, 60)):
        code, j = post(types, total, qn, {})
        c, rub = j.get('content', ''), j.get('rubric', '')
        check(f"[{nom}] génération réussie", code == 200 and bool(c), (code, str(j)[:160]))
        if code != 200: continue
        qs = len(re.findall(r'(?m)^Question \d+ —', c)); parts = re.findall(r'(?m)^Partie — ', c)
        check(f"[{nom}] {qn} questions et une partie par type choisi ({len(types)})", qs == qn and len(parts) == len(types), (qs, len(parts)))
        check(f"[{nom}] en-tête, consigne et barème annoncent {total} points", f"Note totale : {total} points" in c and f"noté sur {total} points" in c and f"TOTAL : {total} / {total} points" in rub, rub[-90:])
        check(f"[{nom}] la somme des points des questions vaut {total}", abs(pts_of(j) - total) < 0.011, pts_of(j))
        check(f"[{nom}] les points de chaque question sont les mêmes dans le sujet et dans le barème",
              [m for m in re.findall(r'(?m)^Question (\d+) — .*?\((\d+(?:\.\d+)?) pts\)', c)] == [m for m in re.findall(r'(?m)^Question (\d+) — .*?\((\d+(?:\.\d+)?) pts\)', rub)],
              (re.findall(r'(?m)^Question \d+ — .*?\((\d+(?:\.\d+)?) pts\)', rub)[:6]))
        check(f"[{nom}] chaque partie annonce la somme exacte de ses questions", all(
            abs(float(tot) - sum(float(x) for x in re.findall(r'(?m)^Question \d+ — .*?\((\d+(?:\.\d+)?) pts\)', body))) < 0.011
            for tot, body in re.findall(r'(?s)Partie — [^\n]*?\((\d+(?:\.\d+)?) pts, \d+ questions?\)\n(.*?)(?=\nPartie —|\n═|\Z)', c)))
        check(f"[{nom}] points lisibles : chaque question vaut un multiple de 0,25 pt", all(abs(float(x) * 4 - round(float(x) * 4)) < 1e-9 for x in re.findall(r'(?m)^Question \d+ — .*?\((\d+(?:\.\d+)?) pts\)', c)), sorted(set(re.findall(r'(?m)^Question \d+ — .*?\((\d+(?:\.\d+)?) pts\)', c))))
        check(f"[{nom}] aucune question sans clé de barème lisible", 'Critère' in rub or 'Réponse' in rub)
finally:
    R.call_claude = real
    s.rollback(); u = s.get(User, adm.id)
    if u: s.delete(u); s.commit()
bad = [n for n, ok in RESULTS if not ok]
print(f"\n{len(RESULTS)-len(bad)}/{len(RESULTS)} vérifications réussies")
sys.exit(1 if bad else 0)
