#!/usr/bin/env python
"""Générateur durci (03/12/2026, sujet « Transformers » généré en « Très Difficile », jugé OK mais défectueux) :
 1. listes « 1. … » sous une question = puces (jamais de fausses questions à l'import) ;
 2. réponse courte dont la réponse est écrite sous la question = défaut ;
 3. numérique dont le calcul utilise un nombre absent de l'énoncé = défaut ;
 4. cloze : type de champ incohérent avec la réponse du barème = défaut ;
 5. deux questions du même type qui posent la même chose sont repérées ; des questions distinctes passent.
    cd cei-api-v2 && .venv-base/bin/python scripts/test_generation_durcie.py   (aucune IA, aucune écriture)"""
import os, re, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from services import generation_check as G
from routes.exams import _numeric_key_from_expression

RES = []
def chk(n, ok, d=''):
    RES.append(bool(ok)); print(('  ✔ ' if ok else '  ✘ ') + n + (f'  — {str(d)[:300]}' if d and not ok else ''))

print('== 1. Listes numérotées ==')
q = ("Question 18 — Paramètres de BERT ............. (1 pts) [Difficile] [NUMERIQUE]\nLe modèle est composé :\n1. **Embedding** : V x d\n2) Couches : L x (4 d²)\n   3. Sortie\nFin.")
s = G.sanitize_block('numerique', q)
chk("« 1. », « 2) », « 3. » deviennent des puces", len(re.findall(r'(?m)^\s*- ', s)) == 3 and not re.search(r'(?m)^\s*\d+[.)]\s', s), s)
chk("le titre « Question 18 — … » n'est pas touché", s.startswith('Question 18 — Paramètres'))
chk("association/tri/trous/ordre gardent leur numérotation", G.sanitize_block('association', "Question 4 — t [ASSOCIATION]\n1. a\n2. b") == "Question 4 — t [ASSOCIATION]\n1. a\n2. b")

chk("cloze : « [AdamW] | [SGD] » du gabarit devient « AdamW | SGD »", '- 3 CHOIX : AdamW | SGD' in G.sanitize_block('cloze', "Question 1 — t [CLOZE]\nx {3}\n- 3 CHOIX : [AdamW] | [SGD]"))

print('\n== 2. Réponse écrite sous la question ==')
court_leak = "Question 13 — Composant central de l'attention ............. (1 pts) [Facile] [COURT]\n\nAttention\n"
court_ok = "Question 13 — Quel mécanisme pondère les tokens entre eux ? ............. (1 pts) [Facile] [COURT]"
rub = "  • Réponses acceptées : Attention | Self-attention | auto-attention"
chk("le mot attendu écrit sous le titre = défaut", any('sous la question' in x for x in G.defects('court', court_leak, rub)), G.defects('court', court_leak, rub))
chk("une réponse courte propre : aucun défaut", G.defects('court', court_ok, rub) == [], G.defects('court', court_ok, rub))
chk("un en-tête « Partie — … » sous le titre n'est pas une réponse", G.defects('court', court_ok + "\n\nPartie — Réponse numérique (3 pts)", rub) == [])

print('\n== 3. Numérique : données de l\'énoncé ==')
num = ("Question 17 — Paramètres ............. (1 pts) [Difficile] [NUMERIQUE]\nUn modèle a un vocabulaire de 30 522 tokens et une dimension de 768. "
       "Calculez V × d, arrondi à l'unité.")
