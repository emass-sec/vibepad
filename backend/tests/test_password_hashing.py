"""Concurrency limit on argon2 hashing (app.security) and the 503 it produces when saturated."""

import asyncio
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

import pytest
from argon2.exceptions import VerifyMismatchError

from app import cli, security
from app.config import settings
from app.security import PasswordHashBusy, hash_password, verify_password


class SlowFakeHasher:
    """Stands in for argon2's PasswordHasher: sleeps, and records peak concurrency."""

    def __init__(self, delay: float = 0.05) -> None:
        self.delay = delay
        self._lock = threading.Lock()
        self.active = 0
        self.peak = 0
        self.calls = 0
        self.ran_on_event_loop = False

    def _run(self) -> None:
        try:
            asyncio.get_running_loop()
            self.ran_on_event_loop = True
        except RuntimeError:
            pass  # no loop in this thread: we're in a worker thread, as required
        with self._lock:
            self.calls += 1
            self.active += 1
            self.peak = max(self.peak, self.active)
        time.sleep(self.delay)
        with self._lock:
            self.active -= 1

    def hash(self, password: str) -> str:
        self._run()
        return f"fake${password}"

    def verify(self, password_hash: str, password: str) -> bool:
        self._run()
        if password_hash != f"fake${password}":
            raise VerifyMismatchError
        return True


def limit(monkeypatch: pytest.MonkeyPatch, slots: int) -> threading.BoundedSemaphore:
    sem = threading.BoundedSemaphore(slots)
    monkeypatch.setattr(security, "_hash_slots", sem)
    return sem


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> SlowFakeHasher:
    f = SlowFakeHasher()
    monkeypatch.setattr(security, "_hasher", f)
    return f


def test_settings_defaults() -> None:
    assert settings.password_hash_concurrency == 2
    assert settings.password_hash_timeout_seconds == 30


@pytest.mark.parametrize("slots", [1, 2, 3])
def test_no_more_than_n_hashes_run_at_once(monkeypatch, fake, slots):
    limit(monkeypatch, slots)
    stored = hash_password("secret1")
    fake.peak = 0

    def work(i: int) -> None:
        if i % 2:
            assert verify_password(stored, "secret1") is True
        else:
            hash_password(f"pw-{i}")

    with ThreadPoolExecutor(max_workers=16) as pool:
        list(pool.map(work, range(16)))

    assert fake.peak == slots  # reached the limit (so calls did overlap) but never exceeded it
    assert fake.calls == 17


def test_slots_are_released_after_errors(monkeypatch, fake):
    sem = limit(monkeypatch, 1)
    assert verify_password(hash_password("secret1"), "wrong-password") is False
    assert verify_password(None, "secret1") is False  # unknown user: dummy hash path
    assert verify_password("not-a-hash", "secret1") is False
    assert sem.acquire(blocking=False)  # the single slot is free again
    sem.release()


def test_real_argon2_hashes_still_verify():
    stored = hash_password("secret1")
    assert stored.startswith("$argon2id$v=19$m=65536,t=3,p=4$")  # parameters unchanged
    assert verify_password(stored, "secret1") is True
    assert verify_password(stored, "secret2") is False


@contextmanager
def all_slots_busy(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Every hashing slot is held by someone else; waiting for one gives up after 50 ms."""
    sem = limit(monkeypatch, 1)
    monkeypatch.setattr(settings, "password_hash_timeout_seconds", 0.05)
    assert sem.acquire(blocking=False)
    try:
        yield
    finally:
        sem.release()


def signup_bob(c) -> None:
    resp = c.post("/auth/signup", json={"username": "bob", "password": "secret1"})
    assert resp.status_code == 201


def login_bob(c, password: str = "secret1"):
    return c.post("/auth/login", json={"username": "bob", "password": password})


def test_hash_password_times_out_without_hashing(monkeypatch, fake):
    with all_slots_busy(monkeypatch):
        with pytest.raises(PasswordHashBusy):
            hash_password("secret1")
        with pytest.raises(PasswordHashBusy):
            verify_password("fake$secret1", "secret1")
    assert fake.calls == 0


def test_login_returns_503_with_retry_after_when_saturated(make_client, monkeypatch):
    c = make_client()
    signup_bob(c)
    with all_slots_busy(monkeypatch):
        resp = login_bob(c)
    assert resp.status_code == 503
    assert int(resp.headers["retry-after"]) > 0
    assert resp.json()["detail"] == "The server is busy. Please try again in a few seconds."
    assert "set-cookie" not in resp.headers


def test_busy_login_is_not_counted_as_a_failure(make_client, monkeypatch):
    c = make_client()
    signup_bob(c)
    with all_slots_busy(monkeypatch):
        for _ in range(settings.login_max_failures + 1):
            assert login_bob(c, password="wrong-password").status_code == 503
    assert login_bob(c).status_code == 200


def test_signup_returns_503_with_retry_after_when_saturated(make_client, monkeypatch):
    with all_slots_busy(monkeypatch):
        resp = make_client().post("/auth/signup", json={"username": "bob", "password": "secret1"})
    assert resp.status_code == 503
    assert int(resp.headers["retry-after"]) > 0


def test_set_password_cli_fails_cleanly_when_saturated(
    client, session_factory, monkeypatch, capsys
):
    monkeypatch.setattr(cli, "SessionLocal", session_factory)
    with all_slots_busy(monkeypatch):
        code = cli.main(["set-password", "alice"], prompt=lambda _: "newsecret")
    assert code == 1
    assert "nothing changed" in capsys.readouterr().err
    assert client.get("/auth/me").status_code == 200  # not signed out
    assert client.post("/auth/logout").status_code == 204
    login = client.post("/auth/login", json={"username": "alice", "password": "secret1"})
    assert login.status_code == 200  # old password still works


def test_routes_hash_in_worker_threads_not_on_the_event_loop(make_client, fake):
    """A blocking semaphore on the event loop would freeze the app: hashing must stay off it."""
    c = make_client()
    signup_bob(c)
    assert login_bob(c).status_code == 200
    assert login_bob(c, password="nope00").status_code == 401
    assert fake.calls == 3
    assert fake.ran_on_event_loop is False
