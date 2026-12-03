#!/usr/bin/env python
"""Import d'un énoncé + corrigé annoté « Réponse : D, E » (examen 256, UFC, 03/12/2026) : barème écrit SANS IA, type « plusieurs réponses » déduit de la consigne,
« tout ou rien » déduit de la consigne, titre « 2.3 QCM » non pris pour une question, formules perdues refusées dès l'import, examen refusé sur un sujet en erreur.

    cd cei-api-v2 && .venv-base/bin/python scripts/test_import_corrige_multi.py"""
import os, re, sys, uuid
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app as A
from routes import exams as R
from services.corrige_reader import read_inline_keys
from services.subject_normalizer import consigne_flags, rubric_from_inline_keys
from services.type_detector import detect_and_annotate
from services.subject_check import analyze

RESULTS = []
def check(nom, ok, detail=''):
    RESULTS.append((nom, bool(ok)))
    print(('  ✔ ' if ok else '  ✘ ') + nom + (f'  — {detail!r}' if not ok else ''))

def blocks(txt): return [b for b in R._parse_subject_blocks_ordered(txt) if b.get('type') not in ('section', 'description', 'text')]

# ── 1. Extrait RÉEL du PDF (texte tel que l'extraction le donne : indices éclatés sur des lignes isolées) ─────────────────────────────────────────────
REEL = r'''UN CHK/ 2 MAI / UFC Dr O. Diop
2025–2026
Examen Analyse 3
Systèmes linéaires
2.3 QCM
Donnez-vous une heure pour répondre à ce questionnaire. Les 10 questions sont indépen-
dantes. Pour chaque question, 5 affirmations sont proposées, parmi lesquelles 2 sont vraies et
3 sont fausses. Pour chaque question, cochez les 2 affirmations que vous pensez vraies. Chaque
question pour laquelle les 2 affirmations vraies sont cochées rapporte 2 points.
Question 1. Pour tout n ∈ N, soit u un réel strictement positif.
n Réponse : D, E
A. Si la suite (u ) tend vers 0, alors la série ∑︁u converge.
n n
B. Si la série ∑︁u diverge, alors la série ∑︁u2 diverge.
n n
C. Si la série ∑︁u diverge, alors la suite (u ) ne tend pas vers 0.
n n
D. Si la série ∑︁u converge, alors la suite (u2) tend vers 0.
n n
E. Si la série ∑︁u converge, alors la série ∑︁u2 converge.
n n
Question 2. Pour tout n ∈ N, soit u un réel strictement positif.
n Réponse : A seulement*
A. Si la série ∑︁u converge, alors la série ∑︁sin(u ) converge.
n n
B. Si la série ∑︁u diverge, alors la série ∑︁(cos(u )−1) diverge.
n n
C. Si la série ∑︁u diverge, alors la série ∑︁u /n diverge.
n n
D. Si la série ∑︁u diverge, alors la série ∑︁tan(u ) diverge.
n n
E. Si la série ∑︁u converge, alors la série ∑︁eun converge.
n
Question 3. Soit r et α deux réels strictement positifs.
Réponse : B, C*
A. Si r ≤ 1, alors la série ∑︁rn converge.
B. Si r < 1, alors la série ∑︁nαrn converge.
C. Si r = 1, alors la série ∑︁nαrn diverge.
D. Si r ≤ 1 et si α < −1, alors la série ∑︁nαrn converge.
E. Si r < 1 et si α > 1, alors la série ∑︁nαrn diverge.'''   # texte tel que l'extraction PDF (pdfplumber) le donne, 3 premières questions
enonce = re.sub(r'[ \t]*R[ée]ponse\s*:[^\n]*', '', REEL)
ann, _ = detect_and_annotate(enonce)
print('== Extrait réel du PDF de maths ==')
check("« 2.3 QCM » devient un titre de partie (plus une question ouverte)", 'Partie — 2.3 QCM' in ann and '[OUVERT]' not in ann, ann[:300])
bl = blocks(ann)
check("les 3 questions sont lues, toutes « plusieurs réponses » (consigne « cochez les 2 affirmations »)", [(b['num'], b['type']) for b in bl] == [('1', 'qcm_multi'), ('2', 'qcm_multi'), ('3', 'qcm_multi')], [(b['num'], b['type']) for b in bl])
ik = read_inline_keys(REEL)
check("clés lues dans le corrigé : D,E / A seulement* / B,C* (l'astérisque n'est pas une lettre)", ik == {1: ['D', 'E'], 2: ['A'], 3: ['B', 'C']}, ik)
fl = consigne_flags(enonce)
check("consigne : « tout ou rien » et 2 points par question", fl == {'all_or_nothing': True, 'points': 2.0}, fl)
a = analyze(ann, '')
check("formules perdues (indices sur des lignes isolées) : erreur BLOQUANTE dès l'import", (not a['ok']) and any('formules' in i['message'] for i in a['issues'] if i['level'] == 'error'), a['issues'])

