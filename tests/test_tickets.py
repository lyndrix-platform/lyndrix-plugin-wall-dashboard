"""Stream tickets: short-lived, signed, valid across instances that share the secret."""

from app.logic.tickets import TicketSigner, derive_key


def test_round_trip():
    signer = TicketSigner(key=b"k" * 32)
    assert signer.verify(signer.issue("tablet-livingroom")) == "tablet-livingroom"


def test_expired():
    signer = TicketSigner(key=b"k" * 32, ttl=60)
    ticket = signer.issue("tablet", now=1000)
    assert signer.verify(ticket, now=1059) == "tablet"
    assert signer.verify(ticket, now=1061) is None


def test_tampered_or_foreign_tickets():
    signer = TicketSigner(key=b"k" * 32)
    ticket = signer.issue("viewer")
    payload, signature = ticket.split(".")
    other = TicketSigner(key=b"k" * 32).issue("admin").split(".")[0]
    assert signer.verify(f"{other}.{signature}") is None
    assert signer.verify(f"{payload}.{'0' * 64}") is None
    assert TicketSigner(key=b"x" * 32).verify(ticket) is None


def test_garbage():
    signer = TicketSigner(key=b"k" * 32)
    for value in (None, "", "abc", ".", "a.b.c", "x" * 600, "é.é"):
        assert signer.verify(value) is None


def test_same_storage_secret_means_same_key():
    assert derive_key("a-real-secret") == derive_key("a-real-secret")
    assert derive_key("a-real-secret") != derive_key("another-secret")
    # The dev placeholder is not a secret: fall back to a per-process key.
    assert derive_key("dev_secret_only") != derive_key("dev_secret_only")
