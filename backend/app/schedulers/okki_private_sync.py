"""Single-active scheduler entry for the read-only OKKI private mirror source."""

import logging

from app.core.database import SessionLocal
from app.customer.okki_private_sync import sync_private_customers

logger = logging.getLogger("commission")


def sync_okki_private_customers():
    counts = sync_private_customers(SessionLocal)
    logger.info("OKKI private customer sync counts=%s", counts)
    print(f"OKKI private customer sync counts={counts}", flush=True)
    return counts
