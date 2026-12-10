"""Vision AI clients: local Ollama + any OpenAI-compatible API.

Stdlib-only HTTP (urllib) so the app runs anywhere Python does.
Images are down-scaled with Pillow (if available) before upload to
keep requests fast/cheap.
"""
import base64, io, json, re, urllib.request, urllib.error

PROMPT_TEMPLATE = """Look at this image and invent a short, descriptive filename for it.

Rules:
- Name it after the MAIN subject(s): objects, people, animals, place, activity.
- {style}
- Include distinctive details when visible: colour, breed/type, location cues.
- No file extension, no quotes, no preamble. Filename only, nothing else.
- Example good names: {examples}

Reply with ONLY the filename, e.g. golden-retriever-puppy-in-grass"""

def build_prompt(sep="-", max_words=6, style=""):
    s = sep if sep in ("-", "_") else "-"
    joiner = "hyphen" if s == "-" else "underscore"
    examples = (f"red-double-decker-bus-london-street" if s == "-"
                else "red_double_decker_bus_london_street")
    extra = style.strip() or f"{max_words} words or fewer, words joined by {joiner}s, lowercase."
    return PROMPT_TEMPLATE.format(style=extra, examples=examples)

PROMPT_FULL_TEMPLATE = """Look at this image. Reply with ONLY a JSON object (no markdown, no extra text):
{{"filename": "...", "description": "...", "keywords": ["...", "..."]}}

Rules:
- "filename": short descriptive name of the MAIN subject(s) — objects, people, animals, place, activity. {style}
- "description": one clear sentence describing the image (who/what/where, notable details).
- "keywords": 3-8 short keyword phrases useful as photo tags.
- No file extension in "filename".
Example: {{"filename": "golden-retriever-puppy-in-grass", "description": "A golden retriever puppy lying in green grass looking at the camera.", "keywords": ["golden retriever", "puppy", "dog", "grass", "pet"]}}"""

def build_prompt_full(sep="-", max_words=6, style=""):
    s = sep if sep in ("-", "_") else "-"
    joiner = "hyphen" if s == "-" else "underscore"
    extra = style.strip() or f"{max_words} words or fewer, words joined by {joiner}s, lowercase."
    return PROMPT_FULL_TEMPLATE.format(style=extra)

def parse_full(text: str, fallback_stem: str = "") -> dict:
    """Parse a describe_full reply into {filename, description, keywords}.
    Tolerates plain-name replies by synthesising description/keywords."""
    out = {"filename": "", "description": "", "keywords": []}
    if text:
        t = text.strip()
        m = t[t.find("{"):t.rfind("}") + 1] if "{" in t and "}" in t else ""
        if m:
            try:
                obj = json.loads(m)
                out["filename"] = str(obj.get("filename") or obj.get("name") or "")
                out["description"] = str(obj.get("description") or obj.get("caption") or "")
                kw = obj.get("keywords") or obj.get("tags") or []
                out["keywords"] = [str(k).strip() for k in kw if str(k).strip()][:10] if isinstance(kw, list) else [str(kw)]
            except Exception:
                pass
        if not out["filename"]:
            out["filename"] = _clean_reply(text)
    if not out["filename"]:
        out["filename"] = fallback_stem
    if not out["description"] and out["filename"]:
        out["description"] = re.sub(r'[-_]+', ' ', out["filename"]).strip().capitalize() + "."
    if not out["keywords"] and out["filename"]:
        words = re.sub(r'^\d{4}-\d{2}-\d{2}[-_]', '', out["filename"])
        out["keywords"] = [w for w in re.split(r'[-_\s]+', words) if w]
    return out

def encode_image(path: str, max_dim: int = 1024, quality: int = 82) -> str:
    """base64 JPEG, down-scaled. Falls back to the raw file bytes if Pillow fails."""
    try:
        from PIL import Image
        with Image.open(path) as im:
            im = im.convert("RGB")
            im.thumbnail((max_dim, max_dim))
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=quality)
            return base64.b64encode(buf.getvalue()).decode()
    except Exception:
        with open(path, "rb") as f:
            return base64.b64encode(f.read()).decode()

