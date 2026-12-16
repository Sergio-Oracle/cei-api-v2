"""Remise au format CEI d'un sujet issu d'un document (PDF, Word) AVANT son enregistrement.

Incident du 30/10/2026 (examen 142) : un sujet extrait d'un PDF contenait un exercice « Vrai ou faux » en tableau
(« 1 Affirmation ☐ ☐ ») et une numérotation qui repart de 1 à chaque exercice. Le lecteur de questions ne voyait
aucune des affirmations (page vide pour l'étudiant) et, comme les réponses sont rangées par numéro, les questions de
même numéro d'exercices différents s'écrasaient entre elles (réponses mélangées, notation faussée).

  normalize(content) -> (contenu, [modifications])   idempotent : un sujet déjà au bon format ressort inchangé
  install()                                           branche la remise au format sur tout enregistrement de sujet
"""
import re

_BOX = '☐□▢◻⬜'
# Ligne d'un tableau Vrai/Faux : « 3 En première année, … ☐ ☐ »
_VF_ROW_RE = re.compile(r'^\s*(\d{1,2})\s+(.+?)\s*[%s]\s*[%s]\s*$' % (_BOX, _BOX))
_VF_HEAD_RE = re.compile(r'^\s*N°?\s+Affirmations?\s+Vrai\s+Faux\s*$', re.I)
# Début de question reconnu par les lecteurs : « 3. texte », « 3) texte », « Question 3 : texte »
_Q_RE = re.compile(r'^(\s*(?:(?:Question|Q)\.?\s+)?)(\d{1,3})(\s*[.:)–—-]\s*|\s+(?=\[))(.*)$', re.I)
_CHOICE_RE = re.compile(r'^\s*\(?[A-Fa-f]\)?\s*[.):\s-]\s+')
_SECT_RE = re.compile(r'^\s*(?:Partie|Section|Exercice|Part)\s+(?:[IVX]+\b|\d+\b|[-–—:])', re.I)
_SECT_LETTER_RE = re.compile(r"^\s*(?:Partie|Section|Exercice|Part)\s+[A-Z]\b(?![’'a-zà-ÿ])")   # « Partie A », jamais « Partie de … »
# « 6. Exercice 2 : Logique du premier ordre Prédicats : … Q6. Pourquoi … [QCM] » : le TITRE de la partie suivante est collé au début de la question
# (numéro identique devant « Qn. », forme produite par l'import Word/PDF). Le lecteur ne reconnaît un titre que s'il commence sa ligne : ici il
# restait invisible et l'énoncé de l'exercice PRÉCÉDENT s'affichait sur toutes les questions suivantes (Devoir-IA-Master IL, 13/11/2026).
_GLUED_SECT_RE = re.compile(
    r"^(\d{1,3})\.\s+((?i:Partie|Section|Exercice|Part)\s+(?:[IVX]+\b|\d+\b|[A-Z]\b(?![’'a-zà-ÿ])).*?)\s+(?:Q|Question)\s*\1\s*[.:)]\s+(.*)$")
_SECT_LABEL_RE = re.compile(r"^((?i:Partie|Section|Exercice|Part)\s+\S+?)\s*(?:[:\-–—.]\s*|\s+)(.*)$")
_STATEMENT_LABEL_RE = re.compile(r"(?:^|\s)(\S+)\s*:\s")


def _split_section_head(head):
    """« Exercice 2 : Logique du premier ordre Prédicats : étudiant(x)… » -> (« Exercice 2 : Logique du premier ordre », « Prédicats : étudiant(x)… »).
    Le sous-titre s'arrête avant le mot qui précède le deuxième « : » (« Prédicats : », « Données : », « Rappel : »). Sans deuxième « : » : un
    texte court sans ponctuation finale est un TITRE (« Exercice 3 : Graphes conceptuels »), un texte long est un énoncé sous « Exercice N ».
    Rien n'est jamais perdu ni inventé : titre + énoncé = texte d'origine, séparateurs d'origine conservés."""
    head = head.strip()
    m = _SECT_LABEL_RE.match(head)
    if not m:
        return head, ''
    start = m.start(2)
    rest = head[start:]
    if not rest.strip():
        return head.rstrip(' :-–—.'), ''
    lab = _STATEMENT_LABEL_RE.search(rest)
    if lab and lab.start(1) > 0:
        return head[:start + lab.start(1)].strip(), rest[lab.start(1):].strip()
    if len(rest) <= 70 and not re.search(r'[.!?»)]\s*$|\.\s', rest):
        return head, ''
    return head[:start].strip(' :-–—.'), rest.strip()


def _unglue_heading(lines):
    """Titre de partie collé à une question → titre, énoncé et question sur leurs propres lignes (voir _GLUED_SECT_RE)."""
    out, changed = [], 0
    for l in lines:
        m = _GLUED_SECT_RE.match(l)
        if m:
            title, stmt = _split_section_head(m.group(2))
            out += [title] + ([stmt] if stmt else []) + ['', f"{m.group(1)}. Q{m.group(1)}. {m.group(3)}"]
            changed += 1
        else:
            out.append(l)
    return out, changed


_GLUED_Q_RE = re.compile(r'^(.*\S)\s+((\d{1,3})\.\s+(?:Q|Question)\s*(\d{1,3})\s*[.:)]\s.*)$')


def _vf_tables(lines):
    """« N affirmation ☐ ☐ » → « N. affirmation [VF] » ; l'en-tête « N° Affirmation Vrai Faux » disparaît."""
    out, changed = [], 0
    for l in lines:
        if _VF_HEAD_RE.match(l):
            changed += 1
            continue
        m = _VF_ROW_RE.match(l)
        if m:
            out.append(f'{m.group(1)}. {m.group(2).strip()} [VF]')
            changed += 1
        else:
            out.append(l)
    return out, changed


