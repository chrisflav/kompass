"""``manage.py migrate_material_to_equipment`` — copy the old material data into equipment.

The old ``material`` app is only reachable through the Django admin, which goes
away in 3.0. This command copies its data into the ``equipment`` app. It is
optional and nothing runs it automatically. Without ``--apply`` it only prints
what it would do.

Mapping:

====================================  ==============================================
material                              equipment
====================================  ==============================================
``MaterialCategory``                  ``Tag`` (``legacy_category_id``)
``MaterialCategory.name``             ``Tag.name``
``MaterialPart``                      ``ProductType`` (``legacy_material_id``)
``MaterialPart.name``                 ``ProductType.name``
``MaterialPart.description``          ``ProductType.description``
``MaterialPart.lifetime``             ``ProductType.usage_years`` (0 becomes empty)
``MaterialPart.photo``                ``ProductType.photo`` (the same file)
``MaterialPart.material_cat``         ``ProductType.tags``
``MaterialPart.quantity``             that many ``Part`` rows (``legacy_material_id``)
``MaterialPart.buy_date``             ``Part.buy_date`` of each piece
``Ownership`` (``count`` pieces)      ``count`` pieces with ``Part.holder`` = owner,
                                      each with a ``CustodyEvent`` (transfer)
====================================  ==============================================

Pieces not covered by an ownership are created without a holder. Material has
no PSA marking, serial numbers, inspections, retirement, locations, owner
groups, loans or reservations, so those stay empty (``is_psa`` false,
``status`` active, inspection interval the default). Nothing is dropped.

Rows that do not map cleanly are reported as warnings:

* an ownership whose member no longer exists: its pieces get no holder
  (``Part.holder`` is ``SET_NULL``);
* an ownership with a count of zero or less: skipped;
* ownerships counting more pieces than the part's quantity: one piece per
  owned piece is created, so the stock grows to the owned total;
* a part with no pieces at all: the type is created without pieces;
* a lifetime of zero years: the type gets no usage period.

Every created row records the id of its material row, so a second run skips
what was migrated already. A material part is migrated once: later changes to
it are not carried over.
"""

from django.core.management.base import BaseCommand
from django.core.management.base import CommandError
from django.db import transaction
from equipment.models import CustodyEvent
from equipment.models import Location
from equipment.models import Part
from equipment.models import ProductType
from equipment.models import Size
from equipment.models import Tag
from material.models import MaterialCategory
from material.models import MaterialPart
from material.models import Ownership
from members.models import Member


class DryRun(Exception):
    """Raised to roll back a dry run."""


def existing_data():
    """Equipment inventory that did not come from material, as ``{kind: count}``."""
    counts = {
        "tags": Tag.objects.filter(legacy_category_id__isnull=True).count(),
        "product types": ProductType.objects.filter(legacy_material_id__isnull=True).count(),
        "pieces": Part.objects.filter(legacy_material_id__isnull=True).count(),
        "sizes": Size.objects.count(),
        "locations": Location.objects.count(),
    }
    return {kind: count for kind, count in counts.items() if count}


