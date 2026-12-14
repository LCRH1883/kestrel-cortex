"""The language each chat message is written in, worked out on this machine (plan §8.6).

A ``MessageLanguage`` row is what the language detector said about one message of one reading: the language, how
sure it was, which detector and version said so and which languages it chose among. It sits beside the message
(same reading, same number, the sha256 of the message's original bytes) and never changes it. A message too short
to tell (a word, a name, a link, numbers, emoji) has a row with an empty language: unknown, never guessed. A message
in more than one language has ``mul`` and the languages in ``parts``.

The rows are derived: they can be removed and worked out again at any time (another set of languages, a newer
detector), so they are rebuilt on each machine and not synced.

``ChatLanguageSetting`` is the one row that holds the languages the user chose for the detector to tell apart
(Settings › Chat languages). Empty means the installation's default set. It belongs to this machine, like the rows.

Imported by ``chats.models``.
"""

from django.conf import settings
from django.db import models

MIXED = "mul"  # ISO 639-2: more than one language


class MessageLanguage(models.Model):
    run = models.ForeignKey("extraction.ExtractionRun", on_delete=models.CASCADE, related_name="chat_message_languages")
    seq = models.PositiveIntegerField(help_text="The message's number in that reading")
    raw_sha256 = models.CharField(max_length=64, help_text="sha256 of the message's original bytes")
    language = models.CharField(max_length=8, blank=True, help_text="Language code; blank = unknown; mul = mixed")
    parts = models.CharField(max_length=60, blank=True, help_text="For mul: the languages, most text first (ko,en)")
    confidence = models.FloatField(null=True, blank=True, help_text="The detector's own figure, 0..1")
    detector = models.CharField(max_length=40)
    detector_version = models.CharField(max_length=20, blank=True)
    candidates = models.CharField(max_length=400, help_text="The languages it chose among (en,ko)")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["run", "seq"]
        constraints = [models.UniqueConstraint(fields=["run", "seq"], name="uniq_chat_message_language")]
        indexes = [models.Index(fields=["run", "language"], name="chat_msg_language")]

    def __str__(self):
        return f"Message {self.seq}: {self.language or 'unknown'}"


class ChatLanguageSetting(models.Model):
    """The languages the detector tells apart, as chosen in Settings. One row (pk 1); blank = the default set."""

    languages = models.CharField(max_length=400, blank=True,
                                 help_text="Language codes separated by commas (en,ko); blank = the default set")
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    updated_at = models.DateTimeField(auto_now=True)

    @classmethod
    def load(cls) -> "ChatLanguageSetting":
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def codes(self) -> tuple[str, ...]:
        return tuple(c for c in self.languages.split(",") if c)

    def __str__(self):
        return self.languages or "default languages"
