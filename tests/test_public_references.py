"""``references`` never carries a host path: relative to the domain, a URL, or a file name."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.domain_engine.models import DomainConfig, DomainHandoffConfig
from app.main import create_app
from app.orchestration.chat_flow import ChatFlowService
from app.orchestration.references import public_reference, public_references
from app.retrieval.models import RetrievedChunk


ROOT = Path(__file__).resolve().parents[1]
HOST_PATH = re.compile(r"^(/|[A-Za-z]:[\\/])|\\")


@pytest.mark.parametrize(
    ("source", "root", "expected"),
    [
        (
            "/srv/client-pack/acme/knowledge/faqs/qrcode.md",
            "/srv/client-pack/acme",
            "knowledge/faqs/qrcode.md",
        ),
        (
            r"D:\Clientes\acme\knowledge\articles\backup.md",
            r"d:\clientes\ACME",
            "knowledge/articles/backup.md",
        ),
        (
            "/srv/client-pack/acme/knowledge/faqs/qrcode.md",
            "/srv/client-pack/acme/",
            "knowledge/faqs/qrcode.md",
        ),
        (
            "https://github.com/org/repo/blob/main/kb/faq.md",
            "/srv/client-pack/acme",
            "https://github.com/org/repo/blob/main/kb/faq.md",
        ),
        ("knowledge/faqs/qrcode.md", "/srv/client-pack/acme", "knowledge/faqs/qrcode.md"),
        ("./knowledge\\faqs\\qrcode.md", None, "knowledge/faqs/qrcode.md"),
        ("source.md", Path("."), "source.md"),
        # Fora da raiz do dominio: so o nome do arquivo, nunca o caminho do host.
        ("/opt/supportfaq/domains/outro/knowledge/faqs/x.md", "/srv/client-pack/acme", "x.md"),
        ("/srv/client-pack/acme-old/knowledge/x.md", "/srv/client-pack/acme", "x.md"),
        ("/srv/client-pack/acme/../segredo/x.md", "/srv/client-pack/acme", "x.md"),
        ("../fora/x.md", "/srv/client-pack/acme", "x.md"),
        ("C:\\Users\\fde\\x.md", None, "x.md"),
        ("", "/srv/client-pack/acme", ""),
        (None, "/srv/client-pack/acme", ""),
    ],
)
def test_public_reference_never_exposes_a_host_path(source, root, expected) -> None:
    assert public_reference(source, root) == expected


def test_public_references_keeps_one_entry_per_source_in_order() -> None:
    root = "/srv/client-pack/acme"
    sources = [f"{root}/knowledge/a.md", f"{root}/knowledge/a.md", "/elsewhere/b.md"]

    assert public_references(sources, root) == ["knowledge/a.md", "knowledge/a.md", "b.md"]


class AbsoluteSourceRetrieval:
    def __init__(self, root: Path) -> None:
        self.root = root

    def retrieve(self, domain: DomainConfig, question: str) -> list[RetrievedChunk]:
        return [
            RetrievedChunk(
                source=str(self.root / "knowledge" / "faqs" / "qrcode.md"),
                title="Qrcode",
                text="Contexto",
                score=1.0,
            ),
            RetrievedChunk(source="/opt/legado/x.md", title="X", text="Contexto", score=0.9),
        ]


class EchoProvider:
    def generate_answer(self, prompt) -> str:
        return "Resposta."


class EchoLLMService:
    def get_provider(self, domain: DomainConfig, api_key: str | None = None) -> EchoProvider:
        return EchoProvider()


def test_chat_flow_returns_public_references_on_answer_and_on_block(tmp_path: Path) -> None:
    domain = DomainConfig(
        name="acme",
        display_name="Acme",
        root_path=tmp_path,
        handoff=DomainHandoffConfig(explicit_human_phrases=["ajuda humana"]),
    )
    service = ChatFlowService()
    service.retrieval_service = AbsoluteSourceRetrieval(tmp_path)
    service.llm_service = EchoLLMService()

    answered = service.answer(domain=domain, question="Como ler o qrcode?", request_id="r1")
    blocked = service.answer(
        domain=domain, question="Preciso de ajuda humana com o qrcode", request_id="r2"
    )

    assert answered["references"] == ["knowledge/faqs/qrcode.md", "x.md"]
    assert blocked["escalated"] is True
    assert blocked["references"] == answered["references"]
    for response in (answered, blocked):
        assert not any(str(tmp_path) in ref for ref in response["references"])


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("ENABLE_PUBLIC_CHAT_UI", "true")
    monkeypatch.setenv("RETRIEVAL_BACKEND", "lexical")
    monkeypatch.setattr("app.llm.service.LLMService.get_provider", lambda *a, **k: EchoProvider())
    get_settings.cache_clear()
    try:
        yield TestClient(create_app())
    finally:
        get_settings.cache_clear()


def assert_public(references: list[str]) -> None:
    assert references, "a pergunta deveria recuperar conhecimento"
    for reference in references:
        assert not HOST_PATH.search(reference), reference
        assert str(ROOT).replace("\\", "/") not in reference
        assert reference.startswith("knowledge/"), reference


def test_chat_endpoint_returns_domain_relative_references(client: TestClient) -> None:
    response = client.post(
        "/chat",
        headers={"X-API-Key": "local-dev-api-key"},
        json={"domain": "suporte-vps-whatsapp", "message": "Como instalar a Evolution API no VPS?"},
    )

    assert response.status_code == 200
    references = response.json()["references"]
    assert_public(references)
    assert any(ref.endswith("evolution-instalacao.md") for ref in references)


def test_public_web_chat_never_sends_a_server_path_to_the_browser(client: TestClient) -> None:
    response = client.post("/web/chat", json={"message": "Como instalar a Evolution API no VPS?"})

    assert response.status_code == 200
    assert_public(response.json()["references"])
