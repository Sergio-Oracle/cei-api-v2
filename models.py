"""Modèles de base de données - Système de Notation Avancé VERSION COMPLÈTE avec détection de doublons"""
from dotenv import load_dotenv
import os
import json

load_dotenv()

from sqlalchemy import (
    create_engine, Column, Integer, String, Float, Text,
    DateTime, Boolean, ForeignKey, Enum as SQLEnum, UniqueConstraint
)
from sqlalchemy import (
    create_engine, Column, Integer, String, Float, Text,
    DateTime, Boolean, ForeignKey, Enum as SQLEnum, UniqueConstraint
)
from datetime import timedelta, timezone, datetime
from sqlalchemy import Index
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, relationship
import enum

Base = declarative_base()

# Enums
class UserRole(enum.Enum):
    STUDENT = "student"
    PROFESSOR = "professor"
    ADMIN = "admin"
    SURVEILLANT = "surveillant"
    SUPERVISEUR = "superviseur"  # supervise l'activité d'un ou plusieurs groupes de surveillants
    # Responsable d'examen : mêmes droits que l'administrateur SAUF la gestion des utilisateurs
    # (comptes, rôles, mots de passe, imports de comptes). Présent d'office dans tous les EC, y
    # compris les nouveaux : il peut tout faire à la place d'un enseignant indisponible.
    RESPONSABLE_EXAMEN = "responsable_examen"

# Rôles qui ont les droits d'administration pédagogique (tout sauf les utilisateurs).
ADMIN_LIKE = (UserRole.ADMIN, UserRole.RESPONSABLE_EXAMEN)

class ReclamationStatus(enum.Enum):
    PENDING   = "pending"
    IN_REVIEW = "in_review"
    RESOLVED  = "resolved"
    REJECTED  = "rejected"

class ExampleLabel(enum.Enum):
    BEST    = "best"     # meilleure copie
    IMPROVE = "improve"  # copie à améliorer

# MODÈLES POUR LA MAQUETTE PÉDAGOGIQUE
class Pole(Base):
    """Pôle académique UNCHK (STN, LSHE, SEJA)"""
    __tablename__ = 'poles'

    id = Column(Integer, primary_key=True)
    code = Column(String(50), unique=True, nullable=False)
    name = Column(String(200), nullable=False)
    description = Column(Text)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    formations = relationship('Formation', back_populates='pole')
    niveaux = relationship('Niveau', back_populates='pole', order_by='Niveau.code')

    def to_dict(self):
        return {
            'id': self.id,
            'code': self.code,
            'name': self.name,
            'description': self.description,
            'is_active': self.is_active,
            'formations_count': len(self.formations) if self.formations else 0,
            'created_at': self.created_at.isoformat() if self.created_at else None,
        }


class Niveau(Base):
    """Niveau académique UNCHK (Licence 1, Licence 2, ..., Master 2), rattaché à
    un Pôle — hiérarchie : Pôle → Niveau → Formation → Semestre → UE → EC.
    Le code n'est plus unique globalement (ex: "L1" peut exister sous STN ET
    sous LSHE) : l'unicité est appliquée par (pole_id, code) côté route."""
    __tablename__ = 'niveaux'

    id = Column(Integer, primary_key=True)
    code = Column(String(50), nullable=False)
    name = Column(String(200), nullable=False)
    description = Column(Text)
    pole_id = Column(Integer, ForeignKey('poles.id'), nullable=True)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    pole = relationship('Pole', back_populates='niveaux')
    formations = relationship('Formation', back_populates='niveau')

    def to_dict(self):
        return {
            'id': self.id,
            'code': self.code,
            'name': self.name,
            'description': self.description,
            'pole_id': self.pole_id,
            'pole_code': self.pole.code if self.pole else None,
            'pole_name': self.pole.name if self.pole else None,
            'is_active': self.is_active,
            'formations_count': len(self.formations) if self.formations else 0,
            'created_at': self.created_at.isoformat() if self.created_at else None,
        }


class Formation(Base):
    """Formation/Programme académique (ex: Master Télécommunications)"""
    __tablename__ = 'formations'

    id = Column(Integer, primary_key=True)
    code = Column(String(50), unique=True, nullable=False)
    name = Column(String(200), nullable=False)
    # Conservé pour compatibilité avec tout le code existant qui lit level en
    # texte simple (filtres en cascade, affichage) — synchronisé automatiquement
    # depuis niveau.name dès que niveau_id est renseigné (routes/formations.py).
    level = Column(String(50))
    niveau_id = Column(Integer, ForeignKey('niveaux.id'), nullable=True)
    department = Column(String(100))
    description = Column(Text)
    # Hiérarchie : Pôle → Niveau → Formation. pole_id n'est plus saisi
    # directement — il est dérivé de niveau.pole_id à chaque création/mise à
    # jour (routes/formations.py) et conservé ici en colonne dénormalisée
    # pour que les filtres/regroupements par pôle existants (get_pole_formations,
    # affichage "Formations par pôle") n'aient pas besoin d'un JOIN.
    pole_id = Column(Integer, ForeignKey('poles.id'), nullable=True)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    pole = relationship('Pole', back_populates='formations')
    niveau = relationship('Niveau', back_populates='formations')
    semesters = relationship('Semester', back_populates='formation', cascade='all, delete-orphan')

    def to_dict(self):
        return {
            'id': self.id,
            'code': self.code,
            'name': self.name,
            'level': self.level,
            'niveau_id': self.niveau_id,
            'niveau_code': self.niveau.code if self.niveau else None,
            'niveau_name': self.niveau.name if self.niveau else None,
            'department': self.department,
            'description': self.description,
            'pole_id': self.pole_id,
            'pole_code': self.pole.code if self.pole else None,
            'pole_name': self.pole.name if self.pole else None,
            'is_active': self.is_active,
            'semesters_count': len(self.semesters) if self.semesters else 0,
            'created_at': self.created_at.isoformat() if self.created_at else None
        }

class Semester(Base):
    """Semestre d'une formation"""
    __tablename__ = 'semesters'

    id = Column(Integer, primary_key=True)
    formation_id = Column(Integer, ForeignKey('formations.id'), nullable=False)
    number = Column(Integer, nullable=False)
    name = Column(String(100))
    total_credits = Column(Integer, default=30)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    formation = relationship('Formation', back_populates='semesters')
    ues = relationship('UE', back_populates='semester', cascade='all, delete-orphan')

    def to_dict(self):
        return {
            'id': self.id,
            'formation_id': self.formation_id,
            'formation_name': self.formation.name if self.formation else None,
            'number': self.number,
            'name': self.name,
            'total_credits': self.total_credits,
            'ues_count': len(self.ues) if self.ues else 0,
            'is_active': self.is_active,
            'created_at': self.created_at.isoformat() if self.created_at else None
        }

