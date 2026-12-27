from __future__ import annotations

from app.core.config import settings
from app.schemas.epidemiology.schemas import ProtectedBreakdown, ProtectedCell

_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


class PrivacyService:
    """Camada central de privacidade estatística e supressão de pequenas contagens (Fase 5).

    Aplica:
    1. Supressão primária de qualquer célula 0 < n < k (EPIDEMIO_SUPPRESSION_THRESHOLD).
    2. Supressão complementar (secundária) para impedir reconstrução por subtracção a partir do total.
    3. Neutralização contra CSV Formula Injection em exportações agregadas.
    """

    @staticmethod
    def get_threshold(override: int | None = None) -> int:
        k = settings.epidemio_suppression_threshold if override is None else override
        return max(1, int(k))

    @classmethod
    def protect_scalar(
        cls,
        raw_count: int,
        *,
        threshold: int | None = None,
    ) -> tuple[int | None, str, bool, str | None]:
        k = cls.get_threshold(threshold)
        if raw_count == 0:
            return 0, "0", False, None
        if 0 < raw_count < k:
            return None, f"< {k}", True, "PRIMARY_SMALL_COUNT"
        return int(raw_count), str(int(raw_count)), False, None

    @classmethod
    def protect_breakdown(
        cls,
        *,
        dimension: str,
        title: str,
        raw_items: list[tuple[str, str, int]],
        threshold: int | None = None,
        granularity_note: str | None = None,
        force_suppress_all: bool = False,
    ) -> ProtectedBreakdown:
        """Aplica supressão primária + complementar garantindo impossibilidade de reconstrução por subtracção."""
        k = cls.get_threshold(threshold)
        total_raw = sum(int(cnt) for _, _, cnt in raw_items)

        if force_suppress_all and total_raw > 0:
            cells = [
                ProtectedCell(
                    key=key,
                    label=label,
                    count=0 if cnt == 0 else None,
                    display="0" if cnt == 0 else f"< {k}",
                    suppressed=(cnt > 0),
                    suppression_reason="FILTER_SLICE_SUPPRESSED" if cnt > 0 else None,
                )
                for key, label, cnt in raw_items
            ]
            return ProtectedBreakdown(
                dimension=dimension,
                title=title,
                granularity_note=granularity_note,
                items=cells,
                total_count=None,
                total_display=f"< {k}",
                total_suppressed=True,
                has_suppressed_cells=any(c.suppressed for c in cells),
            )

        # Passo 1: Supressão primária (0 < n < k)
        suppressed_reasons: dict[int, str] = {}
        for idx, (_key, _label, cnt) in enumerate(raw_items):
            if 0 < cnt < k:
                suppressed_reasons[idx] = "PRIMARY_SMALL_COUNT"

        # Passo 2: Supressão complementar (CT-EPI-04)
        # Se houver células suprimidas, garantir que:
        #   a) Nunca fica exactamente 1 célula suprimida face a um total visível;
        #   b) A soma das células suprimidas seja >= k (ou o próprio total é suprimido).
        if suppressed_reasons:
            unsuppressed_nonzero = sorted(
                (
                    (cnt, idx)
                    for idx, (_key, _label, cnt) in enumerate(raw_items)
                    if cnt >= k and idx not in suppressed_reasons
                ),
                key=lambda pair: (pair[0], pair[1]),
            )

            while unsuppressed_nonzero:
                suppressed_sum = sum(raw_items[i][2] for i in suppressed_reasons)
                needs_second_cell = len(suppressed_reasons) == 1
                needs_higher_sum = suppressed_sum < k
                if not needs_second_cell and not needs_higher_sum:
                    break
                _, victim_idx = unsuppressed_nonzero.pop(0)
                suppressed_reasons[victim_idx] = "COMPLEMENTARY_DISCLOSURE_PROTECTION"

        # Passo 3: Protecção do total da tabela
        total_suppressed = False
        if total_raw == 0:
            total_count: int | None = 0
            total_display = "0"
        elif total_raw < k:
            total_count = None
            total_display = f"< {k}"
            total_suppressed = True
        elif suppressed_reasons:
            suppressed_sum = sum(raw_items[i][2] for i in suppressed_reasons)
            if len(suppressed_reasons) < 2 or suppressed_sum < k:
                total_count = None
                total_display = "Suprimido"
                total_suppressed = True
            else:
                total_count = total_raw
                total_display = str(total_raw)
        else:
            total_count = total_raw
            total_display = str(total_raw)

        # Passo 4: Construir células finais SEM nunca incluir valores brutos nas suprimidas
        cells: list[ProtectedCell] = []
        for idx, (key, label, cnt) in enumerate(raw_items):
            reason = suppressed_reasons.get(idx)
            if reason == "PRIMARY_SMALL_COUNT":
                cells.append(
                    ProtectedCell(
                        key=key,
                        label=label,
                        count=None,
                        display=f"< {k}",
                        suppressed=True,
                        suppression_reason=reason,
                    )
                )
            elif reason == "COMPLEMENTARY_DISCLOSURE_PROTECTION":
                cells.append(
                    ProtectedCell(
                        key=key,
                        label=label,
                        count=None,
                        display="Suprimido (complementar)",
                        suppressed=True,
                        suppression_reason=reason,
                    )
                )
            else:
                cells.append(
                    ProtectedCell(
                        key=key,
                        label=label,
                        count=int(cnt),
                        display=str(int(cnt)),
                        suppressed=False,
                        suppression_reason=None,
                    )
                )

        return ProtectedBreakdown(
            dimension=dimension,
            title=title,
            granularity_note=granularity_note,
            items=cells,
            total_count=total_count,
            total_display=total_display,
            total_suppressed=total_suppressed,
            has_suppressed_cells=bool(suppressed_reasons),
        )

    @staticmethod
    def sanitize_csv_cell(value: object) -> str:
        """Neutraliza CSV Formula Injection (OWASP) prefixando apóstrofo em células perigosas."""
        text = "" if value is None else str(value)
        stripped = text.lstrip(" ")
        if stripped and stripped[0] in _CSV_FORMULA_PREFIXES:
            return "'" + text
        return text
