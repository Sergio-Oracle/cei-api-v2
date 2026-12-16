"""Examen 271 (15/12/2026) : « Numéro(s) de question en double : 1, 2 » + « le barème décrit des questions absentes du sujet : 4, 5, 6 ».
Causes : (1) la numérotation repartait de 1 dans le cas pratique (UNE seule reprise : jamais renumérotée) ; (2) un cas pratique sans question numérotée
(« Travail à faire : … ») n'était affiché à personne ; (3) les points « (1 point) » du document n'étaient pas lus : le barème de l'IA (4/8/8) faussait la note ;
(4) « 1.Consignes » / « 2.Contexte » lus comme des questions.
    cd cei-api-v2 && .venv-base/bin/python scripts/test_sujet_numerotation.py"""
import os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); os.chdir(ROOT)
from dotenv import load_dotenv; load_dotenv('.env')
import logging; logging.disable(logging.CRITICAL)
import app  # noqa
from services.subject_normalizer import normalize
from services.subject_check import analyze
from services.points_total import document_points, align_rubric_to_document_points
from routes.exams import _parse_subject_blocks_ordered, _question_points_map
ok = bad = 0
def check(n, cond, extra=''):
    global ok, bad
    if cond: ok += 1; print('  ✔', n)
    else: bad += 1; print('  ✘', n, extra)
def nums(c): return [b.get('num') for b in _parse_subject_blocks_ordered(c) if b.get('type') not in ('section', 'text')]

