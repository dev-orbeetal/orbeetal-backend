"""Caching for the public, read-only CMS endpoints.

Serialized public data is cached server-side under a key that includes a
global content version. Any save or delete of a CMS model bumps the version
once the transaction commits, so every public endpoint is rebuilt on its next
request. The cached value also stores the body ETag. A repeat visit that
sends If-None-Match can return 304 without rendering the JSON again.
Browsers get a short max-age plus that ETag.
"""

import hashlib
import logging
import uuid

from django.core.cache import cache
from django.db import transaction
from django.db.models.signals import post_delete, post_migrate, post_save
from django.utils.cache import (
    add_never_cache_headers,
    get_conditional_response,
    patch_cache_control,
    set_response_etag,
)
from rest_framework.response import Response

logger = logging.getLogger(__name__)

VERSION_KEY = "public-content:version"
DATA_TIMEOUT = 60 * 60  # Seconds. Invalidation is by version; this bounds stale entries.
BROWSER_MAX_AGE = 60
BROWSER_STALE_WHILE_REVALIDATE = 600

# Models no public endpoint reads. Every other model in the app invalidates.
UNCACHED_MODELS = {"Inquiry"}


def content_version():
    try:
        return cache.get_or_set(VERSION_KEY, lambda: uuid.uuid4().hex, None)
    except Exception:
        logger.exception("Could not read the public content version.")
        return None


def bump_content_version(**_kwargs):
    # A fresh random token (not a counter) can never collide with an old one,
    # even if the cache lost the key in between.
    try:
        cache.set(VERSION_KEY, uuid.uuid4().hex, None)
    except Exception:
        logger.exception("Could not bump the public content version.")


def _content_changed(sender, using=None, **_kwargs):
    # Bump after commit; bumping inside the transaction would let a concurrent
    # request cache the old rows under the new version.
    transaction.on_commit(bump_content_version, using=using)


def connect_invalidation(app_config):
    for model in app_config.get_models():
        if model.__name__ in UNCACHED_MODELS:
            continue
        uid = f"public-cache:{model._meta.label}"
        post_save.connect(_content_changed, sender=model, dispatch_uid=f"{uid}:save")
        post_delete.connect(_content_changed, sender=model, dispatch_uid=f"{uid}:delete")
    # Data migrations may use QuerySet.update(), which sends no signals.
    post_migrate.connect(bump_content_version, sender=app_config, dispatch_uid="public-cache:migrate")


def _data_key(request, version):
    # Serializers build absolute media URLs, so scheme and host are part of the key.
    url = request.build_absolute_uri(request.path)
    return "public-content:data:" + hashlib.md5(f"{version}|{url}".encode()).hexdigest()


def _cached_entry(value):
    # Older entries stored the serializer data on its own. Those still serve;
    # the next render rewrites them with an ETag.
    if isinstance(value, dict) and value.get("_v") == 2 and "etag" in value:
        return value
    return None


def _remember(key, data, etag):
    try:
        cache.set(key, {"_v": 2, "data": data, "etag": etag}, DATA_TIMEOUT)
    except Exception:
        logger.exception("Could not cache public data.")


class PublicCacheMixin:
    """Cache a public GET view's data server-side and make it HTTP-cacheable."""

    def get(self, request, *args, **kwargs):
        version = content_version()
        if version is None:
            return super().get(request, *args, **kwargs)
        key = _data_key(request, version)
        try:
            cached = cache.get(key)
        except Exception:
            logger.exception("Could not read cached public data.")
            cached = None
        entry = _cached_entry(cached)
        if entry is not None:
            response = Response(entry["data"])
            response._public_etag = entry["etag"]
            return response
        if cached is not None:
            response = Response(cached)
            response._public_cache_key = key
            return response
        response = super().get(request, *args, **kwargs)
        if response.status_code == 200:
            response._public_cache_key = key
        return response

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        if request.method not in ("GET", "HEAD") or response.status_code != 200:
            return response
        patch_cache_control(
            response,
            public=True,
            max_age=BROWSER_MAX_AGE,
            stale_while_revalidate=BROWSER_STALE_WHILE_REVALIDATE,
        )
        etag = getattr(response, "_public_etag", None)
        if etag:
            response["ETag"] = etag
            conditional = get_conditional_response(request, etag=etag, response=response)
            if conditional is not response:
                return conditional
            response.render()
            return response
        response.render()
        set_response_etag(response)
        key = getattr(response, "_public_cache_key", None)
        etag = response.headers.get("ETag")
        if key and etag:
            _remember(key, response.data, etag)
        return get_conditional_response(request, etag=etag, response=response)


class ApiNoStoreMiddleware:
    """Mark API responses uncacheable unless the view chose its own policy."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if request.path.startswith("/api/") and not response.has_header("Cache-Control"):
            add_never_cache_headers(response)
        return response
