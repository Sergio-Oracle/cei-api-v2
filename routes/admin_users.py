"""
Blueprint Admin — Utilisateurs, Dashboard, Étudiants.

Routes migrées depuis app.py :
  GET  /api/admin/dashboard
  GET  /api/admin/corrected_papers
  GET  /api/users/proctors
  GET  /api/admin/users
  POST /api/admin/users
  PUT  /api/admin/users/<id>
  DELETE /api/admin/users/<id>
  GET  /api/students/list
  POST /api/admin/users/student-no-email   (depuis route ~6638)
"""
from flask import Blueprint, request, jsonify
from sqlalchemy import or_, func
from sqlalchemy.orm import joinedload
from threading import Thread

from extensions import bcrypt, limiter
from auth_paseto import paseto_required, get_current_user_id, get_current_user_role
from models import (
    get_session,
    User, UserRole,
    Subject, StudentPaper, Reclamation, CorrectionHistory,
    Formation, Semester, UE, ECAssignment, StudentUEEnrollment,
    GradeTranscript, ExamAttempt, ExamActivityLog, CameraLog,
    ProctorAssignment, ReclamationStatus, TokenBlocklist,
    OnlineExam, ExamProctor, QuestionBank,
    ProctorGroup, ProctorGroupMember, SubjectMedia, IncidentDismissal,
    Pole,
)
from utils import send_account_created_email

admin_users_bp = Blueprint('admin_users', __name__)


def _require_admin_like(session):
    """Administrateur ou responsable d'examen (hors gestion des utilisateurs)."""
    from helpers import require_admin_like
    return require_admin_like(session)


def _require_admin(session):
    """Vérifie que l'utilisateur courant est admin, ferme la session et lève 403 sinon.
    Factorisé dans helpers.require_admin (aussi utilisé par routes/api_clients.py)."""
    from helpers import require_admin
    return require_admin(session)


def _link_student_to_formation(session, student, formation_id):
    """Rattache un étudiant à une Formation (hiérarchie Pôle → Niveau →
    Formation → Semestre → UE) : renseigne formation_id, synchronise le texte
    niveau depuis formation.niveau.code (même principe que Formation.level
    synchronisé depuis niveau.name), et inscrit l'étudiant à toutes les UE de
    la formation (sans jamais retirer une inscription existante).

    Version batchée : un seul scan des UE de la formation + un seul bulk insert
    des inscriptions manquantes, au lieu d'un N+1 par UE.
    """
    formation = session.query(Formation).filter_by(id=formation_id).first()
    if not formation:
        return 0

    student.formation_id = formation_id
    if formation.niveau:
        student.niveau = formation.niveau.code[:5]

    semester_ids = [row[0] for row in session.query(Semester.id)
                    .filter_by(formation_id=formation_id).all()]
    if not semester_ids:
        return 0

    ue_ids = [row[0] for row in session.query(UE.id)
              .filter(UE.semester_id.in_(semester_ids)).all()]
    if not ue_ids:
        return 0

    existing_ue_ids = {
        row[0] for row in session.query(StudentUEEnrollment.ue_id)
        .filter_by(student_id=student.id)
        .filter(StudentUEEnrollment.ue_id.in_(ue_ids))
        .all()
    }

    missing_enrollments = [
        StudentUEEnrollment(student_id=student.id, ue_id=ue_id)
        for ue_id in ue_ids
        if ue_id not in existing_ue_ids
    ]
    if missing_enrollments:
        session.add_all(missing_enrollments)
    return len(missing_enrollments)