IFRS = """EXAMEN DE NORMES
I. QUESTIONS DE COURS
Répondez succinctement aux questions suivantes :
1. Qu'est-ce qu'un impôt différé ? (1 point) [OUVERT]
2. Quelles sont les classifications des charges ? (2 points) [OUVERT]
3. Quelle est la différence entre dépréciation et provisions ? (2 points) [OUVERT]

II. CAS PRATIQUE 1 :
Le salaire brut mensuel du directeur financier s'élève à 900 000 FCFA.
Travail à faire : Faire les traitements comptables nécessaires (5 points)

III. CAS PRATIQUE 2 :
On vous fournit les éléments suivants concernant le bilan de la SA RAMA :
- Actifs courants
- Passifs courants
Travail à faire :
1. Pour chacune de ces catégories, préciser son emplacement dans le bilan ? (5 points) [OUVERT]
2. Présenter le bilan de la SA RAMA ? (5 points) [OUVERT]"""
RUB = """=== BARÈME DE NOTATION ===
Question 1 (4 pts) :
  Critère 1 : 4 pt — Définition

Question 2 (8 pts) :
  Critère 1 : 4 pt — Nature
  Critère 2 : 4 pt — Fonction

Question 3 (8 pts) :
  Critère 1 : 8 pt — Distinction

Question 4 (5 pts) :
  Critère 1 : 5 pts — Traitement

Question 5 (5 pts) :
  Critère 1 : 5 pts — Classement

Question 6 (5 pts) :
  Critère 1 : 5 pts — Bilan

Total : 20 points"""
n1, notes = normalize(IFRS)
check('cas pratique sans numéro + reprise unique : questions 1 à 6 dans l\'ordre', nums(n1) == ['1', '2', '3', '4', '5', '6'], nums(n1))
check('plus aucun défaut signalé (double / absent du sujet)', not [i for i in analyze(n1, RUB)['issues'] if i['level'] in ('error', 'warn')])
check('la consigne « Travail à faire » est devenue une question ouverte', 'Question 4. Faire les traitements comptables nécessaires (5 points) [OUVERT]' in n1)
check('l\'énoncé du cas pratique reste affiché avec sa question', all((b.get('context') or {}).get('text') for b in _parse_subject_blocks_ordered(n1) if b.get('num') in ('4', '5', '6')))
check('« Travail à faire : » seul devant des questions numérotées reste un simple intitulé (pas de question en plus)', 'Travail à faire :' in n1 and len(nums(n1)) == 6)
check('idempotent (relancer ne change plus rien)', normalize(n1)[0] == n1)
check('points du document lus (1 point / 2 points / 5 points)', document_points(n1) == {'1': 1.0, '2': 2.0, '3': 2.0, '4': 5.0, '5': 5.0, '6': 5.0}, document_points(n1))
check('la notation lit les points du document, pas ceux de l\'IA (4/8/8)', _question_points_map(n1, RUB) == {'1': 1.0, '2': 2.0, '3': 2.0, '4': 5.0, '5': 5.0, '6': 5.0}, _question_points_map(n1, RUB))
r2, ch = align_rubric_to_document_points(n1, RUB)
check('le barème est aligné sur les points du document (total 20)', 'Question 1 (1 pts)' in r2 and 'Question 2 (2 pts)' in r2 and set(ch) == {'1', '2', '3'} and not [i for i in analyze(n1, r2)['issues'] if i['level'] == 'info'])
check('barème déjà conforme : inchangé', align_rubric_to_document_points(n1, r2)[1] == {})
# deux cas pratiques sans numéro de suite
TWO = "Examen\nI. QUESTIONS\n1. Définir A ? [OUVERT]\n2. Définir B ? [OUVERT]\nII. CAS PRATIQUE 1 :\nDonnées.\nTravail à faire : calculer la marge brute (4 points)\nIII. CAS PRATIQUE 2 :\nAutres données.\nTravail à faire : établir le bilan complet (6 points)\n"
n2 = normalize(TWO)[0]
check('deux cas pratiques sans numéro : 1 à 4, tous différents', nums(n2) == ['1', '2', '3', '4'], nums(n2))
# titres numérotés
HEAD = "Cas pratique\n1.Consignes\nLisez bien.\n2.Contexte général\nLa société X.\nPartie I (5 points)\n3. Identifiez la structure ? [OUVERT]\n4. Citez deux avantages ? [OUVERT]\n5. Calculez la marge sur coûts variables ? [OUVERT]\n"
n3, notes3 = normalize(HEAD)
check('« 1.Consignes » et « 2.Contexte » ne sont plus des questions', nums(n3) == ['3', '4', '5'] and 'Consignes' in n3 and '1.Consignes' not in n3, nums(n3))
check('une vraie question qui parle de consignes reste une question', nums(normalize("1. Quelles sont les consignes de sécurité ? [OUVERT]\n2. Définir X ? [OUVERT]")[0]) == ['1', '2'])
# garde-fous : on ne touche pas à ce qui n'est pas un sujet d'examen
COURSE = "Plan du cours\n1. Introduction\nTexte.\n2. Les origines\nTexte.\n1. Rappels\nTexte.\n2. Suite\nTexte.\n"
check('document de cours (listes numérotées, aucune question) : jamais réécrit', normalize(COURSE)[0] == COURSE)
check('une reprise isolée sans titre de partie ni preuve d\'examen n\'est pas devinée', normalize("a\n1. x\n2. y\n1. z\n")[0] == "a\n1. x\n2. y\n1. z\n")
# références à ne jamais renuméroter
REF = "Examen\n1. Q un ? [OUVERT]\n2. Q deux ? [OUVERT]\n001-2023-CM-UEMOA relative aux comptes\n802.11ax Wi-Fi 6\n"
check('lignes de référence / norme jamais réécrites', '001-2023-CM-UEMOA' in normalize(REF)[0] and '802.11ax' in normalize(REF)[0])

