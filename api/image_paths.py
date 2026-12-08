"""Resolve CMS image paths when the file extension drifted.

Stock photos live in the frontend's public folder. Several were converted from
PNG to JPG, while existing database rows kept the old path because seeding
does not overwrite a row that already has content. The page then requests a
file that is not there. These helpers retarget a path only when it is the same
picture with another extension, and leave uploaded media, library markers, and
deliberate replacements alone.
"""

IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".webp", ".png", ".gif", ".svg", ".avif")


def image_extension(path):
    lower = path.lower()
    for extension in IMAGE_EXTENSIONS:
        if lower.endswith(extension):
            return extension
    return ""


def static_image_path(value):
    """Site-relative stock image, without its query string. Empty otherwise."""
    if not isinstance(value, str):
        return ""
    path = value.strip().split("?", 1)[0]
    if not path.startswith("/") or path.startswith("/media/") or path.startswith("//"):
        return ""
    if not image_extension(path):
        return ""
    return path


def image_stem(value):
    path = static_image_path(value)
    extension = image_extension(path)
    if not extension:
        return ""
    return path[: -len(extension)].casefold()


def same_image_stem(left, right):
    stem = image_stem(left)
    return bool(stem) and stem == image_stem(right)


def choose_existing(value, exists):
    """Keep a path that loads. Otherwise use the same picture in a preferred format."""
    path = static_image_path(value)
    if not path:
        return value
    query = value.strip()[len(path) :]
    if exists(path):
        return value
    stem = path[: -len(image_extension(path))]
    for extension in IMAGE_EXTENSIONS:
        candidate = stem + extension
        if candidate != path and exists(candidate):
            return candidate + query
    return value


def rewrite_image_tree(node, exists):
    if isinstance(node, str):
        return choose_existing(node, exists)
    if isinstance(node, list):
        return [rewrite_image_tree(item, exists) for item in node]
    if isinstance(node, dict):
        return {key: rewrite_image_tree(item, exists) for key, item in node.items()}
    return node


def align_static_fallbacks(obj, payload):
    """Point stored stock paths at the seeded file when only the extension differs."""
    changed = False
    for key, seeded in payload.items():
        if not isinstance(seeded, str) or not hasattr(obj, key):
            continue
        current = getattr(obj, key)
        if not isinstance(current, str) or current == seeded:
            continue
        if same_image_stem(current, seeded):
            setattr(obj, key, seeded)
            changed = True
    return changed


def align_named_icons(items, seeded_items):
    """Return (items, changed). Matches entries by title and retargets icon paths."""
    if not isinstance(items, list):
        return items, False
    seeded = {}
    for item in seeded_items or []:
        if isinstance(item, dict):
            seeded[str(item.get("title") or "").strip().casefold()] = item.get("icon") or ""
    changed = False
    updated = []
    for item in items:
        if not isinstance(item, dict):
            updated.append(item)
            continue
        item = dict(item)
        wanted = seeded.get(str(item.get("title") or "").strip().casefold())
        current = item.get("icon") or ""
        if wanted and wanted != current and same_image_stem(current, wanted):
            item["icon"] = wanted
            changed = True
        updated.append(item)
    return (updated if changed else items), changed
