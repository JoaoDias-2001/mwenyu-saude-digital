from datetime import datetime
from sqlalchemy import select, update
from sqlalchemy.orm import Session, joinedload

from app.models.session import UserSession
from app.models.user import User


class SessionRepository:
    """Persistência de sessões autenticadas no servidor (UserSession)."""

    @staticmethod
    def create(db: Session, user_session: UserSession) -> UserSession:
        db.add(user_session)
        db.flush()
        return user_session

    @staticmethod
    def get_by_token_hash(db: Session, token_hash: str) -> UserSession | None:
        stmt = (
            select(UserSession)
            .options(
                joinedload(UserSession.user).joinedload(User.patient_profile),
                joinedload(UserSession.user).joinedload(User.professional_profile),
            )
            .where(UserSession.session_token_hash == token_hash)
        )
        return db.scalar(stmt)

    @staticmethod
    def touch(db: Session, user_session: UserSession, now: datetime) -> UserSession:
        user_session.last_activity_at = now
        db.flush()
        return user_session

    @staticmethod
    def revoke(db: Session, user_session: UserSession, now: datetime) -> UserSession:
        user_session.revoked_at = now
        db.flush()
        return user_session

    @staticmethod
    def revoke_all_for_user(
        db: Session,
        user_id: int,
        now: datetime,
        *,
        exclude_session_id: int | None = None,
    ) -> int:
        stmt = (
            update(UserSession)
            .where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        if exclude_session_id is not None:
            stmt = stmt.where(UserSession.id != exclude_session_id)
        result = db.execute(stmt)
        db.flush()
        return int(result.rowcount or 0)