def _question_numbers(lines):
    """Indices et numéros des débuts de question (hors propositions A. B. C.)."""
    res = []
    for idx, l in enumerate(lines):
        s = l.strip()
        if not s or _CHOICE_RE.match(s) or _SECT_RE.match(s) or _SECT_LETTER_RE.match(s):
            continue
        m = _Q_RE.match(l)
        if m and m.group(4).strip():
            res.append((idx, int(m.group(2))))
    return res


def _stray_number_line(line):
    """Ligne qui COMMENCE par un nombre sans être une question : le caractère qui suit le séparateur est un chiffre ou une ponctuation
    (« 001-2023-CM-UEMOA relative… », « 802.11ax Wi-Fi 6 », « 308). Grenoble : … ») ; une vraie question est suivie d'un espace ou d'une lettre
    (« 3. Quelle… », « 3.Quelle… »). Ces lignes (références, pages, normes) ne sont JAMAIS renumérotées : incident du 13/11/2026, le texte d'un sujet
    était réécrit (« 001-2023-CM… » devenait « 7-2023-CM… »)."""
    m = _Q_RE.match(line)
    if not m:
        return False
    rest = m.group(4)
    if not rest:
        return False
    c = rest[0]
    return not (c.isspace() or c.isalpha() or c in "«\"'’“(\[")


_TYPE_MARK_RE = re.compile(r'\[(?:QCM_MULTI|QCM|VF|OUVERT|SUBOPEN|APPARIEMENT|CODE|ASSOCIATION|TRI|ORDRE|TROUS|COURT|NUMERIQUE|CLOZE|CALCULEE|ZONES)\]', re.I)


def _real_question_start(lines, idx):
    """Vraie question : marqueur de type [QCM]… sur la ligne, ou au moins deux propositions « A. » « B. » juste après."""
    if _TYPE_MARK_RE.search(lines[idx]):
        return True
    near = [x.strip() for x in lines[idx + 1: idx + 12] if x.strip()][:8]
    return sum(1 for x in near if _CHOICE_RE.match(x)) >= 2


# Titre de partie au sens large : « I. QUESTIONS DE COURS », « II. CAS PRATIQUE 1 : », « Cas pratique 2 », « Problème 3 », « Exercice 1 », « Partie B ».
# Les chiffres romains doivent être en MAJUSCULES (une ligne « i. » ou « v. » n'est pas un titre).
_HEADING_RE = re.compile(r"^\s*(?:(?-i:[IVX]{1,6})\s*[.):–—-]\s+\S|(?:Cas\s+pratique|[ÉE]tude\s+de\s+cas|Probl[èe]me|Partie|Section|Exercice|Part)\b)", re.I)


def _heading_line(line):
    return bool(_HEADING_RE.match(line) or _SECT_RE.match(line) or _SECT_LETTER_RE.match(line))


def _restarts_follow_titles(lines, qs, minimum=2):
    """Au moins `minimum` reprises à 1 de la numérotation, et au moins la moitié d'entre elles, sont précédées d'un titre de partie (Exercice N, Partie B,
    « III. CAS PRATIQUE 2 »…). Un sujet par exercices peut garder une dernière grille sans titre (mots croisés) : d'où « la moitié » et non « toutes ».
    Une SEULE reprise (questions de cours 1-3, puis un cas pratique dont les questions repartent de 1) suffit : examen 271, 15/12/2026."""
    restarts = [i for i, (_, n) in enumerate(qs) if i > 0 and n == 1]
    if len(restarts) < minimum:
        return False
    titled = 0
    for i in restarts:
        between = lines[qs[i - 1][0] + 1: qs[i][0]]
        if any(_heading_line(l) for l in between):
            titled += 1
    return titled >= 1 and titled * 2 >= len(restarts)


def _renumber(lines):
    """Si la numérotation repart de 1 (un exercice = une série 1..N), la rend continue 1..N sur tout le sujet.
    Les lignes numérotées « de texte » (voir _stray_number_line) sont écartées : ni renumérotées, ni comptées."""
    # Les lignes numérotées « de texte » (numérotation hiérarchique « Question 1.1 », référence « 001-2023-… », norme « 802.11ax », titre « 1). Les origines »)
    # sont écartées : ni comptées, ni jamais réécrites. Seules les vraies questions sont renumérotées.
    allq = _question_numbers(lines)
    qs = [(idx, n) for idx, n in allq if not _stray_number_line(lines[idx])]
    if not qs:
        return lines, 0
    mostly_real = sum(1 for idx, _ in qs if _real_question_start(lines, idx)) >= 0.6 * len(qs)      # marqueur [QCM]… ou propositions A. B. qui suivent
    if len(qs) != len(allq):
        # Des lignes douteuses sont présentes : il faut une PREUVE positive que c'est un sujet d'examen (majorité de vraies questions).
        # Sinon (document de cours, bibliographie, numérotation hiérarchique) on ne touche à rien.
        if not mostly_real:
            return lines, 0
    elif not (mostly_real or _restarts_follow_titles(lines, qs, 1)):
        # Aucune ligne douteuse : un sujet par exercices (chaque reprise de la numérotation suit un titre « Exercice N ») ou une majorité de vraies questions.
        return lines, 0
    nums = [n for _, n in qs]
    # Une numérotation qui repart de 1 derrière un titre de partie (un exercice / un cas pratique = une série) : jamais un simple doublon isolé sans titre.
    restarts = sum(1 for i, n in enumerate(nums) if i > 0 and n == 1)
    if len(nums) < 2 or len(set(nums)) == len(nums) or restarts < 1:
        return lines, 0
    if restarts < 2 and not _restarts_follow_titles(lines, qs, 1):
        return lines, 0          # un doublon ou une reprise isolée SANS titre de partie devant : on ne devine pas (sera signalé par le contrôle)
    out = list(lines)
    for new, (idx, old) in enumerate(qs, 1):
        m = _Q_RE.match(out[idx])
        out[idx] = f'{m.group(1)}{new}{m.group(3)}{m.group(4)}'
    return out, len(qs)


