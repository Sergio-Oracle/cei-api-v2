"""Messages des utilisateurs à l'équipe de la plateforme (suggestions, demandes d'amélioration, problèmes, questions).

Utilisateur (tout compte connecté) :
  POST /api/feedback             {category, subject?, message, page?}   envoie un message (limité : 5 par heure) ; en multipart, jusqu'à 3 images « files »
  GET  /api/feedback/attachments/<id>   une capture jointe (son auteur et les administrateurs seulement)
  GET  /api/feedback/mine        ?page=&per_page=   mes messages et les réponses reçues (paginé)
  DELETE /api/feedback/<id>      supprime un de MES messages (avec ses images)
Visiteur sans compte (formulaire de la page d'accueil) :
  POST /api/feedback/public      {name, email, category?, subject?, message, website?, elapsed_ms?}   20 par heure et 60 par jour et par adresse IP
Administrateur (boîte de réception) :
  GET    /api/admin/feedback        ?status=&category=&q=&page=&per_page=   liste + compteurs
  PUT    /api/admin/feedback/<id>   {status?, response?}   prise en compte / réponse (l'auteur est notifié)
  DELETE /api/admin/feedback/<id>
"""
import io
import os
import re
import threading
from datetime import datetime, timedelta

from flask import Blueprint, Response, jsonify, request
from sqlalchemy import func, or_

from auth_paseto import get_current_user_id, paseto_required
from extensions import limiter
from models import PlatformFeedback, PlatformFeedbackAttachment, User, UserRole, get_session

feedback_bp = Blueprint('feedback', __name__)

CATEGORIES = ('suggestion', 'demande', 'probleme', 'autre')
CATEGORY_LABELS = {'suggestion': 'Suggestion', 'demande': 'Demande', 'probleme': 'Problème', 'autre': 'Autre'}
STATUSES = ('new', 'in_progress', 'done', 'declined')
MAX_SUBJECT, MAX_MESSAGE, MIN_MESSAGE, MAX_RESPONSE = 200, 3000, 10, 3000
PUBLIC_LIMIT = os.getenv('FEEDBACK_PUBLIC_LIMIT', '20 per hour; 60 per day')      # par adresse IP (un centre entier peut partager la sienne) — réglable dans .env
PUBLIC_DAILY_CAP = int(os.getenv('FEEDBACK_PUBLIC_DAILY_CAP', '1000'))                       # plafond global par 24 h : un envoi massif réparti sur beaucoup d'adresses ne noie pas la boîte de réception
MIN_FILL_SECONDS = 3                         # un humain ne remplit pas le formulaire en moins de 3 s
MAX_IMAGES = 3                               # captures jointes par message
MAX_IMAGE_BYTES = 8 * 1024 * 1024            # taille de l'image envoyée (avant réduction)
MAX_IMAGE_PIXELS = 40_000_000                # refuse les images « bombes » avant de les décoder
IMAGE_SIDE = 1920                            # plus grand côté conservé
_EMAIL_RE = re.compile(r'^[^@\s]{1,64}@[^@\s]{1,255}\.[^@\s.]{2,}$')


def _is_admin(user) -> bool:
    return bool(user) and user.role == UserRole.ADMIN


def _clean(value, limit):
    return ' '.join(str(value or '').split())[:limit]


def _process_image(storage):
    """Vérifie réellement que le fichier est une image (PNG, JPEG, WebP, GIF), la réduit et la ré-encode : on ne stocke jamais les octets envoyés par l'utilisateur.
    Retourne (octets, type MIME, largeur, hauteur, nom) ou lève ValueError avec un message lisible."""
    from PIL import Image, ImageOps, UnidentifiedImageError
    name = os.path.basename(str(storage.filename or 'capture'))[:120] or 'capture'
    raw = storage.read(MAX_IMAGE_BYTES + 1)
    if not raw:
        raise ValueError(f'« {name} » est vide.')
    if len(raw) > MAX_IMAGE_BYTES:
        raise ValueError(f'« {name} » dépasse {MAX_IMAGE_BYTES // (1024 * 1024)} Mo.')
    try:
        probe = Image.open(io.BytesIO(raw))
        if probe.format not in ('PNG', 'JPEG', 'WEBP', 'GIF'):
            raise ValueError(f'« {name} » n\'est pas une image PNG, JPEG ou WebP.')
        if probe.size[0] * probe.size[1] > MAX_IMAGE_PIXELS:
            raise ValueError(f'« {name} » est trop grande en pixels.')
        img = ImageOps.exif_transpose(Image.open(io.BytesIO(raw)))
        img.load()
    except ValueError:
        raise
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise ValueError(f'« {name} » n\'est pas une image lisible.')
    img.thumbnail((IMAGE_SIDE, IMAGE_SIDE))
    has_alpha = img.mode in ('RGBA', 'LA') or (img.mode == 'P' and 'transparency' in img.info)
    out = io.BytesIO()
    if has_alpha:
        img.convert('RGBA').save(out, 'PNG', optimize=True)
        mime = 'image/png'
    else:
        rgb = img.convert('RGB')
        rgb.save(out, 'PNG', optimize=True)                     # une capture d'écran (texte) reste nette en PNG
        mime = 'image/png'
        if out.tell() > 1_500_000:                              # photo ou écran très chargé : JPEG, bien plus léger
            out = io.BytesIO()
            rgb.save(out, 'JPEG', quality=85, optimize=True)
            mime = 'image/jpeg'
    return out.getvalue(), mime, img.size[0], img.size[1], name


