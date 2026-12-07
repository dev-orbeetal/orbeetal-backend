from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings

from api.caching import VERSION_KEY
from api.models import FAQ, Inquiry
from config.middleware import MediaWhiteNoiseMiddleware

ORIGIN = "http://localhost:3333"


@override_settings(
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
)
class PublicCacheTests(TestCase):
    def setUp(self):
        cache.clear()
        self.faq = FAQ.objects.create(name="Cached question?", answer="Yes.", sort_order=999)

    def get(self, path="/api/faqs/", **headers):
        return self.client.get(path, HTTP_ORIGIN=ORIGIN, **headers)

    def test_public_get_is_http_cacheable(self):
        response = self.get()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response["Cache-Control"], "public, max-age=60, stale-while-revalidate=600"
        )
        self.assertTrue(response["ETag"].startswith('"'))
        vary = response["Vary"].lower()
        self.assertIn("origin", vary)
        self.assertIn("accept", vary)
        self.assertNotIn("cookie", vary)
        self.assertEqual(response["Access-Control-Allow-Origin"], ORIGIN)

    def test_if_none_match_returns_304_with_cors(self):
        etag = self.get()["ETag"]
        response = self.get(HTTP_IF_NONE_MATCH=etag)
        self.assertEqual(response.status_code, 304)
        self.assertEqual(response.content, b"")
        self.assertEqual(response["ETag"], etag)
        self.assertEqual(response["Access-Control-Allow-Origin"], ORIGIN)
        self.assertIn("max-age=60", response["Cache-Control"])

    def test_revalidation_skips_rendering(self):
        etag = self.get()["ETag"]
        with patch("rest_framework.response.Response.render") as render:
            response = self.get(HTTP_IF_NONE_MATCH=etag)
        self.assertEqual(response.status_code, 304)
        render.assert_not_called()

    def test_legacy_cache_entry_still_serves(self):
        self.get()
        logical = next(
            key.split(":1:", 1)[1]
            for key in cache._cache
            if "public-content:data:" in key
        )
        cache.set(logical, cache.get(logical)["data"], 3600)
        with self.assertNumQueries(0):
            response = self.get()
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Cached question?", response.content)
        self.assertEqual(cache.get(logical)["_v"], 2)

    def test_repeat_get_skips_the_database(self):
        first = self.get()
        with self.assertNumQueries(0):
            second = self.get()
        self.assertEqual(first.content, second.content)

    def test_save_and_delete_invalidate(self):
        first = self.get()
        with self.captureOnCommitCallbacks(execute=True):
            self.faq.answer = "Updated answer."
            self.faq.save()
        second = self.get(HTTP_IF_NONE_MATCH=first["ETag"])
        self.assertEqual(second.status_code, 200)
        self.assertNotEqual(second["ETag"], first["ETag"])
        self.assertIn(b"Updated answer.", second.content)

        with self.captureOnCommitCallbacks(execute=True):
            self.faq.delete()
        self.assertNotIn(b"Cached question?", self.get().content)

    def test_inquiries_do_not_invalidate(self):
        self.get()
        version = cache.get(VERSION_KEY)
        self.assertIsNotNone(version)
        with self.captureOnCommitCallbacks(execute=True):
            Inquiry.objects.create(name="A", email="a@example.com", service="x", message="m")
        self.assertEqual(cache.get(VERSION_KEY), version)

    def test_every_public_endpoint_is_cacheable(self):
        for path in (
            "slides", "projects", "services", "team", "testimonials", "faqs",
            "products", "departments", "clients", "albums", "homepage", "site",
        ):
            with self.subTest(path=path):
                response = self.get(f"/api/{path}/")
                self.assertEqual(response.status_code, 200)
                self.assertIn("public", response["Cache-Control"])
                self.assertEqual(
                    self.get(f"/api/{path}/", HTTP_IF_NONE_MATCH=response["ETag"]).status_code,
                    304,
                )

    def test_private_endpoints_are_not_stored(self):
        staff = get_user_model().objects.create_user("staff", password="pw", is_staff=True)
        anonymous = [
            self.client.get("/api/admin/faqs/"),
            self.client.get("/api/auth/me/"),
            self.client.get("/api/health/"),
            self.client.post("/api/contact/", {}),
        ]
        self.client.force_login(staff)
        signed_in = [self.client.get("/api/admin/faqs/"), self.client.get("/api/auth/me/")]
        self.assertEqual(signed_in[0].status_code, 200)
        for response in anonymous + signed_in:
            with self.subTest(path=response.wsgi_request.path, status=response.status_code):
                self.assertIn("no-store", response["Cache-Control"])
                self.assertIn("private", response["Cache-Control"])
                self.assertFalse(response.has_header("ETag"))


class MediaCacheTests(TestCase):
    def test_uploaded_media_is_immutable(self):
        middleware = MediaWhiteNoiseMiddleware(lambda request: None)
        test = middleware.immutable_file_test
        self.assertTrue(test("", "/media/projects/6c3ff4b421ac436da8383107679fb775.jpg"))
        self.assertFalse(test("", "/media/projects/logo.png"))
