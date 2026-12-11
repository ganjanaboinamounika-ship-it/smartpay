import redis

import app.services.fraud_velocity_service as velocity_service


class FakePipeline:
    def __init__(self, client):
        self.client = client
        self.commands = []

    def zremrangebyscore(self, key, minimum, maximum):
        self.commands.append(("zremrangebyscore", key, minimum, maximum))
        return self

    def zadd(self, key, mapping, nx=False):
        self.commands.append(("zadd", key, mapping, nx))
        return self

    def zcard(self, key):
        self.commands.append(("zcard", key))
        return self

    def expire(self, key, seconds):
        self.commands.append(("expire", key, seconds))
        return self

    def execute(self):
        results = []

        for command in self.commands:
            operation = command[0]
            key = command[1]

            if operation == "zremrangebyscore":
                maximum = float(command[3])
                entries = self.client.sorted_sets.setdefault(key, {})
                expired = [
                    member
                    for member, score in entries.items()
                    if score <= maximum
                ]
                for member in expired:
                    del entries[member]
                results.append(len(expired))

            elif operation == "zadd":
                mapping = command[2]
                nx = command[3]
                entries = self.client.sorted_sets.setdefault(key, {})
                added = 0

                for member, score in mapping.items():
                    if nx and member in entries:
                        continue
                    if member not in entries:
                        added += 1
                    entries[member] = score

                results.append(added)

            elif operation == "zcard":
                results.append(
                    len(self.client.sorted_sets.setdefault(key, {}))
                )

            elif operation == "expire":
                self.client.expirations[key] = command[2]
                results.append(True)

        return results


class FakeRedis:
    def __init__(self):
        self.sorted_sets = {}
        self.expirations = {}
        self.transaction_values = []

    def pipeline(self, transaction=True):
        self.transaction_values.append(transaction)
        return FakePipeline(self)


def test_velocity_counts_unique_transactions(monkeypatch):
    fake_redis = FakeRedis()
    monkeypatch.setattr(velocity_service, "redis_client", fake_redis)
    monkeypatch.setattr(velocity_service.time, "time", lambda: 1000)

    first_count = velocity_service.record_transaction_and_count(
        user_id=10,
        transaction_id="txn-001",
    )
    duplicate_count = velocity_service.record_transaction_and_count(
        user_id=10,
        transaction_id="txn-001",
    )
    second_count = velocity_service.record_transaction_and_count(
        user_id=10,
        transaction_id="txn-002",
    )

    assert first_count == 1
    assert duplicate_count == 1
    assert second_count == 2
    assert fake_redis.transaction_values == [True, True, True]


def test_velocity_removes_transactions_outside_five_minute_window(
    monkeypatch,
):
    fake_redis = FakeRedis()
    key = "fraud:attempts:user_10"
    fake_redis.sorted_sets[key] = {
        "old-transaction": 699,
        "recent-transaction": 701,
    }

    monkeypatch.setattr(velocity_service, "redis_client", fake_redis)
    monkeypatch.setattr(velocity_service.time, "time", lambda: 1000)

    count = velocity_service.record_transaction_and_count(
        user_id=10,
        transaction_id="new-transaction",
    )

    assert count == 2
    assert "old-transaction" not in fake_redis.sorted_sets[key]
    assert "recent-transaction" in fake_redis.sorted_sets[key]
    assert "new-transaction" in fake_redis.sorted_sets[key]


def test_velocity_counters_are_isolated_by_user(monkeypatch):
    fake_redis = FakeRedis()
    monkeypatch.setattr(velocity_service, "redis_client", fake_redis)
    monkeypatch.setattr(velocity_service.time, "time", lambda: 1000)

    first_user_count = velocity_service.record_transaction_and_count(
        user_id=10,
        transaction_id="txn-001",
    )
    second_user_count = velocity_service.record_transaction_and_count(
        user_id=20,
        transaction_id="txn-002",
    )

    assert first_user_count == 1
    assert second_user_count == 1
    assert len(fake_redis.sorted_sets) == 2


def test_velocity_sets_five_minute_expiration(monkeypatch):
    fake_redis = FakeRedis()
    monkeypatch.setattr(velocity_service, "redis_client", fake_redis)
    monkeypatch.setattr(velocity_service.time, "time", lambda: 1000)

    velocity_service.record_transaction_and_count(
        user_id=10,
        transaction_id="txn-001",
    )

    assert fake_redis.expirations == {
        "fraud:attempts:user_10": 300
    }


def test_velocity_redis_error_propagates(monkeypatch):
    class FailingPipeline:
        def zremrangebyscore(self, *args, **kwargs):
            return self

        def zadd(self, *args, **kwargs):
            return self

        def zcard(self, *args, **kwargs):
            return self

        def expire(self, *args, **kwargs):
            return self

        def execute(self):
            raise redis.RedisError("Redis unavailable")

    class FailingRedis:
        def pipeline(self, transaction=True):
            return FailingPipeline()

    monkeypatch.setattr(
        velocity_service,
        "redis_client",
        FailingRedis(),
    )

    try:
        velocity_service.record_transaction_and_count(
            user_id=10,
            transaction_id="txn-001",
        )
    except redis.RedisError:
        pass
    else:
        raise AssertionError("Redis error should propagate")
