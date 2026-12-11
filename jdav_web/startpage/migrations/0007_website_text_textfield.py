# website_text was a django-markdownx MarkdownxField, a TextField subclass that
# only changed the admin's form widget. 0001_initial now names the TextField
# directly, since markdownx is no longer installed; these operations record the
# switch and change nothing in the database.

from django.db import migrations
from django.db import models


class Migration(migrations.Migration):
    dependencies = [
        ("startpage", "0006_faq_model"),
    ]

    operations = [
        migrations.AlterField(
            model_name="post",
            name="website_text",
            field=models.TextField(blank=True, default="", verbose_name="website text"),
        ),
        migrations.AlterField(
            model_name="section",
            name="website_text",
            field=models.TextField(blank=True, default="", verbose_name="website text"),
        ),
    ]
