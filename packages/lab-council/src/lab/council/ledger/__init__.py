"""council durable ledger — Postgres db ``m`` schema ``council`` (R24-R26).

Raw psycopg3 + ``psycopg_pool``, Pydantic row models, plain-SQL numbered
migrations applied by ``council db migrate``. No ORM (C2).
"""

from lab.council.ledger.migrate import migrate
from lab.council.ledger.pool import close_pool, get_pool
from lab.council.ledger.queries import (
    ConsultationRow,
    HitRateRow,
    LogRow,
    OutcomeRow,
    get_consultation,
    hit_rates,
    insert_consultation,
    insert_event,
    mark_outcome,
    recent_consultations,
)

__all__ = [
    "ConsultationRow",
    "HitRateRow",
    "LogRow",
    "OutcomeRow",
    "close_pool",
    "get_consultation",
    "get_pool",
    "hit_rates",
    "insert_consultation",
    "insert_event",
    "mark_outcome",
    "migrate",
    "recent_consultations",
]
