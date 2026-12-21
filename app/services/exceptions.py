"""Excepções de domínio da camada de serviços (independentes de HTTP)."""


class DomainError(Exception):
    """Erro base de regra de negócio."""


class ValidationDomainError(DomainError):
    """Violação de regra de validação de negócio."""


class ConflictDomainError(DomainError):
    """Conflito de unicidade ou estado concorrente."""


class AuthenticationError(DomainError):
    """Falha de credenciais ou conta inactiva."""


class AccountLockedError(AuthenticationError):
    """Conta temporariamente bloqueada após múltiplas tentativas falhadas."""


class NotFoundDomainError(DomainError):
    """Entidade não encontrada."""


class PermissionDomainError(DomainError):
    """Violação de permissão RBAC ou titularidade (anti-IDOR)."""