# ── Dashboard ─────────────────────────────────────────────────────────────────
@admin_users_bp.route('/api/admin/dashboard', methods=['GET'])
@paseto_required
@limiter.exempt
def admin_dashboard():
    try:
        session = get_session()
        if not _require_admin_like(session):
            session.close()
            return jsonify({'error': 'Accès non autorisé'}), 403

        # Correctif montée en charge (29/08, audit) : 8 COUNT() non mis en
        # cache sur un endpoint exempté de limite de fréquence, consulté à
        # chaque affichage/rafraîchissement du dashboard admin. Colonnes
        # filtrées maintenant indexées (role, status, corrected_at) —
        # complété par un cache court (30s, partagé entre tous les admins)
        # pour éviter de recalculer à chaque appel un tableau de bord qui
        # n'a de toute façon pas besoin d'être seconde-près.
        from cache import cache_get, cache_set
        CACHE_KEY = 'cei:admin_dashboard_counts:v2'
        data = cache_get(CACHE_KEY)
        if data is None:
            data = {
                'total_users':            session.query(User).count(),
                'total_students':         session.query(User).filter_by(role=UserRole.STUDENT).count(),
                'total_professors':       session.query(User).filter_by(role=UserRole.PROFESSOR).count(),
                'total_surveillants':     session.query(User).filter_by(role=UserRole.SURVEILLANT).count(),
                'total_autres':           session.query(User).filter(User.role.notin_([UserRole.STUDENT, UserRole.PROFESSOR, UserRole.SURVEILLANT])).count(),   # administrateurs, responsables d'examen, superviseurs : pour que les cartes totalisent le total
                'total_subjects':         session.query(Subject).count(),
                'total_papers':           session.query(StudentPaper).count(),
                'pending_reclamations':   session.query(Reclamation).filter_by(status=ReclamationStatus.PENDING).count(),
                'total_corrected_papers': session.query(StudentPaper).filter(StudentPaper.corrected_at != None).count(),
            }
            cache_set(CACHE_KEY, data, ttl=30)
        from proctoring_routes import get_active_proctor_ids
        # Toujours calculé en direct (pas de cache) : la présence d'un
        # surveillant change en quelques secondes, contrairement aux
        # compteurs ci-dessus.
        data['active_surveillants'] = len(get_active_proctor_ids())
        session.close()
        return jsonify(data)
    except Exception as e:
        try: session.rollback(); session.close()
        except Exception: pass
        print(f"ERROR admin_dashboard: {e}")
        return jsonify({'error': str(e)}), 500


# ── Copies corrigées ──────────────────────────────────────────────────────────
@admin_users_bp.route('/api/admin/corrected_papers', methods=['GET'])
@paseto_required
def admin_corrected_papers():
    try:
        from sqlalchemy.orm import joinedload
        session = get_session()
        if not _require_admin_like(session):
            session.close()
            return jsonify({'error': 'Accès non autorisé'}), 403

        papers = (
            session.query(StudentPaper)
            .options(joinedload(StudentPaper.student), joinedload(StudentPaper.subject))
            .filter(StudentPaper.corrected_at != None)
            .order_by(StudentPaper.corrected_at.desc())
            .limit(50)
            .all()
        )
        result = [{
            'id':             p.id,
            'student_name':   p.student.full_name if p.student else 'Inconnu',
            'student_email':  p.student.email     if p.student else 'N/A',
            'subject_title':  p.subject.title     if p.subject else 'N/A',
            'score':          p.score,
            'corrected_at':   p.corrected_at.isoformat() if p.corrected_at else None,
            'filename':       p.filename,
        } for p in papers]
        session.close()
        return jsonify({'papers': result})
    except Exception as e:
        try: session.rollback(); session.close()
        except Exception: pass
        print(f"ERROR admin_corrected_papers: {e}")
        return jsonify({'error': str(e)}), 500


# ── Surveillants disponibles ──────────────────────────────────────────────────
@admin_users_bp.route('/api/users/proctors', methods=['GET'])
@paseto_required
def get_proctor_users():
    try:
        role = get_current_user_role()
        if role not in ['professor', 'admin', 'responsable_examen']:
            return jsonify({'error': 'Accès non autorisé'}), 403
        role_param = request.args.get('role', 'surveillant')
        target_role = UserRole.SUPERVISEUR if role_param == 'superviseur' else UserRole.SURVEILLANT
        session = get_session()
        users = (
            session.query(User)
            .filter(User.role == target_role, User.is_active == True)
            .order_by(User.full_name)
            .all()
        )
        result = [u.to_dict() for u in users]
        session.close()
        return jsonify(result)
    except Exception as e:
        try: session.rollback(); session.close()
        except Exception: pass
        print(f"ERROR get_proctor_users: {e}")
        return jsonify({'error': str(e)}), 500


