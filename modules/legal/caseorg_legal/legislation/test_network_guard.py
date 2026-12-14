"""The legislation network guard blocks real network use but still lets a test reconnect to its database."""

import socket

import pytest
from django.db import connection

from .conftest import NetworkBlocked


def test_outside_hosts_are_refused():
    with pytest.raises(NetworkBlocked):
        socket.getaddrinfo("example.com", 443)
    with pytest.raises(NetworkBlocked):
        socket.create_connection(("example.com", 443))
    with pytest.raises(NetworkBlocked):
        socket.socket().connect(("192.0.2.1", 443))


@pytest.mark.django_db(transaction=True)
def test_a_fresh_database_connection_is_allowed():
    connection.close()  # whether a connection is already open depends on test order
    with connection.cursor() as cur:
        cur.execute("SELECT 1")
        assert cur.fetchone() == (1,)
