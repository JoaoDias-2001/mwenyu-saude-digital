from sqlalchemy import desc, or_, select
from sqlalchemy.orm import Session, joinedload

from app.models.user import PatientProfile, ProfessionalProfile, User


class UserRepository:
    """Acesso a dados parametrizado para User, PatientProfile e ProfessionalProfile."""

    @staticmethod
    def create_user(db: Session, user: User) -> User:
        db.add(user)
        db.flush()
        return user

    @staticmethod
    def create_patient_profile(db: Session, profile: PatientProfile) -> PatientProfile:
        db.add(profile)
        db.flush()
        return profile

    @staticmethod
    def create_professional_profile(
        db: Session,
        profile: ProfessionalProfile,
    ) -> ProfessionalProfile:
        db.add(profile)
        db.flush()
        return profile

    @staticmethod
    def get_by_id(db: Session, user_id: int) -> User | None:
        stmt = (
            select(User)
            .options(
                joinedload(User.patient_profile),
                joinedload(User.professional_profile).joinedload(ProfessionalProfile.health_unit),
            )
            .where(User.id == user_id)
        )
        return db.scalar(stmt)

    @staticmethod
    def get_by_phone(db: Session, phone: str) -> User | None:
        stmt = select(User).where(User.phone == phone)
        return db.scalar(stmt)

    @staticmethod
    def get_by_email(db: Session, email: str) -> User | None:
        stmt = select(User).where(User.email == email.strip().lower())
        return db.scalar(stmt)

    @staticmethod
    def get_by_identifier(db: Session, normalized_phone: str | None, normalized_email: str | None) -> User | None:
        conditions = []
        if normalized_phone:
            conditions.append(User.phone == normalized_phone)
        if normalized_email:
            conditions.append(User.email == normalized_email)
        if not conditions:
            return None
        stmt = (
            select(User)
            .options(
                joinedload(User.patient_profile),
                joinedload(User.professional_profile),
            )
            .where(or_(*conditions))
        )
        return db.scalar(stmt)

    @staticmethod
    def get_patient_by_id(db: Session, patient_id: int) -> PatientProfile | None:
        stmt = (
            select(PatientProfile)
            .options(
                joinedload(PatientProfile.user),
                joinedload(PatientProfile.default_health_unit),
            )
            .where(PatientProfile.id == patient_id)
        )
        return db.scalar(stmt)

    @staticmethod
    def get_patient_by_code(db: Session, patient_code: str) -> PatientProfile | None:
        stmt = select(PatientProfile).where(PatientProfile.patient_code == patient_code)
        return db.scalar(stmt)

    @staticmethod
    def get_professional_by_id(db: Session, profile_id: int) -> ProfessionalProfile | None:
        stmt = (
            select(ProfessionalProfile)
            .options(
                joinedload(ProfessionalProfile.user),
                joinedload(ProfessionalProfile.health_unit),
            )
            .where(ProfessionalProfile.id == profile_id)
        )
        return db.scalar(stmt)

    @staticmethod
    def get_professional_by_license(db: Session, license_number: str) -> ProfessionalProfile | None:
        stmt = select(ProfessionalProfile).where(
            ProfessionalProfile.license_number == license_number.strip()
        )
        return db.scalar(stmt)

    @staticmethod
    def list_users(
        db: Session,
        *,
        role: str | None = None,
        is_active: bool | None = None,
        search: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[User]:
        stmt = select(User).options(
            joinedload(User.patient_profile),
            joinedload(User.professional_profile),
        )
        if role:
            stmt = stmt.where(User.role == role)
        if is_active is not None:
            stmt = stmt.where(User.is_active.is_(is_active))
        if search and search.strip():
            pattern = f"%{search.strip()}%"
            stmt = stmt.where(
                or_(
                    User.full_name.ilike(pattern),
                    User.phone.ilike(pattern),
                    User.email.ilike(pattern),
                )
            )
        stmt = stmt.order_by(desc(User.created_at), desc(User.id)).limit(limit).offset(offset)
        return list(db.scalars(stmt).unique().all())

    @staticmethod
    def list_professionals(
        db: Session,
        *,
        is_verified: bool | None = None,
        health_unit_id: int | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[ProfessionalProfile]:
        stmt = select(ProfessionalProfile).options(
            joinedload(ProfessionalProfile.user),
            joinedload(ProfessionalProfile.health_unit),
        )
        if is_verified is not None:
            stmt = stmt.where(ProfessionalProfile.is_verified.is_(is_verified))
        if health_unit_id is not None:
            stmt = stmt.where(ProfessionalProfile.health_unit_id == health_unit_id)
        stmt = (
            stmt.order_by(ProfessionalProfile.is_verified.asc(), desc(ProfessionalProfile.created_at))
            .limit(limit)
            .offset(offset)
        )
        return list(db.scalars(stmt).all())