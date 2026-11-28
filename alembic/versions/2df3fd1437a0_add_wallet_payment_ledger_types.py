"""add wallet payment ledger types

Revision ID: 2df3fd1437a0
Revises: adaa2270d705
"""

from typing import Sequence, Union

from alembic import op


revision: str = "2df3fd1437a0"
down_revision: Union[str, Sequence[str], None] = "adaa2270d705"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Allow wallet payment and system settlement ledger types."""

    op.drop_constraint(
        "ck_ledger_transaction_type",
        "ledger_transactions",
        type_="check",
    )

    op.create_check_constraint(
        "ck_ledger_transaction_type",
        "ledger_transactions",
        "transaction_type IN ('TOPUP', 'TRANSFER', 'REFUND', 'ADJUSTMENT', 'PAYMENT')",
    )

    op.drop_constraint(
        "ck_ledger_account_wallet_relationship",
        "ledger_accounts",
        type_="check",
    )

    op.create_check_constraint(
        "ck_ledger_account_wallet_relationship",
        "ledger_accounts",
        "(account_type = 'WALLET' AND wallet_id IS NOT NULL) "
        "OR (account_type IN ('SYSTEM_FUNDING', 'SYSTEM_SETTLEMENT') "
        "AND wallet_id IS NULL)",
    )


def downgrade() -> None:
    """Restore the original ledger type restrictions."""

    op.drop_constraint(
        "ck_ledger_account_wallet_relationship",
        "ledger_accounts",
        type_="check",
    )

    op.create_check_constraint(
        "ck_ledger_account_wallet_relationship",
        "ledger_accounts",
        "(account_type = 'WALLET' AND wallet_id IS NOT NULL) "
        "OR (account_type = 'SYSTEM_FUNDING' AND wallet_id IS NULL)",
    )

    op.drop_constraint(
        "ck_ledger_transaction_type",
        "ledger_transactions",
        type_="check",
    )

    op.create_check_constraint(
        "ck_ledger_transaction_type",
        "ledger_transactions",
        "transaction_type IN ('TOPUP', 'TRANSFER', 'REFUND', 'ADJUSTMENT')",
    )
