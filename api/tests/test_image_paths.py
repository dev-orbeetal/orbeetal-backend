from pathlib import Path

from django.test import SimpleTestCase

from api.image_paths import (
    align_named_icons,
    align_static_fallbacks,
    choose_existing,
    rewrite_image_tree,
    static_image_path,
)
from api.management.commands.seed_content import (
    CLIENTS,
    DEPARTMENTS,
    HOMEPAGE,
    PRODUCTS,
    PROJECTS,
    SERVICES,
    SLIDES,
    TEAM_MEMBERS,
    TESTIMONIALS,
)

PUBLIC = Path(__file__).resolve().parents[3] / "frontend" / "public"


def _collect(node, found):
    if isinstance(node, str):
        path = static_image_path(node)
        if path:
            found.add(path)
    elif isinstance(node, list):
        for item in node:
            _collect(item, found)
    elif isinstance(node, dict):
        for item in node.values():
            _collect(item, found)


class ImagePathTests(SimpleTestCase):
    def test_missing_png_uses_the_jpg_of_the_same_picture(self):
        exists = lambda path: path == "/images/mayeen.jpg"
        self.assertEqual(choose_existing("/images/mayeen.png", exists), "/images/mayeen.jpg")

    def test_existing_file_keeps_its_extension(self):
        exists = lambda path: path == "/images/cloudx.png"
        self.assertEqual(choose_existing("/images/cloudx.png", exists), "/images/cloudx.png")

    def test_prefers_jpg_when_several_replacements_exist(self):
        have = {"/images/a.jpg", "/images/a.webp"}
        self.assertEqual(
            choose_existing("/images/a.png", lambda path: path in have),
            "/images/a.jpg",
        )

    def test_preserves_the_cache_query(self):
        exists = lambda path: path == "/images/departments/marketing.jpg"
        self.assertEqual(
            choose_existing("/images/departments/marketing.gif?v=2", exists),
            "/images/departments/marketing.jpg?v=2",
        )

    def test_leaves_media_library_markers_and_prose_alone(self):
        exists = lambda path: False
        self.assertEqual(choose_existing("/media/albums/a.png", exists), "/media/albums/a.png")
        self.assertEqual(choose_existing("library:4", exists), "library:4")
        self.assertEqual(choose_existing("See the png export.", exists), "See the png export.")

    def test_rewrites_nested_icons_only(self):
        exists = lambda path: path == "/images/ai.jpg"
        rewritten = rewrite_image_tree(
            {"title": "AI", "icon": "/images/ai.png", "body": "Ships a .png"},
            exists,
        )
        self.assertEqual(rewritten["icon"], "/images/ai.jpg")
        self.assertEqual(rewritten["body"], "Ships a .png")

    def test_alignment_updates_the_extension_and_keeps_other_fields(self):
        class Row:
            image_fallback = "/images/mayeen.png"
            description = "Already written by an editor."

        row = Row()
        changed = align_static_fallbacks(
            row,
            {
                "name": "Md. Mayeen Uddin",
                "image_fallback": "/images/mayeen.jpg",
                "description": "Seed copy that must not replace the editor.",
            },
        )
        self.assertTrue(changed)
        self.assertEqual(row.image_fallback, "/images/mayeen.jpg")
        self.assertEqual(row.description, "Already written by an editor.")

    def test_alignment_does_not_replace_a_different_picture(self):
        class Row:
            image_fallback = "/images/custom-photo.jpg"

        row = Row()
        self.assertFalse(
            align_static_fallbacks(row, {"image_fallback": "/images/mayeen.jpg"})
        )
        self.assertEqual(row.image_fallback, "/images/custom-photo.jpg")

    def test_named_icons_follow_the_seed_extension(self):
        items, changed = align_named_icons(
            [{"title": "AI Powered Solutions", "icon": "/images/ai.png", "stack": []}],
            [{"title": "AI Powered Solutions", "icon": "/images/ai.jpg"}],
        )
        self.assertTrue(changed)
        self.assertEqual(items[0]["icon"], "/images/ai.jpg")
        self.assertEqual(items[0]["stack"], [])

    def test_seeded_stock_images_exist_in_the_frontend(self):
        found = set()
        for group in (
            SLIDES,
            PROJECTS,
            SERVICES,
            TEAM_MEMBERS,
            TESTIMONIALS,
            PRODUCTS,
            DEPARTMENTS,
            CLIENTS,
            HOMEPAGE,
        ):
            _collect(group, found)
        missing = sorted(path for path in found if not (PUBLIC / path.lstrip("/")).is_file())
        self.assertEqual(missing, [])
