
"""protect ledger transactions with PostgreSQL triggers

Revision ID: adaa2270d705
Revises: 8b551fa48659
"""

from typing import Sequence, Union

from alembic import op


revision: str = "adaa2270d705"
down_revision: Union[str, Sequence[str], None] = "8b551fa48659"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add PostgreSQL ledger immutability and balance protections."""

    # Refuse migration if existing posted transactions are unbalanced.
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (
                SELECT lt.id
                FROM ledger_transactions lt
                LEFT JOIN ledger_entries le
                    ON le.ledger_transaction_id = lt.id
                WHERE lt.status = 'POSTED'
                GROUP BY lt.id
                HAVING
                    COUNT(le.id) < 2
                    OR COUNT(le.id) FILTER (
                        WHERE le.entry_type = 'DEBIT'
                    ) = 0
                    OR COUNT(le.id) FILTER (
                        WHERE le.entry_type = 'CREDIT'
                    ) = 0
                    OR COALESCE(
                        SUM(le.amount) FILTER (
                            WHERE le.entry_type = 'DEBIT'
                        ), 0
                    ) <> COALESCE(
                        SUM(le.amount) FILTER (
                            WHERE le.entry_type = 'CREDIT'
                        ), 0
                    )
            ) THEN
                RAISE EXCEPTION
                    'Cannot enable ledger protection: existing POSTED transactions are unbalanced.';
            END IF;
        END;
        $$;
    """)

    # Only PENDING transactions may be created.
    op.execute("""
        CREATE OR REPLACE FUNCTION smartpay_guard_ledger_transaction()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'INSERT' THEN
                IF NEW.status <> 'PENDING' THEN
                    RAISE EXCEPTION
                        'New ledger transactions must start as PENDING.';
                END IF;

                RETURN NEW;
            END IF;

            IF TG_OP = 'UPDATE' THEN
                IF OLD.status IN ('POSTED', 'REVERSED') THEN
                    RAISE EXCEPTION
                        'Posted or reversed ledger transactions cannot be modified.';
                END IF;

                IF NEW.status = 'REVERSED' THEN
                    RAISE EXCEPTION
                        'A pending transaction cannot be marked REVERSED.';
                END IF;

                RETURN NEW;
            END IF;

            IF TG_OP = 'DELETE' THEN
                IF OLD.status IN ('POSTED', 'REVERSED') THEN
                    RAISE EXCEPTION
                        'Posted or reversed ledger transactions cannot be deleted.';
                END IF;

                RETURN OLD;
            END IF;

            RETURN NULL;
        END;
        $$;
    """)

    op.execute("""
        CREATE TRIGGER trg_guard_ledger_transaction
        BEFORE INSERT OR UPDATE OR DELETE
        ON ledger_transactions
        FOR EACH ROW
        EXECUTE FUNCTION smartpay_guard_ledger_transaction();
    """)

    # Entries can only be inserted into PENDING transactions.
    # Existing entries can never be updated or deleted.
    op.execute("""
        CREATE OR REPLACE FUNCTION smartpay_guard_ledger_entry()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            parent_status VARCHAR(20);
        BEGIN
            IF TG_OP = 'INSERT' THEN
                SELECT status
                INTO parent_status
                FROM ledger_transactions
                                WHERE id = NEW.ledger_transaction_id
                FOR UPDATE;

                IF parent_status IS DISTINCT FROM 'PENDING' THEN
                    RAISE EXCEPTION
                        'Ledger entries can only be added to PENDING transactions.';
                END IF;

                RETURN NEW;
            END IF;

            IF TG_OP = 'UPDATE' THEN
                RAISE EXCEPTION
                    'Ledger entries are immutable and cannot be modified.';
            END IF;

            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION
                    'Ledger entries are immutable and cannot be deleted.';
            END IF;

            RETURN NULL;
        END;
        $$;
    """)

    op.execute("""
        CREATE TRIGGER trg_guard_ledger_entry
        BEFORE INSERT OR UPDATE OR DELETE
        ON ledger_entries
        FOR EACH ROW
        EXECUTE FUNCTION smartpay_guard_ledger_entry();
    """)

    # Validate POSTED transactions at transaction commit time.
    op.execute("""
        CREATE OR REPLACE FUNCTION smartpay_validate_posted_ledger_transaction()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            entry_count BIGINT;
            debit_count BIGINT;
            credit_count BIGINT;
            debit_total NUMERIC;
            credit_total NUMERIC;
        BEGIN
            IF NEW.status <> 'POSTED' THEN
                RETURN NEW;
            END IF;

            SELECT
                COUNT(*),
                COUNT(*) FILTER (WHERE entry_type = 'DEBIT'),
                COUNT(*) FILTER (WHERE entry_type = 'CREDIT'),
                COALESCE(
                    SUM(amount) FILTER (WHERE entry_type = 'DEBIT'),
                    0
                ),
                COALESCE(
                    SUM(amount) FILTER (WHERE entry_type = 'CREDIT'),
                    0
                )
            INTO
                entry_count,
                debit_count,
                credit_count,
                debit_total,
                credit_total
            FROM ledger_entries
            WHERE ledger_transaction_id = NEW.id;

            IF entry_count < 2
                OR debit_count = 0
                OR credit_count = 0
                OR debit_total <> credit_total
            THEN
                RAISE EXCEPTION
                    'Ledger transaction % is invalid: at least two entries and equal debit and credit totals are required.',
                    NEW.id
                    USING ERRCODE = '23514';
            END IF;

            RETURN NEW;
        END;
        $$;
    """)

    op.execute("""
        CREATE CONSTRAINT TRIGGER trg_validate_posted_ledger_transaction
        AFTER INSERT OR UPDATE
        ON ledger_transactions
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW
        EXECUTE FUNCTION smartpay_validate_posted_ledger_transaction();
    """)


def downgrade() -> None:
    """Remove PostgreSQL ledger protections."""

    op.execute("""
        DROP TRIGGER IF EXISTS
        trg_validate_posted_ledger_transaction
        ON ledger_transactions;
    """)

    op.execute("""
        DROP TRIGGER IF EXISTS
        trg_guard_ledger_entry
        ON ledger_entries;
    """)

    op.execute("""
        DROP TRIGGER IF EXISTS
        trg_guard_ledger_transaction
        ON ledger_transactions;
    """)

    op.execute("""
        DROP FUNCTION IF EXISTS
        smartpay_validate_posted_ledger_transaction();
    """)

    op.execute("""
        DROP FUNCTION IF EXISTS
        smartpay_guard_ledger_entry();
    """)

    op.execute("""
        DROP FUNCTION IF EXISTS
        smartpay_guard_ledger_transaction();
    """)
