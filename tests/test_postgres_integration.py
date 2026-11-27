from sqlalchemy import text


def test_postgres_connection_uses_isolated_test_database(
    postgres_db_session,
):
    database_name = postgres_db_session.execute(
        text("SELECT current_database()")
    ).scalar_one()

    assert database_name == "smartpay_test"


def test_postgres_wallet_and_ledger_tables_exist(
    postgres_db_session,
):
    required_tables = {
        "wallets",
        "ledger_accounts",
        "ledger_transactions",
        "ledger_entries",
    }

    existing_tables = set(
        postgres_db_session.execute(
            text(
                """
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema = 'public'
                """
            )
        ).scalars().all()
    )

    assert required_tables.issubset(existing_tables)