# ── 2. Document propre : barème déterministe complet ──────────────────────────────────────────────────────────────────────────────────────────────
PROPRE = ("Examen test\n\nPartie — 1.1 QCM\nPour chaque question, cochez les 2 affirmations vraies. Chaque question pour laquelle les 2 affirmations vraies sont cochées rapporte 2 points.\n\n"
          "Question 1. Premier énoncé ?\nA. a un\nB. b un\nC. c un\nD. d un\nE. e un\n\nQuestion 2. Deuxième énoncé ?\nA. a deux\nB. b deux\nC. c deux\nD. d deux\nE. e deux\n\n"
          "Question 3. Troisième énoncé ?\nA. a trois\nB. b trois\nC. c trois\nD. d trois\nE. e trois\n")
CORRIGE = "Question 1. Premier énoncé ?   Réponse : D, E\nQuestion 2. Deuxième énoncé ?   Réponse : A seulement*\nQuestion 3. Troisième énoncé ?\nRéponse : B, C*\n"
ann2, _ = detect_and_annotate(PROPRE)
ik2 = read_inline_keys(CORRIGE); fl2 = consigne_flags(PROPRE)
c2, rub = rubric_from_inline_keys(ann2, ik2, 20, fl2)
print('\n== Document propre ==')
check("barème écrit sans IA", bool(rub), rub)
keys = R._extract_correct_answers(rub)
check("clés lues par le correcteur : D,E / A / B,C", {n: ''.join(sorted(v['letters'])) for n, v in keys.items()} == {'1': 'DE', '2': 'A', '3': 'BC'}, keys)
check("« tout ou rien » posé sur les 3 questions (annoncé par la consigne)", all(v.get('all_or_nothing') for v in keys.values()), keys)
check("points de la consigne : 2 par question, total 6", R._question_points_map(c2, rub) == {'1': 2.0, '2': 2.0, '3': 2.0}, R._question_points_map(c2, rub))
check("aucun Markdown, aucune justification inventée dans le barème", '**' not in rub and '—' not in rub.split('\n', 2)[2], rub)
check("le contrôle du sujet est sans erreur", analyze(c2, rub)['ok'], analyze(c2, rub)['issues'])
sc = R._deterministic_grade(c2, rub, {'pq_1': 'D,E', 'pq_2': 'A', 'pq_3': 'B,C'})[:2]
check("copie parfaite = 6/6", sc == (6.0, 6.0), sc)
check("une clé hors des propositions (F) : aucun barème deviné", rubric_from_inline_keys(ann2, {1: ['F'], 2: ['A'], 3: ['B']}, 20, fl2)[1] == '')
check("une question sans clé : aucun barème deviné (repli habituel)", rubric_from_inline_keys(ann2, {1: ['D', 'E'], 2: ['A']}, 20, fl2)[1] == '')
ann3, _ = detect_and_annotate(PROPRE.replace('Pour chaque question, cochez les 2 affirmations vraies. Chaque question pour laquelle les 2 affirmations vraies sont cochées rapporte 2 points.', 'Répondez.'))
c3, rub3 = rubric_from_inline_keys(ann3, {1: ['D', 'E'], 2: ['A'], 3: ['B', 'C']}, 20, consigne_flags('Répondez.'))
check("sans consigne : une clé à 2 lettres rend la question « plusieurs réponses », pas de tout ou rien inventé", '[QCM_MULTI]' in c3.split('Question 1')[1].split('Question 2')[0] and '[QCM_MULTI]' not in c3.split('Question 2')[1].split('Question 3')[0] and 'tout ou rien' not in rub3, (c3, rub3))

