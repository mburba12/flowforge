"""Krov AI (in-app assistant): what reaches the model, and that it only ever sees the
asking person's own data, within their permissions. The model is replaced by a stand-in
that records the conversation it was given."""

import json
from collections.abc import AsyncIterator, Iterator
from typing import Any
from uuid import uuid4

import pytest

from flowforge.assistant import llm, routes

from .conftest import Harness


@pytest.fixture
def model(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[list[dict[str, str]]]]:
    seen: list[list[dict[str, str]]] = []

    async def fake(messages: list[dict[str, str]]) -> AsyncIterator[str]:
        seen.append(messages)
        for word in ["Your ", "answer ", "is ", "here. ", "[Bank accounts](/modules/banking)"]:
            yield word

    monkeypatch.setattr(llm, "stream_chat", fake)
    routes._recent.clear()
    routes._busy.clear()
    yield seen


async def _ask(h: Harness, question: str, headers: dict[str, str] | None = None) -> list[dict[str, str]]:
    response = await h.client.post(
        "/api/v1/assistant/chat",
        json={"messages": [{"role": "user", "content": question}]},
        headers=headers or h.owner,
    )
    assert response.status_code == 200, response.text
    return [json.loads(line) for line in response.text.splitlines() if line.strip()]


def _system(seen: list[list[dict[str, str]]]) -> str:
    return seen[-1][0]["content"]


async def _viewer(h: Harness) -> dict[str, str]:
    email = f"viewer-{uuid4().hex[:8]}@example.com"
    password = f"View-{uuid4().hex}"
    await h.post("/api/v1/users", json={"email": email, "display_name": "Viewer", "password": password, "roles": ["Viewer"]})
    slug = (await h.sql("SELECT slug FROM tenants WHERE id = :t", t=str(h.tenant_id)))[0][0]
    login = await h.client.post("/api/v1/auth/login", json={"email": email, "password": password, "tenant_slug": slug})
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


async def test_answers_stream_with_the_persons_own_figures(harness: Harness, model: Any) -> None:
    h = harness
    await h.post("/api/v1/banking/link", json={"provider": "demo"})
    await h.post("/api/v1/banking/connections", json={"provider": "demo", "public_token": "demo-link"})

    events = await _ask(h, "What is my cash balance?")
    kinds = [e["type"] for e in events]
    assert kinds[0] == "status" and kinds[-1] == "done" and "token" in kinds
    assert "".join(e["text"] for e in events if e["type"] == "token").endswith("[Bank accounts](/modules/banking)")
    system = _system(model)
    assert "Krov AI" in system and "cannot make changes" in system
    # The bank figures came from this company's own accounts.
    assert "$173,250.17" in system and "Business Checking (demo)" in system
    # Matching guide topics were included ("Cash in the bank" is on the Home page).
    assert "GUIDE:\n## " in system and "cash in the bank" in system.lower()


async def test_how_to_questions_use_the_guide_without_reading_data(harness: Harness, model: Any) -> None:
    events = await _ask(harness, "How do I set up two-step sign-in?")
    assert not any(e["type"] == "status" and e["text"].startswith("Looked at") for e in events)
    system = _system(model)
    assert "Two-step sign-in" in system and "authenticator" in system.lower()
    assert "(no company data was needed or looked up)" in system


async def test_never_sees_another_companys_data(harness: Harness, model: Any) -> None:
    h = harness
    await h.post("/api/v1/banking/link", json={"provider": "demo"})
    await h.post("/api/v1/banking/connections", json={"provider": "demo", "public_token": "demo-link"})
    slug = f"other-{uuid4().hex[:8]}"
    created = await h.client.post("/api/v1/auth/bootstrap", json={
        "tenant": {"name": "Other", "slug": slug}, "email": f"o-{slug}@example.com",
        "password": f"Other-{uuid4().hex}", "display_name": "Other"})
    other = {"Authorization": f"Bearer {created.json()['access_token']}"}
    other_tenant = (await h.client.get("/api/v1/me", headers=other)).json()["tenant_id"]
    try:
        await _ask(h, "What is my cash balance?", headers=other)
        system = _system(model)
        assert "173,250.17" not in system and "Business Checking (demo)" not in system
        assert "No bank accounts are connected or imported yet." in system
    finally:
        from sqlalchemy import text

        from flowforge.db.session import engine
        async with engine.begin() as conn:
            await conn.execute(text("DELETE FROM tenants WHERE id = :i"), {"i": other_tenant})


async def test_lookups_respect_the_persons_permissions(harness: Harness, model: Any) -> None:
    viewer = await _viewer(harness)
    await _ask(harness, "How much is my bill from Krov this month?", headers=viewer)
    assert "role does not allow reading billing" in _system(model)


async def test_requires_sign_in_and_a_question(harness: Harness, model: Any) -> None:
    h = harness
    anonymous = await h.client.post("/api/v1/assistant/chat", json={"messages": [{"role": "user", "content": "hi"}]})
    assert anonymous.status_code == 401
    trailing_answer = await h.client.post(
        "/api/v1/assistant/chat",
        json={"messages": [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}]},
        headers=h.owner,
    )
    assert trailing_answer.status_code == 422
    status = await h.call("GET", "/api/v1/assistant/status")
    assert status["name"] == "Krov AI" and "available" in status


async def test_model_unavailable_is_explained(harness: Harness, monkeypatch: pytest.MonkeyPatch) -> None:
    async def down(messages: list[dict[str, str]]) -> AsyncIterator[str]:
        raise llm.Unavailable("The AI model on this server isn't running (start Ollama).")
        yield ""  # pragma: no cover

    monkeypatch.setattr(llm, "stream_chat", down)
    routes._recent.clear()
    events = await _ask(harness, "How do I run payroll?")
    assert events[-1] == {"type": "error", "text": "The AI model on this server isn't running (start Ollama)."}