@feedback_bp.route('/api/feedback', methods=['POST'])
@paseto_required
@limiter.limit('5 per hour; 20 per day', key_func=lambda: f'feedback:{get_current_user_id()}')
def feedback_send():
    multipart = (request.mimetype or '') == 'multipart/form-data'
    data = request.form if multipart else (request.get_json(silent=True) or {})
    images = []
    if multipart:
        files = [f for f in request.files.getlist('files') if f and f.filename]
        if len(files) > MAX_IMAGES:
            return jsonify({'error': f'{MAX_IMAGES} images au maximum par message.'}), 400
        try:
            images = [_process_image(f) for f in files]
        except ValueError as exc:
            return jsonify({'error': str(exc)}), 400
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
        for data_b, mime, w, h, fname in images:
            row.attachments.append(PlatformFeedbackAttachment(filename=fname, content_type=mime, size=len(data_b), width=w, height=h, data=data_b))
        session.add(row)
        session.commit()
        out = row.to_dict()
        who, label = user.full_name, CATEGORY_LABELS[category]
        title = row.subject or message[:60]
    finally:
        session.close()
    try:                                                    # les administrateurs sont prévenus (cloche) ; un échec ne bloque jamais l'envoi
        from notif_bus import notify_admins
        notify_admins('feedback_new', f'Nouveau message ({label})', f'{who} : {title}' + (f' — {len(images)} image(s) jointe(s)' if images else ''))
    except Exception as exc:
        print(f'[feedback] notification administrateurs impossible : {exc}')
    return jsonify({'message': 'Message envoyé. Merci !', 'feedback': out}), 201


@feedback_bp.route('/api/feedback/public', methods=['POST'])
@limiter.limit(PUBLIC_LIMIT)
def feedback_public():
    """Formulaire public (sans compte). Anti-spam : limite par IP, plafond global, champ piège « website » (invisible pour un humain), délai de remplissage,
    doublon d'un même e-mail refusé en silence. Un robot reçoit la même réponse qu'un humain : il ne sait pas pourquoi son envoi est ignoré."""
    data = request.get_json(silent=True) or {}
    name = _clean(data.get('name'), 150)
    email = str(data.get('email') or '').strip()[:200]
    message = str(data.get('message') or '').strip()
    if len(name) < 2:
        return jsonify({'error': 'Indiquez votre nom complet.'}), 400
    if not _EMAIL_RE.match(email):
        return jsonify({'error': 'Indiquez une adresse e-mail valide.'}), 400
    if len(message) < MIN_MESSAGE:
        return jsonify({'error': f"Écrivez un message d'au moins {MIN_MESSAGE} caractères."}), 400
    if len(message) > MAX_MESSAGE:
        return jsonify({'error': f'Message trop long ({MAX_MESSAGE} caractères au maximum).'}), 400
    category = str(data.get('category') or 'demande').lower()
    if category not in CATEGORIES:
        category = 'demande'
    ok = {'message': 'Message envoyé. Merci, nous vous répondrons à votre adresse e-mail si nécessaire.'}
    try:
        too_fast = float(data.get('elapsed_ms') or 0) < MIN_FILL_SECONDS * 1000
    except (TypeError, ValueError):
        too_fast = True
    if data.get('website') or too_fast:                       # robot : succès apparent, rien n'est enregistré
        return jsonify(ok), 201
    session = get_session()
    try:
        since = datetime.utcnow() - timedelta(hours=24)
        day = session.query(func.count()).select_from(PlatformFeedback).filter(
            PlatformFeedback.user_id.is_(None), PlatformFeedback.created_at >= since).scalar()
        if day >= PUBLIC_DAILY_CAP:
            return jsonify({'error': 'Trop de messages reçus aujourd\'hui. Réessayez demain.'}), 429
        if session.query(PlatformFeedback.id).filter(PlatformFeedback.user_id.is_(None), PlatformFeedback.email == email,
                                                     PlatformFeedback.message == message, PlatformFeedback.created_at >= since).first():
            return jsonify(ok), 201
        row = PlatformFeedback(user_id=None, name=name, email=email.lower(), role='visiteur', category=category,
                               subject=_clean(data.get('subject'), MAX_SUBJECT) or None, message=message, page='/', status='new')
        session.add(row)
        session.commit()
        title = row.subject or message[:60]
    finally:
        session.close()
    try:
        from notif_bus import notify_admins
        notify_admins('feedback_new', 'Nouveau message (visiteur)', f'{name} : {title}')
    except Exception as exc:
        print(f'[feedback] notification administrateurs impossible : {exc}')
    return jsonify(ok), 201


