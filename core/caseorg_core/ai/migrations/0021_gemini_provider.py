from django.db import migrations, models


class Migration(migrations.Migration):
    """Google Gemini as a kind of AI provider. A list of allowed words only: nothing in the database changes."""

    dependencies = [("ai", "0020_list_order_proposals")]

    operations = [
        migrations.AlterField(
            model_name="aiprofile",
            name="kind",
            field=models.CharField(
                choices=[
                    ("local_ollama", "Local Ollama"),
                    ("openai_compatible", "OpenAI-compatible"),
                    ("hermes_local", "Nous Hermes (local)"),
                    ("openai", "OpenAI"),
                    ("anthropic", "Anthropic Claude"),
                    ("gemini", "Google Gemini"),
                ],
                max_length=24,
            ),
        ),
    ]