_LOOSE_CHOICE_RE = re.compile(r'^\s*\(?([A-Fa-f])[.)]\s+(.+?)\s*$')
_ANSWER_RE = re.compile(r'^\s*(?:Bonne\s+)?R[ée]ponse(?:\s+(?:correcte|attendue|exacte))?\s*:?\s*\(?([A-Fa-f])\)?\s*[.)]?\s*$', re.I)
_FILE_HEAD_RE = re.compile(r'^\s*---\s*(?:Fichier|Corrigé)\s*:.*---\s*$')


# ── Séparer la QUESTION de ce qui la précède (cause racine du « titre collé », 14/11/2026) ──────────────────────────────────────────
# Sans numéros de question, le lecteur accumulait TOUTES les lignes précédant « A. B. C. » et les fusionnait en une seule question :
# « 1. Exercice 1. Titre Consigne : … Énoncé du problème… Qui a pris la clé ? [QCM] ». Titre, consigne et énoncé partagé disparaissaient
# comme éléments distincts (énoncé répété ou manquant sur les autres questions). La question n'est que la fin du texte en attente.
_STRUCT_LABEL_RE = re.compile(
    r"^\s*(?:consignes?|instructions?|comp[ée]tences?(?:\s+vis[ée]es?)?|dur[ée]e|bar[èe]me|notation|remarques?|rappels?|donn[ée]es|"
    r"[ée]nonc[ée]|contexte|documents?|annexes?|mati[èe]re|nom|pr[ée]nom|date|note)\s*(?::|\.)", re.I)
_QMARK_RE = re.compile(r"^\s*(?:Q|Question)\s*\d{1,3}\s*[.:)]\s*\S", re.I)
_SENT_END_RE = re.compile(r"[.?!…»”\"]\s*$")


def _is_structure_line(line):
    return bool(_SECT_RE.match(line) or _SECT_LETTER_RE.match(line) or _STRUCT_LABEL_RE.match(line) or _FILE_HEAD_RE.match(line))


def _split_stem(stem):
    """Lignes en attente avant des propositions → (lignes de contexte, texte de la question).
    1. Une marque « Qn. » / « Question n : » commence la question (tout ce qui précède est du contexte).
    2. Sinon la question est la fin du texte : on remonte tant que la ligne précédente n'est ni un titre / une consigne, ni une phrase
       terminée (« . ? ! » …) — une phrase coupée par un retour à la ligne (PDF) reste donc UNE question.
    Rien n'est perdu : contexte + question = lignes d'origine, dans l'ordre."""
    lines = [x for x in stem if x.strip()]
    for k in range(len(lines) - 1, -1, -1):
        if _QMARK_RE.match(lines[k]):
            return lines[:k], ' '.join(x.strip() for x in lines[k:])
    k = len(lines) - 1
    while k > 0 and not _is_structure_line(lines[k]) and not _SENT_END_RE.search(lines[k - 1]) and not _is_structure_line(lines[k - 1]):
        k -= 1
    return lines[:k], ' '.join(x.strip() for x in lines[k:])


def _context_lines(pre):
    """Titre + énoncé collés sur une même ligne (« Exercice 2 : Titre Prédicats : … ») → deux lignes ; le reste tel quel."""
    out = []
    for l in pre:
        m = _SECT_LABEL_RE.match(l) if _SECT_RE.match(l) else None
        lab = _STATEMENT_LABEL_RE.search(l[m.start(2):]) if m else None
        if lab and lab.start(1) > 0:          # un deuxième « Étiquette : » dans la ligne = début de l'énoncé (« Prédicats : », « Données : »)
            cut = m.start(2) + lab.start(1)
            out += [l[:cut].strip(), l[cut:].strip()]
        else:                                 # « Exercice 1. Cas des employés (4 points) » : un titre entier, jamais coupé
            out.append(l)
    return out


def loose_mcq(content, start=1):
    """Sujet de Word/PDF sans numéros de question : « Énoncé / A. … B. … / Bonne réponse : d » répété.
    Incident du 30/10/2026 : tout apparaissait comme une zone de réponse libre, et la ligne « Bonne réponse : d »
    était montrée à l'étudiant. Retourne (contenu au format CEI, {numéro: lettre}, nombre de questions) ; inchangé s'il y a déjà des questions numérotées."""
    if not content or _question_numbers(content.split('\n')):
        return content, {}, 0
    lines = content.split('\n')
    out, key, stem, n = [], {}, [], start - 1
    i = 0
    while i < len(lines):
        l = lines[i]
        if _FILE_HEAD_RE.match(l):
            out.append(l); i += 1; continue
        m = _LOOSE_CHOICE_RE.match(l)
        if m and (i == 0 or not _LOOSE_CHOICE_RE.match(lines[i - 1])):
            run = []
            j = i
            while j < len(lines) and _LOOSE_CHOICE_RE.match(lines[j]):
                run.append(_LOOSE_CHOICE_RE.match(lines[j])); j += 1
            letters = [r.group(1) for r in run]
            in_order = [x.upper() for x in letters] == [chr(65 + t) for t in range(len(letters))]   # A, B, C… dans l'ordre
            k0 = j
            while k0 < len(lines) and not lines[k0].strip():
                k0 += 1
            has_answer = k0 < len(lines) and bool(_ANSWER_RE.match(lines[k0]))
            # a) b) en minuscules sans réponse donnée = sous-questions d'un exercice, pas des propositions
            if len(run) >= 2 and stem and in_order and (letters[0].isupper() or has_answer):
                n += 1
                pre, question = _split_stem(stem)
                if pre:
                    out += _context_lines(pre) + ['']          # titre / consigne / énoncé : leurs propres lignes, jamais fondus dans la question
                out.append(f"{n}. {question} [QCM]")
                out += [f"{r.group(1).upper()}. {r.group(2)}" for r in run]
                stem = []
                k = j
                while k < len(lines) and not lines[k].strip():
                    k += 1
                am = _ANSWER_RE.match(lines[k]) if k < len(lines) else None
                if am:
                    key[n] = am.group(1).upper()
                    j = k + 1
                out.append('')
                i = j
                continue
        if l.strip():
            stem.append(l)
        else:
            if stem:                       # ligne vide : le texte en attente n'était pas un énoncé suivi de propositions
                out += stem; out.append('')
                stem = []
            else:
                out.append(l)
        i += 1
    out += stem
    if n < start:
        return content, {}, 0
    return '\n'.join(out), key, n - start + 1


