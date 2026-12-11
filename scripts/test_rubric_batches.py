#!/usr/bin/env python
"""Barème par lots (11/12/2026) : découpage, fusion, ordre, repli, total imposé, avancement. IA simulée (aucun appel réseau)."""
import os, re, sys, time, threading
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from services import rubric_batches as RB
from services import upload_progress as UP
from services.subject_service import _build_rubric_prompt
from services.points_total import enforce_total, current_total

ok = bad = 0
def check(name, cond, detail=''):
    global ok, bad
    if cond: ok += 1
    else: bad += 1; print('ÉCHEC', name, detail)

def doc(n, partie=False):
    out = ["Consignes générales : répondez à toutes les questions.", ""]
    for i in range(1, n + 1):
        if partie and i in (1, 9):
            out.append(f"Partie {'I' if i == 1 else 'II'} : contexte")
        out.append(f"Question {i} [OUVERT]\nÉnoncé de la question {i} ?")
    return '\n'.join(out)

def fake_ai_factory(fail_batch=None, delay=0.05, busy_first=False):
    state = {'calls': 0, 'busy': busy_first, 'lock': threading.Lock(), 'maxpar': 0, 'cur': 0}
    def fake(system_prompt, text, temperature=0.1):
        with state['lock']:
            state['calls'] += 1; state['cur'] += 1; state['maxpar'] = max(state['maxpar'], state['cur'])
            if state['busy']:
                state['busy'] = False; state['cur'] -= 1
                raise Exception('Service IA surchargé — réessayez dans un instant')
        time.sleep(delay)
        nums = re.findall(r'^Question (\d+)', text, re.M)
        if fail_batch is not None and fail_batch in nums:
            with state['lock']: state['cur'] -= 1
            raise Exception('panne')
        share = float(re.search(r'totalisent environ (\d+(?:\.\d+)?)', system_prompt).group(1)) if 'totalisent environ' in system_prompt else 20.0
        pts = share / max(1, len(nums))
        body = '\n\n'.join(f"Question {n} ({pts:g} pts) :\n  • Critère : {pts:g} pts — attendu {n}" for n in nums)
        with state['lock']: state['cur'] -= 1
        return f"=== BARÈME DE NOTATION ===\n{body}\nTotal : {share:g} points"
    return fake, state

# 1. petit sujet : pas de lots
check('petit sujet → None', RB.split_batches(doc(10)) is None)
# 2. 30 questions → 4 lots (8+8+8+6), préambule dans chaque lot, toutes les questions une seule fois
b = RB.split_batches(doc(30))
check('30 q → 4 lots', b is not None and [n for _, n in b] == [8, 8, 8, 6], str(b and [n for _, n in b]))
seen = [int(x) for t, _ in b for x in re.findall(r'^Question (\d+)', t, re.M)]
check('toutes les questions, une fois, dans l\'ordre', seen == list(range(1, 31)), str(seen))
check('préambule dans chaque lot', all('Consignes générales' in t for t, _ in b))
# 3. Parties : une Partie ouvre le lot suivant
b2 = RB.split_batches(doc(30, partie=True))
check('Partie II en tête de lot', any(t.split('\n\n', 1)[-1].lstrip().startswith('Partie II') or '\nPartie II' in t[:3000] for t, _ in b2))
seen2 = [int(x) for t, _ in b2 for x in re.findall(r'^Question (\d+)', t, re.M)]
check('Parties : toutes les questions', seen2 == list(range(1, 31)))

# 4. génération, fusion
fake, st = fake_ai_factory()
prog = []
r = RB.generate(fake, _build_rubric_prompt, doc(30), 20, 'Questions ouvertes', workers=2, on_progress=lambda d, t: prog.append((d, t)))
check('barème produit', r is not None and r.startswith('=== BARÈME DE NOTATION ==='))
nums = [int(x) for x in re.findall(r'^Question (\d+)', r, re.M)]
check('30 questions dans l\'ordre', nums == list(range(1, 31)), str(nums))
check('un seul en-tête', r.count('=== BARÈME') == 1)
check('un seul total final', len(re.findall(r'^Total\s*:', r, re.M)) == 1, r[-80:])
check('4 appels IA', st['calls'] == 4, str(st['calls']))
check('2 appels en parallèle au plus', st['maxpar'] <= 2, str(st['maxpar']))
check('avancement 0/4 … 4/4', prog and prog[0] == (0, 4) and prog[-1] == (4, 4), str(prog))
# 5. total imposé ensuite (comme dans l'upload)
c2, r2, changed, old = enforce_total(doc(30), r, 20)
tot, _ = current_total(c2, r2)
check('total ramené à 20', abs(tot - 20) <= 0.01, f"{tot} (avant {old})")
# 6. un lot en échec → None (repli appel unique), jamais de barème incomplet
fake2, _ = fake_ai_factory(fail_batch='20')
check('lot en échec → None', RB.generate(fake2, _build_rubric_prompt, doc(30), 20, 'Questions ouvertes', workers=2) is None)
# 7. « surchargé » : on patiente puis ça passe
fake3, st3 = fake_ai_factory(busy_first=True)
t0 = time.time()
r3 = RB.generate(fake3, _build_rubric_prompt, doc(30), 20, 'Questions ouvertes', workers=2)
check('surcharge passagère → barème complet', r3 is not None and [int(x) for x in re.findall(r'^Question (\d+)', r3, re.M)] == list(range(1, 31)))
# 8. petit sujet → generate renvoie None (appel unique conservé)
check('petit sujet : generate → None', RB.generate(fake, _build_rubric_prompt, doc(5), 20, 'Questions ouvertes') is None)
# 9. avancement : validité des identifiants + isolement par utilisateur
check('id valide', UP.valid_id('abcd1234-ef56') and not UP.valid_id('../../x') and not UP.valid_id('a b c d e f g h') and not UP.valid_id(None))
import cache
store = {}
cache.cache_set = lambda k, v, ttl=0: store.__setitem__(k, v)
cache.cache_get = lambda k: store.get(k)
UP.set_progress(7, 'abcd1234-ef56', 'rubric', 2, 4)
check('lecture de son propre avancement', UP.get_progress(7, 'abcd1234-ef56') == {'stage': 'rubric', 'done': 2, 'total': 4})
check('autre utilisateur : rien', UP.get_progress(8, 'abcd1234-ef56') is None)
UP.set_progress(7, 'mauvais id', 'x'); check('id invalide ignoré', len(store) == 1)
print(f"{ok} contrôles réussis, {bad} échec(s)")
sys.exit(1 if bad else 0)
