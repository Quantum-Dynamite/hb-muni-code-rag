"""Daily usage limits for the web API.

Every question costs money (about $0.015 with Hydrogen), so the API counts
answers per day and refuses more than:
- settings.DAILY_LIMIT for everyone together, which caps the bill, and
- settings.PER_VISITOR_LIMIT from one visitor, so one person can't use up
  the day for everyone.

Where the counts live:
- "firestore": a Firestore document per day (usage/2026-12-04). Used on
  Cloud Run, where the server can restart or run as several copies, so
  counts kept in memory would reset or split.
- "memory": a dictionary in this process. For trying the server on your computer.

Visitors are counted by a hash of their IP address and the date, not the
address itself, so the stored counts can't be read back into addresses or
linked from one day to the next.
"""

import hashlib
import os
import threading
from datetime import datetime
from zoneinfo import ZoneInfo

import settings


class LimitReached(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


EVERYONE_MESSAGE = (
    "The search has answered its {limit} questions for today. It resets at "
    "midnight Pacific time. You can still search the code directly on enCodePlus."
)
VISITOR_MESSAGE = (
    "You've asked {limit} questions today, the daily limit per person. "
    "It resets at midnight Pacific time."
)


def today() -> str:
    return datetime.now(ZoneInfo(settings.LIMIT_TIMEZONE)).date().isoformat()


def visitor_key(ip: str) -> str:
    return hashlib.sha256(f"{today()}|{ip}".encode()).hexdigest()[:16]


def _check(total: int, mine: int) -> None:
    if total >= settings.DAILY_LIMIT:
        raise LimitReached(EVERYONE_MESSAGE.format(limit=settings.DAILY_LIMIT))
    if mine >= settings.PER_VISITOR_LIMIT:
        raise LimitReached(VISITOR_MESSAGE.format(limit=settings.PER_VISITOR_LIMIT))


class MemoryUsage:
    def __init__(self):
        self._lock = threading.Lock()
        self._day, self._total, self._visitors = None, 0, {}

    def take(self, visitor: str) -> int:
        """Count one answer for this visitor, or raise LimitReached.
        Returns how many questions the visitor has left today."""
        with self._lock:
            if self._day != today():
                self._day, self._total, self._visitors = today(), 0, {}
            mine = self._visitors.get(visitor, 0)
            _check(self._total, mine)
            self._total += 1
            self._visitors[visitor] = mine + 1
            return settings.PER_VISITOR_LIMIT - mine - 1


class FirestoreUsage:
    def __init__(self):
        from google.cloud import firestore

        self._firestore = firestore
        self._db = firestore.Client(project=settings.GCP_PROJECT)

    def take(self, visitor: str) -> int:
        firestore = self._firestore
        ref = self._db.collection("usage").document(today())

        # A transaction reads and writes as one step, so two copies of the
        # server answering at the same moment can't both slip under the limit.
        @firestore.transactional
        def count(transaction):
            data = ref.get(transaction=transaction).to_dict() or {}
            total = data.get("total", 0)
            mine = data.get("visitors", {}).get(visitor, 0)
            _check(total, mine)
            transaction.set(
                ref, {"total": total + 1, "visitors": {visitor: mine + 1}}, merge=True
            )
            return settings.PER_VISITOR_LIMIT - mine - 1

        return count(self._db.transaction())


def make_usage():
    # Cloud Run sets K_SERVICE. USAGE_STORE=firestore tests Firestore locally.
    store = os.environ.get("USAGE_STORE") or ("firestore" if os.environ.get("K_SERVICE") else "memory")
    return FirestoreUsage() if store == "firestore" else MemoryUsage()
