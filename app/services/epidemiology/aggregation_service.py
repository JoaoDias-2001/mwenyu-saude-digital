from __future__ import annotations

from collections import defaultdict
from datetime import timedelta

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.base import utc_now
from app.models.epidemiology import EPIDEMIO_AGE_GROUPS
from app.models.user import User
from app.repositories.epidemiology.repository import EpidemiologyRepository
from app.schemas.epidemiology.schemas import (
    EpidemiologyDashboardResponse,
    EpidemiologyFilterInput,
    IndicatorProvenance,
    ProtectedBreakdown,
    ProtectedIndicatorCard,
    ProtectedTrendComparison,
)
from app.services.audit_service import AuditService
from app.services.epidemiology.access_service import EpidemiologyAccessService
from app.services.epidemiology.privacy_service import PrivacyService

ORIGIN_LABELS_PT = {
    "TRIAGE": "Triagem Automatizada (Não Diagnóstica)",
    "SUSPECT": "Ocorrência Suspeita (Profissional)",
    "CONFIRMED": "Ocorrência Confirmada (Profissional)",
}

AGE_GROUP_LABELS_PT = {
    "0_4": "0–4 anos (provisório)",
    "5_14": "5–14 anos (provisório)",
    "15_24": "15–24 anos (provisório)",
    "25_44": "25–44 anos (provisório)",
    "45_64": "45–64 anos (provisório)",
    "65_PLUS": "65+ anos (provisório)",
    "NAO_INFORMADO": "Não informado",
}

VACCINATION_SOURCE_LABELS_PT = {
    "PROFESSIONAL_CONFIRMED": "Doses Confirmadas / Corrigidas por Profissional",
    "PATIENT_DECLARED": "Declarações do Paciente (Não Verificadas — Excluídas de Contagens Confirmadas)",
}

PV03_ACADEMIC_NOTICE = (
    "Modo Protótipo Académico (PV-03 Pendente): indicadores descritivos agregados baseados em "
    "taxonomia sintética configurável. Não constituem estatísticas oficiais do MINSA, não "
    "equivalem a notificações epidemiológicas oficiais e não declaram surtos."
)

VACCINATION_COVERAGE_NOTICE = (
    "As contagens acima representam exclusivamente o número agregado de doses registadas "
    "(e não o número de pessoas vacinadas nem cobertura vacinal oficial). O cálculo de taxas "
    "de cobertura vacinal ou incidência populacional encontra-se bloqueado por ausência de "
    "denominadores populacionais institucionais validados."
)


