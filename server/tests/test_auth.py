"""Tests del token, los tickets y el limite de peticiones."""

from concurrent.futures import ThreadPoolExecutor

import pytest

from app.auth import RateLimiter, TicketManager, isValidAuthorization
from conftest import FakeClock, testToken


def testAcceptsCorrectToken() -> None:
    assert isValidAuthorization(f"Bearer {testToken}", testToken)


@pytest.mark.parametrize("header", [
    None,
    "",
    "Bearer ",
    testToken,
    f"Basic {testToken}",
    f"bearer {testToken}",
    f"Bearer {testToken}x",
    f"Bearer {testToken[:-1]}",
    "Bearer contraseña",
])
def testRejectsWrongOrMissingToken(header: str | None) -> None:
    assert not isValidAuthorization(header, testToken)


def testEmptyConfiguredTokenNeverMatches() -> None:
    assert not isValidAuthorization("Bearer ", "")


def testTicketWorksOnlyOnce(clock: FakeClock) -> None:
    tickets = TicketManager(120, clock)
    ticket = tickets.issue("job1")
    assert tickets.consume("job1", ticket)
    assert not tickets.consume("job1", ticket)


def testTicketWorksOnlyOnceWithSimultaneousRequests(clock: FakeClock) -> None:
    tickets = TicketManager(120, clock)
    ticket = tickets.issue("job1")
    with ThreadPoolExecutor(16) as executor:
        results = list(executor.map(lambda _: tickets.consume("job1", ticket), range(200)))
    assert results.count(True) == 1


def testTicketExpires(clock: FakeClock) -> None:
    tickets = TicketManager(120, clock)
    ticket = tickets.issue("job1")
    clock.advance(119)
    assert tickets.consume("job1", ticket)
    ticket = tickets.issue("job1")
    clock.advance(120)
    assert not tickets.consume("job1", ticket)


def testTicketIsBoundToItsJob(clock: FakeClock) -> None:
    tickets = TicketManager(120, clock)
    ticket = tickets.issue("job1")
    tickets.issue("job2")
    assert not tickets.consume("job2", ticket)
    assert tickets.consume("job1", ticket)


def testRepeatedQueriesShareTheTicketUntilItIsAboutToExpire(clock: FakeClock) -> None:
    tickets = TicketManager(120, clock)
    firstTicket = tickets.issue("job1")
    clock.advance(60)
    assert tickets.issue("job1") == firstTicket
    clock.advance(45)
    secondTicket = tickets.issue("job1")
    assert secondTicket != firstTicket
    assert not tickets.consume("job1", firstTicket)
    assert tickets.consume("job1", secondTicket)


def testUsedTicketCanBeReplacedToRetry(clock: FakeClock) -> None:
    tickets = TicketManager(120, clock)
    firstTicket = tickets.issue("job1")
    tickets.consume("job1", firstTicket)
    secondTicket = tickets.issue("job1")
    assert secondTicket != firstTicket
    assert tickets.consume("job1", secondTicket)


def testRevokedTicketIsRejected(clock: FakeClock) -> None:
    tickets = TicketManager(120, clock)
    ticket = tickets.issue("job1")
    tickets.revoke("job1")
    assert not tickets.consume("job1", ticket)


def testTamperedTicketsAreRejected(clock: FakeClock) -> None:
    tickets = TicketManager(120, clock)
    expiresText, nonce, signature = tickets.issue("job1").split(".")
    foreignTicket = TicketManager(120, clock).issue("job1")
    for ticket in (
        f"{int(expiresText) + 9999}.{nonce}.{signature}",
        f"{expiresText}.{nonce}x.{signature}",
        f"{expiresText}.{nonce}.{'0' * 64}",
        f"{expiresText}.{nonce}.ñ",
        f"{'9' * 5000}.{nonce}.{signature}",
        f"²{expiresText}.{nonce}.{signature}",
        foreignTicket,
        "",
        "..",
        "a.b.c.d",
    ):
        assert not tickets.consume("job1", ticket)


def testRateLimiterUsesSlidingWindow(clock: FakeClock) -> None:
    limiter = RateLimiter(2, 60, clock)
    assert limiter.allow("a")
    clock.advance(30)
    assert limiter.allow("a")
    assert not limiter.allow("a")
    assert limiter.isBlocked("a")
    assert limiter.allow("b")
    clock.advance(31)
    assert limiter.allow("a")
    assert not limiter.allow("a")


def testRateLimiterForgetsOldKeys(clock: FakeClock) -> None:
    limiter = RateLimiter(2, 60, clock, maxKeys=10)
    for index in range(10):
        limiter.allow(str(index))
    clock.advance(61)
    limiter.allow("nueva")
    assert list(limiter.requestTimes) == ["nueva"]
