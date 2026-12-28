from django.db import migrations


def replace_retired_models(apps, schema_editor):
    profiles = apps.get_model("ai", "AiProfile").objects.using(schema_editor.connection.alias)
    profiles.filter(
        kind="local_ollama", model_id__in=["llama3.2", "llama3.2:3b", "lfm3", "lfm3:1.7b"],
    ).update(model_id="qwen3.5:4b-q4_K_M")


class Migration(migrations.Migration):
    dependencies = [("ai", "0021_gemini_provider")]
    operations = [migrations.RunPython(replace_retired_models, migrations.RunPython.noop)]
