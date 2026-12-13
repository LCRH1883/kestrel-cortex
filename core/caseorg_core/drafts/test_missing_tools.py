"""Word → PDF without LibreOffice (simulated through the tool finder): freezing says so in plain words, and the
offline PDF export still works from the revision's text."""

import pytest

from caseorg_core.platform import tools

from .test_word import client, user, word_draft  # noqa: F401  (fixtures)


@pytest.fixture
def no_libreoffice(monkeypatch):
    search = tools._search
    monkeypatch.setattr(tools, "_search", lambda t: tools.Found(t.key, None, "missing") if t.key == "soffice"
                        else search(t))
    tools.refresh()
    yield
    tools.refresh()


def test_freeze_reports_libreoffice_not_installed(client, word_draft, no_libreoffice):
    resp = client.post(f"/api/proceedings/C1/drafts/{word_draft['id']}/revisions/1/pdf")
    assert resp.status_code == 502
    assert resp.json()["detail"] == "LibreOffice is not installed on this computer. The saved revision is unchanged."


def test_export_falls_back_to_text_pdf(client, word_draft, no_libreoffice):
    resp = client.get(f"/api/proceedings/C1/drafts/{word_draft['id']}/export-pdf")
    assert resp.status_code == 200
    body = resp.content if hasattr(resp, "content") else b"".join(resp.streaming_content)
    assert body.startswith(b"%PDF-")
