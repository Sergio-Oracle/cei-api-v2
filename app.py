"""
Application Flask — CEI API v2.
Point d'entrée : création de l'app, blueprints, middlewares sécurité/cache/logging.
"""
import json
import logging
import os
import re
import time
import uuid

from flask import Flask, g, jsonify, request, send_file
from flask_cors import CORS
from flask_compress import Compress
from werkzeug.middleware.proxy_fix import ProxyFix
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(override=True)

# ── FAIL FAST — variables critiques obligatoires ──────────────────────────────
_REQUIRED_ENVS = ['SECRET_KEY', 'DATABASE_URL', 'PASETO_PRIVATE_KEY', 'PASETO_PUBLIC_KEY']
_missing = [v for v in _REQUIRED_ENVS if not os.getenv(v)]
if _missing:
    raise RuntimeError(
        f"Variables d'environnement manquantes — l'application ne peut pas démarrer : {', '.join(_missing)}"
    )

# ── Logging structuré ─────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s %(levelname)s [%(name)s] %(message)s',
    datefmt='%Y-%m-%dT%H:%M:%S',
)
logger = logging.getLogger('cei.api')

# ── Application Flask ─────────────────────────────────────────────────────────
app = Flask(__name__)

# Toutes les dates de la base sont en UTC « naïf » (sans fuseau). Sans « Z », le
# navigateur les lit comme l'heure LOCALE de l'appareil : l'heure affichée et
# les minuteurs seraient décalés pour tout utilisateur hors UTC (étudiant à
# l'étranger, appareil réglé sur un autre fuseau). On ajoute donc « Z » à toute
# date-heure sans fuseau dans CHAQUE réponse JSON — un seul endroit, aucune
# route à penser. Une date seule (AAAA-MM-JJ) n'est pas touchée.
import re as _re
from flask.json.provider import DefaultJSONProvider as _DefaultJSONProvider
_NAIVE_DT = _re.compile(r'"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?)"')


class _UtcJSONProvider(_DefaultJSONProvider):
    def dumps(self, obj, **kwargs):
        return _NAIVE_DT.sub(r'"\1Z"', super().dumps(obj, **kwargs))


app.json = _UtcJSONProvider(app)

# Derrière nginx (proxy_pass 127.0.0.1) : sans ceci, request.remote_addr vaut
# TOUJOURS 127.0.0.1 pour toutes les requêtes, quel que soit le vrai client —
# ce qui fait que le rate limiter (get_remote_address, extensions.py) traite
# TOUS les utilisateurs comme une seule et même IP, partageant un seul quota
# de 300/h · 60/min pour toute la plateforme. Avec ProxyFix, chaque client
# est limité individuellement sur sa propre IP réelle (X-Forwarded-For/
# X-Real-IP, un seul niveau de proxy — nginx est le seul devant l'app).
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

# CORS — origines lues depuis ALLOWED_ORIGINS dans .env
_raw_origins = os.getenv('ALLOWED_ORIGINS', 'https://dev-cei.ddns.net,http://localhost:5173,http://localhost:3000')
_FRONTEND_ORIGINS = [o.strip() for o in _raw_origins.split(',') if o.strip()]
CORS(app,
     resources={r"/api/*": {"origins": _FRONTEND_ORIGINS}},
     supports_credentials=True)

# ── Configuration ─────────────────────────────────────────────────────────────
app.config['SECRET_KEY']          = os.getenv('SECRET_KEY', 'dev-secret-key-change-in-production')
app.config['MAX_CONTENT_LENGTH']  = int(os.getenv('MAX_FILE_SIZE', 100 * 1024 * 1024))
app.config['UPLOAD_FOLDER']       = os.getenv('UPLOAD_FOLDER', 'static/uploads')
app.config['COMPRESS_REGISTER']   = True
app.config['COMPRESS_LEVEL']      = 6
app.config['COMPRESS_MIN_SIZE']   = 500
Compress(app)

# ── PASETO ────────────────────────────────────────────────────────────────────
from auth_paseto import init_paseto
init_paseto()

