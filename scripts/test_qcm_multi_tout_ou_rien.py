#!/usr/bin/env python
"""QCM à plusieurs réponses : barème écrit en Markdown lu correctement, et notation « tout ou rien » quand le sujet l'annonce.

Sujet 211 (examen 256, UFC, 03/12/2026) : « chaque question pour laquelle les 2 affirmations vraies sont cochées rapporte 2 points » ;
(1) le barème enregistré contenait « Bonnes réponses : **D), E)** » : aucune clé lue, aucune note automatique ;
(2) la plateforme donnait un crédit partiel, contraire à la règle annoncée.

    cd cei-api-v2 && .venv-base/bin/python scripts/test_qcm_multi_tout_ou_rien.py"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app  # noqa: F401
from routes import exams as R
from text_clean import strip_markdown

RESULTS = []
def check(nom, ok, detail=''):
    RESULTS.append((nom, bool(ok)))
    print(('  ✔ ' if ok else '  ✘ ') + nom + (f'  — {detail!r}' if not ok else ''))

MD = ("**=== BARÈME DE NOTATION ===**\n\n**Question 1 (2 pts) – réponses multiples**  \nBonnes réponses : **D), E)** — justification\n\n"
      "**Question 2 (2 pts) – réponse unique**  \nBonne réponse : **A)** — justification\n\n**Question 3 (2 pts) – réponses multiples**  \nBonnes réponses : **B), C)**")
k = R._extract_correct_answers(MD)
check("barème en Markdown (« **D), E)** ») : les 3 clés sont lues", {n: sorted(v['letters']) for n, v in k.items()} == {'1': ['D', 'E'], '2': ['A'], '3': ['B', 'C']}, k)
check("strip_markdown retire gras, italique, code et titres sans toucher au texte",
      strip_markdown("# Titre\n**gras** et *italique* et `code`\n2 * 3 = 6") == "Titre\ngras et italique et code\n2 * 3 = 6", strip_markdown("# Titre\n**gras** et *italique* et `code`\n2 * 3 = 6"))

CONTENT = ''.join(f"Question {i} — Séries ............. (2 pts) [QCM_MULTI]\nÉnoncé {i}.\nA) a\nB) b\nC) c\nD) d\nE) e\n\n" for i in (1, 2))
def grade(rubric, a1, a2='D,E'):
    sc, mx, *_ = R._deterministic_grade(CONTENT, rubric, {'pq_1': a1, 'pq_2': a2})
    return round(sc, 2), round(mx, 2)
PART = "Question 1 — Séries (2 pts)\n  • Bonnes réponses : D), E)\n\nQuestion 2 — Séries (2 pts)\n  • Bonnes réponses : D), E)\n"
TOUT = "Question 1 — Séries (2 pts)\n  • Bonnes réponses : D), E)\n  • Notation : tout ou rien\n\nQuestion 2 — Séries (2 pts)\n  • Bonnes réponses : D), E)\n  • Notation : tout ou rien\n"
print('\n== Notation ==')
check("sans option : crédit partiel conservé (D seul = 1 sur 2)", grade(PART, 'D', 'D,E') == (3.0, 4.0), grade(PART, 'D', 'D,E'))
check("sans option : une case fausse en plus retire une bonne (D,E,A = 1 sur 2)", grade(PART, 'D,E,A', 'D,E') == (3.0, 4.0), grade(PART, 'D,E,A', 'D,E'))
check("tout ou rien : les 2 vraies cochées = 2 points", grade(TOUT, 'D,E', 'D,E') == (4.0, 4.0), grade(TOUT, 'D,E', 'D,E'))
check("tout ou rien : une seule vraie cochée = 0", grade(TOUT, 'D', 'D,E') == (2.0, 4.0), grade(TOUT, 'D', 'D,E'))
check("tout ou rien : les 2 vraies + une fausse = 0", grade(TOUT, 'D,E,A', 'D,E') == (2.0, 4.0), grade(TOUT, 'D,E,A', 'D,E'))
check("tout ou rien : ordre et espaces des cases sans importance (« E, D »)", grade(TOUT, 'E, D', 'D,E') == (4.0, 4.0), grade(TOUT, 'E, D', 'D,E'))
check("tout ou rien : aucune case = 0", grade(TOUT, '', 'D,E') == (2.0, 4.0), grade(TOUT, '', 'D,E'))
check("option écrite sous une autre forme (« Notation : tout-ou-rien ») reconnue", R._extract_correct_answers("Question 1 — T (2 pts)\n  • Bonnes réponses : A), B)\n  • Notation : tout-ou-rien\n")['1'].get('all_or_nothing') is True)
check("l'option d'une question n'agit pas sur la suivante", not R._extract_correct_answers(TOUT.replace("\n  • Notation : tout ou rien\n\nQuestion 2", "\n\nQuestion 2", 1))['1'].get('all_or_nothing')
      and R._extract_correct_answers(TOUT.replace("\n  • Notation : tout ou rien\n\nQuestion 2", "\n\nQuestion 2", 1))['2'].get('all_or_nothing'))

bad = [n for n, ok in RESULTS if not ok]
print(f"\n{len(RESULTS)-len(bad)}/{len(RESULTS)} vérifications réussies")
sys.exit(1 if bad else 0)