@feedback_bp.route('/api/feedback/attachments/<int:aid>', methods=['GET'])
@paseto_required
def feedback_attachment(aid):
    """Une capture jointe : visible de l'auteur du message et des administrateurs, jamais d'un autre compte."""
    session = get_session()
    try:
        att = session.get(PlatformFeedbackAttachment, aid)
        row = session.get(PlatformFeedback, att.feedback_id) if att else None
        user = session.get(User, get_current_user_id())
        if not att or not row or not user or not (_is_admin(user) or row.user_id == user.id):
            return jsonify({'error': 'Image introuvable'}), 404
        resp = Response(att.data, mimetype=att.content_type)
        resp.headers['Cache-Control'] = 'private, max-age=3600'
        resp.headers['X-Content-Type-Options'] = 'nosniff'
        resp.headers['Content-Disposition'] = 'inline'
        return resp
    finally:
        session.close()


@feedback_bp.route('/api/feedback/mine', methods=['GET'])
@paseto_required
def feedback_mine():
    try:
        page, per = max(1, int(request.args.get('page') or 1)), min(50, max(1, int(request.args.get('per_page') or 10)))
    except ValueError:
        page, per = 1, 10
    session = get_session()
    try:
        q = session.query(PlatformFeedback).filter(PlatformFeedback.user_id == get_current_user_id())
        total = q.count()
        rows = q.order_by(PlatformFeedback.created_at.desc(), PlatformFeedback.id.desc()).offset((page - 1) * per).limit(per).all()
        return jsonify({'items': [r.to_dict() for r in rows], 'total': total, 'page': page, 'per_page': per})
    finally:
        session.close()


@feedback_bp.route('/api/feedback/<int:fid>', methods=['DELETE'])
@paseto_required
@limiter.limit('60 per hour', key_func=lambda: f'feedback-del:{get_current_user_id()}')
def feedback_delete_mine(fid):
    """Un utilisateur supprime l'un de SES messages (les images partent avec lui). Jamais celui d'un autre."""
    session = get_session()
    try:
        row = session.get(PlatformFeedback, fid)
        if not row or row.user_id != get_current_user_id():
            return jsonify({'error': 'Message introuvable'}), 404
        session.delete(row)
        session.commit()
        return jsonify({'message': 'Message supprimé'})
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
        visitor = (row.name, row.email, row.message, row.response) if (not row.user_id and row.email and notify == 'response') else None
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
    if visitor:                                            # visiteur sans compte : la réponse part par e-mail (en arrière-plan, un échec n'annule rien)
        threading.Thread(target=_mail_visitor, args=(title,) + visitor, daemon=True).start()
    return jsonify({'feedback': out})


def _mail_visitor(title, name, email, message, response):
    try:
        from html import escape
        from utils import send_email
        body = ('<p>Bonjour %s,</p><p>Voici la réponse de l\'équipe du Centre d\'Examen Intelligent à votre message :</p>'
                '<blockquote style="border-left:3px solid #ccc;margin:0;padding-left:12px;color:#555">%s</blockquote>'
                '<p style="white-space:pre-wrap">%s</p><p>Cordialement,<br>L\'équipe CEI</p>') % (
            escape(name), escape(message).replace('\n', '<br>'), escape(response))
        send_email(email, 'Réponse à votre message — CEI', body)
    except Exception as exc:
        print(f'[feedback] e-mail de réponse au visiteur impossible : {exc}')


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
