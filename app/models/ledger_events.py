
from sqlalchemy import event, inspect
from sqlalchemy.orm import Session

from app.models.ledger_entry import LedgerEntry
from app.models.ledger_transaction import (
    LedgerTransaction,
    LedgerTransactionStatus,
)


IMMUTABLE_TRANSACTION_STATUSES = {
    LedgerTransactionStatus.POSTED.value,
    LedgerTransactionStatus.REVERSED.value,
}


@event.listens_for(LedgerEntry, "before_update")
def prevent_ledger_entry_update(mapper, connection, target):
    raise ValueError(
        "Ledger entries are immutable and cannot be modified."
    )


@event.listens_for(LedgerEntry, "before_delete")
def prevent_ledger_entry_delete(mapper, connection, target):
    raise ValueError(
        "Ledger entries are immutable and cannot be deleted."
    )


@event.listens_for(LedgerTransaction, "before_update")
def prevent_posted_transaction_update(mapper, connection, target):
    state = inspect(target)
    status_history = state.attrs.status.history

    previous_status = (
        status_history.deleted[0]
        if status_history.deleted
        else target.status
    )

    if previous_status in IMMUTABLE_TRANSACTION_STATUSES:
        raise ValueError(
            "Posted or reversed ledger transactions cannot be modified."
        )


@event.listens_for(LedgerTransaction, "before_delete")
def prevent_posted_transaction_delete(mapper, connection, target):
    if target.status in IMMUTABLE_TRANSACTION_STATUSES:
        raise ValueError(
            "Posted or reversed ledger transactions cannot be deleted."
        )


@event.listens_for(Session, "before_flush")
def prevent_posted_transaction_deletion(
    session,
    flush_context,
    instances,
):
    for obj in session.deleted:
        if (
            isinstance(obj, LedgerTransaction)
            and obj.status in IMMUTABLE_TRANSACTION_STATUSES
        ):
            raise ValueError(
                "Posted or reversed ledger transactions cannot be deleted."
            )