def rubric_from_key(content, key, total_points=20):
    """Barème (format CEI) d'un QCM dont la clé est connue : « Question N (x pts) : • Bonne réponse : D) texte »."""
    from routes.exams import _parse_subject_blocks_ordered
    qs = [b for b in _parse_subject_blocks_ordered(content) if b['type'] == 'qcm']
    if not qs or any(int(b['num']) not in key for b in qs):
        return ''
    per = round(total_points / len(qs), 2)
    per_s = str(int(per)) if float(per).is_integer() else str(per).replace('.', ',')
    out = ['=== BARÈME DE NOTATION (écrit depuis les bonnes réponses du sujet) ===', '']
    for b in qs:
        L = key[int(b['num'])]
        txt = next((c['text'] for c in b['choices'] if c['letter'] == L), '')
        out += [f"Question {b['num']} ({per_s} pts) :", f"  • Bonne réponse : {L}) {txt}", '']
    out += ['──────────────────────────', f'TOTAL : {total_points} / {total_points} points']
    return '\n'.join(out)


def _unglue(lines):
    """« énoncé… » + « 7. Q7. question » sur une même ligne → deux lignes. Le lecteur ne voit une question que si elle commence sa ligne :
    collée à la fin d'un énoncé, elle disparaissait (incident du 02/11/2026, Devoir2-IA : Q1, Q7 et Q15 absentes, énoncés des parties perdus).
    Reconnu seulement quand le numéro devant « Qn. » est le même que n (forme produite par loose_mcq), donc jamais sur du texte ordinaire."""
    out, changed = [], 0
    for l in lines:
        m = _GLUED_Q_RE.match(l)
        if m and m.group(3) == m.group(4) and not _Q_RE.match(m.group(1)) and re.search(r'[.»)!?:;”"]$', m.group(1)):
            out += [m.group(1), '', m.group(2)]
            changed += 1
        else:
            out.append(l)
    return out, changed


# ── Bruit de PDF et énoncé collé à la dernière proposition (examen 181, 14/11/2026) ──────────────────────────────────────────────────
# Dans un PDF, « ÉNONCÉ : … » suit directement la dernière proposition (D.) de la question précédente, sans ligne vide : le lecteur le prenait
# pour la SUITE de cette proposition. Les questions 5 à 7 n'avaient alors aucun énoncé (schéma des relations introuvable) et la proposition D
# de la question 4 contenait un paragraphe entier. Les pieds de page (« … | Page 3 / 5 ») et les points isolés laissés par le PDF
# se retrouvaient aussi collés aux propositions.
_STATEMENT_MARK_RE = re.compile(r"^\s*(?:ÉNONCÉ|ENONCÉ|ÉNONCE|ENONCE|Énoncé)\s*(?:\([^)]*\)\s*)?:", re.U)
_PAGE_FOOTER_RE = re.compile(r"^\s*[^\n]{0,90}\|\s*Page\s+\d+\s*/\s*\d+\s*$", re.I)


def _pdf_noise(lines):
    """Retire les pieds de page et les points isolés ; met une ligne vide avant « ÉNONCÉ : … »."""
    out, changed = [], 0
    for l in lines:
        if _PAGE_FOOTER_RE.match(l) or re.fullmatch(r"\s*\.\s*", l or ''):
            changed += 1
            continue
        if _STATEMENT_MARK_RE.match(l) and out and out[-1].strip():
            out.append('')
            changed += 1
        out.append(l)
    return out, changed


# ── « Question 3 » seul sur sa ligne, énoncé à la ligne suivante (mise en page LaTeX / Word) ──────────────────────────────────────────────────
# Le lecteur ne reconnaît une question que si le numéro est suivi de son texte sur la MÊME ligne : « Question 3 » + énoncé dessous restait
# invisible (tout le document devenait « zone de réponse libre », 11/12/2026). On recolle le titre à la première ligne d'énoncé.
_BARE_HEAD_RE = re.compile(r'^\s*(Question|Q)\.?\s*(\d{1,3})\s*[.:]?\s*$', re.I)


def _bare_headings(lines):
    idx = [k for k, l in enumerate(lines) if _BARE_HEAD_RE.match(l)]
    if len(idx) < 3:
        return list(lines), 0
    out, n, k = [], 0, 0
    while k < len(lines):
        m = _BARE_HEAD_RE.match(lines[k])
        if m:
            j = k + 1
            while j < len(lines) and not lines[j].strip():
                j += 1
            nxt = lines[j] if j < len(lines) else ''
            if nxt.strip() and not _BARE_HEAD_RE.match(nxt) and not _CHOICE_RE.match(nxt) and not _SECT_RE.match(nxt) and not _FILE_HEAD_RE.match(nxt) and j - k <= 2:
                out.append(f"{m.group(1)} {m.group(2)}. {nxt.strip()}")
                n += 1; k = j + 1
                continue
        out.append(lines[k]); k += 1
    return out, n