class UE(Base):
    """Unité d'Enseignement"""
    __tablename__ = 'ues'

    id = Column(Integer, primary_key=True)
    semester_id = Column(Integer, ForeignKey('semesters.id'), nullable=False)
    code = Column(String(50), nullable=False, unique=True)
    name = Column(String(200), nullable=False)
    credits = Column(Integer, default=6)
    ue_type = Column(String(50), default='obligatoire')
    is_active = Column(Boolean, default=True)
    # Créées depuis Moodle (feuille de route, phase structure) : crédits et
    # type pris par défaut, à confirmer par l'import de la maquette officielle.
    values_confirmed = Column(Boolean, default=True)
    # Catégorie Moodle de l'UE : identité stable, indépendante du code des cours.
    moodle_instance_id = Column(Integer, ForeignKey('moodle_instances.id', ondelete='SET NULL'), nullable=True)
    moodle_category_id = Column(Integer, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    semester = relationship('Semester', back_populates='ues')
    ecs = relationship('EC', back_populates='ue', cascade='all, delete-orphan')
    enrollments = relationship('StudentUEEnrollment', back_populates='ue', cascade='all, delete-orphan')

    def to_dict(self):
        return {
            'id': self.id,
            'semester_id': self.semester_id,
            'semester_name': self.semester.name if self.semester else None,
            'code': self.code,
            'name': self.name,
            'credits': self.credits,
            'ue_type': self.ue_type or 'obligatoire',
            'ecs_count': len(self.ecs) if self.ecs else 0,
            'students_count': len(self.enrollments) if self.enrollments else 0,
            'is_active': self.is_active,
            'values_confirmed': self.values_confirmed is not False,
            'created_at': self.created_at.isoformat() if self.created_at else None
        }

class EC(Base):
    """Élément Constitutif"""
    __tablename__ = 'ecs'

    id = Column(Integer, primary_key=True)
    ue_id = Column(Integer, ForeignKey('ues.id'), nullable=False)
    code = Column(String(50), nullable=False, unique=True)
    name = Column(String(200), nullable=False)
    # Heures en nombres décimaux : les maquettes officielles ont des demi-heures
    # (ex. 17,5 h de CM au semestre 3 du Master SRIV).
    cm = Column(Float, default=0)
    td = Column(Float, default=0)
    tp = Column(Float, default=0)
    tpe = Column(Float, default=0)
    # Détail du TPE des maquettes officielles (tpe = leur somme quand il est renseigné).
    tpe_semi_dirige = Column(Float, nullable=True)   # notes de lecture, travaux à rendre…
    tpe_non_dirige = Column(Float, nullable=True)
    # Projets (activités de terrain, services à la communauté) : colonne à part
    # dans les maquettes officielles, comptée dans le VHT (CM+TD+TP+Projets+TPE).
    projets = Column(Float, default=0)
    vht = Column(Float, default=0)
    coefficient = Column(Integer, default=1)
    cc_percentage = Column(Integer, default=40)
    ex_percentage = Column(Integer, default=60)
    is_active = Column(Boolean, default=True)
    # Créé depuis Moodle : coefficient, heures et CC/EX par défaut, à confirmer
    # par l'import de la maquette officielle — un relevé de notes refuse un EC
    # non confirmé (une valeur par défaut y fausserait les moyennes).
    values_confirmed = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    ue = relationship('UE', back_populates='ecs')
    subjects = relationship('Subject', back_populates='ec')
    assignments = relationship('ECAssignment', back_populates='ec', cascade='all, delete-orphan')

    def to_dict(self):
        semester = self.ue.semester if self.ue else None
        formation = semester.formation if semester else None
        pole = formation.pole if formation else None
        return {
            'id': self.id,
            'ue_id': self.ue_id,
            'ue_code': self.ue.code if self.ue else None,
            'ue_name': self.ue.name if self.ue else None,
            'code': self.code,
            'name': self.name,
            'cm': self.cm,
            'td': self.td,
            'tp': self.tp,
            'tpe': self.tpe,
            'projets': self.projets or 0,
            'tpe_semi_dirige': self.tpe_semi_dirige,
            'tpe_non_dirige': self.tpe_non_dirige,
            'vht': self.vht,
            'coefficient': self.coefficient,
            'cc_percentage': self.cc_percentage if self.cc_percentage is not None else 40,
            'ex_percentage': self.ex_percentage if self.ex_percentage is not None else 60,
            'is_active': self.is_active,
            'values_confirmed': self.values_confirmed is not False,
            'assigned_professor_id': self.assignments[0].professor_id if self.assignments else None,
            'assigned_professors': [a.professor_id for a in self.assignments],
            # Paire (id d'affectation, professeur) — l'id d'affectation est
            # nécessaire pour pouvoir retirer un professeur précis via
            # DELETE /api/admin/ec_assignments/<id> (plusieurs professeurs
            # peuvent être affectés au même EC, sans contrainte l'empêchant).
            'assignments': [{'id': a.id, 'professor_id': a.professor_id, 'kind': a.kind or 'responsable',
                             'source': a.source} for a in self.assignments],
            'pole_id': pole.id if pole else None,
            'pole_code': pole.code if pole else None,
            'pole_name': pole.name if pole else None,
            'formation_id': formation.id if formation else None,
            'formation_name': formation.name if formation else None,
            'formation_level': formation.level if formation else None,
            'semester_id': semester.id if semester else None,
            'semester_number': semester.number if semester else None,
            'created_at': self.created_at.isoformat() if self.created_at else None
        }

# Affectation EC à Professeur (plusieurs profs possibles par EC)
class ECAssignment(Base):
    __tablename__ = 'ec_assignments'
    id = Column(Integer, primary_key=True)
    ec_id = Column(Integer, ForeignKey('ecs.id'), nullable=False)
    professor_id = Column(Integer, ForeignKey('users.id'), nullable=False)
    assigned_at = Column(DateTime, default=datetime.utcnow)
    # 'moodle' = créée par la synchronisation Moodle, qui peut donc la retirer
    # quand l'enseignant n'enseigne plus le cours ; NULL = saisie par l'admin, jamais retirée.
    source = Column(String(20), nullable=True)
    # 'responsable' (NULL = responsable, valeur des affectations existantes) ou
    # 'tuteur' : voit et corrige, ne crée ni sujet ni examen, ne publie pas.
    kind = Column(String(20), nullable=True)

    __table_args__ = (UniqueConstraint('ec_id', 'professor_id', name='unique_ec_professor'),)

    ec = relationship('EC', back_populates='assignments')
    professor = relationship('User')

# NOUVEAU: Inscription Étudiant à UE
class StudentUEEnrollment(Base):
    __tablename__ = 'student_ue_enrollments'
    id = Column(Integer, primary_key=True)
    student_id = Column(Integer, ForeignKey('users.id'), nullable=False)
    # index=True séparé (2026-09-08) : le seul index existant sur cette table
    # était composite (student_id, ue_id), inutile pour un filtre sur ue_id
    # seul — 3 endroits (routes/exams.py, routes/formations.py) comptent les
    # inscrits PAR UE sans passer par student_id. Devenu significatif depuis
    # l'import en masse (table passée à ~54k lignes).
    ue_id = Column(Integer, ForeignKey('ues.id'), nullable=False, index=True)
    enrolled_at = Column(DateTime, default=datetime.utcnow)
    # 'moodle' = créée par la synchronisation Moodle, qui peut donc la retirer
    # quand l'étudiant n'est plus dans aucun cours Moodle de l'UE ; NULL =
    # inscription manuelle ou import Excel, jamais retirée par Moodle.
    source = Column(String(20), nullable=True)

    __table_args__ = (UniqueConstraint('student_id', 'ue_id', name='unique_student_ue'),)  # Unicité: Pas de double inscription

    student = relationship('User')
    ue = relationship('UE', back_populates='enrollments')

# MODÈLES UTILISATEURS ET COPIES (avec hash pour doublons)
class User(Base):
    __tablename__ = 'users'

    id = Column(Integer, primary_key=True)
    email = Column(String(120), unique=True, nullable=True)
    password_hash = Column(String(255), nullable=False)
    full_name = Column(String(100), nullable=False)
    # Audit de montée en charge (29/08) : filtré à chaque chargement du
    # dashboard admin (comptage par rôle, non mis en cache).
    role = Column(SQLEnum(UserRole), default=UserRole.STUDENT, index=True)
    niveau = Column(String(5), nullable=True)   # L1, L2, L3, M1, M2
    is_active = Column(Boolean, default=True)
    email_verified = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    last_login = Column(DateTime)
    has_email = Column(Boolean, default=True)
    reset_token = Column(String(64), nullable=True)
    reset_token_expires = Column(DateTime, nullable=True)
    notifications_last_read = Column(DateTime, nullable=True)

    formation_id = Column(Integer, ForeignKey('formations.id'), nullable=True)  # formation principale de l'étudiant
    # Origine du compte : NULL = créé dans CEI (admin, import) ; 'moodle_sso' =
    # créé automatiquement à la première connexion UNCHK d'une personne connue
    # de Moodle ; 'moodle_sync' = créé par la synchronisation admin d'un cours.
    # Ces comptes n'ont pas de mot de passe CEI utilisable : ils se connectent
    # avec leur mot de passe UNCHK/Moodle via le SSO.
    created_via = Column(String(30), nullable=True)

    formation = relationship('Formation')
    created_subjects = relationship('Subject', foreign_keys='Subject.creator_id', back_populates='creator')
    student_papers = relationship('StudentPaper', foreign_keys='StudentPaper.student_id', back_populates='student')
    corrected_papers = relationship('StudentPaper', foreign_keys='StudentPaper.corrected_by_id', back_populates='corrector')
    reclamations = relationship('Reclamation', foreign_keys='Reclamation.student_id', back_populates='student')
    responded_reclamations = relationship('Reclamation', foreign_keys='Reclamation.responded_by_id', back_populates='responder')
    ec_assignments = relationship('ECAssignment', back_populates='professor')  # Nouveau: ECs affectés
    ue_enrollments = relationship('StudentUEEnrollment', back_populates='student')  # Nouveau: UEs inscrites

    def to_dict(self):
        # Hiérarchie Pôle → Niveau → Formation : quand l'étudiant est rattaché à
        # une Formation, son niveau "réel" est celui du Niveau de cette Formation
        # (self.niveau reste le texte libre saisi manuellement en fallback quand
        # aucune formation n'est encore choisie).
        f = self.formation
        return {
            'id': self.id,
            'email': self.email,
            'full_name': self.full_name,
            'role': self.role.value,
            'niveau': (f.niveau.code if f and f.niveau else None) or self.niveau,
            'niveau_name': f.niveau.name if f and f.niveau else None,
            'formation_id': self.formation_id,
            'formation_code': f.code if f else None,
            'formation_name': f.name if f else None,
            'pole_code': f.pole.code if f and f.pole else None,
            'pole_name': f.pole.name if f and f.pole else None,
            'is_active': self.is_active,
            'email_verified': self.email_verified,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'last_login': self.last_login.isoformat() if self.last_login else None
        }

class Subject(Base):
    """Sujet d'examen"""
    __tablename__ = 'subjects'

    id = Column(Integer, primary_key=True)
    ec_id = Column(Integer, ForeignKey('ecs.id'), nullable=True)
    title = Column(String(200), nullable=False)
    content = Column(Text, nullable=False)
    rubric = Column(Text)
    filename = Column(String(255))
    # Clé MinIO du document source original (support de cours uploadé pour
    # créer ce sujet) — même convention que SubjectMedia.s3_key. Ajouté le
    # 03/09 lors de la migration des documents du disque local vers MinIO ;
    # nullable car les sujets créés avant ce champ n'ont pas été retrouvés
    # dans tous les cas (fichiers orphelins, doublons de tentatives ratées).
    s3_key = Column(String(500), nullable=True)
    # Sujet issu de « Générer Suggestions » sur des documents indexés (moteur RAG) : passages du cours (JSON) sur
    # lesquels il a été construit. La correction IA s'appuie dessus (services/rag_correction.py).
    rag_grounded = Column(Boolean, default=False)
    rag_passages = Column(Text, nullable=True)
    creator_id = Column(Integer, ForeignKey('users.id'), nullable=False)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    ec = relationship('EC', back_populates='subjects')
    creator = relationship('User', foreign_keys=[creator_id], back_populates='created_subjects')
    papers = relationship('StudentPaper', back_populates='subject', cascade='all, delete-orphan')
    online_exams = relationship('OnlineExam', back_populates='subject', cascade='all, delete-orphan')

    # FIX: méthode to_dict correctement définie DANS la classe Subject
    def to_dict(self):
        return {
            'id': self.id,
            'ec_id': self.ec_id,
            'ec_code': self.ec.code if self.ec else None,
            'ec_name': self.ec.name if self.ec else None,
            'ue_code': self.ec.ue.code if self.ec and self.ec.ue else None,
            'ue_name': self.ec.ue.name if self.ec and self.ec.ue else None,
            'title': self.title,
            'content': self.content,
            'rubric': self.rubric,
            'filename': self.filename,
            's3_key': self.s3_key,
            'rag_grounded': bool(self.rag_grounded),
            'creator_id': self.creator_id,
            'creator_name': self.creator.full_name if self.creator else None,
            'is_active': self.is_active,
            'created_at': self.created_at.isoformat() if self.created_at else None
        }


class SubjectMedia(Base):
    """Pièce jointe image/audio d'un sujet, référencée dans le texte via un
    marqueur [IMAGE:xxx]/[AUDIO:xxx] à côté de la question concernée. Upload
    possible avant la sauvegarde finale du sujet (subject_id nullable — associé
    après coup via link_key le temps de la composition dans l'écran de preview)."""
    __tablename__ = 'subject_media'

    id = Column(Integer, primary_key=True)
    subject_id = Column(Integer, ForeignKey('subjects.id'), nullable=True)
    link_key = Column(String(64), nullable=True)  # clé temporaire avant sauvegarde du sujet
    media_type = Column(String(10), nullable=False)  # 'image' | 'audio' | 'video'
    filename = Column(String(255), nullable=False)
    s3_key = Column(String(500), nullable=False)
    uploaded_by_id = Column(Integer, ForeignKey('users.id'), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    # Consigne de l'enseignant + analyse IA du contenu du média, capturées à
    # l'upload — permettent à la génération du sujet de savoir comment exploiter
    # ce média dans les questions (au lieu d'une simple insertion décorative).
    instructions = Column(Text, nullable=True)
    ai_analysis = Column(Text, nullable=True)

    subject = relationship('Subject')
    uploaded_by = relationship('User')

    def to_dict(self):
        return {
            'id': self.id,
            'subject_id': self.subject_id,
            'media_type': self.media_type,
            'filename': self.filename,
            's3_key': self.s3_key,
            'instructions': self.instructions,
            'ai_analysis': self.ai_analysis,
            'created_at': self.created_at.isoformat() if self.created_at else None,
        }


class StudentPaper(Base):
    """Copie d'étudiant - AVEC HASH POUR DÉTECTION DE DOUBLONS"""
    __tablename__ = 'student_papers'

    id = Column(Integer, primary_key=True)
    subject_id = Column(Integer, ForeignKey('subjects.id'), nullable=False)
    student_id = Column(Integer, ForeignKey('users.id'), nullable=False)
    content = Column(Text, nullable=False)
    grade = Column(Text)
    score = Column(Float)
    filename = Column(String(255))
    file_hash = Column(String(64), unique=True) # SHA256 pour détecter doublons
    extracted_student_name = Column(String(200)) # Nom extrait par OCR
    corrected_by_id = Column(Integer, ForeignKey('users.id'))
    # Audit de montée en charge (29/08) : filtré (IS NOT NULL) à chaque
    # chargement du dashboard admin (comptage des copies corrigées).
    corrected_at = Column(DateTime, index=True)
    reclamation_window_end = Column(DateTime, default=lambda: datetime.utcnow() + timedelta(days=7))  # Fin de la fenêtre de réclamation (corrected_at + 7 jours)
    email_sent = Column(Boolean, default=False) # Email envoyé?
    created_at = Column(DateTime, default=datetime.utcnow)

    # Note/grade masquées à l'étudiant tant que le professeur n'a pas
    # explicitement publié la copie (après vérification manuelle), même
    # symétrie que OnlineExam.results_published / GradeTranscript.is_published
    is_published = Column(Boolean, default=False)

    subject = relationship('Subject', back_populates='papers')
    student = relationship('User', foreign_keys=[student_id], back_populates='student_papers')
    corrector = relationship('User', foreign_keys=[corrected_by_id], back_populates='corrected_papers')
    reclamations = relationship('Reclamation', back_populates='paper', cascade='all, delete-orphan')
    history = relationship('CorrectionHistory', back_populates='paper', cascade='all, delete-orphan')

    def to_dict(self):
        return {
            'id': self.id,
            'subject_id': self.subject_id,
            'subject_title': self.subject.title if self.subject else None,
            'student_id': self.student_id,
            'student_name': self.student.full_name if self.student else None,
            'student_email': self.student.email if self.student else None,
            'content': self.content,
            'grade': self.grade,
            'score': self.score,
            'filename': self.filename,
            'extracted_student_name': self.extracted_student_name,
            'corrected_by_id': self.corrected_by_id,
            'corrector_name': self.corrector.full_name if self.corrector else None,
            'corrected_at': self.corrected_at.isoformat() if self.corrected_at else None,
            'reclamation_window_end': self.reclamation_window_end.isoformat() if self.reclamation_window_end else None,  # Nouveau
            'email_sent': self.email_sent,
            'is_published': self.is_published or False,
            'created_at': self.created_at.isoformat() if self.created_at else None
        }

class Reclamation(Base):
    __tablename__ = 'reclamations'

    id = Column(Integer, primary_key=True)
    paper_id = Column(Integer, ForeignKey('student_papers.id'), nullable=True)
    attempt_id = Column(Integer, ForeignKey('exam_attempts.id'), nullable=True)
    student_id = Column(Integer, ForeignKey('users.id'), nullable=False)
    reason = Column(Text, nullable=False)
    # Audit de montée en charge (29/08) : filtré (status=PENDING) à chaque
    # chargement du dashboard admin.
    status = Column(SQLEnum(ReclamationStatus), default=ReclamationStatus.PENDING, index=True)
    response = Column(Text)

    ia_decision = Column(Text)
    ia_proposed_status = Column(String(50))
    ia_proposed_score = Column(Float)
    ia_proposed_grade = Column(Text)
    ia_proposed_reason = Column(Text)
    ia_processed_at = Column(DateTime)

    responded_by_id = Column(Integer, ForeignKey('users.id'))
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    paper = relationship('StudentPaper', back_populates='reclamations', foreign_keys=[paper_id])
    attempt = relationship('ExamAttempt', foreign_keys=[attempt_id])
    student = relationship('User', foreign_keys=[student_id], back_populates='reclamations')
    responder = relationship('User', foreign_keys=[responded_by_id], back_populates='responded_reclamations')

    def to_dict(self):
        subject_title = None
        attempt_score = None
        attempt_feedback = None
        exam_title = None
        if self.paper and self.paper.subject:
            subject_title = self.paper.subject.title
        elif self.attempt:
            exam = self.attempt.exam if hasattr(self.attempt, 'exam') else None
            subject_title = exam.title if exam else 'Examen en ligne'
            exam_title = exam.title if exam else None
            attempt_score = self.attempt.score
            attempt_feedback = self.attempt.feedback
        return {
            'id': self.id,
            'paper_id': self.paper_id,
            'attempt_id': self.attempt_id,
            'type': 'online_exam' if self.attempt_id else 'paper',
            'student_id': self.student_id,
            'student_name': self.student.full_name if self.student else None,
            'subject_title': subject_title,
            'exam_title': exam_title,
            'attempt_score': attempt_score,
            'attempt_feedback': attempt_feedback,
            'reason': self.reason,
            'status': self.status.value,
            'response': self.response,
            'ia_decision': self.ia_decision,
            'ia_proposed_status': self.ia_proposed_status,
            'ia_proposed_score': self.ia_proposed_score,
            'ia_proposed_grade': self.ia_proposed_grade,
            'ia_proposed_reason': self.ia_proposed_reason,
            'ia_processed_at': self.ia_processed_at.isoformat() if self.ia_processed_at else None,
            'responded_by_id': self.responded_by_id,
            'responder_name': self.responder.full_name if self.responder else None,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'updated_at': self.updated_at.isoformat() if self.updated_at else None
        }


class RestitutionExample(Base):
    """Copie-exemple anonymisée sélectionnée par l'enseignant pour une séance
    de restitution collective (Retour Recteur — note de sensibilisation) :
    'meilleure copie' ou 'copie à améliorer', partagée au groupe une fois
    publiée. Instantané indépendant de la copie/tentative d'origine (le
    contenu anonymisé ne change pas si la copie source est modifiée après
    coup), même logique de publication contrôlée que StudentPaper/OnlineExam."""
    __tablename__ = 'restitution_examples'

    id = Column(Integer, primary_key=True)
    paper_id = Column(Integer, ForeignKey('student_papers.id'), nullable=True)
    attempt_id = Column(Integer, ForeignKey('exam_attempts.id'), nullable=True)
    subject_id = Column(Integer, ForeignKey('subjects.id'), nullable=True)

    label = Column(SQLEnum(ExampleLabel), nullable=False)
    anonymized_content = Column(Text, nullable=False)
    anonymized_feedback = Column(Text)
    score = Column(Float)
    max_score = Column(Float, default=20)

    is_published = Column(Boolean, default=False)
    created_by_id = Column(Integer, ForeignKey('users.id'), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    published_at = Column(DateTime)

    paper     = relationship('StudentPaper', foreign_keys=[paper_id])
    attempt   = relationship('ExamAttempt', foreign_keys=[attempt_id])
    subject   = relationship('Subject', foreign_keys=[subject_id])
    creator   = relationship('User', foreign_keys=[created_by_id])

    def to_dict(self):
        subj_title = None
        if self.subject:
            subj_title = self.subject.title
        elif self.attempt and self.attempt.exam:
            subj_title = self.attempt.exam.title
        return {
            'id': self.id,
            'paper_id': self.paper_id,
            'attempt_id': self.attempt_id,
            'subject_id': self.subject_id,
            'subject_title': subj_title,
            'label': self.label.value,
            'anonymized_content': self.anonymized_content,
            'anonymized_feedback': self.anonymized_feedback,
            'score': self.score,
            'max_score': self.max_score,
            'is_published': self.is_published,
            'created_by_id': self.created_by_id,
            'creator_name': self.creator.full_name if self.creator else None,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'published_at': self.published_at.isoformat() if self.published_at else None,
        }


class CorrectionHistory(Base):
    __tablename__ = 'correction_history'

    id = Column(Integer, primary_key=True)
    paper_id = Column(Integer, ForeignKey('student_papers.id'), nullable=False)
    corrector_id = Column(Integer, ForeignKey('users.id'), nullable=False)
    old_score = Column(Float)
    new_score = Column(Float)
    old_grade = Column(Text)
    new_grade = Column(Text)
    reason = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)

    paper = relationship('StudentPaper', back_populates='history')
    corrector = relationship('User')

    def to_dict(self):
        return {
            'id': self.id,
            'paper_id': self.paper_id,
            'corrector_id': self.corrector_id,
            'corrector_name': self.corrector.full_name if self.corrector else None,
            'old_score': self.old_score,
            'new_score': self.new_score,
            'reason': self.reason,
            'created_at': self.created_at.isoformat() if self.created_at else None
        }

class ExamStatus(enum.Enum):
    DRAFT = "draft"  # Brouillon
    SCHEDULED = "scheduled"  # Planifié
    ACTIVE = "active"  # En cours
    CLOSED = "closed"  # Terminé

class AttemptStatus(enum.Enum):
    IN_PROGRESS = "in_progress"
    SUBMITTED = "submitted"
    BANNED = "banned"
    AUTO_SUBMITTED = "auto_submitted"  # Soumission automatique (temps écoulé)

class OnlineExam(Base):
    """Examen en ligne avec surveillance"""
    __tablename__ = 'online_exams'
    
    id = Column(Integer, primary_key=True)
    subject_id = Column(Integer, ForeignKey('subjects.id'), nullable=False)
    title = Column(String(200), nullable=False)
    instructions = Column(Text)
    duration_minutes = Column(Integer, nullable=False)  # Durée en minutes
    start_time = Column(DateTime, nullable=False)
    end_time = Column(DateTime, nullable=False)
    
    # Paramètres de sécurité
    max_tab_switches = Column(Integer, default=2)    # Seuil: changements de fenêtre/onglet
    enable_copy_paste = Column(Boolean, default=False)
    enable_right_click = Column(Boolean, default=False)
    # Bloque le bouton de téléchargement natif des lecteurs vidéo/audio
    # (controlsList="nodownload") — distinct du blocage du clic droit : sur
    # Chrome, un <video controls> affiche un bouton de téléchargement dans
    # sa barre de contrôle native, accessible sans jamais ouvrir le menu
    # contextuel que enable_right_click bloque déjà.
    enable_file_download = Column(Boolean, default=False)
    randomize_questions = Column(Boolean, default=False)
    questions_per_page = Column(Integer, default=5)  # Pagination des questions (0 = tout sur une page)
    # Minuteur par page pour les questions QCM/Vrai-Faux (secondes). NULL/0 = désactivé.
    # Ne s'applique jamais aux questions ouvertes — voir logique de regroupement p1/p2
    # côté frontend (exam/[id]/page.tsx).
    time_per_question_seconds = Column(Integer, nullable=True)

    # Seuils de bannissement supplémentaires
    max_no_face_count = Column(Integer, default=10)  # Seuil: nb fois sans visage (-1=désactivé)
    ban_on_devtools = Column(Boolean, default=True)  # Détection outils dev (bannit seulement si auto_ban_enabled)

    # Retour utilisateur — le franchissement d'un seuil (onglets, visage absent,
    # outils dev) n'exclut automatiquement l'étudiant que si ce interrupteur est
    # explicitement activé par l'enseignant. Sinon, seule une alerte est envoyée
    # (agent autonome + notification enseignant) — décision manuelle requise.
    auto_ban_enabled = Column(Boolean, default=False)

    # Correction automatique par IA après soumission (optionnel, configuré par le prof)
    auto_correct = Column(Boolean, default=False)

    # Correction planifiée à une heure précise plutôt qu'immédiatement à la
    # soumission (Atelier CEI 7/08) — utile pour attendre que TOUS les
    # étudiants aient composé avant de lancer la correction en bloc.
    # correction_triggered_at est renseigné par l'agent une fois la correction
    # effectivement déclenchée, pour ne jamais la relancer deux fois.
    scheduled_correction_at = Column(DateTime, nullable=True)
    correction_triggered_at = Column(DateTime, nullable=True)

    # Retour #29 — notes masquées aux étudiants tant que le professeur/admin
    # n'a pas explicitement publié les résultats (après délibération), même
    # symétrie que GradeTranscript.is_published pour les relevés de semestre
    results_published = Column(Boolean, default=False)
    # Date de publication des résultats (sert à dater la notification étudiant)
    results_published_at = Column(DateTime, nullable=True)

    # Calculatrice scientifique intégrée à la page de composition — évite que
    # l'étudiant sorte une calculatrice physique ou son téléphone (matériel
    # non vérifiable, potentiellement assimilé à de la triche). Purement
    # côté client (pas d'appel réseau), pertinent seulement pour certains
    # examens (maths, sciences, finance...) donc opt-in par le professeur.
    enable_calculator = Column(Boolean, default=False)

    # Brouillon intégré (texte + dessin) à la page de composition — remplace la feuille de brouillon papier (demande des
    # auditeurs de maths de la formation continue). Privé : le contenu reste sur l'appareil de l'étudiant pendant l'examen,
    # n'est jamais envoyé au serveur, ni noté, ni vu de l'enseignant. Opt-in par examen, décoché par défaut.
    enable_scratchpad = Column(Boolean, default=False)

    # Deuxième caméra via smartphone (angle latéral, comble l'angle mort
    # hors écran) — opt-in par le professeur à la création de l'examen, le
    # bouton de couplage ne s'affiche à l'étudiant que si activé ici.
    allow_secondary_camera = Column(Boolean, default=False)

    # Retour utilisateur (28/08 puis 29/08) : certains examens (ex. sondages
    # internes, examens à faible enjeu) n'ont pas besoin de vérifier
    # l'identité par reconnaissance faciale avant l'accès. Décoché par
    # défaut pour tout NOUVEL examen — le professeur l'active explicitement
    # au cas par cas (les examens créés avant ce champ, migrés à TRUE, ne
    # sont pas rétroactivement modifiés). Voir
    # routes/exams.py:start_exam_attempt, le gate biométrique ne s'applique
    # que si ce champ est vrai.
    require_biometric = Column(Boolean, default=False)

    # Retour utilisateur (03/09) : le scan de l'environnement (vérification
    # caméra 360°/8s avant de composer) était jusqu'ici obligatoire pour tous
    # les examens, sans réglage possible. Certains examens (à faible enjeu,
    # ou pour une connexion rapide) n'en ont pas besoin — opt-in par le
    # professeur, décoché par défaut pour tout NOUVEL examen (les examens
    # créés avant ce champ, migrés à TRUE, ne sont pas rétroactivement
    # modifiés, cf. même logique que require_biometric ci-dessus). Voir
    # exam/[id]/page.tsx, la phase 'env_scan' n'est atteinte que si ce champ
    # est vrai.
    run_environment_scan = Column(Boolean, default=False)

    # Application « CEI Examen » obligatoire (client kiosque équivalent de Safe Exam Browser) : sans elle, l'étudiant ne peut pas démarrer.
    # Vérifié au démarrage ET à la reprise (poignée de main signée, voir routes/exam_client.py).
    require_client = Column(Boolean, default=False)
    # Application CEI Examen : sites (https) ouverts dans une fenêtre d'assistance du client — canal de dépannage technique, ex. une
    # visioconférence de l'équipe d'assistance —, applications (noms de processus) épargnées par le nettoyage du poste, et refus des machines
    # virtuelles. Liste JSON en texte ; vide = aucun. Voir services/exam_settings.py (validation) et routes/exam_client.py.
    client_allowed_sites = Column(Text, nullable=True)
    client_allowed_apps = Column(Text, nullable=True)
    client_block_vm = Column(Boolean, default=False)

    # Examen réservé aux étudiants inscrits à l'UE de son EC (voir services/exam_access.py). Vrai par défaut : incident du 02/11/2026
    # (une étudiante non inscrite a pu ouvrir et démarrer un examen par son lien direct, la liste et le démarrage ne contrôlaient pas l'inscription).
    restrict_to_enrolled = Column(Boolean, default=True, server_default='true')

    # Validation de l'affichage du sujet par l'enseignant (après « Prévisualiser ») : remise à zéro dès que le texte du sujet change.
    subject_validated_at = Column(DateTime, nullable=True)
    subject_validated_by = Column(Integer, nullable=True)

    status = Column(SQLEnum(ExamStatus), default=ExamStatus.DRAFT)
    created_by_id = Column(Integer, ForeignKey('users.id'), nullable=False)
    # Rattrapage : renseigné sur une SESSION DE RATTRAPAGE (examen à part, mêmes questions, étudiants choisis) ; NULL pour un examen normal.
    makeup_of_id = Column(Integer, ForeignKey('online_exams.id', ondelete='SET NULL'), nullable=True, index=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    
    subject = relationship('Subject', back_populates='online_exams')
    creator = relationship('User', foreign_keys=[created_by_id])
    attempts = relationship('ExamAttempt', back_populates='exam', cascade='all, delete-orphan')
    proctors = relationship('ExamProctor', back_populates='exam', cascade='all, delete-orphan')
    
    def _seen_attempts_count(self):
        """Nombre de copies affichées. UN comptage SQL mis en cache 10 s : avant, `self.attempts` chargeait TOUTES les copies (réponses comprises) de l'examen
        à chaque ouverture du tableau de bord d'un étudiant — avec 2 500 copies, l'API s'effondrait (17/11/2026, examen 192)."""
        try:
            from cache import cache_get, cache_set
            key = f'cei:exam_seen_count:{self.id}'
            v = cache_get(key)
            if isinstance(v, int):
                return v
            from sqlalchemy.orm import object_session
            from sqlalchemy import func
            sess = object_session(self)
            n = int(sess.query(func.count(ExamAttempt.id)).filter(ExamAttempt.exam_id == self.id, ExamAttempt.exam_seen_at.isnot(None)).scalar() or 0)
            cache_set(key, n, ttl=10)
            return n
        except Exception:
            return sum(1 for a in (self.attempts or []) if a.exam_seen_at is not None)

    def to_dict(self):
        return {
            'id': self.id,
            'subject_id': self.subject_id,
            'subject_title': self.subject.title if self.subject else None,
            'ec_id': self.subject.ec_id if self.subject else None,
            'title': self.title,
            'instructions': self.instructions,
            'duration_minutes': self.duration_minutes,
            'start_time': (self.start_time.replace(tzinfo=__import__('datetime').timezone.utc).isoformat() if self.start_time.tzinfo is None else self.start_time.isoformat()) if self.start_time else None,
            'end_time': (self.end_time.replace(tzinfo=__import__('datetime').timezone.utc).isoformat() if self.end_time.tzinfo is None else self.end_time.isoformat()) if self.end_time else None,
            'max_tab_switches': self.max_tab_switches,
            'enable_copy_paste': self.enable_copy_paste,
            'enable_right_click': self.enable_right_click,
            'enable_file_download': self.enable_file_download or False,
            'randomize_questions': self.randomize_questions,
            'questions_per_page': self.questions_per_page if self.questions_per_page is not None else 5,
            'time_per_question_seconds': self.time_per_question_seconds,
            'max_no_face_count': self.max_no_face_count if self.max_no_face_count is not None else 10,
            'ban_on_devtools': self.ban_on_devtools if self.ban_on_devtools is not None else True,
            'auto_ban_enabled': self.auto_ban_enabled or False,
            'status': self.status.value,
            'auto_correct': self.auto_correct if self.auto_correct is not None else False,
            'scheduled_correction_at': self.scheduled_correction_at.isoformat() if self.scheduled_correction_at else None,
            'correction_triggered_at': self.correction_triggered_at.isoformat() if self.correction_triggered_at else None,
            'results_published': self.results_published or False,
            'enable_calculator': self.enable_calculator or False,
            'enable_scratchpad': self.enable_scratchpad or False,
            'allow_secondary_camera': self.allow_secondary_camera or False,
            'require_biometric': self.require_biometric if self.require_biometric is not None else False,
            'run_environment_scan': self.run_environment_scan if self.run_environment_scan is not None else False,
            'require_client': bool(self.require_client),
            'client_allowed_sites': _json_list(self.client_allowed_sites),
            'client_allowed_apps': _json_list(self.client_allowed_apps),
            'client_block_vm': bool(self.client_block_vm),
            'subject_validated_at': self.subject_validated_at.isoformat() if self.subject_validated_at else None,
            'creator_name': self.creator.full_name if self.creator else None,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'is_active': self.status == ExamStatus.ACTIVE,
            'attempts_count': self._seen_attempts_count(),
            'makeup_of_id': self.makeup_of_id,
        }

def _json_list(raw):
    """Liste enregistrée en JSON dans une colonne texte (réglages de l'application CEI Examen) ; toute valeur illisible donne []."""
    if not raw:
        return []
    try:
        v = json.loads(raw)
        return [str(x) for x in v] if isinstance(v, list) else []
    except (ValueError, TypeError):
        return []


def utc_iso(dt):
    """Date UTC naïve de la base → ISO 8601 avec « Z ». Sans fuseau, le navigateur
    lit « 2026-10-09T12:32:38 » comme l'heure LOCALE de l'appareil : sur un appareil
    réglé sur un autre fuseau que Dakar, le minuteur d'examen était décalé de
    plusieurs heures (copies soumises dès l'entrée, 09/10/2026)."""
    if dt is None:
        return None
    s = dt.isoformat()
    return s if (s.endswith('Z') or '+' in s[10:] or '-' in s[10:]) else s + 'Z'


class ExamAttempt(Base):
    """Tentative de composition d'un étudiant"""
    __tablename__ = 'exam_attempts'
    # Un étudiant n'a JAMAIS deux tentatives sur le même examen : garanti par la base (index unique créé le 13/11/2026),
    # pas seulement par le contrôle « tentative existante » du code, qu'un double clic simultané pouvait contourner.
    __table_args__ = (UniqueConstraint('exam_id', 'student_id', name='uq_exam_attempts_exam_student'),)

    id = Column(Integer, primary_key=True)
    exam_id    = Column(Integer, ForeignKey('online_exams.id'), nullable=False, index=True)
    student_id = Column(Integer, ForeignKey('users.id'),        nullable=False, index=True)

    status = Column(SQLEnum(AttemptStatus), default=AttemptStatus.IN_PROGRESS, index=True)
    started_at = Column(DateTime, default=datetime.utcnow)
    submitted_at = Column(DateTime)
    
    # Surveillance
    tab_switches = Column(Integer, default=0)    # Compteur: violations graves (fenêtre, focus...)
    warnings_count = Column(Integer, default=0)  # Compteur: violations mineures
    no_face_count = Column(Integer, default=0)   # Compteur: détections sans visage
    banned_at = Column(DateTime)
    ban_reason = Column(Text)

    # Proctoring LiveKit
    risk_score = Column(Integer, default=0)  # Score de risque 0-100
    current_egress_id = Column(String(255))  # LiveKit Egress ID actif (null si pas d'enregistrement)

    # Temps supplémentaire accordé individuellement par le prof/surveillant
    extra_minutes = Column(Integer, default=0)

    # Pause self-service (besoin physiologique) — une seule autorisée par
    # tentative. paused_at est purement informatif (horodatage de la pause en
    # cours/dernière pause) ; l'échéance réelle est déjà étendue via
    # extra_minutes dès le démarrage de la pause (voir start_break), donc ce
    # champ n'est PAS utilisé pour calculer un délai — juste pour l'audit et
    # pour empêcher côté serveur une deuxième pause tant que pause_used=True.
    paused_at = Column(DateTime, nullable=True)
    pause_used = Column(Boolean, default=False)

    # Dernier heartbeat reçu de l'étudiant (onglet actif + connecté) — sert à
    # calculer un seuil "hors ligne" côté surveillance, distinct du comptage
    # de fraude (une coupure réseau reste explicitement non pénalisée, voir
    # log_exam_activity). NULL tant qu'aucun heartbeat n'a encore été reçu.
    last_seen_at = Column(DateTime, nullable=True)

    # Instant où l'étudiant a RÉELLEMENT eu sa copie sous les yeux (page d'examen affichée avec les questions).
    # La tentative est créée plus tôt, au clic sur « Démarrer » : un étudiant bloqué ensuite (caméra, micro, réseau…)
    # n'a jamais vu l'examen et ne doit être compté ni comme participant ni dans les statistiques.
    # NULL = jamais affichée.
    exam_seen_at = Column(DateTime, nullable=True)

    # Réponses (JSON ou texte selon format)
    answers = Column(Text)  # JSON stockant les réponses
    
    # Résultats après correction
    score = Column(Float)
    feedback = Column(Text)
    corrected_at = Column(DateTime)
    corrected_by_id = Column(Integer, ForeignKey('users.id'))

    # Détail question par question de la correction (JSON — liste de
    # {num, type, max, score, feedback, given?, correct?}) — alimenté à la
    # fois par la notation déterministe (QCM/VF/appariement, exacte) et par le
    # parsing du format strict imposé à l'IA pour les questions ouvertes (voir
    # _run_auto_correction/correct_exam_attempt). Permet à l'enseignant de
    # revenir sur la correction IA question par question plutôt que de tout
    # réécrire globalement — le score total redevient alors la somme.
    question_scores = Column(Text)

    # Note importée depuis un fichier Excel/CSV (étudiant n'ayant pas composé
    # sur la plateforme — épreuve papier ou autre système). Distingue ces
    # tentatives "fantômes" des compositions réelles dans les listes/exports.
    imported_grade = Column(Boolean, default=False)

    exam = relationship('OnlineExam', back_populates='attempts')
    student = relationship('User', foreign_keys=[student_id])
    corrector = relationship('User', foreign_keys=[corrected_by_id])
    activity_logs = relationship('ExamActivityLog', back_populates='attempt', cascade='all, delete-orphan')
    camera_logs = relationship('CameraLog', back_populates='attempt', cascade='all, delete-orphan')
    proctor_assignment = relationship('ProctorAssignment', back_populates='attempt', uselist=False)
    
    def clock_elapsed_seconds(self, now=None) -> float:
        """Secondes de COMPOSITION écoulées. L'horloge de l'examen démarre quand la copie s'affiche à l'étudiant (`exam_seen_at`),
        pas au clic sur « Démarrer » : le temps passé à l'étape caméra / micro / réseau n'est pas retiré de sa composition.
        Copie pas encore affichée : 0. Si le signal « affichée » a manqué mais que des réponses existent, l'étudiant compose :
        l'horloge court depuis le clic (comportement d'origine)."""
        start = self.exam_seen_at
        if start is None and self.answers not in (None, '', '{}', 'null'):
            start = self.started_at
        if start is None:
            return 0.0
        return max(0.0, ((now or datetime.utcnow()) - start).total_seconds())

    def to_dict(self):
        return {
            'id': self.id,
            'exam_id': self.exam_id,
            'exam_title': self.exam.title if self.exam else None,
            'student_id': self.student_id,
            'student_name': self.student.full_name if self.student else None,
            'status': self.status.value,
            'started_at': utc_iso(self.started_at),
            'submitted_at': utc_iso(self.submitted_at),
            # Temps écoulé calculé par le SERVEUR : le minuteur de l'examen ne dépend ainsi
            # ni de l'heure, ni du fuseau horaire de l'appareil de l'étudiant.
            'server_now': utc_iso(datetime.utcnow()),
            'elapsed_seconds': self.clock_elapsed_seconds(),     # l'horloge court depuis l'affichage de la copie
            'tab_switches': self.tab_switches,
            'warnings_count': self.warnings_count,
            'no_face_count': self.no_face_count or 0,
            'banned_at': utc_iso(self.banned_at),
            'ban_reason': self.ban_reason,
            'risk_score': self.risk_score or 0,
            'last_seen_at': self.last_seen_at.isoformat() if self.last_seen_at else None,
            'exam_seen': self.exam_seen_at is not None,
            'exam_seen_at': utc_iso(self.exam_seen_at) if self.exam_seen_at else None,
            'answers': self.answers,
            'score': self.score,
            'feedback': self.feedback,
            'corrected_at': self.corrected_at.isoformat() if self.corrected_at else None,
            'corrector_name': self.corrector.full_name if self.corrector else None,
            'extra_minutes': self.extra_minutes or 0,
            'pause_used': self.pause_used or False,
            'imported_grade': self.imported_grade or False,
        }

class ExamAccessCode(Base):
    """Code de reprise lié à une tentative d'examen — exigé pour rouvrir une
    tentative IN_PROGRESS après qu'un étudiant a quitté la page d'examen
    (fermeture d'onglet, coupure réseau, etc.). Empêche le partage d'accès
    (il faut connaître le code, propre à cette tentative précise).

    Depuis la réintroduction du self-service : généré automatiquement par le
    système au premier besoin (generated_by_id NULL), affiché directement à
    l'étudiant authentifié dans la réponse de /start — plus de vérification
    d'identité préalable par appel. Réutilisable pendant toute la fenêtre de
    l'examen (used_at n'est plus une preuve de consommation mais un simple
    horodatage "dernière reprise"). Le surveillant/superviseur assigné reçoit
    une notification (avec alerte sonore côté frontend) à chaque reprise, et
    décide librement d'appeler l'étudiant ou non — voir notify_user() dans
    start_exam_attempt(). La génération manuelle par un membre du staff
    (generated_by_id renseigné) reste possible en secours, ex. via un appel."""
    __tablename__ = 'exam_access_codes'

    id = Column(Integer, primary_key=True)
    attempt_id = Column(Integer, ForeignKey('exam_attempts.id'), nullable=False, index=True)
    code = Column(String(10), nullable=False, index=True)
    generated_by_id = Column(Integer, ForeignKey('users.id'), nullable=True)  # NULL = auto-généré par le système
    created_at = Column(DateTime, default=datetime.utcnow)
    expires_at = Column(DateTime, nullable=False)
    used_at = Column(DateTime, nullable=True)  # Horodatage de la dernière reprise (informatif, plus un verrou d'usage unique)

    attempt = relationship('ExamAttempt', foreign_keys=[attempt_id])
    generated_by = relationship('User', foreign_keys=[generated_by_id])

    def to_dict(self):
        return {
            'id': self.id,
            'attempt_id': self.attempt_id,
            'code': self.code,
            'generated_by_name': self.generated_by.full_name if self.generated_by else None,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'expires_at': self.expires_at.isoformat() if self.expires_at else None,
            'used_at': self.used_at.isoformat() if self.used_at else None,
        }


class BiometricMethod(enum.Enum):
    FACE     = "face"
    # WEBAUTHN retiré le 24/08 (retour utilisateur : trop encombrant pour les
    # étudiants) — seule la reconnaissance faciale reste proposée à
    # l'inscription/vérification. Valeur conservée dans l'enum pour ne pas
    # casser les lignes historiques déjà en base ; aucun code applicatif ne
    # la produit plus.
    WEBAUTHN = "webauthn"


class BiometricEnrollment(Base):
    """Facteur biométrique enregistré par un utilisateur (un seul actif à la
    fois — le méthode choisie détermine ce qui est vérifié à l'accès examen).
    Ré-inscription en libre-service : UPSERT de cette même ligne, pas de
    validation admin requise. Seule FACE est proposée depuis le 24/08."""
    __tablename__ = 'biometric_enrollments'

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey('users.id'), nullable=False, unique=True, index=True)
    method = Column(SQLEnum(BiometricMethod), nullable=False)
    face_descriptor = Column(Text, nullable=True)       # JSON: liste de 128 floats (face-api.js), NULL si webauthn
    photo_s3_key = Column(String(255), nullable=True)   # photo de référence, NULL si webauthn
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    user = relationship('User', foreign_keys=[user_id])

    def to_dict(self):
        return {
            'id': self.id,
            'user_id': self.user_id,
            'method': self.method.value,
            'has_photo': bool(self.photo_s3_key),
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'updated_at': self.updated_at.isoformat() if self.updated_at else None,
        }


class WebauthnCredential(Base):
    """Historique de l'authentification WebAuthn, retirée le 24/08 (aucun
    endpoint applicatif n'écrit plus dans cette table). Conservée pour ne
    pas perdre les lignes déjà en base plutôt que de faire une migration
    destructive pour une fonctionnalité désactivée."""
    __tablename__ = 'webauthn_credentials'

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey('users.id'), nullable=False, index=True)
    credential_id = Column(String(255), nullable=False, unique=True)
    public_key = Column(Text, nullable=False)            # clé publique COSE, encodée base64url
    sign_count = Column(Integer, default=0)
    device_label = Column(String(100), nullable=True)
    transports = Column(String(100), nullable=True)      # JSON: ex. ["internal"]
    created_at = Column(DateTime, default=datetime.utcnow)
    last_used_at = Column(DateTime, nullable=True)

    user = relationship('User', foreign_keys=[user_id])

    def to_dict(self):
        return {
            'id': self.id,
            'credential_id': self.credential_id,
            'device_label': self.device_label,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'last_used_at': self.last_used_at.isoformat() if self.last_used_at else None,
        }


class ExamActivityLog(Base):
    """Log d'activité pendant l'examen (surveillance)"""
    __tablename__ = 'exam_activity_logs'
    
    id = Column(Integer, primary_key=True)
    attempt_id = Column(Integer, ForeignKey('exam_attempts.id'), nullable=False, index=True)
    # Audit de montée en charge (29/08) : filtré/agrégé en permanence en
    # combinaison avec attempt_id (rapports d'incidents, comptage par type)
    # sans être lui-même indexé.
    event_type = Column(String(50), nullable=False, index=True)
    event_data = Column(Text)
    timestamp  = Column(DateTime, default=datetime.utcnow, index=True)

    attempt = relationship('ExamAttempt', back_populates='activity_logs')
    
    def to_dict(self):
        return {
            'id': self.id,
            'attempt_id': self.attempt_id,
            'event_type': self.event_type,
            'event_data': self.event_data,
            'timestamp': self.timestamp.isoformat() if self.timestamp else None
        }

class IncidentDismissal(Base):
    """Item du flux « Notifications d'Incidents » (professeur) masqué/supprimé.
    Ce flux (/api/professor/recent_incidents) n'est jamais stocké tel quel — il
    est recalculé à chaque requête à partir d'ExamActivityLog/ECAssignment ;
    seule cette table de suppressions par utilisateur persiste, pour filtrer
    les items déjà vus (individuellement ou via « Tout marquer comme lu »)."""
    __tablename__ = 'incident_dismissals'

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey('users.id'), nullable=False)
    item_id = Column(String(64), nullable=False)
    dismissed_at = Column(DateTime, default=datetime.utcnow)

    __table_args__ = (UniqueConstraint('user_id', 'item_id', name='unique_user_incident_dismissal'),)

    user = relationship('User')


