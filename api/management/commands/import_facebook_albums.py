"""Load Facebook albums downloaded with gallery-dl into the CMS.

Each subdirectory of the download root should contain the photos and
gallery-dl JSON sidecars for one post. Folder names 01, 02, … match the
post URLs below. Re-running skips an album whose source URL is already stored.
"""

import json
from io import BytesIO
from pathlib import Path

from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from PIL import Image

from api.models import Album, AlbumPhoto

POSTS = [
    "pfbid02FppX67SRt2uN1Y3o7so4rrMr7cZbsUdEm5mkipbDHq4B7ufXgiDuxEBTd5KwzPaCl",
    "pfbid02hrRybb96jdUwszNMVkMx6YwrKY65NB9g34MFv3o1N3yQ7dMMZj3TLWq24RdsxvsUl",
    "pfbid0e16bo7y3oxgy9664Mrbh9tSakjFFmBM8jkporpeQjYP9DSEaNKtVzQpsqxVD5Qcxl",
    "pfbid08T3YgFQH3tNo8Ms2wTRgbTZRtWTZNtv4GXYER1uhUdVd1QS4TNZkHVvJgK7ZTYGzl",
    "pfbid02KhnvENZ4V1GFgrxihwMPHY2zbXxREFUFERqXaBSxj5v28fasoTnqbrUVH1U7PKUfl",
    "pfbid02YBxw3VqiLivXF5W9TUiFnFPsEcQrEaHAtfUquZz9DykQfRg5v7DZfMzH11wR2KT8l",
    "pfbid0XVSz4J6PWMqHNSJrApi9JmrR7xKNJzik7GMgGgd5SVDdWXx7qt5VXfK8LMKFtiejl",
    "pfbid0vmqCSHPeoG3ri6BU3KViLjJgMudC8VsAPbgktjRN7EAmniw41zem9UCCQ6oM3zA7l",
]


def post_url(token):
    return f"https://www.facebook.com/Orbeetal/posts/{token}"


def album_copy(folder):
    metas = []
    for path in folder.glob("*.json"):
        try:
            metas.append(json.loads(path.read_text()))
        except json.JSONDecodeError:
            continue
    metas.sort(key=lambda item: item.get("num") or 0)
    text = ""
    if metas:
        text = (metas[0].get("post_text") or "").strip()
    title = text.split("\n", 1)[0].strip() if text else ""
    if not title:
        title = (metas[0].get("title") if metas else "") or "Orbeetal"
    return title[:255], text


def ordered_photos(folder):
    numbers = {}
    for path in folder.glob("*.json"):
        try:
            data = json.loads(path.read_text())
        except json.JSONDecodeError:
            continue
        numbers[str(data.get("id"))] = data.get("num") or 0
    photos = list(folder.glob("*.jpg"))
    photos.sort(key=lambda path: (numbers.get(path.stem, 9999), path.name))
    return photos


def jpeg_bytes(path):
    with Image.open(path) as image:
        image = image.convert("RGB")
        image.thumbnail((2000, 2000))
        buffer = BytesIO()
        image.save(buffer, format="JPEG", quality=85, optimize=True)
        return buffer.getvalue()


class Command(BaseCommand):
    help = "Import gallery-dl Facebook post folders as homepage albums."

    def add_arguments(self, parser):
        parser.add_argument("root", help="Directory of numbered gallery-dl folders")

    def handle(self, *args, **options):
        root = Path(options["root"])
        if not root.is_dir():
            self.stderr.write(f"Not a directory: {root}")
            return
        created = 0
        for index, token in enumerate(POSTS, start=1):
            folder = root / f"{index:02d}"
            url = post_url(token)
            if Album.objects.filter(source_url=url).exists():
                self.stdout.write(f"skip {folder.name} (already imported)")
                continue
            photos = ordered_photos(folder)
            if not photos:
                self.stdout.write(f"skip {folder.name} (no photos)")
                continue
            title, description = album_copy(folder)
            album = Album.objects.create(
                name=title,
                description=description,
                source_url=url,
                is_active=True,
                sort_order=index,
            )
            for order, path in enumerate(photos):
                content = ContentFile(jpeg_bytes(path), name=f"{path.stem}.jpg")
                AlbumPhoto.objects.create(album=album, image=content, sort_order=order)
            created += 1
            self.stdout.write(f"added {album.name} ({len(photos)} photos)")
        self.stdout.write(self.style.SUCCESS(f"Imported {created} albums."))
