"""Seleção de turmas por pontuação e créditos, com limite de trabalho por requisição."""

from dataclasses import dataclass

from app.modules.matricula.schemas import OfferOut

# Na grade semanal, cada turno contém seis posições, com início e fim inclusivos.
_SHIFT = {"MANHA": 0, "TARDE": 1, "NOITE": 2}
MAX_SEARCH_STEPS = 250_000


def schedule_mask(offer: OfferOut) -> int:
    mask = 0
    for slot in offer.horarios:
        offset = 6 * (3 * slot.dia_semana + _SHIFT[slot.turno]) + slot.slot_inicio
        width = slot.slot_fim - slot.slot_inicio + 1
        mask |= ((1 << width) - 1) << offset
    return mask


@dataclass(slots=True)
class Candidate:
    credits: int
    score: int
    elective: bool
    # O primeiro horário equivalente representa as turmas com o mesmo custo e benefício.
    sections: dict[int, OfferOut]


def select_offers(
    candidates: list[Candidate], limit: int, elective_limit: int | None, *, max_steps: int = MAX_SEARCH_STEPS,
) -> tuple[list[OfferOut], bool]:
    """Maximiza pontuação e, em empate, créditos. O segundo retorno indica busca interrompida."""
    # Mochila 0/1 sem conflitos: limite superior para cada sufixo e capacidade restante.
    # Ignorar horários e a cota de optativas só pode aumentar esse limite.
    bounds = [[(0, 0)] * (limit + 1) for _ in range(len(candidates) + 1)]
    for i in reversed(range(len(candidates))):
        item = candidates[i]
        row, following = bounds[i], bounds[i + 1]
        for free in range(limit + 1):
            row[free] = following[free]
            if item.credits <= free:
                score, credits = following[free - item.credits]
                row[free] = max(row[free], (score + item.score, credits + item.credits))

    best = (0, 0)
    selected: list[OfferOut] = []
    path: list[OfferOut] = []
    remaining = max_steps

    def search(start: int, occupied: int, score: int, credits: int, electives: int) -> None:
        nonlocal best, selected, remaining
        if (score, credits) > best:
            best = score, credits
            selected = path.copy()

        # A recursão cresce apenas ao incluir uma turma, limitada pela carga semestral.
        for i in range(start, len(candidates)):
            more_score, more_credits = bounds[i][limit - credits]
            if (score + more_score, credits + more_credits) <= best or remaining <= 0:
                return
            remaining -= 1
            item = candidates[i]
            if credits + item.credits > limit:
                continue
            if item.elective and elective_limit is not None and electives >= elective_limit:
                continue
            for mask, offer in item.sections.items():
                if remaining <= 0:
                    return
                remaining -= 1
                if mask & occupied:
                    continue
                path.append(offer)
                search(
                    i + 1, occupied | mask, score + item.score, credits + item.credits,
                    electives + (item.credits if item.elective else 0),
                )
                path.pop()

    search(0, 0, 0, 0, 0)
    return selected, remaining <= 0