class EpidemiologyAggregationService:
    """Serviço central de agregação epidemiológica com privacidade aplicada no servidor (Fases 4–8)."""

    @staticmethod
    def _build_triage_condition_map(db: Session) -> tuple[dict[str, tuple[str, str]], str]:
        conditions = EpidemiologyRepository.list_conditions(db, only_active=False)
        mapping: dict[str, tuple[str, str]] = {}
        versions_summary: list[str] = []
        seen_codes: set[str] = set()
        for cond in conditions:
            if cond.code not in seen_codes and cond.is_active:
                versions_summary.append(f"{cond.code}@v{cond.version}")
                seen_codes.add(cond.code)
            if cond.triage_complaint_code and cond.triage_complaint_code not in mapping:
                mapping[cond.triage_complaint_code] = (cond.code, cond.name)
        version_label = ", ".join(versions_summary[:10]) if versions_summary else "sem-taxonomia-activa"
        return mapping, version_label

    @classmethod
    def _collect_unified_event_rows(
        cls,
        db: Session,
        *,
        filters: EpidemiologyFilterInput,
        triage_map: dict[str, tuple[str, str]],
    ) -> list[dict]:
        """Combina factos desidentificados mantendo separação estrita TRIAGE vs SUSPECT vs CONFIRMED."""
        rows: list[dict] = []

        occ_rows = EpidemiologyRepository.fetch_occurrence_aggregates(
            db,
            date_from=filters.date_from,
            date_to=filters.date_to,
            province=filters.province,
            municipality=filters.municipality,
            commune=filters.commune,
            condition_code=filters.condition_code,
            origin=filters.origin,
            age_group=filters.age_group,
        )
        rows.extend(occ_rows)

        triage_facts = EpidemiologyRepository.fetch_triage_minimal_facts(
            db,
            date_from=filters.date_from,
            date_to=filters.date_to,
            province=filters.province,
            municipality=filters.municipality,
            commune=filters.commune,
            origin=filters.origin,
        )
        for tf in triage_facts:
            if filters.age_group and tf["age_group"] != filters.age_group:
                continue
            mapped = triage_map.get(tf["chief_complaint"])
            if mapped is not None:
                cond_code, cond_name = mapped
            else:
                cond_code = f"TRI_{tf['chief_complaint']}"
                cond_name = f"Triagem: {tf['chief_complaint']}"

            if filters.condition_code and cond_code != filters.condition_code:
                continue

            rows.append(
                {
                    "origin": "TRIAGE",
                    "condition_code": cond_code,
                    "condition_name": cond_name,
                    "validation_status": "DEMO_ACADEMICO" if tf["is_demo_academic"] else "VALIDADO_EPIDEMIOLOGICAMENTE",
                    "event_date": tf["event_date"],
                    "province": tf["province"],
                    "municipality": tf["municipality"],
                    "commune": tf["commune"],
                    "age_group": tf["age_group"],
                    "count": 1,
                }
            )
        return rows

    @classmethod
    def _build_geographic_breakdown(
        cls,
        rows: list[dict],
        *,
        filters: EpidemiologyFilterInput,
        threshold: int,
        force_suppress_all: bool,
    ) -> ProtectedBreakdown:
        """Aplica hierarquia geográfica (Província -> Município -> Comuna) com recuo automático se inseguro."""
        if filters.municipality:
            target_level = "commune"
            title = f"Distribuição por Comuna ({filters.municipality} / {filters.province})"
        elif filters.province:
            target_level = "municipality"
            title = f"Distribuição por Município ({filters.province})"
        else:
            target_level = "province"
            title = "Distribuição Geográfica por Província"

        counts: dict[str, int] = defaultdict(int)
        for row in rows:
            key = row.get(target_level) or "Não informada"
            counts[key] += row["count"]

        granularity_note: str | None = None
        if target_level in ("commune", "municipality") and counts:
            non_zero_ge_k = sum(1 for v in counts.values() if v >= threshold)
            if non_zero_ge_k == 0:
                fallback_level = "municipality" if target_level == "commune" else "province"
                fallback_counts: dict[str, int] = defaultdict(int)
                for row in rows:
                    key = row.get(fallback_level) or "Não informada"
                    fallback_counts[key] += row["count"]
                counts = fallback_counts
                target_level = fallback_level
                title = (
                    f"Distribuição Agregada por Município ({filters.province})"
                    if fallback_level == "municipality"
                    else "Distribuição Agregada por Província (Recuo de Privacidade)"
                )
                granularity_note = (
                    "Dados insuficientes no nível geográfico detalhado: apresentada agregação "
                    "em nível geográfico superior para protecção estatística."
                )

        raw_items = sorted(((k, k, v) for k, v in counts.items()), key=lambda item: (-item[2], item[0]))
        return PrivacyService.protect_breakdown(
            dimension=target_level,
            title=title,
            raw_items=raw_items,
            threshold=threshold,
            granularity_note=granularity_note,
            force_suppress_all=force_suppress_all,
        )

    @classmethod
    def _build_temporal_series(
        cls,
        rows: list[dict],
        *,
        filters: EpidemiologyFilterInput,
        threshold: int,
        force_suppress_all: bool,
    ) -> ProtectedBreakdown:
        span_days = (filters.date_to - filters.date_from).days
        use_weekly = span_days > 45

        buckets: dict[str, int] = defaultdict(int)
        for row in rows:
            ev_date = row["event_date"]
            if use_weekly:
                iso_year, iso_week, _ = ev_date.isocalendar()
                bucket_key = f"{iso_year}-S{iso_week:02d}"
            else:
                bucket_key = ev_date.isoformat()
            buckets[bucket_key] += row["count"]

        raw_items = sorted(((k, k, v) for k, v in buckets.items()), key=lambda item: item[0])
        return PrivacyService.protect_breakdown(
            dimension="period",
            title="Evolução Temporal (Semanas ISO)" if use_weekly else "Evolução Temporal (Diária)",
            raw_items=raw_items,
            threshold=threshold,
            granularity_note="Agrupamento semanal automático para períodos superiores a 45 dias." if use_weekly else None,
            force_suppress_all=force_suppress_all,
        )

    @classmethod
    def _build_trend_comparison(
        cls,
        db: Session,
        *,
        filters: EpidemiologyFilterInput,
        current_total_raw: int,
        triage_map: dict[str, tuple[str, str]],
        threshold: int,
    ) -> ProtectedTrendComparison:
        """Compara período actual com período imediatamente anterior (análise descritiva académica)."""
        span_days = (filters.date_to - filters.date_from).days + 1
        prev_to = filters.date_from - timedelta(days=1)
        prev_from = prev_to - timedelta(days=span_days - 1)

        prev_filters = EpidemiologyFilterInput(
            date_from=prev_from,
            date_to=prev_to,
            province=filters.province,
            municipality=filters.municipality,
            commune=filters.commune,
            condition_code=filters.condition_code,
            origin=filters.origin,
            age_group=filters.age_group,
        )
        prev_rows = cls._collect_unified_event_rows(db, filters=prev_filters, triage_map=triage_map)
        prev_total_raw = sum(r["count"] for r in prev_rows)

        curr_cnt, curr_disp, curr_sup, _ = PrivacyService.protect_scalar(
            current_total_raw, threshold=threshold
        )
        prev_cnt, prev_disp, prev_sup, _ = PrivacyService.protect_scalar(
            prev_total_raw, threshold=threshold
        )

        if curr_sup or prev_sup or curr_cnt is None or prev_cnt is None or (curr_cnt == 0 and prev_cnt == 0):
            direction = "INSUFFICIENT_DATA"
            note = (
                "Dados insuficientes ou protegidos pelo limiar de supressão para comparação "
                "descritiva entre períodos (não representa ausência nem presença de surto)."
            )
        elif curr_cnt > prev_cnt:
            diff = curr_cnt - prev_cnt
            direction = "UP"
            note = (
                f"Análise descritiva académica: aumento observado de +{diff} registo(s) face ao "
                "período imediatamente anterior (não constitui alerta oficial de surto)."
            )
        elif curr_cnt < prev_cnt:
            diff = prev_cnt - curr_cnt
            direction = "DOWN"
            note = (
                f"Análise descritiva académica: redução observada de -{diff} registo(s) face ao "
                "período imediatamente anterior."
            )
        else:
            direction = "STABLE"
            note = "Análise descritiva académica: volume agregado estável face ao período anterior."

        return ProtectedTrendComparison(
            title="Comparação Descritiva Entre Períodos",
            current_period_label=f"{filters.date_from.strftime('%d/%m/%Y')} a {filters.date_to.strftime('%d/%m/%Y')}",
            previous_period_label=f"{prev_from.strftime('%d/%m/%Y')} a {prev_to.strftime('%d/%m/%Y')}",
            current_display=curr_disp,
            previous_display=prev_disp,
            current_count=curr_cnt,
            previous_count=prev_cnt,
            direction=direction,
            descriptive_note=note,
            is_descriptive_academic=True,
        )

    @classmethod
    def get_dashboard(
        cls,
        db: Session,
        *,
        actor: User,
        filters: EpidemiologyFilterInput,
        ip_address: str | None = None,
        record_audit: bool = True,
        threshold_override: int | None = None,
    ) -> EpidemiologyDashboardResponse:
        """Produz painel epidemiológico completo com autorização explícita, proveniência e supressão."""
        EpidemiologyAccessService.require_permission(
            db,
            actor=actor,
            capability="view_dashboard",
            ip_address=ip_address,
        )

        k = PrivacyService.get_threshold(threshold_override)
        now = utc_now()
        triage_map, taxonomy_version = cls._build_triage_condition_map(db)

        rows = cls._collect_unified_event_rows(db, filters=filters, triage_map=triage_map)
        total_events_raw = sum(r["count"] for r in rows)
        triage_raw = sum(r["count"] for r in rows if r["origin"] == "TRIAGE")
        suspect_raw = sum(r["count"] for r in rows if r["origin"] == "SUSPECT")
        confirmed_raw = sum(r["count"] for r in rows if r["origin"] == "CONFIRMED")

        slice_too_small = 0 < total_events_raw < k

        origin_breakdown = PrivacyService.protect_breakdown(
            dimension="origin",
            title="Distribuição por Origem do Registo (Origens Separadas)",
            raw_items=[
                ("TRIAGE", ORIGIN_LABELS_PT["TRIAGE"], triage_raw),
                ("SUSPECT", ORIGIN_LABELS_PT["SUSPECT"], suspect_raw),
                ("CONFIRMED", ORIGIN_LABELS_PT["CONFIRMED"], confirmed_raw),
            ],
            threshold=k,
            force_suppress_all=slice_too_small,
        )

        cond_counts: dict[str, int] = defaultdict(int)
        cond_names: dict[str, str] = {}
        for r in rows:
            cond_counts[r["condition_code"]] += r["count"]
            cond_names[r["condition_code"]] = r["condition_name"]
        cond_raw_items = sorted(
            ((code, f"{cond_names[code]} ({code})", cnt) for code, cnt in cond_counts.items()),
            key=lambda item: (-item[2], item[0]),
        )
        condition_breakdown = PrivacyService.protect_breakdown(
            dimension="condition",
            title="Distribuição por Condição / Síndrome Monitorizada",
            raw_items=cond_raw_items,
            threshold=k,
            force_suppress_all=slice_too_small,
        )

        age_counts: dict[str, int] = defaultdict(int)
        for r in rows:
            age_counts[r["age_group"]] += r["count"]
        age_raw_items = [
            (grp, AGE_GROUP_LABELS_PT[grp], age_counts.get(grp, 0))
            for grp in EPIDEMIO_AGE_GROUPS
            if age_counts.get(grp, 0) > 0
        ]
        age_group_breakdown = PrivacyService.protect_breakdown(
            dimension="age_group",
            title="Distribuição por Grupo Etário (Faixas Provisórias — PV-03)",
            raw_items=age_raw_items,
            threshold=k,
            force_suppress_all=slice_too_small,
        )

        geographic_breakdown = cls._build_geographic_breakdown(
            rows,
            filters=filters,
            threshold=k,
            force_suppress_all=slice_too_small,
        )

        temporal_series = cls._build_temporal_series(
            rows,
            filters=filters,
            threshold=k,
            force_suppress_all=slice_too_small,
        )

        vac_rows = EpidemiologyRepository.fetch_vaccination_aggregates(
            db,
            date_from=filters.date_from,
            date_to=filters.date_to,
            province=filters.province,
            municipality=filters.municipality,
            commune=filters.commune,
        )
        vac_confirmed_raw = sum(
            v["count"]
            for v in vac_rows
            if v["record_source"] == "PROFESSIONAL_CONFIRMED"
            and v["verification_status"] in ("CONFIRMED", "CORRECTED")
        )
        vac_declared_raw = sum(
            v["count"]
            for v in vac_rows
            if v["record_source"] == "PATIENT_DECLARED"
            or v["verification_status"] == "DECLARED_UNVERIFIED"
        )
        vaccination_by_source = PrivacyService.protect_breakdown(
            dimension="vaccination_source",
            title="Doses Vacinais Registadas por Origem (Confirmadas Separadas de Declaradas)",
            raw_items=[
                ("PROFESSIONAL_CONFIRMED", VACCINATION_SOURCE_LABELS_PT["PROFESSIONAL_CONFIRMED"], vac_confirmed_raw),
                ("PATIENT_DECLARED", VACCINATION_SOURCE_LABELS_PT["PATIENT_DECLARED"], vac_declared_raw),
            ],
            threshold=k,
            granularity_note="Apenas doses confirmadas/corrigidas por profissionais são elegíveis para estatísticas vacinais confirmadas.",
        )

        vac_by_code: dict[str, int] = defaultdict(int)
        vac_names: dict[str, str] = {}
        for v in vac_rows:
            if (
                v["record_source"] == "PROFESSIONAL_CONFIRMED"
                and v["verification_status"] in ("CONFIRMED", "CORRECTED")
            ):
                vac_by_code[v["vaccine_code"]] += v["count"]
                vac_names[v["vaccine_code"]] = v["vaccine_name"]

        vaccination_by_vaccine = PrivacyService.protect_breakdown(
            dimension="vaccine",
            title="Doses Confirmadas por Entrada do Catálogo Vacinal (Exclui Declarações Não Verificadas)",
            raw_items=sorted(
                ((code, f"{vac_names[code]} ({code})", cnt) for code, cnt in vac_by_code.items()),
                key=lambda item: (-item[2], item[0]),
            ),
            threshold=k,
        )

        origin_cell_map = {cell.key: cell for cell in origin_breakdown.items}
        vac_cell_map = {cell.key: cell for cell in vaccination_by_source.items}
        val_status = "DEMO_ACADEMICO" if settings.demo_academic_mode else "VALIDADO_EPIDEMIOLOGICAMENTE"

        def _card_from_cell(
            *,
            code: str,
            title: str,
            unit_label: str,
            cell,
            source: str,
            inclusion: str,
            exclusion: str,
            formula: str,
        ) -> ProtectedIndicatorCard:
            return ProtectedIndicatorCard(
                code=code,
                title=title,
                unit_label=unit_label,
                count=cell.count,
                display=cell.display,
                suppressed=cell.suppressed,
                suppression_reason=cell.suppression_reason,
                provenance=IndicatorProvenance(
                    source=source,
                    period_from=filters.date_from,
                    period_to=filters.date_to,
                    inclusion_criteria=inclusion,
                    exclusion_criteria=exclusion,
                    formula=formula,
                    taxonomy_version=taxonomy_version,
                    validation_status=val_status,
                    generated_at_utc=now,
                ),
            )

        indicator_cards = [
            _card_from_cell(
                code="EPI-TRIAGE-COUNT",
                title="Registos de Triagem Automatizada",
                unit_label="sessões de triagem (não são casos confirmados)",
                cell=origin_cell_map["TRIAGE"],
                source="CP04 — triage_sessions / triage_results",
                inclusion="Sessões COMPLETED ou REVIEWED no período e filtros geográficos.",
                exclusion="Sessões UNCLASSIFIED, rascunhos e ocorrências clínicas.",
                formula="COUNT(triage_sessions) com supressão primária e complementar (k).",
            ),
            _card_from_cell(
                code="EPI-SUSPECT-COUNT",
                title="Ocorrências Suspeitas (Profissional)",
                unit_label="registos suspeitos desidentificados",
                cell=origin_cell_map["SUSPECT"],
                source="CP07 — epidemiology_occurrences (SUSPECT)",
                inclusion="Ocorrências registadas por profissionais verificados como SUSPECT.",
                exclusion="Triagens automatizadas e ocorrências CONFIRMED.",
                formula="COUNT(epidemiology_occurrences WHERE origin='SUSPECT') com supressão (k).",
            ),
            _card_from_cell(
                code="EPI-CONFIRMED-COUNT",
                title="Ocorrências Confirmadas (Profissional)",
                unit_label="registos confirmados desidentificados",
                cell=origin_cell_map["CONFIRMED"],
                source="CP07 — epidemiology_occurrences (CONFIRMED)",
                inclusion="Ocorrências registadas por profissionais verificados com base de confirmação.",
                exclusion="Triagens automatizadas (mesmo URGENTE) e ocorrências SUSPECT.",
                formula="COUNT(epidemiology_occurrences WHERE origin='CONFIRMED') com supressão (k).",
            ),
            _card_from_cell(
                code="EPI-VAC-CONFIRMED-DOSES",
                title="Doses Vacinais Confirmadas (Não é Cobertura)",
                unit_label="doses administradas confirmadas (não pessoas)",
                cell=vac_cell_map["PROFESSIONAL_CONFIRMED"],
                source="CP06 — vaccination_records (PROFESSIONAL_CONFIRMED)",
                inclusion="Registos com record_source='PROFESSIONAL_CONFIRMED' (CONFIRMED/CORRECTED).",
                exclusion="Declarações do paciente (PATIENT_DECLARED / DECLARED_UNVERIFIED).",
                formula="COUNT(vaccination_records confirmadas) com supressão (k). Sem taxa de cobertura.",
            ),
        ]

        trend = cls._build_trend_comparison(
            db,
            filters=filters,
            current_total_raw=total_events_raw,
            triage_map=triage_map,
            threshold=k,
        )

        applied_filters = {
            "date_from": filters.date_from.isoformat(),
            "date_to": filters.date_to.isoformat(),
            "province": filters.province,
            "municipality": filters.municipality,
            "commune": filters.commune,
            "condition_code": filters.condition_code,
            "origin": filters.origin,
            "age_group": filters.age_group,
        }

        if record_audit:
            AuditService.record_event(
                db,
                action="EPIDEMIO_DASHBOARD_VIEWED",
                entity_type="EpidemiologyDashboard",
                outcome="SUCCESS",
                actor_user_id=actor.id,
                actor_role=actor.role,
                metadata={
                    "date_from": filters.date_from.isoformat(),
                    "date_to": filters.date_to.isoformat(),
                    "province": filters.province,
                    "municipality": filters.municipality,
                    "origin": filters.origin,
                    "suppression_threshold": k,
                },
                ip_address=ip_address,
                commit=True,
            )

        return EpidemiologyDashboardResponse(
            demo_academic_mode=settings.demo_academic_mode,
            pv03_notice=PV03_ACADEMIC_NOTICE,
            suppression_threshold=k,
            suppression_threshold_provisional_note=(
                f"Limiar técnico provisório k = {k} (EPIDEMIO_SUPPRESSION_THRESHOLD), "
                "sujeito a validação formal na pendência PV-03."
            ),
            period_from=filters.date_from,
            period_to=filters.date_to,
            generated_at_utc=now,
            applied_filters=applied_filters,
            indicator_cards=indicator_cards,
            origin_breakdown=origin_breakdown,
            condition_breakdown=condition_breakdown,
            age_group_breakdown=age_group_breakdown,
            geographic_breakdown=geographic_breakdown,
            temporal_series=temporal_series,
            vaccination_by_source=vaccination_by_source,
            vaccination_by_vaccine=vaccination_by_vaccine,
            vaccination_coverage_notice=VACCINATION_COVERAGE_NOTICE,
            trend_comparison=trend,
        )
