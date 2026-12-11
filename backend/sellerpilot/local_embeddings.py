"""Optional sentence vector adapter restricted to the configured loopback Ollama."""
import json
from math import isfinite, sqrt
from threading import Lock
from urllib.error import URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

LOCAL_INFERENCE = Lock()


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def embeddings(settings, texts):
    model = settings.embedding_model
    if (not model or model.casefold().endswith(("cloud", "remote")) or "/" in model or not texts
            or not LOCAL_INFERENCE.acquire(blocking=False)):
        return None
    try:
        base = str(settings.ollama_url).rstrip("/")
        opener = build_opener(ProxyHandler({}), NoRedirect)
        with opener.open(base + "/api/tags", timeout=3) as response:
            models = json.loads(response.read(1_000_000)).get("models", [])
        qualified = (model, model + ":latest")
        if not any(item.get("name") in qualified and item.get("size", 0) > 0
                   and not (item.get("remote_model") or item.get("remote_host")) for item in models):
            return None
        body = json.dumps({"model": model, "input": texts, "truncate": True,
                           "keep_alive": f"{settings.ollama_keep_alive_seconds}s"}).encode()
        request = Request(base + "/api/embed", data=body, headers={"Content-Type": "application/json"})
        with opener.open(request, timeout=6) as response:
            values = json.loads(response.read(8_000_000))["embeddings"]
        if len(values) != len(texts) or not values[0] or len(values[0]) > 4096:
            return None
        length = len(values[0])
        output = []
        for vector in values:
            if len(vector) != length or not all(isinstance(n, (int, float)) and isfinite(n) for n in vector):
                return None
            norm = sqrt(sum(n * n for n in vector))
            if not norm or not isfinite(norm):
                return None
            output.append([n / norm for n in vector])
        return output
    except (URLError, TimeoutError, ValueError, KeyError, TypeError, OSError, OverflowError):
        return None
    finally:
        LOCAL_INFERENCE.release()