# ── correction automatique d'un sujet enregistré ──
from services.subject_autofix import autofix
c2, r3, chg = autofix(IFRS, RUB)
check('autofix : numérotation + points corrigés en une fois', nums(c2) == ['1', '2', '3', '4', '5', '6'] and 'Question 1 (1 pts)' in r3 and len(chg) >= 3, chg)
check('autofix idempotent : rien de plus à corriger', autofix(c2, r3)[2] == [])
QCM = "Examen\n1. Une question ? [QCM]\na. Un\nb. Deux\nc. Trois\n2. Autre question ? [QCM]\na. Un\nb. Deux\nc. Trois\n3. Troisième question ? [QCM]\na. Un\nb. Deux\nc. Trois\n"
RB = "=== BARÈME ===\nQuestion 1 (1 pt) :\n  Réponses multiples : Bonnes réponses : a), b)\nQuestion 2 (1 pt) :\n  Réponse unique : Bonne réponse : c)\nQuestion 3 (1 pt) :\n  Réponse unique : Bonne réponse : a)\n"
c4, r4, chg4 = autofix(QCM, RB)
check('QCM à plusieurs bonnes réponses dans le barème → [QCM_MULTI] (les autres inchangés)', '1. Une question ? [QCM_MULTI]' in c4 and '2. Autre question ? [QCM]' in c4, chg4)

# ── la route (examen réel de la base locale, supprimé ensuite) ──
from datetime import datetime, timedelta
from models import get_session, User, UserRole, Subject, OnlineExam
import auth_paseto; auth_paseto.init_paseto()
from auth_paseto import create_access_token
s = get_session(); adm = s.query(User).filter(User.role == UserRole.ADMIN).first(); stud = s.query(User).filter(User.role == UserRole.STUDENT).first()
H = {'Authorization': 'Bearer ' + create_access_token(adm.id, adm.role.value, adm.email or 'x@x.sn')}
HS = {'Authorization': 'Bearer ' + create_access_token(stud.id, stud.role.value, stud.email or 'x@x.sn')}
subj = Subject(title='TEST autofix', content=IFRS, rubric=RUB, creator_id=adm.id); s.add(subj); s.flush()
subj.content = IFRS                                   # l'enregistrement normalise : on remet le contenu d'origine pour tester la route
s.commit(); s.execute(__import__('sqlalchemy').text("update subjects set content=:c where id=:i"), {'c': IFRS, 'i': subj.id}); s.commit()
ex = OnlineExam(subject_id=subj.id, title='TEST autofix', duration_minutes=60, start_time=datetime.utcnow() + timedelta(days=3), end_time=datetime.utcnow() + timedelta(days=3, hours=1), status='SCHEDULED', created_by_id=adm.id)
s.add(ex); s.commit(); eid, sid = ex.id, subj.id
cl = app.app.test_client()
try:
    r = cl.get(f'/api/online_exams/{eid}/subject_check', headers=H); check('avant : le contrôle signale la numérotation', any(i['level'] == 'error' for i in r.get_json()['issues']), r.get_json())
    r = cl.post(f'/api/online_exams/{eid}/subject_autofix', headers=HS); check('un étudiant ne peut pas corriger (403)', r.status_code == 403)
    r = cl.post(f'/api/online_exams/{eid}/subject_autofix', headers=H); j = r.get_json()
    check('correction automatique (200) : plus aucun défaut', r.status_code == 200 and j['changes'] and not [i for i in j['report']['issues'] if i['level'] in ('error', 'warn')], j)
    s.expire_all(); sj = s.get(Subject, sid)
    check('le sujet enregistré est corrigé (1 à 6, points du document)', nums(sj.content) == ['1', '2', '3', '4', '5', '6'] and 'Question 1 (1 pts)' in sj.rubric)
    r = cl.post(f'/api/online_exams/{eid}/subject_autofix', headers=H); check('relancer : rien à changer', r.status_code == 200 and r.get_json()['changes'] == [])
    from models import ExamAttempt
    at = ExamAttempt(exam_id=eid, student_id=stud.id); s.add(at); s.commit()
    r = cl.post(f'/api/online_exams/{eid}/subject_autofix', headers=H); check('refusé (409) dès qu\'un étudiant a commencé', r.status_code == 409)
    s.delete(at); s.commit()
finally:
    s.expire_all()
    s.query(OnlineExam).filter(OnlineExam.id == eid).delete(); s.commit()
    s.query(Subject).filter(Subject.id == sid).delete(); s.commit(); s.close()
print(f'{ok}/{ok + bad} vérifications réussies'); sys.exit(1 if bad else 0)