class GradeTranscript(Base):
    """Relevé de notes d'un étudiant — validation par UE (logique LMD)"""
    __tablename__ = 'grade_transcripts'

    id = Column(Integer, primary_key=True)
    student_id = Column(Integer, ForeignKey('users.id'), nullable=False)
    semester_id = Column(Integer, ForeignKey('semesters.id'), nullable=False)

    # Calculs automatiques
    total_credits = Column(Integer, default=0)
    obtained_credits = Column(Integer, default=0)
    gpa = Column(Float)  # Moyenne générale semestrielle pondérée par crédits UE
    ue_details = Column(Text, nullable=True)  # JSON — détail par UE (logique LMD)

    generated_at = Column(DateTime, default=datetime.utcnow)
    generated_by_id = Column(Integer, ForeignKey('users.id'))
    # #29 — publication contrôlée avant délibération
    is_published = Column(Boolean, default=False)

    student = relationship('User', foreign_keys=[student_id])
    semester = relationship('Semester')
    generator = relationship('User', foreign_keys=[generated_by_id])

    def to_dict(self):
        ue_data = None
        if self.ue_details:
            try:
                ue_data = json.loads(self.ue_details)
            except Exception:
                ue_data = None
        return {
            'id': self.id,
            'student_id': self.student_id,
            'student_name': self.student.full_name if self.student else None,
            'semester_id': self.semester_id,
            'semester_name': self.semester.name if self.semester else None,
            'total_credits': self.total_credits,
            'obtained_credits': self.obtained_credits,
            'gpa': self.gpa,
            'validated': (self.gpa >= 10) if self.gpa is not None else False,
            'ue_details': ue_data,
            'generated_at': self.generated_at.isoformat() if self.generated_at else None
        }