raw_ok = "  • Calcul : 30522*768\n  • Valeur : 23441000 (± 1)"
raw_bad = "  • Calcul : 30522*768 + 4*768\n  • Valeur : 1 (± 1)"
fixed_ok = _numeric_key_from_expression(G.mark_missing_data(num, raw_ok))
fixed_bad = _numeric_key_from_expression(G.mark_missing_data(num, raw_bad))
chk("calcul avec les seules données de l'énoncé : aucun défaut (« 30 522 » lu 30522)", G.defects('numerique', num, fixed_ok) == [], (fixed_ok, G.defects('numerique', num, fixed_ok)))
chk("le serveur calcule toujours la valeur (30522×768 = 23440896)", 'Valeur : 23440896' in fixed_ok, fixed_ok)
chk("nombre « 4 » absent de l'énoncé = défaut (constante à deviner)", any('absents de l\'énoncé' in x and '4' in x for x in G.defects('numerique', num, fixed_bad)), G.defects('numerique', num, fixed_bad))
chk("0, 1, 2 et 100 ne sont jamais réclamés à l'énoncé", G.defects('numerique', num, _numeric_key_from_expression(G.mark_missing_data(num, "  • Calcul : 30522*768/2*100\n  • Valeur : 1 (± 1)"))) == [])

print('\n== 4. Cloze : types de champs cohérents ==')
cz = ("Question 19 — Prétraitement ............. (1 pts) [Moyen] [CLOZE]\nLa tokenisation {1} les mots ; on applique un {2} ; l'algorithme {3} ajuste les poids.\n"
      "- 1 COURT\n- 2 NUM\n- 3 CHOIX : AdamW | SGD | RMSprop")
chk("champ NUM dont la réponse est un mot = défaut", any('champ 2' in x and 'numérique' in x for x in G.defects('cloze', cz, "  • Champs : 1=découpe|segmente ; 2=padding ; 3=A")), G.defects('cloze', cz, "  • Champs : 1=découpe ; 2=padding ; 3=A"))
chk("champ CHOIX dont la lettre n'existe pas = défaut", any('champ 3' in x for x in G.defects('cloze', cz, "  • Champs : 1=découpe ; 2=128 (± 0) ; 3=D")))
chk("champs cohérents : aucun défaut", G.defects('cloze', cz, "  • Champs : 1=découpe|segmente ; 2=128 (± 0) ; 3=A") == [])

print('\n== 5. Questions qui se répètent ==')
a = "Question 14 — Identification du mécanisme d'encodage positionnel dans l'architecture Transformer ............. (1 pts) [Difficile] [COURT]"
b = "Question 15 — Identification du mécanisme d'attention bidirectionnelle dans l'architecture Transformer ............. (1 pts) [Difficile] [COURT]"
c = "Question 13 — Quelle fonction d'activation remplace ReLU dans les couches feed-forward de BERT ? ............. (1 pts) [Facile] [COURT]"
chk("deux « Identification du mécanisme… dans l'architecture Transformer » = répétition", G.repeats('court', a, b))
chk("la numérotation et les points ne comptent pas dans la comparaison", G.repeats('court', a, a.replace('Question 14', 'Question 3').replace('(1 pts)', '(2 pts)')))
chk("une question réellement différente passe", not G.repeats('court', a, c) and not G.repeats('court', b, c))
n1 = "Question 17 — Calcul du nombre total de paramètres d'un modèle BERT fine-tuné ............. (1 pts) [Facile] [NUMERIQUE]\nConsidérons un modèle BERT de base : dimension 768, 12 couches, vocabulaire 30 522."
n2 = "Question 18 — Calcul du nombre total de paramètres d'un modèle BERT simplifié ............. (1 pts) [Difficile] [NUMERIQUE]\nConsidérons un modèle BERT simplifié : dimension 768, 12 couches, vocabulaire 30 522."
n3 = "Question 16 — Calcul du F1-score macro ............. (1 pts) [Difficile] [NUMERIQUE]\nTrois classes : précision 0,90 / rappel 0,80 ; précision 0,70 / rappel 0,90 ; précision 0,60 / rappel 0,60."
chk("deux calculs de paramètres BERT presque identiques = répétition", G.repeats('numerique', n1, n2))
chk("un calcul de F1 n'est pas un calcul de paramètres", not G.repeats('numerique', n1, n3))

chk("QCM / vrai-faux : jamais écartés pour ressemblance (énoncés courts de même forme)", not G.repeats('qcm', a, a) and not G.repeats('vf', a, a))

print(f"\n{sum(RES)}/{len(RES)} vérifications réussies")
sys.exit(0 if all(RES) else 1)
