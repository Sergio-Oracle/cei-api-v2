"""Messages des utilisateurs à l'équipe de la plateforme (suggestions, demandes d'amélioration, problèmes, questions).

Utilisateur (tout compte connecté) :
  POST /api/feedback             {category, subject?, message, page?}   envoie un message (limité : 5 par heure)
  GET  /api/feedback/mine        mes messages et les réponses reçues
Administrateur (boîte de réception) :
  GET    /api/admin/feedback        ?status=&category=&q=&page=&per_page=   liste + compteurs
  PUT    /api/admin/feedback/<id>   {status?, response?}   prise en compte / réponse (l'auteur est notifié)
  DELETE /api/admin/feedback/<id>
"""
from datetime import datetime

from flask import Blueprint, jsonify, request
from sqlalchemy import func, or_

from auth_paseto import get_current_user_id, paseto_required
from extensions import limiter
from models import PlatformFeedback, User, UserRole, get_session

feedback_bp = Blueprint('feedback', __name__)

CATEGORIES = ('suggestion', 'demande', 'probleme', 'autre')
CATEGORY_LABELS = {'suggestion': 'Suggestion', 'demande': 'Demande', 'probleme': 'Problème', 'autre': 'Autre'}
STATUSES = ('new', 'in_progress', 'done', 'declined')
MAX_SUBJECT, MAX_MESSAGE, MIN_MESSAGE, MAX_RESPONSE = 200, 3000, 10, 3000


def _is_admin(user) -> bool:
    return bool(user) and user.role == UserRole.ADMIN


def _clean(value, limit):
    return ' '.join(str(value or '').split())[:limit]


@feedback_bp.route('/api/feedback', methods=['POST'])
@paseto_required
@limiter.limit('5 per hour; 20 per day', key_func=lambda: f'feedback:{get_current_user_id()}')
def feedback_send():
    data = request.get_json(silent=True) or {}
    message = str(data.get('message') or '').strip()
    if len(message) < MIN_MESSAGE:
        return jsonify({'error': f'Écrivez un message d\'au moins {MIN_MESSAGE} caractères.'}), 400
    if len(message) > MAX_MESSAGE:
        return jsonify({'error': f'Message trop long ({MAX_MESSAGE} caractères au maximum).'}), 400
    category = str(data.get('category') or 'suggestion').lower()
    if category not in CATEGORIES:
        category = 'autre'
    session = get_session()
    try:
        user = session.get(User, get_current_user_id())
        if not user:
            return jsonify({'error': 'Compte introuvable'}), 404
        row = PlatformFeedback(
            user_id=user.id, name=user.full_name, email=user.email, role=user.role.value, category=category,
            subject=_clean(data.get('subject'), MAX_SUBJECT) or None, message=message,
            page=_clean(data.get('page'), 300) or None, status='new')
        session.add(row)
        session.commit()
        out = row.to_dict()
        who, label = user.full_name, CATEGORY_LABELS[category]
        title = row.subject or message[:60]
    finally:
        session.close()
    try:                                                    # les administrateurs sont prévenus (cloche) ; un échec ne bloque jamais l'envoi
        from notif_bus import notify_admins
        notify_admins('feedback_new', f'Nouveau message ({label})', f'{who} : {title}')
    except Exception as exc:
        print(f'[feedback] notification administrateurs impossible : {exc}')
    return jsonify({'message': 'Message envoyé. Merci !', 'feedback': out}), 201


@feedback_bp.route('/api/feedback/mine', methods=['GET'])
@paseto_required
def feedback_mine():
    session = get_session()
    try:
        rows = (session.query(PlatformFeedback).filter(PlatformFeedback.user_id == get_current_user_id())
                .order_by(PlatformFeedback.created_at.desc()).limit(100).all())
        return jsonify({'items': [r.to_dict() for r in rows]})
    finally:
        session.close()


def _admin_only(session):
    user = session.get(User, get_current_user_id())
    if not _is_admin(user):
        return None, (jsonify({'error': 'Réservé aux administrateurs'}), 403)
    return user, None