# ── Propositions numérotées « 1. 2. 3. … Pas de bonne réponse » → A) B) C) ─────────────────────────────────────────────────────────────────────
# Sujet LaTeX : « Question 3 » puis cinq propositions numérotées 1. à 5. (la dernière : « Pas de bonne réponse »). Le lecteur ne connaît que les
# propositions lettrées : les cinq lignes devenaient cinq sous-questions ouvertes (incident du 11/12/2026, Examen TEST P9S1). Preuve exigée :
# une série 1..k (k ≥ 3) DANS une « Question N », dont la dernière proposition est « Pas de bonne réponse » / « Aucune de ces réponses » :
# une liste de consignes (« 1. la matrice… 2. la trace… ») n'a jamais cette fin, elle n'est donc jamais touchée.
_EXPLICIT_HEAD_RE = re.compile(r'^\s*Question\s+\d{1,3}\b', re.I)
_NUM_OPT_RE = re.compile(r'^\s*(\d{1,2})\s*[.)]\s+(\S.*)$')
_NONE_OPT_RE = re.compile(r'^\s*(?:pas\s+de\s+bonnes?\s+r[ée]ponses?|aucune?\s+(?:de\s+ces\s+|des\s+)?(?:r[ée]ponses?|propositions?|affirmations?)|aucune\s+bonne\s+r[ée]ponse|toutes\s+les\s+r[ée]ponses?\s+(?:sont\s+)?(?:fausses?|justes?))\b', re.I)


def _numbered_options(lines):
    out, n, i = list(lines), 0, 0
    heads = [k for k, l in enumerate(out) if _EXPLICIT_HEAD_RE.match(l)]
    if len(heads) < 2:
        return out, 0
    bounds = heads + [len(out)]
    for b in range(len(heads)):
        lo, hi = heads[b] + 1, bounds[b + 1]
        for k in range(lo, hi):
            if _SECT_RE.match(out[k]):
                hi = k; break
        i = lo
        while i < hi:
            m = _NUM_OPT_RE.match(out[i])
            if m and m.group(1) == '1':
                idx, want = [i], 2
                j = i + 1
                while j < hi:
                    mj = _NUM_OPT_RE.match(out[j])
                    if mj and int(mj.group(1)) == want:
                        idx.append(j); want += 1
                    elif mj or not out[j].strip() or _SECT_RE.match(out[j]):
                        break                                   # autre numérotation, ligne vide ou titre : la série s'arrête (une ligne de suite d'une proposition est admise)
                    j += 1
                last = _NUM_OPT_RE.match(out[idx[-1]])
                if len(idx) >= 3 and last and _NONE_OPT_RE.match(last.group(2)):
                    for t, k in enumerate(idx):
                        out[k] = f"{chr(65 + t)}) {_NUM_OPT_RE.match(out[k]).group(2)}"
                    n += 1
                i = j
                continue
            i += 1
    return out, n



# ── Options sur une même ligne : « 1. … , 2. … , 3. … » → une proposition par ligne ───────────────────────────────────────────────────────────────
_MATH_SPAN_RE = re.compile(r'\\\(.*?\\\)', re.S)
_INLINE_MARK_RE = re.compile(r'(?:(?<=^)|(?<=[\s,;]))(\d{1,2})\.\s+(?=\S)')


def _split_inline_options(lines):
    """Dans une « Question N », une ligne qui enchaîne plusieurs propositions numérotées consécutives (« 1. a, 2. b, 3. c, ») est coupée en une ligne par proposition.
    Les formules \\( … \\) sont masquées avant la recherche des numéros : un « 2. » écrit dans une formule n'est jamais une coupure."""
    heads = [k for k, l in enumerate(lines) if _EXPLICIT_HEAD_RE.match(l)]
    if len(heads) < 3:
        return list(lines), 0
    out, n, inside = [], 0, False
    for l in lines:
        if _EXPLICIT_HEAD_RE.match(l):
            inside = True
        elif _SECT_RE.match(l):
            inside = False
        if inside and not _EXPLICIT_HEAD_RE.match(l):
            masked = _MATH_SPAN_RE.sub(lambda m: '\x00' * len(m.group(0)), l)
            marks = [(m.start(), int(m.group(1))) for m in _INLINE_MARK_RE.finditer(masked)]
            if marks and marks[0][0] == len(l) - len(l.lstrip()):
                seq = [marks[0]]
                for pos, num in marks[1:]:
                    if num == seq[-1][1] + 1:
                        seq.append((pos, num))
                if len(seq) >= 2:
                    cuts = [p for p, _ in seq] + [len(l)]
                    for a, b in zip(cuts, cuts[1:]):
                        out.append(re.sub(r'[,;]\s*$', '', l[a:b].strip()))
                    n += 1
                    continue
        out.append(l)
    return out, n


# ── Cas pratique SANS question numérotée : « II. CAS PRATIQUE 1 : … Travail à faire : Faire les traitements comptables (5 points) » ───────────────────────
# Le lecteur ne voit une question que si elle est numérotée : ce cas pratique n'était affiché à PERSONNE (examen 271, 15/12/2026), alors que le barème,
# écrit par l'IA, le comptait. Quand une partie ne contient AUCUNE question numérotée et porte une consigne « Travail à faire : … », cette consigne devient
# une question ouverte ; le numéro est provisoire (suivant du précédent) et la renumérotation continue le rend définitif.
_TASK_RE = re.compile(r"^\s*(?:Travail\s+(?:à\s+faire|demandé)|À\s+faire)\s*:?\s*(.*)$", re.I)


