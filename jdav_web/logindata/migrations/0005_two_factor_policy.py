import django.db.models.deletion
from django.conf import settings
from django.db import migrations
from django.db import models


class Migration(migrations.Migration):
    dependencies = [
        ("auth", "0012_alter_user_first_name_max_length"),
        ("logindata", "0004_two_factor"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="GroupTwoFactorPolicy",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                (
                    "requirement",
                    models.CharField(
                        choices=[
                            ("inherit", "Inherit"),
                            ("required", "Required"),
                            ("not_required", "Not required"),
                        ],
                        default="inherit",
                        max_length=20,
                        verbose_name="Two-factor authentication",
                    ),
                ),
                (
                    "group",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="two_factor_policy",
                        to="auth.group",
                    ),
                ),
            ],
            options={
                "verbose_name": "Two-factor authentication",
                "verbose_name_plural": "Two-factor authentication",
                "default_permissions": (),
            },
        ),
        migrations.CreateModel(
            name="UserTwoFactorPolicy",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                (
                    "requirement",
                    models.CharField(
                        choices=[
                            ("inherit", "Inherit"),
                            ("required", "Required"),
                            ("not_required", "Not required"),
                        ],
                        default="inherit",
                        max_length=20,
                        verbose_name="Two-factor authentication",
                    ),
                ),
                (
                    "user",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="two_factor_policy",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "verbose_name": "Two-factor authentication",
                "verbose_name_plural": "Two-factor authentication",
                "default_permissions": (),
            },
        ),
    ]
