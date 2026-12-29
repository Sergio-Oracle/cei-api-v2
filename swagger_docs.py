"""
CEI — Documentation API Swagger / OpenAPI 3.0
Accessible à /api/docs (Swagger UI) et /api/docs/openapi.json (spec brute)
Scan exhaustif — couvre tous les blueprints : app.py, proctoring_routes.py,
csv_import_routes.py, export_route.py, routes/{auth,exams,professor,admin_users,
formations,superviseur,subjects,question_bank,papers,reclamations,transcripts,
statistics,notifications}.py
Le nombre d'endpoints documentés (badges Swagger UI / ReDoc) est calculé
automatiquement depuis OPENAPI_SPEC["paths"] — voir _ENDPOINT_COUNT plus bas.
Rien à mettre à jour à la main quand une route est ajoutée/retirée.
"""
import os
import re
import copy
import base64
import secrets as _secrets
from functools import wraps
from flask import Blueprint, jsonify, request, Response

swagger_bp = Blueprint('swagger', __name__)

# ─────────────────────────────────────────────────────────────────────────────
# Basic Auth — credentials lus depuis .env (DOCS_USER / DOCS_PASS). Si absents,
# on génère un mot de passe aléatoire au démarrage plutôt que de retomber sur
# un identifiant connu/faible codé en dur : /api/docs reste alors verrouillé
# (fail closed) au lieu d'être protégé par un secret déjà présent en clair
# dans l'historique git.
# ─────────────────────────────────────────────────────────────────────────────

_DOCS_USER = os.getenv('DOCS_USER') or 'admin'
_DOCS_PASS = os.getenv('DOCS_PASS') or _secrets.token_urlsafe(24)

def _require_docs_auth(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        auth = request.headers.get('Authorization', '')
        if auth.startswith('Basic '):
            try:
                decoded = base64.b64decode(auth[6:]).decode('utf-8')
                user, pwd = decoded.split(':', 1)
                if user == _DOCS_USER and pwd == _DOCS_PASS:
                    return f(*args, **kwargs)
            except Exception:
                pass
        return Response(
            'Accès réservé aux développeurs autorisés.',
            401,
            {'WWW-Authenticate': 'Basic realm="CEI API Docs"'}
        )
    return decorated

# ─────────────────────────────────────────────────────────────────────────────
# Docs Swagger par rôle (/api/docs/<role>) — module Professeur/Étudiant/
# Surveillant/Superviseur uniquement (jamais Admin), chacun avec ses propres
# identifiants Basic Auth, ne montrant que /api/external/<role>/* (voir
# routes/external/). Même philosophie fail-closed que _DOCS_USER/_DOCS_PASS.
# ─────────────────────────────────────────────────────────────────────────────

_ROLE_DOCS_CREDS = {
    'professor':   (os.getenv('DOCS_PROF_USER')       or 'prof',        os.getenv('DOCS_PROF_PASS')       or _secrets.token_urlsafe(24)),
    'student':     (os.getenv('DOCS_STUDENT_USER')     or 'student',     os.getenv('DOCS_STUDENT_PASS')     or _secrets.token_urlsafe(24)),
    'surveillant': (os.getenv('DOCS_SURVEILLANT_USER') or 'surveillant', os.getenv('DOCS_SURVEILLANT_PASS') or _secrets.token_urlsafe(24)),
    'superviseur': (os.getenv('DOCS_SUPERVISEUR_USER') or 'superviseur', os.getenv('DOCS_SUPERVISEUR_PASS') or _secrets.token_urlsafe(24)),
}

_ROLE_LABELS = {
    'professor':   'Professeur',
    'student':     'Étudiant',
    'surveillant': 'Surveillant',
    'superviseur': 'Superviseur',
}


def _check_role_docs_auth(role: str) -> bool:
    creds = _ROLE_DOCS_CREDS.get(role)
    if not creds:
        return False
    expected_user, expected_pass = creds
    auth = request.headers.get('Authorization', '')
    if auth.startswith('Basic '):
        try:
            decoded = base64.b64decode(auth[6:]).decode('utf-8')
            user, pwd = decoded.split(':', 1)
            return user == expected_user and pwd == expected_pass
        except Exception:
            return False
    return False


def _role_docs_unauthorized(role: str) -> Response:
    return Response(
        'Accès réservé aux développeurs autorisés pour ce module.',
        401,
        {'WWW-Authenticate': f'Basic realm="CEI API Docs - {role}"'}
    )


def _filter_spec_for_role(role: str) -> dict:
    """Copie de OPENAPI_SPEC ne gardant que /api/external/<role>/* — pas les
    ~300 routes internes (voir décision dans le plan : la clé API/doc par
    rôle porte uniquement sur la petite surface externe dédiée).

    Filtre aussi `tags` et `components.securitySchemes` pour ne garder que
    ce qui est réellement utilisé par ces routes — sinon Swagger UI affiche
    quand même les sections vides (Administration, Académique, AgentSecret...)
    de l'API interne, ce qui noie les 2-3 vraies routes du module et rend le
    bouton "Authorize" confus (un champ AgentSecret sans rapport apparaît).
    """
    filtered = copy.deepcopy(OPENAPI_SPEC)
    prefix = f'/api/external/{role}/'
    filtered['paths'] = {p: m for p, m in OPENAPI_SPEC['paths'].items() if p.startswith(prefix)}
    # Deux routes d'obtention de jeton, indispensables pour appeler les
    # routes ci-dessus mais absentes du préfixe /api/external/<rôle>/ —
    # sans elles, un dev lisant UNIQUEMENT sa propre doc par rôle n'aurait
    # aucun moyen visible d'obtenir un Bearer token (ni pour se connecter à
    # la main via Swagger avec un compte de test, ni pour l'échange
    # Keycloak côté backend ENT). Incluses dans CHAQUE doc par rôle, pas
    # seulement la doc admin.
    for extra_path in ('/api/auth/login', '/api/auth/oidc/exchange'):
        if extra_path in OPENAPI_SPEC['paths']:
            filtered['paths'][extra_path] = OPENAPI_SPEC['paths'][extra_path]

    used_tags = {
        tag
        for methods in filtered['paths'].values()
        for op in methods.values()
        if isinstance(op, dict)
        for tag in op.get('tags', [])
    }
    filtered['tags'] = [t for t in filtered.get('tags', []) if t.get('name') in used_tags]

    used_schemes = {
        scheme
        for methods in filtered['paths'].values()
        for op in methods.values()
        if isinstance(op, dict)
        for req in op.get('security', [])
        for scheme in req
    }
    schemes = filtered.get('components', {}).get('securitySchemes', {})
    filtered.setdefault('components', {})['securitySchemes'] = {
        k: v for k, v in schemes.items() if k in used_schemes
    }

    # Liste des routes testables générée à partir des routes réellement
    # présentes, jamais recopiée à la main (donc ne peut pas se
    # désynchroniser si une route externe est ajoutée/retirée).
    role_label = _ROLE_LABELS.get(role, role.capitalize())

    def _clean_summary(summary: str) -> str:
        # Les summaries des routes /api/external/* commencent par "[Rôle] " —
        # inutile de le répéter, le titre de la doc l'indique déjà.
        return re.sub(r'^\[[^\]]+\]\s*', '', summary or '')

    route_lines = "\n".join(
        f"- `{method.upper()} {path}` — {_clean_summary(op.get('summary', ''))}"
        for path, methods in sorted(filtered['paths'].items())
        for method, op in methods.items()
        if isinstance(op, dict)
    )
    filtered['info'] = dict(filtered.get('info', {}))
    filtered['info']['description'] = (
        f"Documentation **{role_label}** — intégration externe ENT.\n\n"
        f"## Routes testables avec ce rôle\n{route_lines}\n\n"
        f"## Authentification requise (les deux, ensemble)\n"
        f"1. Un jeton utilisateur **{role_label}** valide (`Bearer <token>`, obtenu via "
        f"`POST /api/auth/login` ou le SSO UNCHK)\n"
        f"2. Une clé API d'intégration (`X-CEI-API-Key`) autorisée pour le module **{role_label}** — "
        f"fournie par l'administrateur CEI\n\n"
        f"Cliquez **Authorize** ci-dessus, renseignez les deux, puis **Try it out** sur une route.\n\n"
        f"> **Le jeton expire au bout d'1h** et n'est **pas** conservé d'une visite à l'autre sur "
        f"cette page (volontairement — un jeton oublié plusieurs jours dans le navigateur provoque "
        f"un `401 Token expiré` qui ressemble à tort à un bug de l'API). À chaque nouvelle session "
        f"de test : refaites `POST /api/auth/login`, copiez le **nouveau** `access_token`, et "
        f"recliquez **Authorize** avec cette valeur avant de tester une route."
    )
    return filtered


def _role_endpoint_count(role: str) -> int:
    return sum(1 for m in _filter_spec_for_role(role)['paths'].values()
               for k in m if k in ('get', 'post', 'put', 'delete', 'patch'))


def _localize_docs_html(html: str, role: str) -> str:
    """Repointe Swagger UI/ReDoc/JSON du bandeau de nav (et l'URL de la spec
    chargée par la page) vers les pages DE CE RÔLE plutôt que celles de
    l'admin — sinon un professeur cliquant "JSON" atterrissait sur
    /api/docs/openapi.json (identifiants admin, jamais les siens)."""
    html = html.replace('/api/docs', f'/api/docs/{role}')
    count = _role_endpoint_count(role)
    return html.replace(f'{_ENDPOINT_COUNT} endpoints', f'{count} endpoints')


def _role_swagger_html(role: str) -> str:
    return _localize_docs_html(_SWAGGER_HTML, role)


def _role_redoc_html(role: str) -> str:
    return _localize_docs_html(_REDOC_HTML, role)

# ─────────────────────────────────────────────────────────────────────────────
# Composants réutilisables
# ─────────────────────────────────────────────────────────────────────────────

_SCHEMAS = {
    "Error": {
        "type": "object",
        "properties": {"error": {"type": "string", "example": "Message d'erreur"}}
    },
    "Success": {
        "type": "object",
        "properties": {
            "success": {"type": "boolean"},
            "message": {"type": "string"}
        }
    },
    "ApiClient": {
        "type": "object",
        "description": "Clé d'intégration externe — identifie une application (ex. ENT UNCHK), pas une personne.",
        "properties": {
            "id":            {"type": "integer"},
            "name":          {"type": "string", "example": "ENT UNCHK"},
            "key_prefix":    {"type": "string", "description": "Préfixe de la clé, pour identification sans exposer la clé complète", "example": "cei_tZchdxGs"},
            "allowed_roles": {"type": "array", "items": {"type": "string", "enum": ["professor", "student", "surveillant", "superviseur"]}},
            "is_active":     {"type": "boolean"},
            "created_at":    {"type": "string", "format": "date-time"},
            "last_used_at":  {"type": "string", "format": "date-time", "nullable": True},
            "revoked_at":    {"type": "string", "format": "date-time", "nullable": True}
        }
    },
    "User": {
        "type": "object",
        "properties": {
            "id":              {"type": "integer"},
            "email":           {"type": "string", "example": "user@ec2lt.sn"},
            "full_name":       {"type": "string", "example": "Moussa Diallo"},
            "role":            {"type": "string", "enum": ["admin","professor","surveillant","superviseur","student"]},
            "niveau":          {"type": "string", "description": "Étudiant seulement. Code court (ex: 'L3') — dérivé automatiquement de formation.niveau.code quand formation_id est renseigné ; sinon texte libre parmi L1/L2/L3/M1/M2.", "example": "L3"},
            "niveau_name":     {"type": "string", "description": "Nom complet du niveau dérivé de la formation (ex: 'Licence 3'), absent si aucune formation n'est rattachée."},
            "formation_id":    {"type": "integer", "description": "Étudiant seulement. Rattacher une formation inscrit automatiquement l'étudiant à toutes les UE de cette formation."},
            "formation_code":  {"type": "string", "example": "L3-TR-DEV"},
            "formation_name":  {"type": "string"},
            "pole_code":       {"type": "string", "description": "Dérivé de la formation rattachée", "example": "STN"},
            "pole_name":       {"type": "string"},
            "is_active":       {"type": "boolean"},
            "email_verified":  {"type": "boolean"},
            "has_email":       {"type": "boolean"},
            "created_at":      {"type": "string", "format": "date-time"},
            "last_login":      {"type": "string", "format": "date-time"}
        }
    },
    "Subject": {
        "type": "object",
        "properties": {
            "id":           {"type": "integer"},
            "title":        {"type": "string", "example": "Examen de Réseaux L3"},
            "content":      {"type": "string"},
            "rubric":       {"type": "string"},
            "ec_id":        {"type": "integer"},
            "creator_id":   {"type": "integer"},
            "rag_grounded": {"type": "boolean", "description": "Sujet issu de « Générer Suggestions » sur des documents indexés : sa correction IA s'appuie sur le cours (barème + passages), pas sur les connaissances générales de l'IA"},
            "created_at":   {"type": "string", "format": "date-time"},
            "papers_count": {"type": "integer"}
        }
    },
    "StudentPaper": {
        "type": "object",
        "properties": {
            "id":           {"type": "integer"},
            "subject_id":   {"type": "integer"},
            "student_id":   {"type": "integer"},
            "student_name": {"type": "string"},
            "score":        {"type": "number", "format": "float", "example": 14.5},
            "grade":        {"type": "string", "description": "Feedback IA complet"},
            "filename":     {"type": "string"},
            "corrected_at": {"type": "string", "format": "date-time"},
            "email_sent":   {"type": "boolean"}
        }
    },
    "OnlineExam": {
        "type": "object",
        "description": "Champs réels renvoyés par OnlineExam.to_dict() (models.py) — pas de champ access_code/max_attempts : la reprise après déconnexion utilise un code persistant et self-service par tentative (voir /api/online_exams/{exam_id}/start). Copie JAMAIS affichée (exam_seen_at nul et aucune réponse) : reprise immédiate, sans code ni notification (`resumed_without_code`) ; `my_attempt.never_seen` le signale au tableau de bord.",
        "properties": {
            "id":                  {"type": "integer"},
            "subject_id":          {"type": "integer"},
            "subject_title":       {"type": "string"},
            "title":               {"type": "string"},
            "instructions":        {"type": "string"},
            "duration_minutes":    {"type": "integer", "example": 90, "description": "Calculé automatiquement à partir de start_time/end_time"},
            "start_time":          {"type": "string", "format": "date-time"},
            "end_time":            {"type": "string", "format": "date-time"},
            "status":              {"type": "string", "enum": ["draft","scheduled","active","closed"]},
            "max_tab_switches":    {"type": "integer", "default": 2},
            "enable_copy_paste":   {"type": "boolean", "default": False},
            "enable_right_click":  {"type": "boolean", "default": False},
            "enable_file_download": {"type": "boolean", "default": False, "description": "Autoriser le téléchargement des fichiers du sujet"},
            "randomize_questions": {"type": "boolean", "default": False},
            "questions_per_page":  {"type": "integer", "default": 5},
            "time_per_question_seconds": {"type": "integer", "nullable": True, "description": "Minuteur par page pour les questions fermées (QCM/Vrai-Faux uniquement, jamais les questions ouvertes). NULL/absent = désactivé. À expiration, avance automatique à la page suivante."},
            "max_no_face_count":   {"type": "integer", "default": 10},
            "ban_on_devtools":     {"type": "boolean", "default": True},
            "auto_ban_enabled":    {"type": "boolean", "default": False},
            "auto_correct":        {"type": "boolean", "default": False},
            "results_published":   {"type": "boolean", "default": False},
            "enable_calculator":   {"type": "boolean", "default": False, "description": "Calculatrice scientifique intégrée à la page de composition"},
            "enable_scratchpad":   {"type": "boolean", "default": False, "description": "Brouillon intégré (texte avec symboles maths + dessin) à la page de composition. Privé : reste sur l'appareil de l'étudiant, jamais envoyé, noté ni visible de l'enseignant ; effacé à la remise"},
            "enable_rich_answers": {"type": "boolean", "default": True, "description": "Éditeur à mise en forme pour les questions ouvertes (gras, italique, souligné, listes, tableaux). Activé par défaut à la création ; les examens existants gardent la zone de texte simple."},
            "allow_secondary_camera": {"type": "boolean", "default": False, "description": "Autorise l'étudiant à coupler une caméra secondaire via smartphone (angle latéral)"},
            "require_biometric": {"type": "boolean", "default": False, "description": "Exige une vérification d'identité par reconnaissance faciale avant l'accès à cet examen (opt-in par examen, décoché par défaut pour tout nouvel examen — les examens créés avant ce champ ne sont pas rétroactivement modifiés)"},
            "run_environment_scan": {"type": "boolean", "default": False, "description": "Exige un scan de l'environnement (webcam, ~8s) avant que l'étudiant puisse composer (opt-in par examen, décoché par défaut pour tout nouvel examen — les examens créés avant ce champ ne sont pas rétroactivement modifiés)"},
            "auto_correct":        {"type": "boolean", "default": False, "description": "Correction IA automatique dès qu'un étudiant soumet sa copie"},
            "scheduled_correction_at": {"type": "string", "format": "date-time", "nullable": True, "description": "Heure précise programmée pour corriger en bloc toutes les copies soumises non corrigées — voir /api/agent/run_scheduled_correction/{exam_id}"},
            "correction_triggered_at": {"type": "string", "format": "date-time", "nullable": True, "description": "Renseigné automatiquement une fois la correction planifiée effectivement déclenchée — empêche tout second déclenchement"},
            "creator_name":        {"type": "string"},
            "created_at":          {"type": "string", "format": "date-time"},
            "is_active":           {"type": "boolean"},
            "attempts_count":      {"type": "integer", "description": "Participants RÉELS : étudiants qui ont eu leur copie sous les yeux (exam_seen_at renseigné). Une tentative créée au clic sur « Démarrer » puis bloquée avant la page d'examen (caméra, micro, réseau) n'est pas comptée."}
        }
    },
    "ExamAttempt": {
        "type": "object",
        "properties": {
            "id":             {"type": "integer"},
            "exam_id":        {"type": "integer"},
            "student_id":     {"type": "integer"},
            "student_name":   {"type": "string"},
            "status":         {"type": "string", "enum": ["in_progress","submitted","auto_submitted","graded","banned"]},
            "score":          {"type": "number", "format": "float"},
            "risk_score":     {"type": "integer", "minimum": 0, "maximum": 100},
            "tab_switches":   {"type": "integer"},
            "warnings_count": {"type": "integer"},
            "started_at":     {"type": "string", "format": "date-time"},
            "submitted_at":   {"type": "string", "format": "date-time"},
            "last_seen_at":   {"type": "string", "format": "date-time", "nullable": True, "description": "Horodatage du dernier heartbeat reçu (voir /api/exam_attempts/{attempt_id}/heartbeat). Purement informatif — ne déclenche jamais de violation/risk_score, sert uniquement au badge 'hors ligne' côté surveillant au-delà du seuil (60s)."}
        }
    },
    "Pole": {
        "type": "object",
        "description": "Pôle académique UNCHK — racine de la hiérarchie Pôle → Niveau → Formation.",
        "properties": {
            "id":               {"type": "integer"},
            "code":             {"type": "string", "example": "STN"},
            "name":             {"type": "string", "example": "Sciences et Technologies du Numérique"},
            "description":      {"type": "string"},
            "is_active":        {"type": "boolean"},
            "formations_count": {"type": "integer", "description": "Nombre de formations rattachées (via un Niveau de ce pôle)"},
            "created_at":       {"type": "string", "format": "date-time"}
        }
    },
    "Niveau": {
        "type": "object",
        "description": "Niveau académique (Licence 1..Master 2), rattaché à un Pôle. Le code n'est pas unique globalement — seulement par pôle (ex: 'L1' peut exister sous STN ET sous LSHE).",
        "properties": {
            "id":               {"type": "integer"},
            "code":             {"type": "string", "example": "L3"},
            "name":             {"type": "string", "example": "Licence 3"},
            "description":      {"type": "string"},
            "pole_id":          {"type": "integer"},
            "pole_code":        {"type": "string", "example": "STN"},
            "pole_name":        {"type": "string"},
            "is_active":        {"type": "boolean"},
            "formations_count": {"type": "integer"},
            "created_at":       {"type": "string", "format": "date-time"}
        }
    },
    "Formation": {
        "type": "object",
        "properties": {
            "id":              {"type": "integer"},
            "code":            {"type": "string", "example": "L3-TR-DEV"},
            "name":            {"type": "string", "example": "Licence 3 Telecoms-DevOps"},
            "level":           {"type": "string", "description": "Texte synchronisé automatiquement depuis niveau.name — ne pas définir directement, dérivé de niveau_id", "example": "Licence 3"},
            "department":      {"type": "string", "example": "Trunc Commun"},
            "description":     {"type": "string"},
            "niveau_id":       {"type": "integer", "description": "Niveau de rattachement — détermine aussi pole_id (dérivé, non saisi directement)"},
            "niveau_code":     {"type": "string", "example": "L3"},
            "niveau_name":     {"type": "string", "example": "Licence 3"},
            "pole_id":         {"type": "integer", "description": "Dérivé de niveau.pole_id — ne pas définir directement"},
            "pole_code":       {"type": "string", "example": "STN"},
            "pole_name":       {"type": "string"},
            "is_active":       {"type": "boolean"},
            "semesters_count": {"type": "integer"},
            "created_at":      {"type": "string", "format": "date-time"}
        }
    },
    "Semester": {
        "type": "object",
        "properties": {
            "id":           {"type": "integer"},
            "name":         {"type": "string", "example": "Semestre 1"},
            "formation_id": {"type": "integer"},
            "order":        {"type": "integer"}
        }
    },
    "UE": {
        "type": "object",
        "properties": {
            "id":          {"type": "integer"},
            "name":        {"type": "string", "example": "Réseaux et Télécommunications"},
            "code":        {"type": "string", "example": "RT301"},
            "semester_id": {"type": "integer"},
            "credits":     {"type": "number"},
            "coefficient": {"type": "number"}
        }
    },
    "EC": {
        "type": "object",
        "properties": {
            "id":          {"type": "integer"},
            "name":        {"type": "string", "example": "Protocoles TCP/IP"},
            "code":        {"type": "string", "example": "RT301-01"},
            "ue_id":       {"type": "integer"},
            "coefficient": {"type": "number"},
            "cm":          {"type": "number", "description": "Heures Cours Magistral"},
            "td":          {"type": "number", "description": "Heures Travaux Dirigés"},
            "tp":          {"type": "number", "description": "Heures Travaux Pratiques"},
            "tpe":         {"type": "number", "description": "Travail Personnel Étudiant"},
            "projets":     {"type": "number", "description": "Heures de projets (activités de terrain, services à la communauté), comptées dans le VHT"},
            "tpe_semi_dirige": {"type": "number", "nullable": True, "description": "TPE semi-dirigé (notes de lecture, travaux à rendre…)"},
            "tpe_non_dirige":  {"type": "number", "nullable": True, "description": "TPE non dirigé"},
            "vht":         {"type": "number", "description": "Volume Horaire Total"},
            "is_active":   {"type": "boolean"}
        }
    },
    "ProctorGroup": {
        "type": "object",
        "description": "Groupe de surveillants rattaché à un ou plusieurs EC — chaque membre est automatiquement affecté à tout nouvel examen créé pour ces EC.",
        "properties": {
            "id":         {"type": "integer"},
            "name":       {"type": "string", "example": "Surveillants Informatique L1"},
            "created_by": {"type": "string", "description": "Nom de l'admin ayant créé le groupe"},
            "created_at": {"type": "string", "format": "date-time"},
            "ec_ids":     {"type": "array", "items": {"type": "integer"}},
            "vigilance_level": {"type": "string", "enum": ["A", "B", "C"], "default": "A", "description": "Niveau de vigilance exigé des membres pour être comptés 'actifs et engagés' côté superviseur"},
            "members": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "id":                     {"type": "integer", "description": "id de la ligne d'appartenance au groupe"},
                        "proctor_id":             {"type": "integer"},
                        "proctor_name":           {"type": "string"},
                        "proctor_email":          {"type": "string"},
                        "proctor_last_login":     {"type": "string", "format": "date-time", "nullable": True}
                    }
                }
            },
            "supervisors": {
                "type": "array",
                "description": "Un ou plusieurs superviseurs peuvent être rattachés au même groupe.",
                "items": {
                    "type": "object",
                    "properties": {
                        "id":                {"type": "integer", "description": "id de la ligne de rattachement (à utiliser pour DELETE .../supervisors/{id})"},
                        "supervisor_id":     {"type": "integer"},
                        "supervisor_name":   {"type": "string"},
                        "supervisor_email":  {"type": "string"}
                    }
                }
            }
        }
    },
    "Reclamation": {
        "type": "object",
        "properties": {
            "id":       {"type": "integer"},
            "paper_id": {"type": "integer"},
            "reason":   {"type": "string"},
            "status":   {"type": "string", "enum": ["pending","resolved","rejected"]},
            "response": {"type": "string"},
            "ia_proposed_status": {"type": "string"},
            "ia_proposed_score":  {"type": "number"},
            "created_at": {"type": "string", "format": "date-time"}
        }
    },
    "GradeTranscript": {
        "type": "object",
        "properties": {
            "id":              {"type": "integer"},
            "student_id":      {"type": "integer"},
            "student_name":    {"type": "string"},
            "semester_id":     {"type": "integer"},
            "semester_name":   {"type": "string"},
            "formation_name":  {"type": "string"},
            "gpa":             {"type": "number"},
            "total_credits":   {"type": "integer"},
            "obtained_credits":{"type": "integer"},
            "validated":       {"type": "boolean"},
            "generated_at":    {"type": "string", "format": "date-time"}
        }
    },
    "AgentAlert": {
        "type": "object",
        "properties": {
            "exam_id":      {"type": "integer"},
            "exam_title":   {"type": "string"},
            "attempt_id":   {"type": "integer"},
            "student_name": {"type": "string"},
            "risk_score":   {"type": "integer", "minimum": 0, "maximum": 100},
            "level":        {"type": "string", "enum": ["ALERTE","URGENT"]},
            "no_face":      {"type": "integer"},
            "multi_face":   {"type": "integer"},
            "tab_switches": {"type": "integer"},
            "ai_note":      {"type": "string"},
            "timestamp":    {"type": "string", "format": "date-time"},
            "read":         {"type": "boolean"}
        }
    },
    "ExamIncident": {
        "type": "object",
        "properties": {
            "id":           {"type": "integer"},
            "attempt_id":   {"type": "integer"},
            "student_name": {"type": "string"},
            "event_type":   {"type": "string"},
            "severity":     {"type": "string", "enum": ["high","medium","low"]},
            "timestamp":    {"type": "string", "format": "date-time"}
        }
    }
}

_RESPONSES = {
    "Unauthorized": {
        "description": "Token JWT manquant ou invalide",
        "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Error"}}}
    },
    "Forbidden": {
        "description": "Droits insuffisants",
        "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Error"}}}
    },
    "NotFound": {
        "description": "Ressource introuvable",
        "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Error"}}}
    }
}

# ─────────────────────────────────────────────────────────────────────────────
# Spec OpenAPI 3.0 complète
# ─────────────────────────────────────────────────────────────────────────────

OPENAPI_SPEC = {
    "openapi": "3.0.3",
    "info": {
        "title": "CEI — Centre d'Examen Intelligent API",
        "version": "2.1.0",
        "description": (
            "API REST complète de la plateforme CEI de l'**UNCHK — VisioPLUS**.\n\n"
            "## Authentification\n"
            "1. `POST /api/auth/login` → récupérer `access_token`\n"
            "2. Bouton **Authorize** → saisir `Bearer <access_token>`\n\n"
            "## Rôles\n"
            "| Rôle | Accès |\n|---|---|\n"
            "| `admin` | Complet |\n"
            "| `responsable_examen` | Tout ce que fait l'administrateur SAUF la gestion des utilisateurs (comptes, rôles, imports de comptes) ; présent d'office dans tous les EC, il agit à la place d'un enseignant indisponible. Peut lire la liste des enseignants/surveillants/superviseurs (GET /api/admin/users?role=…, jamais celle des étudiants) |\n"
            "| `professor` | Sujets, examens, corrections |\n"
            "| `superviseur` | Supervision des groupes de surveillants (dashboard, demandes d'appel) |\n"
            "| `surveillant` | Dashboard surveillance |\n"
            "| `student` | Examens, notes, réclamations |\n\n"
            "## Chaîne IA\n"
            "Anthropic Claude → Google Gemini → DeepSeek → Ollama local\n\n"
            "## Score de risque (proctoring)\n"
            "| Événement | Points |\n|---|---|\n"
            "| Visage absent | +10 |\n| Plusieurs visages | +20 |\n"
            "| Changement onglet | +15 (max 60) |\n| Avertissement | +5 (max 40) |\n\n"
            "## Documentation par rôle (intégration externe ENT)\n"
            "Cette documentation-ci (celle que vous consultez, sur `/api/docs`) est réservée à "
            "l'**administrateur CEI** : elle couvre **toutes** les routes internes (API Externe "
            "comprise) et sert notamment à **créer/révoquer les clés API** partenaires "
            "(tag **Administration** → `POST`/`PUT /api/admin/api-clients`) — cliquez **Authorize** "
            "avec votre jeton admin, dépliez la route, **Try it out**, remplissez et **Execute**. "
            "C'est la manière prévue de gérer ces clés : action manuelle, volontairement réservée à "
            "l'admin, pas de création automatique.\n\n"
            "Les autres rôles (professeur/étudiant/surveillant/superviseur) ont chacun leur **propre** "
            "documentation, séparée et restreinte à leur module :\n\n"
            "| Rôle | Documentation | Ce qu'ils peuvent tester |\n|---|---|---|\n"
            "| Professeur | `/api/docs/professor` | Uniquement `/api/external/professor/*` |\n"
            "| Étudiant | `/api/docs/student` | Uniquement `/api/external/student/*` |\n"
            "| Surveillant | `/api/docs/surveillant` | Uniquement `/api/external/surveillant/*` |\n"
            "| Superviseur | `/api/docs/superviseur` | Uniquement `/api/external/superviseur/*` |\n\n"
            "Chacune de ces 4 pages a ses propres identifiants Basic Auth (distincts de ceux de "
            "cette page admin) et n'affiche jamais les routes internes ni les autres modules."
        ),
        "contact": {
            "name": "UNCHK — VisioPLUS",
            "email": "visioplus@unchk.edu.sn",
            "url": "https://dev-cei.ddns.net"
        },
        "license": {"name": "MIT", "url": "https://opensource.org/licenses/MIT"}
    },
    "servers": [
        {"url": "https://dev-cei.ddns.net", "description": "Production UNCHK"},
        {"url": "http://localhost:5000",    "description": "Développement local"}
    ],
    "tags": [
        {"name": "Authentification",         "description": "Connexion PASETO v4, rafraîchissement token, déconnexion, profil, mot de passe"},
        {"name": "SSO / Fédération d'identité", "description": "Connexion via le Keycloak UNCHK (realm UNCHK) — authentifie l'utilisateur, le rôle CEI reste géré côté CEI"},
        {"name": "API Externe", "description": "Surface publique destinée à l'intégration ENT — nécessite un Bearer PASETO ET une clé X-CEI-API-Key. Documentée séparément par rôle sur /api/docs/<role> (professor/student/surveillant/superviseur), chacun avec ses propres identifiants Basic Auth."},
        {"name": "Administration",           "description": "Tableau de bord admin, utilisateurs, historique"},
        {"name": "Moteur RAG",               "description": "Moteur RAG (RAGFlow) relié à CEI depuis la page d'administration « Moteur RAG » — adresse + clé API chiffrée, un seul moteur en service à la fois, bascule sans interruption"},
        {"name": "Moodle",                   "description": "Synchronisation avec Moodle UNCHK (webservices REST, compte de service cei-integration) — cours Moodle ↔ EC CEI par code, étudiants par email, matière de cours pour la génération IA"},
        {"name": "Académique",               "description": "Pôles, Niveaux, Formations, semestres, UE, EC, inscriptions, affectations — hiérarchie Pôle → Niveau → Formation → Semestre → UE → EC"},
        {"name": "Groupes Surveillants",      "description": "Groupes de surveillants rattachés à un ou plusieurs EC — affectation automatique à chaque nouvel examen créé pour ces EC"},
        {"name": "Import CSV",               "description": "Import en masse d'utilisateurs et de maquette pédagogique"},
        {"name": "Sujets",                   "description": "Upload et gestion des sujets d'examen"},
        {"name": "Copies",                   "description": "Upload, correction IA et export des copies étudiants"},
        {"name": "Examens en ligne",         "description": "Création, gestion du cycle de vie et tentatives étudiants"},
        {"name": "Rattrapage",              "description": "Session de rattrapage : un examen à part, mêmes questions, réservé aux étudiants choisis (absents, sans moyens, empêchés). Distinct des vagues."},
        {"name": "Surveillant",              "description": "Routes dédiées aux surveillants : examens assignés, monitoring en direct, avertissements, bannissements, messages, enregistrements"},
        {"name": "Superviseur",              "description": "Rôle positionné au-dessus des surveillants : suivi de leur engagement réel (niveaux de vigilance A/B/C) et réponse aux demandes de reprise après déconnexion quand aucun surveillant n'est assigné"},
        {"name": "Proctoring",               "description": "Infrastructure de surveillance vidéo LiveKit — tokens, snapshots caméra, événements, enregistrements"},
        {"name": "Agent autonome",           "description": "API du service de surveillance IA autonome — statut, alertes, heartbeat"},
        {"name": "Intelligence Artificielle","description": "Génération de sujets et suggestions par IA"},
        {"name": "Réclamations",             "description": "Dépôt, traitement IA et décision sur les réclamations"},
        {"name": "Relevés de notes",         "description": "Génération et téléchargement des relevés PDF"},
        {"name": "Tableaux de bord",         "description": "Dashboards professeur et étudiant"},
        {"name": "Système",                  "description": "Endpoints d'infrastructure (health check pour load balancer / monitoring)"},
        {"name": "Biométrie",                "description": "Inscription et vérification d'un facteur biométrique (reconnaissance faciale ou WebAuthn) exigé à chaque accès à un examen"},
    ],
    "components": {
        "securitySchemes": {
            "BearerAuth": {
                "type": "http", "scheme": "bearer", "bearerFormat": "PASETO-v4-public",
                "description": "PASETO v4.public token obtenu via POST /api/auth/login"
            },
            "AgentSecret": {
                "type": "apiKey", "in": "header", "name": "X-Agent-Secret",
                "description": "Clé AGENT_SECRET_KEY du service agent proctor"
            },
            "ApiKeyAuth": {
                "type": "apiKey", "in": "header", "name": "X-CEI-API-Key",
                "description": "Clé d'intégration externe (ENT UNCHK), émise depuis la page admin CEI. À utiliser EN PLUS du Bearer PASETO normal — jamais seule."
            }
        },
        "schemas": _SCHEMAS,
        "responses": _RESPONSES
    },
    "security": [{"BearerAuth": []}],
    "paths": {

        # ══════════════════════════════════════════════════════════════════════
        # AUTHENTIFICATION
        # ══════════════════════════════════════════════════════════════════════

        "/api/auth/login": {"post": {
            "tags": ["Authentification"], "summary": "Connexion — obtenir un token PASETO v4",
            "description": "Retourne un **access token PASETO v4.public** (15 min, à stocker en mémoire) et pose un cookie httpOnly `cei_refresh` (7 jours) pour le rafraîchissement. **Session unique (étudiants uniquement, 24/08 puis 29/08)** : si le compte a déjà une session active sur un autre appareil, la connexion est refusée avec `409` — renvoyer `force: true` pour déconnecter l'autre appareil et se connecter quand même. Depuis le 29/08, `force: true` révoque réellement l'ancien appareil dès sa PROCHAINE requête (pas seulement à sa prochaine reconnexion) : l'access token porte un `sid` interne revérifié à chaque appel `@paseto_required`, tout endpoint appelé par l'ancien appareil renvoie alors `401 {session_superseded: true}`. **Rôle Moodle (25/09)** : un compte ÉTUDIANT qui enseigne dans un cours Moodle devient professeur à la connexion (le rôle Moodle prime) ; jamais l'inverse — professeur, admin, surveillant et superviseur gardent leur rôle.",
            "security": [],
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["email","password"],
                "properties": {
                    "email":    {"type": "string", "example": "serge@rtn.sn"},
                    "password": {"type": "string", "example": "passer"},
                    "force":    {"type": "boolean", "description": "Déconnecte l'autre appareil déjà connecté (étudiants) et procède à la connexion malgré le conflit de session."}
                }
            }}}},
            "responses": {
                "200": {"description": "Token PASETO retourné + cookie refresh posé", "content": {"application/json": {"schema": {
                    "type": "object",
                    "properties": {
                        "success":      {"type": "boolean"},
                        "access_token": {"type": "string", "example": "v4.public.eyJzdWIiOi..."},
                        "user":         {"$ref": "#/components/schemas/User"}
                    }
                }}}},
                "401": {"description": "Identifiants incorrects. Pour un compte créé automatiquement depuis Moodle (sans mot de passe CEI), la réponse contient `use_sso: true` et invite à utiliser « Se connecter avec UNCHK »."},
                "403": {"description": "Compte désactivé"},
                "409": {"description": "Session déjà active sur un autre appareil (étudiants) — renvoyer avec force: true pour la déconnecter", "content": {"application/json": {"schema": {
                    "type": "object",
                    "properties": {
                        "error": {"type": "string"},
                        "session_conflict": {"type": "boolean"},
                        "device_label": {"type": "string", "example": "Chrome sur Windows"},
                        "since": {"type": "string", "format": "date-time"}
                    }
                }}}}
            }
        }},
        "/api/auth/register": {"post": {
            "tags": ["Authentification"], "summary": "Créer un compte",
            "description": "**Désactivée par défaut depuis le 16/11/2026** (403) : le site ne l'utilise pas et elle inscrivait n'importe qui à toutes les UE d'une formation. Les comptes étudiants sont créés par l'administration (import, SSO, Moodle). Réouverture explicite : variable d'environnement `ALLOW_PUBLIC_REGISTRATION=1`. Quand elle est ouverte : crée toujours un compte **student** (pas de champ `role`) ; pour un professeur, surveillant, superviseur ou admin, un administrateur utilise `POST /api/admin/users`.",
            "security": [],
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["email","password","full_name"],
                "properties": {
                    "email":         {"type": "string"},
                    "password":      {"type": "string"},
                    "full_name":     {"type": "string"},
                    "formation_id":  {"type": "integer", "description": "Optionnel — rattache l'étudiant à sa Formation et l'inscrit automatiquement à toutes les UE de cette formation."}
                }
            }}}},
            "responses": {"201": {"description": "Compte créé (toujours role=student) — seulement si la route est rouverte"}, "400": {"description": "Champs manquants ou email déjà utilisé"}, "403": {"description": "Inscription publique désactivée (cas par défaut)"}}
        }},
        "/api/auth/me": {"get": {
            "tags": ["Authentification"], "summary": "Profil de l'utilisateur connecté",
            "responses": {
                "200": {"description": "Profil", "content": {"application/json": {"schema": {"$ref": "#/components/schemas/User"}}}},
                "401": {"$ref": "#/components/responses/Unauthorized"}
            }
        }},
        "/api/profile": {"put": {
            "tags": ["Authentification"], "summary": "Modifier son profil",
            "requestBody": {"content": {"application/json": {"schema": {
                "type": "object",
                "properties": {"full_name": {"type": "string"}, "email": {"type": "string"}}
            }}}},
            "responses": {"200": {"description": "Profil mis à jour"}}
        }},
        "/api/profile/password": {"put": {
            "tags": ["Authentification"], "summary": "Changer son mot de passe",
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["current_password","new_password"],
                "properties": {
                    "current_password":  {"type": "string"},
                    "new_password":      {"type": "string", "minLength": 6},
                    "confirm_password":  {"type": "string", "description": "Confirmation du nouveau mot de passe"}
                }
            }}}},
            "responses": {"200": {"description": "Mot de passe modifié"}, "400": {"description": "Mot de passe actuel incorrect ou confirmation non concordante"}}
        }},
        "/api/auth/refresh": {"post": {
            "tags": ["Authentification"], "summary": "Rafraîchir l'access token (cookie refresh requis)",
            "description": "Utilise le cookie httpOnly `cei_refresh` pour émettre un nouvel access token. L'ancien refresh token est révoqué (rotation). Envoyer la requête avec `credentials: 'include'` depuis le frontend. **Rejeu (04/11)** : si la réponse s'est perdue en route, rejouer l'ANCIEN jeton pendant 30 s (`REFRESH_REPLAY_GRACE_S`) renvoie le même nouveau cookie (200) au lieu d'un 401 ; au-delà, ou si le nouveau jeton a déjà servi, c'est refusé. **Deux onglets en même temps (04/11)** : le premier arrivé décide du nouveau jeton (clé Redis atomique), le second reçoit ce même jeton (200) au lieu d'un 401/409. **Limite (04/11)** : 10 000 par 24 h PAR JETON (`REFRESH_LIMIT_PER_TOKEN`) et 1 000 000/min par IP (`REFRESH_LIMIT_PER_IP`) : plus de limite par IP en pratique, une salle entière partage souvent une IP ; en cas de `429` avec `Retry-After`, le traiter comme passager (réessayer), pas comme une déconnexion. Chaque refus est journalisé avec sa raison (`jeton_deja_utilise`, `jeton_expire_ou_invalide`, `compte_introuvable_ou_inactif`).",
            "security": [],
            "responses": {
                "200": {"description": "Nouvel access token + nouveau cookie refresh", "content": {"application/json": {"schema": {
                    "type": "object",
                    "properties": {
                        "access_token": {"type": "string", "example": "v4.public.eyJzdWIiOi..."},
                        "expires_in":   {"type": "integer", "example": 900},
                        "user":         {"type": "object", "description": "Profil de l'utilisateur (même contenu que GET /api/auth/me) : l'interface s'affiche sans second aller-retour"}
                    }
                }}}},
                "401": {"description": "Cookie absent, token révoqué ou expiré (refus définitif : se reconnecter)"},
                "409": {"description": "Deux renouvellements simultanés avec le même jeton : réessayer, le cookie est à jour"},
                "429": {"description": "Limite atteinte : réessayer après `Retry-After` (passager)"}
            }
        }},
        "/api/auth/logout": {"post": {
            "tags": ["Authentification"], "summary": "Déconnexion — révoquer le refresh token",
            "description": "Révoque le refresh token courant (inscrit en base dans `token_blocklist`) et supprime le cookie `cei_refresh`.",
            "responses": {
                "200": {"description": "Déconnecté avec succès"},
                "401": {"description": "Token access manquant"}
            }
        }},
        "/api/auth/oidc/enabled": {"get": {
            "tags": ["SSO / Fédération d'identité"], "summary": "Le SSO UNCHK est-il configuré sur ce serveur ?",
            "description": "Public. La page de connexion n'affiche le bouton « Se connecter avec UNCHK » que si enabled=true (variables OIDC_ISSUER, OIDC_CLIENT_ID, OIDC_CLIENT_SECRET et OIDC_REDIRECT_URI présentes).",
            "security": [],
            "responses": {"200": {"description": "État", "content": {"application/json": {"schema": {
                "type": "object", "properties": {"enabled": {"type": "boolean"}}
            }}}}}
        }},
        "/api/auth/from-moodle": {"get": {
            "tags": ["SSO / Fédération d'identité"], "summary": "Bouton « CEI » du menu de Moodle", "security": [],
            "description": "Cible du bouton ajouté une fois dans le menu principal de Moodle (toutes les pages, tous les cours). Même fenêtre, tableau de bord du rôle, sans reconnexion : session CEI déjà ouverte dans ce navigateur (cookie cei_refresh valide et session active) → directement ; sinon connexion UNCHK silencieuse (Keycloak déjà ouvert par Moodle). Adresse de retour = page Moodle d'origine (paramètre back ou Referer, https sur *.unchk.sn ou plateforme déclarée), sinon accueil de la plateforme : la flèche Retour, « Retour à Moodle » et la déconnexion y ramènent. La personne est alignée sur Moodle en arrière-plan (rôle, UE, EC, nom, formation).",
            "parameters": [{"name": "back", "in": "query", "schema": {"type": "string"}, "description": "Page Moodle où revenir (facultatif)"}],
            "responses": {"200": {"description": "Page relais vers /lti/enter"}, "302": {"description": "Vers la connexion UNCHK"}}
        }},
        "/api/auth/oidc/login": {"get": {
            "tags": ["SSO / Fédération d'identité"], "summary": "Démarre le login SSO via le Keycloak UNCHK",
            "description": "Redirige (302) vers le realm Keycloak UNCHK (senid.unchk.sn), même serveur que Moodle. Route destinée à être ouverte par navigation directe (lien/bouton), pas par fetch/XHR.",
            "security": [],
            "responses": {"302": {"description": "Redirection vers Keycloak"}}
        }},
        "/api/auth/oidc/callback": {"get": {
            "tags": ["SSO / Fédération d'identité"], "summary": "Retour Keycloak — ouvre une session CEI",
            "description": (
                "Échange le code contre des tokens, valide le id_token (signature JWKS + nonce), puis cherche le compte CEI par email. "
                "**Compte inconnu de CEI mais connu de Moodle (phase 1, 25/09)** : compte créé automatiquement — enseignant dans au moins "
                "un cours Moodle → professeur affecté aux EC de ses cours ; sinon étudiant inscrit aux UE de ses cours. Jamais de rôle "
                "admin/surveillant/superviseur automatique ; pas de mot de passe CEI (connexion avec le mot de passe UNCHK/Moodle via ce SSO). Formation d'un nouvel étudiant : champ « Département » de son profil Moodle (AES → …-AES). Compte ÉTUDIANT existant qui enseigne dans Moodle → devient professeur (jamais l'inverse). "
                "Redirige vers /dashboard (succès), /login?sso_conflict=1&retry_token=...&device_label=... (session étudiante déjà active "
                "ailleurs) ou /login?sso_error=... avec : `not_in_moodle` (inconnu de CEI et de tout Moodle), `no_moodle_course` (aucun cours "
                "Moodle, rôle indéterminable), `moodle_suspended`, `moodle_unavailable`, `unknown_account` (compte désactivé, ou "
                "synchronisation Moodle désactivée), plus les erreurs techniques du flux OIDC."
            ),
            "security": [],
            "parameters": [
                {"name": "code", "in": "query", "schema": {"type": "string"}},
                {"name": "state", "in": "query", "schema": {"type": "string"}},
                {"name": "error", "in": "query", "schema": {"type": "string"}}
            ],
            "responses": {"302": {"description": "Redirection vers le frontend (succès ou erreur)"}}
        }},
        "/api/auth/oidc/force-login": {"post": {
            "tags": ["SSO / Fédération d'identité"], "summary": "Confirme l'ouverture de session malgré un conflit (étudiant déjà connecté ailleurs)",
            "security": [],
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["retry_token"],
                "properties": {"retry_token": {"type": "string", "description": "Fourni dans le paramètre sso_conflict de la redirection du callback"}}
            }}}},
            "responses": {
                "200": {"description": "Session ouverte", "content": {"application/json": {"schema": {
                    "type": "object", "properties": {"success": {"type": "boolean"}}
                }}}},
                "400": {"description": "retry_token invalide ou expiré"}
            }
        }},
        "/api/auth/oidc/exchange": {"post": {
            "tags": ["SSO / Fédération d'identité"],
            "summary": "Échange un jeton Keycloak (ENT) contre un jeton CEI — appel serveur-à-serveur",
            "description": (
                "Pour un backend ENT qui a déjà authentifié un utilisateur via le Keycloak UNCHK "
                "(donc possède un `access_token` Keycloak valide pour lui) et veut ensuite appeler "
                "l'API externe CEI (`/api/external/<rôle>/*`) pour le compte de cet utilisateur, "
                "sans jamais lui redemander ses identifiants CEI. CEI valide l'access_token auprès "
                "de Keycloak (endpoint `userinfo` standard OIDC), retrouve le compte CEI par email "
                "— ou le crée automatiquement si la personne est connue de Moodle (mêmes règles que "
                "`/api/auth/oidc/callback`) — et retourne un jeton PASETO `Bearer` de courte "
                "durée (1h) pour cet utilisateur — à utiliser ensuite avec `Authorization: Bearer "
                "<token>` + `X-CEI-API-Key` sur les routes `/api/external/*`."
            ),
            "security": [{"ApiKeyAuth": []}],
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["keycloak_access_token"],
                "properties": {"keycloak_access_token": {"type": "string", "description": "access_token Keycloak (pas le id_token) de l'utilisateur, déjà obtenu côté ENT"}}
            }}}},
            "responses": {
                "200": {"description": "Jeton CEI émis", "content": {"application/json": {"schema": {
                    "type": "object",
                    "properties": {
                        "success": {"type": "boolean"},
                        "access_token": {"type": "string"},
                        "expires_in": {"type": "integer", "example": 3600},
                        "user": {"type": "object", "properties": {
                            "id": {"type": "integer"}, "email": {"type": "string"},
                            "full_name": {"type": "string"}, "role": {"type": "string"}
                        }}
                    }
                }}}},
                "400": {"description": "Champ manquant ou email absent du jeton Keycloak"},
                "401": {"description": "Clé API manquante/invalide, ou jeton Keycloak invalide/expiré"},
                "403": {"description": "Cette clé API n'est pas autorisée pour le module correspondant au rôle CEI de cet utilisateur"},
                "404": {"description": "Aucun compte CEI actif et création impossible — `reason` : not_in_moodle, no_moodle_course, moodle_suspended, moodle_unavailable ou unknown_account"}
            }
        }},
        # ── Étudiant ─────────────────────────────────────────────────────────
        "/api/external/student/exams": {"get": {
            "tags": ["API Externe"], "summary": "[Étudiant] Examens à venir / récents",
            "security": [{"BearerAuth": [], "ApiKeyAuth": []}],
            "responses": {"200": {"description": "Liste des examens"}, "401": {"description": "Token ou clé API manquant/invalide"}, "403": {"description": "Rôle non autorisé pour cette route ou pour cette clé"}}
        }},
        "/api/external/student/exams/{exam_id}": {"get": {
            "tags": ["API Externe"], "summary": "[Étudiant] Détail d'un examen (hors passage actif)",
            "security": [{"BearerAuth": [], "ApiKeyAuth": []}],
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Détail de l'examen"}, "401": {"description": "Token ou clé API manquant/invalide"}, "403": {"description": "Examen en cours (non consultable via cette API) ou rôle/clé non autorisé"}, "404": {"description": "Examen non trouvé"}}
        }},
        "/api/external/student/results": {"get": {
            "tags": ["API Externe"], "summary": "[Étudiant] Résultats en ligne publiés",
            "security": [{"BearerAuth": [], "ApiKeyAuth": []}],
            "responses": {"200": {"description": "Résultats corrigés"}, "401": {"description": "Token ou clé API manquant/invalide"}, "403": {"description": "Rôle non autorisé pour cette route ou pour cette clé"}}
        }},
        "/api/external/student/papers": {"get": {
            "tags": ["API Externe"], "summary": "[Étudiant] Copies corrigées (hors examens en ligne)",
            "security": [{"BearerAuth": [], "ApiKeyAuth": []}],
            "responses": {"200": {"description": "Copies corrigées"}, "401": {"description": "Token ou clé API manquant/invalide"}, "403": {"description": "Rôle non autorisé pour cette route ou pour cette clé"}}
        }},
        "/api/external/student/transcripts": {"get": {
            "tags": ["API Externe"], "summary": "[Étudiant] Relevés de notes publiés",
            "security": [{"BearerAuth": [], "ApiKeyAuth": []}],
            "responses": {"200": {"description": "Relevés publiés"}, "401": {"description": "Token ou clé API manquant/invalide"}, "403": {"description": "Rôle non autorisé pour cette route ou pour cette clé"}}
        }},
        "/api/external/student/reclamations": {
            "get": {
                "tags": ["API Externe"], "summary": "[Étudiant] Mes réclamations",
                "security": [{"BearerAuth": [], "ApiKeyAuth": []}],
                "responses": {"200": {"description": "Réclamations de l'étudiant"}, "401": {"description": "Token ou clé API manquant/invalide"}, "403": {"description": "Rôle non autorisé pour cette route ou pour cette clé"}}
            },
            "post": {
                "tags": ["API Externe"], "summary": "[Étudiant] Déposer une réclamation",
                "security": [{"BearerAuth": [], "ApiKeyAuth": []}],
                "requestBody": {"required": True, "content": {"application/json": {"schema": {
                    "type": "object", "required": ["reason"],
                    "properties": {
                        "reason":     {"type": "string", "description": "Motif de la réclamation"},
                        "paper_id":   {"type": "integer", "description": "Copie concernée (au choix avec attempt_id)"},
                        "attempt_id": {"type": "integer", "description": "Tentative d'examen en ligne concernée (au choix avec paper_id)"}
                    }
                }}}},
                "responses": {"201": {"description": "Réclamation créée"}, "400": {"description": "Données manquantes, délai expiré (7 jours) ou réclamation déjà en cours"}, "401": {"description": "Token ou clé API manquant/invalide"}, "403": {"description": "Copie/tentative n'appartenant pas à l'étudiant, ou rôle/clé non autorisé"}, "404": {"description": "Copie ou tentative non trouvée"}}
            }
        },
        # ── Professeur ───────────────────────────────────────────────────────
        "/api/external/professor/exams": {
            "get": {
                "tags": ["API Externe"], "summary": "[Professeur] Mes examens créés",
                "security": [{"BearerAuth": [], "ApiKeyAuth": []}],
                "responses": {"200": {"description": "Liste des examens"}, "401": {"description": "Token ou clé API manquant/invalide"}, "403": {"description": "Rôle non autorisé pour cette route ou pour cette clé"}}
            },
            "post": {
                "tags": ["API Externe"], "summary": "[Professeur] Créer un examen (métadonnées uniquement — pas d'activation)",
                "security": [{"BearerAuth": [], "ApiKeyAuth": []}],
                "requestBody": {"required": True, "content": {"application/json": {"schema": {
                    "type": "object", "required": ["subject_id", "title", "start_time", "end_time"],
                    "properties": {
                        "subject_id": {"type": "integer", "description": "Doit appartenir au professeur connecté"},
                        "title":      {"type": "string"},
                        "start_time": {"type": "string", "format": "date-time"},
                        "end_time":   {"type": "string", "format": "date-time"},
                        "instructions": {"type": "string"}
                    }
                }}}},
                "responses": {"201": {"description": "Examen créé (statut planifié)"}, "400": {"description": "Champ manquant ou date invalide"}, "401": {"description": "Token ou clé API manquant/invalide"}, "403": {"description": "Sujet n'appartenant pas au professeur, ou rôle/clé non autorisé"}, "404": {"description": "Sujet non trouvé"}}
            }
        },
        "/api/external/professor/exams/{exam_id}": {
            "get": {
                "tags": ["API Externe"], "summary": "[Professeur] Détail d'un de mes examens",
                "security": [{"BearerAuth": [], "ApiKeyAuth": []}],
                "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
                "responses": {"200": {"description": "Détail de l'examen"}, "401": {"description": "Token ou clé API manquant/invalide"}, "403": {"description": "Rôle/clé non autorisé ou examen n'appartenant pas au professeur"}, "404": {"description": "Examen non trouvé"}}
            },
            "put": {
                "tags": ["API Externe"], "summary": "[Professeur] Modifier les métadonnées d'un examen (brouillon/planifié uniquement)",
                "security": [{"BearerAuth": [], "ApiKeyAuth": []}],
                "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
                "requestBody": {"content": {"application/json": {"schema": {
                    "type": "object",
                    "properties": {
                        "title":            {"type": "string"},
                        "start_time":       {"type": "string", "format": "date-time"},
                        "end_time":         {"type": "string", "format": "date-time"},
                        "duration_minutes": {"type": "integer"}
                    }
                }}}},
                "responses": {"200": {"description": "Examen modifié"}, "400": {"description": "Examen déjà activé/clôturé — non modifiable, ou date invalide"}, "401": {"description": "Token ou clé API manquant/invalide"}, "403": {"description": "Rôle/clé non autorisé ou examen n'appartenant pas au professeur"}, "404": {"description": "Examen non trouvé"}}
            }
        },
        "/api/external/professor/exams/{exam_id}/attempts": {"get": {
            "tags": ["API Externe"], "summary": "[Professeur] Tentatives des candidats sur un examen (paginé)",
            "security": [{"BearerAuth": [], "ApiKeyAuth": []}],
            "parameters": [
                {"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}},
                {"name": "page", "in": "query", "schema": {"type": "integer", "default": 1}},
                {"name": "limit", "in": "query", "schema": {"type": "integer", "default": 50, "maximum": 200}}
            ],
            "responses": {"200": {"description": "Tentatives"}, "401": {"description": "Token ou clé API manquant/invalide"}, "403": {"description": "Rôle/clé non autorisé ou examen n'appartenant pas au professeur"}, "404": {"description": "Examen non trouvé"}}
        }},
        "/api/external/professor/exams/{exam_id}/stats": {"get": {
            "tags": ["API Externe"], "summary": "[Professeur] Statistiques d'un examen (moyenne, taux de réussite, etc.)",
            "security": [{"BearerAuth": [], "ApiKeyAuth": []}],
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Statistiques"}, "401": {"description": "Token ou clé API manquant/invalide"}, "403": {"description": "Rôle/clé non autorisé ou examen n'appartenant pas au professeur"}, "404": {"description": "Examen non trouvé"}}
        }},
        "/api/external/professor/exams/{exam_id}/publish-results": {"put": {
            "tags": ["API Externe"], "summary": "[Professeur] Publier/dépublier les résultats déjà corrigés d'un examen",
            "security": [{"BearerAuth": [], "ApiKeyAuth": []}],
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "requestBody": {"content": {"application/json": {"schema": {
                "type": "object", "properties": {"published": {"type": "boolean", "default": True}}
            }}}},
            "responses": {"200": {"description": "Statut de publication mis à jour"}, "401": {"description": "Token ou clé API manquant/invalide"}, "403": {"description": "Rôle/clé non autorisé ou examen n'appartenant pas au professeur"}, "404": {"description": "Examen non trouvé"}}
        }},
        "/api/external/professor/corrections": {"get": {
            "tags": ["API Externe"], "summary": "[Professeur] Copies en attente de correction",
            "security": [{"BearerAuth": [], "ApiKeyAuth": []}],
            "responses": {"200": {"description": "Copies en attente"}, "401": {"description": "Token ou clé API manquant/invalide"}, "403": {"description": "Rôle non autorisé pour cette route ou pour cette clé"}}
        }},
        "/api/external/professor/subjects": {"get": {
            "tags": ["API Externe"], "summary": "[Professeur] Mes sujets",
            "security": [{"BearerAuth": [], "ApiKeyAuth": []}],
            "responses": {"200": {"description": "Sujets"}, "401": {"description": "Token ou clé API manquant/invalide"}, "403": {"description": "Rôle non autorisé pour cette route ou pour cette clé"}}
        }},
        "/api/external/professor/subjects/{subject_id}": {"get": {
            "tags": ["API Externe"], "summary": "[Professeur] Détail d'un de mes sujets (contenu + barème)",
            "security": [{"BearerAuth": [], "ApiKeyAuth": []}],
            "parameters": [{"name": "subject_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Détail du sujet"}, "401": {"description": "Token ou clé API manquant/invalide"}, "403": {"description": "Rôle/clé non autorisé ou sujet n'appartenant pas au professeur"}, "404": {"description": "Sujet non trouvé"}}
        }},
        "/api/external/professor/questions": {"get": {
            "tags": ["API Externe"], "summary": "[Professeur] Ma banque de questions (lecture seule)",
            "security": [{"BearerAuth": [], "ApiKeyAuth": []}],
            "responses": {"200": {"description": "Questions"}, "401": {"description": "Token ou clé API manquant/invalide"}, "403": {"description": "Rôle non autorisé pour cette route ou pour cette clé"}}
        }},
        "/api/external/professor/transcripts": {"get": {
            "tags": ["API Externe"], "summary": "[Professeur] Relevés de notes que j'ai générés",
            "security": [{"BearerAuth": [], "ApiKeyAuth": []}],
            "responses": {"200": {"description": "Relevés"}, "401": {"description": "Token ou clé API manquant/invalide"}, "403": {"description": "Rôle non autorisé pour cette route ou pour cette clé"}}
        }},
        "/api/external/professor/transcripts/{tid}/publish": {"put": {
            "tags": ["API Externe"], "summary": "[Professeur] Publier/dépublier un relevé que j'ai généré",
            "security": [{"BearerAuth": [], "ApiKeyAuth": []}],
            "parameters": [{"name": "tid", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "requestBody": {"content": {"application/json": {"schema": {
                "type": "object", "properties": {"is_published": {"type": "boolean"}}
            }}}},
            "responses": {"200": {"description": "Statut de publication mis à jour"}, "401": {"description": "Token ou clé API manquant/invalide"}, "403": {"description": "Rôle/clé non autorisé ou relevé non généré par ce professeur"}, "404": {"description": "Relevé non trouvé"}}
        }},
        "/api/external/professor/reclamations": {"get": {
            "tags": ["API Externe"], "summary": "[Professeur] Réclamations sur mes examens/copies",
            "security": [{"BearerAuth": [], "ApiKeyAuth": []}],
            "responses": {"200": {"description": "Réclamations"}, "401": {"description": "Token ou clé API manquant/invalide"}, "403": {"description": "Rôle non autorisé pour cette route ou pour cette clé"}}
        }},
        "/api/external/professor/reclamations/{rid}/respond": {"put": {
            "tags": ["API Externe"], "summary": "[Professeur] Répondre à une réclamation",
            "security": [{"BearerAuth": [], "ApiKeyAuth": []}],
            "parameters": [{"name": "rid", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["status"],
                "properties": {
                    "status":   {"type": "string", "enum": ["approved", "rejected", "in_review"]},
                    "response": {"type": "string"}
                }
            }}}},
            "responses": {"200": {"description": "Réclamation mise à jour"}, "400": {"description": "Statut invalide"}, "401": {"description": "Token ou clé API manquant/invalide"}, "403": {"description": "Rôle/clé non autorisé ou réclamation ne concernant pas ce professeur"}, "404": {"description": "Réclamation non trouvée"}}
        }},
        "/api/external/professor/students": {"get": {
            "tags": ["API Externe"], "summary": "[Professeur] Étudiants inscrits à mes EC/UE",
            "security": [{"BearerAuth": [], "ApiKeyAuth": []}],
            "responses": {"200": {"description": "Étudiants"}, "401": {"description": "Token ou clé API manquant/invalide"}, "403": {"description": "Rôle non autorisé pour cette route ou pour cette clé"}}
        }},
        "/api/external/professor/ecs": {"get": {
            "tags": ["API Externe"], "summary": "[Professeur] Mes EC/UE assignées",
            "security": [{"BearerAuth": [], "ApiKeyAuth": []}],
            "responses": {"200": {"description": "EC assignées"}, "401": {"description": "Token ou clé API manquant/invalide"}, "403": {"description": "Rôle non autorisé pour cette route ou pour cette clé"}}
        }},
        "/api/external/professor/analytics": {"get": {
            "tags": ["API Externe"], "summary": "[Professeur] Analytique de base (sujets créés, copies corrigées)",
            "security": [{"BearerAuth": [], "ApiKeyAuth": []}],
            "responses": {"200": {"description": "Analytique"}, "401": {"description": "Token ou clé API manquant/invalide"}, "403": {"description": "Rôle non autorisé pour cette route ou pour cette clé"}}
        }},
        # ── Surveillant ──────────────────────────────────────────────────────
        "/api/external/surveillant/assignments": {"get": {
            "tags": ["API Externe"], "summary": "[Surveillant] Mes affectations de surveillance à venir",
            "security": [{"BearerAuth": [], "ApiKeyAuth": []}],
            "responses": {"200": {"description": "Affectations"}, "401": {"description": "Token ou clé API manquant/invalide"}, "403": {"description": "Rôle non autorisé pour cette route ou pour cette clé"}}
        }},
        "/api/external/surveillant/exams/{exam_id}/status": {"get": {
            "tags": ["API Externe"], "summary": "[Surveillant] Statut de surveillance d'un examen affecté (sans flux vidéo)",
            "security": [{"BearerAuth": [], "ApiKeyAuth": []}],
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Statut"}, "401": {"description": "Token ou clé API manquant/invalide"}, "403": {"description": "Rôle/clé non autorisé ou surveillant non affecté à cet examen"}, "404": {"description": "Examen non trouvé"}}
        }},
        "/api/external/surveillant/exams/{exam_id}/incidents": {"get": {
            "tags": ["API Externe"], "summary": "[Surveillant] Incidents sur les candidats qui me sont affectés",
            "security": [{"BearerAuth": [], "ApiKeyAuth": []}],
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Incidents (limité aux 200 plus récents)"}, "401": {"description": "Token ou clé API manquant/invalide"}, "403": {"description": "Rôle non autorisé pour cette route ou pour cette clé"}, "404": {"description": "Examen non trouvé"}}
        }},
        # ── Superviseur ──────────────────────────────────────────────────────
        "/api/external/superviseur/groups": {"get": {
            "tags": ["API Externe"], "summary": "[Superviseur] Mes groupes de surveillants supervisés",
            "security": [{"BearerAuth": [], "ApiKeyAuth": []}],
            "responses": {"200": {"description": "Groupes supervisés"}, "401": {"description": "Token ou clé API manquant/invalide"}, "403": {"description": "Rôle non autorisé pour cette route ou pour cette clé"}}
        }},
        "/api/external/superviseur/dashboard": {"get": {
            "tags": ["API Externe"], "summary": "[Superviseur] Vue d'ensemble de l'activité de mes groupes",
            "security": [{"BearerAuth": [], "ApiKeyAuth": []}],
            "responses": {"200": {"description": "Vue d'ensemble"}, "401": {"description": "Token ou clé API manquant/invalide"}, "403": {"description": "Rôle non autorisé pour cette route ou pour cette clé"}}
        }},
        "/api/external/superviseur/call-requests": {"get": {
            "tags": ["API Externe"], "summary": "[Superviseur] Demandes d'appel étudiant sans surveillant assigné",
            "security": [{"BearerAuth": [], "ApiKeyAuth": []}],
            "responses": {"200": {"description": "Demandes d'appel"}, "401": {"description": "Token ou clé API manquant/invalide"}, "403": {"description": "Rôle non autorisé pour cette route ou pour cette clé"}}
        }},
        "/api/auth/public-key": {"get": {
            "tags": ["Authentification"], "summary": "Clé publique Ed25519 du serveur",
            "description": "Expose la clé publique PASETO v4 (Ed25519) encodée en base64. Utilisable par le frontend pour vérifier localement les tokens.",
            "security": [],
            "responses": {
                "200": {"description": "Clé publique", "content": {"application/json": {"schema": {
                    "type": "object",
                    "properties": {
                        "version":           {"type": "string", "example": "v4.public"},
                        "algorithm":         {"type": "string", "example": "Ed25519"},
                        "public_key":        {"type": "string", "description": "PEM encodé en base64"},
                        "token_ttl_minutes": {"type": "integer", "example": 15}
                    }
                }}}}
            }
        }},

        # ══════════════════════════════════════════════════════════════════════
        # ADMINISTRATION
        # ══════════════════════════════════════════════════════════════════════

        "/api/admin/dashboard": {"get": {
            "tags": ["Administration"], "summary": "Statistiques globales (admin)",
            "responses": {
                "200": {"description": "Statistiques", "content": {"application/json": {"schema": {
                    "type": "object",
                    "properties": {
                        "total_users":           {"type": "integer"},
                        "total_autres":          {"type": "integer", "description": "Administrateurs, responsables d'examen et superviseurs (total_users = étudiants + professeurs + surveillants + total_autres)"},
                        "total_students":        {"type": "integer"},
                        "total_professors":      {"type": "integer"},
                        "total_surveillants":    {"type": "integer"},
                        "total_subjects":        {"type": "integer"},
                        "total_papers":          {"type": "integer"},
                        "total_corrected_papers":{"type": "integer"},
                        "active_exams":          {"type": "integer"},
                        "pending_reclamations":  {"type": "integer"}
                    }
                }}}},
                "403": {"$ref": "#/components/responses/Forbidden"}
            }
        }},
        "/api/admin/users": {
            "get": {
                "tags": ["Administration"], "summary": "Liste de tous les utilisateurs (admin), paginée et triée A-Z",
                "description": "Administrateur et responsable d'examen (tous rôles, étudiants compris). Triée par ordre alphabétique (insensible à la casse) sur full_name — pas par date de création. pole_id filtre les étudiants d'un pôle donné via la Formation (utiliser la valeur spéciale 'none' pour les étudiants sans formation/pôle assigné).",
                "parameters": [
                    {"name": "role",     "in": "query", "schema": {"type": "string", "enum": ["admin","responsable_examen","professor","surveillant","superviseur","student"]}},
                    {"name": "pole_id",  "in": "query", "schema": {"type": "string"}, "description": "ID numérique d'un pôle, ou 'none' pour les étudiants sans pôle assigné."},
                    {"name": "no_email", "in": "query", "schema": {"type": "boolean"}, "description": "Ne garder que les comptes créés sans email institutionnel (@no-email.cei.local)."},
                    {"name": "page",     "in": "query", "schema": {"type": "integer", "default": 1}},
                    {"name": "limit",    "in": "query", "schema": {"type": "integer", "default": 50, "maximum": 200}},
                    {"name": "search",   "in": "query", "schema": {"type": "string"}}
                ],
                "responses": {"200": {"description": "Page d'utilisateurs", "content": {"application/json": {"schema": {
                    "type": "object", "properties": {
                        "users":       {"type": "array", "items": {"$ref": "#/components/schemas/User"}},
                        "total":       {"type": "integer"},
                        "page":        {"type": "integer"},
                        "limit":       {"type": "integer"},
                        "total_pages": {"type": "integer"}
                    }
                }}}}}
            },
            "post": {
                "tags": ["Administration"], "summary": "Créer un utilisateur (admin)",
                "description": "Envoie automatiquement un email 'compte créé' avec les identifiants en tâche de fond. Pour un étudiant, formation_id rattache l'étudiant à sa Formation (hiérarchie Pôle → Niveau → Formation) et l'inscrit automatiquement à toutes les UE de cette formation.",
                "requestBody": {"required": True, "content": {"application/json": {"schema": {
                    "type": "object", "required": ["email","full_name","role","password"],
                    "properties": {
                        "email":        {"type": "string"},
                        "full_name":    {"type": "string"},
                        "role":         {"type": "string", "enum": ["professor","surveillant","superviseur","student","admin","responsable_examen"]},
                        "password":     {"type": "string"},
                        "niveau":       {"type": "string", "enum": ["L1","L2","L3","M1","M2"], "description": "Étudiant seulement. Fallback texte libre — ignoré/écrasé si formation_id est fourni (le niveau est alors dérivé de la formation)."},
                        "formation_id": {"type": "integer", "description": "Étudiant seulement. Rattache à une Formation et inscrit automatiquement à toutes ses UE."}
                    }
                }}}},
                "responses": {"201": {"description": "Utilisateur créé", "content": {"application/json": {"schema": {
                    "type": "object", "properties": {"success": {"type": "boolean"}, "message": {"type": "string"}, "user": {"$ref": "#/components/schemas/User"}}
                }}}}, "400": {"description": "Email déjà utilisé ou rôle invalide"}}
            }
        },
        "/api/admin/api-clients": {
            "get": {
                "tags": ["Administration"], "summary": "Liste des clés API d'intégration externe (admin)",
                "responses": {"200": {"description": "Clés API", "content": {"application/json": {"schema": {
                    "type": "array", "items": {"$ref": "#/components/schemas/ApiClient"}
                }}}}}
            },
            "post": {
                "tags": ["Administration"], "summary": "Créer une clé API d'intégration externe (admin)",
                "description": "La clé brute n'est retournée qu'une seule fois, dans cette réponse — jamais récupérable ensuite.",
                "requestBody": {"required": True, "content": {"application/json": {"schema": {
                    "type": "object", "required": ["name", "allowed_roles"],
                    "properties": {
                        "name": {"type": "string", "example": "ENT UNCHK"},
                        "allowed_roles": {"type": "array", "items": {"type": "string", "enum": ["professor", "student", "surveillant", "superviseur"]}}
                    }
                }}}},
                "responses": {"201": {"description": "Clé créée", "content": {"application/json": {"schema": {
                    "type": "object", "properties": {
                        "success": {"type": "boolean"}, "api_client": {"$ref": "#/components/schemas/ApiClient"},
                        "api_key": {"type": "string", "description": "Clé brute — affichée une seule fois"}
                    }
                }}}}, "400": {"description": "Nom manquant ou rôles invalides"}}
            }
        },
        "/api/admin/api-clients/{client_id}": {
            "put": {
                "tags": ["Administration"], "summary": "Modifier / révoquer une clé API (admin)",
                "parameters": [{"name": "client_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
                "requestBody": {"content": {"application/json": {"schema": {
                    "type": "object", "properties": {
                        "name": {"type": "string"},
                        "allowed_roles": {"type": "array", "items": {"type": "string"}},
                        "is_active": {"type": "boolean", "description": "false = révoque la clé"}
                    }
                }}}},
                "responses": {"200": {"description": "Mise à jour effectuée"}, "404": {"description": "Clé introuvable"}}
            }
        },
        "/api/admin/users/role-counts": {
            "get": {
                "tags": ["Administration"], "summary": "Compteurs globaux par rôle + répartition étudiants par pôle (admin)",
                "description": "Indépendant de la pagination de GET /api/admin/users — sert le bandeau de stats (nombre total d'admins/professeurs/superviseurs/surveillants/étudiants) et la liste des colonnes Pôle à afficher, sans jamais charger les lignes elles-mêmes. Résultat mis en cache 30s.",
                "responses": {"200": {"description": "Compteurs", "content": {"application/json": {"schema": {
                    "type": "object", "properties": {
                        "roles": {"type": "object", "description": "Ex. {\"admin\": 2, \"professor\": 23, \"superviseur\": 1, \"surveillant\": 15, \"student\": 6489}"},
                        "student_poles": {"type": "array", "items": {"type": "object", "properties": {
                            "pole_id":   {"type": "integer", "nullable": True, "description": "null pour l'entrée synthétique 'Sans pôle assigné'"},
                            "pole_code": {"type": "string"},
                            "pole_name": {"type": "string"},
                            "count":     {"type": "integer"}
                        }}}
                    }
                }}}}}
            }
        },
        "/api/admin/users/{target_id}": {
            "put": {
                "tags": ["Administration"], "summary": "Modifier un utilisateur (admin, responsable d'examen sauf comptes administrateurs)", "description": "**Droits (depuis le 06/12/2026)** : administrateur ET responsable d'examen. Le responsable d'examen gère tous les comptes SAUF les comptes administrateurs : il ne peut ni créer un compte administrateur, ni donner le rôle `admin` (création, import, changement de rôle), ni modifier (nom, e-mail, mot de passe, rôle, activation) ou supprimer un compte administrateur — 403 « Seul l'administrateur peut enrôler, modifier ou supprimer un compte administrateur ».",
                "parameters": [{"name": "target_id", "in": "path", "required": True, "schema": {"type": "integer"}, "description": "ID de l'utilisateur à modifier"}],
                "requestBody": {"content": {"application/json": {"schema": {
                    "type": "object",
                    "properties": {
                        "full_name":    {"type": "string"},
                        "email":        {"type": "string"},
                        "role":         {"type": "string", "enum": ["admin","professor","surveillant","superviseur","student"]},
                        "password":     {"type": "string"},
                        "is_active":    {"type": "boolean"},
                        "niveau":       {"type": "string", "enum": ["L1","L2","L3","M1","M2"]},
                        "formation_id": {"type": "integer", "description": "Change/ajoute la formation — réinscrit automatiquement aux UE manquantes (n'enlève jamais une inscription existante). Envoyer null pour détacher la formation."}
                    }
                }}}},
                "responses": {"200": {"description": "Mis à jour"}, "404": {"$ref": "#/components/responses/NotFound"}}
            },
            "delete": {
                "tags": ["Administration"], "summary": "Supprimer un utilisateur (admin)",
                "description": "Impossible de supprimer son propre compte.",
                "parameters": [{"name": "target_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
                "responses": {"200": {"description": "Supprimé"}, "400": {"description": "Impossible de se supprimer soi-même"}, "404": {"$ref": "#/components/responses/NotFound"}}
            }
        },
        "/api/admin/users/student-no-email": {"post": {
            "tags": ["Administration"],
            "summary": "Créer un étudiant sans adresse email (admin, responsable d'examen)",
            "description": "Crée un compte étudiant avec une adresse @no-email.cei.local générée automatiquement. Utile pour les étudiants sans email personnel.",
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["full_name"],
                "properties": {
                    "full_name":    {"type": "string", "example": "Amadou Ba"},
                    "niveau":       {"type": "string", "enum": ["L1","L2","L3","M1","M2"], "description": "Fallback texte libre — ignoré si formation_id est fourni"},
                    "formation_id": {"type": "integer", "description": "Rattache à une Formation et inscrit automatiquement à toutes ses UE"}
                }
            }}}},
            "responses": {
                "201": {"description": "Étudiant créé", "content": {"application/json": {"schema": {
                    "type": "object",
                    "properties": {
                        "success":       {"type": "boolean"},
                        "user":          {"$ref": "#/components/schemas/User"},
                        "temp_password": {"type": "string", "description": "Mot de passe temporaire à communiquer à l'étudiant"}
                    }
                }}}},
                "400": {"description": "Nom déjà existant"}
            }
        }},
        "/api/admin/corrected_papers": {"get": {
            "tags": ["Administration"], "summary": "50 dernières copies corrigées (admin)",
            "responses": {
                "200": {"description": "Copies récentes", "content": {"application/json": {"schema": {
                    "type": "object",
                    "properties": {"papers": {"type": "array", "items": {"$ref": "#/components/schemas/StudentPaper"}}}
                }}}}
            }
        }},
        "/api/admin/exams_history": {"get": {
            "tags": ["Administration"], "summary": "Historique des examens terminés (admin)",
            "description": "Liste tous les examens clôturés avec statistiques : nombre de tentatives, moyenne, incidents, exclusions.",
            "responses": {
                "200": {"description": "Historique", "content": {"application/json": {"schema": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "id": {"type": "integer"}, "title": {"type": "string"},
                            "total_attempts":   {"type": "integer"},
                            "submitted_count":  {"type": "integer"},
                            "banned_count":     {"type": "integer"},
                            "corrected_count":  {"type": "integer"},
                            "average_score":    {"type": "number"},
                            "incidents_count":  {"type": "integer"},
                            "start_time":       {"type": "string", "format": "date-time"},
                            "end_time":         {"type": "string", "format": "date-time"}
                        }
                    }
                }}}}
            }
        }},
        "/api/users/proctors": {"get": {
            "tags": ["Administration"], "summary": "Liste des surveillants disponibles",
            "description": "Retourne les utilisateurs avec le rôle `surveillant` actifs. Utilisé pour affecter des surveillants à un examen.",
            "responses": {
                "200": {"description": "Surveillants", "content": {"application/json": {"schema": {
                    "type": "array", "items": {"$ref": "#/components/schemas/User"}
                }}}}
            }
        }},
        "/api/students/list": {"get": {
            "tags": ["Administration"], "summary": "Liste des étudiants (prof/admin) — pagination optionnelle",
            "description": "Sans le paramètre `page` : comportement historique inchangé, renvoie un tableau brut avec TOUS les étudiants (utilisé par la page Professeur > Relevés). Avec `page` : réponse paginée triée A-Z, filtrable par formation_id/pole_id ('none' pour les étudiants sans formation/pôle) et search.",
            "parameters": [
                {"name": "page",         "in": "query", "schema": {"type": "integer"}, "description": "Active la pagination si présent."},
                {"name": "limit",        "in": "query", "schema": {"type": "integer", "default": 50, "maximum": 200}},
                {"name": "search",       "in": "query", "schema": {"type": "string"}},
                {"name": "formation_id", "in": "query", "schema": {"type": "string"}, "description": "ID numérique, ou 'none' pour les étudiants sans formation."},
                {"name": "pole_id",      "in": "query", "schema": {"type": "string"}, "description": "ID numérique, ou 'none' pour les étudiants sans pôle."}
            ],
            "responses": {
                "200": {"description": "Étudiants (tableau brut sans `page`, objet paginé avec `page`)", "content": {"application/json": {"schema": {
                    "oneOf": [
                        {"type": "array", "items": {"type": "object", "properties": {
                            "id": {"type": "integer"}, "full_name": {"type": "string"}, "email": {"type": "string"}
                        }}},
                        {"type": "object", "properties": {
                            "students": {"type": "array", "items": {"type": "object"}},
                            "total": {"type": "integer"}, "page": {"type": "integer"},
                            "limit": {"type": "integer"}, "total_pages": {"type": "integer"}
                        }}
                    ]
                }}}}
            }
        }},
        "/api/students/ids": {"get": {
            "tags": ["Administration"], "summary": "IDs des étudiants correspondant à un filtre (prof/admin)",
            "description": "Sert uniquement 'Tout sélectionner' / 'Tout cocher' sur la page Inscriptions UE — une seule colonne, sans JOIN, pour rester rapide même à 6500+ lignes et permettre de sélectionner TOUTES les correspondances (pas seulement la page affichée).",
            "parameters": [
                {"name": "search",       "in": "query", "schema": {"type": "string"}},
                {"name": "formation_id", "in": "query", "schema": {"type": "string"}},
                {"name": "pole_id",      "in": "query", "schema": {"type": "string"}}
            ],
            "responses": {"200": {"description": "IDs", "content": {"application/json": {"schema": {
                "type": "object", "properties": {"ids": {"type": "array", "items": {"type": "integer"}}}
            }}}}}
        }},
        "/api/admin/enrollments/stats": {"get": {
            "tags": ["Administration"], "summary": "Stats page Inscriptions UE (admin) — indépendant de la pagination",
            "description": "Compteurs globaux (étudiants/UEs/inscrits) + répartition par formation et par pôle, pour alimenter les 3 cartes de stats et les colonnes des onglets 'Par formation'/'Par pôle' sans jamais charger les lignes elles-mêmes. Résultat mis en cache 30s.",
            "responses": {"200": {"description": "Stats", "content": {"application/json": {"schema": {
                "type": "object", "properties": {
                    "total_students": {"type": "integer"}, "total_ues": {"type": "integer"}, "enrolled_count": {"type": "integer"},
                    "formation_groups": {"type": "array", "items": {"type": "object", "properties": {
                        "formation_id": {"type": "integer", "nullable": True}, "formation_code": {"type": "string"},
                        "formation_name": {"type": "string"}, "count": {"type": "integer"}
                    }}},
                    "pole_groups": {"type": "array", "items": {"type": "object", "properties": {
                        "pole_id": {"type": "integer", "nullable": True}, "pole_code": {"type": "string"},
                        "pole_name": {"type": "string"}, "count": {"type": "integer"}
                    }}}
                }
            }}}}}
        }},

        # ══════════════════════════════════════════════════════════════════════
        # ACADÉMIQUE — Pôles / Niveaux / Formations / Semestres / UE / EC
        # Hiérarchie : Pôle → Niveau → Formation → Semestre → UE → EC
        # ══════════════════════════════════════════════════════════════════════

        "/api/poles": {"get": {
            "tags": ["Académique"], "summary": "Liste des pôles actifs",
            "responses": {"200": {"description": "Pôles", "content": {"application/json": {"schema": {
                "type": "array", "items": {"$ref": "#/components/schemas/Pole"}
            }}}}}
        }},
        "/api/poles/{pole_id}/formations": {"get": {
            "tags": ["Académique"], "summary": "Formations d'un pôle (via leurs niveaux)",
            "parameters": [{"name": "pole_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Formations", "content": {"application/json": {"schema": {
                "type": "array", "items": {"$ref": "#/components/schemas/Formation"}
            }}}}}
        }},
        "/api/poles/{pole_id}/niveaux": {"get": {
            "tags": ["Académique"], "summary": "Niveaux d'un pôle",
            "parameters": [{"name": "pole_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Niveaux", "content": {"application/json": {"schema": {
                "type": "array", "items": {"$ref": "#/components/schemas/Niveau"}
            }}}}}
        }},
        "/api/admin/poles": {"post": {
            "tags": ["Académique"], "summary": "Créer un pôle (admin)",
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["code", "name"],
                "properties": {
                    "code":        {"type": "string", "example": "STN"},
                    "name":        {"type": "string", "example": "Sciences et Technologies du Numérique"},
                    "description": {"type": "string"}
                }
            }}}},
            "responses": {
                "201": {"description": "Pôle créé", "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Pole"}}}},
                "200": {"description": "Pôle réactivé (un pôle désactivé avec ce code existait déjà)"}
            }
        }},
        "/api/admin/poles/{pid}": {
            "put": {
                "tags": ["Académique"], "summary": "Modifier un pôle (admin)",
                "parameters": [{"name": "pid", "in": "path", "required": True, "schema": {"type": "integer"}}],
                "requestBody": {"content": {"application/json": {"schema": {
                    "type": "object",
                    "properties": {"name": {"type": "string"}, "description": {"type": "string"}, "is_active": {"type": "boolean"}}
                }}}},
                "responses": {"200": {"description": "Pôle mis à jour"}}
            },
            "delete": {
                "tags": ["Académique"], "summary": "Supprimer un pôle et ses niveaux (admin)",
                "description": "Suppression définitive du pôle et de ses niveaux (cascade). Les formations qui en dépendaient sont détachées (niveau_id/pole_id → NULL), jamais supprimées.",
                "parameters": [{"name": "pid", "in": "path", "required": True, "schema": {"type": "integer"}}],
                "responses": {"200": {"description": "Supprimé"}, "404": {"$ref": "#/components/responses/NotFound"}}
            }
        },
        "/api/niveaux": {"get": {
            "tags": ["Académique"], "summary": "Liste de tous les niveaux actifs (tous pôles confondus)",
            "responses": {"200": {"description": "Niveaux", "content": {"application/json": {"schema": {
                "type": "array", "items": {"$ref": "#/components/schemas/Niveau"}
            }}}}}
        }},
        "/api/admin/niveaux": {"post": {
            "tags": ["Académique"], "summary": "Créer un niveau, rattaché à un pôle (admin)",
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["code", "name", "pole_id"],
                "properties": {
                    "code":        {"type": "string", "example": "L3", "description": "Unique par pôle, pas globalement (ex: 'L1' peut exister sous 2 pôles différents)"},
                    "name":        {"type": "string", "example": "Licence 3"},
                    "description": {"type": "string"},
                    "pole_id":     {"type": "integer"}
                }
            }}}},
            "responses": {
                "201": {"description": "Niveau créé", "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Niveau"}}}},
                "200": {"description": "Niveau réactivé (un niveau désactivé avec ce code existait déjà sous ce pôle)"},
                "400": {"description": "pole_id manquant, ou code déjà utilisé (actif) sous ce pôle"}
            }
        }},
        "/api/admin/niveaux/{nid}": {
            "put": {
                "tags": ["Académique"], "summary": "Modifier un niveau (admin)",
                "description": "Changer le nom ou le pôle synchronise automatiquement level/pole_id sur toutes les formations rattachées.",
                "parameters": [{"name": "nid", "in": "path", "required": True, "schema": {"type": "integer"}}],
                "requestBody": {"content": {"application/json": {"schema": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"}, "description": {"type": "string"},
                        "pole_id": {"type": "integer"}, "is_active": {"type": "boolean"}
                    }
                }}}},
                "responses": {"200": {"description": "Niveau mis à jour"}}
            },
            "delete": {
                "tags": ["Académique"], "summary": "Supprimer un niveau (admin)",
                "description": "Suppression définitive. Les formations qui en dépendaient sont détachées (niveau_id/pole_id → NULL), jamais supprimées.",
                "parameters": [{"name": "nid", "in": "path", "required": True, "schema": {"type": "integer"}}],
                "responses": {"200": {"description": "Supprimé"}, "404": {"$ref": "#/components/responses/NotFound"}}
            }
        },

        "/api/formations": {"get": {
            "tags": ["Académique"], "summary": "Liste des formations",
            "responses": {"200": {"description": "Formations", "content": {"application/json": {"schema": {
                "type": "array", "items": {"$ref": "#/components/schemas/Formation"}
            }}}}}
        }},
        "/api/formations/{formation_id}/semesters": {"get": {
            "tags": ["Académique"], "summary": "Semestres d'une formation",
            "parameters": [{"name": "formation_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Semestres", "content": {"application/json": {"schema": {
                "type": "array", "items": {"$ref": "#/components/schemas/Semester"}
            }}}}}
        }},
        "/api/semesters/{semester_id}/ues": {"get": {
            "tags": ["Académique"], "summary": "UE d'un semestre",
            "parameters": [{"name": "semester_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "UE", "content": {"application/json": {"schema": {
                "type": "array", "items": {"$ref": "#/components/schemas/UE"}
            }}}}}
        }},
        "/api/ues/{ue_id}/ecs": {"get": {
            "tags": ["Académique"], "summary": "Éléments constitutifs d'une UE",
            "parameters": [{"name": "ue_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "EC", "content": {"application/json": {"schema": {
                "type": "array", "items": {"$ref": "#/components/schemas/EC"}
            }}}}}
        }},
        "/api/ecs": {"get": {
            "tags": ["Académique"], "summary": "Liste de tous les EC (filtrés par rôle)",
            "description": "Admin voit tous les EC. Professeur voit uniquement ses EC affectés.",
            "responses": {"200": {"description": "EC", "content": {"application/json": {"schema": {
                "type": "array", "items": {"$ref": "#/components/schemas/EC"}
            }}}}}
        }},
        "/api/admin/formations": {"post": {
            "tags": ["Académique"], "summary": "Créer une formation (admin)",
            "description": "pole_id/level ne se saisissent pas directement : ils sont dérivés de niveau_id (niveau.pole_id / niveau.name).",
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["code", "name"],
                "properties": {
                    "code":        {"type": "string", "example": "L3-TR-DEV"},
                    "name":        {"type": "string", "example": "Licence 3 Telecoms-DevOps"},
                    "niveau_id":   {"type": "integer", "description": "Détermine aussi le pôle (dérivé de niveau.pole_id) et level (dérivé de niveau.name)"},
                    "department":  {"type": "string", "example": "Trunc Commun"},
                    "description": {"type": "string"}
                }
            }}}},
            "responses": {"201": {"description": "Formation créée", "content": {"application/json": {"schema": {
                "type": "object", "properties": {"success": {"type": "boolean"}, "formation": {"$ref": "#/components/schemas/Formation"}}
            }}}}}
        }},
        "/api/admin/formations/{fid}": {
            "put": {
                "tags": ["Académique"], "summary": "Modifier une formation (admin)",
                "parameters": [{"name": "fid", "in": "path", "required": True, "schema": {"type": "integer"}}],
                "requestBody": {"content": {"application/json": {"schema": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"}, "code": {"type": "string"},
                        "niveau_id": {"type": "integer", "description": "Change de niveau → pole_id et level resynchronisés automatiquement"},
                        "department": {"type": "string"}, "description": {"type": "string"}, "is_active": {"type": "boolean"}
                    }
                }}}},
                "responses": {"200": {"description": "Formation mise à jour"}}
            },
            "delete": {
                "tags": ["Académique"], "summary": "Supprimer une formation (admin)",
                "parameters": [{"name": "fid", "in": "path", "required": True, "schema": {"type": "integer"}}],
                "responses": {"200": {"description": "Supprimée"}, "404": {"$ref": "#/components/responses/NotFound"}}
            }
        },
        "/api/admin/semesters": {"post": {
            "tags": ["Académique"], "summary": "Créer un semestre (admin)",
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["name","formation_id"],
                "properties": {
                    "name":         {"type": "string", "example": "Semestre 1"},
                    "formation_id": {"type": "integer"},
                    "order":        {"type": "integer", "example": 1}
                }
            }}}},
            "responses": {"201": {"description": "Semestre créé"}}
        }},
        "/api/admin/semesters/{sid}": {
            "put": {
                "tags": ["Académique"], "summary": "Modifier un semestre (admin)",
                "parameters": [{"name": "sid", "in": "path", "required": True, "schema": {"type": "integer"}}],
                "requestBody": {"content": {"application/json": {"schema": {
                    "type": "object",
                    "properties": {"name": {"type": "string"}, "order": {"type": "integer"}}
                }}}},
                "responses": {"200": {"description": "Mis à jour"}}
            },
            "delete": {
                "tags": ["Académique"], "summary": "Supprimer un semestre (admin)",
                "parameters": [{"name": "sid", "in": "path", "required": True, "schema": {"type": "integer"}}],
                "responses": {"200": {"description": "Supprimé"}}
            }
        },
        "/api/admin/semesters/{sid}/confirm-values": {"post": {
            "tags": ["Académique"], "summary": "Confirmer les valeurs « à confirmer » d'un semestre (admin)",
            "description": "Marque values_confirmed=true sur toutes les UE et EC du semestre créés depuis Moodle avec des valeurs par défaut (crédits, coefficients, CC/EX), sans modifier ces valeurs. Débloque la génération des relevés de notes du semestre.",
            "parameters": [{"name": "sid", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Valeurs confirmées", "content": {"application/json": {"schema": {
                "type": "object", "properties": {"success": {"type": "boolean"}, "confirmed_ues": {"type": "integer"}, "confirmed_ecs": {"type": "integer"}}
            }}}}, "404": {"description": "Semestre non trouvé"}}
        }},
        "/api/admin/ues": {"post": {
            "tags": ["Académique"], "summary": "Créer une UE (admin)",
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["name","semester_id"],
                "properties": {
                    "name":        {"type": "string", "example": "Réseaux"},
                    "code":        {"type": "string"},
                    "semester_id": {"type": "integer"},
                    "credits":     {"type": "number", "example": 6},
                    "coefficient": {"type": "number", "example": 2}
                }
            }}}},
            "responses": {"201": {"description": "UE créée"}}
        }},
        "/api/admin/ues/{uid}": {
            "put": {
                "tags": ["Académique"], "summary": "Modifier une UE (admin)",
                "parameters": [{"name": "uid", "in": "path", "required": True, "schema": {"type": "integer"}}],
                "requestBody": {"content": {"application/json": {"schema": {
                    "type": "object",
                    "properties": {"name": {"type": "string"}, "code": {"type": "string"},
                                   "credits": {"type": "number"}, "coefficient": {"type": "number"}}
                }}}},
                "responses": {"200": {"description": "UE mise à jour"}}
            },
            "delete": {
                "tags": ["Académique"], "summary": "Supprimer une UE (admin)",
                "parameters": [{"name": "uid", "in": "path", "required": True, "schema": {"type": "integer"}}],
                "responses": {"200": {"description": "UE supprimée"}}
            }
        },
        "/api/admin/ecs": {"post": {
            "tags": ["Académique"], "summary": "Créer un EC (admin)",
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["name","ue_id"],
                "properties": {
                    "name":        {"type": "string"},
                    "code":        {"type": "string"},
                    "ue_id":       {"type": "integer"},
                    "coefficient": {"type": "number", "example": 1},
                    "cm":          {"type": "number", "default": 0, "description": "Heures Cours Magistral"},
                    "td":          {"type": "number", "default": 0, "description": "Heures Travaux Dirigés"},
                    "tp":          {"type": "number", "default": 0, "description": "Heures Travaux Pratiques"},
                    "tpe":         {"type": "number", "default": 0, "description": "Travail Personnel Étudiant"},
                    "projets":     {"type": "number", "default": 0, "description": "Heures de projets, comptées dans le VHT"},
                    "tpe_semi_dirige": {"type": "number", "description": "TPE semi-dirigé ; si l'un des deux détails est fourni, tpe = semi-dirigé + non dirigé"},
                    "tpe_non_dirige":  {"type": "number", "description": "TPE non dirigé"},
                    "vht":         {"type": "number", "default": 0, "description": "Volume Horaire Total"}
                }
            }}}},
            "responses": {"201": {"description": "EC créé"}}
        }},
        "/api/admin/ecs/{eid}": {
            "put": {
                "tags": ["Académique"], "summary": "Modifier un EC (admin)",
                "parameters": [{"name": "eid", "in": "path", "required": True, "schema": {"type": "integer"}}],
                "requestBody": {"content": {"application/json": {"schema": {
                    "type": "object",
                    "properties": {
                        "name":        {"type": "string"},
                        "code":        {"type": "string"},
                        "coefficient": {"type": "number"},
                        "cm":          {"type": "number"},
                        "td":          {"type": "number"},
                        "tp":          {"type": "number"},
                        "tpe":         {"type": "number"},
                        "projets":     {"type": "number"},
                        "tpe_semi_dirige": {"type": "number"},
                        "tpe_non_dirige":  {"type": "number"},
                        "vht":         {"type": "number"},
                        "is_active":   {"type": "boolean"}
                    }
                }}}},
                "responses": {"200": {"description": "EC mis à jour"}}
            },
            "delete": {
                "tags": ["Académique"], "summary": "Supprimer un EC (admin)",
                "parameters": [{"name": "eid", "in": "path", "required": True, "schema": {"type": "integer"}}],
                "responses": {"200": {"description": "EC supprimé"}}
            }
        },
        "/api/admin/ec_assignments": {"post": {
            "tags": ["Académique"], "summary": "Affecter un professeur à un EC (admin)",
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["ec_id","professor_id"],
                "properties": {
                    "ec_id":         {"type": "integer"},
                    "professor_id":  {"type": "integer"}
                }
            }}}},
            "responses": {"201": {"description": "Affectation créée"}, "409": {"description": "Déjà affecté"}}
        }},
        "/api/admin/ecs/{eid}/assign": {"post": {
            "tags": ["Académique"], "summary": "Affecter un professeur à un EC via l'ID EC (admin)",
            "parameters": [{"name": "eid", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["professor_id"],
                "properties": {"professor_id": {"type": "integer"}}
            }}}},
            "responses": {"201": {"description": "Affectation créée"}}
        }},
        "/api/admin/ec_assignments/{aid}": {"delete": {
            "tags": ["Académique"], "summary": "Retirer l'affectation d'un professeur (admin)",
            "parameters": [{"name": "aid", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Affectation supprimée"}}
        }},
        "/api/admin/student_enrollments": {"post": {
            "tags": ["Académique"], "summary": "Inscrire un étudiant à une UE ou un EC (admin)",
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["student_id"],
                "properties": {
                    "student_id": {"type": "integer"},
                    "ue_id":      {"type": "integer"},
                    "ec_id":      {"type": "integer"}
                }
            }}}},
            "responses": {"201": {"description": "Inscrit"}, "409": {"description": "Déjà inscrit"}}
        }},
        "/api/admin/students/{student_id}/enroll": {"post": {
            "tags": ["Académique"], "summary": "Inscrire un étudiant à plusieurs UE/EC (admin)",
            "parameters": [{"name": "student_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object",
                "properties": {
                    "ue_ids": {"type": "array", "items": {"type": "integer"}},
                    "ec_ids": {"type": "array", "items": {"type": "integer"}}
                }
            }}}},
            "responses": {"200": {"description": "Inscriptions effectuées"}}
        }},
        "/api/admin/student_enrollments/{eid}": {"delete": {
            "tags": ["Académique"], "summary": "Désinscrire un étudiant (admin)",
            "parameters": [{"name": "eid", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Désinscrit"}}
        }},
        "/api/admin/student_enrollments/bulk": {"post": {
            "tags": ["Académique"],
            "summary": "Inscrire plusieurs étudiants à une même UE en une fois (admin)",
            "description": "Même logique unitaire que POST /api/admin/student_enrollments, bouclée sur une liste de student_ids — rend les inscriptions de classes entières rapides. Notifie chaque étudiant nouvellement inscrit.",
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["student_ids", "ue_id"],
                "properties": {
                    "student_ids": {"type": "array", "items": {"type": "integer"}},
                    "ue_id":       {"type": "integer"}
                }
            }}}},
            "responses": {
                "201": {"description": "Inscriptions effectuées", "content": {"application/json": {"schema": {
                    "type": "object",
                    "properties": {
                        "success":          {"type": "boolean"},
                        "enrolled":         {"type": "integer"},
                        "already_enrolled": {"type": "integer"},
                        "errors":           {"type": "array", "items": {"type": "string"}}
                    }
                }}}},
                "400": {"description": "Étudiants ou UE manquants"},
                "403": {"$ref": "#/components/responses/Forbidden"},
                "404": {"$ref": "#/components/responses/NotFound"}
            }
        }},
        "/api/admin/student_enrollments/bulk_remove": {"post": {
            "tags": ["Académique"],
            "summary": "Désinscrire plusieurs étudiants d'une même UE en une fois (admin)",
            "description": "Symétrique de bulk — retrait en masse (ex: erreur d'affectation, changement de maquette).",
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["student_ids", "ue_id"],
                "properties": {
                    "student_ids": {"type": "array", "items": {"type": "integer"}},
                    "ue_id":       {"type": "integer"}
                }
            }}}},
            "responses": {
                "200": {"description": "Désinscriptions effectuées", "content": {"application/json": {"schema": {
                    "type": "object", "properties": {"success": {"type": "boolean"}, "removed": {"type": "integer"}}
                }}}},
                "400": {"description": "Étudiants ou UE manquants"},
                "403": {"$ref": "#/components/responses/Forbidden"}
            }
        }},

        # ══════════════════════════════════════════════════════════════════════
        # GROUPES SURVEILLANTS
        # ══════════════════════════════════════════════════════════════════════

        "/api/admin/proctor_groups": {
            "get": {
                "tags": ["Groupes Surveillants"], "summary": "Liste des groupes de surveillants",
                "responses": {"200": {"description": "Groupes", "content": {"application/json": {"schema": {
                    "type": "array", "items": {"$ref": "#/components/schemas/ProctorGroup"}
                }}}}}
            },
            "post": {
                "tags": ["Groupes Surveillants"], "summary": "Créer un groupe de surveillants (admin)",
                "requestBody": {"required": True, "content": {"application/json": {"schema": {
                    "type": "object", "required": ["name"],
                    "properties": {"name": {"type": "string", "example": "Surveillants Informatique L1"}}
                }}}},
                "responses": {"201": {"description": "Groupe créé", "content": {"application/json": {"schema": {"$ref": "#/components/schemas/ProctorGroup"}}}}, "400": {"description": "Nom requis"}}
            }
        },
        "/api/admin/proctor_groups/{gid}": {
            "put": {
                "tags": ["Groupes Surveillants"], "summary": "Renommer un groupe ou régler son niveau de vigilance",
                "description": "Accessible à l'admin ET au professeur propriétaire du groupe (ProctorGroup.created_by_id). Le rattachement des superviseurs se fait via les routes dédiées POST/DELETE .../supervisors, pas ici.",
                "parameters": [{"name": "gid", "in": "path", "required": True, "schema": {"type": "integer"}}],
                "requestBody": {"content": {"application/json": {"schema": {
                    "type": "object", "properties": {
                        "name": {"type": "string"},
                        "vigilance_level": {"type": "string", "enum": ["A", "B", "C"], "description": "A=interaction réelle · B=A+consultation d'un étudiant récente · C=B+vérification caméra périodique du surveillant (booléen seulement, aucune image transmise/stockée)"},
                        "min_gap_minutes": {"type": "integer", "minimum": 0, "maximum": 480, "default": 30, "description": "Repos minimum (minutes) entre deux examens surveillés par ce groupe ; en dessous, le rattachement est refusé (409)"}
                    }
                }}}},
                "responses": {"200": {"description": "Groupe mis à jour", "content": {"application/json": {"schema": {"$ref": "#/components/schemas/ProctorGroup"}}}}, "403": {"description": "Non géré par ce professeur"}}
            },
            "delete": {
                "tags": ["Groupes Surveillants"], "summary": "Supprimer un groupe (admin)",
                "parameters": [{"name": "gid", "in": "path", "required": True, "schema": {"type": "integer"}}],
                "responses": {"200": {"description": "Supprimé"}, "404": {"$ref": "#/components/responses/NotFound"}}
            }
        },
        "/api/admin/proctor_groups/{gid}/members": {"post": {
            "tags": ["Groupes Surveillants"], "summary": "Ajouter des surveillants à un groupe (admin)",
            "description": "Notifie automatiquement chaque surveillant ajouté. Se propage immédiatement à tous les examens DRAFT/SCHEDULED des EC rattachés à ce groupe : le nouveau membre est ajouté comme surveillant et les étudiants inscrits sont ré-répartis (round-robin) entre tous les surveillants du groupe (services/proctor_service.sync_ec_proctors). Un examen déjà ACTIVE n'est pas resynchronisé.",
            "parameters": [{"name": "gid", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["proctor_ids"],
                "properties": {"proctor_ids": {"type": "array", "items": {"type": "integer"}}}
            }}}},
            "responses": {"200": {"description": "Membres ajoutés", "content": {"application/json": {"schema": {
                "type": "object", "properties": {"group": {"$ref": "#/components/schemas/ProctorGroup"}}
            }}}}}
        }},
        "/api/admin/proctor_groups/{gid}/members/{mid}": {"delete": {
            "tags": ["Groupes Surveillants"], "summary": "Retirer un membre d'un groupe (admin)",
            "description": "Se propage immédiatement aux examens DRAFT/SCHEDULED des EC rattachés : le surveillant retiré perd son affectation et ses étudiants sont ré-répartis entre les membres restants.",
            "parameters": [
                {"name": "gid", "in": "path", "required": True, "schema": {"type": "integer"}},
                {"name": "mid", "in": "path", "required": True, "schema": {"type": "integer"}, "description": "id de la ligne d'appartenance (pas l'id du surveillant)"}
            ],
            "responses": {"200": {"description": "Retiré"}}
        }},
        "/api/admin/proctor_groups/{gid}/supervisors": {"post": {
            "tags": ["Groupes Surveillants"], "summary": "Rattacher un ou plusieurs superviseurs à un groupe",
            "description": "Accessible à l'admin ET au professeur propriétaire du groupe (ProctorGroup.created_by_id) — même règle que le reste de la gestion du groupe. Un groupe peut avoir plusieurs superviseurs.",
            "parameters": [{"name": "gid", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["supervisor_ids"],
                "properties": {"supervisor_ids": {"type": "array", "items": {"type": "integer"}, "description": "ids d'utilisateurs de rôle superviseur"}}
            }}}},
            "responses": {"201": {"description": "Superviseurs ajoutés", "content": {"application/json": {"schema": {
                "type": "object", "properties": {"added": {"type": "integer"}, "already": {"type": "integer"}, "group": {"$ref": "#/components/schemas/ProctorGroup"}}
            }}}}}
        }},
        "/api/admin/proctor_groups/{gid}/supervisors/{sid}": {"delete": {
            "tags": ["Groupes Surveillants"], "summary": "Retirer un superviseur d'un groupe",
            "parameters": [
                {"name": "gid", "in": "path", "required": True, "schema": {"type": "integer"}},
                {"name": "sid", "in": "path", "required": True, "schema": {"type": "integer"}, "description": "id de la ligne de rattachement (pas l'id du superviseur)"}
            ],
            "responses": {"200": {"description": "Retiré"}}
        }},
        "/api/admin/proctor_groups/{gid}/ecs": {"post": {
            "tags": ["Groupes Surveillants"], "summary": "Rattacher un EC à un groupe (admin)",
            "description": "Tout examen créé pour cet EC affectera automatiquement tous les membres du groupe, avec pré-répartition des étudiants inscrits. Se propage aussi immédiatement aux examens DRAFT/SCHEDULED déjà existants pour cet EC. Un professeur ne peut rattacher que ses propres EC (403 sinon). Refusé (409, liste `conflicts`) si le groupe se retrouverait sur deux examens à venir qui se chevauchent ou sont séparés de moins que le repos minimum du groupe (`min_gap_minutes`, 30 min par défaut). `member_warnings` : membres déjà pris au même moment par un autre groupe (avertissement).",
            "parameters": [{"name": "gid", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["ec_id"],
                "properties": {"ec_id": {"type": "integer"}}
            }}}},
            "responses": {"201": {"description": "EC rattaché", "content": {"application/json": {"schema": {"$ref": "#/components/schemas/ProctorGroup"}}}},
                          "409": {"description": "Chevauchement d'examens (conflicts)"}}
        }},
        "/api/admin/proctor_groups/{gid}/exams": {"post": {
            "tags": ["Groupes Surveillants"], "summary": "Rattacher un examen précis à un groupe",
            "description": "En plus des examens de ses EC, un groupe peut surveiller des examens précis, même sur d'autres EC : il enchaîne ainsi plusieurs examens d'une journée (7h–9h, 11h–13h, 14h–16h). Les membres sont affectés à l'examen et ses étudiants répartis entre eux. Refusé (409, `conflicts`) si l'examen chevauche un examen déjà couvert par le groupe, en respectant le repos minimum du groupe (`min_gap_minutes`, 30 min par défaut ; fin = fin de l'examen + temps supplémentaire le plus long accordé). `member_warnings` : membres pris au même moment par un autre groupe. Professeur : seulement ses examens ou ceux de ses EC.",
            "parameters": [{"name": "gid", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["exam_id"], "properties": {"exam_id": {"type": "integer"}}}}}},
            "responses": {"201": {"description": "Examen rattaché (groupe à jour, exam_ids)"}, "400": {"description": "Déjà rattaché ou déjà couvert par son EC"},
                          "409": {"description": "Chevauchement", "content": {"application/json": {"example": {"error": "Ce groupe serait sur deux examens trop rapprochés (repos minimum : 30 min).", "conflicts": [{"exam_id": 12, "exam": "« Droit civil » (05/10 08:30–10:30 UTC)", "with_exam_id": 11, "with_exam": "« Économie » (05/10 07:00–09:00 UTC)"}]}}}}}
        }},
        "/api/admin/proctor_groups/{gid}/exams/{exam_id}": {"delete": {
            "tags": ["Groupes Surveillants"], "summary": "Retirer un examen précis d'un groupe",
            "description": "Les surveillants qui ne viennent plus d'aucun groupe de cet examen en sont retirés (examens DRAFT/SCHEDULED).",
            "parameters": [{"name": "gid", "in": "path", "required": True, "schema": {"type": "integer"}},
                           {"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Retiré"}, "404": {"description": "Rattachement non trouvé"}}
        }},
        "/api/admin/formations/{formation_id}/tree": {"get": {
            "tags": ["Formations"], "summary": "Maquette complète d'une formation (admin)",
            "description": "Semestres → UE → EC d'une formation en une seule requête (page Maquette : seule la formation sélectionnée est chargée). Chaque UE porte `ecs` (même format que /api/ues/{id}/ecs) et `students_count`, compté en base sans charger les inscriptions.",
            "parameters": [{"name": "formation_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "{formation_id, semesters: [{…, ues: [{…, ecs: […]}]}]}"}, "403": {"description": "Réservé à l'admin"}, "404": {"description": "Formation non trouvée"}}
        }},
        "/api/online_exams/{exam_id}/preview": {"get": {
            "tags": ["Examens en ligne"], "summary": "Prévisualiser un examen comme un étudiant (enseignant, admin)",
            "description": "Comme « Prévisualiser » dans Moodle : l'examen tel que l'étudiant le reçoit (sujet sans barème) et ses pages (`preview.pages`, même format que /api/exam_attempts/{id}/paginated), mélangées selon `seed` (tiré au hasard si absent : chaque prévisualisation montre un autre ordre). Aucune tentative créée. Réservé à l'admin, au créateur de l'examen et aux enseignants de son EC (403 sinon). La page /exam/{id}?preview=1 l'utilise.",
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}},
                           {"name": "seed", "in": "query", "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Examen + subject_content + preview {seed, pages} + subject_edit {subject_id, can_edit, reason, validated_at, validated_by}"}, "403": {"description": "Non autorisé"}}
        }},
        "/api/online_exams/{exam_id}/subject_check": {"get": {
            "tags": ["Examens en ligne"], "summary": "Contrôle de lisibilité et de barème du sujet d'un examen (enseignant, admin)",
            "description": "Ce que les étudiants verraient et ce que la correction fera : questions reconnues par type, lignes jamais affichées, numéros de question en double (erreur : deux réponses s'écraseraient), "
                           "et, pour le barème : modèle de format laissé tel quel (« [justification courte] »), QCM sans bonne réponse ou dont la lettre n'est pas parmi les propositions, "
                           "questions du barème absentes du sujet, et, en simple information (`level: info`, jamais un défaut), un total des points posés ≠ 20 (la note est alors ramenée automatiquement sur 20). `ok` est faux s'il existe une erreur ; "
                           "l'activation de l'examen exige alors une confirmation (`force`).",
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "{ok, questions, by_type, issues: [{level: error|warn, message}]}"}, "403": {"description": "Accès non autorisé"}, "404": {"description": "Examen non trouvé"}}
        }},
        "/api/online_exams/{exam_id}/subject_autofix": {"post": {
            "tags": ["Examens en ligne"], "summary": "Corriger automatiquement le sujet d'un examen (numérotation, points, QCM à réponses multiples)",
            "description": "Applique au sujet enregistré la remise en forme d'import : numéros uniques et continus (reprises de 1, cas pratique « Travail à faire » sans numéro, titres « 1.Consignes »), barème aligné sur les points écrits dans le document, [QCM] → [QCM_MULTI] quand le barème donne plusieurs bonnes réponses. Refusé (409) dès qu'un étudiant a commencé l'examen. Réponse : {changes: [texte], report: contrôle du sujet}.",
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "{changes, report}"}, "403": {"description": "Accès non autorisé"}, "404": {"description": "Examen non trouvé"}, "409": {"description": "Des étudiants ont déjà commencé"}}
        }},
        "/api/online_exams/{exam_id}/subject_validation": {"post": {
            "tags": ["Examens en ligne"], "summary": "Valider (ou retirer la validation de) l'affichage du sujet après « Prévisualiser »",
            "description": "L'enseignant confirme que ce que voient les étudiants correspond à son sujet. La validation est remise à zéro dès que le texte du sujet est modifié (PUT /api/subjects/{id}). Même droits que /preview.",
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "requestBody": {"content": {"application/json": {"schema": {"type": "object", "properties": {"validated": {"type": "boolean", "default": True}}}}}},
            "responses": {"200": {"description": "{success, subject_id, can_edit, reason, validated_at, validated_by}"}, "403": {"description": "Non autorisé"}, "404": {"description": "Examen non trouvé"}}
        }},
        "/api/subjects/check": {"post": {
            "tags": ["Sujets"], "summary": "Contrôler un texte de sujet en cours de rédaction (aucune écriture)",
            "description": "Ce que les étudiants verraient avec ce texte : questions lues, avertissements, lignes qui ne seraient affichées nulle part (`hidden_lines`), questions qui citent un élément absent. Contrôle aussi ce que la CORRECTION fera de chaque question (`grading.rows` : bonne réponse et points lus dans le barème, mode automatique ou IA, erreurs : question sans bonne réponse, lettre absente des propositions, proposition déplacée…). Le barème du brouillon (`rubric`, sinon celui du sujet `subject_id`) peut être mis à jour question par question avec `edits` ({num: {letters, value, points}}) : le barème réécrit est renvoyé dans `rubric_text`. Le texte est remis en forme comme à l'enregistrement. Réservé à l'admin, au responsable d'examen et aux enseignants. Utilisé par l'éditeur de la prévisualisation.",
            "requestBody": {"content": {"application/json": {"schema": {"type": "object", "required": ["content"], "properties": {"content": {"type": "string"}, "rubric": {"type": "string"}, "subject_id": {"type": "integer"}, "edits": {"type": "object"}}}}}},
            "responses": {"200": {"description": "{ok, questions, by_type, issues[{level, message}], hidden_lines[], blocks[{num, type, has_context}], grading{rows, total_points, auto_count, ai_count, issues}, rubric_text}"}, "400": {"description": "Contenu invalide"}, "403": {"description": "Non autorisé"}}
        }},
        "/api/online_exams/{exam_id}/preview/grade": {"post": {
            "tags": ["Examens en ligne"], "summary": "Corriger une prévisualisation (rien n'est enregistré)",
            "description": "Note les réponses d'une prévisualisation avec les mêmes règles qu'une copie : questions à choix (QCM, Vrai/Faux, appariement) automatiquement ; questions ouvertes par l'IA seulement si `with_ai` (jusqu'à une minute). `score` sur 20 ; sans `with_ai`, il ne compte que les questions à choix (`remaining_max` = points restant à corriger). Aucune donnée enregistrée.",
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "requestBody": {"required": True, "content": {"application/json": {"schema": {"type": "object", "properties": {
                "answers": {"type": "object", "description": "Réponses au format de la page d'examen (pq_N, pq_N_x…)"},
                "with_ai": {"type": "boolean", "default": False}}}}}},
            "responses": {"200": {"description": "Correction", "content": {"application/json": {"example": {"score": 12.5, "det_score": 8, "det_max": 10, "total_max": 20, "remaining_max": 10, "breakdown": ["Question 1 : correcte — 1.00/1.00 pt"], "ai_feedback": None, "ai_done": False}}}}}
        }},
        "/api/admin/proctor_groups/{gid}/schedule": {"get": {
            "tags": ["Groupes Surveillants"], "summary": "Planning d'un groupe",
            "description": "Examens à venir couverts par le groupe, triés par début : `source` = `ec` (par un EC rattaché) ou `exam` (rattachement direct), `effective_end_time` (fin + temps supplémentaire), `conflicts_with` (examens du planning trop proches, selon le repos minimum du groupe), `margin_minutes` (ce repos).",
            "parameters": [{"name": "gid", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Planning", "content": {"application/json": {"example": {"group_id": 3, "margin_minutes": 30, "exams": [{"id": 11, "title": "Économie", "start_time": "2026-10-05T07:00:00Z", "end_time": "2026-10-05T09:00:00Z", "effective_end_time": "2026-10-05T09:00:00Z", "ec_code": "AES1111", "source": "exam", "conflicts_with": []}]}}}}}
        }},
        "/api/admin/proctor_groups/{gid}/exam_candidates": {"get": {
            "tags": ["Groupes Surveillants"], "summary": "Examens à venir rattachables à un groupe",
            "description": "Examens à venir non encore couverts par le groupe, chacun avec `available` et, sinon, `conflict` (examen du groupe qu'il chevaucherait). Professeur : ses examens et ceux de ses EC.",
            "parameters": [{"name": "gid", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Examens"}}
        }},
        "/api/admin/proctor_groups/{gid}/ecs/{ec_id}": {"delete": {
            "tags": ["Groupes Surveillants"], "summary": "Détacher un EC d'un groupe (admin)",
            "description": "Se propage immédiatement aux examens DRAFT/SCHEDULED de cet EC : les surveillants qui ne viennent plus d'aucun groupe rattaché sont retirés.",
            "parameters": [
                {"name": "gid", "in": "path", "required": True, "schema": {"type": "integer"}},
                {"name": "ec_id", "in": "path", "required": True, "schema": {"type": "integer"}}
            ],
            "responses": {"200": {"description": "Détaché"}}
        }},

        # ══════════════════════════════════════════════════════════════════════
        # IMPORT CSV
        # ══════════════════════════════════════════════════════════════════════

        "/api/admin/users/csv-template": {"get": {
            "tags": ["Import CSV"],
            "summary": "Télécharger le template CSV pour l'import d'utilisateurs",
            "description": "Retourne un fichier CSV avec les colonnes : full_name, email, role, password.",
            "responses": {
                "200": {
                    "description": "Fichier CSV template",
                    "content": {"text/csv": {"schema": {"type": "string", "format": "binary"}}}
                }
            }
        }},
        "/api/admin/maquette/csv-template": {"get": {
            "tags": ["Import CSV"],
            "summary": "Télécharger le template CSV pour la maquette pédagogique",
            "description": "Colonnes : type, pole_code, pole_name, pole_description, niveau_code, niveau_name, niveau_description, formation_code, formation_name, formation_department, semester_number, semester_name, semester_credits, ue_code, ue_name, ue_credits, ec_code, ec_name, ec_cm, ec_td, ec_tp, ec_tpe, ec_vht, ec_coefficient. Un Pôle ou Niveau qui n'existe pas encore (code + nom renseignés) est créé automatiquement à l'import.",
            "responses": {
                "200": {
                    "description": "Fichier CSV template",
                    "content": {"text/csv": {"schema": {"type": "string", "format": "binary"}}}
                }
            }
        }},
        "/api/admin/users/import-csv": {"post": {
            "tags": ["Import CSV"],
            "summary": "Importer des utilisateurs en masse depuis un fichier CSV",
            "description": "**Droits (depuis le 06/12/2026)** : administrateur ET responsable d'examen. Le responsable d'examen gère tous les comptes SAUF les comptes administrateurs : il ne peut ni créer un compte administrateur, ni donner le rôle `admin` (création, import, changement de rôle), ni modifier (nom, e-mail, mot de passe, rôle, activation) ou supprimer un compte administrateur — 403 « Seul l'administrateur peut enrôler, modifier ou supprimer un compte administrateur ». Une ligne de rôle ADMIN envoyée par un responsable est ignorée (signalée dans les erreurs). Crée les comptes utilisateurs en masse. Envoie un email de bienvenue à chaque utilisateur avec email valide. Colonne optionnelle formation_code (étudiants uniquement) : rattache immédiatement l'étudiant à sa Formation (Pôle/Niveau dérivés) et l'inscrit à toutes les UE de cette formation — sans elle, l'étudiant est créé sans rattachement (badge \"Sans pôle\").",
            "requestBody": {"required": True, "content": {"multipart/form-data": {"schema": {
                "type": "object", "required": ["file"],
                "properties": {"file": {"type": "string", "format": "binary", "description": "Fichier CSV (colonnes : full_name, email, role, password, formation_code [optionnel, étudiants])"}}
            }}}},
            "responses": {
                "200": {"description": "Import terminé", "content": {"application/json": {"schema": {
                    "type": "object",
                    "properties": {
                        "created":  {"type": "integer"},
                        "skipped":  {"type": "integer"},
                        "errors":   {"type": "array", "items": {"type": "string"}}
                    }
                }}}}
            }
        }},
        "/api/admin/maquette/import-csv": {"post": {
            "tags": ["Import CSV"],
            "summary": "Importer la maquette pédagogique depuis un fichier CSV",
            "description": "Crée la hiérarchie Pôle → Niveau → Formation → Semestre → UE → EC depuis un fichier CSV. Pôle et Niveau sont créés automatiquement s'ils n'existent pas encore.",
            "requestBody": {"required": True, "content": {"multipart/form-data": {"schema": {
                "type": "object", "required": ["file"],
                "properties": {"file": {"type": "string", "format": "binary"}}
            }}}},
            "responses": {
                "200": {"description": "Maquette importée", "content": {"application/json": {"schema": {
                    "type": "object",
                    "properties": {
                        "success": {"type": "boolean"}, "message": {"type": "string"},
                        "created": {"type": "object", "properties": {
                            "formations": {"type": "integer"}, "semesters": {"type": "integer"},
                            "ues": {"type": "integer"}, "ecs": {"type": "integer"}
                        }},
                        "errors": {"type": "array", "items": {"type": "string"}}
                    }
                }}}}
            }
        }},
        "/api/admin/maquette/excel-template": {"get": {
            "tags": ["Import CSV"],
            "summary": "Télécharger le template Excel au format officiel de l'établissement",
            "description": "Colonnes UE (Code/Nom/Crédit/Type) fusionnées puis EC (Code/Nom/Coef.), pourcentages CC/EX entre crochets dans le nom de l'EC — ex: 'Introduction à la sociologie [CC:40%, EX:60%]'.",
            "responses": {"200": {"description": "Fichier Excel template", "content": {
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": {"schema": {"type": "string", "format": "binary"}}
            }}}
        }},
        "/api/admin/maquette/import-excel-preview": {"post": {
            "tags": ["Import CSV"],
            "summary": "Prévisualiser un import Excel UE/EC pour un semestre existant",
            "description": "Analyse le fichier sans rien écrire en base — signale les UE/EC déjà existants (already_exists) qui seront ignorés à la confirmation.",
            "requestBody": {"required": True, "content": {"multipart/form-data": {"schema": {
                "type": "object", "required": ["semester_id", "file"],
                "properties": {
                    "semester_id": {"type": "integer", "description": "Semestre cible — doit déjà exister (créé via Pôle → Niveau → Formation → Semestre)"},
                    "file":        {"type": "string", "format": "binary"}
                }
            }}}},
            "responses": {"200": {"description": "Aperçu", "content": {"application/json": {"schema": {
                "type": "object",
                "properties": {
                    "success": {"type": "boolean"}, "semester_id": {"type": "integer"}, "semester_name": {"type": "string"},
                    "ue_count": {"type": "integer"}, "ec_count": {"type": "integer"},
                    "ues": {"type": "array", "items": {"type": "object", "properties": {
                        "code": {"type": "string"}, "name": {"type": "string"}, "credits": {"type": "integer"},
                        "ue_type": {"type": "string"}, "already_exists": {"type": "boolean"},
                        "ecs": {"type": "array", "items": {"type": "object", "properties": {
                            "code": {"type": "string"}, "name": {"type": "string"}, "coefficient": {"type": "integer"},
                            "cc_percentage": {"type": "integer"}, "ex_percentage": {"type": "integer"}, "already_exists": {"type": "boolean"}
                        }}}
                    }}}
                }
            }}}}}
        }},
        "/api/admin/maquette/import-excel-confirm": {"post": {
            "tags": ["Import CSV"],
            "summary": "Confirmer un import Excel prévisualisé (crée les UE/EC manquants, complète les existants)",
            "description": "Prend en entrée exactement le tableau 'ues' renvoyé par import-excel-preview (éventuellement édité). La maquette officielle fait foi pour les valeurs pédagogiques : une UE déjà existante (already_exists=true, par exemple créée depuis Moodle) reçoit crédits et type ; un EC existant reçoit coefficient et répartition CC/EX (0 % accepté). Nom et rattachement ne sont jamais modifiés. Tout élément importé passe values_confirmed=true, ce qui débloque les relevés de notes.",
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["semester_id", "ues"],
                "properties": {
                    "semester_id": {"type": "integer"},
                    "ues": {"type": "array", "items": {"type": "object"}, "description": "Format identique à la réponse de import-excel-preview"}
                }
            }}}},
            "responses": {"200": {"description": "Import confirmé", "content": {"application/json": {"schema": {
                "type": "object",
                "properties": {
                    "success": {"type": "boolean"}, "created_ues": {"type": "integer"},
                    "created_ecs": {"type": "integer"},
                    "completed_ues": {"type": "integer", "description": "UE existantes complétées"},
                    "completed_ecs": {"type": "integer", "description": "EC existants complétés"}
                }
            }}}}}
        }},

        # ══════════════════════════════════════════════════════════════════════
        # SUJETS
        # ══════════════════════════════════════════════════════════════════════

        "/api/subjects": {
            "get": {
                "tags": ["Sujets"], "summary": "Liste des sujets (filtrés par rôle et EC)",
                "parameters": [
                    {"name": "ec_id",  "in": "query", "schema": {"type": "integer"}},
                    {"name": "page",   "in": "query", "schema": {"type": "integer", "default": 1}},
                    {"name": "search", "in": "query", "schema": {"type": "string"}}
                ],
                "responses": {"200": {"description": "Sujets", "content": {"application/json": {"schema": {
                    "type": "array", "items": {"$ref": "#/components/schemas/Subject"}
                }}}}}
            },
            "post": {
                "tags": ["Sujets"], "summary": "Créer un sujet manuellement (titre + contenu + barème saisis)",
                "requestBody": {"required": True, "content": {"application/json": {"schema": {
                    "type": "object", "required": ["title", "content"],
                    "properties": {
                        "title":   {"type": "string"},
                        "content": {"type": "string"},
                        "rubric":  {"type": "string"},
                        "ec_id":   {"type": "integer"}
                    }
                }}}},
                "responses": {
                    "201": {"description": "Sujet créé", "content": {"application/json": {"schema": {
                        "type": "object", "properties": {"success": {"type": "boolean"}, "subject": {"$ref": "#/components/schemas/Subject"}}
                    }}}},
                    "403": {"$ref": "#/components/responses/Forbidden"},
                    "422": {"description": "Validation échouée (titre/contenu manquant)"}
                }
            }
        },
        "/api/subjects/{subject_id}": {
            "get": {
                "tags": ["Sujets"], "summary": "Détail d'un sujet",
                "parameters": [{"name": "subject_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
                "responses": {
                    "200": {"description": "Sujet", "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Subject"}}}},
                    "404": {"$ref": "#/components/responses/NotFound"}
                }
            },
            "put": {
                "tags": ["Sujets"], "summary": "Éditer un sujet déjà validé (titre/contenu/barème)",
                "description": "Bloqué si un examen lié est déjà actif/clôturé ou a reçu des tentatives.",
                "parameters": [{"name": "subject_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
                "requestBody": {"content": {"application/json": {"schema": {
                    "type": "object",
                    "properties": {
                        "title":   {"type": "string"},
                        "content": {"type": "string"},
                        "rubric":  {"type": "string"}
                    }
                }}}},
                "responses": {
                    "200": {"description": "Sujet mis à jour", "content": {"application/json": {"schema": {
                        "type": "object", "properties": {"success": {"type": "boolean"}, "subject": {"$ref": "#/components/schemas/Subject"}}
                    }}}},
                    "403": {"$ref": "#/components/responses/Forbidden"},
                    "404": {"$ref": "#/components/responses/NotFound"}
                }
            },
            "delete": {
                "tags": ["Sujets"], "summary": "Supprimer un sujet (admin/prof propriétaire)",
                "parameters": [{"name": "subject_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
                "responses": {"200": {"description": "Supprimé"}, "403": {"$ref": "#/components/responses/Forbidden"}}
            }
        },
        "/api/subjects/upload": {"post": {
            "tags": ["Sujets"],
            "summary": "Uploader un ou plusieurs fichiers pour créer un sujet",
            "description": "Envoie un ou plusieurs PDF/DOCX/TXT via le champ répété `files`. Chaque fichier est extrait séparément puis concaténé avec un séparateur `--- Fichier: <nom> ---` avant d'être soumis à l'IA (utile pour un cours réparti en plusieurs documents : poly + TD + annales). L'IA génère automatiquement le barème. Support OCR pour les PDF CIDFont illisibles. **Formules des PDF (exposants, indices, fractions, sommes à bornes, racines)** : lues par la GÉOMÉTRIE du PDF (police, taille, ligne de base, traits de fraction et de racine) et écrites en LaTeX `\\( … \\)`, sans IA donc sans rien inventer ; un PDF de maths n'est jamais refusé. Une ligne dont un caractère ne peut pas être placé avec certitude est recopiée en image fidèle (`[IMAGE:cei_pdf_pP_N.png]` rattaché au sujet, la ligne devient « (voir l'image) »), jamais devinée. **Épreuve structurée** : un document découpé en parties numérotées en chiffres romains avec leurs points (« I. Questionnaire à choix multiples (5 points) », « II. Vrai ou faux », « III. Exercice d'association », « IV. Exercice de tri », « V. Cas pratique ») est converti automatiquement en balises CEI avec une numérotation unique : [QCM], [VF], [ASSOCIATION] (propositions en trop admises), [TRI] (classement en catégories), [OUVERT] précédé d'un bloc [DESCRIPTION] (les faits). Autres types reconnus par balise dans le titre de la question : [ORDRE], [TROUS], [COURT], [NUMERIQUE], [CLOZE] (champs {1} {2} imbriqués dans un texte), [CALCULEE] (calcul dont les variables sont tirées au hasard par étudiant), [ZONES] (placer des étiquettes sur une image). Si le corrigé suit la même structure que l'épreuve (parties « I. … (5 points, …) »), le barème est écrit DIRECTEMENT depuis lui, sans IA (`rubric_source` = « corrigé ») ; sinon l'IA le lit (`corrige_warnings` liste les points à vérifier). **Corrigé** : un fichier dont le nom contient « corrigé », « correction », « barème » ou « solution » n'est PAS ajouté au sujet (donc jamais visible des étudiants) : il sert uniquement à écrire les clés du barème. La réponse contient `normalization` (bilan de la conversion : nombre de questions par type, avertissements) et `has_corrige`. Fichiers Word : le format réel (.doc binaire legacy pré-2007 vs .docx OOXML moderne) est détecté par signature d'octets, pas seulement par l'extension déclarée — un .doc legacy est extrait via `catdoc` (python-docx ne le lit pas). **PDF scanné** (sans couche texte) dont les questions sont reconnues (`services/scan_math_reader`) : AUCUN texte lu par OCR n'est affiché. Chaque question, et le préambule, devient « Question N. (voir l'image) » + `[IMAGE:cei_scan_pP_N.png]` (l'image du scan lui-même, rattachée au sujet : exacte par construction) ; seuls le numéro, les lettres A. B. C.… (comptées sur la géométrie de la page, jamais moins que la majorité du document) et la réponse notée dans la marge (« Réponse : D, E », effacée des images, lue à part, retenue seulement si deux lectures concordent) sont écrits. Le texte OCR de chaque zone est conservé dans `ai_analysis` du média (donnée interne). Le type [QCM_MULTI] écrit par le lecteur est respecté par le détecteur de type, et la consigne du préambule (points par question, « tout ou rien ») est relue trois fois sur l'image, retenue seulement si deux lectures donnent les mêmes règles, et ne sert qu'au barème (jamais affichée). Un scan sans questions numérotées reste lu par l'OCR habituel.",
            "requestBody": {"required": True, "content": {"multipart/form-data": {"schema": {
                "type": "object", "required": ["files"],
                "properties": {
                    "files": {"type": "array", "items": {"type": "string", "format": "binary"}, "description": "Un ou plusieurs fichiers PDF/DOCX/TXT (champ répété)"},
                    "ec_id": {"type": "integer"},
                    "title": {"type": "string"},
                    "rubric_mode": {"type": "string", "enum": ["ai", "manual"], "description": "'ai' = barème généré par l'IA (défaut), 'manual' = squelette vierge à compléter"},
                    "progress_id": {"type": "string", "description": "Identifiant libre (8-64 caractères : lettres, chiffres, _ et -) choisi par le client pour suivre l'avancement réel via GET /api/subjects/upload-progress/{progress_id}. Facultatif."},
                    "total_points": {"type": "integer", "description": "Barème total souhaité (1-200, défaut 20). Quand le barème est rédigé par l'IA et que le document ne donne pas lui-même ses points, la somme est ramenée EXACTEMENT à ce total (mêmes proportions, pas de 0,25) ; `detection.points_note` l'indique. Les points écrits dans le document ou dans un corrigé officiel ne sont jamais modifiés. Les bonnes réponses écrites dans le document (« Réponse attendue : B ») font foi sur le barème de l'IA ; les autres sont relues une seconde fois (`detection.warnings` : « à relire »). `detection.warnings` reprend aussi le contrôle complet du sujet (erreurs et avertissements)."}
                }
            }}}},
            "responses": {
                "201": {"description": "Sujet créé avec barème IA"},
                "400": {"description": "Aucun fichier fourni, type non autorisé, ou contenu illisible"}
            }
        }},

        "/api/subjects/upload-progress/{progress_id}": {"get": {
            "tags": ["Sujets"],
            "summary": "Avancement réel de ma création de sujet en cours",
            "description": "Renvoie `{stage, done, total}` : stage = `extract` | `analyse` | `rubric` (done/total = lot de barème n sur N : un long sujet sans corrigé est rédigé par lots de 8 questions, en parallèle) | `finalize`. `{stage: null}` si rien (trop tôt, terminé, Redis indisponible). Ne renvoie que les données de l'utilisateur connecté. Interrogé toutes les 2 s par l'écran de création.",
            "parameters": [{"name": "progress_id", "in": "path", "required": True, "schema": {"type": "string"}}],
            "responses": {"200": {"description": "Avancement ou {stage: null}"}}
        }},

        # ══════════════════════════════════════════════════════════════════════
        # COPIES
        # ══════════════════════════════════════════════════════════════════════

        "/api/papers/correct": {"post": {
            "tags": ["Copies"],
            "summary": "Corriger une copie par IA (alias de /api/papers/upload)",
            "description": "Alias identique à `POST /api/papers/upload` — même fonction, même comportement. L'IA détecte le domaine et corrige selon le barème du sujet.",
            "requestBody": {"required": True, "content": {"multipart/form-data": {"schema": {
                "type": "object", "required": ["file","subject_id"],
                "properties": {
                    "file":         {"type": "string", "format": "binary"},
                    "subject_id":   {"type": "integer"},
                    "student_id":   {"type": "integer"},
                    "student_name": {"type": "string"}
                }
            }}}},
            "responses": {
                "200": {"description": "Copie corrigée", "content": {"application/json": {"schema": {
                    "type": "object",
                    "properties": {
                        "score":    {"type": "number", "example": 14.5},
                        "feedback": {"type": "string"},
                        "paper_id": {"type": "integer"}
                    }
                }}}},
                "400": {"description": "Fichier ou subject_id manquant"},
                "403": {"description": "Le professeur ne peut corriger que ses propres sujets"},
                "404": {"$ref": "#/components/responses/NotFound"}
            }
        }},
        "/api/papers/upload": {"post": {
            "tags": ["Copies"],
            "summary": "Uploader et corriger une copie par IA",
            "description": "L'IA détecte le domaine (droit, médecine, maths...) et corrige selon le barème du sujet.",
            "requestBody": {"required": True, "content": {"multipart/form-data": {"schema": {
                "type": "object", "required": ["file","subject_id"],
                "properties": {
                    "file":         {"type": "string", "format": "binary"},
                    "subject_id":   {"type": "integer"},
                    "student_id":   {"type": "integer"},
                    "student_name": {"type": "string"}
                }
            }}}},
            "responses": {
                "200": {"description": "Copie corrigée", "content": {"application/json": {"schema": {
                    "type": "object",
                    "properties": {
                        "score":    {"type": "number", "example": 14.5},
                        "feedback": {"type": "string"},
                        "paper_id": {"type": "integer"}
                    }
                }}}}
            }
        }},
        "/api/papers/upload-batch": {"post": {
            "tags": ["Copies"],
            "summary": "Correction en masse de plusieurs copies",
            "description": "Corrige plusieurs fichiers en une requête. Le nom de l'étudiant est extrait du contenu du fichier automatiquement.",
            "requestBody": {"required": True, "content": {"multipart/form-data": {"schema": {
                "type": "object", "required": ["files","subject_id"],
                "properties": {
                    "files":      {"type": "array", "items": {"type": "string", "format": "binary"}},
                    "subject_id": {"type": "integer"}
                }
            }}}},
            "responses": {
                "200": {"description": "Résultats par fichier", "content": {"application/json": {"schema": {
                    "type": "object",
                    "properties": {
                        "results":       {"type": "array", "items": {"type": "object"}},
                        "errors":        {"type": "array", "items": {"type": "string"}},
                        "success_count": {"type": "integer"},
                        "error_count":   {"type": "integer"}
                    }
                }}}}
            }
        }},
        "/api/papers/subject/{subject_id}": {"get": {
            "tags": ["Copies"], "summary": "Copies corrigées pour un sujet",
            "parameters": [{"name": "subject_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Copies", "content": {"application/json": {"schema": {
                "type": "array", "items": {"$ref": "#/components/schemas/StudentPaper"}
            }}}}}
        }},
        "/api/papers/detail/{paper_id}": {"get": {
            "tags": ["Copies"], "summary": "Détail d'une copie corrigée",
            "parameters": [{"name": "paper_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {
                "200": {"description": "Copie avec feedback complet"},
                "404": {"$ref": "#/components/responses/NotFound"}
            }
        }},
        "/api/papers/{paper_id}/publish": {"put": {
            "tags": ["Copies"],
            "summary": "Publier / dépublier la note d'une copie à l'étudiant",
            "description": "Tant que non publiée, le prof/admin voit toujours la note (correction/gestion) mais l'étudiant reçoit score=null (symétrie avec OnlineExam.results_published).",
            "parameters": [{"name": "paper_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "requestBody": {"content": {"application/json": {"schema": {
                "type": "object", "properties": {"published": {"type": "boolean", "default": True}}
            }}}},
            "responses": {"200": {"description": "Statut de publication mis à jour"}, "404": {"$ref": "#/components/responses/NotFound"}}
        }},
        "/api/papers/publish-bulk": {"put": {
            "tags": ["Copies"],
            "summary": "Publier plusieurs copies d'un coup (après correction en lot)",
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["paper_ids"],
                "properties": {"paper_ids": {"type": "array", "items": {"type": "integer"}}}
            }}}},
            "responses": {"200": {"description": "Copies publiées", "content": {"application/json": {"schema": {
                "type": "object", "properties": {"success": {"type": "boolean"}, "published_count": {"type": "integer"}}
            }}}}}
        }},
        "/api/statistics/{subject_id}": {"get": {
            "tags": ["Copies"], "summary": "Statistiques d'un sujet (moyenne, médiane, distribution)",
            "parameters": [{"name": "subject_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {
                "200": {"description": "Statistiques", "content": {"application/json": {"schema": {
                    "type": "object",
                    "properties": {
                        "subject_id":    {"type": "integer"},
                        "subject_title": {"type": "string"},
                        "totalStudents": {"type": "integer"},
                        "averageScore":  {"type": "number"},
                        "medianScore":   {"type": "number"},
                        "minScore":      {"type": "number"},
                        "maxScore":      {"type": "number"},
                        "stdDeviation":  {"type": "number"},
                        "passRate":      {"type": "number", "description": "Taux de réussite (note ≥ 10)"},
                        "scoreDistribution": {
                            "type": "object",
                            "description": "Distribution des notes par tranche",
                            "properties": {
                                "0-5":   {"type": "integer"},
                                "5-10":  {"type": "integer"},
                                "10-15": {"type": "integer"},
                                "15-20": {"type": "integer"}
                            }
                        },
                        "papers": {"type": "array", "items": {"$ref": "#/components/schemas/StudentPaper"}}
                    }
                }}}}
            }
        }},
        "/api/statistics/bulk": {"get": {
            "tags": ["Copies"], "summary": "Statistiques de plusieurs sujets en un seul appel",
            "description": "Audit montée en charge (29/08) : la page Résultats professeur appelait `GET /api/statistics/{subject_id}` une fois par sujet (parallèle côté client mais toujours N requêtes/N connexions DB). Ce endpoint fait le même calcul groupé — une seule requête DB par table (copies/examens/tentatives) au lieu d'une par sujet — puis répartit en mémoire ; le résultat par sujet est identique à un appel individuel.",
            "parameters": [{"name": "subject_ids", "in": "query", "required": True, "schema": {"type": "string"}, "description": "Liste d'IDs séparés par des virgules, ex: `1,2,3`", "example": "12,13,14"}],
            "responses": {
                "200": {"description": "Statistiques par sujet, clé = subject_id (chaîne)", "content": {"application/json": {"schema": {
                    "type": "object",
                    "description": "Chaque valeur a exactement la forme de la réponse de GET /api/statistics/{subject_id}",
                    "additionalProperties": {"type": "object"}
                }}}},
                "400": {"description": "subject_ids manquant ou invalide"}
            }
        }},

        # ══════════════════════════════════════════════════════════════════════
        # EXAMENS EN LIGNE
        # ══════════════════════════════════════════════════════════════════════

        "/api/online_exams": {
            "get": {
                "tags": ["Examens en ligne"], "summary": "Liste des examens en ligne",
                "parameters": [
                    {"name": "status", "in": "query", "schema": {"type": "string", "enum": ["draft","active","closed","archived"]}},
                    {"name": "page",   "in": "query", "schema": {"type": "integer"}}
                ],
                "responses": {"200": {"description": "Examens", "content": {"application/json": {"schema": {
                    "type": "array", "items": {"$ref": "#/components/schemas/OnlineExam"}
                }}}}}
            },
            "post": {
                "tags": ["Examens en ligne"], "summary": "Créer un examen en ligne",
                "description": "Les groupes de surveillance de l'EC sont affectés automatiquement. `proctor_conflicts` (liste, peut être vide) : groupes de cet examen déjà pris sur ce créneau par un autre examen (repos minimum du groupe) — l'examen est créé quand même, il faut rattacher un autre groupe. Même champ dans `exam` après une modification (PUT). `subject_warnings` (liste, peut être vide) : défauts restants du sujet (question non lue, bonne réponse absente du barème…) — jamais un refus : l'examen est créé, le sujet doit être rendu juste à l'import (voir ci-dessous la lecture des formules des PDF).",
                "requestBody": {"required": True, "content": {"application/json": {"schema": {
                    "type": "object", "required": ["title","subject_id"],
                    "properties": {
                        "title":               {"type": "string", "example": "Examen Final L3"},
                        "subject_id":          {"type": "integer"},
                        "start_time":          {"type": "string", "format": "date-time"},
                        "end_time":            {"type": "string", "format": "date-time"},
                        "instructions":        {"type": "string"},
                        "max_tab_switches":    {"type": "integer", "default": 2, "description": "Nb de changements d'onglet avant exclusion"},
                        "enable_copy_paste":   {"type": "boolean", "default": False, "description": "Autoriser copier-coller"},
                        "enable_right_click":  {"type": "boolean", "default": False, "description": "Autoriser clic droit"},
                        "randomize_questions": {"type": "boolean", "default": False, "description": "Mélanger les questions"},
                        "max_no_face_count":   {"type": "integer", "default": 10, "description": "Nb de détections sans visage avant seuil"},
                        "ban_on_devtools":     {"type": "boolean", "default": True, "description": "Détecter l'ouverture des outils développeur"},
                        "auto_ban_enabled":    {"type": "boolean", "default": False, "description": "Si false (défaut), un seuil atteint (onglets/visage/devtools) envoie une alerte (agent autonome + notification) au lieu d'exclure automatiquement l'étudiant — décision manuelle requise."},
                        "enable_file_download": {"type": "boolean", "default": False, "description": "Autoriser le téléchargement des fichiers du sujet (images/vidéos/audios) — si false, bloque notamment le bouton de téléchargement natif des lecteurs vidéo/audio, indépendamment du clic droit"},
                        "enable_calculator":   {"type": "boolean", "default": False, "description": "Active une calculatrice scientifique intégrée à la page de composition (aucun appel réseau) — évite le recours à une calculatrice physique ou un téléphone, non vérifiables par le surveillant"},
                        "enable_scratchpad":   {"type": "boolean", "default": False, "description": "Active un brouillon intégré (zone de texte avec symboles mathématiques + dessin libre) à la page de composition, à la place de la feuille de brouillon papier. Privé : le contenu reste sur l'appareil de l'étudiant (rechargement de page toléré), n'est jamais envoyé au serveur, noté ni visible de l'enseignant, et est effacé à la remise"},
                        "enable_rich_answers": {"type": "boolean", "default": True, "description": "Éditeur à mise en forme pour les questions ouvertes (gras, italique, souligné, listes, tableaux). Activé par défaut à la création ; les examens existants gardent la zone de texte simple."},
                        "allow_secondary_camera": {"type": "boolean", "default": False, "description": "Autorise l'étudiant à coupler son smartphone comme caméra secondaire (angle latéral, QR code depuis la page d'examen) — voir POST /api/exam_attempts/{id}/phone_camera/pair"},
                        "require_biometric":   {"type": "boolean", "default": False, "description": "Exige une vérification d'identité par reconnaissance faciale avant l'accès à cet examen — opt-in par examen, décoché par défaut"},
                        "run_environment_scan": {"type": "boolean", "default": False, "description": "Exige un scan de l'environnement (webcam, ~8s, vérifie l'absence d'une autre personne) avant que l'étudiant puisse composer — opt-in par examen, décoché par défaut"},
                        "auto_correct":        {"type": "boolean", "default": False, "description": "Correction IA automatique dès qu'un étudiant soumet sa copie"},
                        "scheduled_correction_at": {"type": "string", "format": "date-time", "nullable": True, "description": "Heure précise (optionnelle) à laquelle corriger EN BLOC toutes les copies soumises et pas encore corrigées de cet examen — indépendant de `auto_correct`. Déclenché par l'agent autonome (voir /api/agent/due_corrections), jamais deux fois pour le même examen."}
                    }
                }}}},
                "responses": {"201": {"description": "Examen créé", "content": {"application/json": {"schema": {"$ref": "#/components/schemas/OnlineExam"}}}}}
            }
        },
        "/api/online_exams/{exam_id}/details": {"get": {
            "tags": ["Examens en ligne"], "summary": "Détail complet d'un examen",
            "description": "Étudiant : 403 `not_enrolled` s'il n'est pas inscrit à l'UE de l'EC du sujet (sauf copie existante, ou rattachement à une vague).",
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Examen + stats + tentatives"}, "404": {"$ref": "#/components/responses/NotFound"}}
        }},
        "/api/online_exams/{exam_id}": {"delete": {
            "tags": ["Examens en ligne"], "summary": "Supprimer un examen (admin/prof propriétaire)",
            "description": "Impossible de supprimer un examen actif avec des tentatives en cours.",
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Supprimé"}, "400": {"description": "Examen actif avec tentatives"}}
        }},
        "/api/online_exams/{exam_id}/activate": {"post": {
            "tags": ["Examens en ligne"], "summary": "Activer un examen (le rendre accessible)",
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Examen activé"}, "400": {"description": "Déjà actif ou clôturé"}}
        }},
        "/api/online_exams/{exam_id}/close": {"post": {
            "tags": ["Examens en ligne"], "summary": "Clôturer un examen",
            "description": "Soumet automatiquement toutes les copies en cours.",
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Clôturé"}}
        }},
        "/api/online_exams/{exam_id}/start": {"post": {
            "tags": ["Examens en ligne"], "summary": "Démarrer ou reprendre une tentative (étudiant)",
            "description": (
                "**Inscription requise** : un étudiant non inscrit à l'UE de l'EC du sujet reçoit 403 `not_enrolled` (aucune copie créée), "
                "même avec le lien direct ; exceptions : copie déjà existante, rattachement à une vague. "
                "`GET /api/online_exams` ne liste que les examens accessibles à l'étudiant. "
                "Premier démarrage : `access_code` non requis. Reprise d'une tentative déjà IN_PROGRESS (l'étudiant a quitté "
                "puis revient) : `access_code` devient obligatoire. Le code est désormais **persistant et self-service** — "
                "généré automatiquement au premier besoin (valable jusqu'à `end_time` de l'examen, réutilisable à chaque "
                "reprise, plus de code à usage unique ni d'appel obligatoire à un surveillant). Il est renvoyé directement "
                "dans le champ `code` des réponses 403 `code_required`/`code_invalid` — le frontend l'affiche à l'étudiant "
                "avec un bouton copier. Chaque reprise réussie déclenche une notification (bip + toast) au surveillant/"
                "superviseur assigné via /api/exam_attempts/{attempt_id}/heartbeat et notify_user, qui peut ensuite "
                "librement décider d'appeler l'étudiant (voir /api/exam_attempts/{attempt_id}/call_request), sans que "
                "cela bloque la reprise. "
                "**Une seule tentative par étudiant et par examen**, garantie par un index unique en base "
                "(`uq_exam_attempts_exam_student`, 13/11/2026). Deux démarrages simultanés (double clic, deux onglets) : le second "
                "reçoit la tentative IN_PROGRESS que le premier vient de créer (200, sans `continuing`), ou 409 si elle est déjà terminée."
            ),
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "requestBody": {"content": {"application/json": {"schema": {
                "type": "object",
                "properties": {
                    "access_code": {"type": "string", "example": "483920", "description": "Requis uniquement pour reprendre une tentative déjà en cours ; réutilisable (non consommé)"}
                }
            }}}},
            "responses": {
                "200": {"description": "Tentative démarrée ou reprise", "content": {"application/json": {"schema": {
                    "type": "object",
                    "properties": {
                        "success":    {"type": "boolean"},
                        "attempt":    {"$ref": "#/components/schemas/ExamAttempt"},
                        "continuing": {"type": "boolean", "description": "True si une tentative en cours a été reprise"}
                    }
                }}}},
                "201": {"description": "Nouvelle tentative créée (premier démarrage)"},
                "400": {"description": "Examen non disponible (hors plage horaire, non activé) ou déjà soumis"},
                "403": {"description": "code_required=true (code manquant/invalide) — la réponse inclut `code` (le code self-service valide) pour que le frontend l'affiche directement"},
                "409": {"description": "Une tentative existe déjà pour cet examen et elle est terminée (course entre deux démarrages simultanés)"}
            }
        }},
        "/api/online_exams/{exam_id}/attempts": {"get": {
            "tags": ["Examens en ligne"], "summary": "Toutes les tentatives d'un examen (prof/admin)",
            "description": "Réponse paginée `{attempts, total, page, limit, total_pages, needs_correction_count, participants_count}`. Seules les copies réelles sont listées : une tentative jamais affichée à l'étudiant (et sans réponse) n'apparaît pas.",
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Tentatives", "content": {"application/json": {"schema": {
                "type": "array", "items": {"$ref": "#/components/schemas/ExamAttempt"}
            }}}}}
        }},
        "/api/online_exams/{exam_id}/incidents": {"get": {
            "tags": ["Examens en ligne"],
            "summary": "Incidents et logs de surveillance d'un examen",
            "description": "Retourne tous les événements suspects (tab switch, visage absent...) avec statistiques.",
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {
                "200": {"description": "Incidents + statistiques", "content": {"application/json": {"schema": {
                    "type": "object",
                    "properties": {
                        "incidents": {"type": "array", "items": {"$ref": "#/components/schemas/ExamIncident"}},
                        "statistics": {
                            "type": "object",
                            "properties": {
                                "total_incidents": {"type": "integer"},
                                "tab_switches":    {"type": "integer"},
                                "banned_students": {"type": "integer"}
                            }
                        }
                    }
                }}}}
            }
        }},
        "/api/exam_attempts/{attempt_id}/save": {"post": {
            "tags": ["Examens en ligne"], "summary": "Sauvegarder une réponse en cours",
            "description": "Corps : {answers: <JSON texte {pq_<n>: texte}>}. Réponses à mise en forme (examens avec enable_rich_answers) : la version HTML est envoyée "
                           "sous la clé « pq_<n>__rich » (sous-questions : « pq_<n>_<lettre>__rich »). Le serveur l'assainit par liste fermée de balises "
                           "(p, br, strong, em, u, s, sub, sup, code, ul, ol, li, table, thead, tbody, tr, th, td ; aucun attribut hormis colspan/rowspan bornés ; "
                           "script, style, liens et images supprimés) et RECALCULE le texte brut « pq_<n> » à partir d'elle (tableaux → lignes « | a | b | »). "
                           "Un tableau sans aucun texte n'est pas une réponse. Limites : 60 000 caractères de HTML, 60 lignes, 12 colonnes par réponse. Formules : <span data-latex=\"…\"> (seul span admis, LaTeX régénéré côté serveur, 500 caractères, 200 formules max) ; "
                           "dans le texte brut elles apparaissent sous la forme \\(…\\). Zone de repli (sans questions détaillées) : clés « answer » / « answer__rich ».",
            "parameters": [{"name": "attempt_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "requestBody": {"content": {"application/json": {"schema": {
                "type": "object",
                "properties": {"answers": {"type": "string", "description": "JSON texte des réponses (voir description)"}, "content": {"type": "string"}}
            }}}},
            "responses": {"200": {"description": "Sauvegardé"}}
        }},
        "/api/exam-client/challenge": {"get": {
            "tags": ["Application CEI Examen"], "summary": "Défi à faire signer par l'application CEI Examen",
            "description": "Étudiant connecté. Retourne un nonce à usage unique (5 min) que le client signe avec le secret embarqué.",
            "responses": {"200": {"description": "{nonce, user_id}"}}
        }},
        "/api/exam-client/verify": {"post": {
            "tags": ["Application CEI Examen"], "summary": "Vérifie la signature du client officiel pour un examen",
            "description": "Corps : {exam_id, nonce, sig, version, platform, vm, remote, displays, usb_storage}. `displays` ≥ 2 (second écran, projection, HDMI/VGA…) ou `usb_storage` ≥ 1 (clé / disque USB) : refusé (403 `client_ports`) jusqu'à ce que ce soit débranché. `remote` (session de bureau à distance détectée) est refusé (403 `client_remote`) ; `vm` est refusé (403 `client_vm_refused`) si l'examen interdit les machines virtuelles (`client_block_vm`). L'en-tête User-Agent doit contenir `CEIExamClient/<version>`. Signature = HMAC-SHA256(secret, `nonce|user_id|version|platform`). Ouvre la porte « application » 14 h pour cet examen (exigée au démarrage et à la reprise si `require_client`).",
            "responses": {"200": {"description": "{ok, version, vm}"}, "400": {"description": "Défi expiré ou déjà utilisé"}, "403": {"description": "Pas le client officiel / signature invalide"}, "426": {"description": "Version trop ancienne"}, "503": {"description": "Secret non configuré sur le serveur"}}
        }},
        "/api/exam_attempts/{attempt_id}/client_exit_code": {"post": {
            "tags": ["Application CEI Examen"], "summary": "Générer un code de sortie d'urgence pour un étudiant (personnel)",
            "description": "Même périmètre que l'envoi d'un avertissement : le surveillant pour ses étudiants affectés, l'enseignant pour ses examens, administrateur et responsable d'examen. Code ALÉATOIRE à 8 chiffres, propre à CET étudiant et CET examen, valable 15 minutes, à usage unique (un nouveau code remplace l'ancien). Seule une empreinte est conservée (Redis). La génération est journalisée (`client_exit_code_issued`). 409 si la copie n'est plus en cours, 503 si Redis est indisponible.",
            "responses": {"200": {"description": "{code: '1234-5678', expires_in: 900, student_name}"}, "403": {"description": "Rôle ou étudiant non autorisé"}, "409": {"description": "Copie non en cours"}, "503": {"description": "Service indisponible"}}
        }},
        "/api/exam-client/exit": {"post": {
            "tags": ["Application CEI Examen"], "summary": "Vérifier un code de sortie d'urgence (appelé par l'application)",
            "description": "Appelé par le client lui-même, jamais par la page : signature HMAC (secret embarqué) de `exit|exam_id|user_id|code|ts|version|platform`, horodatage à ±120 s, agent utilisateur CEIExamClient. Le serveur compare l'empreinte du code, le consomme (usage unique) et journalise `client_quit_code_used` ; chaque échec est journalisé (`client_quit_code_failed`). 5 essais ratés détruisent le code (429). Le personnel de l'examen est notifié de l'usage.",
            "requestBody": {"required": True, "content": {"application/json": {"schema": {"type": "object", "properties": {
                "exam_id": {"type": "integer"}, "user_id": {"type": "integer"}, "code": {"type": "string"}, "ts": {"type": "integer", "description": "millisecondes"},
                "version": {"type": "string"}, "platform": {"type": "string"}, "sig": {"type": "string"}}}}}},
            "responses": {"200": {"description": "{ok: true} : l'application peut se fermer"}, "403": {"description": "Signature, code ou délai invalide"}, "429": {"description": "Trop d'essais : code détruit"}}
        }},
        "/api/exam-client/releases": {"get": {
            "tags": ["Application CEI Examen"], "summary": "Versions téléchargeables de l'application (public)",
            "description": "`updates` : fichiers de mise à jour AUTOMATIQUE de l'application ({name, platform, arch, mode: nsis|appimage|mac-zip, size, sha256, sig}). `sig` = HMAC-SHA256(secret embarqué, `update|version|name|sha256`) calculée à la publication ; le poste vérifie somme et signature avant d'installer, et ne met jamais à jour pendant un examen.",
            "responses": {"200": {"description": "{version, files: [{name, platform, label, size, sha256, url}], updates: [...]}"}}
        }},
        "/api/tech_test/livekit_token": {"post": {
            "tags": ["Test technique"], "summary": "Jeton pour la salle PRIVÉE de test de l'étudiant",
            "description": "Salle `techtest-<id>`, identité `techtest-<id>`, valable 15 min, sans droit d'écoute (jamais la salle d'examen). L'étudiant y publie caméra, micro et écran pour le test.",
            "responses": {"200": {"description": "{ws_url, token}"}, "503": {"description": "LiveKit non configuré"}}
        }},
        "/api/tech_test/verify": {"post": {
            "tags": ["Test technique"], "summary": "Ce que le serveur vidéo REÇOIT réellement de l'étudiant",
            "description": "Interroge l'API d'administration du serveur vidéo (liste des participants de la salle de test). Le navigateur ne peut donc pas se déclarer « prêt » seul : une caméra non parvenue au serveur est détectée.",
            "responses": {"200": {"description": "{reachable, connected, camera, mic, screen, width, height}"}, "503": {"description": "Serveur vidéo injoignable"}}
        }},
        "/api/tech_test/result": {"post": {
            "tags": ["Test technique"], "summary": "Enregistrer le résultat du test technique (statut recalculé par le serveur)",
            "description": "Les relevés du navigateur (caméra, luminosité 0-255, micro, écran, débit, version de l'application) sont évalués côté serveur avec la vérification de diffusion de `/verify`. Statut : `ready`, `warn` (à surveiller) ou `not_ready`, avec la liste des problèmes (messages en français, niveau `bloquant` ou `attention`). Conservé 14 jours ; un test de plus de 24 h compte comme « ancien ».",
            "requestBody": {"content": {"application/json": {"schema": {"type": "object", "properties": {"checks": {"type": "object"}, "ua": {"type": "string"}}}}}},
            "responses": {"200": {"description": "{status, problems: [{code, niveau, message}]}"}}
        }},
        "/api/tech_test/me": {"get": {
            "tags": ["Test technique"], "summary": "Dernier test technique de l'étudiant connecté",
            "responses": {"200": {"description": "{status: ready|warn|not_ready|stale|never, record}"}}
        }},
        "/api/online_exams/{exam_id}/vitals": {"get": {
            "tags": ["Test technique"], "summary": "Santé de l'examen en cours (administrateur, responsable, enseignant, superviseur)",
            "description": "Indicateurs mesurés par la plateforme : étudiants bloqués à l'entrée (copie non affichée 3 min après « Démarrer »), délai d'entrée (médiane, 90e centile), hors ligne (sans signe de vie depuis 90 s), liaison vidéo dégradée, caméras sans image, application fermée de façon inattendue, demandes d'appel, part d'étudiants à risque élevé. `niveau` : ok | attention | critique, avec la liste des problèmes (message en français simple + conseil). Pas de verdict sous 10 étudiants en cours. Une tâche de fond lit ces mêmes indicateurs chaque minute et prévient les administrateurs d'un problème CRITIQUE (une fois par tranche de 10 minutes).",
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "{exam_id, computed_at, niveau, verdict, problems: [{code, niveau, message, conseil}], kpi: {…}}"}, "403": {"description": "Rôle ou examen non autorisé"}, "404": {"description": "Examen introuvable"}}
        }},
        "/api/online_exams/{exam_id}/readiness": {"get": {
            "tags": ["Test technique"], "summary": "Préparation des étudiants d'un examen (surveillant, enseignant, administrateur)",
            "description": "Étudiants inscrits à l'UE de l'examen (pour un surveillant : ceux qui lui sont affectés s'il y en a). `counts` : ready, warn, not_ready, stale, never. `students` : tous ceux qui ne sont pas prêts, non prêts d'abord, avec la cause (400 maximum).",
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "{total, counts, students: [{student_id, name, email, status, tested_at, problems}], truncated}"}, "403": {"description": "Accès refusé"}}
        }},
        "/api/exam-client/download/{name}": {"get": {
            "tags": ["Application CEI Examen"], "summary": "Télécharger un installateur ou un fichier de mise à jour listé (public)",
            "parameters": [{"name": "name", "in": "path", "required": True, "schema": {"type": "string"}}],
            "responses": {"200": {"description": "Fichier"}, "404": {"description": "Fichier introuvable"}}
        }},
        "/api/subjects/chat/files": {"post": {
            "tags": ["Sujets"], "summary": "Assistant de création : joindre des fichiers à la discussion",
            "description": "Lit chaque fichier (Word, PDF, texte), le convertit au format CEI (types détectés, grille de mots croisés, clés du corrigé) et le garde 2 h pour la conversation. Enseignant, administrateur, responsable d'examen.",
            "requestBody": {"content": {"multipart/form-data": {"schema": {"type": "object", "required": ["files"], "properties": {"files": {"type": "array", "items": {"type": "string", "format": "binary"}}}}}}},
            "responses": {"200": {"description": "{success, files: [{id, name, chars, corrige}]}"}, "403": {"description": "Accès non autorisé"}}
        }},
        "/api/subjects/chat": {"post": {
            "tags": ["Sujets"], "summary": "Assistant de création : un tour de discussion",
            "description": "L'enseignant dit ce qu'il veut (créer depuis un cours, reproduire un fichier tel quel, transformer, ajouter des questions…). Retourne la réponse et, si un sujet est produit, un brouillon {title, content, rubric, report{questions, by_type, ok, issues}}. Une reproduction fidèle ne passe pas par l'écriture de l'IA : le sujet reconnu par la plateforme et le barème du corrigé sont insérés tels quels.",
            "requestBody": {"content": {"application/json": {"schema": {"type": "object", "required": ["messages"], "properties": {
                "messages": {"type": "array", "items": {"type": "object", "properties": {"role": {"type": "string", "enum": ["user", "assistant"]}, "content": {"type": "string"}}}},
                "file_ids": {"type": "array", "items": {"type": "string"}}, "context": {"type": "string"},
                "draft": {"type": "object", "nullable": True, "properties": {"title": {"type": "string"}, "content": {"type": "string"}, "rubric": {"type": "string"}}}}}}}},
            "responses": {"200": {"description": "{success, reply, draft}"}, "400": {"description": "Message vide"}, "403": {"description": "Accès non autorisé"}}
        }},
        "/api/subjects/rescale_points": {"post": {
            "tags": ["Sujets"], "summary": "Ramener le barème d'un sujet sur un total de points (sans enregistrer)",
            "description": "Calcule le sujet et le barème avec une somme de points EXACTEMENT égale à `total_points` (20 par défaut), en gardant les proportions des points actuels (pas de 0,25) : titres de questions, critères, totaux de parties et ligne TOTAL suivent. Rien n'est enregistré : l'enseignant relit puis enregistre comme pour toute modification (bouton « Ramener sur 20 points » de l'éditeur de sujet). Réponse : `{content, rubric, total, previous_total, changed}`.",
            "requestBody": {"required": True, "content": {"application/json": {"schema": {"type": "object", "required": ["content", "rubric"],
                "properties": {"content": {"type": "string"}, "rubric": {"type": "string"}, "total_points": {"type": "number", "default": 20}}}}}},
            "responses": {"200": {"description": "Sujet et barème ajustés"}, "400": {"description": "Sujet ou barème vide, ou aucune question reconnue"}, "403": {"description": "Accès non autorisé"}}
        }},
        "/api/subjects/count-questions": {"post": {
            "tags": ["Sujets"], "summary": "Compter les questions d'un fichier (sans rien enregistrer)",
            "description": "Lit les fichiers (Word, PDF, texte), reconnaît le type de chaque question et retourne le nombre de questions notées (association de 5 notions = 5, grille de 5 mots = 5). `declared` = total annoncé par le document (« Total 25 questions »).",
            "requestBody": {"content": {"multipart/form-data": {"schema": {"type": "object", "required": ["files"], "properties": {"files": {"type": "array", "items": {"type": "string", "format": "binary"}}}}}}},
            "responses": {"200": {"description": "{success, questions, by_type, declared}"}, "400": {"description": "Aucun fichier"}}
        }},
        "/api/admin/online_exams/{exam_id}/settings": {"get": {
            "tags": ["Examens en ligne"], "summary": "Réglages d'un examen et ce qui est modifiable à son état",
            "description": "Retourne les valeurs actuelles de tous les réglages de création, l'état (draft/scheduled/active/closed), le nombre de copies commencées et `locked` : {réglage: raison} pour chaque réglage verrouillé. Planifié : tout est modifiable. En cours : sujet, début, pagination, ordre aléatoire, minuteur par page, vérification d'identité et scan de l'environnement sont verrouillés ; la fin ne peut qu'être repoussée. Terminé : tout est verrouillé.",
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "{success, status, attempts, by_waves, locked, values}"}, "403": {"description": "Accès non autorisé"}, "404": {"description": "Examen introuvable"}}
        }},
        "/api/exam_attempts/{attempt_id}/attachments": {"post": {
            "tags": ["Examens en ligne"], "summary": "Joindre un fichier à une réponse rédigée (question « Fichier : oui »)",
            "description": "Étudiant auteur, tentative en cours, avant l'échéance. 10 Mo maximum, 5 fichiers par question, formats : PDF, Word, Excel, PowerPoint, images, texte, code, ZIP. Retourne la clé à ranger dans la réponse `pq_<n>_files`.",
            "parameters": [{"name": "attempt_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "requestBody": {"content": {"multipart/form-data": {"schema": {"type": "object", "required": ["file", "num"], "properties": {
                "file": {"type": "string", "format": "binary"}, "num": {"type": "string", "description": "Numéro de la question"}}}}}},
            "responses": {"200": {"description": "{success, file: {key, name, size}}"}, "400": {"description": "Format, taille, échéance ou copie close"}}
        }},
        "/api/exam_attempts/{attempt_id}/attachments/download": {"get": {
            "tags": ["Examens en ligne"], "summary": "Télécharger un fichier joint à une copie",
            "description": "Étudiant auteur ou personnel de l'examen. Seul un fichier réellement rattaché à cette copie est servi. `json=1` renvoie {url} (lien temporaire) ou {local:true}.",
            "parameters": [{"name": "attempt_id", "in": "path", "required": True, "schema": {"type": "integer"}},
                           {"name": "key", "in": "query", "required": True, "schema": {"type": "string"}},
                           {"name": "json", "in": "query", "required": False, "schema": {"type": "string"}}],
            "responses": {"200": {"description": "Fichier ou {url}"}, "302": {"description": "Redirection vers le lien temporaire"}, "403": {"description": "Accès non autorisé"}, "404": {"description": "Fichier introuvable"}}
        }},
        "/api/exam_attempts/{attempt_id}/submit": {"post": {
            "tags": ["Examens en ligne"], "summary": "Soumettre définitivement la copie",
            "parameters": [{"name": "attempt_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "requestBody": {"content": {"application/json": {"schema": {
                "type": "object",
                "properties": {"content": {"type": "string"}}
            }}}},
            "responses": {"200": {"description": "Soumis"}, "400": {"description": "Déjà soumis"}}
        }},
        "/api/exam_attempts/{attempt_id}/subject": {"get": {
            "tags": ["Examens en ligne"],
            "summary": "Récupérer le sujet d'une tentative en cours (étudiant)",
            "description": "Retourne le contenu du sujet pour l'étudiant pendant l'examen. Accessible uniquement par l'étudiant propriétaire de la tentative.",
            "parameters": [{"name": "attempt_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {
                "200": {"description": "Contenu du sujet", "content": {"application/json": {"schema": {
                    "type": "object",
                    "properties": {
                        "subject_title":   {"type": "string"},
                        "subject_content": {"type": "string"},
                        "duration_minutes":{"type": "integer"},
                        "saved_content":   {"type": "string", "description": "Réponse sauvegardée précédemment"}
                    }
                }}}},
                "403": {"$ref": "#/components/responses/Forbidden"}
            }
        }},
        "/api/exam_attempts/{attempt_id}/log_activity": {"post": {
            "tags": ["Examens en ligne"],
            "summary": "Logger une activité suspecte (client étudiant)",
            "description": "Appelé automatiquement par le frontend lors d'un événement suspect. Incrémente le score de risque et peut déclencher un bannissement automatique. **Seuil atteint avec bannissement automatique désactivé (05/11)** : une seule alerte (tableau de bord + notification urgente `threshold_alert`) par copie et par 10 min (clé Redis `cei:threshold_alert:<copie>`) ; sans Redis, l'alerte part à chaque fois (seul filet).",
            "parameters": [{"name": "attempt_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["event_type"],
                "properties": {
                    "event_type": {
                        "type": "string",
                        "enum": ["tab_switch","devtools_attempt","no_face_detected","multiple_faces","copy_paste","fullscreen_exit","window_blur","tab_closed","gaze_away","head_turned","talking_detected","face_covered","suspect_object_detected","suspect_object_confirmed","sustained_audio_detected","multi_screen_detected","env_scan_completed","env_scan_person_detected","env_scan_unavailable","face_detection_unavailable","live_monitoring_unavailable"],
                        "description": "tab_switch/fullscreen_exit/window_blur/tab_closed comptent tous comme changement de contexte (tab_switches+1) | devtools_attempt +10pts | no_face_detected +5pts | multiple_faces +20pts. tab_closed est envoyé via fetch keepalive (survit à la fermeture brutale de l'onglet/navigateur, contrairement à un fetch normal qui serait annulé). Les événements gaze_away/head_turned/talking_detected/face_covered/suspect_object_detected/suspect_object_confirmed/sustained_audio_detected/multi_screen_detected et env_scan_* (scan environnement 360° avant le début de l'examen) sont envoyés en parallèle vers ce endpoint (journal d'audit, event_data en texte libre) ET vers /proctoring_event (incrémente le risk_score) — voir ce dernier pour le détail des pondérations, sauf env_scan_completed/env_scan_unavailable qui sont purement informatifs (jamais envoyés à /proctoring_event, jamais de pénalité)."
                    },
                    "event_data": {"type": "string", "description": "Données supplémentaires (JSON stringifié, optionnel)"}
                }
            }}}},
            "responses": {"200": {"description": "Activité loguée", "content": {"application/json": {"schema": {
                "type": "object",
                "properties": {
                    "success":        {"type": "boolean"},
                    "warnings_count": {"type": "integer"},
                    "tab_switches":   {"type": "integer"},
                    "no_face_count":  {"type": "integer"},
                    "banned":         {"type": "boolean"},
                    "ban_reason":     {"type": "string"}
                }
            }}}}}
        }},
        "/api/exam_attempts/{attempt_id}/seen": {"post": {
            "tags": ["Examens en ligne"],
            "summary": "L'étudiant a réellement sa copie sous les yeux (participant réel)",
            "description": (
                "Appelé UNE fois par la page d'examen de l'étudiant, quand les questions sont affichées (jamais en aperçu). "
                "Renseigne `ExamAttempt.exam_seen_at`. C'est ce signal — et non la création de la tentative (`POST /start`, avant "
                "l'étape caméra/micro) — qui fait d'un étudiant un participant : cartes d'examen (`attempts_count`), statistiques, "
                "historique, analytics, mails de clôture, rapport de sécurité et compteur « en cours » de la surveillance ne comptent que "
                "les tentatives vues. Idempotent (le premier instant est conservé). Secours côté serveur : le heartbeat et la première "
                "sauvegarde de réponses non vides renseignent aussi `exam_seen_at`. L'étudiant ne peut marquer que sa propre tentative. "
                "Une tentative jamais affichée (aucune réponse) n'est pas une copie : elle n'apparaît dans AUCUNE liste (tentatives, surveillance "
                "en direct, `my_students`, export de présence, historique étudiant), n'est jamais corrigée ni notée (jamais de 0/20), n'est pas comptée « à "
                "corriger ». À la reconnexion, le code de reprise reste exigé comme pour toute tentative. Pour les faire recomposer : `POST /makeups` (session de rattrapage à part)."
            ),
            "parameters": [{"name": "attempt_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Enregistré", "content": {"application/json": {"schema": {"type": "object", "properties": {
                "success": {"type": "boolean"}, "exam_seen": {"type": "boolean"}}}}}}, "404": {"description": "Tentative introuvable (ou d'un autre étudiant)"}}
        }},
        "/api/exam_attempts/{attempt_id}/heartbeat": {"post": {
            "tags": ["Examens en ligne"],
            "summary": "Signaler la présence de l'étudiant pendant l'examen (heartbeat)",
            "description": (
                "Appelé automatiquement par le frontend toutes les 20 secondes pendant que l'étudiant compose "
                "(voir enterExam() dans exam/[id]/page.tsx). Met à jour `ExamAttempt.last_seen_at`, utilisé par le "
                "dashboard surveillant pour afficher un badge « hors ligne depuis Xs » quand ce signal s'arrête "
                "(seuil 60s, voir /api/online_exams/{exam_id}/active_proctoring). "
                "Purement informatif : l'absence de heartbeat ne déclenche jamais de violation ni de pénalité sur "
                "le risk_score — une coupure réseau reste explicitement exclue du comptage de fraude."
            ),
            "parameters": [{"name": "attempt_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {
                "200": {"description": "Heartbeat enregistré", "content": {"application/json": {"schema": {
                    "type": "object", "properties": {"success": {"type": "boolean"}}
                }}}},
                "403": {"description": "La tentative n'appartient pas à l'utilisateur connecté"},
                "404": {"$ref": "#/components/responses/NotFound"}
            }
        }},
        "/api/exam_attempts/{attempt_id}/correct": {"post": {
            "tags": ["Examens en ligne"],
            "summary": "Corriger une copie par IA (prof/admin)",
            "description": "L'IA détecte le domaine disciplinaire et corrige selon le barème. Retourne note sur 20 et feedback détaillé.",
            "parameters": [{"name": "attempt_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {
                "200": {"description": "Copie corrigée", "content": {"application/json": {"schema": {
                    "type": "object",
                    "properties": {
                        "score":    {"type": "number", "example": 16.5},
                        "feedback": {"type": "string"}
                    }
                }}}}
            }
        }},
        "/api/exam_attempts/{attempt_id}/paginated": {"get": {
            "tags": ["Examens en ligne"],
            "summary": "Questions paginées et mélangées d'une tentative (étudiant)",
            "description": "Découpage en pages et ordre de mélange des questions (façon Moodle) calculés UNE FOIS côté serveur avec un mélange déterministe (seed = attempt_id) — stable pour un même étudiant à travers les rechargements de page, au lieu d'être recalculés à chaque montage du composant.",
            "parameters": [{"name": "attempt_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {
                "200": {"description": "Questions paginées", "content": {"application/json": {"schema": {
                    "type": "object",
                    "properties": {
                        "questions_per_page": {"type": "integer", "description": "0 = pagination désactivée (toutes les questions sur une page)"},
                        "p1_blocks": {"type": "array", "items": {"type": "object"}, "description": "Questions QCM/QCM_MULTI/VF/appariement (partie 1), mélangées si randomize_questions"},
                        "p2_items":  {"type": "array", "items": {"type": "object"}, "description": "Questions ouvertes/section/code (partie 2), jamais mélangées"},
                        "p1_pages":  {"type": "array", "items": {"type": "array", "items": {"type": "object"}}},
                        "p2_pages":  {"type": "array", "items": {"type": "array", "items": {"type": "object"}}}
                    }
                }}}},
                "404": {"$ref": "#/components/responses/NotFound"}
            }
        }},

        # ══════════════════════════════════════════════════════════════════════
        # PROCTORING
        # ══════════════════════════════════════════════════════════════════════

        "/api/online_exams/{exam_id}/active_proctoring": {"get": {
            "tags": ["Surveillant"],
            "summary": "Vue temps réel de tous les étudiants actifs (surveillant\/prof)",
            "description": "Retourne les tentatives en cours avec score de risque, incidents et statut. Les surveillants voient uniquement les étudiants qui leur sont assignés. Les professeurs voient tous les étudiants.",
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Étudiants actifs", "content": {"application/json": {"schema": {
                "type": "object",
                "properties": {
                    "attempts":     {"type": "array", "items": {"$ref": "#/components/schemas/ExamAttempt"}},
                    "exam_title":   {"type": "string"},
                    "active_count": {"type": "integer"}
                }
            }}}}}
        }},
        "/api/exam_attempts/{attempt_id}/proctoring_event": {"post": {
            "tags": ["Proctoring"],
            "summary": "Enregistrer un événement de surveillance (face_detector.js)",
            "description": "Appelé automatiquement par face_detector.js toutes les 2 secondes. Incrémente le score de risque.",
            "parameters": [{"name": "attempt_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["event_type"],
                "properties": {
                    "event_type": {
                        "type": "string",
                        "enum": ["no_face_detected","no_face_low_light","multiple_faces","tab_switch","camera_disabled","fullscreen_exit","tab_closed","whisper_detected","copy_attempt","paste_attempt","cut_attempt","mouse_left_window","pattern_gaze_talk_mouth","pattern_multi_face_audio","pattern_object_gaze_away","pattern_mouth_covered_audio","pattern_head_turned_talking","pattern_whisper_gaze","face_covered","identity_mismatch_sustained","gaze_away","head_turned","talking_detected","suspect_object_detected","suspect_object_confirmed","sustained_audio_detected","multi_screen_detected","env_scan_person_detected","face_detection_unavailable","live_monitoring_unavailable","liveness_suspect_static"],
                        "description": "no_face_detected +5pts | no_face_low_light +0pts (luminosité insuffisante/excessive détectée côté client — détection faciale jugée non fiable, signal informatif seulement, ne pénalise jamais l'étudiant) | multiple_faces +20pts | tab_switch +15pts | tab_closed +10pts (fermeture d'onglet/navigateur pendant l'examen — envoyé via fetch keepalive pour survivre à la fermeture brutale de la page) | whisper_detected +6pts (seuil audio bas, distinct de sustained_audio_detected) | copy_attempt/cut_attempt +8pts, paste_attempt +15pts (journalisés qu'ils soient bloqués ou autorisés) | mouse_left_window +0pts (signal faible, informatif) | face_covered +15pts (heuristique : bas du visage non exploitable par la détection) | gaze_away/head_turned +5pts, talking_detected +8pts (MediaPipe, 4 vérifications consécutives requises) | sustained_audio_detected +10pts | multi_screen_detected +20pts | env_scan_person_detected +30pts (scan environnement 360° avant le début de l'examen) | suspect_object_detected +12pts (un seul des deux modèles : soit EfficientDet-Lite2 seul — signal significatif mais sujet à confusion main/objet — soit YOLO26n seul via son propre tick indépendant, cadence 15s, 31/08 : comble les cas où EfficientDet ne détecte jamais l'objet, ex. angle/distance inhabituels ; voir champ yolo.status='independent' dans event_data) | suspect_object_confirmed +28pts (EfficientDet-Lite2 ET YOLO26n indépendamment d'accord sur la même catégorie — corroboration inter-modèles déclenchée une seule fois, sur l'image courante, quand EfficientDet atteint déjà son propre seuil ; voir cei-next/lib/yolo-detector.ts) | pattern_* : événements composites du moteur de corrélation comportementale (plusieurs signaux indépendants réunis dans une même fenêtre glissante de 10s, ex. regard détourné+parole+bouche en mouvement) — pondération +20 à +30pts, nettement plus fiable qu'un signal isolé | identity_mismatch_sustained +38pts (5 vérifications de reconnaissance faciale consécutives en échec, ~25s — correctif sécurité 27/08 : gèle la référence côté client et notifie immédiatement le surveillant, ne recapture plus jamais silencieusement ; voir POST .../identity_manual_verify pour la levée du signalement)"
                    }
                }
            }}}},
            "responses": {"200": {"description": "Événement enregistré", "content": {"application/json": {"schema": {
                "type": "object",
                "properties": {
                    "risk_score": {"type": "integer"},
                    "banned":     {"type": "boolean"}
                }
            }}}}}
        }},
        "/api/exam_attempts/{attempt_id}/camera_snapshot": {"post": {
            "tags": ["Proctoring"],
            "summary": "Envoyer un snapshot caméra (face_detector.js)",
            "description": (
                "Enregistre une photo horodatée de la caméra étudiant avec le résultat de la détection de visage.\n\n"
                "**Stockage** : l'image est uploadée vers MinIO (`S3_SNAPSHOTS_BUCKET=cei-snapshots`) "
                "sous la clé `snapshots/{exam_id}/{attempt_id}/{timestamp}.jpg`. "
                "La colonne `image_data` (base64 PostgreSQL) n'est plus utilisée pour les nouvelles entrées.\n\n"
                "**Réponse** : `stored: 's3'` si l'upload a réussi, `'none'` si `image_data` était absent."
            ),
            "parameters": [{"name": "attempt_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object",
                "properties": {
                    "image_data":    {"type": "string", "description": "Image base64 JPEG (data:image/jpeg;base64,... ou brut). Uploadée vers MinIO."},
                    "event_type":    {"type": "string", "enum": ["periodic", "face_missing", "multiple_faces"], "description": "Type d'événement"},
                    "face_detected": {"type": "boolean"},
                    "faces_count":   {"type": "integer"},
                    "confidence_score": {"type": "number"}
                }
            }}}},
            "responses": {"200": {"description": "Snapshot enregistré", "content": {"application/json": {"schema": {
                "type": "object",
                "properties": {
                    "success":     {"type": "boolean"},
                    "snapshot_id": {"type": "integer"},
                    "stored":      {"type": "string", "enum": ["s3", "none"], "description": "Destination du stockage"}
                }
            }}}}}
        }},
        "/api/exam_attempts/{attempt_id}/risk_status": {"get": {
            "tags": ["Surveillant"], "summary": "Score de risque et statut de bannissement (surveillant/prof)",
            "parameters": [{"name": "attempt_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Statut", "content": {"application/json": {"schema": {
                "type": "object",
                "properties": {
                    "risk_score":     {"type": "integer", "minimum": 0, "maximum": 100},
                    "entry_delay_s": {"type": "integer", "nullable": True, "description": "Attente (secondes) entre « Démarrer » et l'affichage de la copie : permet au surveillant de compenser le temps perdu par un temps supplémentaire (plafonné à 30 min dans l'interface)."},
                    "risk_breakdown": {"type": "array", "description": "Pourquoi ce score : points par catégorie (chacune plafonnée — les signaux faibles ne dépassent jamais 30 au total, un signal fort isolé n'atteint pas 60). Redis, 7 jours.", "items": {"type": "object", "properties": {"categorie": {"type": "string"}, "libelle": {"type": "string"}, "points": {"type": "integer"}, "plafond": {"type": "integer"}}}},
                    "warnings_count": {"type": "integer"},
                    "tab_switches":   {"type": "integer"},
                    "banned":         {"type": "boolean"},
                    "ban_reason":     {"type": "string"}
                }
            }}}}}
        }},
        "/api/exam_attempts/{attempt_id}/send_warning": {"post": {
            "tags": ["Surveillant"], "summary": "Envoyer un avertissement à un étudiant (surveillant/prof)",
            "parameters": [{"name": "attempt_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object",
                "properties": {
                    "message": {"type": "string", "example": "Votre visage n'est plus visible."},
                    "type":    {"type": "string", "enum": ["warning","message","private_call","end_call"], "default": "warning"},
                    "eid":     {"type": "string", "description": "Identifiant d'événement (8 à 40 caractères A-Z a-z 0-9 _ -), commun au canal direct et à cet appel : le même identifiant n'est jamais enregistré deux fois pour une tentative (réponse « duplicate »: true). Facultatif.", "example": "k3j9x0aq7m2p"}
                }
            }}}},
            "responses": {"200": {"description": "Avertissement envoyé (ou doublon ignoré : « duplicate »: true)"}}
        }},
        "/api/exam_attempts/{attempt_id}/proctor_ban": {"post": {
            "tags": ["Surveillant"], "summary": "Exclure définitivement un étudiant (surveillant/prof)",
            "parameters": [{"name": "attempt_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["reason"],
                "properties": {"reason": {"type": "string", "example": "Fraude avérée"}}
            }}}},
            "responses": {"200": {"description": "Étudiant exclu"}}
        }},
        "/api/exam_attempts/{attempt_id}/identity_manual_verify": {"post": {
            "tags": ["Surveillant"], "summary": "Trancher un signalement identity_mismatch_sustained (surveillant/prof)",
            "description": "Correctif sécurité 27/08 — remplace l'ancienne recapture automatique silencieuse après 5 échecs de reconnaissance faciale consécutifs. 'confirmed' débloque la reconnaissance côté étudiant (nouvelle référence recapturée explicitement) ; 'rejected' exclut directement la tentative (AttemptStatus.BANNED).",
            "parameters": [{"name": "attempt_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["verdict"],
                "properties": {"verdict": {"type": "string", "enum": ["confirmed", "rejected"]}}
            }}}},
            "responses": {
                "200": {"description": "Verdict enregistré", "content": {"application/json": {"schema": {
                    "type": "object", "properties": {"success": {"type": "boolean"}, "banned": {"type": "boolean"}}
                }}}},
                "400": {"description": "verdict manquant ou invalide"},
                "403": {"description": "Rôle non autorisé ou étudiant non affecté à ce surveillant"}
            }
        }},
        "/api/exam_attempts/{attempt_id}/pending_messages": {"get": {
            "tags": ["Proctoring"],
            "summary": "Messages en attente pour l'étudiant (polling côté étudiant)",
            "description": "L'interface étudiant appelle cet endpoint toutes les 5 secondes pour recevoir les avertissements du surveillant. Une « fin d'appel » (type end_call) antérieure à une sonnerie plus récente (appel rappelé entre-temps) n'est plus livrée : elle coupait le nouvel appel de l'étudiant (30/11/2026).",
            "parameters": [
                {"name": "attempt_id", "in": "path", "required": True, "schema": {"type": "integer"}},
                {"name": "since", "in": "query", "schema": {"type": "string", "format": "date-time"}, "description": "ISO datetime — retourne uniquement les messages après cette date"}
            ],
            "responses": {"200": {"description": "Messages non lus", "content": {"application/json": {"schema": {
                "type": "object",
                "properties": {
                    "messages":   {"type": "array", "items": {"type": "object"}},
                    "risk_score": {"type": "integer"},
                    "banned":     {"type": "boolean"}
                }
            }}}}}
        }},
        "/api/exam_attempts/{attempt_id}/student_message": {"post": {
            "tags": ["Surveillant"], "summary": "Envoyer un message (étudiant ↔ surveillant)",
            "parameters": [{"name": "attempt_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["message"],
                "properties": {
                    "message": {"type": "string", "example": "J'ai une question sur l'énoncé."},
                    "eid": {"type": "string", "description": "Identifiant d'événement (8 à 40 caractères A-Z a-z 0-9 _ -) : le navigateur renvoie seul un message dont la réponse s'est perdue ; un même identifiant n'est jamais enregistré deux fois (réponse « duplicate »: true). Facultatif.", "example": "k3j9x0aq7m2p"}
                }
            }}}},
            "responses": {"200": {"description": "Message envoyé (ou doublon ignoré : « duplicate »: true)"}}
        }},
        "/api/exam_attempts/{attempt_id}/code_info": {"get": {
            "tags": ["Examens"], "summary": "Questions de code avec tests automatiques : langage et tests VISIBLES (jamais les tests cachés)",
            "description": "Réservé à l'étudiant de la tentative. Le code s'exécute DANS SON NAVIGATEUR (WebAssembly, enceinte isolée sans réseau) : le serveur n'exécute jamais le code d'un étudiant. `runnable` est vrai pour Python et JavaScript ; Java / C / C++ / PHP restent lus par l'IA / le professeur.",
            "parameters": [{"name": "attempt_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "{questions: {numéro: {lang, runnable, tests: [{n, kind, input, expected}], hidden}}}"}, "404": {"description": "Tentative introuvable"}}
        }},
        "/api/exam_attempts/{attempt_id}/code_tests": {"get": {
            "tags": ["Correction"], "summary": "Tests de code d'une copie (TOUS, y compris les cachés) + réponse de l'étudiant — personnel seulement",
            "description": "Réservé aux professeurs de l'examen, au responsable d'examen et à l'administrateur. Chaque question rend le langage, les tests (visibles et cachés), le code de l'étudiant, son empreinte (`code_sha`) et le dernier résultat enregistré pour CETTE réponse (`saved`, null s'il est périmé ou absent).",
            "parameters": [{"name": "attempt_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "{attempt_id, questions: [{num, lang, runnable, all_or_nothing, code, code_sha, empty, tests, saved}]}"}, "403": {"description": "Accès non autorisé"}, "404": {"description": "Tentative non trouvée"}}
        }},
        "/api/exam_attempts/{attempt_id}/code_results": {"post": {
            "tags": ["Correction"], "summary": "Enregistre les sorties des tests de code exécutés dans le navigateur de l'enseignant ; recalcule le verdict et la note de la question",
            "description": "Le navigateur envoie, pour CHAQUE test, son statut (`ok`, `runtime_error`, `timeout`, `output`, `unavailable`) et la sortie obtenue : le serveur compare lui-même à la sortie attendue (comparaison tolérante) et ignore tout verdict annoncé par le client. 409 si la réponse de l'étudiant a changé depuis l'exécution (`code_sha` périmé) ; 400 si un test manque ou n'a pas pu être exécuté (jamais de note sur un résultat partiel). Si la copie est déjà corrigée question par question, la note de la question et le total sont mis à jour (l'enseignant peut ensuite les modifier).",
            "parameters": [{"name": "attempt_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "requestBody": {"required": True, "content": {"application/json": {"schema": {"type": "object", "required": ["num", "code_sha", "results"], "properties": {
                "num": {"type": "string", "example": "4"}, "code_sha": {"type": "string"},
                "results": {"type": "array", "items": {"type": "object", "properties": {"n": {"type": "integer"}, "status": {"type": "string", "example": "ok"}, "got": {"type": "string"}, "stderr": {"type": "string"}}}}}}}}},
            "responses": {"200": {"description": "{success, fraction, summary, detail, score, question_scores, feedback}"}, "400": {"description": "Exécution incomplète"}, "403": {"description": "Accès non autorisé"}, "404": {"description": "Question sans tests"}, "409": {"description": "La réponse a changé : relancer les tests"}}
        }},
        "/api/online_exams/{exam_id}/code_pending": {"get": {
            "tags": ["Correction"], "summary": "Copies de l'examen dont des questions de code n'ont pas encore de résultat de tests à jour",
            "description": "Alimente le bouton « Tester le code » de la page de correction : le navigateur de l'enseignant exécute les tests de chaque copie listée, l'une après l'autre. Seules les copies réellement affichées à l'étudiant sont listées.",
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "{has_code, total, attempts: [{attempt_id, student_name, questions: [numéros]}]}"}, "403": {"description": "Accès non autorisé"}, "404": {"description": "Examen introuvable"}}
        }},
        "/api/online_exams/{exam_id}/student_messages": {"get": {
            "tags": ["Surveillant"], "summary": "Messages des étudiants — vue surveillant/prof", "description": "Les « fin d'appel » postées par la page de l'étudiant ([FIN_APPEL]) ne sont pas des messages : elles ne figurent pas dans cette liste (elles restent dans le journal d'activité).",
            "parameters": [
                {"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}},
                {"name": "since", "in": "query", "schema": {"type": "string", "format": "date-time"}, "description": "Retourne uniquement les messages après cette date (reculée de 15 s : aucun message validé juste après un relevé n'est perdu ; le client écarte les messages déjà vus par log_id)"}
            ],
            "responses": {"200": {"description": "Messages", "content": {"application/json": {"schema": {
                "type": "object",
                "properties": {
                    "success":  {"type": "boolean"},
                    "messages": {"type": "array", "items": {
                        "type": "object",
                        "properties": {
                            "attempt_id":   {"type": "integer"},
                            "student_name": {"type": "string"},
                            "message":      {"type": "string"},
                            "timestamp":    {"type": "string", "format": "date-time"},
                            "log_id":       {"type": "integer"}
                        }
                    }}
                }
            }}}}}
        }},
        "/api/exam_attempts/{attempt_id}/livekit_token": {"get": {
            "tags": ["Proctoring"], "summary": "Token LiveKit étudiant (publier flux vidéo)",
            "parameters": [{"name": "attempt_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Token LiveKit", "content": {"application/json": {"schema": {
                "type": "object",
                "properties": {
                    "token":       {"type": "string"},
                    "room_name":   {"type": "string"},
                    "livekit_url": {"type": "string"}
                }
            }}}}}
        }},
        "/api/exam_attempts/{attempt_id}/phone_camera/pair": {"post": {
            "tags": ["Proctoring"], "summary": "Génère un code de couplage pour la caméra secondaire (smartphone)",
            "description": "Étudiant, tentative en cours, examen avec `allow_secondary_camera` activé. Retourne un code à 6 chiffres (5 min) et une URL `/phone-camera?code=...` à afficher en QR — le téléphone échange ce code contre un token LiveKit via `POST /api/phone_camera/token` (endpoint public, le téléphone n'a pas de session CEI).",
            "parameters": [{"name": "attempt_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {
                "200": {"description": "Code généré", "content": {"application/json": {"schema": {
                    "type": "object", "properties": {"code": {"type": "string", "example": "350064"}, "url": {"type": "string"}, "expires_in": {"type": "integer", "example": 300}}
                }}}},
                "403": {"description": "Caméra secondaire non activée pour cet examen"}
            }
        }},
        "/api/exam_attempts/{attempt_id}/phone_camera/status": {"get": {
            "tags": ["Proctoring"], "summary": "Le téléphone s'est-il couplé avec succès ?",
            "description": "Pollé par la page d'examen (QR code, puis toutes les 5 à 20 s). `linked` : téléphone RÉELLEMENT dans la salle LiveKit. `unknown` : LiveKit injoignable côté serveur — la page ne change rien (on ne bloque jamais un étudiant pour un incident serveur). `waived` : le personnel a dispensé l'étudiant (voir POST .../phone_camera/waive).",
            "parameters": [{"name": "attempt_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Statut", "content": {"application/json": {"schema": {"type": "object", "properties": {"linked": {"type": "boolean"}, "unknown": {"type": "boolean"}, "waived": {"type": "boolean"}}}}}}}
        }},
        "/api/exam_attempts/{attempt_id}/phone_camera/waive": {"post": {
            "tags": ["Proctoring"], "summary": "Dispenser un étudiant de la caméra secondaire (personnel)",
            "description": "Téléphone en panne, batterie vide… Même périmètre que l'avertissement : surveillant affecté, enseignant de l'examen, administrateur, responsable d'examen. Corps optionnel `{reason}`. Tracé (`phonecam_waived`, qui et pourquoi) ; survit à une perte de Redis. 409 si la copie n'est plus en cours ou si l'examen n'exige pas la caméra secondaire. Sans dispense, la copie d'un examen à caméra secondaire ne s'ouvre pas : `POST /api/exam_attempts/{id}/seen` répond 409 `secondary_camera_required` quand le téléphone est certainement absent.",
            "parameters": [{"name": "attempt_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "{success, waived}"}, "403": {"description": "Rôle ou étudiant non autorisé"}, "409": {"description": "Copie non en cours / caméra secondaire non exigée"}}
        }},
        "/api/exam_attempts/{attempt_id}/client_exit_code/mine": {"get": {
            "tags": ["Application CEI Examen"], "summary": "Lire son propre code de sortie (étudiant)",
            "description": "Le code émis par un surveillant est AFFICHÉ à l'étudiant lui-même : par la réponse du heartbeat (`exit_code`) pendant l'examen, par cette route avant l'entrée dans l'examen. Seule SA tentative est lisible (404 sinon). Conservé chiffré (masque jetable dérivé du secret du serveur), jamais en clair dans Redis ; disparaît à l'usage, à l'expiration ou au remplacement.",
            "parameters": [{"name": "attempt_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "{code: '1234-5678' | null}"}, "404": {"description": "Tentative d'un autre étudiant"}}
        }},
        "/api/phone_camera/token": {"post": {
            "tags": ["Proctoring"], "summary": "Échange un code de couplage contre un token LiveKit (téléphone, PUBLIC)",
            "description": "Aucune authentification CEI — appelé depuis la page mobile ouverte en scannant le QR code. Code à usage unique (consommé dès l'appel), identité LiveKit `student-{user_id}-phone` dans la même salle que la caméra principale (`exam-{exam_id}`), publish-only (`canSubscribe: false`).",
            "security": [],
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["code"], "properties": {"code": {"type": "string", "example": "350064"}}
            }}}},
            "responses": {
                "200": {"description": "Token LiveKit publish-only", "content": {"application/json": {"schema": {
                    "type": "object", "properties": {"token": {"type": "string"}, "ws_url": {"type": "string"}, "room": {"type": "string"}, "exam_title": {"type": "string"}}
                }}}},
                "404": {"description": "Code invalide, expiré ou déjà utilisé"}
            }
        }},
        "/api/exam_attempts/{attempt_id}/private_token": {"get": {
            "tags": ["Surveillant"],
            "summary": "Token LiveKit pour appel privé (étudiant ↔ surveillant/professeur/superviseur/admin)",
            "description": "Room LiveKit `private-{attempt_id}`, partagée par les deux sens d'appel : surveillant→étudiant pendant l'examen, ET étudiant→surveillant/superviseur/professeur depuis le tableau de bord (bouton optionnel « Besoin d'aide ? » — le code de reprise lui-même n'exige plus cet appel, voir /online_exams/{exam_id}/start). Rôles autorisés : student (uniquement le sien), professor, admin, surveillant, superviseur.",
            "parameters": [{"name": "attempt_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Token appel privé"}}
        }},
        "/api/exam_attempts/{attempt_id}/call_request": {"post": {
            "tags": ["Surveillant"],
            "summary": "Étudiant demande un appel d'assistance (optionnel, hors page d'examen)",
            "description": "Notifie, par ordre de priorité, le(s) surveillant(s) assigné(s) à cet étudiant, sinon le(s) superviseur(s) du groupe couvrant l'EC de l'examen, sinon le professeur créateur de l'examen — jamais plusieurs niveaux à la fois. Bouton « Besoin d'aide ? » optionnel côté étudiant : depuis le retour du code de reprise self-service (voir /online_exams/{exam_id}/start), cet appel n'est plus une étape obligatoire pour reprendre l'examen.",
            "parameters": [{"name": "attempt_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Notification envoyée", "content": {"application/json": {"schema": {
                "type": "object", "properties": {"success": {"type": "boolean"}, "notified": {"type": "integer", "description": "Nombre de destinataires notifiés"}}
            }}}}, "400": {"description": "Tentative non IN_PROGRESS"}}
        }},
        "/api/exam_attempts/{attempt_id}/access_code": {"post": {
            "tags": ["Surveillant"],
            "summary": "[Legacy/optionnel] Régénère manuellement le code de reprise d'une tentative",
            "description": (
                "Depuis le passage au code self-service (voir /online_exams/{exam_id}/start), ce code est normalement "
                "émis automatiquement au premier besoin et reste valable jusqu'à la fin de l'examen — l'étudiant n'a "
                "plus besoin qu'un surveillant/superviseur/professeur passe par cet endpoint. Il reste disponible pour "
                "un usage manuel ponctuel (ex. régénérer un code perdu/compromis) : un seul rôle habilité à la fois par "
                "tentative, par ordre de priorité : surveillant assigné → superviseur du groupe couvrant l'EC (si aucun "
                "surveillant assigné) → professeur créateur (en dernier repli) → admin toujours. Invalide tout code "
                "existant pour cette tentative. Code à 6 chiffres, valable 10 minutes (plus court que le code "
                "self-service normal, par précaution puisqu'il est communiqué manuellement)."
            ),
            "parameters": [{"name": "attempt_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Code généré", "content": {"application/json": {"schema": {
                "type": "object", "properties": {
                    "success": {"type": "boolean"}, "code": {"type": "string", "example": "483920"},
                    "expires_at": {"type": "string", "format": "date-time"}, "generated_by_name": {"type": "string"}
                }
            }}}}, "403": {"description": "Rôle non habilité pour cette tentative (voir ordre de priorité ci-dessus)"}}
        }},
        "/api/online_exams/{exam_id}/proctor_token": {"get": {
            "tags": ["Surveillant"], "summary": "Token LiveKit surveillant — accès à tous les flux vidéo",
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Token surveillant"}}
        }},
        "/api/online_exams/{exam_id}/proctors": {
            "get": {
                "tags": ["Surveillant"], "summary": "Surveillants affectés à un examen",
                "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
                "responses": {"200": {"description": "Surveillants", "content": {"application/json": {"schema": {
                    "type": "object",
                    "properties": {
                        "success":             {"type": "boolean"},
                        "proctors":            {"type": "array", "items": {
                            "type": "object",
                            "properties": {
                                "id":            {"type": "integer"},
                                "proctor_id":    {"type": "integer"},
                                "proctor_name":  {"type": "string"},
                                "student_count": {"type": "integer"}
                            }
                        }},
                        "total_students":      {"type": "integer"},
                        "unassigned_students": {"type": "integer"}
                    }
                }}}}}
            },
            "post": {
                "tags": ["Surveillant"], "summary": "Affecter un surveillant à un examen (prof\/admin)",
                "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
                "requestBody": {"required": True, "content": {"application/json": {"schema": {
                    "type": "object", "required": ["proctor_id"],
                    "properties": {"proctor_id": {"type": "integer"}}
                }}}},
                "responses": {"201": {"description": "Affecté"}}
            }
        },
        "/api/online_exams/{exam_id}/proctors/{proctor_id}": {"delete": {
            "tags": ["Surveillant"], "summary": "Retirer un surveillant d'un examen (prof\/admin)",
            "parameters": [
                {"name": "exam_id",    "in": "path", "required": True, "schema": {"type": "integer"}},
                {"name": "proctor_id", "in": "path", "required": True, "schema": {"type": "integer"}}
            ],
            "responses": {"200": {"description": "Surveillant retiré"}}
        }},
        "/api/online_exams/{exam_id}/distribute_proctors": {"post": {
            "tags": ["Surveillant"],
            "summary": "Distribuer automatiquement les étudiants entre les surveillants",
            "description": "Répartit équitablement les étudiants actifs entre les surveillants affectés. Peut être relancé pour redistribuer.",
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Distribution effectuée", "content": {"application/json": {"schema": {
                "type": "object",
                "properties": {
                    "success":        {"type": "boolean"},
                    "total_students": {"type": "integer"},
                    "total_proctors": {"type": "integer"},
                    "mode":           {"type": "string", "enum": ["auto","manual"], "description": "Mode de distribution"},
                    "message":        {"type": "string"},
                    "distribution":   {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "proctor_id":    {"type": "integer"},
                                "proctor_name":  {"type": "string"},
                                "student_count": {"type": "integer"}
                            }
                        }
                    }
                }
            }}}}}
        }},
        "/api/online_exams/{exam_id}/proctor_heartbeat": {"post": {
            "tags": ["Surveillant"],
            "summary": "Signaler la présence en direct d'un surveillant (heartbeat + signaux de vigilance)",
            "description": (
                "Appelé périodiquement (ex. toutes les 30s) par la page de monitoring tant qu'elle reste ouverte. Sert aussi de "
                "déclencheur : si un AUTRE surveillant de cet examen n'a plus émis de heartbeat depuis 90s, ses étudiants sont "
                "automatiquement redistribués aux surveillants encore en ligne (Notes point 11) — ce comportement se base "
                "UNIQUEMENT sur l'appel lui-même, jamais sur les signaux `interacting`/`viewed_student`/`face_present` ci-dessous, "
                "qui n'alimentent que l'affichage du superviseur (voir /api/superviseur/dashboard) et ne doivent jamais faire "
                "perdre ses étudiants à un surveillant réellement présent."
            ),
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "requestBody": {"content": {"application/json": {"schema": {
                "type": "object",
                "properties": {
                    "interacting":     {"type": "boolean", "description": "Interaction souris/clavier récente + onglet visible au premier plan (Tier A)"},
                    "viewed_student":  {"type": "boolean", "description": "A consulté un élément lié à un étudiant précis récemment (Tier B)"},
                    "face_present":    {"type": "boolean", "description": "Vérification caméra du surveillant positive (Tier C uniquement — jamais d'image transmise)"}
                }
            }}}},
            "responses": {"200": {"description": "Heartbeat enregistré", "content": {"application/json": {"schema": {
                "type": "object", "properties": {
                    "success": {"type": "boolean"},
                    "vigilance_level": {"type": "string", "enum": ["A", "B", "C"], "description": "Niveau exigé par le groupe couvrant cet examen — indique au client quels signaux envoyer"}
                }
            }}}}}
        }},
        "/api/surveillant/exams": {"get": {
            "tags": ["Surveillant"], "summary": "Examens assignés au surveillant connecté",
            "responses": {"200": {"description": "Examens du surveillant", "content": {"application/json": {"schema": {
                "type": "array", "items": {"$ref": "#/components/schemas/OnlineExam"}
            }}}}}
        }},
        "/api/superviseur/dashboard": {"get": {
            "tags": ["Superviseur"], "summary": "Tableau de bord — groupes supervisés et statut de chaque surveillant",
            "description": "Pour chaque groupe où l'utilisateur connecté figure parmi les superviseurs rattachés, liste ses membres avec un statut à 3 états calculé à partir du heartbeat ET des signaux de vigilance (voir /api/online_exams/{exam_id}/proctor_heartbeat) : engaged (actif et engagé selon le niveau A/B/C du groupe), idle (onglet ouvert mais signal(x) requis manquant(s)), disconnected (heartbeat expiré).",
            "responses": {"200": {"description": "Groupes + statuts", "content": {"application/json": {"schema": {
                "type": "object", "properties": {
                    "groups": {"type": "array", "items": {"type": "object", "properties": {
                        "id": {"type": "integer"}, "name": {"type": "string"}, "vigilance_level": {"type": "string", "enum": ["A", "B", "C"]},
                        "members": {"type": "array", "items": {"type": "object", "properties": {
                            "id": {"type": "integer"}, "full_name": {"type": "string"}, "email": {"type": "string"},
                            "status": {"type": "string", "enum": ["engaged", "idle", "disconnected"]},
                            "is_active_now": {"type": "boolean", "description": "Rétrocompatibilité — true pour engaged ET idle"},
                            "monitoring_exam_id": {"type": "integer", "nullable": True}
                        }}}
                    }}},
                    "total_groups": {"type": "integer"}, "total_surveillants": {"type": "integer"}, "active_surveillants": {"type": "integer", "description": "Compte uniquement les 'engaged', pas les 'idle'"}
                }
            }}}}, "403": {"description": "Réservé aux superviseurs"}}
        }},
        "/api/superviseur/call_requests": {"get": {
            "tags": ["Superviseur"], "summary": "Demandes d'appel étudiant en attente (reprise après déconnexion)",
            "description": "Ne retourne que les demandes pour lesquelles AUCUN surveillant n'est assigné à l'étudiant (sinon c'est au surveillant assigné de répondre — voir la règle d'autorité unique dans /api/exam_attempts/{attempt_id}/access_code), et uniquement pour les groupes dont l'EC couvert correspond à un groupe supervisé par l'utilisateur connecté.",
            "responses": {"200": {"description": "Demandes en attente", "content": {"application/json": {"schema": {
                "type": "object", "properties": {"requests": {"type": "array", "items": {"type": "object", "properties": {
                    "attempt_id": {"type": "integer"}, "exam_id": {"type": "integer"}, "exam_title": {"type": "string"},
                    "student_name": {"type": "string"}, "timestamp": {"type": "string", "format": "date-time"}
                }}}}
            }}}}, "403": {"description": "Réservé aux superviseurs"}}
        }},
        "/api/superviseur/proctor_call/{proctor_id}/token": {"get": {
            "tags": ["Superviseur"],
            "summary": "Token LiveKit pour l'appel privé superviseur ↔ surveillant",
            "description": "Autorisé pour : le surveillant lui-même (pour répondre) ; son superviseur ; le responsable d'examen et l'administrateur (tout surveillant actif) ; un enseignant pour un surveillant affecté à l'un de SES examens. Salle `supcall-<surveillant>`, identités distinctes.",
            "parameters": [{"name": "proctor_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {
                "200": {"description": "Token LiveKit", "content": {"application/json": {"schema": {
                    "type": "object", "properties": {
                        "token": {"type": "string"}, "ws_url": {"type": "string"},
                        "room": {"type": "string"}, "identity": {"type": "string"}
                    }
                }}}},
                "403": {"description": "Appel de ce surveillant non autorisé pour ce rôle"},
                "503": {"description": "LiveKit non configuré"}
            }
        }},
        "/api/superviseur/proctor_call/{proctor_id}/request": {"post": {
            "tags": ["Superviseur"],
            "summary": "Demander un appel à un surveillant (superviseur, responsable d'examen, administrateur, enseignant)",
            "description": "Notifie le surveillant en temps réel où qu'il se trouve dans l'application (`supervisor_call_request`, avec `caller_label` : « Le responsable d'examen »…). Mêmes règles d'autorisation que le jeton. Depuis le 14/11/2026 la page de surveillance affiche un bouton « Appeler » sur chaque surveillant connecté.",
            "parameters": [{"name": "proctor_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Demande envoyée"}, "403": {"description": "Rôle non autorisé ou surveillant hors périmètre"}}
        }},
        "/api/proctor_call/{staff_id}/request": {"post": {
            "tags": ["Superviseur"],
            "summary": "Un surveillant appelle un membre du personnel (responsable d'examen, enseignant, superviseur, administrateur)",
            "description": "Sens inverse de `/api/superviseur/proctor_call/{proctor_id}/request`. Réservé au rôle surveillant. Notifie le destinataire en temps réel (`proctor_call_request`, avec `proctor_id`, `proctor_name`) et renvoie la salle `supcall-<id du surveillant>` ; le destinataire se connecte avec `/api/superviseur/proctor_call/{proctor_id}/token`. Administrateurs et responsables : appel libre ; enseignants et superviseurs : seulement s'ils font partie de l'équipe d'un examen proche (≤ 2 jours) auquel le surveillant est affecté.",
            "parameters": [{"name": "staff_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Demande envoyée (room, destinataire)"}, "403": {"description": "Destinataire hors périmètre ou appelant non surveillant"}}
        }},
        "/api/online_exams/{exam_id}/staff_chat": {
            "get": {
                "tags": ["Superviseur"],
                "summary": "Messagerie de l'équipe d'un examen : lire les messages (enseignant, responsable, surveillants, superviseurs)",
                "description": "Renvoie les messages visibles par l'appelant (messages à toute l'équipe + messages privés échangés avec lui), plus récents que `since_id`. Au premier chargement : `participants` (nom + rôle) et `me`. Limite : 120 requêtes par minute.",
                "parameters": [
                    {"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}},
                    {"name": "since_id", "in": "query", "required": False, "schema": {"type": "integer", "default": 0}}
                ],
                "responses": {"200": {"description": "messages, participants, me"}, "403": {"description": "Pas membre de l'équipe de cet examen"}}
            },
            "post": {
                "tags": ["Superviseur"],
                "summary": "Envoyer un message à toute l'équipe de l'examen ou en privé à un membre",
                "description": "Corps : `body` (1 à 1000 caractères) et `to` optionnel (identifiant du destinataire, pour un message privé). Notifie les destinataires en temps réel (`staff_message`). Limite : 30 envois par minute.",
                "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
                "requestBody": {"required": True, "content": {"application/json": {"schema": {
                    "type": "object", "required": ["body"],
                    "properties": {"body": {"type": "string", "maxLength": 1000}, "to": {"type": "integer", "nullable": True, "description": "Destinataire (message privé) ; absent = toute l'équipe"}}
                }}}},
                "responses": {"200": {"description": "Message enregistré"}, "400": {"description": "Message vide, trop long ou destinataire invalide"}, "403": {"description": "Pas membre de l'équipe de cet examen"}}
            }
        },
        "/api/exam_attempts/{attempt_id}/recording": {"post": {
            "tags": ["Proctoring"],
            "summary": "Démarrer ou arrêter l'enregistrement vidéo individuel (LiveKit → MinIO)",
            "description": "Le fichier est compressé dès l'enregistrement : 480p, 10 images/s, H.264 High, plafond 500 kb/s, son AAC 40 kb/s "
                           "(≈ 0,22 Go/h au maximum, contre ≈ 1,3 Go/h avec le profil par défaut de LiveKit). Réglable par les variables "
                           "d'environnement IND_REC_KBPS (150–3000) et IND_REC_FPS (1–30).",
            "parameters": [{"name": "attempt_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["action"],
                "properties": {
                    "action":    {"type": "string", "enum": ["start","stop"], "description": "Démarrer ou arrêter l'enregistrement"},
                    "egress_id": {"type": "string", "description": "Requis si action=stop — ID LiveKit Egress retourné au démarrage"}
                }
            }}}},
            "responses": {"200": {"description": "OK", "content": {"application/json": {"schema": {
                "type": "object",
                "properties": {
                    "success":   {"type": "boolean"},
                    "egress_id": {"type": "string", "description": "ID de l'Egress (action=start)"},
                    "filepath":  {"type": "string", "description": "Chemin MinIO (action=stop)"}
                }
            }}}}}
        }},
        "/api/online_exams/{exam_id}/room_recording": {"post": {
            "tags": ["Proctoring"],
            "summary": "REC Salle : enregistrer tous les étudiants en vidéo(s) « grille » (ou l'arrêter / en lire l'état)",
            "description": "Enseignant, responsable d'examen, administrateur. Tous les étudiants en cours d'examen sont enregistrés en mosaïque (LiveKit Egress RoomComposite + modèle /egress-grid.html) : nom et heure incrustés, position fixe par étudiant, son des étudiants de la grille. Au-delà de GRID_REC_MAX_TILES (25) étudiants, plusieurs vidéos « grille 1/N… ». Les écrans partagés sont dans des grilles à part. Fichiers : recordings/exam-<id>/grille-salle/grille-cam|ecran-pNNsurMM-<date>.mp4. Erreur 503 : service indisponible ou capacité d'enregistrement atteinte (message exact).",
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["action"],
                "properties": {
                    "action":      {"type": "string", "enum": ["start", "stop", "status"]},
                    "egress_id":   {"type": "string", "description": "action=stop : « multi:<id>,<id>… » renvoyé au démarrage ; facultatif (les grilles actives de la salle sont retrouvées)"},
                    "with_screen": {"type": "boolean", "default": True, "description": "action=start : enregistrer aussi les écrans (grilles séparées)"}
                }
            }}}},
            "responses": {"200": {"description": "OK", "content": {"application/json": {"schema": {
                "type": "object",
                "properties": {
                    "success":   {"type": "boolean"},
                    "egress_id": {"type": "string", "description": "« multi:<id>,<id>… »"},
                    "grids":     {"type": "integer", "description": "Nombre de vidéos grille démarrées"},
                    "students":  {"type": "integer"},
                    "partial":   {"type": "boolean", "description": "true si certaines grilles n'ont pas pu démarrer (capacité)"},
                    "failed":    {"type": "array", "items": {"type": "object"}},
                    "recording": {"type": "boolean", "description": "action=status"},
                    "stopped":   {"type": "integer", "description": "action=stop"}
                }
            }}}}, "503": {"description": "Service d'enregistrement indisponible ou capacité atteinte"}}
        }},
        "/api/online_exams/{exam_id}/group_recording": {"post": {
            "tags": ["Proctoring"],
            "summary": "REC Groupe : enregistrer le groupe du surveillant en vidéo(s) « grille » (ou l'arrêter / en lire l'état)",
            "description": "Surveillant (son groupe), ou enseignant / responsable / administrateur (tous les étudiants en cours). Même principe que room_recording : mosaïque avec nom et heure incrustés, découpée en grilles de 25 au plus, écrans en grilles séparées. Fichiers : recordings/exam-<id>/grille-proctor-<surveillant>/grille-cam|ecran-pNNsurMM-<date>.mp4 (visibles du seul surveillant et du personnel). L'arrêt reste possible quand tous les étudiants ont rendu leur copie.",
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["action"],
                "properties": {
                    "action":      {"type": "string", "enum": ["start", "stop", "status"]},
                    "egress_id":   {"type": "string", "description": "action=stop : « multi:… » renvoyé au démarrage (facultatif)"},
                    "egress_ids":  {"type": "array", "items": {"type": "string"}, "description": "action=stop : identifiants explicites (facultatif)"},
                    "with_screen": {"type": "boolean", "default": True}
                }
            }}}},
            "responses": {"200": {"description": "OK", "content": {"application/json": {"schema": {
                "type": "object",
                "properties": {
                    "success":   {"type": "boolean"},
                    "egress_id": {"type": "string"},
                    "grids":     {"type": "integer"},
                    "students":  {"type": "integer"},
                    "partial":   {"type": "boolean"},
                    "failed":    {"type": "array", "items": {"type": "object"}},
                    "recording": {"type": "boolean", "description": "action=status"},
                    "stopped":   {"type": "integer", "description": "action=stop"}
                }
            }}}}, "503": {"description": "Service d'enregistrement indisponible ou capacité atteinte"}}
        }},
        "/api/online_exams/{exam_id}/recordings": {"get": {
            "tags": ["Proctoring"],
            "summary": "Snapshots caméra et enregistrements par étudiant",
            "description": "Retourne pour chaque étudiant ses snapshots caméra avec métadonnées de détection visage.",
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Données d'enregistrement", "content": {"application/json": {"schema": {
                "type": "object",
                "properties": {
                    "exam_id": {"type": "integer"},
                    "students": {"type": "array", "items": {
                        "type": "object",
                        "properties": {
                            "attempt_id":      {"type": "integer"},
                            "student_name":    {"type": "string"},
                            "student_email":   {"type": "string"},
                            "status":          {"type": "string"},
                            "snapshots_count": {"type": "integer"},
                            "snapshots": {"type": "array", "items": {
                                "type": "object",
                                "properties": {
                                    "id":            {"type": "integer"},
                                    "timestamp":     {"type": "string", "format": "date-time"},
                                    "event_type":    {"type": "string"},
                                    "image_data":    {"type": "string", "description": "Base64 (peut être null)"},
                                    "face_detected": {"type": "boolean"},
                                    "frame_analysis": {"type": "string", "nullable": True, "description": "JSON string {brightness, width, height} — luminosité 0-255 échantillonnée sur la frame ; <40 ou >235 indique un éclairage rendant la détection faciale peu fiable"}
                                }
                            }}
                        }
                    }}
                }
            }}}}}
        }},
        "/api/online_exams/{exam_id}/video_recordings": {"get": {
            "tags": ["Proctoring"], "summary": "Enregistrements vidéo stockés dans MinIO",
            "description": "Retourne les URLs pré-signées (valables 4 h) des vidéos de l'examen : individuelles, grilles caméras/écrans, groupes, salle. "
                           "Droits : administrateur et responsable d'examen (tous les examens) ; enseignant créateur de l'examen ou affecté à son EC "
                           "(responsable ou tuteur) ; surveillant (ses étudiants seulement). Autre enseignant : 403. "
                           "Consultée depuis le bouton « Enregistrements » des listes d'examens (administrateur et enseignant). "
                           "La consultation par un enseignant est inscrite au journal d'activité (une ligne par minute et par examen) ; "
                           "celle de l'administrateur / du responsable d'examen l'est par le journal automatique.",
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Vidéos avec URLs pré-signées"}, "403": {"description": "Accès non autorisé à cet examen"}, "404": {"description": "Examen introuvable"}}
        }},
        "/api/proctoring/snapshot_local/{key}": {"get": {
            "tags": ["Proctoring"],
            "summary": "Servir un snapshot caméra depuis le fallback disque local",
            "description": "Utilisé quand MinIO était indisponible au moment de la capture (le snapshot a été écrit sur disque local à la place). Réservé aux professeur/admin/surveillant affectés à l'examen concerné.",
            "parameters": [{
                "name": "key", "in": "path", "required": True, "schema": {"type": "string"},
                "description": "Clé au format `snapshots_fallback/{exam_id}/{attempt_id}/{timestamp}.jpg` — contient des `/`, capturée via le convertisseur Flask `<path:key>`."
            }],
            "responses": {
                "200": {"description": "Image JPEG", "content": {"image/jpeg": {"schema": {"type": "string", "format": "binary"}}}},
                "400": {"description": "Clé de snapshot invalide"},
                "403": {"$ref": "#/components/responses/Forbidden"},
                "404": {"$ref": "#/components/responses/NotFound"}
            }
        }},

        # ══════════════════════════════════════════════════════════════════════
        # ══════════════════════════════════════════════════════════════════════
        # AGENT AUTONOME
        # ══════════════════════════════════════════════════════════════════════

        "/api/agent/status": {"get": {
            "tags": ["Agent autonome"],
            "summary": "Statut de l'agent autonome de surveillance",
            "description": (
                "Retourne l'état en temps réel de l'agent `cei-agent-proctor` basé sur le fichier heartbeat "
                "qu'il écrit toutes les 30 secondes.\n\n"
                "**Logique de détection :**\n"
                "- `alive=true` si le dernier heartbeat date de moins de 3× l'intervalle (90s par défaut)\n"
                "- `status=active` → agent opérationnel\n"
                "- `status=stale` → heartbeat trop ancien (agent bloqué ?)\n"
                "- `status=offline` → fichier heartbeat absent (service PM2 non démarré)\n\n"
                "Passer `?exam_id=N` pour obtenir les statistiques de cet examen spécifique "
                "(nb d'étudiants surveillés, alertes envoyées, exclusions)."
            ),
            "parameters": [
                {
                    "name": "exam_id", "in": "query",
                    "schema": {"type": "integer"},
                    "description": "Optionnel — ID de l'examen pour les stats spécifiques"
                }
            ],
            "responses": {
                "200": {
                    "description": "Statut de l'agent",
                    "content": {"application/json": {"schema": {
                        "type": "object",
                        "properties": {
                            "alive":                {"type": "boolean", "description": "True si l'agent répond dans les délais"},
                            "status":               {"type": "string", "enum": ["active","stale","offline"]},
                            "status_label":         {"type": "string", "example": "Agent actif — Surveillance IA en cours"},
                            "status_color":         {"type": "string", "example": "#10b981", "description": "Couleur CSS pour l'indicateur visuel"},
                            "last_check":           {"type": "string", "format": "date-time"},
                            "last_check_ago_sec":   {"type": "integer", "description": "Secondes depuis le dernier heartbeat"},
                            "interval_seconds":     {"type": "integer", "example": 30},
                            "risk_alert":           {"type": "integer", "example": 60, "description": "Seuil score de risque pour alerte email"},
                            "risk_urgent":          {"type": "integer", "example": 80, "description": "Seuil score de risque pour alerte urgente"},
                            "exams_monitored":      {"type": "integer", "description": "Nombre d'examens actifs lors du dernier cycle"},
                            "total_alerts_session": {"type": "integer", "description": "Total d'alertes envoyées depuis le démarrage"},
                            "exam": {
                                "type": "object",
                                "description": "Stats pour l'exam_id demandé (si fourni)",
                                "properties": {
                                    "exam_id":     {"type": "integer"},
                                    "students":    {"type": "integer", "description": "Nb d'étudiants surveillés"},
                                    "alerts_sent": {"type": "integer", "description": "Alertes envoyées pour cet examen"},
                                    "students_alerted": {"type": "integer", "description": "Étudiants distincts alertés (compteur persistant Redis, plus remis à zéro au redémarrage de l'agent)"},
                                    "banned":      {"type": "integer", "description": "Étudiants exclus"}
                                }
                            }
                        }
                    }}}
                },
                "403": {"$ref": "#/components/responses/Forbidden"}
            }
        }},
        "/api/agent/due_corrections": {"get": {
            "tags": ["Agent autonome"],
            "summary": "Liste les examens dont la correction planifiée est due",
            "description": (
                "Retourne les examens dont `scheduled_correction_at` est passé et dont "
                "`correction_triggered_at` est encore NULL (jamais traités). Interrogé par l'agent "
                "autonome toutes les 30s (voir agent_proctor/monitor.py) pour déclencher la correction en "
                "bloc — voir /api/agent/run_scheduled_correction/{exam_id}. Requiert `X-Agent-Secret`. "
                "**Inaccessible via JWT.**"
            ),
            "responses": {
                "200": {"description": "Examens dus", "content": {"application/json": {"schema": {
                    "type": "object",
                    "properties": {"exams": {"type": "array", "items": {"type": "object", "properties": {
                        "id": {"type": "integer"}, "title": {"type": "string"}
                    }}}}
                }}}},
                "403": {"description": "Header X-Agent-Secret absent ou incorrect — inaccessible via JWT"}
            }
        }},
        "/api/agent/run_scheduled_correction/{exam_id}": {"post": {
            "tags": ["Agent autonome"],
            "summary": "Déclenche la correction planifiée en bloc d'un examen",
            "description": (
                "Corrige par IA toutes les tentatives soumises et pas encore notées de l'examen. Marque "
                "`correction_triggered_at` AVANT de corriger (pas après) pour qu'un appel en double "
                "(redémarrage de l'agent, chevauchement de cycles) ne déclenche jamais deux fois la même "
                "correction — un second appel renvoie `already_triggered: true` sans rien refaire. Une "
                "tentative en échec (ex. réponses vides) n'interrompt pas la correction des autres. Notifie "
                "le créateur de l'examen une fois terminé. Requiert `X-Agent-Secret`. **Inaccessible via JWT.**"
            ),
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {
                "200": {"description": "Correction en bloc terminée (ou déjà déclenchée)", "content": {"application/json": {"schema": {
                    "type": "object",
                    "properties": {
                        "success":           {"type": "boolean"},
                        "corrected":         {"type": "integer", "description": "Nombre de copies corrigées avec succès"},
                        "failed":            {"type": "integer", "description": "Nombre de copies en échec (ex. aucune réponse)"},
                        "already_triggered": {"type": "boolean", "description": "True si cet examen avait déjà été traité — aucune action effectuée"}
                    }
                }}}},
                "403": {"description": "Header X-Agent-Secret absent ou incorrect — inaccessible via JWT"},
                "404": {"$ref": "#/components/responses/NotFound"}
            }
        }},
        "/api/agent/claim_lock": {"post": {
            "tags": ["Agent autonome"],
            "summary": "Réclame un verrou partagé (coordination entre plusieurs instances de l'agent)",
            "description": (
                "Plusieurs instances de l'agent autonome peuvent tourner en parallèle sur des serveurs "
                "différents (résilience — si l'une tombe, l'autre continue de surveiller la plateforme). "
                "Cet endpoint réclame atomiquement (Redis SETNX) une clé arbitraire pendant `ttl_seconds` : "
                "`claimed: true` pour la PREMIÈRE instance à la réclamer, `claimed: false` pour toute autre "
                "instance qui tente la même clé avant expiration. Utilisé en interne par l'agent pour éviter "
                "les alertes/emails en double (clé `alert:{attempt_id}`, ttl = cooldown d'alerte) et les "
                "rapports enseignant en double (clé `summary:{exam_id}`, ttl = intervalle de rapport). En cas "
                "de panne Redis, retourne `claimed: true` par défaut (un doublon occasionnel est préférable à "
                "un silence total). Requiert `X-Agent-Secret`. **Inaccessible via JWT.**"
            ),
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["key"],
                "properties": {
                    "key":         {"type": "string", "example": "alert:1234", "description": "Identifiant arbitraire du verrou"},
                    "ttl_seconds": {"type": "integer", "default": 600, "minimum": 1, "maximum": 86400, "description": "Durée du verrou"}
                }
            }}}},
            "responses": {
                "200": {"description": "Résultat de la tentative de réclamation", "content": {"application/json": {"schema": {
                    "type": "object", "properties": {"claimed": {"type": "boolean"}}
                }}}},
                "400": {"description": "key manquant"},
                "403": {"description": "Header X-Agent-Secret absent ou incorrect — inaccessible via JWT"}
            }
        }},

        "/api/agent/alerts": {
            "post": {
                "tags": ["Agent autonome"],
                "summary": "Pousser une alerte — SERVICE AGENT UNIQUEMENT",
                "description": (
                    "**Endpoint interne** — réservé au service `cei-agent-proctor` (PM2).\n\n"
                    "Requiert le header `X-Agent-Secret` avec la valeur de `AGENT_SECRET_KEY` "
                    "(configurée dans le `.env` du serveur). **Inaccessible via JWT.**\n\n"
                    "Ne pas appeler depuis le frontend."
                ),
                "security": [{"AgentSecret": []}],
                "requestBody": {"required": True, "content": {"application/json": {"schema": {"$ref": "#/components/schemas/AgentAlert"}}}},
                "responses": {
                    "200": {"description": "Alerte enregistrée"},
                    "403": {"description": "Header X-Agent-Secret absent ou incorrect"}
                }
            },
            "get": {
                "tags": ["Agent autonome"], "summary": "Alertes non lues (dashboard surveillant/prof)",
                "description": (
                    "Retourne les 50 dernières alertes non lues. Requiert un JWT (rôle admin/prof/surveillant).\n\n"
                    "**Stockage** : Les alertes sont persistées dans une **Redis List** (`cei:agent:alerts`) "
                    "avec un maximum de 200 entrées. Les attempt_ids lus sont conservés dans un **Redis Set** "
                    "(`cei:agent:alerts:read`). Plus de fichier `agent_alerts.json` — stockage multi-serveur prêt.\n\n"
                    "**Push temps réel** : à chaque nouvelle alerte, le bus `notif_bus.py` empile l'événement "
                    "dans la file Redis individuelle (`cei:notif:user:{id}`) de chaque membre du personnel "
                    "couvrant l'examen (surveillants assignés + superviseur(s) du groupe + professeur), "
                    "drainée par le poll court navigateur `/api/notifications/poll`."
                ),
                "responses": {"200": {"description": "Alertes", "content": {"application/json": {"schema": {
                    "type": "object",
                    "properties": {
                        "alerts":       {"type": "array", "items": {"$ref": "#/components/schemas/AgentAlert"}},
                        "total_unread": {"type": "integer"}
                    }
                }}}}}
            }
        },
        "/api/agent/alerts/read": {"post": {
            "tags": ["Agent autonome"], "summary": "Marquer des alertes comme lues",
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object",
                "properties": {"attempt_ids": {"type": "array", "items": {"type": "integer"}}}
            }}}},
            "responses": {"200": {"description": "Alertes marquées lues"}}
        }},
        "/api/agent/active_exams": {"get": {
            "tags": ["Agent autonome"],
            "summary": "Examens actifs — SERVICE AGENT UNIQUEMENT",
            "description": (
                "**Endpoint interne** — réservé au service `cei-agent-proctor` (PM2).\n\n"
                "Requiert le header `X-Agent-Secret` avec la valeur de `AGENT_SECRET_KEY`. "
                "**Inaccessible via JWT.** Ne pas appeler depuis le frontend.\n\n"
                "Pour tester dans Swagger : cliquer **Authorize** → onglet **AgentSecret** → "
                "saisir la valeur de `AGENT_SECRET_KEY` du `.env` serveur."
            ),
            "security": [{"AgentSecret": []}],
            "responses": {
                "200": {"description": "Examens actifs", "content": {"application/json": {"schema": {
                    "type": "object",
                    "properties": {"exams": {"type": "array", "items": {
                        "type": "object",
                        "properties": {"id": {"type": "integer"}, "title": {"type": "string"}}
                    }}}
                }}}},
                "403": {"description": "Header X-Agent-Secret absent ou incorrect — inaccessible via JWT"}
            }
        }},
        "/api/agent/exam_proctoring/{exam_id}": {"get": {
            "tags": ["Agent autonome"],
            "summary": "Données de surveillance complètes — SERVICE AGENT UNIQUEMENT",
            "description": (
                "**Endpoint interne** — réservé au service `cei-agent-proctor`.\n\n"
                "Retourne tentatives + emails des surveillants + email de l'enseignant.\n\n"
                "Requiert `X-Agent-Secret`. **Inaccessible via JWT.**"
            ),
            "security": [{"AgentSecret": []}],
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {
                "200": {"description": "Données de surveillance", "content": {"application/json": {"schema": {
                    "type": "object",
                    "properties": {
                        "exam_id":        {"type": "integer"},
                        "title":          {"type": "string"},
                        "teacher_email":  {"type": "string"},
                        "proctor_emails": {"type": "array", "items": {"type": "string"}},
                        "attempts":       {"type": "array", "items": {"$ref": "#/components/schemas/ExamAttempt"}}
                    }
                }}}},
                "403": {"description": "Header X-Agent-Secret absent ou incorrect — inaccessible via JWT"}
            }
        }},

        # ══════════════════════════════════════════════════════════════════════
        # INTELLIGENCE ARTIFICIELLE
        # ══════════════════════════════════════════════════════════════════════

        "/api/admin/moodle/instances": {
            "get": {
                "tags": ["Moodle"], "summary": "Plateformes Moodle enregistrées (admin)",
                "description": "Le token n'est jamais renvoyé : seuls ses 4 derniers caractères (`token_hint`). Une plateforme déclarée dans le .env (MOODLE_BASE_URL/MOODLE_WS_TOKEN) est reprise automatiquement en base si aucune n'existe encore.",
                "responses": {"200": {"description": "Plateformes", "content": {"application/json": {"example": {"instances": [{
                    "id": 1, "name": "Promo13 SEJA (préprod)", "base_url": "https://dev-promo13seja.unchk.sn", "token_hint": "…55ba",
                    "pole_id": None, "pole_code": None, "is_active": True, "last_check_at": "2026-09-25T18:40:00+00:00", "last_check_ok": True,
                    "last_check": {"ok": True, "problems": [], "warnings": []}
                }]}}}}, "403": {"$ref": "#/components/responses/Forbidden"}}
            },
            "post": {
                "tags": ["Moodle"], "summary": "Ajouter une plateforme Moodle (admin)",
                "description": (
                    "Ajout d'un nouveau Moodle sans changement de code. La connexion est vérifiée **avant** l'enregistrement : "
                    "adresse ou token faux → 400, rien n'est enregistré. Une plateforme joignable mais incomplète est enregistrée, "
                    "et `diagnosis.problems` liste précisément ce qu'il reste à régler dans Moodle (fonctions manquantes, "
                    "case « Peut télécharger des fichiers »). Le token est chiffré en base."
                ),
                "requestBody": {"required": True, "content": {"application/json": {"schema": {
                    "type": "object", "required": ["name", "base_url", "token"],
                    "properties": {"name": {"type": "string", "example": "Moodle STN"},
                                   "base_url": {"type": "string", "example": "https://moodle-stn.unchk.sn"},
                                   "token": {"type": "string", "description": "Token du compte de service (service externe CEI Sync)"},
                                   "pole_id": {"type": "integer", "nullable": True}}
                }}}},
                "responses": {"201": {"description": "Plateforme enregistrée + diagnostic"}, "400": {"description": "Paramètres invalides ou connexion impossible"},
                              "403": {"$ref": "#/components/responses/Forbidden"}, "409": {"description": "Adresse déjà enregistrée"}}
            },
        },
        "/api/admin/moodle/instances/{instance_id}": {
            "put": {
                "tags": ["Moodle"], "summary": "Modifier une plateforme Moodle (admin)",
                "description": "Tous les champs sont facultatifs. `token` absent → le token actuel est conservé. Une nouvelle adresse ou un nouveau token est vérifié avant d'être pris en compte. `is_active=false` suspend la plateforme sans la supprimer.",
                "parameters": [{"name": "instance_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
                "requestBody": {"content": {"application/json": {"schema": {"type": "object", "properties": {
                    "name": {"type": "string"}, "base_url": {"type": "string"}, "token": {"type": "string"},
                    "pole_id": {"type": "integer", "nullable": True}, "is_active": {"type": "boolean"},
                    "lti_client_id": {"type": "string", "description": "Normalement rempli par l'enregistrement dynamique"},
                    "lti_deployment_id": {"type": "string"}, "lti_type_id": {"type": "integer"},
                    "auto_sync_enabled": {"type": "boolean", "description": "Surveillance des changements Moodle par le service cei-moodle-sync (cours/catégories chaque minute, enseignants toutes les 5 min, inscrits de chaque cours toutes les 15 min, une requête légère à la fois) + synchronisation complète la nuit"}}}}}},
                "responses": {"200": {"description": "Plateforme modifiée"}, "400": {"description": "Paramètres invalides ou connexion impossible"},
                              "403": {"$ref": "#/components/responses/Forbidden"}, "404": {"description": "Plateforme introuvable"}}
            },
            "delete": {
                "tags": ["Moodle"], "summary": "Supprimer une plateforme Moodle (admin)",
                "parameters": [{"name": "instance_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
                "responses": {"200": {"description": "Supprimée"}, "403": {"$ref": "#/components/responses/Forbidden"}, "404": {"description": "Plateforme introuvable"}}
            },
        },
        "/api/admin/moodle/instances/{instance_id}/test": {"post": {
            "tags": ["Moodle"], "summary": "Diagnostic d'une plateforme Moodle (admin)",
            "description": "Vérifie la connexion, les fonctions utilisées par CEI (`problems`, bloquant), celles des prochaines étapes (`warnings`) et l'autorisation de téléchargement de fichiers. Le résultat est mémorisé (`last_check`).",
            "parameters": [{"name": "instance_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Diagnostic", "content": {"application/json": {"example": {"diagnosis": {
                "ok": False, "problems": ["Le service externe n'autorise pas le téléchargement de fichiers (cocher « Peut télécharger des fichiers » sur le service)"],
                "warnings": [], "site": {"sitename": "Moodle STN", "release": "4.5.7+", "username": "cei-integration", "functions_count": 68},
                "reminder": "Capacité mod/book:read requise sur le rôle du compte de service pour lire les chapitres de Livre (non vérifiable à distance)."
            }}}}}, "403": {"$ref": "#/components/responses/Forbidden"}, "404": {"description": "Plateforme introuvable"}}
        }},
        '/api/admin/rag/engines': {'get': {'tags': ['Moteur RAG'], 'summary': 'Moteurs RAG enregistrés (admin)', 'responses': {'200': {'description': 'Moteurs', 'content': {'application/json': {'example': {'engines': [{'id': 1, 'name': 'RAGFlow préprod', 'base_url': 'http://127.0.0.1:19380', 'key_hint': '…iVcc', 'is_active': True, 'last_check_at': '2026-10-06T12:28:49+00:00', 'last_check_ok': True, 'last_check': {'ok': True, 'problems': [], 'components': {'db': 'ok', 'doc_engine': 'ok', 'redis': 'ok', 'storage': 'ok'}, 'models': [{'name': 'Qwen/Qwen3-Embedding-0.6B', 'provider': 'Builtin', 'types': ['embedding']}], 'default_models': [{'type': 'embedding', 'name': 'Qwen/Qwen3-Embedding-0.6B', 'provider': 'Builtin'}], 'datasets': 1, 'documents': 1, 'chunks': 1}}]}}}}, '403': {'$ref': '#/components/responses/Forbidden'}}}, 'post': {'tags': ['Moteur RAG'], 'summary': 'Ajouter un moteur RAGFlow (admin)', 'description': "Connexion et clé vérifiées AVANT enregistrement (adresse ou clé fausse : 400). Un moteur joignable mais incomplet (aucun modèle d'embedding, composant en défaut) est enregistré avec la liste des problèmes. Le premier moteur prêt est mis en service automatiquement. La clé est chiffrée (Fernet, dérivée de SECRET_KEY) et n'est jamais renvoyée. `base_url` accepte aussi la forme …/api/v1.", 'requestBody': {'required': True, 'content': {'application/json': {'example': {'name': 'RAGFlow préprod', 'base_url': 'http://127.0.0.1:19380', 'api_key': 'ragflow-…'}}}}, 'responses': {'201': {'description': 'Moteur ajouté', 'content': {'application/json': {'example': {'engine': {'id': 1, 'name': 'RAGFlow préprod', 'base_url': 'http://127.0.0.1:19380', 'key_hint': '…iVcc', 'is_active': True, 'last_check_at': '2026-10-06T12:28:49+00:00', 'last_check_ok': True, 'last_check': {'ok': True, 'problems': [], 'components': {'db': 'ok', 'doc_engine': 'ok', 'redis': 'ok', 'storage': 'ok'}, 'models': [{'name': 'Qwen/Qwen3-Embedding-0.6B', 'provider': 'Builtin', 'types': ['embedding']}], 'default_models': [{'type': 'embedding', 'name': 'Qwen/Qwen3-Embedding-0.6B', 'provider': 'Builtin'}], 'datasets': 1, 'documents': 1, 'chunks': 1}}, 'diagnosis': {'ok': True, 'problems': [], 'components': {'db': 'ok', 'doc_engine': 'ok', 'redis': 'ok', 'storage': 'ok'}, 'models': [{'name': 'Qwen/Qwen3-Embedding-0.6B', 'provider': 'Builtin', 'types': ['embedding']}], 'default_models': [{'type': 'embedding', 'name': 'Qwen/Qwen3-Embedding-0.6B', 'provider': 'Builtin'}], 'datasets': 1, 'documents': 1, 'chunks': 1}}}}}, '400': {'description': 'Champs manquants, adresse invalide, moteur injoignable ou clé refusée'}, '403': {'$ref': '#/components/responses/Forbidden'}, '409': {'description': 'Moteur déjà enregistré'}}}},
        '/api/admin/rag/engines/{engine_id}': {'put': {'tags': ['Moteur RAG'], 'summary': 'Modifier un moteur (admin)', 'description': "Champs facultatifs `name`, `base_url`, `api_key` (clé conservée si absente). Changement d'adresse ou de clé : connexion revérifiée avant enregistrement.", 'parameters': [{'name': 'engine_id', 'in': 'path', 'required': True, 'schema': {'type': 'integer'}}], 'requestBody': {'content': {'application/json': {'example': {'name': 'RAGFlow préprod (Infinity)'}}}}, 'responses': {'200': {'description': 'Moteur modifié'}, '400': {'description': 'Connexion impossible'}, '403': {'$ref': '#/components/responses/Forbidden'}, '404': {'description': 'Moteur introuvable'}, '409': {'description': 'Adresse déjà utilisée'}}}, 'delete': {'tags': ['Moteur RAG'], 'summary': 'Supprimer un moteur (admin)', 'parameters': [{'name': 'engine_id', 'in': 'path', 'required': True, 'schema': {'type': 'integer'}}], 'responses': {'200': {'description': 'Supprimé'}, '403': {'$ref': '#/components/responses/Forbidden'}, '404': {'description': 'Moteur introuvable'}, '409': {'description': "Moteur en service : le retirer du service d'abord"}}}},
        '/api/admin/rag/engines/{engine_id}/test': {'post': {'tags': ['Moteur RAG'], 'summary': "Diagnostic d'un moteur (admin)", 'description': 'Composants RAGFlow (base, moteur documentaire, Redis, stockage), validité de la clé, modèles disponibles et par défaut, volumes (bases documentaires, documents, fragments). Résultat mémorisé (`last_check`).', 'parameters': [{'name': 'engine_id', 'in': 'path', 'required': True, 'schema': {'type': 'integer'}}], 'responses': {'200': {'description': 'Diagnostic', 'content': {'application/json': {'example': {'engine': {'id': 1, 'name': 'RAGFlow préprod', 'base_url': 'http://127.0.0.1:19380', 'key_hint': '…iVcc', 'is_active': True, 'last_check_at': '2026-10-06T12:28:49+00:00', 'last_check_ok': True, 'last_check': {'ok': True, 'problems': [], 'components': {'db': 'ok', 'doc_engine': 'ok', 'redis': 'ok', 'storage': 'ok'}, 'models': [{'name': 'Qwen/Qwen3-Embedding-0.6B', 'provider': 'Builtin', 'types': ['embedding']}], 'default_models': [{'type': 'embedding', 'name': 'Qwen/Qwen3-Embedding-0.6B', 'provider': 'Builtin'}], 'datasets': 1, 'documents': 1, 'chunks': 1}}, 'diagnosis': {'ok': True, 'problems': [], 'components': {'db': 'ok', 'doc_engine': 'ok', 'redis': 'ok', 'storage': 'ok'}, 'models': [{'name': 'Qwen/Qwen3-Embedding-0.6B', 'provider': 'Builtin', 'types': ['embedding']}], 'default_models': [{'type': 'embedding', 'name': 'Qwen/Qwen3-Embedding-0.6B', 'provider': 'Builtin'}], 'datasets': 1, 'documents': 1, 'chunks': 1}}}}}, '403': {'$ref': '#/components/responses/Forbidden'}, '404': {'description': 'Moteur introuvable'}}}},
        '/api/admin/rag/engines/{engine_id}/activate': {'post': {'tags': ['Moteur RAG'], 'summary': 'Mettre un moteur en service (admin)', 'description': "Le moteur est d'abord diagnostiqué : s'il n'est pas prêt, la mise en service est refusée (400) et l'ancien moteur reste en service. Sinon l'ancien est retiré et le nouveau mis en service dans la même transaction (changement de serveur sans interruption).", 'parameters': [{'name': 'engine_id', 'in': 'path', 'required': True, 'schema': {'type': 'integer'}}], 'responses': {'200': {'description': 'En service'}, '400': {'description': 'Moteur pas prêt (problèmes listés)'}, '403': {'$ref': '#/components/responses/Forbidden'}, '404': {'description': 'Moteur introuvable'}}}},
        '/api/admin/rag/engines/{engine_id}/deactivate': {'post': {'tags': ['Moteur RAG'], 'summary': 'Retirer un moteur du service (admin)', 'description': "Sans moteur en service, CEI n'utilise pas de RAG.", 'parameters': [{'name': 'engine_id', 'in': 'path', 'required': True, 'schema': {'type': 'integer'}}], 'responses': {'200': {'description': 'Retiré du service'}, '403': {'$ref': '#/components/responses/Forbidden'}, '404': {'description': 'Moteur introuvable'}}}},
        '/api/admin/rag/engines/{engine_id}/status': {'get': {'tags': ['Moteur RAG'], 'summary': "État de l'indexation par base documentaire (admin)", 'parameters': [{'name': 'engine_id', 'in': 'path', 'required': True, 'schema': {'type': 'integer'}}], 'responses': {'200': {'description': 'État', 'content': {'application/json': {'example': {'datasets': [{'id': '9c78…', 'name': 'AES1111', 'documents': 12, 'chunks': 840, 'embedding_model': 'Qwen/Qwen3-Embedding-0.6B@default@Builtin', 'running': 1, 'failed': 1, 'failed_docs': [{'id': 'a2a6…', 'name': 'chapitre3.pdf', 'error': '…'}]}]}}}}, '403': {'$ref': '#/components/responses/Forbidden'}, '404': {'description': 'Moteur introuvable'}, '502': {'description': 'Moteur injoignable'}}}},
        '/api/admin/rag/engines/{engine_id}/reindex': {'post': {'tags': ['Moteur RAG'], 'summary': "Relancer l'indexation (admin)", 'description': "`scope`='failed' (défaut) : documents en échec, annulés ou jamais indexés. `scope`='all' : tout ré-indexer (long : chaque fragment est recalculé). Les documents déjà en cours ne sont pas relancés. Les documents CEI concernés repassent « en cours » (tentatives remises à zéro). Indépendamment de ce bouton, une erreur passagère (moteur d'embedding surchargé) est relancée automatiquement jusqu'à 3 fois ; seules les erreurs durables restent en échec, avec leur cause.", 'parameters': [{'name': 'engine_id', 'in': 'path', 'required': True, 'schema': {'type': 'integer'}}], 'requestBody': {'content': {'application/json': {'example': {'scope': 'failed'}}}}, 'responses': {'200': {'description': 'Indexation lancée', 'content': {'application/json': {'example': {'documents': 3, 'datasets': 2}}}}, '400': {'description': 'scope invalide'}, '403': {'$ref': '#/components/responses/Forbidden'}, '404': {'description': 'Moteur introuvable'}, '502': {'description': 'Moteur injoignable'}}}},
        '/api/admin/rag/ecs': {'get': {'tags': ['Moteur RAG'], 'summary': 'EC reliés à un cours Moodle et état de leurs documents indexés (admin)', 'responses': {'200': {'description': 'EC', 'content': {'application/json': {'example': {'ecs': [{'ec_id': 12, 'ec_code': 'AES1111', 'ec_name': 'Droit constitutionnel', 'ready': 8, 'indexing': 1, 'failed': 0}]}}}}, '403': {'$ref': '#/components/responses/Forbidden'}, '409': {'description': 'Aucun moteur RAG en service'}}}},
        '/api/admin/rag/sync/ec': {'post': {'tags': ['Moteur RAG'], 'summary': "Indexer les documents Moodle d'un EC — simulation par défaut (admin)", 'description': "Un EC par appel (l'interface boucle avec progression). Documents visibles et exploitables du cours Moodle de même code (PDF, DOCX, DOC, TXT, chapitres de livre) ; un fichier est reconnu par son adresse Moodle, une date ou une taille différente le fait ré-indexer (la nouvelle version arrive avant le retrait de l'ancienne). `dry_run` (défaut true) : rapport sans rien envoyer. Extraction rapide « Plain Text », reprise automatique en OCR (DeepDOC) si aucun texte. La première indexation réelle débloque l'indexation automatique.", 'requestBody': {'required': True, 'content': {'application/json': {'example': {'ec_code': 'AES1111', 'dry_run': True}}}}, 'responses': {'200': {'description': 'Rapport', 'content': {'application/json': {'example': {'ec_code': 'AES1111', 'instance': 'Promo13 SEJA', 'documents': 9, 'to_add': ['Chapitre 1.pdf'], 'to_update': [], 'to_retry': [], 'to_remove': [], 'unchanged': 8, 'indexing': 0, 'failed': 0, 'bytes_to_send': 524288, 'dry_run': True}}}}, '403': {'$ref': '#/components/responses/Forbidden'}, '404': {'description': 'EC introuvable'}, '409': {'description': 'Aucun moteur RAG en service'}, '502': {'description': 'Moodle ou moteur injoignable'}}}},
        '/api/admin/rag/engines/{engine_id}/auto-index': {'post': {'tags': ['Moteur RAG'], 'summary': "Activer / désactiver l'indexation automatique (admin)", 'description': "Indexation permanente par le service cei-moodle-sync (chaque cours relu environ toutes les 30 min, quelques fichiers par passage). Refusée (409) tant qu'aucune indexation réelle n'a été faite après simulation.", 'parameters': [{'name': 'engine_id', 'in': 'path', 'required': True, 'schema': {'type': 'integer'}}], 'requestBody': {'required': True, 'content': {'application/json': {'example': {'enabled': True}}}}, 'responses': {'200': {'description': 'Moteur mis à jour'}, '403': {'$ref': '#/components/responses/Forbidden'}, '404': {'description': 'Moteur introuvable'}, '409': {'description': 'Première indexation réelle requise'}}}},
        '/api/rag/ecs/{ec_id}/documents': {'get': {'tags': ['Moteur RAG'], 'summary': "Documents indexés d'un EC (professeur affecté ou admin)", 'description': "Sert à signaler dans « Générer Suggestions → Depuis Moodle » les documents indexés. `active`=false si aucun moteur en service. Les documents indexés cochés sont transmis à l'IA sous forme de passages numérotés [S1]…, répartis sur tout le contenu (ou ciblés par `rag_focus`), au lieu du texte brut tronqué.", 'parameters': [{'name': 'ec_id', 'in': 'path', 'required': True, 'schema': {'type': 'integer'}}], 'responses': {'200': {'description': 'Documents', 'content': {'application/json': {'example': {'active': True, 'documents': [{'id': 3, 'ec_id': 12, 'fileurl': 'https://…/pluginfile.php/…/cours.pdf', 'filename': 'cours.pdf', 'title': 'cours.pdf', 'module': 'Supports', 'status': 'ready', 'chunks': 42, 'error': None}]}}}}, '403': {'$ref': '#/components/responses/Forbidden'}, '404': {'description': 'EC introuvable'}}}},
        '/api/admin/rag/engines/{engine_id}/datasets/{dataset_id}/documents': {'get': {'tags': ['Moteur RAG'], 'summary': "Détail d'une base documentaire : état de chaque document (admin)", 'description': "Lu en direct dans RAGFlow et complété par l'origine Moodle connue de CEI. `state` : ready | running | queued | failed. Un document que RAGFlow annonce « en cours » alors qu'il attend son tour (« N tasks are ahead in the queue ») est rendu `queued` avec `queue_position`. `duration` (s) seulement pour les documents prêts ; `error` = cause lisible pour les échecs. Tri : échecs, en cours, en attente, prêts.", 'parameters': [{'name': 'engine_id', 'in': 'path', 'required': True, 'schema': {'type': 'integer'}}, {'name': 'dataset_id', 'in': 'path', 'required': True, 'schema': {'type': 'string'}}], 'responses': {'200': {'description': 'Documents', 'content': {'application/json': {'example': {'dataset_id': '5e79…', 'ec_code': 'AES1111', 'ec_name': 'Droit constitutionnel', 'counts': {'failed': 0, 'running': 1, 'queued': 12, 'ready': 9}, 'documents': [{'id': '6280…', 'name': 'Séquence 1.pdf', 'state': 'running', 'progress': 0.71, 'chunks': 0, 'size': 677382, 'duration': None, 'queue_position': None, 'module': 'Séquence 1', 'section': 'Supports', 'layout': 'Plain Text', 'attempts': 0, 'error': None, 'last_message': 'Embedding chunks…', 'from_moodle': True}]}}}}, '403': {'$ref': '#/components/responses/Forbidden'}, '404': {'description': 'Moteur introuvable'}, '502': {'description': 'Moteur injoignable'}}}},
        '/api/admin/ec_assignments/overview': {'get': {'tags': ['Formations'], 'summary': 'Vue légère de la page Affectations EC (admin)', 'description': "En un appel : EC actifs (id, code, intitulé, code d'UE) avec leurs affectations (id, professeur, type responsable/tuteur), et la liste des professeurs (id, nom, email, actif). Colonnes seules, sans objets complets.", 'responses': {'200': {'description': 'EC et professeurs', 'content': {'application/json': {'example': {'ecs': [{'id': 12, 'code': 'AES1111', 'name': 'Droit constitutionnel', 'ue_code': 'AES111', 'assignments': [{'id': 3, 'professor_id': 40, 'kind': 'tuteur'}]}], 'professors': [{'id': 40, 'full_name': 'Awa Doucouré', 'email': 'awa.doucoure@unchk.edu.sn', 'is_active': True}]}}}}, '403': {'$ref': '#/components/responses/Forbidden'}}}},
        "/api/admin/moodle/courses": {"get": {
            "tags": ["Moodle"], "summary": "Correspondance cours Moodle ↔ EC CEI (admin)",
            "description": "Un cours Moodle correspond à un EC CEI quand son `shortname` est égal au code de l'EC. Sans `instance_id` : toutes les plateformes actives, avec les codes présents sur plusieurs plateformes (`duplicate_codes`). Une plateforme injoignable est listée dans `errors` sans bloquer les autres.",
            "parameters": [{"name": "instance_id", "in": "query", "required": False, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Correspondances", "content": {"application/json": {"example": {
                "counts": {"instances": 1, "matched": 70, "moodle_courses_without_ec": 48, "ecs_without_moodle_course": 21, "duplicate_codes": 0},
                "matched": [{"instance_id": 1, "instance": "Promo13 SEJA (préprod)", "moodle_course_id": 93, "shortname": "AES1111", "fullname": "Droit constitutionnel...", "ec_id": 12, "ec_code": "AES1111", "ec_name": "...", "ue_id": 4, "ue_code": "AES111"}],
                "moodle_courses_without_ec": [], "ecs_without_moodle_course": ["MIC2311"], "duplicate_codes": {}, "errors": []
            }}}}, "403": {"$ref": "#/components/responses/Forbidden"}, "503": {"description": "Synchronisation désactivée"}}
        }},
        "/api/lti/jwks": {"get": {
            "tags": ["Moodle"], "summary": "LTI 1.3 — clé publique de CEI (JWKS)", "security": [],
            "description": "À renseigner dans Moodle comme « Keyset URL » de l'outil CEI : Moodle y vérifie la signature des demandes de jeton de service de CEI (dépôt des notes). Clé RSA générée au premier usage, propre à chaque serveur (lti_private.pem, non versionnée).",
            "responses": {"200": {"description": "JWKS", "content": {"application/json": {"example": {"keys": [{"kty": "RSA", "kid": "3bd7e154d2b90a0b", "alg": "RS256", "use": "sig", "n": "...", "e": "AQAB"}]}}}}}
        }},
        "/api/lti/login": {"get": {
            "tags": ["Moodle"], "summary": "LTI 1.3 — connexion initiée par Moodle (initiate login URL)", "security": [],
            "description": "Appelée par Moodle (GET ou POST) quand un utilisateur ouvre l'activité « Examens CEI ». Retrouve la plateforme par iss + client_id, mémorise state/nonce (Redis, 5 min, usage unique) et redirige vers /mod/lti/auth.php de Moodle (form_post).",
            "parameters": [{"name": n, "in": "query", "schema": {"type": "string"}} for n in ("iss", "client_id", "login_hint", "lti_message_hint", "target_link_uri", "lti_deployment_id")],
            "responses": {"302": {"description": "Redirection vers Moodle"}, "400": {"description": "Plateforme non configurée (page HTML)"}}
        }},
        "/api/lti/launch": {"post": {
            "tags": ["Moodle"], "summary": "LTI 1.3 — lancement (tool URL / redirection URI)", "security": [],
            "description": "Reçoit id_token + state de Moodle. Vérifie la signature (clés publiques de Moodle), l'audience, l'émetteur, le nonce, le déploiement, la version 1.3.0 et le type LtiResourceLinkRequest. Personne identifiée par l'email (même règle que le SSO : compte créé si connue de Moodle), aucun EC requis (on ouvre le tableau de bord). Adresse de retour : launch_presentation.return_url si elle est sur la plateforme, sinon la page du cours. Répond une page HTML qui ouvre la session via /api/lti/session (ou, si Moodle l'affiche dans un cadre, un bouton qui passe CEI en pleine fenêtre). Retient le type_id de l'outil depuis le claim AGS.",
            "requestBody": {"required": True, "content": {"application/x-www-form-urlencoded": {"schema": {"type": "object", "properties": {"id_token": {"type": "string"}, "state": {"type": "string"}}}}}},
            "responses": {"200": {"description": "Page HTML d'ouverture"}, "400": {"description": "Lancement refusé (page HTML explicative)"}}
        }},
        "/api/lti/session": {"get": {
            "tags": ["Moodle"], "summary": "LTI 1.3 — ouverture de la session CEI", "security": [],
            "description": "Échange le code à usage unique (2 min) produit par le lancement contre la session CEI (cookies cei_refresh et cei_logged_in, comme la connexion normale) puis mène à /lti/enter, qui garde l'adresse de retour vers Moodle et ouvre le tableau de bord du rôle (étudiant, enseignant, admin…). La flèche Retour du navigateur, le bouton « Retour à Moodle » et la déconnexion ramènent au cours Moodle.",
            "parameters": [{"name": "code", "in": "query", "required": True, "schema": {"type": "string"}}],
            "responses": {"200": {"description": "Page HTML + cookies de session"}, "400": {"description": "Code expiré ou déjà utilisé"}}
        }},
        "/api/lti/register": {"get": {
            "tags": ["Moodle"], "summary": "LTI 1.3 — enregistrement dynamique de CEI dans Moodle", "security": [],
            "description": "Adresse à coller une fois dans Moodle (Gérer les outils → URL de l'outil → Ajouter LTI Advantage). Moodle l'ouvre avec openid_configuration et registration_token ; CEI s'enregistre (connexion, redirection, JWKS, services de notes, nom et email) et retient seul l'identifiant client et le déploiement (= type_id). Seules les plateformes déjà déclarées dans CEI sont acceptées ; CEI ne contacte que leur adresse.",
            "parameters": [{"name": "openid_configuration", "in": "query", "required": True, "schema": {"type": "string"}},
                           {"name": "registration_token", "in": "query", "schema": {"type": "string"}}],
            "responses": {"200": {"description": "Page HTML (postMessage org.imsglobal.lti.close)"}, "400": {"description": "Plateforme non déclarée ou refus Moodle (page HTML)"}}
        }},
        "/api/moodle/webhook/{instance_id}": {"post": {
            "tags": ["Moodle"], "summary": "Webhook facultatif : Moodle prévient CEI d'un changement", "security": [],
            "description": "Appelé par l'extension Moodle local_webhooks (WebHooks, Valentin Popov, 3.0.5 — installée sur la préproduction) pour les 14 événements renvoyés par GET …/webhook. Sans extension, CEI surveille lui-même Moodle (auto_sync_enabled), qui reste le filet de sécurité. Mesuré en préproduction : cours synchronisé ~1 min 25 s après l'événement. Authentifié par le secret de la plateforme (paramètre token, en-tête X-CEI-Webhook-Token ou champ token). Corps JSON : un événement Moodle, une liste, ou {events:[...]} (champs standard eventname, courseid…). Événements de cours, d'inscription et de rôle → synchronisation du cours (maquette si nouveau cours, comptes, inscriptions, affectations, activité CEI) ; catégories → maquette. Regroupement : une seule synchronisation par cours, 60 s après son dernier événement. Répond 202 immédiatement.",
            "parameters": [{"name": "instance_id", "in": "path", "required": True, "schema": {"type": "integer"}},
                           {"name": "token", "in": "query", "schema": {"type": "string"}}],
            "requestBody": {"content": {"application/json": {"example": {"eventname": "\\core\\event\\user_enrolment_created", "courseid": 93, "relateduserid": 8976}}}},
            "responses": {"202": {"description": "Mis en file", "content": {"application/json": {"example": {"queued": 1, "ignored": 0}}}}, "401": {"description": "Secret invalide"}}
        }},
        "/api/admin/moodle/instances/{instance_id}/webhook": {"get": {
            "tags": ["Moodle"], "summary": "Adresse du webhook à déclarer dans Moodle (admin)",
            "description": "Crée le secret au premier appel. POST : nouveau secret (l'ancienne adresse cesse de fonctionner).",
            "parameters": [{"name": "instance_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Adresse", "content": {"application/json": {"example": {"url": "https://preprod-cei.unchk.sn/api/moodle/webhook/1?token=…", "events": ["\\core\\event\\course_created"], "last_received_at": None}}}}}
        }},
        "/api/admin/moodle/instances/{instance_id}/auto-sync/run": {"post": {
            "tags": ["Moodle"], "summary": "Lancer tout de suite une synchronisation complète (admin)",
            "description": "Demande au service cei-moodle-sync (processus dédié, jamais l'API web) une synchronisation complète : maquette puis tous les cours de la plateforme, lancée au passage suivant (≤ 30 s) — celle qui tourne aussi chaque nuit à 1 h UTC. 409 si déjà demandée ou en cours. En temps normal, la surveillance des changements (auto_sync_enabled) synchronise seule chaque cours modifié.",
            "parameters": [{"name": "instance_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"202": {"description": "Lancée"}, "409": {"description": "Déjà en cours"}}
        }},
        "/api/admin/moodle/lti/tool-config": {"get": {
            "tags": ["Moodle"], "summary": "LTI 1.3 — valeurs à saisir dans Moodle pour enregistrer CEI (admin)",
            "responses": {"200": {"description": "URLs", "content": {"application/json": {"example": {
                "moodle_menu_url": "https://preprod-cei.unchk.sn/api/auth/from-moodle", "registration_url": "https://preprod-cei.unchk.sn/api/lti/register", "tool_url": "https://preprod-cei.unchk.sn/api/lti/launch", "initiate_login_url": "https://preprod-cei.unchk.sn/api/lti/login",
                "redirection_uris": "https://preprod-cei.unchk.sn/api/lti/launch", "public_keyset_url": "https://preprod-cei.unchk.sn/api/lti/jwks",
                "lti_version": "LTI 1.3", "public_key_type": "Keyset URL"}}}}, "403": {"$ref": "#/components/responses/Forbidden"}}
        }},
        "/api/admin/moodle/lti/grades": {"get": {
            "tags": ["Moodle"], "summary": "Examens aux résultats publiés et état du dépôt de leurs notes dans Moodle (admin)",
            "responses": {"200": {"description": "Liste", "content": {"application/json": {"example": {"exams": [{"exam_id": 12, "title": "Partiel 1", "ec_id": 76, "pushed_at": "2026-11-05T10:00:00+00:00", "pushed_count": 312, "last_error": None}]}}}}}
        }},
        "/api/admin/moodle/lti/grades/{exam_id}": {"post": {
            "tags": ["Moodle"], "summary": "Déposer les notes publiées d'un examen dans le carnet Moodle (LTI AGS, admin)",
            "description": "Automatique à la publication des résultats (PUT /api/online_exams/{id}/publish-results) ; ceci sert au rattrapage. Crée si besoin la colonne « Examen CEI – titre » (resourceId cei-exam-<id>, sur 20) dans le cours Moodle de l'EC, puis dépose la note de chaque étudiant inscrit au cours (identifiant Moodle retrouvé par email). dry_run vaut true par défaut.",
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "requestBody": {"content": {"application/json": {"schema": {"type": "object", "properties": {"dry_run": {"type": "boolean", "default": True}}}}}},
            "responses": {"200": {"description": "Bilan", "content": {"application/json": {"example": {"dry_run": False, "exam_id": 12, "pushed": 312, "not_in_moodle": ["x@unchk.edu.sn"], "skipped": None, "error": None}}}},
                          "502": {"description": "Moodle refuse (jeton de service ou notes)"}}
        }},
        "/api/admin/moodle/calendar/sync": {"post": {
            "tags": ["Moodle"], "summary": "Publier les dates d'examen dans les calendriers Moodle (rattrapage, admin)",
            "description": "Automatique en temps normal : la création, la modification (titre, horaire, prolongation) et la suppression d'un examen publient, remplacent ou retirent en arrière-plan un événement de cours « Examen CEI : titre » dans le cours Moodle de l'EC du sujet (même code), sans jamais bloquer CEI si Moodle est indisponible. Cette route rattrape les examens planifiés ou en cours non terminés (examens antérieurs à la fonctionnalité, panne Moodle). dry_run vaut true par défaut. Moodle ne sachant déplacer un événement que d'un jour, un changement d'heure ou de durée remplace l'événement.",
            "requestBody": {"content": {"application/json": {"schema": {"type": "object", "properties": {"dry_run": {"type": "boolean", "default": True}}}}}},
            "responses": {"200": {"description": "Bilan", "content": {"application/json": {"example": {
                "dry_run": False, "created": ["Examen AES1111 (02/11/2026 09:00 UTC)"], "updated": [], "unchanged": [], "removed": [],
                "skipped": [{"exam": "Examen X (…)", "reason": "aucun cours Moodle MIC2101"}], "errors": []
            }}}}, "403": {"$ref": "#/components/responses/Forbidden"}}
        }},
        "/api/admin/moodle/sync/structure": {"post": {
            "tags": ["Moodle"], "summary": "Créer la maquette manquante depuis les catégories Moodle (admin)",
            "description": (
                "Cours rangés hors du schéma habituel (listés dans `off_schema` avec la règle appliquée) : sans niveau → niveau déduit du nom (Licence/Master N) ou « Hors niveau » ; "
                "sans semestre → « Hors semestre » (numéro 0), une UE par sous-catégorie ; catégorie seule (TEST, Cours magistral…) → formation = cette catégorie, une UE et un EC au nom du cours. "
                "La formation créée porte [moodle:plateforme:catégorie] dans sa description pour être retrouvée. "
                "Les catégories Moodle reproduisent la maquette : Formation > Niveau > Semestre > UE > cours. Chaque cours Moodle sans EC "
                "CEI devient un EC (code et nom du cours), avec au besoin son UE (identifiée par sa catégorie Moodle, code selon la "
                "convention existante : AES1111 → AES111, cours transversaux → UN/<filière>, sinon d'après « UE n »), son semestre et sa "
                "formation (<niveau>-<filière>, nom de la catégorie). Une formation au nom provisoire « … — créée depuis Moodle » reçoit "
                "son vrai nom. Les cours hors de cette structure (tests, cours magistral) sont ignorés. UE et EC créés marqués "
                "`values_confirmed=false` (crédits, coefficients, CC/EX par défaut) jusqu'à l'import de la maquette officielle. "
                "Uniquement additif ; `dry_run` vaut `true` par défaut."
            ),
            "requestBody": {"content": {"application/json": {"schema": {"type": "object", "properties": {
                "instance_id": {"type": "integer", "description": "Plateforme ciblée ; absent → toutes les plateformes actives"},
                "dry_run": {"type": "boolean", "default": True}}}}}},
            "responses": {"200": {"description": "Bilan par plateforme", "content": {"application/json": {"example": {
                "dry_run": True, "instances": [{"instance_id": 1, "instance": "Promo13 SEJA (préprod)",
                    "formations": ["L1-SEG (Sciences économiques et de gestion)"], "formations_renamed": ["L1-SPO → Science politique"],
                    "semesters": ["L1-SEG S1"], "ues": ["SEG111 (L1-SEG S1 — UE 1 : Fondamentaux en Gestion)"], "ecs": ["SEG1111"],
                    "ue_links": 30, "skipped": [{"code": "TEST-DITSI", "reason": "hors maquette (TEST)"}]}]
            }}}}, "403": {"$ref": "#/components/responses/Forbidden"}}
        }},
        "/api/admin/moodle/sync/course": {"post": {
            "tags": ["Moodle"], "summary": "Synchroniser UN cours Moodle vers CEI (admin)",
            "description": (
                "Enseignants : rôle CEI lu dans Moodle, sans réglage — éditeur (moodle/course:manageactivities) → responsable, non éditeur → tuteur, "
                "et dans un cours sans éditeur ses enseignants sont responsables ; `teachers` renvoie "
                "`responsables`, `tuteurs`, `ignored`, `no_editor_fallback` et `kind_changed` (affectations venues de Moodle dont le rôle change). "
                "Un cours par appel (~10 s pour ~3 400 inscrits) — boucler sur `/api/admin/moodle/courses`. Mêmes règles que la "
                "connexion SSO : **enseignants** du cours → compte professeur créé s'il manque, compte étudiant qui enseigne → "
                "professeur, affectation à l'EC ; **étudiants** → compte créé s'il manque (formation depuis le département Moodle), "
                "formation complétée si vide, inscription à l'UE de l'EC. Comptes créés sans mot de passe CEI (connexion par SSO). Département Moodle sans formation CEI → formation créée automatiquement (`<niveau>-<département>`, niveau et pôle repris du cours ; liste dans `students.formations_created`). "
                "**Mises à jour et retraits** : nom et formation repris de Moodle pour les comptes créés depuis Moodle "
                "(`students.names_updated`, `students.formation_changed`) ; inscription à l'UE retirée quand l'étudiant n'est plus dans "
                "aucun cours Moodle de l'UE (`students.enrollments_removed`), affectation EC retirée quand l'enseignant n'enseigne plus "
                "le cours (`teachers.assignments_removed`) — uniquement pour les liens créés par la synchronisation (`source='moodle'`), "
                "jamais ceux saisis à la main ou importés d'Excel. Aucun compte, copie, note ni tentative supprimés. Retraits suspendus "
                "(`students.removal_suspended`) si plus d'un tiers des inscrits Moodle de l'UE (et plus de 20) disparaissent d'un coup, "
                "ou si la liste Moodle est vide. Aucun rôle autre qu'étudiant → professeur modifié. "
                "`dry_run` vaut `true` par défaut — rien n'est écrit tant qu'il n'est pas explicitement `false`. Les listes d'emails permettent de dédoublonner un bilan sur plusieurs cours : en simulation, un même étudiant absent de CEI apparaît dans chacun de ses cours."
            ),
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["ec_code"],
                "properties": {"ec_code": {"type": "string", "example": "AES1111"},
                               "instance_id": {"type": "integer", "description": "Plateforme ciblée ; absent → première plateforme active ayant ce cours"},
                               "dry_run": {"type": "boolean", "default": True}}
            }}}},
            "responses": {"200": {"description": "Bilan du cours", "content": {"application/json": {"example": {
                "dry_run": True, "instance_id": 1, "instance": "Promo13 SEJA (préprod)", "ec_code": "AES1111", "ue_code": "AES111", "moodle_course_id": 93,
                "teachers": {"moodle": 11, "created": 10, "upgraded": 0, "assignments_added": 10, "other_role": [],
                             "created_emails": ["tuteur@unchk.edu.sn"], "upgraded_emails": []},
                "students": {"moodle": 3346, "created": 127, "enrollments_added": 127, "already_enrolled": 3219, "formation_filled": 0,
                             "other_role": 0, "without_formation": {"SPO": ["etudiant.spo@unchk.edu.sn"]},
                             "created_emails": ["etudiant@unchk.edu.sn"], "enrolled_emails": ["etudiant@unchk.edu.sn"], "formation_filled_emails": []}
            }}}}, "400": {"description": "ec_code manquant"}, "403": {"$ref": "#/components/responses/Forbidden"},
                "404": {"description": "EC ou cours Moodle introuvable"}, "502": {"description": "Erreur Moodle"}}
        }},
        "/api/moodle/ecs": {"get": {
            "tags": ["Moodle"], "summary": "Mes EC disposant d'un cours Moodle (professeur/admin)",
            "description": "Professeur : ses EC affectés (ECAssignment) qui ont un cours Moodle du même code. Admin : tous les EC concernés. Ne dépend pas d'un compte Moodle du professeur. Chaque EC porte aussi sa formation, son pôle et le niveau des étudiants déduit de la maquette (`student_level`, ex. « Licence 1 », null si indéterminable) : l'onglet « Depuis Moodle » de Générer Suggestions n'a donc pas à les demander.",
            "responses": {"200": {"description": "EC", "content": {"application/json": {"example": {
                "ecs": [{"ec_id": 12, "ec_code": "AES1111", "ec_name": "...", "ue_code": "AES111", "instance": "Promo13 SEJA",
                         "moodle_course_id": 93, "moodle_course_name": "Droit constitutionnel...",
                         "formation_id": 39, "formation_code": "L1-AES", "formation_name": "Administration économique et sociale",
                         "pole_id": 3, "pole_name": "SEJA", "student_level": "Licence 1"}]
            }}}}, "403": {"$ref": "#/components/responses/Forbidden"}}
        }},
        "/api/moodle/ecs/{ec_id}/materials": {"get": {
            "tags": ["Moodle"], "summary": "Fichiers de cours Moodle d'un EC (professeur affecté/admin)",
            "description": "Fichiers exploitables par l'IA (PDF, DOCX, DOC, TXT, chapitres HTML des Livres) du cours Moodle de l'EC, issus de `core_course_get_contents`. Les autres fichiers du cours sont aussi listés avec `supported=false` (affichés grisés, refusés à l'extraction). `title` = titre du chapitre pour un Livre, sinon le nom du fichier. Les `fileurl` renvoyées (supported=true) sont celles à passer dans `moodle_files` de `/api/ai/generate-exam-suggestions`.",
            "parameters": [{"name": "ec_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Fichiers", "content": {"application/json": {"example": {
                "ec_id": 12, "ec_code": "AES1111", "moodle_course_id": 93, "moodle_course_name": "...", "max_total_mb": 50,
                "materials": [{"fileurl": "https://.../webservice/pluginfile.php/724/mod_resource/content/0/cours.pdf", "filename": "cours.pdf", "title": "cours.pdf", "supported": True,
                               "extension": "pdf", "filesize": 204800, "section": "Séquence 1", "module": "Support de cours", "modname": "folder", "visible": True}]
            }}}}, "403": {"$ref": "#/components/responses/Forbidden"}, "404": {"description": "EC ou cours Moodle introuvable"}}
        }},

        "/api/ai/generate-exam-suggestions": {"post": {
            "tags": ["Intelligence Artificielle"],
            "summary": "Générer des suggestions d'examens depuis un ou plusieurs cours",
            "description": (
                "Upload d'un ou plusieurs cours (PDF/DOCX/TXT) via le champ répété `course_files`. Chaque fichier est "
                "extrait séparément puis concaténé avec un séparateur `--- Fichier: <nom> ---` avant analyse — utile "
                "pour un support réparti en plusieurs documents (poly + TD + annales). Taille cumulée max 50 Mo. "
                "L'IA détecte la discipline, analyse le contenu et génère 3 suggestions adaptées. Le domaine détecté "
                "est transmis pour la génération complète. "
                "`difficulty` et `duration` sont des contraintes de l'enseignant, jamais laissées à la discrétion de "
                "l'IA — les 3 suggestions renvoyées ont TOUJOURS exactement ces valeurs (écrasées côté serveur même "
                "si le modèle en propose d'autres).\n\n"
                "**Source Moodle (alternative ou complément à l'upload)** : `moodle_ec_id` + `moodle_files` (champ répété, "
                "URLs issues de `GET /api/moodle/ecs/{ec_id}/materials`). Le serveur vérifie que l'EC appartient au "
                "professeur, re-résout la liste des fichiers du cours Moodle et refuse toute URL qui n'en fait pas partie. "
                "Au moins une source requise : `course_files` OU `moodle_ec_id`+`moodle_files`. "
                "Un fichier Moodle inexploitable (téléchargement refusé, aucun texte) est ignoré et listé dans "
                "`moodle_skipped` de la réponse ; erreur 502 uniquement si aucune source ne donne de texte.\n\n"
                "**Moteur RAG** (si un moteur est en service) : les fichiers Moodle cochés déjà indexés ne sont pas "
                "téléchargés ; l'IA reçoit des passages numérotés [S1]…[Sn] répartis sur TOUT leur contenu (ou les plus "
                "pertinents pour `rag_focus`), avec des règles d'ancrage (rien hors des passages). Chaque suggestion "
                "porte `sources` (passages cités, vérifiés côté serveur) et `rag_passages` (leur texte, à renvoyer tel "
                "quel dans la suggestion à `/api/subjects/generate-full-exam`, qui ancre alors le sujet complet et son "
                "barème dans ces passages). La réponse liste `rag_sources` (id, fichier, extrait). Moteur injoignable : "
                "extraction classique, sans erreur.\n\n"
                "**Contrôle anti-invention (thème)** : avec `rag_focus`, l'IA vérifie que les passages retrouvés traitent réellement du thème "
                "(le score de RAGFlow ne suffit pas). Thème non couvert → **422** `{not_covered: true, error, rag_sources}` au lieu de "
                "suggestions inventées. Résultat du contrôle dans `rag_coverage` ({covered, reason} ; covered=null si l'IA n'a pas pu vérifier)."
            ),
            "requestBody": {"required": True, "content": {"multipart/form-data": {"schema": {
                "type": "object",
                "properties": {
                    "course_files":  {"type": "array", "items": {"type": "string", "format": "binary"}, "description": "Un ou plusieurs fichiers de cours PDF/DOCX/TXT (champ répété), 50 Mo cumulés max"},
                    "moodle_ec_id":  {"type": "integer", "description": "EC dont le cours Moodle (même code) fournit la matière"},
                    "moodle_files":  {"type": "array", "items": {"type": "string"}, "description": "fileurl Moodle à extraire (champ répété)"},
                    "rag_focus":     {"type": "string", "description": "Moteur RAG : chapitre ou thème à cibler dans les documents indexés (facultatif ; vide = tout le cours)"},
                    "difficulty":    {"type": "string", "enum": ["Facile","Moyen","Difficile"], "default": "Moyen"},
                    "student_level": {"type": "string", "example": "Licence 3"},
                    "exam_type":     {"type": "string", "example": "QCM"},
                    "duration":      {"type": "integer", "default": 90, "minimum": 15, "maximum": 480, "description": "Durée d'examen souhaitée (minutes), fixée par l'enseignant — pas générée par l'IA"}
                }
            }}}},
            "responses": {"200": {"description": "Suggestions générées", "content": {"application/json": {"schema": {
                "type": "object",
                "properties": {
                    "course_summary":  {"type": "string"},
                    "detected_domain": {"type": "string", "example": "Réseaux informatiques"},
                    "main_topics":     {"type": "array", "items": {"type": "string"}},
                    "suggestions": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "title":              {"type": "string"},
                                "description":        {"type": "string"},
                                "exam_type":          {"type": "string"},
                                "duration":           {"type": "integer"},
                                "difficulty":         {"type": "string"},
                                "key_points":         {"type": "array", "items": {"type": "string"}},
                                "questions_examples": {"type": "array", "items": {"type": "string"}},
                                "grading_criteria":   {"type": "string"},
                                "detected_domain":    {"type": "string"},
                                "student_level":      {"type": "string"}
                            }
                        }
                    }
                }
            }}}}}
        }},
        "/api/subjects/generate-full-exam": {"post": {
            "tags": ["Intelligence Artificielle"],
            "summary": "Générer un sujet complet depuis une suggestion",
            "description": (
                "Prend un objet suggestion (issu de generate-exam-suggestions) et génère un sujet complet avec questions numérotées et barème. "
                "**Moteur RAG** : si la suggestion porte `rag_passages`, le sujet et le barème sont ancrés dans ces passages (source [Sx] citée "
                "dans le barème), puis chaque réponse attendue est vérifiée contre le passage cité. Résultat dans `grounding` : "
                "{checked, status: ok|partial, unsupported: [{question, title, cited, reason}]} — questions signalées à l'enseignant, jamais retirées. "
                "La réponse porte aussi `rag_passages` (les passages utilisés), à renvoyer tels quels à `create-from-suggestion` pour que la correction IA du sujet enregistré s'appuie sur le même cours. "
                "`suggestion.question_types` peut inclure \"Questions dépendantes (sous-questions liées)\" (marqueur [SUBOPEN]) — exercices en "
                "plusieurs parties a/b/c où chaque sous-question s'appuie explicitement sur le résultat de la précédente ; le barème généré "
                "applique systématiquement la règle de l'erreur reportée. `suggestion.grading_criteria`, s'il est fourni (éventuellement "
                "adapté par l'enseignant avant génération), guide la répartition des points du barème détaillé. "
                "`suggestion.difficulty` reste la tendance dominante de l'examen, mais les questions individuelles couvrent TOUJOURS un mélange "
                "des trois niveaux (Facile/Moyen/Difficile) — chaque titre de question porte un second marqueur juste après son marqueur de "
                "type, ex. `[QCM] [Difficile]`, visible dans `content` pour l'enseignant mais retiré automatiquement de l'affichage étudiant "
                "côté frontend (comme les marqueurs [QCM]/[VF]/[OUVERT]). "
                "**Questions écartées et refaites** (types réponse courte, numérique, cloze, appariement, association, tri, ordre, trous) : une question qui "
                "répète une question déjà retenue du même type (ressemblance du texte ≥ 50 %), une réponse courte dont la réponse attendue est écrite sous la question, "
                "un calcul numérique qui utilise un nombre absent de l'énoncé, ou un champ cloze dont le type ne correspond pas à la réponse du barème est refaite seule ; "
                "les lignes « 1. … » sous une question deviennent des puces (jamais lues comme des questions de plus à l'import). "
                "**Contrôle de chaque question générée** : une question sans propositions, sans bonne réponse lisible dans le barème, ou dont le barème est resté "
                "le modèle de format (« Bonne réponse : X) — [justification courte] ») est refaite seule (jusqu'à 2 fois) ; si elle reste défectueuse, la réponse "
                "porte `type_warnings` : [\"Question 5 : moins de 2 propositions … Corrigez-la dans la prévisualisation avant d'enregistrer.\"] — jamais de clé de réponse inventée en silence. "
                "`suggestion.total_points` (défaut 20) et `suggestion.points_by_type` (Retour Atelier CEI 7/08 — barème choisi par "
                "l'enseignant, plus jamais réparti également par l'IA) remplacent le total fixe à 20 points d'origine : si plusieurs types de "
                "questions sont sélectionnés, `points_by_type` (ex. `{\"qcm\": 8, \"open\": 12}`) impose le nombre de points de CHAQUE partie ; "
                "un type absent de `points_by_type` (ou toute la clé si omise) retombe sur une répartition égale entre les types sélectionnés. "
                "**La note demandée (`total_points`) est TOUJOURS la somme du sujet généré** (01/12/2026) : les parts par type servent de proportions, "
                "ramenées au total en entiers au plus fort reste ; si des questions doivent être retirées, les points sont redistribués par pas de 0,25 pt "
                "(jamais 1,11 pt). Les types sont reconnus par leur libellé exact (« Champs à compléter (cloze) » ne déclenche plus « Texte à trous » ; "
                "« QCM (plusieurs réponses) » donne [QCM_MULTI]). Barème d'un QCM à plusieurs réponses : « Bonnes réponses : D), E) » ; par défaut crédit partiel "
                "((bonnes cochées − fausses) / nombre de bonnes) ; la ligne « Notation : tout ou rien » sous la question n'accorde les points que si EXACTEMENT les bonnes "
                "cases sont cochées (règle « 2 points si les 2 vraies sont cochées »). Le Markdown (**gras**) est retiré du barème avant lecture des clés. La relecture des réponses contrôle aussi remise en ordre, classement, "
                "réponse courte et réponse numérique : une divergence n'est retenue que si une seconde lecture soignée la confirme (remise en ordre et classement : "
                "les deux lectures doivent retrouver la clé) ; la question est alors refaite, puis RETIRÉE (et signalée) si elle reste contestée après 4 tours — "
                "jamais livrée « à relire ». Deux tours de relecture propres d'affilée sont exigés ; la génération peut durer plusieurs minutes. "
                "Retour Atelier CEI 7/08 (correctif) — `question_count` (1 à 100, défaut 20) est désormais généré PAR LOTS, quelques questions à "
                "la fois par type plutôt qu'en un seul appel IA géant : élimine les trous de numérotation, titres corrompus et écarts de barème "
                "observés au-delà d'une trentaine de questions demandées en un seul bloc. Le nombre exact de questions et la somme exacte des "
                "points sont désormais garantis par le serveur (jamais recalculés à partir de ce que l'IA a écrit). Au-delà de 50 questions, le "
                "temps de génération augmente sensiblement (plusieurs appels IA séquentiels) — le frontend affiche un avertissement au-delà de "
                "ce seuil sans bloquer la génération."
            ),
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["suggestion"],
                "properties": {"suggestion": {"type": "object", "description": "Objet suggestion retourné par generate-exam-suggestions, avec grading_criteria/total_points/points_by_type optionnellement adaptés par l'enseignant", "properties": {
                    "question_count":  {"type": "integer", "default": 20, "minimum": 1, "maximum": 100, "description": "Nombre total de questions à générer (réparti entre les types sélectionnés), généré par lots côté serveur"},
                    "total_points":    {"type": "integer", "default": 20, "minimum": 1, "maximum": 200, "description": "Barème total de l'examen généré, choisi par l'enseignant"},
                    "points_by_type":  {"type": "object", "description": "Points par type de question sélectionné (clés : qcm, qcm_multi, vf, appariement, code, open, subopen) — doit sommer à total_points si plusieurs types sont sélectionnés", "additionalProperties": {"type": "integer"}}
                }}}
            }}}},
            "responses": {"200": {"description": "Sujet généré", "content": {"application/json": {"schema": {
                "type": "object",
                "properties": {
                    "title":     {"type": "string"},
                    "content":   {"type": "string"},
                    "rubric":    {"type": "string"},
                    "full_text": {"type": "string"}
                }
            }}}}}
        }},
        "/api/subjects/create-from-suggestion": {"post": {
            "tags": ["Intelligence Artificielle"],
            "summary": "Sauvegarder un sujet généré par IA en base",
            "description": "`ec_id` est obligatoire (Retour DFIP #9) : un sujet sans EC rattaché empêcherait l'affectation automatique des groupes de surveillants à tout examen qui l'utiliserait, sans jamais le signaler. Un professeur ne peut lier le sujet qu'à un EC dont il est responsable (403 sinon).",
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["title","content","ec_id"],
                "properties": {
                    "title":           {"type": "string"},
                    "content":         {"type": "string"},
                    "rubric_override": {"type": "string"},
                    "ec_id":           {"type": "integer", "description": "Obligatoire — EC auquel rattacher le sujet"},
                    "metadata":        {"type": "object"},
                    "media_link_key":  {"type": "string", "description": "Associe les médias uploadés pendant la composition (avant que le sujet n'existe) via leur link_key"},
                    "rag_passages":    {"type": "array", "items": {"type": "object"}, "description": "Passages du cours (moteur RAG) renvoyés par `generate-full-exam` : [{id, filename, module, fileurl, content}], 12 au plus de 3000 caractères. Le sujet est alors marqué `rag_grounded` et sa correction IA (copies, prévisualisation, réclamations, copies papier) s'appuie sur ces passages : barème + cours, jamais les connaissances générales de l'IA. Sans passages, le sujet est corrigé comme avant."}
                }
            }}}},
            "responses": {
                "200": {"description": "Sujet sauvegardé", "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Subject"}}}},
                "400": {"description": "title/content manquants, ou ec_id manquant"},
                "403": {"description": "Rôle non autorisé, ou professeur non responsable de l'EC indiqué"}
            }
        }},
        "/api/subjects/generate-more-questions": {"post": {
            "tags": ["Intelligence Artificielle"],
            "summary": "Générer des questions supplémentaires à ajouter à un sujet (prof/admin)",
            "description": "Ajoute N nouvelles questions d'un type donné à un sujet déjà généré (sans le remplacer), en évitant les thèmes déjà couverts. Redistribue automatiquement les points sur le total du sujet (anciennes + nouvelles questions) et étend le barème d'une entrée par nouvelle question. `total_points` (optionnel) fixe explicitement ce total ; à défaut, il est détecté depuis la somme des points déjà présents dans `existing_content` (plus jamais imposé à 20). `difficulty` reste le niveau dominant demandé ; si `count` > 1, les nouvelles questions varient légèrement de niveau (marqueur [Facile]/[Moyen]/[Difficile] après le marqueur de type) plutôt que d'être toutes identiques.",
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["existing_content"],
                "properties": {
                    "existing_content": {"type": "string", "description": "Contenu actuel du sujet"},
                    "existing_rubric":  {"type": "string", "description": "Barème actuel du sujet"},
                    "total_points":     {"type": "integer", "description": "Total à respecter après ajout (défaut : détecté depuis existing_content, sinon 20)"},
                    "count":            {"type": "integer", "default": 3, "description": "Nombre de questions à ajouter, 1 à 10"},
                    "question_type":    {"type": "string", "example": "QCM", "description": "Type des nouvelles questions"},
                    "title":            {"type": "string"},
                    "student_level":    {"type": "string", "example": "Licence 3"},
                    "difficulty":       {"type": "string", "example": "Moyen"}
                }
            }}}},
            "responses": {
                "200": {"description": "Questions générées", "content": {"application/json": {"schema": {
                    "type": "object",
                    "properties": {
                        "success":          {"type": "boolean"},
                        "new_content":      {"type": "string", "description": "Uniquement les nouvelles questions"},
                        "full_content":     {"type": "string", "description": "Sujet complet (anciennes + nouvelles questions, points redistribués)"},
                        "full_rubric":      {"type": "string", "description": "Barème complet étendu"},
                        "count_generated":  {"type": "integer"},
                        "duplicates":       {"type": "array", "items": {"type": "object", "properties": {"similarity": {"type": "number"}}}, "description": "Nouvelles questions détectées comme quasi-identiques à une question existante"}
                    }
                }}}},
                "400": {"description": "Contenu existant requis"},
                "403": {"$ref": "#/components/responses/Forbidden"}
            }
        }},
        "/api/subjects/suggest-question-count": {"post": {
            "tags": ["Intelligence Artificielle"],
            "summary": "Suggérer par IA un nombre de questions adapté (prof/admin)",
            "description": "L'IA suggère un nombre de questions adapté à la durée/difficulté/niveau, au lieu de laisser le professeur deviner. Repli heuristique (duration // 5) si l'IA est indisponible.",
            "requestBody": {"content": {"application/json": {"schema": {
                "type": "object",
                "properties": {
                    "duration":       {"type": "integer", "default": 60, "description": "Durée de l'examen en minutes"},
                    "difficulty":     {"type": "string", "default": "Moyen"},
                    "student_level":  {"type": "string", "default": "Licence 3"},
                    "question_types": {"type": "string", "default": "mixte"}
                }
            }}}},
            "responses": {
                "200": {"description": "Nombre suggéré", "content": {"application/json": {"schema": {
                    "type": "object",
                    "properties": {
                        "success":         {"type": "boolean"},
                        "suggested_count": {"type": "integer"},
                        "fallback":        {"type": "boolean", "description": "true si l'IA était indisponible et que le repli heuristique a été utilisé"}
                    }
                }}}},
                "403": {"$ref": "#/components/responses/Forbidden"}
            }
        }},

        # ══════════════════════════════════════════════════════════════════════
        # RÉCLAMATIONS
        # ══════════════════════════════════════════════════════════════════════

        "/api/feedback": {
            "post": {
                "tags": ["Messages à l'équipe"], "summary": "Envoyer une suggestion / demande / problème à l'équipe de la plateforme (tout compte connecté)",
                "description": "Limité à 5 messages par heure et 20 par jour et par compte. Les administrateurs sont notifiés. En multipart/form-data, jusqu'à 3 captures d'écran (champ « files », PNG/JPEG/WebP/GIF, 8 Mo chacune) : elles sont vérifiées, réduites (1920 px) et ré-encodées ; seuls l'auteur et les administrateurs peuvent les relire.",
                "requestBody": {"required": True, "content": {"application/json": {"schema": {
                    "type": "object", "required": ["message"],
                    "properties": {
                        "category": {"type": "string", "enum": ["suggestion", "demande", "probleme", "autre"]},
                        "subject":  {"type": "string", "maxLength": 200},
                        "message":  {"type": "string", "minLength": 10, "maxLength": 3000},
                        "page":     {"type": "string", "description": "Page d'où le message est écrit (facultatif)"}
                    }
                }}, "multipart/form-data": {"schema": {
                    "type": "object", "required": ["message"],
                    "properties": {
                        "category": {"type": "string"}, "subject": {"type": "string"}, "message": {"type": "string"}, "page": {"type": "string"},
                        "files": {"type": "array", "maxItems": 3, "items": {"type": "string", "format": "binary"}}
                    }
                }}}},
                "responses": {"201": {"description": "Message enregistré"}, "400": {"description": "Message trop court ou trop long"}, "429": {"description": "Limite d'envoi atteinte"}}
            }
        },
        "/api/feedback/attachments/{aid}": {
            "get": {
                "tags": ["Messages à l'équipe"], "summary": "Une capture d'écran jointe à un message (auteur du message et administrateurs)",
                "parameters": [{"name": "aid", "in": "path", "required": True, "schema": {"type": "integer"}}],
                "responses": {"200": {"description": "Image (PNG ou JPEG)", "content": {"image/png": {"schema": {"type": "string", "format": "binary"}}}}, "404": {"description": "Image introuvable ou non autorisée"}}
            }
        },
        "/api/feedback/public": {
            "post": {
                "tags": ["Messages à l'équipe"], "summary": "Formulaire public de la page d'accueil (visiteur SANS compte)",
                "description": "Sans authentification. Limité à 20 par heure et 60 par jour et par adresse IP, plafond global de 1000 par 24 h (réglable : FEEDBACK_PUBLIC_LIMIT, FEEDBACK_PUBLIC_DAILY_CAP). Anti-spam : champ piège « website » (doit rester vide) et « elapsed_ms » (durée de remplissage, ≥ 3000) — un envoi de robot reçoit un succès apparent mais n'est pas enregistré. Si l'administrateur répond, la réponse part par e-mail.",
                "requestBody": {"required": True, "content": {"application/json": {"schema": {
                    "type": "object", "required": ["name", "email", "message"],
                    "properties": {
                        "name": {"type": "string"}, "email": {"type": "string", "format": "email"},
                        "category": {"type": "string", "enum": ["suggestion", "demande", "probleme", "autre"], "description": "Type de message (défaut : demande)"},
                        "subject": {"type": "string", "maxLength": 200}, "message": {"type": "string", "minLength": 10, "maxLength": 3000},
                        "website": {"type": "string", "description": "Champ piège : toujours vide"}, "elapsed_ms": {"type": "integer"}
                    }
                }}}},
                "responses": {"201": {"description": "Message enregistré (ou ignoré s'il vient d'un robot)"}, "400": {"description": "Nom, e-mail ou message invalide"}, "429": {"description": "Limite atteinte"}}
            }
        },
        "/api/feedback/mine": {
            "get": {"tags": ["Messages à l'équipe"], "summary": "Mes messages et les réponses reçues (paginé)",
                    "parameters": [{"name": "page", "in": "query", "schema": {"type": "integer", "default": 1}},
                                   {"name": "per_page", "in": "query", "schema": {"type": "integer", "default": 10, "maximum": 50}}],
                    "responses": {"200": {"description": "{items: [...], total, page, per_page}"}}}
        },
        "/api/feedback/{fid}": {
            "delete": {"tags": ["Messages à l'équipe"], "summary": "Supprimer l'un de MES messages (images comprises)",
                       "description": "Limité à 60 par heure. Un message d'un autre compte renvoie 404.",
                       "parameters": [{"name": "fid", "in": "path", "required": True, "schema": {"type": "integer"}}],
                       "responses": {"200": {"description": "Message supprimé"}, "404": {"description": "Message introuvable"}}}
        },
        "/api/admin/feedback": {
            "get": {
                "tags": ["Messages à l'équipe"], "summary": "Boîte de réception des administrateurs",
                "parameters": [
                    {"name": "status", "in": "query", "schema": {"type": "string", "enum": ["new", "in_progress", "done", "declined"]}},
                    {"name": "category", "in": "query", "schema": {"type": "string", "enum": ["suggestion", "demande", "probleme", "autre"]}},
                    {"name": "q", "in": "query", "schema": {"type": "string"}, "description": "Recherche dans le nom, l'e-mail, le sujet et le message"},
                    {"name": "page", "in": "query", "schema": {"type": "integer"}}, {"name": "per_page", "in": "query", "schema": {"type": "integer"}}],
                "responses": {"200": {"description": "{items, total, page, per_page, counts, unread}"}, "403": {"description": "Réservé aux administrateurs"}}
            }
        },
        "/api/admin/feedback/{fid}": {
            "put": {
                "tags": ["Messages à l'équipe"], "summary": "Changer le statut et/ou répondre (l'auteur est notifié)",
                "requestBody": {"content": {"application/json": {"schema": {"type": "object", "properties": {
                    "status": {"type": "string", "enum": ["new", "in_progress", "done", "declined"]},
                    "response": {"type": "string", "maxLength": 3000}}}}}},
                "responses": {"200": {"description": "Message mis à jour"}, "404": {"description": "Introuvable"}}
            },
            "delete": {"tags": ["Messages à l'équipe"], "summary": "Supprimer un message", "responses": {"200": {"description": "Supprimé"}}}
        },
        "/api/reclamations": {
            "get": {
                "tags": ["Réclamations"], "summary": "Liste des réclamations (admin/prof : toutes ; étudiant : les siennes)",
                "responses": {"200": {"description": "Réclamations", "content": {"application/json": {"schema": {
                    "type": "array", "items": {"$ref": "#/components/schemas/Reclamation"}
                }}}}}
            },
            "post": {
                "tags": ["Réclamations"], "summary": "Déposer une réclamation (étudiant)",
                "description": "L'étudiant dispose de 7 jours après la correction pour déposer une réclamation.",
                "requestBody": {"required": True, "content": {"application/json": {"schema": {
                    "type": "object", "required": ["paper_id","reason"],
                    "properties": {
                        "paper_id": {"type": "integer"},
                        "reason":   {"type": "string", "example": "La question 3 a été mal évaluée."}
                    }
                }}}},
                "responses": {
                    "201": {"description": "Réclamation enregistrée"},
                    "400": {"description": "Fenêtre de 7 jours expirée"}
                }
            }
        },
        "/api/reclamations/{rid}": {
            "put": {
                "tags": ["Réclamations"],
                "summary": "Répondre manuellement à une réclamation (prof/admin)",
                "description": "Le professeur peut accepter (avec ou sans modification de note) ou rejeter la réclamation.",
                "parameters": [{"name": "rid", "in": "path", "required": True, "schema": {"type": "integer"}}],
                "requestBody": {"required": True, "content": {"application/json": {"schema": {
                    "type": "object", "required": ["status"],
                    "properties": {
                        "status":    {"type": "string", "enum": ["resolved","rejected"]},
                        "response":  {"type": "string", "description": "Explication de la décision"},
                        "new_score": {"type": "number", "description": "Nouvelle note si acceptée (optionnel)"}
                    }
                }}}},
                "responses": {"200": {"description": "Réclamation traitée"}}
            },
            "delete": {
                "tags": ["Réclamations"],
                "summary": "Supprimer une réclamation (prof/admin)",
                "parameters": [{"name": "rid", "in": "path", "required": True, "schema": {"type": "integer"}}],
                "responses": {"200": {"description": "Réclamation supprimée"}, "404": {"description": "Réclamation non trouvée"}}
            }
        },
        "/api/reclamations/{rid}/process_ia": {"post": {
            "tags": ["Réclamations"],
            "summary": "Traiter une réclamation par IA",
            "description": "L'IA re-corrige la copie en tenant compte de la contestation et propose une note révisée. Le prof peut ensuite accepter ou rejeter.",
            "parameters": [{"name": "rid", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Proposition IA", "content": {"application/json": {"schema": {
                "type": "object",
                "properties": {
                    "ia_proposed_score":  {"type": "number"},
                    "ia_proposed_status": {"type": "string", "enum": ["accepted","rejected","partial"]},
                    "ia_proposed_reason": {"type": "string"}
                }
            }}}}}
        }},
        "/api/reclamations/{rid}/apply_proposal": {"post": {
            "tags": ["Réclamations"],
            "summary": "Accepter et appliquer la proposition IA (prof/admin)",
            "description": "Applique la note proposée par l'IA à la copie et clôt la réclamation avec statut 'resolved'.",
            "parameters": [{"name": "rid", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Proposition IA appliquée"}, "400": {"description": "Aucune proposition disponible"}}
        }},
        "/api/reclamations/{rid}/reject_proposal": {"post": {
            "tags": ["Réclamations"],
            "summary": "Rejeter la proposition IA (prof/admin)",
            "description": "Rejette la proposition IA sans modifier la note. La réclamation est clôturée avec statut 'rejected'.",
            "parameters": [{"name": "rid", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "requestBody": {"content": {"application/json": {"schema": {
                "type": "object",
                "properties": {"response": {"type": "string", "default": "Proposition IA rejetée par le professeur"}}
            }}}},
            "responses": {"200": {"description": "Proposition rejetée"}}
        }},
        "/api/reclamations/bulk_delete": {"post": {
            "tags": ["Réclamations"],
            "summary": "Supprimer plusieurs réclamations en un appel (prof/admin)",
            "description": "Utilisé notamment pour nettoyer les réclamations orphelines (copie/tentative d'origine supprimée).",
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["reclamation_ids"],
                "properties": {"reclamation_ids": {"type": "array", "items": {"type": "integer"}}}
            }}}},
            "responses": {"200": {"description": "Réclamations supprimées"}, "400": {"description": "Aucune réclamation sélectionnée"}}
        }},

        # ══════════════════════════════════════════════════════════════════════
        # RELEVÉS DE NOTES
        # ══════════════════════════════════════════════════════════════════════

        "/api/transcripts/generate/{student_id}/{semester_id}": {"post": {
            "tags": ["Relevés de notes"], "summary": "Générer un relevé de notes",
            "description": "Refusé (409) tant qu'une UE ou un EC actif du semestre est « à confirmer » (values_confirmed=false : créé depuis Moodle avec crédits/coefficients/CC-EX par défaut) — importer la maquette Excel officielle du semestre ou saisir ces valeurs dans la Maquette.",
            "parameters": [
                {"name": "student_id",  "in": "path", "required": True, "schema": {"type": "integer"}},
                {"name": "semester_id", "in": "path", "required": True, "schema": {"type": "integer"}}
            ],
            "responses": {"409": {"description": "Maquette incomplète : valeurs à confirmer", "content": {"application/json": {"schema": {
                "type": "object", "properties": {"error": {"type": "string"}, "unconfirmed_codes": {"type": "array", "items": {"type": "string"}}}
            }}}}, "200": {"description": "Relevé généré", "content": {"application/json": {"schema": {
                "type": "object",
                "properties": {
                    "transcript_id":    {"type": "integer"},
                    "gpa":              {"type": "number"},
                    "mention":          {"type": "string", "example": "Bien"},
                    "total_credits":    {"type": "integer"},
                    "obtained_credits": {"type": "integer"}
                }
            }}}}}
        }},
        "/api/transcripts": {"get": {
            "tags": ["Relevés de notes"], "summary": "Tous les relevés générés (admin/prof)",
            "responses": {"200": {"description": "Relevés", "content": {"application/json": {"schema": {
                "type": "array", "items": {"$ref": "#/components/schemas/GradeTranscript"}
            }}}}}
        }},
        "/api/student/transcripts": {"get": {
            "tags": ["Relevés de notes"], "summary": "Relevés de l'étudiant connecté",
            "responses": {"200": {"description": "Mes relevés", "content": {"application/json": {"schema": {
                "type": "array", "items": {"$ref": "#/components/schemas/GradeTranscript"}
            }}}}}
        }},
        "/api/transcripts/{tid}/pdf": {"get": {
            "tags": ["Relevés de notes"], "summary": "Télécharger un relevé en PDF",
            "parameters": [{"name": "tid", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {
                "200": {"description": "PDF", "content": {"application/pdf": {"schema": {"type": "string", "format": "binary"}}}},
                "404": {"$ref": "#/components/responses/NotFound"}
            }
        }},

        # ══════════════════════════════════════════════════════════════════════
        # TABLEAUX DE BORD
        # ══════════════════════════════════════════════════════════════════════

        "/api/professor/dashboard": {"get": {
            "tags": ["Tableaux de bord"], "summary": "Tableau de bord professeur",
            "description": "Retourne le nombre de sujets créés, de copies corrigées, et de surveillants affectés (via les Groupes Surveillants rattachés aux ECs du professeur) par le professeur connecté.",
            "responses": {"200": {"description": "Stats prof", "content": {"application/json": {"schema": {
                "type": "object",
                "properties": {
                    "my_subjects":        {"type": "integer"},
                    "papers_corrected":   {"type": "integer"},
                    "total_surveillants": {"type": "integer", "description": "Surveillants distincts affectés via les Groupes Surveillants rattachés aux ECs du professeur"},
                    "active_surveillants": {"type": "integer", "description": "Parmi eux, ceux actuellement en train de surveiller un examen ('engaged')"}
                }
            }}}}}
        }},
        "/api/professor/corrected_papers": {"get": {
            "tags": ["Tableaux de bord"], "summary": "100 dernières copies corrigées par le prof connecté",
            "responses": {"200": {"description": "Copies", "content": {"application/json": {"schema": {
                "type": "object",
                "properties": {"papers": {"type": "array", "items": {"$ref": "#/components/schemas/StudentPaper"}}}
            }}}}}
        }},
        "/api/professor/recent_incidents": {"get": {
            "tags": ["Tableaux de bord"], "summary": "Incidents récents des examens (enseignant, administrateur, responsable d'examen)",
            "description": "Enseignant : ses examens et ceux de ses EC (y compris créés à sa place par le responsable d'examen) ; administrateur et responsable d'examen : tous les examens. Flux recalculé à chaque appel (incidents de proctoring des dernières 24h + affectations d'EC des 7 derniers jours, avec EC, UE, formation et rôle responsable/tuteur dans `ec_code`, `ec_name`, `ue_code`, `ue_name`, `formation_name`, `assignment_kind`) — jamais stocké tel quel. Les items supprimés/marqués comme lus via /dismiss sont exclus.",
            "responses": {"200": {"description": "Incidents récents"}}
        }},
        "/api/professor/recent_incidents/dismiss": {"post": {
            "tags": ["Tableaux de bord"], "summary": "Supprimer/marquer comme lu un ou plusieurs items du flux d'incidents",
            "description": "Individuel (item_id) ou en masse (item_ids) — utilisé par le bouton « Tout marquer comme lu ». Persiste par utilisateur ; le flux source n'étant jamais stocké, seule cette suppression l'est.",
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object",
                "properties": {
                    "item_id":  {"type": "string", "description": "Id d'un seul item (accepte aussi un entier)."},
                    "item_ids": {"type": "array", "items": {"type": "string"}, "description": "Ids de plusieurs items."}
                }
            }}}},
            "responses": {
                "200": {"description": "Items supprimés", "content": {"application/json": {"schema": {
                    "type": "object", "properties": {"success": {"type": "boolean"}, "dismissed": {"type": "integer"}}
                }}}},
                "400": {"description": "item_id(s) manquant(s)"},
                "403": {"$ref": "#/components/responses/Forbidden"}
            }
        }},
        "/api/student/papers": {"get": {
            "tags": ["Tableaux de bord"], "summary": "Copies de l'étudiant connecté avec notes",
            "responses": {"200": {"description": "Mes copies", "content": {"application/json": {"schema": {
                "type": "array", "items": {"$ref": "#/components/schemas/StudentPaper"}
            }}}}}
        }},
        "/api/student/online_results": {"get": {
            "tags": ["Tableaux de bord"], "summary": "Résultats des examens en ligne de l'étudiant connecté",
            "description": "Point 19/Retour #29 — `score`/`feedback`/`corrected_at` restent `null` tant que l'enseignant n'a pas publié les résultats de l'examen (`PUT /api/online_exams/{exam_id}/publish-results`) ; `pending_publication` vaut alors `true`.",
            "responses": {"200": {"description": "Résultats", "content": {"application/json": {"schema": {
                "type": "array", "items": {
                    "type": "object",
                    "properties": {
                        "attempt_id":   {"type": "integer"},
                        "exam_title":   {"type": "string"},
                        "score":        {"type": "number", "nullable": True, "description": "null tant que non publié"},
                        "feedback":     {"type": "string", "nullable": True, "description": "null tant que non publié"},
                        "corrected_at": {"type": "string", "format": "date-time", "nullable": True},
                        "auto_correct": {"type": "boolean"},
                        "has_reclamation": {"type": "boolean"},
                        "reclamation_status": {"type": "string"},
                        "results_published": {"type": "boolean"},
                        "pending_publication": {"type": "boolean", "description": "true si corrigé mais pas encore publié"}
                    }
                }
            }}}}}
        }},
        "/api/student/post_submit_lock": {"get": {
            "tags": ["Tableaux de bord"],
            "summary": "Verrou anti-retour rapide après soumission d'un examen",
            "description": "Empêche de rouvrir l'examen quelques minutes après l'avoir soumis (ex. pour retenter avec un autre appareil) — le verrou dure UNE minute après la soumission (réduit de 15 à 3 min le 13/10, puis à 1 min le 23/11/2026) et expire au plus tard à la fin réelle de l'examen.",
            "responses": {"200": {"description": "État du verrou", "content": {"application/json": {"schema": {
                "type": "object",
                "properties": {
                    "locked":     {"type": "boolean"},
                    "unlock_at":  {"type": "string", "format": "date-time", "nullable": True},
                    "exam_title": {"type": "string", "nullable": True}
                }
            }}}}}
        }},
        "/api/student/exam-history": {"get": {
            "tags": ["Tableaux de bord"], "summary": "Historique complet des examens de l'étudiant",
            "responses": {"200": {"description": "Historique", "content": {"application/json": {"schema": {
                "type": "array", "items": {"$ref": "#/components/schemas/ExamAttempt"}
            }}}}}
        }},
        "/api/professor/my_students": {"get": {
            "tags": ["Tableaux de bord"], "summary": "Étudiants inscrits aux EC du professeur connecté, par page",
            "description": "Comme la liste des participants de Moodle : filtrée, triée par nom et paginée en base (seule la page demandée est renvoyée). `ecs` : cartes EC avec leur nombre d'inscrits ; `poles` : pôles des étudiants avec leur nombre ; `total` : tous les étudiants du professeur ; `filtered_total` : après filtres.",
            "parameters": [
                {"name": "page", "in": "query", "schema": {"type": "integer", "default": 1}},
                {"name": "per_page", "in": "query", "schema": {"type": "integer", "default": 50, "maximum": 200}},
                {"name": "q", "in": "query", "schema": {"type": "string"}, "description": "Recherche dans le nom ou l'email"},
                {"name": "ec", "in": "query", "schema": {"type": "string"}, "description": "Code EC"},
                {"name": "pole", "in": "query", "schema": {"type": "string"}, "description": "Code pôle"},
                {"name": "first", "in": "query", "schema": {"type": "string"}, "description": "Initiale du prénom (A-Z)"},
                {"name": "last", "in": "query", "schema": {"type": "string"}, "description": "Initiale du nom (dernier mot du nom complet)"}],
            "responses": {"200": {"description": "Page d'étudiants", "content": {"application/json": {"example": {
                "ecs": [{"ec_code": "DIL1111", "ec_name": "Algorithmique", "ue_code": "DIL111", "student_count": 1230, "pole_code": "STN"}],
                "poles": [{"code": "STN", "name": "Sciences et Technologies du Numérique", "count": 1230}],
                "students": [{"id": 12, "full_name": "Awa DIOP", "email": "awa.diop@unchk.edu.sn", "formation_code": "L1-DIL", "pole_code": "STN", "niveau": "L1", "ecs": [{"ec_code": "DIL1111", "ec_name": "Algorithmique", "ue_code": "DIL111"}]}],
                "total": 1230, "filtered_total": 1230, "page": 1, "pages": 25, "per_page": 50}}}}}
        }},
        "/api/professor/analytics": {"get": {
            "tags": ["Tableaux de bord"], "summary": "Analytique des examens en ligne (professeur ; tous les examens pour admin / responsable)",
            "description": ("Chiffres fondés sur les copies réellement affichées à un étudiant (exam_seen_at). Les examens du « Pôle de Test » sont exclus. "
                            "exams_held = examens avec au moins une copie ; ratios.students_per_proctor = participants / affectations de surveillant (ExamProctor) des examens tenus ; "
                            "ratios.students_per_exam = participation en ÉTUDIANTS DISTINCTS : inscrits aux UE des examens tenus (rattrapages exclus) ayant composé au moins un examen ; not_enrolled = étudiants non inscrits à l'UE ayant tout de même composé ; total_attempts = copies, distinct_students = étudiants distincts ; "
                            "top_exams et bottom_exams : examens avec au moins 5 copies corrigées, jamais le même examen dans les deux listes."),
            "responses": {"200": {"description": "Données analytiques"}}
        }},

        # ══════════════════════════════════════════════════════════════════════
        # AUTHENTIFICATION — Mot de passe oublié
        # ══════════════════════════════════════════════════════════════════════

        "/api/auth/forgot-password": {"post": {
            "tags": ["Authentification"], "summary": "Demander la réinitialisation du mot de passe",
            "security": [],
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["email"],
                "properties": {"email": {"type": "string", "example": "user@ec2lt.sn"}}
            }}}},
            "responses": {
                "200": {"description": "Toujours 200 avec success:true, que le compte existe ou non — ne révèle jamais si un email est enregistré (email_sent:false si absent/pas d'email)"}
            }
        }},
        "/api/auth/reset-password": {"post": {
            "tags": ["Authentification"], "summary": "Réinitialiser le mot de passe avec un token",
            "description": "Le lien envoyé par email pointe vers {APP_URL}/reset-password?token=... côté frontend, page dédiée qui appelle cet endpoint.",
            "security": [],
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["token","new_password"],
                "properties": {
                    "token":        {"type": "string", "description": "Token reçu par email, valable 1h, usage unique"},
                    "new_password": {"type": "string", "minLength": 8}
                }
            }}}},
            "responses": {
                "200": {"description": "Mot de passe réinitialisé"},
                "400": {"description": "Token invalide ou expiré"}
            }
        }},

        # ══════════════════════════════════════════════════════════════════════
        # ADMINISTRATION — Routes manquantes
        # ══════════════════════════════════════════════════════════════════════

        "/api/admin/security_report": {"get": {
            "tags": ["Administration"], "summary": "Rapport de sécurité global (admin/prof)",
            "description": "Retourne les tentatives à risque élevé, les exclusions et les incidents sur tous les examens.",
            "responses": {"200": {"description": "Rapport sécurité"}}
        }},
        "/api/admin/students/{student_id}/enrollments": {"get": {
            "tags": ["Académique"], "summary": "Inscriptions d'un étudiant (admin)",
            "parameters": [{"name": "student_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "UEs et ECs de l'étudiant"}}
        }},
        "/api/admin/students/enrollments/bulk": {"get": {
            "tags": ["Académique"],
            "summary": "Inscriptions UE de TOUS les étudiants, ou d'une liste ciblée (admin)",
            "description": "Remplace N appels individuels à GET /api/admin/students/{student_id}/enrollments (un par étudiant) qui saturaient le rate-limit (60/min) sur les pages listant beaucoup d'étudiants (ex: 48 requêtes simultanées → 429). Résultat groupé par student_id. `student_ids` (ajouté 18/09) limite le résultat à ces étudiants seulement — utilisé par la page Inscriptions UE paginée pour ne charger que les inscriptions de la page affichée ; absent, comportement historique inchangé (tout le monde).",
            "parameters": [
                {"name": "student_ids", "in": "query", "schema": {"type": "string"}, "description": "IDs séparés par des virgules, ex: '10,29,44'."}
            ],
            "responses": {"200": {"description": "Inscriptions groupées par étudiant", "content": {"application/json": {"schema": {
                "type": "object",
                "description": "Clé = student_id (string), valeur = liste des inscriptions UE de cet étudiant",
                "additionalProperties": {
                    "type": "array", "items": {
                        "type": "object",
                        "properties": {
                            "enrollment_id":  {"type": "integer"},
                            "ue_id":          {"type": "integer"},
                            "ue_code":        {"type": "string"},
                            "ue_name":        {"type": "string"},
                            "semester_name":  {"type": "string"},
                            "formation_name": {"type": "string"},
                            "formation_code": {"type": "string"}
                        }
                    }
                }
            }}}}}
        }},
        "/api/admin/students/{student_id}/set_formation": {"post": {
            "tags": ["Académique"], "summary": "Affecter une formation à un étudiant (admin)",
            "parameters": [{"name": "student_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["formation_id"],
                "properties": {"formation_id": {"type": "integer"}}
            }}}},
            "responses": {"200": {"description": "Formation affectée"}}
        }},
        "/api/ues": {"get": {
            "tags": ["Académique"], "summary": "Toutes les UEs (admin/prof)",
            "responses": {"200": {"description": "UEs", "content": {"application/json": {"schema": {
                "type": "array", "items": {"$ref": "#/components/schemas/UE"}
            }}}}}
        }},

        # ══════════════════════════════════════════════════════════════════════
        # SUJETS — Routes manquantes
        # ══════════════════════════════════════════════════════════════════════

        "/api/subjects/{subject_id}/upload_image": {"post": {
            "tags": ["Sujets"], "summary": "Uploader une image d'illustration pour un sujet",
            "parameters": [{"name": "subject_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "requestBody": {"required": True, "content": {"multipart/form-data": {"schema": {
                "type": "object", "required": ["file"],
                "properties": {"file": {"type": "string", "format": "binary"}}
            }}}},
            "responses": {"200": {"description": "Image uploadée"}, "404": {"$ref": "#/components/responses/NotFound"}}
        }},
        "/api/subjects/upload_media": {"post": {
            "tags": ["Sujets"],
            "summary": "Uploader un média (image/audio/vidéo) analysé par l'IA pour un sujet",
            "description": "Utilisable AVANT la sauvegarde finale du sujet via `link_key` (ex: uuid généré côté client) — associé au sujet définitif via `media_link_key` lors de l'appel à `create-from-suggestion`. Si `subject_id` est fourni (sujet déjà sauvegardé), l'association est immédiate. L'IA analyse le média selon `instructions` pour savoir comment l'exploiter dans les questions générées. Limite 25 Mo (image/audio) ou 80 Mo (vidéo).",
            "requestBody": {"required": True, "content": {"multipart/form-data": {"schema": {
                "type": "object", "required": ["file", "media_type"],
                "properties": {
                    "file":         {"type": "string", "format": "binary"},
                    "media_type":   {"type": "string", "enum": ["image", "audio", "video"]},
                    "link_key":     {"type": "string", "description": "Clé temporaire côté client — requise si subject_id absent"},
                    "subject_id":   {"type": "integer", "description": "Requis si link_key absent — associe le média immédiatement à un sujet existant"},
                    "instructions": {"type": "string", "description": "Consigne pour l'IA sur l'exploitation du média"}
                }
            }}}},
            "responses": {
                "201": {"description": "Média uploadé et analysé", "content": {"application/json": {"schema": {
                    "type": "object",
                    "properties": {
                        "success": {"type": "boolean"},
                        "media": {
                            "type": "object",
                            "properties": {
                                "id":           {"type": "integer"},
                                "subject_id":   {"type": "integer", "nullable": True},
                                "media_type":   {"type": "string", "enum": ["image", "audio", "video"]},
                                "filename":     {"type": "string"},
                                "s3_key":       {"type": "string"},
                                "instructions": {"type": "string"},
                                "ai_analysis":  {"type": "string"},
                                "created_at":   {"type": "string", "format": "date-time"},
                                "marker":       {"type": "string", "description": "Marqueur à insérer dans le sujet, ex: [IMAGE:photo.jpg]"}
                            }
                        }
                    }
                }}}},
                "400": {"description": "media_type invalide, fichier manquant/trop volumineux ou type non autorisé"},
                "403": {"$ref": "#/components/responses/Forbidden"}
            }
        }},
        "/api/subjects/{subject_id}/media": {"get": {
            "tags": ["Sujets"],
            "summary": "Lister les médias d'un sujet",
            "description": "Utilisé par la page d'examen pour afficher/lire les [IMAGE:...]/[AUDIO:...] du sujet — chaque média inclut une URL d'accès résolue.",
            "parameters": [{"name": "subject_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Médias du sujet", "content": {"application/json": {"schema": {
                "type": "array", "items": {
                    "type": "object",
                    "properties": {
                        "id":         {"type": "integer"},
                        "media_type": {"type": "string", "enum": ["image", "audio", "video"]},
                        "filename":   {"type": "string"},
                        "url":        {"type": "string", "description": "URL d'accès résolue (MinIO)"},
                        "created_at": {"type": "string", "format": "date-time"}
                    }
                }
            }}}}}
        }},

        # ══════════════════════════════════════════════════════════════════════
        # EXAMENS EN LIGNE — Routes manquantes
        # ══════════════════════════════════════════════════════════════════════

        "/api/online_exams/{exam_id}/extend": {"post": {
            "tags": ["Examens en ligne"], "summary": "Prolonger la durée d'un examen actif",
            "description": "Examen par vagues : prolonge les vagues EN COURS (ou celle désignée par wave_id) ; les étudiants qui composent reçoivent le même temps en plus ; les vagues à venir ne bougent pas. Erreur 400 si aucune vague n'est en cours et qu'aucun wave_id n'est fourni.",
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["extra_minutes"],
                "properties": {"extra_minutes": {"type": "integer", "example": 15, "description": "Minutes supplémentaires (1–300)"},
                               "wave_id": {"type": "integer", "description": "Examen par vagues uniquement : vague à prolonger (par défaut, les vagues en cours)"}}
            }}}},
            "responses": {"200": {"description": "Durée prolongée"}, "400": {"description": "Examen non actif"}}
        }},
        "/api/admin/online_exams/{exam_id}": {"put": {
            "tags": ["Examens en ligne"], "summary": "Reprogrammer un examen DRAFT/SCHEDULED (titre, horaires, durée)",
            "description": "end_time est prioritaire sur duration_minutes si les deux sont fournis (la durée est recalculée à partir de lui) ; sinon end_time est dérivé de start_time + duration_minutes. Rejette si end_time <= start_time. Réservé aux examens DRAFT ou SCHEDULED. Examen par vagues : start_time décale TOUTES les vagues ensemble (écarts conservés), duration_minutes recale chaque fenêtre ; end_time seul est refusé ; refusé dès qu'une tentative existe.",
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "requestBody": {"content": {"application/json": {"schema": {
                "type": "object",
                "properties": {
                    "title":            {"type": "string"},
                    "start_time":       {"type": "string", "format": "date-time"},
                    "end_time":         {"type": "string", "format": "date-time", "description": "Prioritaire sur duration_minutes si fourni."},
                    "duration_minutes": {"type": "integer", "description": "Ignoré si end_time est fourni — recalculé automatiquement."},
                    "enable_file_download": {"type": "boolean", "description": "Autoriser le téléchargement des fichiers du sujet"},
                    "enable_calculator":   {"type": "boolean", "description": "Calculatrice scientifique intégrée à la page de composition"},
                    "enable_scratchpad":   {"type": "boolean", "description": "Brouillon intégré (texte + dessin), privé, jamais envoyé ni noté"},
                    "enable_rich_answers": {"type": "boolean", "default": True, "description": "Éditeur à mise en forme pour les questions ouvertes (gras, italique, souligné, listes, tableaux). Activé par défaut à la création ; les examens existants gardent la zone de texte simple."},
                    "require_biometric":   {"type": "boolean", "description": "Exige une vérification d'identité par reconnaissance faciale avant l'accès à cet examen"},
                    "run_environment_scan": {"type": "boolean", "description": "Exige un scan de l'environnement (webcam, ~8s) avant que l'étudiant puisse composer"}
                }
            }}}},
            "responses": {"200": {"description": "Examen mis à jour", "content": {"application/json": {"schema": {
                "type": "object", "properties": {"success": {"type": "boolean"}, "exam": {"$ref": "#/components/schemas/OnlineExam"}}
            }}}}, "400": {"description": "Statut non modifiable, ou end_time <= start_time"}}
        }},
        "/api/online_exams/{exam_id}/results/csv": {"get": {
            "tags": ["Examens en ligne"], "summary": "Exporter les résultats d'un examen en CSV",
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {
                "200": {"description": "Fichier CSV", "content": {"text/csv": {"schema": {"type": "string", "format": "binary"}}}}
            }
        }},
        "/api/online_exams/{exam_id}/export-csv": {"get": {
            "tags": ["Examens en ligne"], "summary": "Export des notes en tableau Excel .xlsx (étudiant, email, statut, note, risque, alertes, durée, date)",
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {
                "200": {"description": "Fichier Excel .xlsx", "content": {"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": {"schema": {"type": "string", "format": "binary"}}}}
            }
        }},
        "/api/online_exams/{exam_id}/import-grades": {"post": {
            "tags": ["Examens en ligne"],
            "summary": "Importer des notes calculées hors plateforme (prof/admin)",
            "description": "Fichier Excel (.xlsx/.xls) ou CSV avec colonnes 'email' et 'note' (0-20), pour des étudiants n'ayant pas composé sur la plateforme (épreuve papier, autre système). Crée une ExamAttempt marquée imported_grade=True, ou met à jour la note si une tentative existe déjà pour cet étudiant sur cet examen.",
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "requestBody": {"required": True, "content": {"multipart/form-data": {"schema": {
                "type": "object", "required": ["file"],
                "properties": {"file": {"type": "string", "format": "binary", "description": "Fichier .xlsx, .xls ou .csv"}}
            }}}},
            "responses": {
                "200": {"description": "Import terminé", "content": {"application/json": {"schema": {
                    "type": "object",
                    "properties": {
                        "success": {"type": "boolean"},
                        "created": {"type": "integer", "description": "Nouvelles tentatives créées"},
                        "updated": {"type": "integer", "description": "Tentatives existantes mises à jour"},
                        "errors":  {"type": "array", "items": {"type": "string"}, "description": "Lignes en erreur (email/note invalide, étudiant introuvable...)"}
                    }
                }}}},
                "400": {"description": "Fichier manquant, format invalide ou colonnes 'email'/'note' absentes"},
                "403": {"$ref": "#/components/responses/Forbidden"},
                "404": {"$ref": "#/components/responses/NotFound"}
            }
        }},
        "/api/online_exams/{exam_id}/publish-results": {"put": {
            "tags": ["Examens en ligne"],
            "summary": "Publier ou dépublier les notes d'un examen aux étudiants (prof/admin)",
            "description": "Tant que non publié, le prof/admin voit toujours les notes (correction/gestion) mais l'étudiant reçoit score=null.",
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "requestBody": {"content": {"application/json": {"schema": {
                "type": "object",
                "properties": {"published": {"type": "boolean", "default": True}}
            }}}},
            "responses": {
                "200": {"description": "Statut de publication mis à jour", "content": {"application/json": {"schema": {
                    "type": "object",
                    "properties": {"success": {"type": "boolean"}, "results_published": {"type": "boolean"}}
                }}}},
                "403": {"$ref": "#/components/responses/Forbidden"},
                "404": {"$ref": "#/components/responses/NotFound"}
            }
        }},
        "/api/online_exams/{exam_id}/stats": {"get": {
            "tags": ["Examens en ligne"], "summary": "Statistiques et analyse d'un examen (participation, résultats, répartition, question par question)",
            "description": ("Calculé sur les copies réellement affichées à un étudiant (exam_seen_at). eligible = étudiants inscrits à l'UE de l'EC (null pour un rattrapage) ; "
                            "present_enrolled = inscrits ayant eu leur copie affichée, not_enrolled = étudiants non inscrits à l'UE ayant composé, absents = eligible - present_enrolled ; histogram = 10 tranches de 2 points (0–2 … 18–20) ; "
                            "questions = pour chaque question corrigée : answered, avg_pct (points obtenus / points possibles), full_pct (copies à la note maximale), blank_pct (sans réponse)."),
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Statistiques", "content": {"application/json": {"schema": {
                "type": "object",
                "properties": {
                    "exam_title": {"type": "string"}, "status": {"type": "string"}, "is_makeup": {"type": "boolean"},
                    "eligible": {"type": "integer", "nullable": True}, "absents": {"type": "integer", "nullable": True}, "participation_rate": {"type": "number", "nullable": True},
                    "total": {"type": "integer", "description": "Participants (copie affichée)"}, "submitted": {"type": "integer"}, "corrected": {"type": "integer"},
                    "banned": {"type": "integer"}, "in_progress": {"type": "integer"},
                    "avg_score": {"type": "number"}, "median_score": {"type": "number"}, "min_score": {"type": "number"}, "max_score": {"type": "number"},
                    "std_dev": {"type": "number"}, "q1_score": {"type": "number"}, "q3_score": {"type": "number"}, "zero_count": {"type": "integer"},
                    "pass_rate": {"type": "number"}, "distribution": {"type": "array", "items": {"type": "integer"}}, "histogram": {"type": "array", "items": {"type": "integer"}},
                    "avg_duration_min": {"type": "number"}, "median_duration_min": {"type": "number"}, "avg_risk": {"type": "number"}, "high_risk_count": {"type": "integer"},
                    "questions": {"type": "array", "items": {"type": "object", "properties": {
                        "num": {"type": "string"}, "type": {"type": "string"}, "max": {"type": "number"}, "answered": {"type": "integer"},
                        "avg_pct": {"type": "number"}, "full_pct": {"type": "number"}, "blank_pct": {"type": "number"}}}}
                }
            }}}}}
        }},
        "/api/online_exams/{exam_id}/bilan": {"get": {
            "tags": ["Examens en ligne"], "summary": "Bilan complet d'un examen clôturé",
            "description": "Retourne tentatives, notes, incidents, ranking et rapport de surveillance.",
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Bilan complet"}}
        }},
        "/api/online_exams/{exam_id}/bilan/pdf": {"get": {
            "tags": ["Examens en ligne"], "summary": "Télécharger le bilan en PDF",
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {
                "200": {"description": "PDF bilan", "content": {"application/pdf": {"schema": {"type": "string", "format": "binary"}}}}
            }
        }},
        "/api/exam_attempts/{attempt_id}/report/pdf": {"get": {
            "tags": ["Examens en ligne"], "summary": "Rapport PDF d'une copie",
            "description": "Rapport individuel d'une tentative (professeur, administrateur, responsable d'examen ; le professeur doit pouvoir voir l'examen). "
                           "Les réponses à mise en forme (clés « __rich ») y sont dessinées pour de vrai : tableaux, gras/italique/souligné, listes ; les formules LaTeX "
                           "sont insérées en images (matplotlib, texte linéaire lisible si le module est absent ou la formule non comprise, ex. matrices).",
            "parameters": [{"name": "attempt_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Fichier PDF", "content": {"application/pdf": {}}}, "403": {"description": "Accès non autorisé"}, "404": {"description": "Tentative non trouvée"}}}},
        "/api/exam_attempts/{attempt_id}/report/docx": {"get": {
            "tags": ["Examens en ligne"], "summary": "Rapport Word (.docx) d'une copie",
            "description": "Même contenu et mêmes droits que le rapport PDF, au format Word : les tableaux de l'étudiant sont de vrais tableaux Word (cellules fusionnées conservées), "
                           "avec gras/souligné/listes, et les formules sont insérées en images.",
            "parameters": [{"name": "attempt_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Fichier .docx", "content": {"application/vnd.openxmlformats-officedocument.wordprocessingml.document": {}}},
                          "403": {"description": "Accès non autorisé"}, "404": {"description": "Tentative non trouvée"}}}},
        "/api/online_exams/{exam_id}/security-report/pdf": {"get": {
            "tags": ["Examens en ligne"],
            "summary": "Rapport de sécurité PDF agrégé d'un examen (prof/admin)",
            "description": "Synthétise les incidents de surveillance de toutes les tentatives d'un même examen, triées par risque décroissant. À la différence de /api/admin/security_report (JSON, toutes évaluations confondues) et de /api/exam_attempts/{attempt_id}/integrity-report (une seule tentative), ce rapport est PDF et porte sur UN examen.",
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {
                "200": {"description": "PDF rapport de sécurité", "content": {"application/pdf": {"schema": {"type": "string", "format": "binary"}}}},
                "403": {"$ref": "#/components/responses/Forbidden"},
                "404": {"$ref": "#/components/responses/NotFound"}
            }
        }},
        "/api/online_exams/{exam_id}/security_report/pdf": {"get": {
            "tags": ["Examens en ligne"],
            "summary": "Rapport de sécurité PDF agrégé d'un examen — variante (prof/admin)",
            "description": "Implémentation historique distincte de /api/online_exams/{exam_id}/security-report/pdf (tiret) : même objet (rapport PDF agrégé des incidents de surveillance d'un examen), logique de génération dupliquée indépendamment plutôt que factorisée. Toujours utilisée en production par components/shared/SecurityReportPanel.tsx (pages détail examen et sécurité, prof/admin) — ce n'est pas du code mort malgré le doublon.",
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {
                "200": {"description": "PDF rapport de sécurité", "content": {"application/pdf": {"schema": {"type": "string", "format": "binary"}}}},
                "403": {"$ref": "#/components/responses/Forbidden"},
                "404": {"$ref": "#/components/responses/NotFound"}
            }
        }},
        "/api/online_exams/{exam_id}/plagiarism-check": {"get": {
            "tags": ["Examens en ligne"], "summary": "Vérification de plagiat entre les copies",
            "description": "Analyse les similarités textuelles entre toutes les réponses soumises. Retourne les paires suspectes.",
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Résultats de l'analyse de plagiat"}}
        }},
        "/api/online_exams/{exam_id}/qrcode": {"get": {
            "tags": ["Examens en ligne"], "summary": "Générer un QR code pointant vers l'application",
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "QR code base64", "content": {"application/json": {"schema": {
                "type": "object",
                "properties": {
                    "exam_id":    {"type": "integer"},
                    "exam_title": {"type": "string"},
                    "url":        {"type": "string"},
                    "qrcode_b64": {"type": "string", "description": "data:image/png;base64,..."}
                }
            }}}}}
        }},
        "/api/online_exams/{exam_id}/corrections/zip": {"get": {
            "tags": ["Examens en ligne"], "summary": "Télécharger toutes les corrections en ZIP",
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {
                "200": {"description": "Archive ZIP", "content": {"application/zip": {"schema": {"type": "string", "format": "binary"}}}}
            }
        }},

        # ══════════════════════════════════════════════════════════════════════
        # TENTATIVES — Routes manquantes
        # ══════════════════════════════════════════════════════════════════════

        "/api/exam_attempts/{attempt_id}/result": {"get": {
            "tags": ["Examens en ligne"], "summary": "Résultat d'une tentative (étudiant après soumission)",
            "description": "Point 19/Retour #29 — `score`/`feedback`/`corrected_at` restent `null` tant que l'enseignant n'a pas publié les résultats de l'examen (`PUT /api/online_exams/{exam_id}/publish-results`) ; `pending_publication` vaut alors `true`.",
            "parameters": [{"name": "attempt_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Score et feedback", "content": {"application/json": {"schema": {
                "type": "object",
                "properties": {
                    "score":        {"type": "number", "nullable": True, "description": "null tant que non publié"},
                    "feedback":     {"type": "string", "nullable": True, "description": "null tant que non publié"},
                    "corrected_at": {"type": "string", "format": "date-time", "nullable": True},
                    "submitted_at": {"type": "string", "format": "date-time"},
                    "status":       {"type": "string"},
                    "results_published": {"type": "boolean"},
                    "pending_publication": {"type": "boolean", "description": "true si corrigé mais pas encore publié"}
                }
            }}}}}
        }},
        "/api/exam_attempts/{attempt_id}/manual-grade": {"put": {
            "tags": ["Examens en ligne"], "summary": "Note manuelle GLOBALE d'une tentative (prof/admin) — écrase la correction IA",
            "description": "Remplace intégralement la note et le feedback, que la copie ait été corrigée par l'IA ou non. Vide `question_scores` (voir /question-grades) : une note globale rend le détail par question obsolète, il est donc effacé plutôt que laissé silencieusement incohérent. **Résultats déjà publiés** : si la note change réellement (écart ≥ 0,01), l'étudiant reçoit un avis (cloche + e-mail « ancienne → nouvelle note ») envoyé 30 s après la dernière modification — plusieurs ajustements de suite donnent un seul avis, la même note n'est jamais annoncée deux fois, rien n'est envoyé avant la publication. Même comportement pour /question-grades, la correction IA d'une copie, l'import de notes et le recalcul de notes.",
            "parameters": [{"name": "attempt_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["score"],
                "properties": {
                    "score":    {"type": "number", "minimum": 0, "maximum": 20},
                    "feedback": {"type": "string"}
                }
            }}}},
            "responses": {"200": {"description": "Note enregistrée"}}
        }},
        "/api/exam_attempts/{attempt_id}/question-grades": {"put": {
            "tags": ["Examens en ligne"], "summary": "Correction manuelle QUESTION PAR QUESTION (prof/admin)",
            "description": (
                "Ajuste le score/feedback d'une ou plusieurs questions individuelles de la correction IA (déterministe "
                "QCM/VF/appariement ou générée pour les questions ouvertes) — la note globale est recalculée automatiquement "
                "comme la somme des scores par question, ramenée sur 20. Nécessite qu'un détail par question existe déjà "
                "(`ExamAttempt.question_scores` non vide, alimenté automatiquement à la correction IA — voir /correct) ; sinon "
                "utilisez /manual-grade pour une note globale. CEI aide à corriger plus vite grâce à l'IA, mais l'enseignant "
                "garde toujours la main, y compris au niveau de chaque question."
            ),
            "parameters": [{"name": "attempt_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["scores"],
                "properties": {"scores": {"type": "array", "items": {"type": "object", "properties": {
                    "num": {"type": "string", "example": "5"}, "score": {"type": "number"}, "feedback": {"type": "string"}
                }}}}
            }}}},
            "responses": {
                "200": {"description": "Note recalculée", "content": {"application/json": {"schema": {
                    "type": "object", "properties": {
                        "success": {"type": "boolean"}, "score": {"type": "number", "description": "Nouvelle note globale /20"},
                        "question_scores": {"type": "array", "items": {"type": "object"}}, "feedback": {"type": "string"}
                    }
                }}}},
                "400": {"description": "Aucun détail par question disponible pour cette copie"}
            }
        }},
        "/api/exam_attempts/{attempt_id}/unban": {"post": {
            "tags": ["Examens en ligne"], "summary": "Lever l'exclusion d'un étudiant (prof/admin)",
            "parameters": [{"name": "attempt_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Étudiant réintégré"}}
        }},
        "/api/exam_attempts/{attempt_id}/extra-time": {"put": {
            "tags": ["Proctoring"], "summary": "Accorder du temps supplémentaire à un étudiant en cours",
            "description": "Réservé aux tentatives IN_PROGRESS sur un examen ACTIVE. Impossible si l'étudiant a déjà soumis ou été exclu.",
            "parameters": [{"name": "attempt_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["minutes"],
                "properties": {"minutes": {"type": "integer", "minimum": 1, "maximum": 120, "example": 10}}
            }}}},
            "responses": {
                "200": {"description": "Temps accordé", "content": {"application/json": {"schema": {
                    "type": "object",
                    "properties": {
                        "success":    {"type": "boolean"},
                        "total_extra":{"type": "integer", "description": "Total de minutes supplémentaires accordées"},
                        "added":      {"type": "integer"}
                    }
                }}}},
                "400": {"description": "Étudiant déjà terminé ou examen clôturé"}
            }
        }},
        "/api/exam_attempts/{attempt_id}/pause/start": {"post": {
            "tags": ["Examens en ligne"], "summary": "Démarrer une pause self-service de 3 minutes (étudiant)",
            "description": "Une seule pause autorisée par tentative. Crédite immédiatement +3 min à extra_minutes (échéance protégée dès le départ, y compris contre l'auto-clôture par end_time) et notifie le surveillant/superviseur/professeur (informatif, non bloquant).",
            "parameters": [{"name": "attempt_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {
                "200": {"description": "Pause démarrée", "content": {"application/json": {"schema": {
                    "type": "object",
                    "properties": {
                        "success": {"type": "boolean"},
                        "resume_at": {"type": "string", "format": "date-time", "description": "Horodatage UTC de fin de pause (3 min après le démarrage)"},
                        "total_extra": {"type": "integer", "description": "Total de minutes supplémentaires après crédit de la pause"}
                    }
                }}}},
                "400": {"description": "Pause déjà utilisée, tentative terminée, ou examen clôturé"},
                "404": {"description": "Tentative introuvable"}
            }
        }},
        "/api/online_exams/{exam_id}/waves": {
            "get": {
                "tags": ["Examens en ligne"], "summary": "État des vagues d'un examen (professeur créateur / admin)",
                "description": "Liste les vagues (créneau, effectif, tentatives démarrées), le nombre d'étudiants éligibles et ceux qui n'ont aucune vague.",
                "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
                "responses": {"200": {"description": "État des vagues"}, "403": {"description": "Non autorisé"}, "404": {"description": "Examen introuvable"}}
            },
            "delete": {
                "tags": ["Examens en ligne"], "summary": "Supprimer toutes les vagues d'un examen",
                "description": "Retour à une fenêtre unique. Refusé dès qu'un étudiant a commencé l'examen. Sans effet si l'examen n'a pas de vagues.",
                "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
                "responses": {"200": {"description": "Vagues supprimées"}, "400": {"description": "Des étudiants ont déjà commencé"}}
            }
        },
        "/api/online_exams/{exam_id}/waves/plan": {"post": {
            "tags": ["Examens en ligne"], "summary": "Organiser un examen par vagues",
            "description": "Crée N vagues consécutives et répartit équitablement les étudiants inscrits à l'UE de l'EC du sujet. La fenêtre de l'examen devient l'enveloppe de toutes les vagues. Chaque étudiant ne peut démarrer que pendant le créneau de sa vague ; sa tentative est clôturée à la fin de sa vague (temps supplémentaire individuel respecté). Refusé dès qu'une tentative existe.",
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["count", "first_start"],
                "properties": {
                    "count": {"type": "integer", "minimum": 2, "maximum": 40, "description": "Nombre de vagues"},
                    "first_start": {"type": "string", "format": "date-time", "description": "Début de la première vague (UTC)"},
                    "window_minutes": {"type": "integer", "description": "Durée de la fenêtre d'une vague (défaut : durée de l'examen ; jamais plus courte)"},
                    "gap_minutes": {"type": "integer", "default": 15, "description": "Écart entre deux vagues"},
                    "order": {"type": "string", "enum": ["alphabetique", "aleatoire"], "default": "alphabetique"}
                }
            }}}},
            "responses": {"201": {"description": "Vagues créées"}, "400": {"description": "Paramètres invalides ou examen déjà commencé"}}
        }},
        "/api/online_exams/{exam_id}/waves/{wave_id}": {"put": {
            "tags": ["Examens en ligne"], "summary": "Renommer une vague ou changer son créneau",
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}},
                           {"name": "wave_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "requestBody": {"content": {"application/json": {"schema": {"type": "object", "properties": {
                "name": {"type": "string"}, "start_time": {"type": "string", "format": "date-time"}, "end_time": {"type": "string", "format": "date-time"}}}}}},
            "responses": {"200": {"description": "Vague mise à jour"}, "400": {"description": "Créneau invalide (plus court que la durée de l'examen, fin avant début)"}, "404": {"description": "Vague introuvable"}}
        }},
        "/api/online_exams/{exam_id}/makeup/candidates": {"get": {
            "tags": ["Rattrapage"], "summary": "Étudiants pouvant être admis au rattrapage",
            "description": "Étudiants inscrits pouvant être convoqués. Par défaut, les PRIORITAIRES remontés en premier : les ABSENTS (aucune copie : n'ont pas pu se connecter pour composer) et les étudiants SOUS LA MOYENNE (note < 10/20). `include_composed=1` renvoie tous les inscrits (les autres suivent) ; la copie d'origine reste intacte. La situation de chaque étudiant est son DERNIER résultat connu : celui du dernier rattrapage terminé où il était convoqué, sinon celui de l'examen d'origine — un absent au rattrapage est donc de nouveau proposé (autant de rattrapages que nécessaire). Un étudiant convoqué à un rattrapage pas encore terminé n'est pas prioritaire mais reste sélectionnable. Chaque ligne : `id, name, email, absent, below_average, composed, score, where` (rattrapage d'où vient le résultat, sinon null), `pending` (rattrapage pas encore terminé où il est convoqué), `in_target` et `makeup` (déjà dans le rattrapage `exam_id`). Réponse : `{candidates, total, priority_total, absent_total, below_total, composed_total}`. Si `exam_id` est un rattrapage, la liste vient de l'examen d'origine. Réservé au personnel qui gère l'examen.",
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}},
                           {"name": "search", "in": "query", "required": False, "schema": {"type": "string"}},
                           {"name": "include_composed", "in": "query", "required": False, "schema": {"type": "string", "enum": ["0", "1"]}},
                           {"name": "limit", "in": "query", "required": False, "schema": {"type": "integer", "maximum": 500}},
                           {"name": "offset", "in": "query", "required": False, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "`{candidates, total, priority_total, absent_total, below_total, composed_total}`"}, "403": {"description": "Accès non autorisé"}}
        }},
        "/api/online_exams/{exam_id}/makeups": {
            "get": {
                "tags": ["Rattrapage"], "summary": "Sessions de rattrapage d'un examen",
                "description": "Réponse `{makeups: [{id, title, start_time, end_time, status, students, participants}], makeup_of_id}`. Sur un rattrapage : tous les rattrapages de l'examen d'origine.",
                "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
                "responses": {"200": {"description": "Rattrapages"}}
            },
            "post": {
                "tags": ["Rattrapage"], "summary": "Organiser un rattrapage",
                "description": "Crée une SESSION À PART : un nouvel examen (`makeup_of_id` = examen d'origine) avec le même sujet et les mêmes réglages, ses propres horaires, ses surveillants, ses copies et sa publication de résultats. Seuls les étudiants choisis y accèdent (l'inscription à l'UE ne suffit pas). L'examen d'origine n'est PAS modifié (statut, horaires, vagues, copies). Ce n'est pas une vague : le rattrapage peut lui-même être passé par vagues. L'examen d'origine doit être terminé. Appelé sur un rattrapage (`exam_id` = rattrapage), crée un NOUVEAU rattrapage de l'examen d'origine (« Rattrapage 2 », « Rattrapage 3 »…) : autant de rattrapages que nécessaire. Les étudiants choisis reçoivent une notification et un e-mail avec la date et l'heure.",
                "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
                "requestBody": {"required": True, "content": {"application/json": {"schema": {"type": "object", "required": ["student_ids", "start_time", "end_time"],
                    "properties": {"student_ids": {"type": "array", "items": {"type": "integer"}},
                                   "start_time": {"type": "string", "format": "date-time"}, "end_time": {"type": "string", "format": "date-time"}}}}}},
                "responses": {"201": {"description": "Rattrapage créé : `{success, exam, students}`"}, "400": {"description": "Examen non terminé, créneau invalide (passé, plus court que la durée), étudiant non inscrit, ou examen déjà un rattrapage"}, "403": {"description": "Accès non autorisé"}}
            }
        },
        "/api/online_exams/{exam_id}/makeup_students": {"post": {
            "tags": ["Rattrapage"], "summary": "Ajouter des étudiants à un rattrapage existant",
            "description": "`exam_id` = le rattrapage. Ajoute des étudiants inscrits à l'examen d'origine (jamais en double) et les prévient. Refusé quand le rattrapage est terminé.",
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "requestBody": {"required": True, "content": {"application/json": {"schema": {"type": "object", "required": ["student_ids"],
                "properties": {"student_ids": {"type": "array", "items": {"type": "integer"}}}}}}},
            "responses": {"200": {"description": "`{success, added}`"}, "400": {"description": "Pas un rattrapage, rattrapage terminé, étudiant non inscrit"}}
        }},
        "/api/online_exams/{exam_id}/waves/{wave_id}/students": {"post": {
            "tags": ["Examens en ligne"], "summary": "Rattacher des étudiants à une vague",
            "description": "Déplace des étudiants inscrits vers cette vague (ou rattache ceux qui n'en ont pas). Refusé pour un étudiant qui a déjà commencé l'examen.",
            "parameters": [{"name": "exam_id", "in": "path", "required": True, "schema": {"type": "integer"}},
                           {"name": "wave_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "requestBody": {"required": True, "content": {"application/json": {"schema": {"type": "object", "required": ["student_ids"],
                "properties": {"student_ids": {"type": "array", "items": {"type": "integer"}}}}}}},
            "responses": {"200": {"description": "Étudiants rattachés"}, "400": {"description": "Étudiant non inscrit ou déjà commencé"}}
        }},
        "/api/exam_attempts/{attempt_id}/proctor-note": {"post": {
            "tags": ["Surveillant"], "summary": "Ajouter une note de surveillance sur une tentative (surveillant\/prof)",
            "parameters": [{"name": "attempt_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["note"],
                "properties": {"note": {"type": "string", "example": "Étudiant a regardé hors caméra à plusieurs reprises."}}
            }}}},
            "responses": {"200": {"description": "Note enregistrée"}}
        }},
        "/api/exam_attempts/{attempt_id}/proctor-notes": {"get": {
            "tags": ["Surveillant"], "summary": "Lire les notes de surveillance d'une tentative (surveillant\/prof)",
            "parameters": [{"name": "attempt_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Notes de surveillance"}}
        }},
        "/api/exam_attempts/{attempt_id}/review": {"get": {
            "tags": ["Examens en ligne"], "summary": "Révision détaillée d'une tentative (prof/admin)",
            "description": "Retourne la copie complète (réponses, feedback, incidents, notes de surveillance) ainsi que `corrector_name` (null si corrigé par l'IA, sinon nom de l'enseignant) et `question_scores` (détail par question — null si la copie n'a pas encore ce niveau de détail, voir /question-grades pour l'éditer).",
            "parameters": [{"name": "attempt_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Révision complète", "content": {"application/json": {"schema": {
                "type": "object", "properties": {
                    "corrector_name": {"type": "string", "nullable": True, "description": "null = correction IA, sinon nom de l'enseignant ayant corrigé/révisé"},
                    "question_scores": {"type": "array", "nullable": True, "items": {"type": "object", "properties": {
                        "num": {"type": "string"}, "type": {"type": "string", "enum": ["qcm", "qcm_multi", "vf", "appariement", "open"]},
                        "max": {"type": "number"}, "score": {"type": "number"}, "correct": {"type": "boolean"}, "given": {"type": "string"}, "feedback": {"type": "string"}
                    }}}
                }
            }}}}}
        }},
        "/api/exam_attempts/{attempt_id}/report/pdf": {"get": {
            "tags": ["Examens en ligne"], "summary": "Rapport PDF individuel d'une tentative",
            "parameters": [{"name": "attempt_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {
                "200": {"description": "PDF rapport", "content": {"application/pdf": {"schema": {"type": "string", "format": "binary"}}}}
            }
        }},
        "/api/exam_attempts/{attempt_id}/integrity-report": {"get": {
            "tags": ["Proctoring"], "summary": "Rapport d'intégrité complet d'une tentative",
            "description": "Score de risque, incidents détaillés, snapshots caméra, log d'activité.",
            "parameters": [{"name": "attempt_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Rapport d'intégrité"}}
        }},
        "/api/exam_attempts/{attempt_id}/face_reference": {"get": {
            "tags": ["Proctoring"], "summary": "Récupérer la photo de référence du visage de l'étudiant",
            "parameters": [{"name": "attempt_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Photo base64"}}
        }},
        # ══════════════════════════════════════════════════════════════════════
        # SÉCURITÉ / BIOMÉTRIE
        # ══════════════════════════════════════════════════════════════════════

        "/api/security/face_references": {"get": {
            "tags": ["Proctoring"], "summary": "Photos de référence enregistrées (admin)",
            "description": "Liste toutes les photos de visage de référence enregistrées par les étudiants.",
            "responses": {"200": {"description": "Références photo"}}
        }},

        # ══════════════════════════════════════════════════════════════════════
        # BANQUE DE QUESTIONS
        # ══════════════════════════════════════════════════════════════════════

        "/api/question_bank": {
            "get": {
                "tags": ["Intelligence Artificielle"], "summary": "Liste des questions sauvegardées",
                "parameters": [
                    {"name": "ec_id", "in": "query", "schema": {"type": "integer"}, "description": "Filtrer par EC"},
                    {"name": "type",  "in": "query", "schema": {"type": "string", "enum": ["qcm","open","short"]}}
                ],
                "responses": {"200": {"description": "Questions"}}
            },
            "post": {
                "tags": ["Intelligence Artificielle"], "summary": "Ajouter une question à la banque",
                "requestBody": {"required": True, "content": {"application/json": {"schema": {
                    "type": "object", "required": ["question","type"],
                    "properties": {
                        "question":  {"type": "string"},
                        "type":      {"type": "string", "enum": ["qcm","open","short"]},
                        "options":   {"type": "array", "items": {"type": "string"}, "description": "Choix pour QCM"},
                        "answer":    {"type": "string"},
                        "ec_id":     {"type": "integer"},
                        "points":    {"type": "number"}
                    }
                }}}},
                "responses": {"201": {"description": "Question ajoutée"}}
            }
        },
        "/api/question_bank/{q_id}": {
            "put": {
                "tags": ["Intelligence Artificielle"], "summary": "Éditer une question de la banque en place",
                "description": "Parité Moodle — les questions de la banque ne sont plus figées (titre, énoncé, barème, type, Bloom, EC, tags, statut).",
                "parameters": [{"name": "q_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
                "requestBody": {"content": {"application/json": {"schema": {
                    "type": "object",
                    "properties": {
                        "title":         {"type": "string"},
                        "content":       {"type": "string"},
                        "rubric":        {"type": "string"},
                        "question_type": {"type": "string"},
                        "bloom_level":   {"type": "string"},
                        "ec_id":         {"type": "integer", "nullable": True},
                        "tags":          {"type": "array", "items": {"type": "string"}},
                        "status":        {"type": "string", "enum": ["active", "hidden"]}
                    }
                }}}},
                "responses": {
                    "200": {"description": "Question mise à jour", "content": {"application/json": {"schema": {
                        "type": "object", "properties": {"success": {"type": "boolean"}, "question": {"type": "object"}}
                    }}}},
                    "400": {"description": "Titre ou contenu vide"},
                    "403": {"$ref": "#/components/responses/Forbidden"},
                    "404": {"description": "Question introuvable"}
                }
            },
            "delete": {
                "tags": ["Intelligence Artificielle"], "summary": "Supprimer une question de la banque",
                "parameters": [{"name": "q_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
                "responses": {"200": {"description": "Question supprimée"}}
            }
        },
        "/api/question_bank/{q_id}/duplicate": {"post": {
            "tags": ["Intelligence Artificielle"],
            "summary": "Dupliquer une question de la banque",
            "description": "Crée une copie (\"{titre} (copie)\") de la question — parité Moodle : créer une variante à partir d'une question existante sans repartir de zéro.",
            "parameters": [{"name": "q_id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {
                "201": {"description": "Question dupliquée", "content": {"application/json": {"schema": {
                    "type": "object", "properties": {"success": {"type": "boolean"}, "question": {"type": "object"}}
                }}}},
                "403": {"$ref": "#/components/responses/Forbidden"},
                "404": {"$ref": "#/components/responses/NotFound"}
            }
        }},
        "/api/question_bank/bulk_move": {"post": {
            "tags": ["Intelligence Artificielle"],
            "summary": "Déplacer plusieurs questions vers un autre EC (bulk move)",
            "description": "Parité Moodle (bulk move entre catégories). Un professeur ne peut déplacer que ses propres questions ; les questions sautées (skipped) appartiennent à un autre professeur.",
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["question_ids"],
                "properties": {
                    "question_ids": {"type": "array", "items": {"type": "integer"}},
                    "ec_id":        {"type": "integer", "nullable": True, "description": "null pour retirer l'EC des questions"}
                }
            }}}},
            "responses": {
                "200": {"description": "Questions déplacées", "content": {"application/json": {"schema": {
                    "type": "object",
                    "properties": {"success": {"type": "boolean"}, "moved": {"type": "integer"}, "skipped": {"type": "integer"}}
                }}}},
                "400": {"description": "Aucune question sélectionnée"},
                "403": {"$ref": "#/components/responses/Forbidden"}
            }
        }},
        "/api/question_bank/bulk_delete": {"post": {
            "tags": ["Intelligence Artificielle"],
            "summary": "Supprimer plusieurs questions de la banque (bulk delete)",
            "description": "Parité Moodle (bulk delete), au lieu de supprimer une par une. Un professeur ne peut supprimer que ses propres questions ; les questions sautées (skipped) appartiennent à un autre professeur.",
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["question_ids"],
                "properties": {"question_ids": {"type": "array", "items": {"type": "integer"}}}
            }}}},
            "responses": {
                "200": {"description": "Questions supprimées", "content": {"application/json": {"schema": {
                    "type": "object",
                    "properties": {"success": {"type": "boolean"}, "deleted": {"type": "integer"}, "skipped": {"type": "integer"}}
                }}}},
                "400": {"description": "Aucune question sélectionnée"}
            }
        }},
        "/api/question_bank/duplicates": {"get": {
            "tags": ["Intelligence Artificielle"],
            "summary": "Lister les paires de questions quasi-identiques dans la banque",
            "description": "Retourne toutes les paires de questions avec une similarité ≥ 95%.",
            "responses": {"200": {"description": "Paires en doublon", "content": {"application/json": {"schema": {
                "type": "object",
                "properties": {
                    "duplicates": {"type": "array", "items": {
                        "type": "object",
                        "properties": {
                            "q1":         {"type": "object", "properties": {"id": {"type": "integer"}, "title": {"type": "string"}}},
                            "q2":         {"type": "object", "properties": {"id": {"type": "integer"}, "title": {"type": "string"}}},
                            "similarity": {"type": "number", "description": "Pourcentage, ex: 96.5"}
                        }
                    }},
                    "count": {"type": "integer"}
                }
            }}}}}
        }},
        "/api/question_bank/duplicates/auto-clean": {"post": {
            "tags": ["Intelligence Artificielle"],
            "summary": "Nettoyer automatiquement les doublons de la banque",
            "description": "Supprime automatiquement les doublons détectés (≥95% de similarité) — conserve la question la plus ancienne de chaque paire, supprime la plus récente. Répété tant que de nouvelles paires apparaissent (cas A≈B≈C), avec une limite de sécurité de 10 passes.",
            "responses": {"200": {"description": "Doublons supprimés", "content": {"application/json": {"schema": {
                "type": "object",
                "properties": {
                    "success":       {"type": "boolean"},
                    "deleted_count": {"type": "integer"},
                    "deleted":       {"type": "array", "items": {"type": "object", "properties": {"id": {"type": "integer"}, "title": {"type": "string"}}}}
                }
            }}}}}
        }},
        "/api/question_bank/check_duplicate": {"post": {
            "tags": ["Intelligence Artificielle"],
            "summary": "Vérifier si un contenu est un doublon dans la banque",
            "description": "Vérifie si un contenu est similaire à ≥95% d'une question déjà en banque — utilisé avant sauvegarde/édition.",
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["content"],
                "properties": {
                    "content": {"type": "string"},
                    "id":      {"type": "integer", "description": "ID de la question en cours d'édition, à exclure de la comparaison"}
                }
            }}}},
            "responses": {"200": {"description": "Résultat de la vérification", "content": {"application/json": {"schema": {
                "type": "object",
                "properties": {
                    "duplicates":   {"type": "array", "items": {"type": "object", "properties": {"id": {"type": "integer"}, "title": {"type": "string"}, "similarity": {"type": "number"}}}},
                    "is_duplicate": {"type": "boolean"}
                }
            }}}}}
        }},
        "/api/question_bank/assemble": {"post": {
            "tags": ["Intelligence Artificielle"], "summary": "Assembler un sujet depuis la banque de questions",
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["question_ids"],
                "properties": {
                    "question_ids": {"type": "array", "items": {"type": "integer"}},
                    "title":        {"type": "string"},
                    "ec_id":        {"type": "integer"}
                }
            }}}},
            "responses": {"201": {"description": "Sujet assemblé"}}
        }},

        # ══════════════════════════════════════════════════════════════════════
        # NOTIFICATIONS
        # ══════════════════════════════════════════════════════════════════════

        "/api/notifications": {"get": {
            "tags": ["Tableaux de bord"], "summary": "Notifications non lues du professeur connecté",
            "responses": {"200": {"description": "Notifications", "content": {"application/json": {"schema": {
                "type": "array", "items": {
                    "type": "object",
                    "properties": {
                        "id":         {"type": "integer"},
                        "type":       {"type": "string"},
                        "message":    {"type": "string"},
                        "read":       {"type": "boolean"},
                        "created_at": {"type": "string", "format": "date-time"}
                    }
                }
            }}}}}
        }},
        "/api/notifications/mark-read": {"put": {
            "tags": ["Tableaux de bord"], "summary": "Marquer les notifications comme lues",
            "requestBody": {"content": {"application/json": {"schema": {
                "type": "object",
                "properties": {"ids": {"type": "array", "items": {"type": "integer"}, "description": "IDs à marquer (vide = toutes)"}}
            }}}},
            "responses": {"200": {"description": "Notifications mises à jour"}}
        }},
        "/api/notifications/dismiss": {"post": {
            "tags": ["Tableaux de bord"], "summary": "Supprimer des alertes de l'historique (personnel)",
            "description": "Personnel uniquement (403 pour un étudiant). Supprime définitivement, pour l'utilisateur connecté, les alertes de son historique Redis (page « Notifications ») : celles dont l'id est dans `ids`, ou toutes avec `all: true`. 503 si Redis est indisponible.",
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object",
                "properties": {
                    "ids": {"type": "array", "items": {"type": "string"}, "description": "Ids des alertes (champ `id` de GET /api/notifications)."},
                    "all": {"type": "boolean", "description": "true = vider tout l'historique."}
                }
            }}}},
            "responses": {"200": {"description": "{success, removed}"}, "400": {"description": "ids ou all requis"}, "403": {"description": "Étudiant"}, "503": {"description": "Historique indisponible"}}
        }},
        "/api/notifications/poll": {"get": {
            "tags": ["Tableaux de bord"],
            "summary": "Draine la file de notifications de l'utilisateur (réponse immédiate)",
            "description": "Lit et purge atomiquement (LRANGE + LTRIM en MULTI/EXEC, ordre FIFO) la file Redis `cei:notif:user:{id}` alimentée par `notif_bus.py`. Réponse immédiate, aucune connexion tenue : le client rappelle cet endpoint à intervalle court (~15s onglet visible, ~60s onglet caché). File bornée à 50 entrées, TTL 1h — un événement émis alors que le destinataire n'a aucun onglet ouvert est conservé puis livré au prochain poll (au lieu d'être perdu comme avec l'ancien Pub/Sub).",
            "responses": {
                "200": {"description": "Événements en attente (liste éventuellement vide)", "content": {"application/json": {"schema": {
                    "type": "object",
                    "properties": {
                        "has_events": {"type": "boolean", "example": True},
                        "events": {"type": "array", "items": {"type": "object", "properties": {
                            "type": {"type": "string"}, "title": {"type": "string"}, "message": {"type": "string"},
                            "ts": {"type": "integer", "description": "epoch ms d'émission"}
                        }}},
                        "has_event": {"type": "boolean", "description": "repli : = has_events (client d'une version précédente)"},
                        "event": {"type": "object", "description": "repli : 1er élément de events, ou null"}
                    }
                }}}}
            }
        }},

        # ══════════════════════════════════════════════════════════════════════
        # RELEVÉS — Routes manquantes
        # ══════════════════════════════════════════════════════════════════════

        "/api/transcripts/bulk-pdf": {"get": {
            "tags": ["Relevés de notes"], "summary": "Télécharger tous les relevés en un seul ZIP/PDF",
            "responses": {
                "200": {"description": "Archive", "content": {"application/zip": {"schema": {"type": "string", "format": "binary"}}}}
            }
        }},
        "/api/transcripts/{tid}": {"delete": {
            "tags": ["Relevés de notes"], "summary": "Supprimer un relevé de notes (admin)",
            "parameters": [{"name": "tid", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Relevé supprimé"}, "404": {"$ref": "#/components/responses/NotFound"}}
        }},
        "/api/transcripts/{tid}/publish": {"put": {
            "tags": ["Relevés de notes"], "summary": "Publier un relevé (le rendre visible à l'étudiant)",
            "parameters": [{"name": "tid", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "Relevé publié"}}
        }},

        # ══════════════════════════════════════════════════════════════════════
        # BIOMÉTRIE
        # ══════════════════════════════════════════════════════════════════════

        "/api/biometric/status": {"get": {
            "tags": ["Biométrie"], "summary": "Statut d'inscription biométrique de l'utilisateur connecté",
            "responses": {"200": {"description": "Statut", "content": {"application/json": {"schema": {
                "type": "object",
                "properties": {
                    "enrolled": {"type": "boolean"},
                    "method": {"type": "string", "enum": ["face"], "nullable": True},
                    "photo_url": {"type": "string", "nullable": True}
                }
            }}}}}
        }},
        "/api/biometric/enroll/face": {"post": {
            "tags": ["Biométrie"], "summary": "Inscrire (ou remplacer) sa reconnaissance faciale",
            "description": "Le descripteur (128 floats face-api.js) est calculé côté client et envoyé au serveur, qui stocke aussi la photo de référence en S3 pour audit.",
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["descriptor"],
                "properties": {
                    "descriptor": {"type": "array", "items": {"type": "number"}, "description": "128 floats face-api.js"},
                    "image_data": {"type": "string", "description": "dataURL JPEG — photo de référence"}
                }
            }}}},
            "responses": {"200": {"description": "Inscrit"}, "400": {"description": "Descripteur invalide"}}
        }},
        "/api/biometric/verify/face": {"post": {
            "tags": ["Biométrie"], "summary": "Vérifier son identité par reconnaissance faciale",
            "description": "Compare le descripteur envoyé à celui enregistré (distance euclidienne, seuil 0.55). En cas de correspondance, pose un flag Redis à usage unique (180s) consommé par POST /api/online_exams/{id}/start.",
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["descriptor"],
                "properties": {"descriptor": {"type": "array", "items": {"type": "number"}}}
            }}}},
            "responses": {
                "200": {"description": "Résultat de la comparaison", "content": {"application/json": {"schema": {
                    "type": "object", "properties": {"match": {"type": "boolean"}, "distance": {"type": "number"}}
                }}}},
                "404": {"description": "Aucune inscription faciale trouvée"}
            }
        }},
        "/api/biometric/fallback/call_request": {"post": {
            "tags": ["Biométrie"], "summary": "Demander un appel de vérification manuelle (repli après échecs répétés)",
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["exam_id"], "properties": {"exam_id": {"type": "integer"}}
            }}}},
            "responses": {"200": {"description": "Surveillant(s)/superviseur/professeur notifiés"}}
        }},
        "/api/biometric/fallback/private_token": {"get": {
            "tags": ["Biométrie"], "summary": "Token LiveKit pour la room d'appel de vérification biométrique",
            "description": "Room dédiée biometric-{student_id}-{exam_id} (aucune tentative d'examen n'existe encore à ce stade).",
            "parameters": [
                {"name": "exam_id", "in": "query", "required": True, "schema": {"type": "integer"}},
                {"name": "student_id", "in": "query", "required": False, "schema": {"type": "integer"}, "description": "Requis pour le staff ; déduit automatiquement pour l'étudiant"}
            ],
            "responses": {"200": {"description": "Token LiveKit"}, "503": {"description": "LiveKit non configuré"}}
        }},
        "/api/biometric/fallback/manual_verify": {"post": {
            "tags": ["Biométrie"], "summary": "Valider manuellement l'identité d'un étudiant (staff, pendant l'appel)",
            "requestBody": {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "required": ["exam_id", "student_id"],
                "properties": {"exam_id": {"type": "integer"}, "student_id": {"type": "integer"}}
            }}}},
            "responses": {"200": {"description": "Identité validée — l'étudiant peut réessayer d'accéder à l'examen"}, "403": {"description": "Non habilité pour cet examen"}}
        }},

        # ══════════════════════════════════════════════════════════════════════
        # SYSTÈME
        # ══════════════════════════════════════════════════════════════════════

        "/api/health": {"get": {
            "tags": ["Système"], "summary": "Health check (sans authentification)",
            "description": "Pour load balancer / monitoring — vérifie la connectivité base de données et Redis. Exempté du rate-limiting.",
            "security": [],
            "responses": {
                "200": {"description": "Tous les checks OK", "content": {"application/json": {"schema": {
                    "type": "object",
                    "properties": {
                        "status": {"type": "string", "enum": ["ok", "degraded"]},
                        "checks": {"type": "object", "properties": {
                            "database": {"type": "string", "enum": ["ok", "error"]},
                            "redis":    {"type": "string", "enum": ["ok", "unavailable"]}
                        }}
                    }
                }}}},
                "503": {"description": "Au moins un check en échec (status=degraded)"}
            }
        }},
    }
}

# ─────────────────────────────────────────────────────────────────────────────
# Enrichissement automatique — exemples JSON pour TOUTES les réponses
# ─────────────────────────────────────────────────────────────────────────────

_SCHEMA_EXAMPLES = {
    "User": {
        "id": 7, "email": "amadou.diallo@unchk.edu.sn", "full_name": "Amadou Diallo",
        "role": "student", "is_active": True, "has_email": True,
        "created_at": "2026-09-01T08:00:00Z"
    },
    "Subject": {
        "id": 12, "title": "Examen de Réseaux L3 — Session 2026",
        "content": "Partie 1 : Protocoles TCP/IP\nQ1. Expliquez le mécanisme de TCP Three-Way Handshake.",
        "rubric": "Q1 : 4 pts | Q2 : 6 pts | Q3 : 10 pts",
        "ec_id": 3, "creator_id": 5, "created_at": "2026-10-15T10:30:00Z", "papers_count": 28
    },
    "StudentPaper": {
        "id": 34, "subject_id": 12, "student_id": 7, "student_name": "Amadou Diallo",
        "score": 14.5,
        "grade": "Bonne maîtrise des protocoles. Q3 partiellement réussie — revoir la segmentation.",
        "filename": "copie_amadou_diallo.pdf",
        "corrected_at": "2026-10-20T14:22:00Z", "email_sent": True
    },
    "OnlineExam": {
        "id": 5, "title": "Examen Final Réseaux L3", "subject_id": 12, "subject_title": "Réseaux et Télécommunications",
        "duration_minutes": 150, "status": "active",
        "start_time": "2026-11-10T09:00:00Z", "end_time": "2026-11-10T11:30:00Z",
        "max_tab_switches": 2, "enable_copy_paste": False, "enable_right_click": False,
        "enable_file_download": False, "results_published": False,
        "creator_name": "Pr. Fatou Ndiaye", "created_at": "2026-11-01T00:00:00Z",
        "is_active": True, "attempts_count": 24
    },
    "ExamAttempt": {
        "id": 88, "exam_id": 5, "student_id": 7, "student_name": "Amadou Diallo",
        "status": "in_progress", "score": None, "risk_score": 15,
        "tab_switches": 1, "warnings_count": 0,
        "started_at": "2026-11-10T09:02:00Z", "submitted_at": None
    },
    "Formation": {
        "id": 1, "name": "Licence Informatique", "code": "LI",
        "description": "Formation Licence 3 en Informatique", "duration_years": 3
    },
    "Semester": {"id": 2, "name": "Semestre 1", "formation_id": 1, "order": 1},
    "UE": {
        "id": 4, "name": "Réseaux et Télécommunications", "code": "RT301",
        "semester_id": 2, "credits": 6, "coefficient": 2
    },
    "EC": {
        "id": 8, "name": "Protocoles TCP/IP", "code": "RT301-01", "ue_id": 4,
        "coefficient": 1, "cm": 24, "td": 12, "tp": 12, "tpe": 0, "projets": 0, "vht": 48, "is_active": True
    },
    "Reclamation": {
        "id": 3, "paper_id": 34,
        "reason": "La question 2 a été mal évaluée — ma réponse sur le routage OSPF est correcte.",
        "status": "pending", "response": None,
        "ia_proposed_status": None, "ia_proposed_score": None,
        "created_at": "2026-10-22T10:00:00Z"
    },
    "GradeTranscript": {
        "id": 1, "student_id": 7, "student_name": "Amadou Diallo",
        "semester_id": 2, "semester_name": "Semestre 1",
        "formation_name": "Licence Informatique", "gpa": 13.4,
        "total_credits": 30, "obtained_credits": 28, "validated": True,
        "generated_at": "2026-12-15T09:00:00Z"
    },
    "AgentAlert": {
        "exam_id": 5, "exam_title": "Examen Final Réseaux L3", "attempt_id": 88,
        "student_name": "Amadou Diallo", "risk_score": 75, "level": "ALERTE",
        "no_face": 3, "multi_face": 1, "tab_switches": 2,
        "ai_note": "Comportement suspect — visage absent 3 fois consécutives.",
        "timestamp": "2026-11-10T09:45:00Z", "read": False
    },
    "ExamIncident": {
        "id": 10, "attempt_id": 88, "student_name": "Amadou Diallo",
        "event_type": "tab_switch", "severity": "medium",
        "timestamp": "2026-11-10T09:30:00Z"
    },
    "Error": {"error": "Message d'erreur détaillé"},
    "Success": {"success": True, "message": "Opération effectuée avec succès"},
}

_STATUS_EXAMPLES = {
    "200": {"success": True, "message": "Opération effectuée avec succès"},
    "201": {"success": True, "id": 42, "message": "Ressource créée avec succès"},
    "400": {"error": "Requête invalide — paramètre manquant ou valeur incorrecte"},
    "401": {"error": "Token manquant, invalide ou expiré"},
    "403": {"error": "Droits insuffisants pour cette action"},
    "404": {"error": "Ressource introuvable"},
    "409": {"error": "Conflit — cette ressource existe déjà"},
}


def _type_default(t):
    """Valeur par défaut selon le type JSON."""
    return {"integer": 1, "number": 1.5, "boolean": True, "array": [], "object": {}}.get(t, "valeur")


def _example_from_props(props):
    """Construit un dict exemple depuis les properties d'un schéma inline."""
    out = {}
    for k, v in props.items():
        if "example" in v:
            out[k] = v["example"]
        elif "default" in v:
            out[k] = v["default"]
        elif v.get("type") == "array":
            inner = v.get("items", {})
            inner_ref = inner.get("$ref", "").split("/")[-1]
            out[k] = [_SCHEMA_EXAMPLES[inner_ref]] if inner_ref in _SCHEMA_EXAMPLES else []
        elif v.get("type") == "object" and "properties" in v:
            out[k] = _example_from_props(v["properties"])
        elif "$ref" in v:
            name = v["$ref"].split("/")[-1]
            out[k] = _SCHEMA_EXAMPLES.get(name, {})
        else:
            out[k] = _type_default(v.get("type", "string"))
    return out


def _enrich_spec(spec):
    """Injecte automatiquement des exemples JSON dans toutes les réponses API."""
    for _path, methods in spec["paths"].items():
        for _method, operation in methods.items():
            if not isinstance(operation, dict):
                continue
            for code, resp in operation.get("responses", {}).items():
                if not isinstance(resp, dict) or "$ref" in resp:
                    continue

                content = resp.get("content", {})

                # Réponse sans content du tout → exemple générique par code HTTP
                if not content:
                    resp["content"] = {
                        "application/json": {
                            "example": _STATUS_EXAMPLES.get(str(code), {"success": True})
                        }
                    }
                    continue

                # Réponse JSON sans example → injecter exemple concret
                aj = content.get("application/json", {})
                if not aj or "example" in aj:
                    continue

                schema = aj.get("schema", {})
                ref    = schema.get("$ref", "")
                name   = ref.split("/")[-1] if ref else ""

                if name in _SCHEMA_EXAMPLES:
                    # Schéma par référence connu
                    aj["example"] = _SCHEMA_EXAMPLES[name]
                elif schema.get("type") == "array":
                    # Tableau : exemple = liste avec un élément
                    items    = schema.get("items", {})
                    item_ref = items.get("$ref", "").split("/")[-1]
                    if item_ref in _SCHEMA_EXAMPLES:
                        aj["example"] = [_SCHEMA_EXAMPLES[item_ref]]
                    elif items.get("type") == "object" and "properties" in items:
                        aj["example"] = [_example_from_props(items["properties"])]
                    else:
                        aj["example"] = []
                elif schema.get("type") == "object" and "properties" in schema:
                    # Schéma inline avec properties
                    aj["example"] = _example_from_props(schema["properties"])
                else:
                    # Fallback générique
                    aj["example"] = _STATUS_EXAMPLES.get(str(code), {"success": True})

    return spec


OPENAPI_SPEC = _enrich_spec(OPENAPI_SPEC)

# Calculé depuis OPENAPI_SPEC lui-même (jamais à mettre à jour à la main) --
# affiché dans les badges Swagger UI / ReDoc ci-dessous via {ENDPOINT_COUNT}.
_ENDPOINT_COUNT = sum(
    len([k for k in methods if k in ('get', 'post', 'put', 'delete', 'patch')])
    for methods in OPENAPI_SPEC['paths'].values()
)

# ─────────────────────────────────────────────────────────────────────────────
# HTML Swagger UI & ReDoc
# ─────────────────────────────────────────────────────────────────────────────

_CEI_SVG_LOGO = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 44 44" fill="none" aria-hidden="true">
  <rect width="44" height="44" rx="9" fill="rgba(255,255,255,0.12)" stroke="rgba(255,255,255,0.22)" stroke-width="1"/>
  <!-- Toque académique — mortarboard -->
  <path d="M22 9 L36 16.5 L22 24 L8 16.5 Z" fill="white"/>
  <path d="M13 20 L13 29.5 C17.5 34 26.5 34 31 29.5 L31 20" fill="rgba(255,255,255,0.18)" stroke="white" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>
  <line x1="36" y1="16.5" x2="36" y2="26" stroke="white" stroke-width="2" stroke-linecap="round"/>
  <circle cx="36" cy="28.5" r="3" fill="#10b981"/>
</svg>"""

_SWAGGER_HTML = """<!DOCTYPE html>
<html lang="fr">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>CEI — Documentation API</title>
  <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/swagger-ui-dist@5/swagger-ui.css">
  <style>
    *, *::before, *::after { box-sizing: border-box; }

    html, body {
      margin: 0; padding: 0;
      background: #f1f5f9;
      font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Arial, sans-serif;
      color: #1e293b;
    }

    /* ═══════════════════════════════════
       HEADER PERSONNALISÉ
    ═══════════════════════════════════ */
    .cei-header {
      background: #1e3a8a;
      border-bottom: 3px solid #1d4ed8;
      padding: 0;
      position: sticky;
      top: 0;
      z-index: 1000;
      box-shadow: 0 2px 12px rgba(0,0,0,0.22);
    }
    .cei-header-inner {
      max-width: 1400px;
      margin: 0 auto;
      padding: 0 24px;
      height: 60px;
      display: flex;
      align-items: center;
      gap: 16px;
    }
    .cei-logo-wrap {
      display: flex;
      align-items: center;
      gap: 12px;
      text-decoration: none;
      flex-shrink: 0;
    }
    .cei-logo-wrap svg { width: 36px; height: 36px; }
    .cei-brand-name {
      font-size: 16px;
      font-weight: 800;
      color: #ffffff;
      letter-spacing: .2px;
      line-height: 1.1;
    }
    .cei-brand-sub {
      font-size: 11px;
      color: rgba(255,255,255,.6);
      font-weight: 500;
      letter-spacing: .4px;
      text-transform: uppercase;
    }
    .cei-header-divider {
      width: 1px;
      height: 32px;
      background: rgba(255,255,255,.18);
      flex-shrink: 0;
    }
    .cei-header-meta {
      display: flex;
      align-items: center;
      gap: 8px;
      flex: 1;
    }
    .cei-badge {
      display: inline-flex;
      align-items: center;
      padding: 3px 10px;
      border-radius: 99px;
      font-size: 11.5px;
      font-weight: 700;
      letter-spacing: .3px;
    }
    .cei-badge-version { background: #1d4ed8; color: #fff; }
    .cei-badge-oas     { background: rgba(255,255,255,.12); color: rgba(255,255,255,.85); border: 1px solid rgba(255,255,255,.2); }
    .cei-badge-count   { background: rgba(16,185,129,.18); color: #6ee7b7; border: 1px solid rgba(16,185,129,.3); }
    .cei-header-nav {
      display: flex;
      align-items: center;
      gap: 4px;
      margin-left: auto;
    }
    .cei-nav-link {
      padding: 6px 14px;
      border-radius: 6px;
      font-size: 13px;
      font-weight: 600;
      color: rgba(255,255,255,.75);
      text-decoration: none;
      border: 1px solid transparent;
      transition: all .15s;
    }
    .cei-nav-link:hover { background: rgba(255,255,255,.1); color: #fff; }
    .cei-nav-link.active { background: rgba(255,255,255,.15); color: #fff; border-color: rgba(255,255,255,.25); }

    /* ═══════════════════════════════════
       MASQUER TOPBAR SWAGGER PAR DÉFAUT
    ═══════════════════════════════════ */
    .swagger-ui .topbar { display: none !important; }

    /* ═══════════════════════════════════
       ZONE PRINCIPALE
    ═══════════════════════════════════ */
    .swagger-ui { background: #f1f5f9; font-size: 15px; }
    .swagger-ui .wrapper { padding: 0 20px !important; }

    /* ═══════════════════════════════════
       BLOC INFO — REDESIGN COMPLET
    ═══════════════════════════════════ */
    .swagger-ui .info {
      background: #ffffff;
      border-radius: 0 0 12px 12px;
      border-top: none;
      border: 1px solid #e2e8f0;
      border-top: none;
      padding: 28px 32px 24px;
      margin: 0 0 20px;
      box-shadow: 0 1px 6px rgba(0,0,0,0.06);
    }
    /* Accent bleu sur le bord gauche */
    .swagger-ui .info::before {
      content: '';
      display: block;
      position: absolute;
      left: 0; top: 0; bottom: 0;
      width: 4px;
      background: #1d4ed8;
      border-radius: 4px 0 0 4px;
    }
    .swagger-ui .info { position: relative; }

    .swagger-ui .info hgroup.main { margin-bottom: 16px; }
    .swagger-ui .info .title {
      font-size: 22px !important;
      font-weight: 800 !important;
      color: #1e3a8a !important;
      letter-spacing: -.3px;
      line-height: 1.3 !important;
    }
    /* Masquer les badges version/OAS générés par Swagger UI (on a les nôtres) */
    .swagger-ui .info .title small { display: none !important; }
    .swagger-ui .info .title small.version-stamp { display: none !important; }

    .swagger-ui .info p,
    .swagger-ui .info li,
    .swagger-ui .renderedMarkdown p {
      font-size: 14.5px !important;
      line-height: 1.75 !important;
      color: #475569 !important;
    }
    .swagger-ui .info h2,
    .swagger-ui .renderedMarkdown h2 {
      font-size: 15px !important;
      font-weight: 700 !important;
      color: #1e293b !important;
      margin: 20px 0 8px !important;
      padding-bottom: 4px !important;
      border-bottom: 1.5px solid #e2e8f0 !important;
    }
    .swagger-ui .renderedMarkdown table {
      border-collapse: collapse !important;
      font-size: 13.5px !important;
      width: auto !important;
      border-radius: 6px !important;
      overflow: hidden !important;
      border: 1px solid #e2e8f0 !important;
      margin: 8px 0 16px !important;
    }
    .swagger-ui .renderedMarkdown th {
      background: #f1f5f9 !important;
      color: #1e293b !important;
      font-weight: 700 !important;
      padding: 8px 14px !important;
      text-align: left !important;
      border-bottom: 1.5px solid #e2e8f0 !important;
    }
    .swagger-ui .renderedMarkdown td {
      padding: 7px 14px !important;
      color: #475569 !important;
      border-bottom: 1px solid #f1f5f9 !important;
    }
    .swagger-ui .renderedMarkdown code {
      background: #eff6ff !important;
      color: #1d4ed8 !important;
      padding: 2px 6px !important;
      border-radius: 4px !important;
      font-size: 13px !important;
      font-family: 'SFMono-Regular', Menlo, Consolas, monospace !important;
    }
    .swagger-ui .info .base-url {
      font-size: 13px !important;
      color: #64748b !important;
      background: #f8fafc !important;
      border: 1px solid #e2e8f0 !important;
      border-radius: 6px !important;
      padding: 5px 12px !important;
      display: inline-block !important;
      margin-top: 8px !important;
    }

    /* Contact links in info */
    .swagger-ui .info a { color: #2563eb !important; }

    /* ═══════════════════════════════════
       FILTRE / RECHERCHE
    ═══════════════════════════════════ */
    .swagger-ui .filter-container { padding: 0 0 12px !important; }
    .swagger-ui .filter input {
      font-size: 14px !important;
      padding: 9px 14px !important;
      border-radius: 8px !important;
      border: 1.5px solid #cbd5e1 !important;
      background: #ffffff !important;
      color: #1e293b !important;
      width: 100% !important;
      box-shadow: 0 1px 3px rgba(0,0,0,0.05) !important;
    }
    .swagger-ui .filter input:focus {
      border-color: #2563eb !important;
      outline: none !important;
      box-shadow: 0 0 0 3px rgba(37,99,235,.15) !important;
    }

    /* ═══════════════════════════════════
       TAGS / GROUPES
    ═══════════════════════════════════ */
    .swagger-ui .opblock-tag {
      font-size: 17px !important;
      font-weight: 700 !important;
      color: #1e3a8a !important;
      border-bottom: 2px solid #dbeafe !important;
      padding: 12px 4px 8px !important;
      margin-top: 8px !important;
    }
    .swagger-ui .opblock-tag:hover { background: #f0f9ff !important; border-radius: 6px !important; }
    .swagger-ui .opblock-tag-section h3 { font-size: 17px !important; }
    .swagger-ui .opblock-tag small {
      font-size: 13px !important;
      color: #64748b !important;
      font-weight: 400 !important;
    }

    /* ═══════════════════════════════════
       BLOCS DE ROUTES
    ═══════════════════════════════════ */
    .swagger-ui .opblock {
      border-radius: 8px !important;
      margin-bottom: 5px !important;
      box-shadow: 0 1px 3px rgba(0,0,0,0.06) !important;
      border-width: 1px !important;
    }
    .swagger-ui .opblock.is-open { box-shadow: 0 2px 8px rgba(0,0,0,0.1) !important; }
    .swagger-ui .opblock-summary { padding: 10px 16px !important; align-items: center !important; }
    .swagger-ui .opblock-summary-method {
      font-size: 12px !important;
      font-weight: 800 !important;
      min-width: 70px !important;
      text-align: center !important;
      border-radius: 5px !important;
      padding: 5px 0 !important;
      letter-spacing: .5px;
    }
    .swagger-ui .opblock-summary-path {
      font-size: 14.5px !important;
      font-weight: 600 !important;
      color: #1e293b !important;
      font-family: 'SFMono-Regular', Menlo, Consolas, monospace !important;
    }
    .swagger-ui .opblock-summary-description {
      font-size: 13.5px !important;
      color: #64748b !important;
    }

    /* ── Couleurs méthodes HTTP — sans violet ── */
    .swagger-ui .opblock-get    .opblock-summary-method { background: #0369a1 !important; }
    .swagger-ui .opblock-get    { border-color: #bae6fd !important; }
    .swagger-ui .opblock-post   .opblock-summary-method { background: #15803d !important; }
    .swagger-ui .opblock-post   { border-color: #bbf7d0 !important; }
    .swagger-ui .opblock-put    .opblock-summary-method { background: #b45309 !important; }
    .swagger-ui .opblock-put    { border-color: #fde68a !important; }
    .swagger-ui .opblock-patch  .opblock-summary-method { background: #0f766e !important; }
    .swagger-ui .opblock-patch  { border-color: #99f6e4 !important; }
    .swagger-ui .opblock-delete .opblock-summary-method { background: #b91c1c !important; }
    .swagger-ui .opblock-delete { border-color: #fecaca !important; }

    /* ═══════════════════════════════════
       INTÉRIEUR DÉPLIÉ
    ═══════════════════════════════════ */
    .swagger-ui .opblock-body {
      background: #ffffff !important;
      border-radius: 0 0 8px 8px !important;
      padding: 18px 20px !important;
    }
    .swagger-ui .opblock-section-header {
      background: #f8fafc !important;
      border-radius: 6px !important;
      padding: 8px 12px !important;
      margin-bottom: 12px !important;
    }
    .swagger-ui .opblock-section-header h4 {
      font-size: 13px !important;
      font-weight: 700 !important;
      color: #374151 !important;
      text-transform: uppercase !important;
      letter-spacing: .6px !important;
    }

    /* ═══════════════════════════════════
       PARAMÈTRES
    ═══════════════════════════════════ */
    .swagger-ui table thead tr th,
    .swagger-ui .parameters-col_name,
    .swagger-ui .parameter__name {
      font-size: 13.5px !important;
      color: #1e293b !important;
      font-weight: 700 !important;
    }
    .swagger-ui table tbody tr td,
    .swagger-ui .parameter__type,
    .swagger-ui .parameter__in {
      font-size: 13.5px !important;
      color: #475569 !important;
    }
    .swagger-ui .parameter__name.required::after { color: #dc2626 !important; }
    .swagger-ui .parameter__in {
      background: #f1f5f9 !important;
      border-radius: 4px !important;
      padding: 1px 6px !important;
      font-size: 12px !important;
    }

    /* ═══════════════════════════════════
       CHAMPS TRY IT OUT
    ═══════════════════════════════════ */
    .swagger-ui input[type=text],
    .swagger-ui textarea,
    .swagger-ui select {
      font-size: 14px !important;
      border: 1.5px solid #cbd5e1 !important;
      border-radius: 6px !important;
      padding: 8px 12px !important;
      background: #ffffff !important;
      color: #1e293b !important;
    }
    .swagger-ui input[type=text]:focus,
    .swagger-ui textarea:focus {
      border-color: #2563eb !important;
      box-shadow: 0 0 0 3px rgba(37,99,235,.12) !important;
      outline: none !important;
    }

    /* ═══════════════════════════════════
       BOUTONS
    ═══════════════════════════════════ */
    .swagger-ui .btn {
      font-size: 13px !important;
      font-weight: 600 !important;
      border-radius: 6px !important;
    }
    .swagger-ui .btn.execute {
      background: #1d4ed8 !important;
      color: #ffffff !important;
      font-size: 14px !important;
      padding: 9px 24px !important;
      border: none !important;
    }
    .swagger-ui .btn.execute:hover { background: #1e3a8a !important; }
    .swagger-ui .btn.cancel { color: #dc2626 !important; border-color: #fca5a5 !important; }
    .swagger-ui .try-out__btn { font-weight: 700 !important; }
    .swagger-ui .auth-wrapper .authorize {
      border-color: #1d4ed8 !important;
      color: #1d4ed8 !important;
    }
    .swagger-ui .btn.authorize svg { fill: #1d4ed8 !important; }

    /* ═══════════════════════════════════
       RÉPONSES
    ═══════════════════════════════════ */
    .swagger-ui .responses-inner h4,
    .swagger-ui .response-col_status { font-size: 14px !important; font-weight: 700 !important; }
    .swagger-ui .response-col_description { font-size: 14px !important; color: #475569 !important; }
    .swagger-ui .highlight-code pre,
    .swagger-ui .microlight {
      font-size: 13px !important;
      line-height: 1.65 !important;
      background: #f8fafc !important;
      border: 1px solid #e2e8f0 !important;
      border-radius: 6px !important;
      padding: 14px !important;
      color: #1e293b !important;
    }
    .swagger-ui .response-col_status .response-undocumented { color: #94a3b8 !important; }

    /* ═══════════════════════════════════
       SCHÉMAS / MODELS
    ═══════════════════════════════════ */
    .swagger-ui section.models {
      background: #ffffff !important;
      border: 1px solid #e2e8f0 !important;
      border-radius: 10px !important;
      padding: 4px 0 !important;
      margin-top: 20px !important;
    }
    .swagger-ui section.models h4 { font-size: 15px !important; font-weight: 700 !important; color: #1e3a8a !important; }
    .swagger-ui .model-title { font-size: 14px !important; font-weight: 700 !important; color: #1e3a8a !important; }
    .swagger-ui .model { font-size: 14px !important; color: #475569 !important; }
    .swagger-ui .prop-type { color: #0369a1 !important; font-weight: 600 !important; }
    .swagger-ui .prop-format { color: #64748b !important; font-size: 12px !important; }
  </style>
</head>
<body>

<!-- ═══ HEADER PERSONNALISÉ ═══ -->
<header class="cei-header">
  <div class="cei-header-inner">
    <div class="cei-logo-wrap">
      """ + _CEI_SVG_LOGO + """
      <div>
        <div class="cei-brand-name">Centre d'Examen Intelligent</div>
        <div class="cei-brand-sub">UNCHK &mdash; VisioPLUS</div>
      </div>
    </div>
    <div class="cei-header-divider"></div>
    <div class="cei-header-meta">
      <span class="cei-badge cei-badge-version">v2.1</span>
      <span class="cei-badge cei-badge-oas">OpenAPI 3.0</span>
      <span class="cei-badge cei-badge-count">{ENDPOINT_COUNT} endpoints</span>
    </div>
    <nav class="cei-header-nav">
      <a class="cei-nav-link active" href="/api/docs">Swagger UI</a>
      <a class="cei-nav-link" href="/api/docs/redoc">ReDoc</a>
      <a class="cei-nav-link" href="/api/docs/openapi.json">JSON</a>
      <a class="cei-nav-link" href="#" onclick="ceiDocsLogout(event)" title="Oublie les identifiants mis en cache par le navigateur pour cette page — si la fenêtre de connexion ne réapparaît pas, fermez complètement l'onglet." style="color:#fca5a5;border-color:rgba(252,165,165,.3);">
        &#8618; Se déconnecter
      </a>
    </nav>
    <script>
      function ceiDocsLogout(e) {
        e.preventDefault();
        fetch(window.location.pathname, { headers: { 'Authorization': 'Basic ' + btoa('logout:logout') }, cache: 'no-store' })
          .catch(function(){})
          .finally(function(){ window.location.reload(); });
      }
    </script>
  </div>
</header>

<div id="swagger-ui"></div>

<script src="https://cdn.jsdelivr.net/npm/swagger-ui-dist@5/swagger-ui-bundle.js"></script>
<script>
  SwaggerUIBundle({
    url: '/api/docs/openapi.json',
    dom_id: '#swagger-ui',
    presets: [SwaggerUIBundle.presets.apis, SwaggerUIBundle.SwaggerUIStandalonePreset],
    layout: 'BaseLayout',
    deepLinking: true,
    filter: true,
    tryItOutEnabled: true,
    // Volontairement désactivé (pas un oubli) : le jeton Bearer expire au
    // bout d'1h, et un jeton persistant dans le navigateur pendant des
    // jours donne un "Token expiré" trompeur qui ressemble à un bug de
    // l'API — voir la mésaventure du 25/09. Sans persistance, la fenêtre
    // "Authorize" repart à zéro à chaque chargement de page : on est
    // obligé de ressaisir un jeton forcément à jour.
    persistAuthorization: false,
    displayRequestDuration: true,
    docExpansion: 'none',
    defaultModelsExpandDepth: 2,
    syntaxHighlight: { activated: true, theme: 'agate' },
  });
</script>
</body>
</html>"""

_REDOC_HTML = """<!DOCTYPE html>
<html lang="fr">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>CEI — Documentation API</title>
  <style>
    *, *::before, *::after { box-sizing: border-box; }
    html, body { margin: 0; padding: 0; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Arial, sans-serif; }

    /* ════════════ HEADER ════════════ */
    .cei-header {
      background: #1e3a8a;
      border-bottom: 3px solid #1d4ed8;
      position: fixed;
      top: 0; left: 0; right: 0;
      height: 60px;
      z-index: 9999;
      box-shadow: 0 2px 16px rgba(0,0,0,0.28);
    }
    .cei-header-inner {
      padding: 0 24px;
      height: 60px;
      display: flex;
      align-items: center;
      gap: 16px;
    }
    .cei-logo-wrap {
      display: flex; align-items: center; gap: 12px;
      text-decoration: none; flex-shrink: 0;
    }
    .cei-logo-wrap svg { width: 36px; height: 36px; }
    .cei-brand-name {
      font-size: 15.5px; font-weight: 800; color: #fff;
      letter-spacing: .1px; line-height: 1.15;
    }
    .cei-brand-sub {
      font-size: 10.5px; color: rgba(255,255,255,.55);
      font-weight: 500; letter-spacing: .5px; text-transform: uppercase;
    }
    .cei-divider { width: 1px; height: 30px; background: rgba(255,255,255,.18); flex-shrink: 0; }
    .cei-meta { display: flex; align-items: center; gap: 7px; flex: 1; }
    .cei-badge {
      display: inline-flex; align-items: center;
      padding: 3px 10px; border-radius: 99px;
      font-size: 11px; font-weight: 700; letter-spacing: .4px;
    }
    .b-v  { background: #1d4ed8; color: #fff; }
    .b-o  { background: rgba(255,255,255,.1); color: rgba(255,255,255,.8); border: 1px solid rgba(255,255,255,.2); }
    .b-e  { background: rgba(16,185,129,.15); color: #6ee7b7; border: 1px solid rgba(16,185,129,.3); }
    .cei-nav { display: flex; align-items: center; gap: 4px; margin-left: auto; }
    .n-link {
      padding: 6px 14px; border-radius: 6px; font-size: 13px; font-weight: 600;
      color: rgba(255,255,255,.7); text-decoration: none;
      border: 1px solid transparent; transition: background .15s, color .15s;
    }
    .n-link:hover { background: rgba(255,255,255,.1); color: #fff; }
    .n-link.on { background: rgba(255,255,255,.14); color: #fff; border-color: rgba(255,255,255,.22); }

    /* Décalage pour le header fixe */
    body > redoc { display: block; margin-top: 60px; }

    /* ════════════ REDOC OVERRIDES ════════════ */
    /* Sidebar */
    [data-role="search-input"] { border-radius: 6px !important; }

    /* Filet séparateur entre sections */
    .redoc-wrap { padding-top: 0 !important; }
  </style>
</head>
<body>

<header class="cei-header">
  <div class="cei-header-inner">
    <div class="cei-logo-wrap">
      <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 44 44" fill="none" aria-hidden="true">
        <rect width="44" height="44" rx="9" fill="rgba(255,255,255,0.12)" stroke="rgba(255,255,255,0.22)" stroke-width="1"/>
        <path d="M22 9 L36 16.5 L22 24 L8 16.5 Z" fill="white"/>
        <path d="M13 20 L13 29.5 C17.5 34 26.5 34 31 29.5 L31 20" fill="rgba(255,255,255,0.18)" stroke="white" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>
        <line x1="36" y1="16.5" x2="36" y2="26" stroke="white" stroke-width="2" stroke-linecap="round"/>
        <circle cx="36" cy="28.5" r="3" fill="#10b981"/>
      </svg>
      <div>
        <div class="cei-brand-name">Centre d'Examen Intelligent</div>
        <div class="cei-brand-sub">UNCHK &mdash; VisioPLUS</div>
      </div>
    </div>
    <div class="cei-divider"></div>
    <div class="cei-meta">
      <span class="cei-badge b-v">v2.1</span>
      <span class="cei-badge b-o">OpenAPI 3.0</span>
      <span class="cei-badge b-e">{ENDPOINT_COUNT} endpoints</span>
    </div>
    <nav class="cei-nav">
      <a class="n-link" href="/api/docs">Swagger UI</a>
      <a class="n-link on" href="/api/docs/redoc">ReDoc</a>
      <a class="n-link" href="/api/docs/openapi.json">JSON</a>
      <a class="n-link" href="#" onclick="ceiDocsLogout(event)" title="Oublie les identifiants mis en cache par le navigateur pour cette page — si la fenêtre de connexion ne réapparaît pas, fermez complètement l'onglet." style="color:#fca5a5;">
        &#8618; Se déconnecter
      </a>
    </nav>
  </div>
</header>
<script>
  function ceiDocsLogout(e) {
    e.preventDefault();
    fetch(window.location.pathname, { headers: { 'Authorization': 'Basic ' + btoa('logout:logout') }, cache: 'no-store' })
      .catch(function(){})
      .finally(function(){ window.location.reload(); });
  }
</script>

<redoc
  spec-url='/api/docs/openapi.json'
  expand-responses="200,201"
  hide-download-button
  required-props-first
  sort-props-alphabetically="false"
  theme='{
    "colors": {
      "primary":    { "main": "#1d4ed8" },
      "success":    { "main": "#15803d" },
      "warning":    { "main": "#b45309" },
      "error":      { "main": "#b91c1c" },
      "text":       { "primary": "#1e293b", "secondary": "#475569" },
      "border":     { "dark": "#cbd5e1", "light": "#e2e8f0" },
      "responses": {
        "success":  { "color": "#15803d", "backgroundColor": "#f0fdf4", "tabTextColor": "#15803d" },
        "error":    { "color": "#b91c1c", "backgroundColor": "#fff1f2", "tabTextColor": "#b91c1c" },
        "redirect": { "color": "#b45309", "backgroundColor": "#fffbeb", "tabTextColor": "#b45309" },
        "info":     { "color": "#0369a1", "backgroundColor": "#f0f9ff", "tabTextColor": "#0369a1" }
      },
      "http": {
        "get":    "#0369a1",
        "post":   "#15803d",
        "put":    "#b45309",
        "delete": "#b91c1c",
        "patch":  "#0f766e",
        "head":   "#475569",
        "options":"#475569"
      }
    },
    "schema": {
      "linesColor":       "#e2e8f0",
      "defaultDetailsWidth": "75%",
      "typeNameColor":    "#0369a1",
      "typeTitleColor":   "#1e3a8a",
      "requireLabelColor":"#b91c1c",
      "labelsTextSize":   "0.85em",
      "nestingSpacing":   "1em"
    },
    "typography": {
      "fontSize":      "15px",
      "lineHeight":    "1.75",
      "fontWeightRegular": "400",
      "fontWeightBold":    "700",
      "fontWeightLight":   "300",
      "fontFamily":    "-apple-system, BlinkMacSystemFont, Segoe UI, Roboto, Arial, sans-serif",
      "smoothing":     "antialiased",
      "optimizeSpeed": true,
      "headings": {
        "fontFamily": "-apple-system, BlinkMacSystemFont, Segoe UI, sans-serif",
        "fontWeight": "700",
        "lineHeight": "1.35"
      },
      "code": {
        "fontSize":   "13.5px",
        "fontFamily": "SFMono-Regular, Menlo, Consolas, Liberation Mono, monospace",
        "lineHeight": "1.65",
        "color":      "#1d4ed8",
        "backgroundColor": "#eff6ff",
        "wrap":       true
      },
      "links": {
        "color":     "#1d4ed8",
        "visited":   "#1d4ed8",
        "hover":     "#1e3a8a"
      }
    },
    "sidebar": {
      "backgroundColor": "#f8fafc",
      "textColor":       "#1e293b",
      "activeTextColor": "#1d4ed8",
      "sectionTitleColor":"#64748b",
      "lineHeight":      "1.6",
      "arrow": {
        "size": "1.5em",
        "color":"#94a3b8"
      },
      "width": "290px",
      "groupItems": { "subItemsColor": "#475569" },
      "level1Items": { "textTransform": "none" }
    },
    "rightPanel": {
      "backgroundColor": "#0f172a",
      "textColor":       "#e2e8f0",
      "width":           "40%"
    },
    "codeBlock": {
      "backgroundColor": "#1e293b"
    },
    "fab": { "backgroundColor": "#1d4ed8", "color": "#fff" },
    "spacing": {
      "unit":              6,
      "sectionHorizontal": 40,
      "sectionVertical":   24
    },
    "breakpoints": { "small": "50rem", "medium": "85rem", "large": "105rem" }
  }'
></redoc>

<script src="https://cdn.jsdelivr.net/npm/redoc@latest/bundles/redoc.standalone.js"></script>
</body>
</html>"""

# Injecte le compte reel (voir _ENDPOINT_COUNT) dans les deux pages -- seul
# point a toucher si un jour le format des badges change, jamais le chiffre.
_SWAGGER_HTML = _SWAGGER_HTML.replace('{ENDPOINT_COUNT}', str(_ENDPOINT_COUNT))
_REDOC_HTML = _REDOC_HTML.replace('{ENDPOINT_COUNT}', str(_ENDPOINT_COUNT))

# ─────────────────────────────────────────────────────────────────────────────
# Routes Flask
# ─────────────────────────────────────────────────────────────────────────────

@swagger_bp.route('/api/docs')
@_require_docs_auth
def swagger_ui():
    return _SWAGGER_HTML, 200, {'Content-Type': 'text/html; charset=utf-8'}

@swagger_bp.route('/api/docs/redoc')
@_require_docs_auth
def redoc_ui():
    return _REDOC_HTML, 200, {'Content-Type': 'text/html; charset=utf-8'}

@swagger_bp.route('/api/docs/openapi.json')
@_require_docs_auth
def openapi_spec():
    spec = dict(OPENAPI_SPEC)
    scheme = 'https' if (request.is_secure or request.headers.get('X-Forwarded-Proto') == 'https') else 'http'
    current_url = f"{scheme}://{request.host}"
    spec['servers'] = [{"url": current_url, "description": "Serveur actuel"}] + [
        s for s in OPENAPI_SPEC['servers'] if s['url'] != current_url
    ]
    return jsonify(spec)


# ─────────────────────────────────────────────────────────────────────────────
# Docs par rôle — /api/docs/<role> et /api/docs/<role>/openapi.json
# (professor/student/surveillant/superviseur uniquement, jamais admin)
# ─────────────────────────────────────────────────────────────────────────────

@swagger_bp.route('/api/docs/<role>')
def role_docs_ui(role):
    if role not in _ROLE_DOCS_CREDS:
        return jsonify({'error': 'Module inconnu'}), 404
    if not _check_role_docs_auth(role):
        return _role_docs_unauthorized(role)
    return _role_swagger_html(role), 200, {'Content-Type': 'text/html; charset=utf-8'}


@swagger_bp.route('/api/docs/<role>/redoc')
def role_docs_redoc(role):
    if role not in _ROLE_DOCS_CREDS:
        return jsonify({'error': 'Module inconnu'}), 404
    if not _check_role_docs_auth(role):
        return _role_docs_unauthorized(role)
    return _role_redoc_html(role), 200, {'Content-Type': 'text/html; charset=utf-8'}


@swagger_bp.route('/api/docs/<role>/openapi.json')
def role_openapi_spec(role):
    if role not in _ROLE_DOCS_CREDS:
        return jsonify({'error': 'Module inconnu'}), 404
    if not _check_role_docs_auth(role):
        return _role_docs_unauthorized(role)

    spec = _filter_spec_for_role(role)
    scheme = 'https' if (request.is_secure or request.headers.get('X-Forwarded-Proto') == 'https') else 'http'
    current_url = f"{scheme}://{request.host}"
    spec['servers'] = [{"url": current_url, "description": "Serveur actuel"}] + [
        s for s in OPENAPI_SPEC['servers'] if s['url'] != current_url
    ]
    return jsonify(spec)