def _post(url, payload, headers=None, timeout=180):
    data = json.dumps(payload).encode()
    req = urllib.request.Request(url, data=data, method="POST")
    req.add_header("Content-Type", "application/json")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")[:500]
        raise RuntimeError(f"HTTP {e.code} from {url}\n{body}") from e
    except urllib.error.URLError as e:
        raise RuntimeError(f"Could not reach {url}\nIs the server/model running? ({e.reason})") from e

def _clean_reply(text: str) -> str:
    text = (text or "").strip()
    # Models sometimes wrap JSON despite instructions: {"filename": "..."}
    if text.startswith("{"):
        try:
            obj = json.loads(text)
            for k in ("filename", "name", "file_name", "title"):
                if obj.get(k):
                    return str(obj[k])
        except Exception:
            pass
    text = text.splitlines()[0] if text else ""
    return text.strip().strip('"').strip("`").strip()

class _DescribeFull:
    """Mixin: describe_full() on top of each client's describe()."""
    def describe_full(self, image_b64: str, prompt: str) -> dict:
        return parse_full(self.describe(image_b64, prompt))

class OllamaClient(_DescribeFull):
    """Local models via Ollama: https://ollama.com  (try: llava, qwen2.5-vl, llama3.2-vision)"""
    def __init__(self, base_url="http://localhost:11434", model="llava", timeout=300):
        self.base = base_url.rstrip("/"); self.model = model; self.timeout = timeout
    def describe(self, image_b64: str, prompt: str) -> str:
        out = _post(f"{self.base}/api/chat", {
            "model": self.model, "stream": False,
            "messages": [{"role": "user", "content": prompt, "images": [image_b64]}],
        }, timeout=self.timeout)
        return _clean_reply(out.get("message", {}).get("content", ""))
    def test(self) -> str:
        req = urllib.request.Request(f"{self.base}/api/tags")
        with urllib.request.urlopen(req, timeout=10) as r:
            tags = json.loads(r.read().decode()).get("models", [])
        names = [t.get("name", "") for t in tags]
        if self.model not in names and names:
            return f"Connected. Installed models: {', '.join(names[:8])} (yours: {self.model})"
        return "Connected to Ollama."

class OpenAICompatClient(_DescribeFull):
    """OpenAI, OpenRouter, LM Studio, llama.cpp-server, etc. — anything
    exposing POST /chat/completions with vision."""
    def __init__(self, base_url="https://api.openai.com/v1", model="gpt-4o-mini",
                 api_key="", timeout=180):
        self.base = base_url.rstrip("/"); self.model = model
        self.api_key = api_key; self.timeout = timeout
    def describe(self, image_b64: str, prompt: str) -> str:
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        out = _post(f"{self.base}/chat/completions", {
            "model": self.model, "temperature": 0.2, "max_tokens": 80,
            "messages": [{"role": "user", "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_b64}"}},
            ]}],
        }, headers=headers, timeout=self.timeout)
        try:
            return _clean_reply(out["choices"][0]["message"]["content"])
        except Exception as e:
            raise RuntimeError(f"Unexpected API reply: {str(out)[:400]}") from e
    def test(self) -> str:
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        req = urllib.request.Request(f"{self.base}/models", headers=headers)
        with urllib.request.urlopen(req, timeout=15) as r:
            json.loads(r.read().decode())
        return f"Connected. Model '{self.model}' at {self.base}"

def make_client(provider, base_url, model, api_key):
    if provider == "ollama":
        return OllamaClient(base_url or "http://localhost:11434", model or "llava")
    return OpenAICompatClient(base_url or "https://api.openai.com/v1",
                              model or "gpt-4o-mini", api_key or "")