class ExamStaffMessage(Base):
    """Messagerie du PERSONNEL d'un examen (14/11/2026 : enseignant, responsable d'examen, administrateur, superviseur ↔ surveillants).
    Temps réel par sondage de la page de surveillance + notification. `recipient_id` NULL = toute l'équipe de l'examen."""
    __tablename__ = 'exam_staff_messages'

    id = Column(Integer, primary_key=True)
    exam_id = Column(Integer, ForeignKey('online_exams.id', ondelete='CASCADE'), nullable=False, index=True)
    sender_id = Column(Integer, ForeignKey('users.id'), nullable=False)
    recipient_id = Column(Integer, ForeignKey('users.id'), nullable=True, index=True)
    body = Column(Text, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, index=True)


class ExamProctor(Base):
    """Surveillant affecté à un examen par l'enseignant"""
    __tablename__ = 'exam_proctors'

    id = Column(Integer, primary_key=True)
    exam_id = Column(Integer, ForeignKey('online_exams.id'), nullable=False)
    # Audit de montée en charge (29/08) : la contrainte unique (exam_id,
    # proctor_id) ne sert à rien pour un lookup sur proctor_id seul.
    proctor_id = Column(Integer, ForeignKey('users.id'), nullable=False, index=True)
    assigned_by_id = Column(Integer, ForeignKey('users.id'), nullable=False)
    assigned_at = Column(DateTime, default=datetime.utcnow)

    __table_args__ = (UniqueConstraint('exam_id', 'proctor_id', name='unique_exam_proctor'),)

    exam = relationship('OnlineExam', back_populates='proctors')
    proctor = relationship('User', foreign_keys=[proctor_id])
    assigned_by = relationship('User', foreign_keys=[assigned_by_id])

    def to_dict(self):
        return {
            'id': self.id,
            'exam_id': self.exam_id,
            'proctor_id': self.proctor_id,
            'proctor_name': self.proctor.full_name if self.proctor else None,
            'proctor_email': self.proctor.email if self.proctor else None,
            'assigned_by': self.assigned_by.full_name if self.assigned_by else None,
            'assigned_at': self.assigned_at.isoformat() if self.assigned_at else None,
        }