@feedback_bp.route('/api/admin/feedback', methods=['GET'])
@paseto_required
def feedback_admin_list():
    session = get_session()
    try:
        _, err = _admin_only(session)
        if err:
            return err
        q = session.query(PlatformFeedback)
        status = request.args.get('status')
        if status in STATUSES:
            q = q.filter(PlatformFeedback.status == status)
        category = request.args.get('category')
        if category in CATEGORIES:
            q = q.filter(PlatformFeedback.category == category)
        text = (request.args.get('q') or '').strip()[:100]
        if text:
            like = f'%{text}%'
            q = q.filter(or_(PlatformFeedback.name.ilike(like), PlatformFeedback.email.ilike(like),
                             PlatformFeedback.subject.ilike(like), PlatformFeedback.message.ilike(like)))
        try:
            page, per = max(1, int(request.args.get('page') or 1)), min(100, max(1, int(request.args.get('per_page') or 20)))
        except ValueError:
            page, per = 1, 20
        total = q.count()
        rows = q.order_by(PlatformFeedback.created_at.desc()).offset((page - 1) * per).limit(per).all()
        counts = dict(session.query(PlatformFeedback.status, func.count()).group_by(PlatformFeedback.status).all())
        unread = session.query(func.count()).select_from(PlatformFeedback).filter(PlatformFeedback.read_at.is_(None)).scalar()
        return jsonify({'items': [r.to_dict(admin=True) for r in rows], 'total': total, 'page': page, 'per_page': per,
                        'counts': {s: counts.get(s, 0) for s in STATUSES}, 'unread': unread})
    finally:
        session.close()


@feedback_bp.route('/api/admin/feedback/<int:fid>', methods=['PUT'])
@paseto_required
def feedback_admin_update(fid):
    data = request.get_json(silent=True) or {}
    session = get_session()
    try:
        admin, err = _admin_only(session)
        if err:
            return err
        row = session.get(PlatformFeedback, fid)
        if not row:
            return jsonify({'error': 'Message introuvable'}), 404
        if not row.read_at:
            row.read_at = datetime.utcnow()
        notify = None
        if 'status' in data:
            if data['status'] not in STATUSES:
                return jsonify({'error': 'Statut invalide'}), 400
            if data['status'] != row.status:
                row.status = data['status']
                notify = 'status'
        if 'response' in data:
            resp = str(data.get('response') or '').strip()
            if len(resp) > MAX_RESPONSE:
                return jsonify({'error': f'Réponse trop longue ({MAX_RESPONSE} caractères au maximum).'}), 400
            if resp and resp != (row.response or ''):
                row.response, row.responded_by, row.responded_at = resp, admin.id, datetime.utcnow()
                notify = 'response'
            elif not resp and row.response:
                row.response, row.responded_by, row.responded_at = None, None, None
        session.commit()
        out, author, title = row.to_dict(admin=True), row.user_id, row.subject or row.message[:50]
    finally:
        session.close()
    if notify and author:                                  # l'auteur voit la suite donnée à son message
        try:
            from notif_bus import notify_user
            if notify == 'response':
                notify_user(author, 'feedback_reply', 'Réponse à votre message', f'« {title} » : l\'équipe vous a répondu.')
            else:
                notify_user(author, 'feedback_status', 'Votre message a été pris en compte', f'« {title} » : le statut a changé.')
        except Exception as exc:
            print(f'[feedback] notification de l\'auteur impossible : {exc}')
    return jsonify({'feedback': out})


@feedback_bp.route('/api/admin/feedback/<int:fid>', methods=['DELETE'])
@paseto_required
def feedback_admin_delete(fid):
    session = get_session()
    try:
        _, err = _admin_only(session)
        if err:
            return err
        row = session.get(PlatformFeedback, fid)
        if not row:
            return jsonify({'error': 'Message introuvable'}), 404
        session.delete(row)
        session.commit()
        return jsonify({'message': 'Message supprimé'})
    finally:
        session.close()
