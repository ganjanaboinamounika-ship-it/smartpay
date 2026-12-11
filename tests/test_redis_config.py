from app.core.redis import redis_client


def test_redis_client_has_explicit_connection_timeouts():
    connection_options = redis_client.connection_pool.connection_kwargs

    assert connection_options["socket_connect_timeout"] == 3
    assert connection_options["socket_timeout"] == 3