class ProctorGroup(Base):
    """Groupe nommé de surveillants, rattachable à un ou plusieurs EC. Quand un
    examen est créé/activé pour un EC ayant un groupe rattaché, tous les membres
    du groupe sont automatiquement ajoutés comme ExamProctor sur cet examen."""
    __tablename__ = 'proctor_groups'

    id = Column(Integer, primary_key=True)
    name = Column(String(150), nullable=False)
    created_by_id = Column(Integer, ForeignKey('users.id'), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    # Niveau de vigilance exigé des surveillants de ce groupe pour être
    # considérés "actifs et engagés" côté superviseur — pas juste "onglet
    # ouvert" (voir get_vigilance_level/proctor_heartbeat dans proctoring_routes.py) :
    #   A = interaction récente (souris/clavier) + onglet visible et au premier plan
    #   B = A + a effectivement consulté un flux étudiant récemment
    #   C = B + vérification périodique de présence par la caméra du surveillant
    #       (juste un booléen visage détecté oui/non, aucune image transmise/stockée)
    vigilance_level = Column(String(1), default='A')
    # Repos minimum (minutes) entre deux examens surveillés par ce groupe —
    # en dessous, le rattachement est refusé (services/proctor_service.py).
    min_gap_minutes = Column(Integer, default=30, nullable=False, server_default='30')

    created_by = relationship('User', foreign_keys=[created_by_id])
    members = relationship('ProctorGroupMember', back_populates='group', cascade='all, delete-orphan')
    ecs = relationship('ProctorGroupEC', back_populates='group', cascade='all, delete-orphan')
    supervisors = relationship('ProctorGroupSupervisor', back_populates='group', cascade='all, delete-orphan')
    exams = relationship('ProctorGroupExam', back_populates='group', cascade='all, delete-orphan')

    def to_dict(self):
        return {
            'id': self.id,
            'name': self.name,
            'created_by': self.created_by.full_name if self.created_by else None,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'members': [m.to_dict() for m in self.members],
            'ec_ids': [ge.ec_id for ge in self.ecs],
            'exam_ids': [ge.exam_id for ge in self.exams],
            'supervisors': [s.to_dict() for s in self.supervisors],
            'vigilance_level': self.vigilance_level or 'A',
            'min_gap_minutes': self.min_gap_minutes if self.min_gap_minutes is not None else 30,
        }


class ProctorGroupSupervisor(Base):
    """Rattachement d'un superviseur à un groupe de surveillants (plusieurs
    superviseurs possibles par groupe, symétrique à ProctorGroupMember)."""
    __tablename__ = 'proctor_group_supervisors'

    id = Column(Integer, primary_key=True)
    group_id = Column(Integer, ForeignKey('proctor_groups.id'), nullable=False)
    supervisor_id = Column(Integer, ForeignKey('users.id'), nullable=False)
    added_at = Column(DateTime, default=datetime.utcnow)

    __table_args__ = (UniqueConstraint('group_id', 'supervisor_id', name='unique_group_supervisor'),)

    group = relationship('ProctorGroup', back_populates='supervisors')
    supervisor = relationship('User')

    def to_dict(self):
        return {
            'id': self.id,
            'supervisor_id': self.supervisor_id,
            'supervisor_name': self.supervisor.full_name if self.supervisor else None,
            'supervisor_email': self.supervisor.email if self.supervisor else None,
        }


class ProctorGroupMember(Base):
    __tablename__ = 'proctor_group_members'

    id = Column(Integer, primary_key=True)
    group_id = Column(Integer, ForeignKey('proctor_groups.id'), nullable=False)
    proctor_id = Column(Integer, ForeignKey('users.id'), nullable=False)
    added_at = Column(DateTime, default=datetime.utcnow)

    __table_args__ = (UniqueConstraint('group_id', 'proctor_id', name='unique_group_proctor'),)

    group = relationship('ProctorGroup', back_populates='members')
    proctor = relationship('User')

    def to_dict(self):
        return {
            'id': self.id,
            'proctor_id': self.proctor_id,
            'proctor_name': self.proctor.full_name if self.proctor else None,
            'proctor_email': self.proctor.email if self.proctor else None,
            'proctor_last_login': self.proctor.last_login.isoformat() if self.proctor and self.proctor.last_login else None,
        }


class ProctorGroupEC(Base):
    """Rattachement d'un groupe de surveillants à un EC."""
    __tablename__ = 'proctor_group_ecs'

    id = Column(Integer, primary_key=True)
    group_id = Column(Integer, ForeignKey('proctor_groups.id'), nullable=False)
    ec_id = Column(Integer, ForeignKey('ecs.id'), nullable=False)

    __table_args__ = (UniqueConstraint('group_id', 'ec_id', name='unique_group_ec'),)

    group = relationship('ProctorGroup', back_populates='ecs')
    ec = relationship('EC')


class ProctorGroupExam(Base):
    """Rattachement d'un groupe à un examen précis, en plus des examens de ses
    EC : un même groupe enchaîne ainsi plusieurs examens d'une journée
    (7h, 11h, 14h…), même sur des EC différents. Les chevauchements sont
    refusés (services/proctor_service.py, group_conflicts)."""
    __tablename__ = 'proctor_group_exams'

    id = Column(Integer, primary_key=True)
    group_id = Column(Integer, ForeignKey('proctor_groups.id', ondelete='CASCADE'), nullable=False, index=True)
    exam_id = Column(Integer, ForeignKey('online_exams.id', ondelete='CASCADE'), nullable=False, index=True)
    added_at = Column(DateTime, default=datetime.utcnow)

    __table_args__ = (UniqueConstraint('group_id', 'exam_id', name='unique_group_exam'),)

    group = relationship('ProctorGroup', back_populates='exams')
    exam = relationship('OnlineExam')


class ProctorAssignment(Base):
    """Affectation d'un étudiant à un surveillant.
    Pré-affectation (avant l'examen) : student_id défini, attempt_id NULL.
    Liaison automatique quand l'étudiant démarre : attempt_id mis à jour."""
    __tablename__ = 'proctor_assignments'

    id = Column(Integer, primary_key=True)
    exam_id = Column(Integer, ForeignKey('online_exams.id'), nullable=False)
    # Audit de montée en charge (29/08) : filtré sur proctor_id seul en
    # permanence (rafraîchissement du dashboard surveillant) et sur
    # attempt_id/student_id via des OR (résolution d'affectation pendant
    # l'examen) — la contrainte unique (exam_id, student_id) ne couvre
    # aucun de ces deux patterns de lookup, d'où un scan complet de table
    # à chaque appel.
    proctor_id = Column(Integer, ForeignKey('users.id'), nullable=False, index=True)
    student_id = Column(Integer, ForeignKey('users.id'), nullable=True)
    attempt_id = Column(Integer, ForeignKey('exam_attempts.id'), nullable=True, index=True)
    assigned_at = Column(DateTime, default=datetime.utcnow)

    __table_args__ = (UniqueConstraint('exam_id', 'student_id', name='unique_exam_student_proctor'),)

    exam = relationship('OnlineExam')
    proctor = relationship('User', foreign_keys=[proctor_id])
    student = relationship('User', foreign_keys=[student_id])
    attempt = relationship('ExamAttempt', back_populates='proctor_assignment', foreign_keys=[attempt_id])

    def to_dict(self):
        return {
            'id': self.id,
            'exam_id': self.exam_id,
            'proctor_id': self.proctor_id,
            'student_id': self.student_id,
            'attempt_id': self.attempt_id,
        }


class ExamWave(Base):
    """Vague d'un examen : un même examen (même sujet, mêmes règles) passé par
    groupes d'étudiants à des créneaux différents, pour étaler la charge réseau.

    La fenêtre de l'examen (start_time/end_time) reste l'enveloppe qui couvre
    toutes les vagues : surveillance, planning des groupes et calendrier Moodle
    continuent de la lire telle quelle. Seul l'accès de l'étudiant (début, fin,
    échéance de sa tentative) se règle sur sa vague."""
    __tablename__ = 'exam_waves'

    id = Column(Integer, primary_key=True)
    exam_id = Column(Integer, ForeignKey('online_exams.id', ondelete='CASCADE'), nullable=False, index=True)
    position = Column(Integer, nullable=False, default=1)
    name = Column(String(80), nullable=False)
    start_time = Column(DateTime, nullable=False)
    end_time = Column(DateTime, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    students = relationship('ExamWaveStudent', back_populates='wave', cascade='all, delete-orphan')


class ExamWaveStudent(Base):
    """Rattachement d'un étudiant à une vague (un seul par examen)."""
    __tablename__ = 'exam_wave_students'

    id = Column(Integer, primary_key=True)
    wave_id = Column(Integer, ForeignKey('exam_waves.id', ondelete='CASCADE'), nullable=False, index=True)
    exam_id = Column(Integer, ForeignKey('online_exams.id', ondelete='CASCADE'), nullable=False)
    student_id = Column(Integer, ForeignKey('users.id'), nullable=False, index=True)

    __table_args__ = (UniqueConstraint('exam_id', 'student_id', name='unique_exam_wave_student'),)

    wave = relationship('ExamWave', back_populates='students')
    student = relationship('User', foreign_keys=[student_id])


class ExamMakeupStudent(Base):
    """Étudiant admis à une session de rattrapage (examen à part, voir services/exam_makeup.py). Sans rapport avec les vagues."""
    __tablename__ = 'exam_makeup_students'

    id = Column(Integer, primary_key=True)
    exam_id = Column(Integer, ForeignKey('online_exams.id', ondelete='CASCADE'), nullable=False, index=True)
    student_id = Column(Integer, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    added_by_id = Column(Integer, ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    added_at = Column(DateTime, default=datetime.utcnow)

    __table_args__ = (UniqueConstraint('exam_id', 'student_id', name='unique_exam_makeup_student'),)

    student = relationship('User', foreign_keys=[student_id])


class StaffAuditLog(Base):
    """Journal d'activité des comptes à privilèges (administrateurs et responsables d'examen) : qui a fait
    quoi, quand, d'où. Alimenté automatiquement pour chaque requête de ces comptes (services/audit.py) ;
    consultable uniquement par le compte « propriétaire » (routes/audit.py). Ajout seul : aucune route ne
    modifie ni ne supprime ces lignes."""
    __tablename__ = 'staff_audit_log'

    id           = Column(Integer, primary_key=True)
    created_at   = Column(DateTime, default=datetime.utcnow, index=True)
    user_id      = Column(Integer, index=True)           # pas de clé étrangère : la trace survit à la suppression du compte
    user_name    = Column(String(150))
    user_email   = Column(String(200))
    role         = Column(String(30))
    kind         = Column(String(20), index=True)        # create | update | delete | read | login | login_failed | logout | other
    method       = Column(String(8))
    path         = Column(String(400))
    rule         = Column(String(200))
    status_code  = Column(Integer)
    label        = Column(String(300))                   # « Activation de l'examen »
    target_type  = Column(String(30))                    # exam | subject | user | attempt | ...
    target_id    = Column(Integer)
    target_label = Column(String(300))                   # titre/nom au moment de l'action (survit à la suppression)
    ip           = Column(String(64))
    user_agent   = Column(String(300))
    details      = Column(Text)                          # JSON : champs envoyés (sans secrets)

    __table_args__ = (Index('ix_staff_audit_user_time', 'user_id', 'created_at'),)


class PlatformFeedback(Base):
    """Message d'un utilisateur à l'équipe de la plateforme (suggestion, demande d'amélioration, problème, question).
    Reçu par les administrateurs (boîte de réception : routes/feedback.py) ; la réponse est visible de l'auteur."""
    __tablename__ = 'platform_feedback'

    id           = Column(Integer, primary_key=True)
    created_at   = Column(DateTime, default=datetime.utcnow, index=True)
    user_id      = Column(Integer, ForeignKey('users.id', ondelete='SET NULL'), index=True, nullable=True)
    name         = Column(String(150), nullable=False)       # copie du nom/e-mail/rôle au moment de l'envoi : le message reste lisible si le compte change
    email        = Column(String(200))
    role         = Column(String(30))
    category     = Column(String(20), nullable=False, default='suggestion', index=True)   # suggestion | demande | probleme | autre
    subject      = Column(String(200))
    message      = Column(Text, nullable=False)
    page         = Column(String(300))                       # page d'où le message a été écrit (aide au traitement)
    status       = Column(String(20), nullable=False, default='new', index=True)          # new | in_progress | done | declined
    read_at      = Column(DateTime)                          # première ouverture par un administrateur
    response     = Column(Text)
    responded_by = Column(Integer, ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    responded_at = Column(DateTime)

    def to_dict(self, admin=False):
        d = {
            'id': self.id, 'created_at': self.created_at.isoformat() + 'Z' if self.created_at else None,
            'category': self.category, 'subject': self.subject, 'message': self.message,
            'status': self.status, 'response': self.response,
            'responded_at': self.responded_at.isoformat() + 'Z' if self.responded_at else None,
        }
        if admin:
            d.update({'user_id': self.user_id, 'name': self.name, 'email': self.email, 'role': self.role, 'page': self.page,
                      'read': bool(self.read_at)})
        return d


class StaffAuditViewer(Base):
    """Personnes à qui le propriétaire a donné accès au journal d'activité (services/audit.py)."""
    __tablename__ = 'staff_audit_viewers'

    id              = Column(Integer, primary_key=True)
    user_id         = Column(Integer, nullable=False, unique=True, index=True)
    granted_by_id   = Column(Integer)
    granted_by_name = Column(String(150))
    granted_at      = Column(DateTime, default=datetime.utcnow)


class TokenBlocklist(Base):
    """Refresh tokens révoqués (déconnexion, rotation, compromission)."""
    __tablename__ = 'token_blocklist'
    id         = Column(Integer, primary_key=True)
    token_hash = Column(String(64), unique=True, nullable=False, index=True)
    user_id    = Column(Integer, ForeignKey('users.id'), nullable=False)
    revoked_at = Column(DateTime(timezone=True),
                        default=lambda: datetime.now(timezone.utc))
    expires_at = Column(DateTime(timezone=True), nullable=False)

    @staticmethod
    def hash(token: str) -> str:
        import hashlib
        return hashlib.sha256(token.encode()).hexdigest()


class ApiClient(Base):
    """Clé API pour l'intégration externe (ENT UNCHK, etc.) — distincte des
    comptes utilisateurs : identifie une APPLICATION appelante, pas une
    personne. Portée sur /api/external/<role>/* uniquement (voir routes/external/)."""
    __tablename__ = 'api_clients'
    id                  = Column(Integer, primary_key=True)
    name                = Column(String(120), nullable=False)
    key_hash            = Column(String(255), nullable=False)
    key_prefix          = Column(String(12), nullable=False, index=True)
    allowed_roles       = Column(Text, nullable=True)  # JSON list, ex. '["professor","student"]'
    is_active           = Column(Boolean, default=True)
    created_at          = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    created_by_admin_id = Column(Integer, ForeignKey('users.id'), nullable=True)
    last_used_at        = Column(DateTime(timezone=True), nullable=True)
    revoked_at          = Column(DateTime(timezone=True), nullable=True)

    def to_dict(self):
        return {
            'id': self.id,
            'name': self.name,
            'key_prefix': self.key_prefix,
            'allowed_roles': json.loads(self.allowed_roles) if self.allowed_roles else [],
            'is_active': self.is_active,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'last_used_at': self.last_used_at.isoformat() if self.last_used_at else None,
            'revoked_at': self.revoked_at.isoformat() if self.revoked_at else None,
        }


class MoodleExamEvent(Base):
    """Événement du calendrier Moodle publié pour un examen CEI (phase 4) :
    un par examen, dans le cours Moodle de l'EC du sujet. exam_id n'est pas
    une clé étrangère : la ligne doit survivre à la suppression de l'examen,
    le temps de retirer l'événement côté Moodle."""
    __tablename__ = 'moodle_exam_events'
    id               = Column(Integer, primary_key=True)
    exam_id          = Column(Integer, nullable=False, unique=True, index=True)
    instance_id      = Column(Integer, ForeignKey('moodle_instances.id', ondelete='SET NULL'), nullable=True)
    moodle_course_id = Column(Integer, nullable=True)
    moodle_event_id  = Column(Integer, nullable=True)
    signature        = Column(String(64), nullable=True)   # empreinte titre+horaire publiés
    synced_at        = Column(DateTime(timezone=True), nullable=True)
    last_error       = Column(Text, nullable=True)


class MoodleInstance(Base):
    """Plateforme Moodle UNCHK synchronisée avec CEI — ajoutée par l'admin
    depuis la page Moodle, sans changement de code (une par plateforme :
    Promo13 SEJA en préprod, les 3 Moodle de production ensuite). Le token
    n'est jamais stocké en clair ni renvoyé par l'API : chiffré (Fernet,
    clé dérivée de SECRET_KEY, voir services/moodle_sync.py), seuls ses 4
    derniers caractères sont exposés pour l'identifier à l'écran."""
    __tablename__ = 'moodle_instances'
    id                  = Column(Integer, primary_key=True)
    name                = Column(String(120), nullable=False)
    base_url            = Column(String(255), nullable=False, unique=True)
    token_encrypted     = Column(Text, nullable=False)
    token_last4         = Column(String(4), nullable=False)
    pole_id             = Column(Integer, ForeignKey('poles.id', ondelete='SET NULL'), nullable=True)
    is_active           = Column(Boolean, default=True)
    last_check_at       = Column(DateTime(timezone=True), nullable=True)
    last_check_ok       = Column(Boolean, nullable=True)
    last_check_info     = Column(Text, nullable=True)  # JSON du dernier diagnostic
    created_at          = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at          = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc),
                                 onupdate=lambda: datetime.now(timezone.utc))
    created_by_admin_id = Column(Integer, ForeignKey('users.id'), nullable=True)
    # LTI 1.3 (phase 6) — valeurs affichées par Moodle après l'enregistrement
    # de CEI comme outil externe. L'émetteur (issuer) est base_url.
    lti_client_id       = Column(String(255), nullable=True)
    lti_deployment_id   = Column(String(255), nullable=True)
    lti_type_id         = Column(Integer, nullable=True)   # id de l'outil dans Moodle (typeid=…)
    # Webhook : Moodle prévient CEI de chaque changement (secret propre à la plateforme).
    webhook_secret      = Column(String(64), nullable=True)
    webhook_last_at     = Column(DateTime(timezone=True), nullable=True)
    # Synchronisation automatique (webhook + filet de sécurité programmé).
    auto_sync_enabled   = Column(Boolean, default=False)
    auto_sync_last_at   = Column(DateTime(timezone=True), nullable=True)
    auto_sync_last_full_at = Column(DateTime(timezone=True), nullable=True)
    auto_sync_last_report  = Column(Text, nullable=True)   # JSON
    # Correspondance des rôles enseignants Moodle → CEI (JSON, voir
    # services/moodle_sync.role_map) ; NULL = règle par défaut, appliquée
    # automatiquement (aucun réglage côté admin).
    role_map            = Column(Text, nullable=True)

    pole = relationship('Pole')

    def to_dict(self):
        from services.moodle_sync import role_map
        return {
            'id': self.id,
            'name': self.name,
            'base_url': self.base_url,
            'token_hint': f'…{self.token_last4}',
            'role_map': role_map(self),
            'pole_id': self.pole_id,
            'pole_code': self.pole.code if self.pole else None,
            'is_active': self.is_active,
            'last_check_at': self.last_check_at.isoformat() if self.last_check_at else None,
            'last_check_ok': self.last_check_ok,
            'last_check': json.loads(self.last_check_info) if self.last_check_info else None,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'lti_client_id': self.lti_client_id,
            'lti_deployment_id': self.lti_deployment_id,
            'lti_type_id': self.lti_type_id,
            'lti_configured': bool(self.lti_client_id and self.lti_deployment_id),
            'webhook_configured': bool(self.webhook_secret),
            'webhook_last_at': self.webhook_last_at.isoformat() if self.webhook_last_at else None,
            'auto_sync_enabled': bool(self.auto_sync_enabled),
            'auto_sync_last_at': self.auto_sync_last_at.isoformat() if self.auto_sync_last_at else None,
            'auto_sync_last_full_at': self.auto_sync_last_full_at.isoformat() if self.auto_sync_last_full_at else None,
            'auto_sync_last_report': json.loads(self.auto_sync_last_report) if self.auto_sync_last_report else None,
        }


class RagEngine(Base):
    """Moteur RAG (RAGFlow) relié depuis la page « Moteur RAG ». Un seul en
    service à la fois (is_active) : changer de serveur = ajouter le nouveau
    puis le mettre en service. Clé API chiffrée (services/ragflow_client.py),
    jamais renvoyée — seuls ses 4 derniers caractères sont exposés."""
    __tablename__ = 'rag_engines'
    id                  = Column(Integer, primary_key=True)
    name                = Column(String(120), nullable=False)
    base_url            = Column(String(255), nullable=False, unique=True)
    api_key_encrypted   = Column(Text, nullable=False)
    api_key_last4       = Column(String(4), nullable=False)
    is_active           = Column(Boolean, default=False)
    last_check_at       = Column(DateTime(timezone=True), nullable=True)
    last_check_ok       = Column(Boolean, nullable=True)
    last_check_info     = Column(Text, nullable=True)  # JSON du dernier diagnostic
    created_at          = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at          = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc),
                                 onupdate=lambda: datetime.now(timezone.utc))
    created_by_admin_id = Column(Integer, ForeignKey('users.id'), nullable=True)
    # Indexation automatique des documents Moodle (service cei-moodle-sync).
    # Activable seulement après une première indexation réelle validée par
    # l'admin (simulation → rapport → indexation → automatique).
    auto_index          = Column(Boolean, default=False)
    first_index_at      = Column(DateTime(timezone=True), nullable=True)
    auto_index_last_at  = Column(DateTime(timezone=True), nullable=True)
    auto_index_report   = Column(Text, nullable=True)   # JSON du dernier passage

    def to_dict(self):
        return {
            'id': self.id,
            'name': self.name,
            'base_url': self.base_url,
            'key_hint': f'…{self.api_key_last4}',
            'is_active': bool(self.is_active),
            'auto_index': bool(self.auto_index),
            'first_index_at': self.first_index_at.isoformat() if self.first_index_at else None,
            'auto_index_last_at': self.auto_index_last_at.isoformat() if self.auto_index_last_at else None,
            'auto_index_report': json.loads(self.auto_index_report) if self.auto_index_report else None,
            'last_check_at': self.last_check_at.isoformat() if self.last_check_at else None,
            'last_check_ok': self.last_check_ok,
            'last_check': json.loads(self.last_check_info) if self.last_check_info else None,
            'created_at': self.created_at.isoformat() if self.created_at else None,
        }


class RagDataset(Base):
    """Base documentaire RAGFlow d'un EC, sur un moteur donné."""
    __tablename__ = 'rag_datasets'
    __table_args__ = (UniqueConstraint('engine_id', 'ec_id', name='uq_rag_dataset_engine_ec'),)
    id          = Column(Integer, primary_key=True)
    engine_id   = Column(Integer, ForeignKey('rag_engines.id', ondelete='CASCADE'), nullable=False, index=True)
    ec_id       = Column(Integer, ForeignKey('ecs.id', ondelete='CASCADE'), nullable=False, index=True)
    dataset_id  = Column(String(64), nullable=False)
    created_at  = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class RagDocument(Base):
    """Document de cours Moodle indexé dans RAGFlow. Identifié par son
    adresse Moodle (fileurl) ; timemodified/filesize détectent un fichier
    remplacé. status : indexing | ready | failed."""
    __tablename__ = 'rag_documents'
    __table_args__ = (UniqueConstraint('engine_id', 'ec_id', 'fileurl', name='uq_rag_document'),)
    id            = Column(Integer, primary_key=True)
    engine_id     = Column(Integer, ForeignKey('rag_engines.id', ondelete='CASCADE'), nullable=False, index=True)
    ec_id         = Column(Integer, ForeignKey('ecs.id', ondelete='CASCADE'), nullable=False, index=True)
    fileurl       = Column(String(1000), nullable=False)
    filename      = Column(String(500), nullable=False)
    title         = Column(String(500), nullable=True)
    section       = Column(String(500), nullable=True)
    module        = Column(String(500), nullable=True)
    timemodified  = Column(Integer, nullable=True)
    filesize      = Column(Integer, nullable=True)
    dataset_id    = Column(String(64), nullable=False)
    document_id   = Column(String(64), nullable=False)
    status        = Column(String(20), nullable=False, default='indexing')
    attempts      = Column(Integer, default=0)   # relances automatiques après une erreur passagère
    layout        = Column(String(20), nullable=False, default='Plain Text')
    chunks        = Column(Integer, default=0)
    error         = Column(Text, nullable=True)
    created_at    = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at    = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc),
                           onupdate=lambda: datetime.now(timezone.utc))

    def to_dict(self):
        return {'id': self.id, 'ec_id': self.ec_id, 'fileurl': self.fileurl, 'filename': self.filename,
                'title': self.title, 'module': self.module, 'status': self.status, 'chunks': self.chunks or 0,
                'error': self.error, 'updated_at': self.updated_at.isoformat() if self.updated_at else None}


