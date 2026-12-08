from pathlib import Path

from django.apps import apps
from django.core.management.base import BaseCommand, CommandError
from django.db import models

from api.image_paths import choose_existing, rewrite_image_tree, static_image_path


class Command(BaseCommand):
    help = (
        "Point stored stock image paths at a file that exists when only the "
        "extension is wrong. Uploaded media is left untouched."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--public-dir",
            help="Frontend public directory. Defaults to ../frontend/public when it exists.",
        )
        parser.add_argument(
            "--origin",
            help="Public site origin to probe, for example https://www.orbeetal.com.",
        )

    def handle(self, *args, **options):
        exists = self._probe(options["public_dir"], options["origin"])
        updated = 0
        for model in apps.get_app_config("api").get_models():
            fields = [
                field
                for field in model._meta.concrete_fields
                if isinstance(field, (models.CharField, models.TextField, models.JSONField))
            ]
            if not fields:
                continue
            for obj in model.objects.all().order_by("pk"):
                changed = []
                for field in fields:
                    value = getattr(obj, field.name)
                    if isinstance(field, models.JSONField):
                        fixed = rewrite_image_tree(value, exists)
                    elif isinstance(value, str) and static_image_path(value):
                        fixed = choose_existing(value, exists)
                    else:
                        continue
                    if fixed != value:
                        setattr(obj, field.name, fixed)
                        changed.append(field.name)
                        if isinstance(value, str):
                            self.stdout.write(
                                f"{model.__name__} {obj.pk} {field.name}: {value} -> {fixed}"
                            )
                        else:
                            self.stdout.write(
                                f"{model.__name__} {obj.pk} {field.name}: updated nested image paths"
                            )
                if changed:
                    obj.save(update_fields=changed)
                    updated += 1
        self.stdout.write(self.style.SUCCESS(f"Image paths repaired on {updated} records."))

    def _probe(self, public_dir, origin):
        if public_dir and origin:
            raise CommandError("Pass either --public-dir or --origin, not both.")
        if origin:
            return _http_probe(origin.rstrip("/"))
        root = Path(public_dir) if public_dir else Path(__file__).resolve().parents[4] / "frontend" / "public"
        if not root.is_dir():
            raise CommandError(f"No public directory at {root}. Pass --public-dir or --origin.")
        root = root.resolve()

        def exists(path):
            candidate = (root / path.lstrip("/")).resolve()
            return candidate.is_file() and root in candidate.parents

        return exists


def _http_probe(origin):
    import urllib.error
    import urllib.request

    cache = {}

    def exists(path):
        url = origin + path
        if url not in cache:
            request = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "orbeetal-image-repair"})
            try:
                with urllib.request.urlopen(request, timeout=20) as response:
                    cache[url] = response.status == 200
            except urllib.error.HTTPError as exc:
                cache[url] = exc.code == 200
            except Exception:
                cache[url] = False
        return cache[url]

    return exists