# ── Extensions partagées (bcrypt + rate limiter Redis) ────────────────────────
# BCRYPT_LOG_ROUNDS : defaut Flask-Bcrypt = 12 (~270ms/verification, mesure
# le 17 aout 2026). Sous rafale de connexions (ex. 800-1200 logins en
# quelques secondes en debut d'atelier), chaque verification est un vrai
# calcul CPU qui ne parallelise qu'a hauteur du nombre de coeurs physiques
# (confirme par profilage py-spy : threads bloques dans check_password_hash),
# pas du nombre de threads gunicorn. cost=10 (~69ms, ~4x plus rapide) reste
# dans les recommandations OWASP actuelles (minimum 10) et est complete par
# la limite de connexion par compte (10/min) qui protege deja contre le
# brute-force en ligne independamment de la vitesse du hash.
app.config['BCRYPT_LOG_ROUNDS'] = int(os.getenv('BCRYPT_LOG_ROUNDS', '10'))
from extensions import bcrypt as _bcrypt_ext, limiter as _limiter_ext
_bcrypt_ext.init_app(app)
_limiter_ext.init_app(app)

# ── Service IA ────────────────────────────────────────────────────────────────
from services.ai_service import init_ai_clients
init_ai_clients()

# ── Dossiers requis ───────────────────────────────────────────────────────────
Path(app.config['UPLOAD_FOLDER']).mkdir(exist_ok=True, parents=True)
Path('exports').mkdir(exist_ok=True)

# ── Base de données ───────────────────────────────────────────────────────────
from models import init_db
try:
    init_db()
    logger.info('Base de données initialisée')
except Exception as exc:
    logger.warning('Initialisation DB partielle : %s', exc)

# ── Blueprints ────────────────────────────────────────────────────────────────
from proctoring_routes import proctoring_bp
from swagger_docs      import swagger_bp
app.register_blueprint(proctoring_bp)
app.register_blueprint(swagger_bp)

from routes.notifications  import notifications_bp;   app.register_blueprint(notifications_bp)
from routes.auth           import auth_bp;            app.register_blueprint(auth_bp)
from routes.formations     import formations_bp;      app.register_blueprint(formations_bp)
from routes.admin_users    import admin_users_bp;     app.register_blueprint(admin_users_bp)
from routes.subjects       import subjects_bp;        app.register_blueprint(subjects_bp)
from routes.papers         import papers_bp;          app.register_blueprint(papers_bp)
from routes.statistics     import statistics_bp;      app.register_blueprint(statistics_bp)
from routes.reclamations   import reclamations_bp;    app.register_blueprint(reclamations_bp)
from routes.professor      import professor_bp;       app.register_blueprint(professor_bp)
from routes.question_bank  import question_bank_bp;   app.register_blueprint(question_bank_bp)
from routes.exams          import exams_bp;           app.register_blueprint(exams_bp)
from routes.exam_waves     import exam_waves_bp;      app.register_blueprint(exam_waves_bp)
from routes.exam_makeup     import exam_makeup_bp;     app.register_blueprint(exam_makeup_bp)   # rattrapage : session à part (distincte des vagues)
from routes.subject_check   import subject_check_bp;   app.register_blueprint(subject_check_bp)
from routes.exam_client     import exam_client_bp;     app.register_blueprint(exam_client_bp)   # application « CEI Examen » : poignée de main + téléchargements
from routes.tech_test      import tech_test_bp;       app.register_blueprint(tech_test_bp)     # test technique avant l'examen (caméra, micro, écran, réseau, diffusion réelle)
from routes.audit          import audit_bp;           app.register_blueprint(audit_bp)
from routes.staff_chat     import staff_chat_bp;      app.register_blueprint(staff_chat_bp)   # messagerie du personnel d'un examen
from routes.code_run       import code_run_bp;        app.register_blueprint(code_run_bp)     # questions de code : tests visibles côté étudiant, exécution des tests par l enseignant (dans le navigateur)
from routes.feedback       import feedback_bp;        app.register_blueprint(feedback_bp)     # messages des utilisateurs à l'équipe (suggestions, demandes) + boîte de réception admin
from services import subject_normalizer as _subject_normalizer;  _subject_normalizer.install()   # sujets de PDF : tableaux Vrai/Faux lus, numérotation continue
from services import audit as _audit;  _audit.install(app)   # journal d'activité des comptes à privilèges (discret)
from routes.transcripts    import transcripts_bp;     app.register_blueprint(transcripts_bp)
from routes.superviseur    import superviseur_bp;     app.register_blueprint(superviseur_bp)
from routes.restitution    import restitution_bp;     app.register_blueprint(restitution_bp)
from routes.biometric      import biometric_bp;       app.register_blueprint(biometric_bp)
from routes.api_clients    import api_clients_bp;     app.register_blueprint(api_clients_bp)
from routes.oidc           import oidc_bp;            app.register_blueprint(oidc_bp)
from routes.lti            import lti_bp;             app.register_blueprint(lti_bp)
from routes.moodle         import moodle_bp;          app.register_blueprint(moodle_bp)
from routes.rag_engine     import rag_engine_bp;      app.register_blueprint(rag_engine_bp)
from routes.external.student     import external_student_bp;     app.register_blueprint(external_student_bp)
from routes.external.professor   import external_professor_bp;   app.register_blueprint(external_professor_bp)
from routes.external.surveillant import external_surveillant_bp; app.register_blueprint(external_surveillant_bp)
from routes.external.superviseur import external_superviseur_bp; app.register_blueprint(external_superviseur_bp)