class LtiLineItem(Base):
    """Colonne du carnet de notes Moodle créée par CEI (LTI AGS) pour un
    examen, dans le cours Moodle de son EC — une par examen, rattachée à
    l'outil CEI de la plateforme."""
    __tablename__ = 'lti_line_items'
    id               = Column(Integer, primary_key=True)
    exam_id          = Column(Integer, nullable=False, unique=True, index=True)
    instance_id      = Column(Integer, ForeignKey('moodle_instances.id', ondelete='CASCADE'), nullable=False)
    moodle_course_id = Column(Integer, nullable=False)
    lineitem_url     = Column(String(500), nullable=False)
    pushed_at        = Column(DateTime(timezone=True), nullable=True)
    pushed_count     = Column(Integer, default=0)
    last_error       = Column(Text, nullable=True)


class CameraLog(Base):
    """Logs de surveillance caméra pendant les examens"""
    __tablename__ = 'camera_logs'

    id = Column(Integer, primary_key=True)
    # Audit de montée en charge (29/08) : cette table est la plus volumineuse
    # de la plateforme (un snapshot par tick de caméra x chaque étudiant
    # pendant toute la durée de l'examen) et n'avait AUCUN index au-delà de
    # la clé primaire, alors qu'elle est filtrée sur attempt_id/event_type et
    # triée sur timestamp en permanence (rapports admin/surveillant) — chaque
    # requête dégénérait en scan complet de table.
    attempt_id = Column(Integer, ForeignKey('exam_attempts.id', ondelete='CASCADE'), nullable=False, index=True)
    timestamp = Column(DateTime, default=datetime.utcnow, index=True)
    face_detected = Column(Boolean)
    faces_count = Column(Integer)
    in_frame = Column(Boolean)
    violation_type = Column(String(50))
    violation_severity = Column(String(20))
    image_filename = Column(String(255))
    image_data = Column(Text)
    confidence_score = Column(Float)
    frame_analysis = Column(Text)
    event_type = Column(String(50), index=True)

    attempt = relationship('ExamAttempt', back_populates='camera_logs')

    def to_dict(self):
        # Ne pas résoudre d'URL présignée ici (appels réseau) — renvoyer la
        # clé/les données brutes. Les routes doivent appeler `get_snapshot_url`
        # après avoir fermé la session pour éviter de tenir une connexion DB
        # pendant des I/O externes.
        if self.image_filename and (
            self.image_filename.startswith('snapshots/') or self.image_filename.startswith('local:')
        ):
            image_filename = self.image_filename
            image_data = None
        else:
            image_filename = None
            image_data = self.image_data  # base64 legacy
        return {
            'id':             self.id,
            'attempt_id':     self.attempt_id,
            'timestamp':      self.timestamp.isoformat() if self.timestamp else None,
            'event_type':     self.event_type or self.violation_type,
            'face_detected':  self.face_detected,
            'faces_count':    self.faces_count,
            'image_filename': image_filename,
            'image_data':     image_data,
            'frame_analysis': self.frame_analysis,
            # Correctif (31/08) : colonne déjà écrite à la sauvegarde
            # (proctoring_routes.py, camera_snapshot) mais jamais renvoyée en
            # lecture — le personnel ne voyait jamais le niveau de confiance
            # réel d'une détection (ex. corroboration YOLO26n/EfficientDet).
            'confidence_score': self.confidence_score,
        }