class Command(BaseCommand):
    help = (
        "Copy the data of the old material app into the equipment app: categories become "
        "tags, material parts become product types, and their quantity becomes pieces, held "
        "by the owners of the ownerships. Material has no inspections, retirement, PSA IDs, "
        "locations, owner groups or loans; those stay empty. Ownerships of deleted members "
        "give pieces without a holder; ownerships with a count of zero or less are skipped. "
        "Dry run unless --apply is given. Rows migrated before are skipped."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--apply",
            action="store_true",
            help="Write the equipment rows, in one transaction. Without it nothing is written.",
        )
        parser.add_argument(
            "--allow-existing",
            action="store_true",
            help="Migrate even though equipment already has tags, types, pieces, sizes or "
            "locations that did not come from material.",
        )

    def handle(self, *args, **options):
        apply = options["apply"]
        existing = existing_data()
        if existing:
            listed = ", ".join(f"{count} {kind}" for kind, count in existing.items())
            if apply and not options["allow_existing"]:
                raise CommandError(
                    f"equipment already has data that did not come from material ({listed}); "
                    "pass --allow-existing to migrate anyway"
                )
            self.warnings = [f"equipment already has data not from material: {listed}"]
        else:
            self.warnings = []
        self.counts = dict.fromkeys(
            [
                "tags",
                "product types",
                "pieces",
                "held pieces",
                "skipped categories",
                "skipped parts",
            ],
            0,
        )
        try:
            with transaction.atomic():
                self.migrate()
                if not apply:
                    raise DryRun
        except DryRun:
            pass
        self.report(apply)

    def migrate(self):
        tags = dict(
            Tag.objects.filter(legacy_category_id__isnull=False).values_list(
                "legacy_category_id", "pk"
            )
        )
        for category in MaterialCategory.objects.order_by("pk"):
            if category.pk in tags:
                self.counts["skipped categories"] += 1
                continue
            tags[category.pk] = Tag.objects.create(
                name=category.name, legacy_category_id=category.pk
            ).pk
            self.counts["tags"] += 1

        done = set(
            ProductType.objects.filter(legacy_material_id__isnull=False).values_list(
                "legacy_material_id", flat=True
            )
        )
        member_ids = set(Member._base_manager.values_list("pk", flat=True))
        parts = MaterialPart.objects.order_by("pk").prefetch_related("material_cat")
        for material in parts:
            if material.pk in done:
                self.counts["skipped parts"] += 1
                continue
            self.migrate_part(material, tags, member_ids)

    def migrate_part(self, material, tags, member_ids):
        label = f"material part {material.pk} ({material.name})"
        usage_years = int(material.lifetime)
        if usage_years <= 0:
            self.warnings.append(f"{label}: lifetime {usage_years} years, no usage period set")
        product_type = ProductType.objects.create(
            name=material.name,
            description=material.description,
            usage_years=usage_years if usage_years > 0 else None,
            photo=material.photo.name,
            legacy_material_id=material.pk,
        )
        product_type.tags.set([tags[category.pk] for category in material.material_cat.all()])
        self.counts["product types"] += 1

        owned = 0
        # ``owner_id``, not ``owner``: a member deleted without the database
        # cascading leaves the id of a row that no longer exists.
        ownerships = Ownership.objects.filter(material=material).order_by("pk")
        for ownership in ownerships:
            if ownership.count <= 0:
                self.warnings.append(
                    f"{label}: ownership {ownership.pk} counts {ownership.count} pieces, skipped"
                )
                continue
            holder_id = ownership.owner_id
            if holder_id not in member_ids:
                self.warnings.append(
                    f"{label}: ownership {ownership.pk} belongs to deleted member {holder_id}, "
                    f"its {ownership.count} pieces get no holder"
                )
                holder_id = None
            self.create_pieces(material, product_type, ownership.count, holder_id)
            owned += ownership.count

        rest = material.quantity - owned
        if rest < 0:
            self.warnings.append(
                f"{label}: quantity {material.quantity}, but owners have {owned} pieces; "
                f"{owned} pieces created"
            )
        self.create_pieces(material, product_type, max(rest, 0), None)
        if max(material.quantity, owned) == 0:
            self.warnings.append(f"{label}: no pieces, type created without pieces")

    def create_pieces(self, material, product_type, count, holder_id):
        for _index in range(count):
            part = Part.objects.create(
                product_type=product_type,
                buy_date=material.buy_date,
                holder_id=holder_id,
                legacy_material_id=material.pk,
            )
            self.counts["pieces"] += 1
            if holder_id is not None:
                # The holder is a cache of the latest custody event.
                CustodyEvent.objects.create(
                    part=part, kind=CustodyEvent.TRANSFER, to_member_id=holder_id
                )
                self.counts["held pieces"] += 1

    def report(self, apply):
        if apply:
            self.stdout.write("Migrated material to equipment:")
        else:
            self.stdout.write("Dry run, nothing written. Would migrate:")
        for kind, count in self.counts.items():
            self.stdout.write(f"  {kind}: {count}")
        if self.warnings:
            self.stdout.write(self.style.WARNING(f"{len(self.warnings)} warnings:"))
            for warning in self.warnings:
                self.stdout.write(self.style.WARNING(f"  {warning}"))
        if not apply:
            self.stdout.write("Run with --apply to write these rows.")
