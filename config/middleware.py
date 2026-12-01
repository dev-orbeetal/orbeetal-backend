import os
import re

from django.conf import settings as django_settings
from whitenoise.middleware import WhiteNoiseMiddleware

# Uploads are saved as <uuid4 hex>.<ext> (api.models._media_upload), so a
# media URL never points at different bytes and can be cached forever.
UPLOADED_NAME = re.compile(r"/[0-9a-f]{32}\.[a-z0-9]+$")


class MediaWhiteNoiseMiddleware(WhiteNoiseMiddleware):
    """Serve collected static files and uploaded media from Gunicorn."""

    def __init__(self, get_response, settings=django_settings):
        super().__init__(get_response, settings)
        self.media_prefix = None
        media_root = getattr(settings, "MEDIA_ROOT", None)
        media_url = getattr(settings, "MEDIA_URL", None)
        if media_root and media_url:
            os.makedirs(media_root, exist_ok=True)
            prefix = media_url if str(media_url).startswith("/") else f"/{media_url}"
            self.media_prefix = prefix
            self.add_files(str(media_root), prefix=prefix)

    def immutable_file_test(self, path, url):
        if self.media_prefix and url.startswith(self.media_prefix):
            return bool(UPLOADED_NAME.search(url))
        return super().immutable_file_test(path, url)