# ── Liste tous les utilisateurs (paginée, triée A-Z) ──────────────────────────
@admin_users_bp.route('/api/admin/users', methods=['GET'])
@paseto_required
@limiter.exempt
def get_all_users():
    try:
        session = get_session()
        # Lecture ouverte au responsable d'examen (listes d'utilisateurs, étudiants compris) ;
        # créer, modifier ou supprimer un compte lui est ouvert aussi, SAUF les comptes administrateurs.
        if not _require_admin_like(session):
            session.close()
            return jsonify({'error': 'Accès non autorisé'}), 403

        search      = request.args.get('search', '').strip()
        niveau      = request.args.get('niveau', '').strip()
        role_filter = request.args.get('role', '').strip()
        pole_id_raw = request.args.get('pole_id', '').strip()
        no_email    = request.args.get('no_email', '').strip() in ('1', 'true', 'True')
        page        = max(1, request.args.get('page', 1, type=int))
        limit       = min(200, max(1, request.args.get('limit', 50, type=int)))

        # Chargement anticipé (JOIN) de formation -> niveau/pole — sans ça,
        # User.to_dict() (appelé une fois par utilisateur ci-dessous) déclenche
        # 3 requêtes lazy-load individuelles par étudiant (formation, niveau,
        # pole) : ~6500 étudiants × 3 = jusqu'à ~19500 requêtes séquentielles
        # supplémentaires, ce qui rendait cette page quasi infinie après
        # l'import en masse du 04/09 (avant, ~106 étudiants, jamais remarqué).
        # Pagination + tri alphabétique ajoutés le 18/09 pour la même raison :
        # rendre 6500 lignes d'un coup restait lent côté rendu, même sans le
        # N+1 ci-dessus — on ne charge plus qu'une page à la fois (façon Moodle).
        query = session.query(User).options(
            joinedload(User.formation).joinedload(Formation.niveau),
            joinedload(User.formation).joinedload(Formation.pole),
        )
        if pole_id_raw == 'none':
            query = query.filter(User.formation_id.is_(None))
        elif pole_id_raw:
            try:
                query = query.join(User.formation).filter(Formation.pole_id == int(pole_id_raw))
            except ValueError:
                pass
        if search:
            query = query.filter(or_(
                User.full_name.ilike(f'%{search}%'),
                User.email.ilike(f'%{search}%'),
            ))
        if no_email:
            query = query.filter(User.email.ilike('%@no-email.cei.local%'))
        if niveau:
            query = query.filter(User.niveau == niveau)
        if role_filter:
            try:
                query = query.filter(User.role == UserRole[role_filter.upper()])
            except KeyError:
                pass

        total = query.count()
        users = (
            query.order_by(func.lower(User.full_name))
            .offset((page - 1) * limit)
            .limit(limit)
            .all()
        )
        result = [u.to_dict() for u in users]
        session.close()
        return jsonify({
            'users': result,
            'total': total,
            'page': page,
            'limit': limit,
            'total_pages': max(1, (total + limit - 1) // limit),
        })
    except Exception as e:
        try: session.rollback(); session.close()
        except Exception: pass
        print(f"ERROR get_all_users: {e}")
        return jsonify({'error': str(e)}), 500


# ── Compteurs globaux par rôle + répartition étudiants par pôle ───────────────
# Indépendant de la pagination ci-dessus : sert uniquement le bandeau de stats
# (2 Administrateurs / 23 Professeurs / ... / 6489 Étudiants) et la liste des
# colonnes Pôle à afficher côte à côte, sans jamais charger les lignes elles-mêmes.
@admin_users_bp.route('/api/admin/users/role-counts', methods=['GET'])
@paseto_required
@limiter.exempt
def get_user_role_counts():
    try:
        session = get_session()
        if not _require_admin_like(session):
            session.close()
            return jsonify({'error': 'Accès non autorisé'}), 403

        from cache import cache_get, cache_set
        CACHE_KEY = 'cei:admin_user_role_counts'
        data = cache_get(CACHE_KEY)
        if data is None:
            role_rows = session.query(User.role, func.count(User.id)).group_by(User.role).all()
            roles = {r.value: c for r, c in role_rows}

            pole_rows = (
                session.query(Pole.id, Pole.code, Pole.name, func.count(User.id))
                .join(Formation, Formation.pole_id == Pole.id)
                .join(User, User.formation_id == Formation.id)
                .filter(User.role == UserRole.STUDENT)
                .group_by(Pole.id, Pole.code, Pole.name)
                .order_by(Pole.code)
                .all()
            )
            student_poles = [
                {'pole_id': pid, 'pole_code': code, 'pole_name': name, 'count': c}
                for pid, code, name, c in pole_rows
            ]
            no_pole_count = (
                session.query(User)
                .filter(User.role == UserRole.STUDENT, User.formation_id.is_(None))
                .count()
            )
            if no_pole_count > 0:
                student_poles.append({
                    'pole_id': None, 'pole_code': 'SANS_POLE',
                    'pole_name': 'Sans pôle assigné', 'count': no_pole_count,
                })

            data = {'roles': roles, 'student_poles': student_poles}
            cache_set(CACHE_KEY, data, ttl=30)
        session.close()
        return jsonify(data)
    except Exception as e:
        try: session.rollback(); session.close()
        except Exception: pass
        print(f"ERROR get_user_role_counts: {e}")
        return jsonify({'error': str(e)}), 500


# ── Créer un utilisateur ──────────────────────────────────────────────────────
@admin_users_bp.route('/api/admin/users', methods=['POST'])
@paseto_required
def create_user():
    session = get_session()
    try:
        actor = _require_admin(session)
        if not actor:
            session.close()
            return jsonify({'error': 'Accès non autorisé'}), 403

        data     = request.get_json(silent=True) or {}
        existing = session.query(User).filter_by(email=data.get('email', '')).first()
        if existing:
            labels = {'professor': 'un enseignant', 'student': 'un étudiant',
                      'admin': 'un administrateur', 'surveillant': 'un surveillant',
                      'superviseur': 'un superviseur', 'responsable_examen': "un responsable d'examen"}
            label = labels.get(existing.role.value, 'un utilisateur')
            return jsonify({'error': f"Cet email est déjà utilisé par {label} ({existing.full_name})."}), 400

        role_str = data.get('role', 'student').upper()
        if role_str not in ['STUDENT', 'PROFESSOR', 'ADMIN', 'SURVEILLANT', 'SUPERVISEUR', 'RESPONSABLE_EXAMEN']:
            return jsonify({'error': 'Rôle invalide'}), 400
        from helpers import peut_attribuer_role, touches_admin, MSG_ADMIN_PROTEGE
        if not peut_attribuer_role(actor, UserRole[role_str]):
            return jsonify({'error': MSG_ADMIN_PROTEGE}), 403

        # Niveau texte libre — fallback seulement si aucune Formation n'est
        # choisie (formation_id ci-dessous prime et dérive le vrai niveau via
        # la hiérarchie Pôle → Niveau → Formation).
        niveau_val = (data.get('niveau') or '').strip().upper() or None
        if niveau_val and niveau_val not in ['L1', 'L2', 'L3', 'M1', 'M2']:
            niveau_val = None
        if role_str != 'STUDENT':
            niveau_val = None  # le niveau n'a de sens que pour un étudiant

        new_user = User(
            email=data['email'],
            password_hash=bcrypt.generate_password_hash(data['password']).decode('utf-8'),
            full_name=data['full_name'],
            role=UserRole[role_str],
            niveau=niveau_val,
        )
        session.add(new_user)
        session.flush()  # attribue new_user.id, nécessaire pour lier une formation

        formation_id = data.get('formation_id')
        if formation_id and role_str == 'STUDENT':
            _link_student_to_formation(session, new_user, formation_id)

        session.commit()
        user_dict = new_user.to_dict()

        try:
            # Envoi en tâche de fond — l'email de bienvenue (SMTP jusqu'à 2×15s de
            # timeout) ne doit jamais faire attendre l'admin qui crée le compte.
            Thread(target=send_account_created_email, args=(
                data['email'], data['full_name'], data.get('role', 'student'), data['password']
            ), daemon=True).start()
        except Exception as e:
            print(f"WARNING email: {e}")

        return jsonify({'success': True, 'message': 'Utilisateur créé avec succès', 'user': user_dict}), 201
    except Exception as e:
        print(f"ERROR create_user: {e}")
        import traceback; traceback.print_exc()
        session.rollback()
        return jsonify({'error': str(e)}), 500
    finally:
        session.close()


# ── Modifier un utilisateur ───────────────────────────────────────────────────
@admin_users_bp.route('/api/admin/users/<int:target_id>', methods=['PUT'])
@paseto_required
def update_user(target_id):
    session = get_session()
    try:
        actor = _require_admin(session)
        if not actor:
            session.close()
            return jsonify({'error': 'Accès non autorisé'}), 403

        user = session.query(User).filter_by(id=target_id).first()
        if not user:
            return jsonify({'error': 'Utilisateur non trouvé'}), 404
        from helpers import peut_attribuer_role, touches_admin, MSG_ADMIN_PROTEGE
        if touches_admin(actor, user):
            return jsonify({'error': MSG_ADMIN_PROTEGE}), 403

        data = request.get_json(silent=True) or {}
        if 'role' in data and str(data['role']).upper() in UserRole.__members__ and not peut_attribuer_role(actor, UserRole[str(data['role']).upper()]):
            return jsonify({'error': MSG_ADMIN_PROTEGE}), 403
        if 'full_name' in data:
            user.full_name = data['full_name']
        if 'email' in data and data['email'] != user.email:
            if session.query(User).filter_by(email=data['email']).first():
                return jsonify({'error': 'Cet email est déjà utilisé'}), 400
            user.email = data['email']
        if data.get('password'):
            user.password_hash = bcrypt.generate_password_hash(data['password']).decode('utf-8')
        if 'role' in data:
            rs = data['role'].upper()
            if rs in ['STUDENT', 'PROFESSOR', 'ADMIN', 'SURVEILLANT', 'SUPERVISEUR', 'RESPONSABLE_EXAMEN']:
                user.role = UserRole[rs]
        if 'is_active' in data:
            user.is_active = bool(data['is_active'])
        if 'niveau' in data:
            nv = (data['niveau'] or '').strip().upper() or None
            nv = nv if nv in ['L1', 'L2', 'L3', 'M1', 'M2'] else None
            user.niveau = nv if user.role == UserRole.STUDENT else None
        elif user.role != UserRole.STUDENT and user.niveau is not None:
            user.niveau = None  # rôle changé vers non-étudiant : nettoyer un niveau résiduel

        if 'formation_id' in data and user.role == UserRole.STUDENT:
            formation_id = data['formation_id'] or None
            if formation_id:
                _link_student_to_formation(session, user, formation_id)
            else:
                user.formation_id = None

        session.commit()
        user_dict = user.to_dict()
        return jsonify({'success': True, 'message': 'Utilisateur modifié avec succès', 'user': user_dict})
    except Exception as e:
        print(f"ERROR update_user: {e}")
        import traceback; traceback.print_exc()
        session.rollback()
        return jsonify({'error': str(e)}), 500
    finally:
        session.close()


# ── Supprimer un utilisateur ──────────────────────────────────────────────────
@admin_users_bp.route('/api/admin/users/<int:target_id>', methods=['DELETE'])
@paseto_required
def delete_user(target_id):
    try:
        me      = get_current_user_id()
        session = get_session()
        actor = _require_admin(session)
        if not actor:
            session.close()
            return jsonify({'error': 'Accès non autorisé'}), 403
        if me == target_id:
            session.close()
            return jsonify({'error': 'Impossible de supprimer votre propre compte'}), 400

        user = session.query(User).filter_by(id=target_id).first()
        if not user:
            session.close()
            return jsonify({'error': 'Utilisateur non trouvé'}), 404
        from helpers import touches_admin, MSG_ADMIN_PROTEGE
        if touches_admin(actor, user):
            session.close()
            return jsonify({'error': MSG_ADMIN_PROTEGE}), 403

        # ── Dépendances bloquantes ───────────────────────────────────────────
        # Ces relations ne peuvent être ni supprimées (perte d'audit/de contenu),
        # ni mises à NULL (colonne NOT NULL) sans casser l'intégrité des données.
        # On bloque la suppression avec un message clair plutôt que de laisser
        # PostgreSQL renvoyer une ForeignKeyViolation brute (500 opaque).
        blocking = []
        n = session.query(OnlineExam).filter_by(created_by_id=target_id).count()
        if n:
            blocking.append(f"{n} examen(s) créé(s)")
        n = session.query(QuestionBank).filter_by(created_by_id=target_id).count()
        if n:
            blocking.append(f"{n} question(s) de banque créée(s)")
        # Être affecté comme surveillant (proctor_id) n'est PAS bloquant — un
        # admin doit pouvoir supprimer un compte surveillant même s'il est
        # encore affecté à un examen ; l'affectation est simplement retirée
        # ci-dessous (cf. section cleanup). Seul le fait d'avoir SOI-MÊME
        # affecté des surveillants (assigned_by_id, colonne NOT NULL, donc
        # non annulable) reste bloquant.
        n = session.query(ExamProctor).filter(ExamProctor.assigned_by_id == target_id).count()
        if n:
            blocking.append(f"{n} affectation(s) de surveillance effectuée(s) (en tant qu'assignateur)")
        n = session.query(CorrectionHistory).filter_by(corrector_id=target_id).count()
        if n:
            blocking.append(f"{n} correction(s) effectuée(s) (historique)")
        n = session.query(ProctorGroup).filter_by(created_by_id=target_id).count()
        if n:
            blocking.append(f"{n} groupe(s) de surveillants créé(s)")
        if blocking:
            session.close()
            return jsonify({'error': 'Suppression impossible : ' + ', '.join(blocking) +
                             ". Réaffectez ou archivez ces éléments avant de supprimer ce compte."}), 409

        # ── Bookkeeping sans valeur d'audit — supprimable/annulable sans risque ─
        session.query(TokenBlocklist).filter_by(user_id=target_id).delete(synchronize_session=False)
        session.query(ExamAttempt).filter_by(corrected_by_id=target_id).update(
            {'corrected_by_id': None}, synchronize_session=False)
        session.query(GradeTranscript).filter_by(generated_by_id=target_id).update(
            {'generated_by_id': None}, synchronize_session=False)
        session.query(ProctorAssignment).filter(or_(
            ProctorAssignment.proctor_id == target_id, ProctorAssignment.student_id == target_id
        )).delete(synchronize_session=False)
        session.query(ExamProctor).filter_by(proctor_id=target_id).delete(synchronize_session=False)
        session.query(ProctorGroupMember).filter_by(proctor_id=target_id).delete(synchronize_session=False)
        session.query(SubjectMedia).filter_by(uploaded_by_id=target_id).delete(synchronize_session=False)
        session.query(IncidentDismissal).filter_by(user_id=target_id).delete(synchronize_session=False)

        # Copies de l'étudiant → dépendances en cascade
        paper_ids = [p.id for p in session.query(StudentPaper).filter_by(student_id=target_id).all()]
        if paper_ids:
            session.query(Reclamation).filter(or_(
                Reclamation.paper_id.in_(paper_ids),
                Reclamation.student_id == target_id,
            )).delete(synchronize_session=False)
            session.query(CorrectionHistory).filter(
                CorrectionHistory.paper_id.in_(paper_ids)
            ).delete(synchronize_session=False)
        else:
            session.query(Reclamation).filter_by(student_id=target_id).delete()

        for r in session.query(Reclamation).filter_by(responded_by_id=target_id).all():
            r.responded_by_id = None

        session.query(StudentPaper).filter_by(student_id=target_id).delete()
        for p in session.query(StudentPaper).filter_by(corrected_by_id=target_id).all():
            p.corrected_by_id = None

        session.query(Subject).filter_by(creator_id=target_id).delete()
        session.query(ECAssignment).filter_by(professor_id=target_id).delete()
        session.query(StudentUEEnrollment).filter_by(student_id=target_id).delete()
        session.query(GradeTranscript).filter_by(student_id=target_id).delete(synchronize_session=False)

        attempt_ids = [a.id for a in session.query(ExamAttempt).filter_by(student_id=target_id).all()]
        if attempt_ids:
            session.query(ProctorAssignment).filter(
                ProctorAssignment.attempt_id.in_(attempt_ids)
            ).delete(synchronize_session=False)
            session.query(CameraLog).filter(
                CameraLog.attempt_id.in_(attempt_ids)
            ).delete(synchronize_session=False)
            session.query(ExamActivityLog).filter(
                ExamActivityLog.attempt_id.in_(attempt_ids)
            ).delete(synchronize_session=False)
            session.query(Reclamation).filter(
                Reclamation.attempt_id.in_(attempt_ids)
            ).delete(synchronize_session=False)
        session.query(ExamAttempt).filter_by(student_id=target_id).delete(synchronize_session=False)

        session.delete(user); session.commit(); session.close()
        return jsonify({'success': True, 'message': 'Utilisateur supprimé avec succès'})
    except Exception as e:
        print(f"ERROR delete_user: {e}")
        import traceback; traceback.print_exc()
        try:
            session.rollback(); session.close()
        except Exception:
            pass
        return jsonify({'error': str(e)}), 500


# ── Liste des étudiants (professeur/admin) ────────────────────────────────────
def _apply_student_list_filters(query, search, formation_id_raw, pole_id_raw):
    if formation_id_raw == 'none':
        query = query.filter(User.formation_id.is_(None))
    elif formation_id_raw:
        try:
            query = query.filter(User.formation_id == int(formation_id_raw))
        except ValueError:
            pass
    if pole_id_raw == 'none':
        # "Sans pôle" ≠ "sans formation" : couvre aussi une formation existante
        # dont le pôle n'est pas renseigné (voir /api/admin/enrollments/stats).
        query = query.outerjoin(Formation, User.formation_id == Formation.id).filter(
            or_(User.formation_id.is_(None), Formation.pole_id.is_(None))
        )
    elif pole_id_raw:
        try:
            query = query.join(User.formation).filter(Formation.pole_id == int(pole_id_raw))
        except ValueError:
            pass
    if search:
        query = query.filter(or_(
            User.full_name.ilike(f'%{search}%'),
            User.email.ilike(f'%{search}%'),
        ))
    return query


@admin_users_bp.route('/api/students/list', methods=['GET'])
@paseto_required
def get_students_list():
    try:
        role = get_current_user_role()
        if role not in ['professor', 'admin', 'responsable_examen']:
            return jsonify({'error': 'Accès non autorisé'}), 403
        session = get_session()
        # Même correctif que GET /api/admin/users (04/09) : une requête
        # Formation + une requête Pole PAR étudiant ici (pas même du lazy-load,
        # une requête manuelle explicite dans la boucle) — devenu ~13000
        # requêtes séquentielles avec 6500 étudiants. Un seul JOIN désormais.
        #
        # Pagination ajoutée le 18/09 (même correctif que /api/admin/users) —
        # mais OPT-IN via la présence du paramètre `page`, pour ne pas casser
        # les appelants existants (page Professeur > Étudiants) qui attendent
        # encore un tableau brut avec tout le monde dedans.
        page_raw = request.args.get('page')
        search      = request.args.get('search', '').strip()
        formation_id_raw = request.args.get('formation_id', '').strip()
        pole_id_raw = request.args.get('pole_id', '').strip()

        base_query = session.query(User).filter_by(role=UserRole.STUDENT).options(
            joinedload(User.formation).joinedload(Formation.pole),
        )
        base_query = _apply_student_list_filters(base_query, search, formation_id_raw, pole_id_raw)

        def serialize(s):
            f = s.formation
            return {
                'id':             s.id,
                'full_name':      s.full_name,
                'email':          s.email,
                'formation_id':   getattr(s, 'formation_id', None),
                'formation_name': f.name if f else None,
                'formation_code': f.code if f else None,
                'pole_id':        f.pole_id if f else None,
                'pole_code':      f.pole.code if f and f.pole else None,
                'pole_name':      f.pole.name if f and f.pole else None,
            }

        if page_raw is None:
            # Ancien comportement (aucune pagination demandée) — tout le monde,
            # trié par nom, conservé tel quel pour les appelants historiques.
            students = base_query.order_by(User.full_name).all()
            result = [serialize(s) for s in students]
            session.close()
            return jsonify(result)

        page  = max(1, request.args.get('page', 1, type=int))
        limit = min(200, max(1, request.args.get('limit', 50, type=int)))
        total = base_query.count()
        students = (
            base_query.order_by(func.lower(User.full_name))
            .offset((page - 1) * limit)
            .limit(limit)
            .all()
        )
        result = [serialize(s) for s in students]
        session.close()
        return jsonify({
            'students': result,
            'total': total,
            'page': page,
            'limit': limit,
            'total_pages': max(1, (total + limit - 1) // limit),
        })
    except Exception as e:
        try: session.rollback(); session.close()
        except Exception: pass
        print(f"ERROR get_students_list: {e}")
        return jsonify({'error': str(e)}), 500


# ── IDs des étudiants correspondant à un filtre (pour "Tout sélectionner" /
# "Tout cocher" à travers TOUTES les pages, pas seulement celles déjà
# chargées) — volontairement séparé de /api/students/list : une seule colonne,
# pas de JOIN formation/pôle, reste rapide même sur 6500+ lignes. ─────────────
@admin_users_bp.route('/api/students/ids', methods=['GET'])
@paseto_required
def get_students_ids():
    try:
        role = get_current_user_role()
        if role not in ['professor', 'admin', 'responsable_examen']:
            return jsonify({'error': 'Accès non autorisé'}), 403
        session = get_session()
        search      = request.args.get('search', '').strip()
        formation_id_raw = request.args.get('formation_id', '').strip()
        pole_id_raw = request.args.get('pole_id', '').strip()

        query = session.query(User.id).filter_by(role=UserRole.STUDENT)
        query = _apply_student_list_filters(query, search, formation_id_raw, pole_id_raw)
        ids = [row[0] for row in query.all()]
        session.close()
        return jsonify({'ids': ids})
    except Exception as e:
        try: session.rollback(); session.close()
        except Exception: pass
        print(f"ERROR get_students_ids: {e}")
        return jsonify({'error': str(e)}), 500


# ── Stats page "Inscriptions UE" (indépendant de la pagination ci-dessus) ────
@admin_users_bp.route('/api/admin/enrollments/stats', methods=['GET'])
@paseto_required
@limiter.exempt
def get_enrollment_stats():
    try:
        session = get_session()
        if not _require_admin_like(session):
            session.close()
            return jsonify({'error': 'Accès non autorisé'}), 403

        from cache import cache_get, cache_set
        CACHE_KEY = 'cei:admin_enrollment_stats'
        data = cache_get(CACHE_KEY)
        if data is None:
            total_students = session.query(User).filter_by(role=UserRole.STUDENT).count()
            total_ues = session.query(UE).count()
            # Filtré par role=STUDENT — sans ça, un compte dont le rôle a changé
            # depuis (ou tout autre student_id résiduel) gonflerait ce chiffre
            # au-delà du total d'étudiants, comme observé en test (6499 > 6489).
            enrolled_count = (
                session.query(func.count(func.distinct(StudentUEEnrollment.student_id)))
                .join(User, User.id == StudentUEEnrollment.student_id)
                .filter(User.role == UserRole.STUDENT)
                .scalar() or 0
            )

            formation_rows = (
                session.query(Formation.id, Formation.code, Formation.name, func.count(User.id))
                .join(User, User.formation_id == Formation.id)
                .filter(User.role == UserRole.STUDENT)
                .group_by(Formation.id, Formation.code, Formation.name)
                .order_by(Formation.code)
                .all()
            )
            formation_groups = [
                {'formation_id': fid, 'formation_code': code, 'formation_name': name, 'count': c}
                for fid, code, name, c in formation_rows
            ]
            no_formation_count = (
                session.query(User).filter(User.role == UserRole.STUDENT, User.formation_id.is_(None)).count()
            )
            if no_formation_count > 0:
                formation_groups.append({
                    'formation_id': None, 'formation_code': 'SANS_FORMATION',
                    'formation_name': 'Sans formation principale', 'count': no_formation_count,
                })

            pole_rows = (
                session.query(Pole.id, Pole.code, Pole.name, func.count(User.id))
                .join(Formation, Formation.pole_id == Pole.id)
                .join(User, User.formation_id == Formation.id)
                .filter(User.role == UserRole.STUDENT)
                .group_by(Pole.id, Pole.code, Pole.name)
                .order_by(Pole.code)
                .all()
            )
            pole_groups = [
                {'pole_id': pid, 'pole_code': code, 'pole_name': name, 'count': c}
                for pid, code, name, c in pole_rows
            ]
            # "Sans pôle" ≠ "sans formation" : un étudiant peut avoir une
            # formation dont le pôle n'est pas renseigné. Compté séparément.
            no_pole_count = (
                session.query(User)
                .outerjoin(Formation, User.formation_id == Formation.id)
                .filter(User.role == UserRole.STUDENT)
                .filter(or_(User.formation_id.is_(None), Formation.pole_id.is_(None)))
                .count()
            )
            if no_pole_count > 0:
                pole_groups.append({
                    'pole_id': None, 'pole_code': 'SANS_POLE',
                    'pole_name': 'Sans pôle', 'count': no_pole_count,
                })

            data = {
                'total_students': total_students,
                'total_ues': total_ues,
                'enrolled_count': enrolled_count,
                'formation_groups': formation_groups,
                'pole_groups': pole_groups,
            }
            cache_set(CACHE_KEY, data, ttl=30)
        session.close()
        return jsonify(data)
    except Exception as e:
        try: session.rollback(); session.close()
        except Exception: pass
        print(f"ERROR get_enrollment_stats: {e}")
        return jsonify({'error': str(e)}), 500


# ── Créer un étudiant sans email institutionnel ───────────────────────────────
@admin_users_bp.route('/api/admin/users/student-no-email', methods=['POST'])
@paseto_required
def create_student_no_email():
    """Crée un compte étudiant sans email institutionnel (email temporaire généré)."""
    try:
        session = get_session()
        if not _require_admin(session):
            session.close()
            return jsonify({'error': 'Accès non autorisé'}), 403

        data      = request.json or {}
        full_name = (data.get('full_name') or '').strip()
        if not full_name:
            session.close()
            return jsonify({'error': 'Nom complet requis'}), 400

        import unicodedata, re, secrets as _sec
        normalized = unicodedata.normalize('NFKD', full_name).encode('ASCII', 'ignore').decode()
        normalized = re.sub(r'[^\w\s]', '', normalized).lower().strip()
        slug       = re.sub(r'\s+', '.', normalized)
        email      = f"{slug}.{_sec.token_hex(3)}@no-email.cei.local"
        password   = _sec.token_urlsafe(8)

        if session.query(User).filter_by(email=email).first():
            email = f"{slug}.{_sec.token_hex(5)}@no-email.cei.local"

        niveau_val = (data.get('niveau') or '').strip().upper() or None
        if niveau_val and niveau_val not in ['L1', 'L2', 'L3', 'M1', 'M2']:
            niveau_val = None

        new_user = User(
            email=email,
            password_hash=bcrypt.generate_password_hash(password).decode('utf-8'),
            full_name=full_name,
            role=UserRole.STUDENT,
            niveau=niveau_val,
            has_email=False,
        )
        session.add(new_user)
        session.flush()

        formation_id = data.get('formation_id')
        if formation_id:
            _link_student_to_formation(session, new_user, formation_id)

        session.commit()
        user_dict = new_user.to_dict(); session.close()
        return jsonify({
            'success': True,
            'message': 'Étudiant créé (sans email institutionnel)',
            'user':    user_dict,
            'temp_password': password,
        }), 201
    except Exception as e:
        try: session.rollback(); session.close()
        except Exception: pass
        print(f"ERROR create_student_no_email: {e}")
        return jsonify({'error': str(e)}), 500
