"""Non-régression : un sujet LaTeX (matrices, options numérotées, « Question N » seul sur sa ligne, tableau de réponses « Q1 R3 ») est reproduit fidèlement.
Incident du 11/12/2026 (Examen TEST P9S1) : matrices en « (voir l'image) », accents cassés, options devenues des sous-questions ouvertes, corrigé visible.
    cd cei-api-v2 && .venv-base/bin/python scripts/test_sujet_latex_p9s1.py"""
import os, re, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)
import utils
from services.subject_normalizer import extract_answer_table, apply_table_keys, normalize
from services.type_detector import detect_and_annotate
ok = bad = 0
def check(name, cond):
    global ok, bad
    if cond: ok += 1; print('  ✔', name)
    else: bad += 1; print('  ✘', name)
rep = []
raw = utils.extract_text_from_pdf(os.path.join(ROOT, 'scripts', 'fixtures', 'examen_p9s1_matrices_annexes.pdf'), math_report=rep)
check('matrices lues en LaTeX (pmatrix), une seule ligne en image', raw.count('\\begin{pmatrix}') >= 30 and raw.count("(voir l'image)") == 1)
check('≠ et accents corrects, aucun « (cid:3) »', '\\neq' in raw and '(cid:' not in raw and 'décomposable' in raw and 'itération' in raw)
text, keys = extract_answer_table(raw)
check('tableau de réponses extrait (10 clés) et retiré du sujet', len(keys) == 10 and keys[1] == 1 and keys[3] == 5 and 'Q1 R1' not in text and 'Réponses au' not in text)
out, _ = detect_and_annotate(text)
heads = re.findall(r'(?m)^Question (\d+)\. .*?(\[[A-Z_]+\])?$', out)
nums = [int(n) for n, _ in heads]
check('questions 1 à 11 dans l\'ordre, sans décalage', nums == list(range(1, 12)))
types = {}
for l in out.split('\n'):
    m = re.match(r'Question (\d+)\.', l); t = re.search(r'\[([A-Z_]+)\]\s*$', l)
    if m and t: types[int(m.group(1))] = t.group(1)
check('Q1 à Q10 = QCM_MULTI, Q11 = OUVERT', all(types.get(i) == 'QCM_MULTI' for i in range(1, 11)) and types.get(11) == 'OUVERT')
check('chaque QCM a ses propositions A) B) C)…', len(re.findall(r'(?m)^[A-E]\) ', out)) >= 44)
check('consignes de l\'exercice 2 gardées dans la question 11 (pas de questions 12+)', 'Question 12' not in out and 'la trace' in out)
r, done = apply_table_keys("Question 1 (2 pts) :\n  Réponse : B) — blabla faux\nQuestion 2\nsans points\nTotal : 4", {1: ['A'], 2: ['C']})
check('clé du tableau réécrite, entrée sans points laissée intacte', 'Bonne réponse : A)' in r and 'blabla' not in r and 'sans points' in r and done == [1])
n, _ = normalize("Question 1. a\nA) x\nB) y\nQuestion 2. b\nA) x\nB) y\nQuestion 3. c\nA) x\nB) y\nExercice 3.1 : [OUVERT]\n1. a\n2. b")
check('« Exercice 3.1 : [OUVERT] » (cours) jamais transformé', 'Question 4' not in n)
print(f'{ok}/{ok + bad} vérifications réussies'); sys.exit(1 if bad else 0)