# #4 — Banque de questions réutilisables
class QuestionBank(Base):
    """Question sauvegardée dans la banque pour réutilisation"""
    __tablename__ = 'question_bank'

    id = Column(Integer, primary_key=True)
    title = Column(String(300), nullable=False)
    content = Column(Text, nullable=False)       # texte complet de la question
    rubric = Column(Text)                        # barème / correction
    question_type = Column(String(30), default='open')  # open | qcm | qcm_multi | vf | subopen | appariement | code
    bloom_level = Column(String(50))             # Connaissance, Application, etc.
    ec_id = Column(Integer, ForeignKey('ecs.id'), nullable=True)
    created_by_id = Column(Integer, ForeignKey('users.id'), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    # Parité Moodle — tags libres (recherche transversale hors hiérarchie),
    # statut actif/masqué (retrait de la sélection sans suppression
    # définitive, préserve l'historique des sujets déjà assemblés), et date
    # de dernière modification (édition en place).
    tags = Column(String(500))  # CSV simple : "révision,difficile,2026"
    status = Column(String(10), default='active')  # active | hidden
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    ec = relationship('EC')
    creator = relationship('User', foreign_keys=[created_by_id])

    def to_dict(self):
        ec = self.ec
        ue = ec.ue if ec else None
        semester = ue.semester if ue else None
        formation = semester.formation if semester else None
        pole = formation.pole if formation else None
        return {
            'id': self.id,
            'title': self.title,
            'content': self.content,
            'rubric': self.rubric,
            'question_type': self.question_type,
            'bloom_level': self.bloom_level,
            'ec_id': self.ec_id,
            'ec_code': ec.code if ec else None,
            'ec_name': ec.name if ec else None,
            'ue_id': ue.id if ue else None,
            'ue_code': ue.code if ue else None,
            'ue_name': ue.name if ue else None,
            'semester_id': semester.id if semester else None,
            'semester_number': semester.number if semester else None,
            'formation_id': formation.id if formation else None,
            'formation_name': formation.name if formation else None,
            'formation_level': formation.level if formation else None,
            'pole_id': pole.id if pole else None,
            'pole_code': pole.code if pole else None,
            'pole_name': pole.name if pole else None,
            'created_by': self.creator.full_name if self.creator else None,
            'created_by_id': self.created_by_id,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'updated_at': self.updated_at.isoformat() if self.updated_at else None,
            'tags': [t.strip() for t in self.tags.split(',') if t.strip()] if self.tags else [],
            'status': self.status or 'active',
        }

# Configuration de la base de données
DATABASE_URL = os.getenv('DATABASE_URL')

if not DATABASE_URL:
    raise ValueError(
        "ERREUR: DATABASE_URL non défini dans .env!\n"
        "Créez un fichier .env avec:\n"
        "DATABASE_URL=postgresql://<user>:<password>@localhost:5432/<db_name>"
    )

print(f"Connexion à: {DATABASE_URL.split('@')[1] if '@' in DATABASE_URL else DATABASE_URL}")

# Total de connexions DB = (pool_size + max_overflow) × nombre de workers
# gunicorn (chaque worker est un processus séparé avec son propre pool — voir
# post_fork() dans gunicorn.conf.py). Ce nombre de workers dépend du serveur
# (GUNICORN_WORKERS dans le .env de chaque environnement) : ne pas fixer un
# nombre de workers en dur ici pour calculer le total, vérifier avec
# `ps -ef | grep gunicorn` sur le serveur concerné. Mesuré sur production
# (17 août 2026, load-testing) : pool_pre_ping n'ajoute qu'un coût marginal
# par rapport au vrai facteur limitant, qui est le CPU sous forte charge —
# voir DB_POOL_PRE_PING ci-dessous si une mesure différente est nécessaire.
engine = create_engine(
    DATABASE_URL,
    echo=False,
    pool_pre_ping=os.getenv('DB_POOL_PRE_PING', 'true').lower() != 'false',
    pool_recycle=1800,
    # Pool sizing: keep small per-worker pool to avoid exhausting Postgres
    # Can be tuned via env vars `DB_POOL_SIZE` and `DB_MAX_OVERFLOW`.
    pool_size=int(os.getenv('DB_POOL_SIZE', '2')),
    max_overflow=int(os.getenv('DB_MAX_OVERFLOW', '2')),
    pool_timeout=30,
    connect_args={'options': '-c timezone=UTC'},
)
SessionLocal = sessionmaker(bind=engine)

def get_session():
    return SessionLocal()

def init_db():
    Base.metadata.create_all(engine)
    # Migrations conditionnelles — exécutées uniquement si la colonne/contrainte n'existe pas déjà
    # statement_timeout=2s évite les blocages si la table est verrouillée par l'app active
    from sqlalchemy import text as _text
    _migrations = [
        ("SELECT 1 FROM information_schema.columns WHERE table_name='online_exams' AND column_name='enable_scratchpad'",
         "ALTER TABLE online_exams ADD COLUMN enable_scratchpad BOOLEAN DEFAULT FALSE"),
        ("SELECT 1 FROM information_schema.columns WHERE table_name='online_exams' AND column_name='results_published_at'",
         "ALTER TABLE online_exams ADD COLUMN results_published_at TIMESTAMP"),
        ("SELECT 1 FROM information_schema.columns WHERE table_name='online_exams' AND column_name='require_client'",
         "ALTER TABLE online_exams ADD COLUMN require_client BOOLEAN DEFAULT FALSE"),
        ("SELECT 1 FROM information_schema.columns WHERE table_name='online_exams' AND column_name='client_allowed_sites'",
         "ALTER TABLE online_exams ADD COLUMN client_allowed_sites TEXT"),
        ("SELECT 1 FROM information_schema.columns WHERE table_name='online_exams' AND column_name='client_allowed_apps'",
         "ALTER TABLE online_exams ADD COLUMN client_allowed_apps TEXT"),
        ("SELECT 1 FROM information_schema.columns WHERE table_name='online_exams' AND column_name='client_block_vm'",
         "ALTER TABLE online_exams ADD COLUMN client_block_vm BOOLEAN DEFAULT FALSE"),
        ("SELECT 1 FROM information_schema.columns WHERE table_name='online_exams' AND column_name='restrict_to_enrolled'",
         "ALTER TABLE online_exams ADD COLUMN restrict_to_enrolled BOOLEAN DEFAULT TRUE NOT NULL"),
        ("SELECT 1 FROM information_schema.columns WHERE table_name='online_exams' AND column_name='subject_validated_at'",
         "ALTER TABLE online_exams ADD COLUMN subject_validated_at TIMESTAMP"),
        ("SELECT 1 FROM information_schema.columns WHERE table_name='online_exams' AND column_name='subject_validated_by'",
         "ALTER TABLE online_exams ADD COLUMN subject_validated_by INTEGER"),
        # Moteur RAG : indexation automatique des documents Moodle
        ("SELECT 1 FROM information_schema.columns WHERE table_name='rag_engines' AND column_name='auto_index'",
         "ALTER TABLE rag_engines ADD COLUMN auto_index BOOLEAN DEFAULT FALSE"),
        ("SELECT 1 FROM information_schema.columns WHERE table_name='rag_engines' AND column_name='first_index_at'",
         "ALTER TABLE rag_engines ADD COLUMN first_index_at TIMESTAMP WITH TIME ZONE"),
        ("SELECT 1 FROM information_schema.columns WHERE table_name='rag_engines' AND column_name='auto_index_last_at'",
         "ALTER TABLE rag_engines ADD COLUMN auto_index_last_at TIMESTAMP WITH TIME ZONE"),
        ("SELECT 1 FROM information_schema.columns WHERE table_name='rag_engines' AND column_name='auto_index_report'",
         "ALTER TABLE rag_engines ADD COLUMN auto_index_report TEXT"),
        ("SELECT 1 FROM information_schema.columns WHERE table_name='ec_assignments' AND column_name='kind'",
         "ALTER TABLE ec_assignments ADD COLUMN kind VARCHAR(20)"),
        ("SELECT 1 FROM information_schema.columns WHERE table_name='moodle_instances' AND column_name='role_map'",
         "ALTER TABLE moodle_instances ADD COLUMN role_map TEXT"),
        ("SELECT 1 FROM information_schema.columns WHERE table_name='rag_documents' AND column_name='attempts'",
         "ALTER TABLE rag_documents ADD COLUMN attempts INTEGER DEFAULT 0"),
        # EC : détail du TPE (semi-dirigé / non dirigé)
        ("SELECT 1 FROM information_schema.columns WHERE table_name='ecs' AND column_name='tpe_semi_dirige'",
         "ALTER TABLE ecs ADD COLUMN tpe_semi_dirige INTEGER"),
        ("SELECT 1 FROM information_schema.columns WHERE table_name='ecs' AND column_name='tpe_non_dirige'",
         "ALTER TABLE ecs ADD COLUMN tpe_non_dirige INTEGER"),
        # EC : heures de projets (maquettes officielles)
        ("SELECT 1 FROM information_schema.columns WHERE table_name='ecs' AND column_name='projets'",
         "ALTER TABLE ecs ADD COLUMN projets INTEGER DEFAULT 0"),
        # Groupes de surveillance : repos minimum entre deux examens
        ("SELECT 1 FROM information_schema.columns WHERE table_name='proctor_groups' AND column_name='min_gap_minutes'",
         "ALTER TABLE proctor_groups ADD COLUMN min_gap_minutes INTEGER NOT NULL DEFAULT 30"),
        ("SELECT 1 FROM information_schema.columns WHERE table_name='proctor_assignments' AND column_name='student_id'",
         "ALTER TABLE proctor_assignments ADD COLUMN student_id INTEGER REFERENCES users(id)"),
        # #29 — publication des relevés de notes
        ("SELECT 1 FROM information_schema.columns WHERE table_name='grade_transcripts' AND column_name='is_published'",
         "ALTER TABLE grade_transcripts ADD COLUMN is_published BOOLEAN DEFAULT FALSE"),
        # #7 — image attachée au sujet
        ("SELECT 1 FROM information_schema.columns WHERE table_name='subjects' AND column_name='image_filename'",
         "ALTER TABLE subjects ADD COLUMN image_filename VARCHAR(255)"),
        # Correction ancrée dans le cours (06/11) — passages du cours gardés avec le sujet
        # 11/11/2026 — « participant » = a vu sa copie. Anciennes tentatives : vues si signal de présence (heartbeat, présent depuis
        # le 09/10/2026), réponse enregistrée, ou antérieures au heartbeat ; sinon jamais affichées.
        ("SELECT 1 FROM information_schema.columns WHERE table_name='exam_attempts' AND column_name='exam_seen_at'",
         "ALTER TABLE exam_attempts ADD COLUMN exam_seen_at TIMESTAMP; "
         "UPDATE exam_attempts SET exam_seen_at = COALESCE(last_seen_at, started_at, NOW() AT TIME ZONE 'UTC') "
         "WHERE last_seen_at IS NOT NULL OR started_at < TIMESTAMP '2026-10-09 10:00:00' "
         "OR (answers IS NOT NULL AND answers NOT IN ('', '{}', 'null'))"),
        # 12/11/2026 — rattrapage : session de rattrapage = examen à part rattaché à l'examen d'origine
        ("SELECT 1 FROM information_schema.columns WHERE table_name='online_exams' AND column_name='makeup_of_id'",
         "ALTER TABLE online_exams ADD COLUMN makeup_of_id INTEGER REFERENCES online_exams(id) ON DELETE SET NULL"),
        ("SELECT 1 FROM information_schema.columns WHERE table_name='subjects' AND column_name='rag_grounded'",
         "ALTER TABLE subjects ADD COLUMN rag_grounded BOOLEAN NOT NULL DEFAULT FALSE"),
        ("SELECT 1 FROM information_schema.columns WHERE table_name='subjects' AND column_name='rag_passages'",
         "ALTER TABLE subjects ADD COLUMN rag_passages TEXT"),
        # formation principale de l'étudiant
        ("SELECT 1 FROM information_schema.columns WHERE table_name='users' AND column_name='formation_id'",
         "ALTER TABLE users ADD COLUMN formation_id INTEGER REFERENCES formations(id) ON DELETE SET NULL"),
        # Phase 1 (25/09) — origine des comptes créés automatiquement depuis Moodle
        ("SELECT 1 FROM information_schema.columns WHERE table_name='moodle_instances' AND column_name='webhook_secret'",
         "ALTER TABLE moodle_instances ADD COLUMN webhook_secret VARCHAR(64)"),
        ("SELECT 1 FROM information_schema.columns WHERE table_name='moodle_instances' AND column_name='webhook_last_at'",
         "ALTER TABLE moodle_instances ADD COLUMN webhook_last_at TIMESTAMP WITH TIME ZONE"),
        ("SELECT 1 FROM information_schema.columns WHERE table_name='moodle_instances' AND column_name='auto_sync_enabled'",
         "ALTER TABLE moodle_instances ADD COLUMN auto_sync_enabled BOOLEAN DEFAULT FALSE"),
        ("SELECT 1 FROM information_schema.columns WHERE table_name='moodle_instances' AND column_name='auto_sync_last_at'",
         "ALTER TABLE moodle_instances ADD COLUMN auto_sync_last_at TIMESTAMP WITH TIME ZONE"),
        ("SELECT 1 FROM information_schema.columns WHERE table_name='moodle_instances' AND column_name='auto_sync_last_full_at'",
         "ALTER TABLE moodle_instances ADD COLUMN auto_sync_last_full_at TIMESTAMP WITH TIME ZONE"),
        ("SELECT 1 FROM information_schema.columns WHERE table_name='moodle_instances' AND column_name='auto_sync_last_report'",
         "ALTER TABLE moodle_instances ADD COLUMN auto_sync_last_report TEXT"),
        ("SELECT 1 FROM information_schema.columns WHERE table_name='ec_assignments' AND column_name='source'",
         "ALTER TABLE ec_assignments ADD COLUMN source VARCHAR(20)"),
        ("SELECT 1 FROM information_schema.columns WHERE table_name='student_ue_enrollments' AND column_name='source'",
         "ALTER TABLE student_ue_enrollments ADD COLUMN source VARCHAR(20)"),
        # Marquage unique (une seule fois : dès qu'un lien porte une source, on
        # n'y revient plus) des liens créés par les synchronisations Moodle
        # antérieures à la colonne source : ceux des comptes créés depuis Moodle.
        ("SELECT 1 FROM student_ue_enrollments WHERE source IS NOT NULL LIMIT 1",
         "UPDATE student_ue_enrollments SET source='moodle' WHERE source IS NULL AND student_id IN "
         "(SELECT id FROM users WHERE created_via IN ('moodle_sso','moodle_sync'))"),
        ("SELECT 1 FROM ec_assignments WHERE source IS NOT NULL LIMIT 1",
         "UPDATE ec_assignments SET source='moodle' WHERE source IS NULL AND professor_id IN "
         "(SELECT id FROM users WHERE created_via IN ('moodle_sso','moodle_sync'))"),
        ("SELECT 1 FROM information_schema.columns WHERE table_name='moodle_instances' AND column_name='lti_client_id'",
         "ALTER TABLE moodle_instances ADD COLUMN lti_client_id VARCHAR(255)"),
        ("SELECT 1 FROM information_schema.columns WHERE table_name='moodle_instances' AND column_name='lti_deployment_id'",
         "ALTER TABLE moodle_instances ADD COLUMN lti_deployment_id VARCHAR(255)"),
        ("SELECT 1 FROM information_schema.columns WHERE table_name='moodle_instances' AND column_name='lti_type_id'",
         "ALTER TABLE moodle_instances ADD COLUMN lti_type_id INTEGER"),
        ("SELECT 1 FROM information_schema.columns WHERE table_name='users' AND column_name='created_via'",
         "ALTER TABLE users ADD COLUMN created_via VARCHAR(30)"),
        # Structure créée depuis Moodle (26/09) — valeurs à confirmer + lien catégorie
        ("SELECT 1 FROM information_schema.columns WHERE table_name='ues' AND column_name='values_confirmed'",
         "ALTER TABLE ues ADD COLUMN values_confirmed BOOLEAN DEFAULT TRUE"),
        ("SELECT 1 FROM information_schema.columns WHERE table_name='ues' AND column_name='moodle_instance_id'",
         "ALTER TABLE ues ADD COLUMN moodle_instance_id INTEGER REFERENCES moodle_instances(id) ON DELETE SET NULL"),
        ("SELECT 1 FROM information_schema.columns WHERE table_name='ues' AND column_name='moodle_category_id'",
         "ALTER TABLE ues ADD COLUMN moodle_category_id INTEGER"),
        ("SELECT 1 FROM information_schema.columns WHERE table_name='ecs' AND column_name='values_confirmed'",
         "ALTER TABLE ecs ADD COLUMN values_confirmed BOOLEAN DEFAULT TRUE"),
        # EC : heures décimales (demi-heures des maquettes officielles)
        ("SELECT 1 FROM information_schema.columns WHERE table_name='ecs' AND column_name='cm' AND data_type='double precision'",
         "ALTER TABLE ecs ALTER COLUMN cm TYPE DOUBLE PRECISION USING cm::double precision"),
        ("SELECT 1 FROM information_schema.columns WHERE table_name='ecs' AND column_name='td' AND data_type='double precision'",
         "ALTER TABLE ecs ALTER COLUMN td TYPE DOUBLE PRECISION USING td::double precision"),
        ("SELECT 1 FROM information_schema.columns WHERE table_name='ecs' AND column_name='tp' AND data_type='double precision'",
         "ALTER TABLE ecs ALTER COLUMN tp TYPE DOUBLE PRECISION USING tp::double precision"),
        ("SELECT 1 FROM information_schema.columns WHERE table_name='ecs' AND column_name='tpe' AND data_type='double precision'",
         "ALTER TABLE ecs ALTER COLUMN tpe TYPE DOUBLE PRECISION USING tpe::double precision"),
        ("SELECT 1 FROM information_schema.columns WHERE table_name='ecs' AND column_name='tpe_semi_dirige' AND data_type='double precision'",
         "ALTER TABLE ecs ALTER COLUMN tpe_semi_dirige TYPE DOUBLE PRECISION USING tpe_semi_dirige::double precision"),
        ("SELECT 1 FROM information_schema.columns WHERE table_name='ecs' AND column_name='tpe_non_dirige' AND data_type='double precision'",
         "ALTER TABLE ecs ALTER COLUMN tpe_non_dirige TYPE DOUBLE PRECISION USING tpe_non_dirige::double precision"),
        ("SELECT 1 FROM information_schema.columns WHERE table_name='ecs' AND column_name='projets' AND data_type='double precision'",
         "ALTER TABLE ecs ALTER COLUMN projets TYPE DOUBLE PRECISION USING projets::double precision"),
        ("SELECT 1 FROM information_schema.columns WHERE table_name='ecs' AND column_name='vht' AND data_type='double precision'",
         "ALTER TABLE ecs ALTER COLUMN vht TYPE DOUBLE PRECISION USING vht::double precision"),
    ]
    with engine.connect() as _conn:
        # Timeout court pour éviter le blocage au démarrage si l'app tourne déjà
        try: _conn.execute(_text("SET LOCAL statement_timeout = '2000'"))
        except: pass
        for _check_sql, _alter_sql in _migrations:
            try:
                result = _conn.execute(_text(_check_sql))
                if not result.fetchone():  # Colonne absente → appliquer la migration
                    _conn.execute(_text(_alter_sql))
                    _conn.commit()
            except Exception:
                _conn.rollback()
        # Migrations non-bloquantes (idempotentes)
        _safe_migrations = [
            "ALTER TABLE proctor_assignments ALTER COLUMN attempt_id DROP NOT NULL",
            "ALTER TABLE proctor_assignments DROP CONSTRAINT IF EXISTS unique_attempt_proctor",
            # Audit de performance (2026-09-08) : comptage d'inscrits par UE
            # (routes/exams.py, routes/formations.py) filtrait sans index utile
            "CREATE INDEX IF NOT EXISTS ix_student_ue_enrollments_ue_id ON student_ue_enrollments (ue_id)",
            # Charge 10 000 étudiants (2026-11-19) : interrogations des messages/appels de l'étudiant (copie + type d'événement) ; voir scripts/ajouter_index_charge.py
            'CREATE INDEX IF NOT EXISTS ix_exam_activity_logs_attempt_type_ts ON exam_activity_logs (attempt_id, event_type, "timestamp")',
        ]
        # 19/11/2026 — une migration « idempotente » (ALTER TABLE …, DROP CONSTRAINT IF EXISTS, CREATE INDEX IF NOT EXISTS) PREND quand même son verrou sur la table, même quand
        # il n'y a rien à changer : ALTER TABLE = verrou EXCLUSIF, qui attend la fin de toutes les transactions en cours et met en file d'attente TOUTES les lectures et écritures
        # suivantes. Chaque `import app` (démarrage, script, outil de contrôle) l'exécutait : mesuré en production à 10 000 étudiants, 72 requêtes bloquées derrière un ALTER TABLE
        # proctor_assignments. On vérifie donc d'abord (lecture seule, sans verrou gênant) si l'opération est nécessaire.
        import re as _re

        def _migration_needed(_sql):
            try:
                m = _re.search(r'CREATE INDEX IF NOT EXISTS (\w+)', _sql)
                if m:
                    return _conn.execute(_text("SELECT 1 FROM pg_indexes WHERE indexname = :n"), {'n': m.group(1)}).fetchone() is None
                m = _re.search(r'DROP CONSTRAINT IF EXISTS (\w+)', _sql)
                if m:
                    return _conn.execute(_text("SELECT 1 FROM pg_constraint WHERE conname = :n"), {'n': m.group(1)}).fetchone() is not None
                m = _re.search(r'ALTER TABLE (\w+) ALTER COLUMN (\w+) DROP NOT NULL', _sql)
                if m:
                    return _conn.execute(_text("SELECT 1 FROM information_schema.columns WHERE table_name = :t AND column_name = :c AND is_nullable = 'NO'"),
                                         {'t': m.group(1), 'c': m.group(2)}).fetchone() is not None
            except Exception:
                _conn.rollback()
            return True

        for _sql in _safe_migrations:
            try:
                if not _migration_needed(_sql):
                    continue
                _conn.execute(_text(_sql))
                _conn.commit()
            except Exception:
                _conn.rollback()
    # Nouveau rôle : la valeur doit exister dans le type énuméré PostgreSQL (create_all ne modifie
    # jamais un type existant). ADD VALUE hors transaction, idempotent.
    try:
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as _ac:
            _deja = _ac.execute(_text("SELECT 1 FROM pg_enum e JOIN pg_type t ON t.oid = e.enumtypid WHERE t.typname = 'userrole' AND e.enumlabel = 'RESPONSABLE_EXAMEN'")).fetchone()
            if not _deja:                       # 19/11/2026 : ne rien émettre quand la valeur existe déjà (voir _migration_needed)
                _ac.execute(_text("ALTER TYPE userrole ADD VALUE IF NOT EXISTS 'RESPONSABLE_EXAMEN'"))
    except Exception as _e:
        print(f"[migration rôle] RESPONSABLE_EXAMEN : {_e}")
    print("Base de données initialisée avec examens en ligne et relevés de notes")


# ── Commentaire de correction : jamais de texte technique à l'écran ──────────────────────────────────────────────
# Les marqueurs « ### Question N » et la ligne « Points obtenus : X » de la correction IA sont nettoyés à la lecture
# (anciennes copies comprises) et à l'écriture : tous les écrans (étudiant, enseignant, réclamations, exports) en profitent.
from sqlalchemy import event as _sa_event
from sqlalchemy.orm.attributes import set_committed_value as _set_committed_value
from text_clean import clean_ai_feedback as _clean_ai_feedback


@_sa_event.listens_for(ExamAttempt, 'load')
def _clean_feedback_on_load(target, context):
    fb = target.__dict__.get('feedback')
    if fb:
        _set_committed_value(target, 'feedback', _clean_ai_feedback(fb))


@_sa_event.listens_for(ExamAttempt, 'refresh')
def _clean_feedback_on_refresh(target, context, attrs):
    fb = target.__dict__.get('feedback')
    if fb:
        _set_committed_value(target, 'feedback', _clean_ai_feedback(fb))


@_sa_event.listens_for(ExamAttempt.feedback, 'set', retval=True)
def _clean_feedback_on_set(target, value, oldvalue, initiator):
    return _clean_ai_feedback(value)