from export_route      import register_export_route
from csv_import_routes import register_csv_routes
register_export_route(app)
register_csv_routes(app)

# ── Middleware : request-ID + timing ─────────────────────────────────────────
@app.before_request
def _before_request():
    g.t0         = time.monotonic()
    g.request_id = request.headers.get('X-Request-ID', uuid.uuid4().hex[:8])

# Filet « copies non corrigées / tentatives restées en cours » : déclenché par
# n'importe quelle requête API (au plus une fois par minute et par processus,
# puis verrou Redis de 5 min dans la fonction) — ne dépend donc plus d'un
# enseignant qui ouvrirait la liste des examens.
_last_sweep = [0.0]

def _run_sweep():
    try:
        from routes.exams import _sweep_uncorrected
        _sweep_uncorrected()
    except Exception as exc:
        print(f"[sweep] échec : {exc}")

@app.before_request
def _maybe_sweep():
    if request.path.startswith('/api/') and time.monotonic() - _last_sweep[0] > 60:
        _last_sweep[0] = time.monotonic()
        import threading as _th
        _th.Thread(target=_run_sweep, daemon=True).start()

# Clôture automatique des examens (soumission des copies à l'heure de fin, fermeture de la salle, répartition
# des surveillants) : une tâche de fond par processus, un seul passage actif à la fois (verrou Redis).
@app.before_request
def _ensure_exam_closer():
    from services import exam_closer
    exam_closer.ensure_loop()

_TECH_ERR = re.compile(r"psycopg|sqlalchemy|\[SQL|Traceback|File \"|NoneType|object has no|KeyError|IndexError|TypeError|ValueError|AttributeError|Errno|relation \"|column \"|violates|Integrity|Operational|Exception|\bline \d+|\.py\b|\(.*\bat 0x", re.I)

@app.after_request
def _after_request(response):
    rid = g.get('request_id', '-')
    response.headers['X-Request-ID'] = rid

    # Une erreur 500 ne montre jamais le texte brut d'une exception (noms de tables, de colonnes, chemins…) : on le garde dans les
    # journaux avec la référence de la requête, et l'utilisateur reçoit un message neutre et cette référence.
    if response.status_code == 500 and response.is_json:
        try:
            body = response.get_json(silent=True)
            if isinstance(body, dict) and isinstance(body.get('error'), str) and _TECH_ERR.search(body['error']):
                logger.error('Erreur 500 [%s] %s %s : %s', rid, request.method, request.path, body['error'][:500])
                response.set_data(json.dumps({'error': 'Erreur interne du serveur', 'request_id': rid}))
        except Exception:
            pass

    # Log toutes les requêtes API sauf les assets statiques
    if not request.path.startswith('/static/') and request.path not in ('/favicon.ico',):
        ms = int((time.monotonic() - g.get('t0', time.monotonic())) * 1000)
        level = logging.WARNING if response.status_code >= 500 else logging.INFO
        logger.log(level, '[%s] %s %s → %d  %dms',
                   rid, request.method, request.path, response.status_code, ms)
    return response

