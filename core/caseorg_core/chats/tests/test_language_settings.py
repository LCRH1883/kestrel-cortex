"""The languages the detector tells apart, as a setting: it is what detection uses, the installation's default is
used when nothing is chosen, and "Detect again" replaces the rows made with another set. All text is invented."""

import pytest

from caseorg_core.chats.models import ChatLanguageSetting, ChatMessage, MessageLanguage
from caseorg_core.chats.services import language_detect, language_settings, languages
from caseorg_core.sync import registry

from .test_api import chat_base, client, source_for, user  # noqa: F401  (fixtures)
from .test_languages import EXPECTED, FakeDetector, NoDetector, chat, detected  # noqa: F401
from .test_translations import make_layer

pytestmark = pytest.mark.django_db

URL = "/api/settings/chat-languages"
SUPPORTED = ("de", "en", "es", "fr", "ja", "ko", "zh")


class Detector(FakeDetector):
    """The fake of test_languages, with a list of languages it can tell."""

    def known(self, codes):
        return tuple(sorted(c for c in codes if c in SUPPORTED))

    def supported(self):
        return SUPPORTED


@pytest.fixture
def detector(monkeypatch):
    fake = Detector()
    monkeypatch.setattr(language_detect, "engine", fake)
    return fake


@pytest.fixture
def queued(monkeypatch):
    out = []
    monkeypatch.setattr(languages, "_enqueue", out.append)
    return out


def test_nothing_set_means_the_installations_default(client, detector, settings):
    out = client.get(URL).json()
    assert out["available"] and out["supported"] == list(SUPPORTED)
    assert (out["chosen"], out["is_set"], out["default"], out["in_use"]) == ([], False, ["en", "ko"], ["en", "ko"])
    assert (out["chats"], out["outdated"], out["updated_by"]) == (0, 0, None)
    settings.CHAT_LANGUAGES = "fr, ja"
    out = client.get(URL).json()
    assert out["default"] == ["en", "fr", "ja", "ko"] and out["in_use"] == ["en", "fr", "ja", "ko"]
    assert not ChatLanguageSetting.objects.exists()  # looking writes nothing


def test_a_choice_replaces_the_default_and_is_what_detection_uses(client, chat, detector, settings, queued,
                                                                  django_capture_on_commit_callbacks):
    settings.CHAT_LANGUAGES = "ja"
    source = source_for(chat)
    before = list(ChatMessage.objects.filter(run=source.current_run).order_by("seq").values())
    assert detected(chat) == EXPECTED
    assert set(MessageLanguage.objects.values_list("candidates", flat=True)) == {"en,ja,ko"}

    saved = client.put(URL, {"languages": ["KO", "en", "fr", "en"]}, format="json")
    assert saved.status_code == 200, saved.content
    out = saved.json()
    assert (out["chosen"], out["is_set"], out["in_use"]) == (["en", "fr", "ko"], True, ["en", "fr", "ko"])
    assert out["default"] == ["en", "ja", "ko"] and out["updated_by"] == "tester"
    assert ChatLanguageSetting.objects.get().languages == "en,fr,ko"
    # The choice is used everywhere the set is asked for; a language a chat is translated into is still added.
    assert language_detect.configured() == ("en", "fr", "ko")
    assert language_detect.configured(("de-CH",)) == ("de", "en", "fr", "ko")
    # Saving changed no stored row: the chat is told as read with another set, until detection is run again.
    assert set(MessageLanguage.objects.values_list("candidates", flat=True)) == {"en,ja,ko"}
    assert (out["chats"], out["outdated"]) == (1, 1) and queued == []
    assert client.get(f"{chat_base(chat)}/languages").json()["stale"]

    asked = detector.calls
    with django_capture_on_commit_callbacks(execute=True):
        again = client.post(f"{URL}/detect")
    assert again.status_code == 202 and again.json()["queued"] == 1 and queued == [source.id]
    assert languages.run(source.id) == "done" and detector.calls == 2 * asked
    rows = MessageLanguage.objects.filter(run=source.current_run)
    assert rows.count() == 9 and set(rows.values_list("candidates", flat=True)) == {"en,fr,ko"}
    out = client.get(URL).json()
    assert out["outdated"] == 0 and not client.get(f"{chat_base(chat)}/languages").json()["stale"]
    # No message was edited by any of it.
    assert list(ChatMessage.objects.filter(run=source.current_run).order_by("seq").values()) == before

    # Back to the default set: the env/setting value is used again, and the rows are once more of another set.
    cleared = client.delete(URL).json()
    assert (cleared["chosen"], cleared["is_set"], cleared["in_use"]) == ([], False, ["en", "ja", "ko"])
    assert cleared["outdated"] == 1 and language_detect.configured() == ("en", "ja", "ko")


def test_a_chat_with_a_translation_keeps_its_target_language(client, chat, detector, queued):
    make_layer(client, chat, method="manual", target_language="fr-CA")
    detected(chat)
    assert client.put(URL, {"languages": ["en", "ko"]}, format="json").json()["outdated"] == 0  # same set for it
    assert client.put(URL, {"languages": ["en", "ja"]}, format="json").json()["outdated"] == 1
    detected(chat)
    assert set(MessageLanguage.objects.values_list("candidates", flat=True)) == {"en,fr,ja"}


def test_what_cannot_be_chosen(client, detector, monkeypatch):
    for bad in (["en"], [], ["en", "en"], ["en", "xx"], ["en", "english"], ["en", "k o"]):
        resp = client.put(URL, {"languages": bad}, format="json")
        assert resp.status_code == 400, bad
    assert client.put(URL, {"languages": "en,ko"}, format="json").status_code == 400
    assert client.put(URL, {}, format="json").status_code == 400
    assert not ChatLanguageSetting.objects.exists()
    # Without the detector there is nothing to choose from and nothing to run.
    monkeypatch.setattr(language_detect, "engine", NoDetector())
    out = client.get(URL).json()
    assert (out["available"], out["supported"], out["in_use"]) == (False, [], ["en", "ko"])
    assert client.put(URL, {"languages": ["en", "ko"]}, format="json").status_code == 409
    assert client.post(f"{URL}/detect").status_code == 409
    assert not ChatLanguageSetting.objects.exists()


def test_signed_out_gets_nothing(detector):
    from rest_framework.test import APIClient

    anonymous = APIClient()
    assert anonymous.get(URL).status_code in (401, 403)
    assert anonymous.put(URL, {"languages": ["en", "ko"]}, format="json").status_code in (401, 403)
    assert anonymous.post(f"{URL}/detect").status_code in (401, 403)


def test_lingua_lists_what_it_can_tell():
    pytest.importorskip("lingua")
    supported = language_detect.LinguaEngine().supported()
    assert {"en", "ko", "fr", "ja"} <= set(supported) and list(supported) == sorted(supported)
    assert all(language_detect.CODE_RE.match(c) for c in supported)
    # Every language it can tell fits the column that records the set a row was made with.
    assert len(",".join(supported)) <= MessageLanguage._meta.get_field("candidates").max_length
    assert len(",".join(supported)) <= ChatLanguageSetting._meta.get_field("languages").max_length


def test_the_setting_is_classified_as_local():
    assert registry.classify(ChatLanguageSetting) == registry.LOCAL
    assert language_settings.MIN_LANGUAGES == 2
