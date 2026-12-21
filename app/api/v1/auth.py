from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.permissions import get_client_ip, require_authenticated_api
from app.models.session import UserSession
from app.schemas.user import PatientProfileResponse, UserSummaryResponse
from app.services.exceptions import NotFoundDomainError, PermissionDomainError
from app.services.user_service import UserService

router = APIRouter(prefix="/api/v1", tags=["Autenticação e Perfis"])


@router.get("/auth/me", response_model=UserSummaryResponse)
def api_me(
    session: UserSession = Depends(require_authenticated_api),
) -> UserSummaryResponse:
    """Devolve o resumo do utilizador autenticado ou HTTP 401 a anónimos (CT-PERM-05)."""
    return UserSummaryResponse.model_validate(session.user)


@router.get("/patients/{patient_id}/profile", response_model=PatientProfileResponse)
def api_get_patient_profile(
    patient_id: int,
    request: Request,
    db: Session = Depends(get_db),
    session: UserSession = Depends(require_authenticated_api),
) -> PatientProfileResponse:
    """Consulta protegida contra IDOR para o perfil de um paciente (CT-PERM-01/03/04)."""
    try:
        profile = UserService.get_patient_profile_for_actor(
            db,
            actor=session.user,
            target_patient_id=patient_id,
            authorized_professional=False,
            ip_address=get_client_ip(request),
        )
    except PermissionDomainError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except NotFoundDomainError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    return PatientProfileResponse.model_validate(profile)