# ── Sécurité : headers HTTP + cache ──────────────────────────────────────────
# C-13 (audit DITSI-SSSI AVR-2026-09-CEI-AUDIT) : X-Content-Type-Options,
# X-Frame-Options, Referrer-Policy et X-XSS-Protection étaient posés ici ET par
# NGINX (voir /etc/nginx/sites-available/cei) — doublons, avec une contradiction
# réelle sur X-Frame-Options (DENY côté NGINX, SAMEORIGIN ici). NGINX applique
# désormais ces en-têtes à tout le vhost, /api/ compris (add_header au niveau
# server{}) : centralisés là-bas, retirés d'ici. X-XSS-Protection abandonné
# partout (obsolète, plus aucun navigateur moderne ne le respecte — C-14/C-20).
# CSP reste ici (Permissions-Policy déménagé vers NGINX aussi, même raison que
# les quatre autres — voir commit suivant) : elle diffère selon la route
# (/api/docs a besoin d'unsafe-inline/eval pour swagger-ui-dist, pas le reste),
# NGINX ne peut pas faire cette distinction par route sans dupliquer la logique.
@app.after_request
def _security_headers(response):
    path = request.path
    # Les pages docs Swagger/ReDoc chargent swagger-ui-dist depuis jsdelivr.net (CDN)
    if path.startswith('/api/docs'):
        csp = (
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline' 'unsafe-eval' https://cdn.jsdelivr.net; "
            "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://fonts.googleapis.com; "
            "font-src 'self' data: https://fonts.gstatic.com; "
            "img-src 'self' data: blob:; "
            "connect-src 'self'; "
            "frame-ancestors 'none'"
        )
    else:
        csp = (
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline' 'unsafe-eval'; "
            "style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; "
            "font-src 'self' data:; "
            "connect-src 'self'; "
            "frame-ancestors 'none'"
        )
    response.headers.setdefault('Content-Security-Policy', csp)
    if path.startswith('/static/'):
        response.headers['Cache-Control'] = 'public, max-age=604800, immutable'
        return response
    if path.startswith('/api/') or response.content_type.startswith('text/html'):
        response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
        response.headers['Pragma']        = 'no-cache'
    return response

# ── Gestionnaire d'erreurs global ─────────────────────────────────────────────
@app.errorhandler(404)
def _not_found(_):
    return jsonify({'error': 'Ressource introuvable'}), 404

@app.errorhandler(405)
def _method_not_allowed(_):
    return jsonify({'error': 'Méthode HTTP non autorisée'}), 405

@app.errorhandler(413)
def _too_large(_):
    max_mb = app.config['MAX_CONTENT_LENGTH'] // (1024 * 1024)
    return jsonify({'error': f'Fichier trop volumineux (max {max_mb} Mo)'}), 413

@app.errorhandler(429)
def _rate_limited(e):
    return jsonify({'error': 'Trop de tentatives. Réessayez dans quelques instants.'}), 429

@app.errorhandler(500)
def _server_error(e):
    logger.error('Erreur interne [%s]: %s', g.get('request_id', '-'), e)
    return jsonify({'error': 'Erreur interne du serveur'}), 500

# ── Health check (sans authentification — pour load balancer / monitoring) ────
@app.route('/api/health')
@_limiter_ext.exempt
def health_check():
    from sqlalchemy import text
    checks = {}
    all_ok = True

    try:
        from models import engine
        with engine.connect() as conn:
            conn.execute(text('SELECT 1'))
        checks['database'] = 'ok'
    except Exception as exc:
        checks['database'] = 'error'
        all_ok = False
        logger.error('Health DB: %s', exc)

    try:
        from cache import _get_client
        client = _get_client()
        if client:
            client.ping()
            checks['redis'] = 'ok'
        else:
            checks['redis'] = 'unavailable'
    except Exception:
        checks['redis'] = 'unavailable'

    http_status = 200 if all_ok else 503
    return jsonify({
        'status': 'ok' if all_ok else 'degraded',
        'checks': checks,
    }), http_status

# ── Favicon ───────────────────────────────────────────────────────────────────
@app.route('/favicon.ico')
def favicon():
    return send_file('static/favicon.svg', mimetype='image/svg+xml')


if __name__ == '__main__':
    debug_mode = os.getenv('FLASK_DEBUG', 'False').lower() in ('true', '1')
    app.run(debug=debug_mode, host='0.0.0.0', port=7000)