def _task_to_question(lines):
    real = {idx for idx, _ in _question_numbers(lines) if not _stray_number_line(lines[idx])}
    heads = [k for k, l in enumerate(lines) if _heading_line(l) and not _TASK_RE.match(l)]
    bounds = heads + [len(lines)]
    out, n = list(lines), 0
    for b in range(len(bounds) - 1):
        lo, hi = bounds[b], bounds[b + 1]
        if any(lo < j < hi for j in real):
            continue                                  # cette partie a déjà ses questions numérotées : « Travail à faire : » n'est qu'un intitulé
        for i in range(lo + 1, hi):
            m = _TASK_RE.match(lines[i])
            if not m:
                continue
            rest = m.group(1).strip()
            follow = [x for x in lines[i + 1: hi] if x.strip()]
            if len(rest) < 8 and not follow:
                continue
            prev = [num for idx, num in _question_numbers(out[:i]) if not _stray_number_line(out[idx])]
            num = (prev[-1] + 1) if prev else 1
            text = rest if len(rest) >= 8 else 'Travail à faire'
            if len(rest) < 8:
                out[i] = f"Question {num}. {text} :" + ('' if _TYPE_MARK_RE.search(' '.join(follow)) else ' [OUVERT]')
            else:
                out[i] = f"Question {num}. {text}" + ('' if _TYPE_MARK_RE.search(text) else ' [OUVERT]')
            n += 1
            break                                     # une consigne par partie
    return out, n


# ── Dernier exercice sans « Question N » : UNE question ouverte ───────────────────────────────────────────────────────────────────────────────────
# « Exercice 2 On considère … Ecrire une fonction … 1. la matrice … 2. la trace … » : ses lignes « 1. 2. 3. » sont des consignes de la même question, pas des
# questions. Le titre reste sur sa ligne, l'énoncé devient « Question N+1. … » et les numéros de ses consignes sont protégés (un espace sans chasse devant).
_ZWSP = '\u200b'


def _exercise_to_question(lines):
    heads = [k for k, l in enumerate(lines) if _EXPLICIT_HEAD_RE.match(l)]
    if len(heads) < 3:
        return list(lines), 0
    last = heads[-1]
    nums = [int(re.search(r'\d+', lines[k]).group(0)) for k in heads]
    sect = [k for k, l in enumerate(lines) if k > last and _SECT_RE.match(l)]
    if not sect:
        return list(lines), 0
    out, n, nxt = list(lines), 0, max(nums) + 1
    bounds = sect + [len(lines)]
    for b, k in enumerate(sect):
        m = re.match(r'^(\s*(?:Partie|Section|Exercice|Part)\s+(?:[IVX]+|\d+))(?![\w.])\s*[:\-–—]?\s*(.*)$', lines[k], re.I)
        if not m or not m.group(2).strip() or _TYPE_MARK_RE.search(m.group(2)):
            continue
        if sum(1 for j in range(k + 1, bounds[b + 1]) if _NUM_OPT_RE.match(lines[j]) or re.match(r'^\s*\([a-z]\)\s', lines[j])) < 2:
            continue                                    # sans au moins deux consignes numérotées ou (a) (b), rien à protéger : le texte est laissé tel quel
        out[k] = m.group(1).strip() + '\n' + f"Question {nxt}. {m.group(2).strip()} [OUVERT]"
        for j in range(k + 1, bounds[b + 1]):
            if _NUM_OPT_RE.match(out[j]):
                out[j] = _ZWSP + out[j].lstrip()
        nxt += 1; n += 1
    return '\n'.join(out).split('\n'), n


# ── Tableau de réponses en fin d'épreuve (« Réponses aux questions / Q1 R3 / Q2 R5 … ») : le corrigé n'est JAMAIS montré à l'étudiant ──────────────────
_KEY_ROW_RE = re.compile(r'^\s*Q\s*(\d{1,3})\s*[:\-–]?\s*R\s*(\d{1,2})\s*$', re.I)
_KEY_TITLE_RE = re.compile(r'^\s*(?:r[ée]ponses?|corrig[ée]|solutions?|bar[eè]me)\b[^\n]{0,40}$', re.I)


def extract_answer_table(text):
    """(texte sans le tableau, {numéro de question: rang de la proposition}) pour un bloc de ≥ 3 lignes « Q1 R3 ». Le titre qui le précède et le numéro de page qui le
    suit partent avec lui ; sans bloc, le texte est rendu tel quel."""
    lines = (text or '').split('\n')
    rows = [k for k, l in enumerate(lines) if _KEY_ROW_RE.match(l)]
    if len(rows) < 3 or rows[-1] - rows[0] + 1 != len(rows):
        return text, {}
    lo, hi = rows[0], rows[-1]
    keys = {}
    for k in rows:
        m = _KEY_ROW_RE.match(lines[k])
        keys[int(m.group(1))] = int(m.group(2))
    if lo > 0 and _KEY_TITLE_RE.match(lines[lo - 1]):
        lo -= 1
    while hi + 1 < len(lines) and re.match(r'^\s*\d{1,3}\s*$', lines[hi + 1]):
        hi += 1
    return '\n'.join(lines[:lo] + lines[hi + 1:]), keys


_RUBRIC_HEAD_RE = re.compile(r'^\s*(?:#+\s*)?\**\s*Question\s+(\d{1,3})\b(.*)$', re.I)
_PTS_RE = re.compile(r'\(\s*([\d.,]+)\s*(?:pts?|points?)\s*\)', re.I)


