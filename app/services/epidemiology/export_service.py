import csv
import io

from sqlalchemy.orm import Session

from app.models.user import User
from app.schemas.epidemiology.schemas import EpidemiologyFilterInput
from app.services.audit_service import AuditService
from app.services.epidemiology.access_service import EpidemiologyAccessService
from app.services.epidemiology.aggregation_service import EpidemiologyAggregationService
from app.services.epidemiology.privacy_service import PrivacyService


class EpidemiologyExportService:
    """Exportação CSV exclusivamente agregada, protegida por supressão e anti-Formula Injection (Fase 9)."""

    @staticmethod
    def export_aggregated_csv(
        db: Session,
        *,
        actor: User,
        filters: EpidemiologyFilterInput,
        ip_address: str | None = None,
        threshold_override: int | None = None,
    ) -> tuple[str, str]:
        EpidemiologyAccessService.require_permission(
            db,
            actor=actor,
            capability="export_reports",
            ip_address=ip_address,
        )

        dashboard = EpidemiologyAggregationService.get_dashboard(
            db,
            actor=actor,
            filters=filters,
            ip_address=ip_address,
            record_audit=False,
            threshold_override=threshold_override,
        )

        buffer = io.StringIO()
        writer = csv.writer(buffer)

        def write_safe_row(values: list[object]) -> None:
            writer.writerow([PrivacyService.sanitize_csv_cell(v) for v in values])

        write_safe_row(["RELATORIO_EPIDEMIOLOGICO_AGREGADO", "MWENYU Saude Digital"])
        write_safe_row(["ESTADO_VALIDACAO", "DEMO_ACADEMICO (PV-03 Pendente)" if dashboard.demo_academic_mode else "OPERACIONAL"])
        write_safe_row(["PERIODO_INICIO", dashboard.period_from.isoformat()])
        write_safe_row(["PERIODO_FIM", dashboard.period_to.isoformat()])
        write_safe_row(["GERADO_EM_UTC", dashboard.generated_at_utc.isoformat()])
        write_safe_row(["LIMIAR_SUPRESSAO_PROVISORIO", f"k={dashboard.suppression_threshold}"])
        write_safe_row(["AVISO_PRIVACIDADE", "Contagens agregadas submetidas a supressao primaria e complementar. Sem dados individuais."])
        write_safe_row([])

        write_safe_row(["SECCAO", "CHAVE", "CATEGORIA", "VALOR_PROTEGIDO", "SUPRIMIDO", "MOTIVO_SUPRESSAO"])

        sections = [
            ("ORIGEM", dashboard.origin_breakdown),
            ("CONDICAO", dashboard.condition_breakdown),
            ("GRUPO_ETARIO", dashboard.age_group_breakdown),
            (f"GEOGRAFIA_{dashboard.geographic_breakdown.dimension.upper()}", dashboard.geographic_breakdown),
            ("EVOLUCAO_TEMPORAL", dashboard.temporal_series),
            ("VACINACAO_ORIGEM", dashboard.vaccination_by_source),
            ("VACINACAO_CONFIRMADAS_POR_VACINA", dashboard.vaccination_by_vaccine),
        ]

        for sec_name, breakdown in sections:
            for item in breakdown.items:
                write_safe_row(
                    [
                        sec_name,
                        item.key,
                        item.label,
                        item.display,
                        "SIM" if item.suppressed else "NAO",
                        item.suppression_reason or "",
                    ]
                )
            write_safe_row(
                [
                    sec_name,
                    "TOTAL",
                    f"Total — {breakdown.title}",
                    breakdown.total_display,
                    "SIM" if breakdown.total_suppressed else "NAO",
                    "TOTAL_SUPRIMIDO" if breakdown.total_suppressed else "",
                ]
            )

        AuditService.record_event(
            db,
            action="EPIDEMIO_REPORT_EXPORTED",
            entity_type="EpidemiologyExport",
            entity_id="CSV",
            outcome="SUCCESS",
            actor_user_id=actor.id,
            actor_role=actor.role,
            metadata={
                "format": "CSV",
                "date_from": filters.date_from.isoformat(),
                "date_to": filters.date_to.isoformat(),
                "province": filters.province,
                "suppression_threshold": dashboard.suppression_threshold,
            },
            ip_address=ip_address,
            commit=True,
        )

        filename = (
            f"mwenyu_epidemiologia_agregado_{filters.date_from.isoformat()}_"
            f"{filters.date_to.isoformat()}.csv"
        )
        return filename, buffer.getvalue()
