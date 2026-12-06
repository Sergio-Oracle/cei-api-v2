"""
Helpers partagés — accessibles par app.py ET les blueprints.
"""
import re
from datetime import datetime, timezone


def utcnow() -> datetime:
    """datetime UTC compatible Python 3.12+"""
    return datetime.now(timezone.utc)


def require_admin(session):
    """Vérifie que l'utilisateur courant peut GÉRER LES COMPTES UTILISATEURS : l'administrateur
    ET, depuis le 06/12/2026, le responsable d'examen (« tout faire sauf toucher à l'administrateur »).
    La CONFIGURATION (Moodle, RAG, LTI, clés API) reste sur require_super_admin.
    Ferme la session et renvoie None sinon (à l'appelant de retourner 403). Le responsable n'a JAMAIS
    la main sur un compte administrateur : voir touches_admin() / peut_attribuer_role(), à appeler
    partout où une cible ou un rôle est en jeu."""
    from auth_paseto import get_current_user_id
    from models import User, UserRole
    user = session.query(User).filter_by(id=get_current_user_id()).first()
    if not user or user.role not in (UserRole.ADMIN, UserRole.RESPONSABLE_EXAMEN):
        session.close()
        return None
    return user


def require_super_admin(session):
    """ADMINISTRATEUR seul : configuration de la plateforme (Moodle, moteur RAG, LTI, clés d'accès externes).
    Le responsable d'examen n'y a PAS accès (décision du 06/12/2026) ; il gère les comptes, pas la configuration."""
    from auth_paseto import get_current_user_id
    from models import User, UserRole
    user = session.query(User).filter_by(id=get_current_user_id()).first()
    if not user or user.role != UserRole.ADMIN:
        session.close()
        return None
    return user


def touches_admin(actor, target_user) -> bool:
    """Vrai si `actor` (qui n'est pas administrateur) vise un compte ADMINISTRATEUR : interdit de l'enrôler,
    le modifier (nom, e-mail, mot de passe, rôle, activation) ou le supprimer."""
    from models import UserRole
    return actor.role != UserRole.ADMIN and target_user is not None and target_user.role == UserRole.ADMIN


def peut_attribuer_role(actor, role) -> bool:
    """Seul l'administrateur peut donner le rôle ADMINISTRATEUR (création, import, changement de rôle) ;
    le responsable d'examen attribue tous les autres rôles."""
    from models import UserRole
    return actor.role == UserRole.ADMIN or role != UserRole.ADMIN


MSG_ADMIN_PROTEGE = "Seul l'administrateur peut enrôler, modifier ou supprimer un compte administrateur."


def require_admin_like(session):
    """Administrateur OU responsable d'examen : tout ce que fait l'administrateur
    SAUF la gestion des utilisateurs (qui reste sur require_admin)."""
    from auth_paseto import get_current_user_id
    from models import User, UserRole
    user = session.query(User).filter_by(id=get_current_user_id()).first()
    if not user or user.role not in (UserRole.ADMIN, UserRole.RESPONSABLE_EXAMEN):
        session.close()
        return None
    return user


# ── Corrigé laissé DANS le sujet : jamais montré à l'étudiant (13/11/2026, balayage des 68 sujets réels : 27 sujets en laissaient voir) ─────────────
_ANS_INLINE_RE = re.compile(r'^[ \t]*[-–•*]?[ \t]*(?:Bonnes?\s+)?R[ée]ponses?\s+(?:correctes?|attendues?|exactes?)\s*:.*$\n?', re.M | re.I)   # « - Réponse correcte : C. Loi Zay »
_ANS_BONNE_RE = re.compile(r'^[ \t]*[-–•*]?[ \t]*Bonnes?\s+r[ée]ponses?\s*:\s*\(?[A-Fa-f]\b.*$\n?', re.M | re.I)                       # « Bonne réponse : C. texte »
_ANS_QN_RE = re.compile(r'^[ \t\xa0]*R[ée]ponses?\s+(?:à\s+la\s+)?[Qq]uestion\s+[\d.]+\s*[\xa0 ]*:.*$\n?', re.M)                          # « Réponse Question 1.2 : Faux »
_ANS_LONG_RE = re.compile(r'^[ \t\xa0]*R[ée]ponse[\xa0 ]*:[\xa0 ]*(?=\S.{14,}$)(?![_.\s…\xa0]+$).*$\n?', re.M)                                # « Réponse : <réponse modèle> » (pas « Réponse : ____ »)
_CORRIGE_START_RE = re.compile(r'^[ \t\xa0]*Corrig[ée]s?\b(?:[\xa0 ]*(?:exercices?|questions?|type|de\b|du\b|des\b|d\'|:)|[\xa0 ]*\d)', re.I)
_CORRIGE_STOP_RE = re.compile(r'^[ \t\xa0]*(?:Exercice|Partie|Section|Part|Question|S[ée]quence|Activit[ée])\b', re.I)


def _strip_answer_keys(content: str) -> str:
    """Retire d'un sujet destiné aux étudiants les marques de corrigé : « - Réponse correcte : C. … », « Bonne réponse : C. … »,
    « Réponse Question 1.2 : Faux », « Réponse : <texte modèle> » et les blocs « Corrigé exercice 1.1 : … » (jusqu'au titre suivant :
    Exercice / Partie / Section / Question, ou la fin). Ne sert qu'à l'AFFICHAGE : la notation lit le sujet et le barème d'origine."""
    content = _ANS_INLINE_RE.sub('', content)
    content = _ANS_BONNE_RE.sub('', content)
    content = _ANS_QN_RE.sub('', content)
    content = _ANS_LONG_RE.sub('', content)
    out, skipping = [], False
    for line in content.split('\n'):
        if _CORRIGE_START_RE.match(line):
            skipping = True
            continue
        if skipping and _CORRIGE_STOP_RE.match(line):
            skipping = False
        if not skipping:
            out.append(line)
    return '\n'.join(out)


def strip_bareme_from_content(content: str) -> str:
    """Retirer la section barème du contenu du sujet (pour les étudiants)."""
    if not content:
        return content
    # Ligne de corrigé oubliée dans l'énoncé (« Bonne réponse : d ») : jamais montrée à l'étudiant
    # Même ligne uniquement ([ \t], jamais \s) : avec \s la suppression avalait aussi la ligne VIDE qui suit, et « ÉNONCÉ : … » se retrouvait
    # collé à la dernière proposition de la question précédente (examen 181, 14/11/2026).
    content = re.sub(r'^[ \t]*(?:Bonne[ \t]+)?[Rr][ée]ponse(?:[ \t]+(?:correcte|attendue|exacte))?[ \t]*:?[ \t]*\(?[A-Fa-f]\)?[ \t]*[.)]?[ \t]*$\n?', '', content, flags=re.M)
    content = _strip_answer_keys(content)
    m = re.search(r'\n[═=─]{5,}[^\n]*\n[^\n]*[Bb]ar[eè]me', content)
    if m:
        return content[:m.start()].rstrip()
    m = re.search(r'\n\s*[Bb]ar[eè]me\s+de\s+[Nn]otation', content, re.IGNORECASE)
    if m:
        return content[:m.start()].rstrip()
    m = re.search(r'\nBAR[ÈE]ME\s*\n', content)
    if m:
        return content[:m.start()].rstrip()
    return content