def apply_table_keys(rubric, keys, multi=()):
    """Barème rédigé par l'IA : l'entrée de chaque question à clé du tableau de réponses est RÉÉCRITE avec cette clé (et les points que l'IA lui a donnés) —
    l'IA ne choisit jamais la bonne réponse d'une question dont l'enseignant a donné la clé, et sa justification (parfois fausse) disparaît.
    Une entrée sans points lisibles reste intacte (rien n'est inventé). Retourne (barème, [numéros réécrits])."""
    lines = (rubric or '').split('\n')
    heads = [(i, int(m.group(1))) for i, m in ((i, _RUBRIC_HEAD_RE.match(l)) for i, l in enumerate(lines)) if m]
    if not heads:
        return rubric, []
    out, done, last = [], [], 0
    for idx, (i, num) in enumerate(heads):
        end = heads[idx + 1][0] if idx + 1 < len(heads) else len(lines)
        for k in range(i + 1, end):                      # la ligne de total ou le séparateur finaux ne font pas partie de la dernière entrée
            if re.match(r'^\s*(?:─{3,}|-{3,}|TOTAL\b|Total\b)', lines[k]):
                end = k
                break
        if num not in keys:
            continue
        pm = _PTS_RE.search(lines[i]) or next((m for m in (_PTS_RE.search(x) for x in lines[i + 1:end]) if m), None)
        if not pm:
            continue
        out += lines[last:i]
        ls = keys[num]
        plural = num in multi or len(ls) > 1
        out += [f"Question {num} ({pm.group(1)} pts) :", f"  • Bonne{'s' if plural else ''} réponse{'s' if plural else ''} : " + ', '.join(f"{x})" for x in ls)]
        last = end
        done.append(num)
    out += lines[last:]
    return '\n'.join(out), done


# ── Titres numérotés qui ne sont PAS des questions : « 1.Consignes », « 2. Contexte général » ───────────────────────────────────────────────────────────
# Le lecteur les prenait pour les questions 1 et 2 (une zone de réponse sous « Consignes ») et décalait tout le reste de 2 : le barème, écrit par l'IA sur
# les VRAIES questions (3 à 13), ne correspondait plus (examen « Modèles d'organisation et contrôle de gestion »). Le numéro est retiré, le titre reste.
_HEADING_WORD_RE = re.compile(
    r"^(?:consignes?|instructions?|contexte|pr[ée]sentation|[ée]nonc[ée]s?|donn[ée]es|annexes?|informations?|documents?|introduction|objectifs?|modalit[ée]s|"
    r"mat[ée]riel|rappels?|avertissements?|remarques?|notations?|dur[ée]e|bar[eè]me|r[èe]gles?)\b", re.I)


def _numbered_headings(lines):
    out, n = list(lines), 0
    # Preuve d'un sujet : au moins 3 vraies questions (phrases longues ou « ? ») numérotées ; sinon (plan de cours, sommaire) rien n'est réécrit.
    sentences = sum(1 for l in lines if (_Q_RE.match(l) and not _stray_number_line(l)
                    and (len(_Q_RE.match(l).group(4).split()) >= 6 or '?' in _Q_RE.match(l).group(4) or _TYPE_MARK_RE.search(l))))
    if sentences < 3:
        return out, 0
    for i, l in enumerate(lines):
        m = _Q_RE.match(l)
        if not m or _stray_number_line(l):
            continue
        t = m.group(4).strip()
        if not t or len(t.split()) > 4 or '?' in t or _TYPE_MARK_RE.search(t) or not _HEADING_WORD_RE.match(t) or not t[0].isalpha():
            continue
        nxt = next((x for x in lines[i + 1:] if x.strip()), '')
        if _CHOICE_RE.match(nxt):
            continue
        out[i] = t.rstrip(' :') if not re.match(r'^\s*(?:Question|Q)\b', l, re.I) else l
        n += 0 if out[i] == l else 1
    return out, n


def _unique_numbers(lines):
    """Filet de sécurité : si, APRÈS toutes les remises en forme, deux questions d'un vrai sujet d'examen gardent le même numéro (sous-questions « 1. 2. 3. »
    numérotées dans chaque exercice, numéro recopié deux fois…), tout est renuméroté 1..N dans l'ordre du document. Les réponses sont rangées par numéro :
    deux questions de même numéro se partageaient la même réponse (sujet 102 : 30 notées pour 37 affichées) et l'examen était bloqué par le contrôle.
    Mêmes garde-fous que _renumber : lignes de référence/norme/page jamais touchées, et seulement s'il y a la preuve d'un sujet d'examen (majorité de vraies
    questions : marqueur [QCM]… ou propositions A. B.) — un document de cours ou une liste de plan n'est jamais réécrit."""
    allq = _question_numbers(lines)
    qs = [(idx, n) for idx, n in allq if not _stray_number_line(lines[idx])]
    nums = [n for _, n in qs]
    if len(nums) < 2 or len(set(nums)) == len(nums):
        return lines, 0
    if len(qs) != len(allq) and sum(1 for idx, _ in qs if _real_question_start(lines, idx)) < 0.6 * len(qs):
        return lines, 0
    if sum(1 for idx, _ in qs if _real_question_start(lines, idx)) < 0.6 * len(qs):
        return lines, 0
    out = list(lines)
    for new, (idx, old) in enumerate(qs, 1):
        m = _Q_RE.match(out[idx])
        out[idx] = f'{m.group(1)}{new}{m.group(3)}{m.group(4)}'
    return out, len(qs)