# ── 3. Le titre « N.M Mot » n'avale pas les vraies questions numérotées ─────────────────────────────────────────────────────────────────────────
print('\n== Numérotation ordinaire ==')
ORD = "Examen\n\n1.1 Calculer la limite de f en 0.\n1.2 Étudier la dérivabilité de f.\n1.3 En déduire le tableau de variation.\n"
a4, _ = detect_and_annotate(ORD)
check("« 1.1 Calculer… » (phrases, sans « Question N ») reste une question", 'Partie —' not in a4, a4)
ORD2 = "Question 1. Énoncé ?\nA. a\nB. b\n\nQuestion 2. Énoncé 2 ?\nA. a\nB. b\n\nQuestion 3. Énoncé 3 ?\nA. a\nB. b\n\n2.1 Calculer la limite de f en 0 puis en l'infini.\n"
a5, _ = detect_and_annotate(ORD2)
check("même avec des « Question N » : une vraie phrase « 2.1 Calculer… . » n'est pas un titre", 'Partie — 2.1' not in a5, a5)

# ── 4. Examen refusé sur un sujet en erreur ──────────────────────────────────────────────────────────────────────────────────────────────────────
from datetime import datetime, timedelta
from models import get_session, User, UserRole, Subject, OnlineExam, EC
from auth_paseto import create_access_token
s = get_session(); tag = uuid.uuid4().hex[:6]; made = {'sub': [], 'user': None, 'ex': []}
print('\n== Création d\'un examen ==')
try:
    adm = User(email=f'imp.{tag}@test.invalid', full_name='Imp Adm', role=UserRole.ADMIN, is_active=True, email_verified=True, has_email=True, password_hash='x')
    s.add(adm); s.commit(); made['user'] = adm.id
    ec = s.query(EC).filter(EC.ue_id.isnot(None)).first()
    H = {'Authorization': 'Bearer ' + create_access_token(adm.id, 'admin', adm.email)}
    bad = Subject(title=f'ZZ mauvais {tag}', content=c2, rubric='Question 1 : voir le cours', creator_id=adm.id, ec_id=ec.id)
    good = Subject(title=f'ZZ bon {tag}', content=c2, rubric=rub, creator_id=adm.id, ec_id=ec.id)
    s.add_all([bad, good]); s.commit(); made['sub'] += [bad.id, good.id]
    now = datetime.utcnow()
    Z = lambda dt: dt.strftime('%Y-%m-%dT%H:%M:%S.000Z')
    def post(sid, **kw):
        return A.app.test_client().post('/api/online_exams', headers=H, json={'subject_id': sid, 'title': f'ZZ exam {tag}', 'start_time': Z(now + timedelta(days=3)), 'end_time': Z(now + timedelta(days=3, hours=2)), **kw})
    r = post(bad.id)
    check("sujet sans bonne réponse lisible : examen REFUSÉ à la création (409) avec la raison", r.status_code == 409 and 'problèmes à corriger' in (r.get_json() or {}).get('error', ''), (r.status_code, str(r.get_json())[:200]))
    r = post(good.id); j = r.get_json() or {}
    if r.status_code in (200, 201): made['ex'].append((j.get('exam') or j).get('id'))
    check("sujet correct : examen créé", r.status_code in (200, 201), (r.status_code, str(j)[:200]))
    r = post(bad.id, force=True); j = r.get_json() or {}
    if r.status_code in (200, 201): made['ex'].append((j.get('exam') or j).get('id'))
    check("« force » reste possible (sujet volontairement sans correction automatique)", r.status_code in (200, 201), (r.status_code, str(j)[:200]))
finally:
    s.rollback()
    for eid in made['ex']:
        if eid: s.query(OnlineExam).filter_by(id=eid).delete()
    for sid in made['sub']: s.query(Subject).filter_by(id=sid).delete()
    s.commit()
    if made['user']:
        from models import StaffAuditLog as _SAL
        s.query(User).filter_by(id=made['user']).delete(); s.query(_SAL).filter(_SAL.user_email.like('%@test.invalid')).delete(synchronize_session=False); s.commit()
bad_ = [n for n, ok in RESULTS if not ok]
print(f"\n{len(RESULTS)-len(bad_)}/{len(RESULTS)} vérifications réussies")
sys.exit(1 if bad_ else 0)