def normalize(content):
    """Retourne (contenu_normalisé, liste de modifications lisibles). Aucune écriture ailleurs."""
    if not content or not isinstance(content, str):
        return content, []
    lines = content.split('\n')
    notes = []
    lines, n = _bare_headings(lines)
    if n:
        notes.append(f"{n} titre(s) « Question N » seul(s) sur leur ligne recollé(s) à leur énoncé")
    lines, n = _split_inline_options(lines)
    if n:
        notes.append(f"{n} ligne(s) de propositions numérotées remises une par ligne")
    lines, n = _numbered_options(lines)
    if n:
        notes.append(f"{n} série(s) de propositions numérotées 1. 2. 3. converties en propositions lettrées A) B) C)")
    lines, n = _exercise_to_question(lines)
    if n:
        notes.append(f"{n} exercice(s) sans question numérotée devenu(s) une question ouverte")
    lines, n = _numbered_headings(lines)
    if n:
        notes.append(f"{n} titre(s) numéroté(s) (« 1.Consignes », « 2. Contexte ») qui n'étaient pas des questions")
    lines, n = _task_to_question(lines)
    if n:
        notes.append(f"{n} cas pratique(s) sans question numérotée (« Travail à faire ») devenu(s) une question ouverte")
    lines, n = _pdf_noise(lines)
    if n:
        notes.append(f"{n} pied(s) de page, point(s) isolé(s) retirés ou énoncé(s) séparé(s) de la proposition précédente")
    lines, n = _vf_tables(lines)
    if n:
        notes.append(f"{n} ligne(s) de tableau Vrai/Faux converties en questions [VF]")
    lines, n = _unglue_heading(lines)
    if n:
        notes.append(f"{n} titre(s) de partie collé(s) à une question remis sur leur propre ligne")
    lines, n = _unglue(lines)
    if n:
        notes.append(f"{n} question(s) recollée(s) à la fin d'un énoncé remises sur leur propre ligne")
    lines, n = _renumber(lines)
    if n:
        notes.append(f"numérotation rendue continue (1 à {n}) : les numéros repartaient de 1 d'un exercice à l'autre")
    lines, n = _unique_numbers(lines)
    if n:
        notes.append(f"numérotation rendue unique (1 à {n}) : deux questions portaient le même numéro")
    return '\n'.join(lines), notes


def _before_save(mapper, connection, target):
    new, notes = normalize(target.content)
    if notes:
        target.content = new


def install():
    """À appeler une fois au démarrage : tout sujet créé ou modifié est remis au format avant enregistrement."""
    from sqlalchemy import event
    from models import Subject
    event.listen(Subject, 'before_insert', _before_save)
    event.listen(Subject, 'before_update', _before_save)


# ── Barème écrit SANS IA à partir de clés lues dans le corrigé (une ou plusieurs lettres) ───────────────────────────────────────────────────────────
_ALL_OR_NOTHING_RE = re.compile(r'pour\s+laquelle\s+(?:les|toutes\s+les)\s+[^.]{0,80}?coch[ée]e?s?[^.]{0,40}?rapporte|si\s+et\s+seulement\s+si|(?:uniquement|seulement)\s+si\s+(?:toutes|les\s+\d+)', re.I)
_PER_QUESTION_POINTS_RE = re.compile(r'rapporte\s+(\d+(?:[.,]\d+)?)\s+points?', re.I)


def consigne_flags(text):
    """Règles écrites dans la consigne : notation « tout ou rien » et points par question (« … rapporte 2 points »)."""
    m = _PER_QUESTION_POINTS_RE.search(text or '')
    return {'all_or_nothing': bool(_ALL_OR_NOTHING_RE.search(text or '')), 'points': float(m.group(1).replace(',', '.')) if m else None}


def rubric_from_inline_keys(content, keys, total_points=20, flags=None):
    """(contenu, barème) écrits depuis les clés du corrigé, sans IA : « Bonnes réponses : D), E) », « Notation : tout ou rien » si la consigne l'annonce, points de la
    consigne (« rapporte 2 points ») sinon total réparti. Une question dont la clé est absente, ou hors de ses propositions, annule tout : ('', '') — jamais de clé devinée.
    Les questions à clé de plusieurs lettres passent de [QCM] à [QCM_MULTI]."""
    from routes.exams import _parse_subject_blocks_ordered
    flags = flags or {}
    qs = [b for b in _parse_subject_blocks_ordered(content) if b['type'] in ('qcm', 'qcm_multi')]
    if not qs:
        return content, ''
    for b in qs:
        letters = keys.get(int(b['num']))
        have = {c['letter'] for c in (b.get('choices') or [])}
        if not letters or not set(letters) <= have:
            return '', ''
    per = flags.get('points') or round(total_points / len(qs), 2)
    per_s = str(int(per)) if float(per).is_integer() else str(per).replace(',', '.')
    lines, out = content.split('\n'), ['=== BARÈME DE NOTATION (écrit depuis le corrigé de l\'enseignant) ===', '']
    for b in qs:
        n, ls = int(b['num']), keys[int(b['num'])]
        multi = len(ls) > 1 or b['type'] == 'qcm_multi'
        if multi:
            for i, l in enumerate(lines):
                if re.match(r'\s*Question\s+%d\b' % n, l) and '[QCM]' in l:
                    lines[i] = l.replace('[QCM]', '[QCM_MULTI]')
        out += [f"Question {n} ({per_s} pts) :", f"  • Bonne{'s' if multi else ''} réponse{'s' if multi else ''} : " + ', '.join(f"{x})" for x in ls)]
        if multi and flags.get('all_or_nothing'):
            out.append('  • Notation : tout ou rien')
        out.append('')
    total = round(per * len(qs), 2)
    total_s = str(int(total)) if float(total).is_integer() else str(total)
    out += ['──────────────────────────', f'TOTAL : {total_s} / {total_s} points']
    return '\n'.join(lines), '\n'.join(out)
