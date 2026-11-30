"""Trust URLs from provider tool records, never URLs merely printed by a model."""

from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode


def canonical_url(url):
    try:
        p = urlsplit(url)
        if (
            p.scheme not in ("https", "http")
            or not p.hostname
            or p.username
            or p.password
        ):
            return None
        query = [
            (k, v)
            for k, v in parse_qsl(p.query, keep_blank_values=True)
            if not k.lower().startswith("utm_") and k.lower() not in ("gclid", "fbclid")
        ]
        # Paths and substantive query parameters remain significant.
        host = p.hostname.lower()
        if p.port and p.port not in (443 if p.scheme == "https" else 80,):
            host += f":{p.port}"
        return urlunsplit((p.scheme.lower(), host, p.path or "/", urlencode(query), ""))
    except (ValueError, TypeError):
        return None


def response_sources(response):
    urls = set()

    def add(url):
        if isinstance(url, str) and canonical_url(url):
            urls.add(url)

    for item in response.model_dump().get("output", []):
        if (
            item.get("type") == "web_search_call"
            and item.get("status", "completed") == "completed"
        ):
            action = item.get("action") or {}
            for source in action.get("sources") or []:
                add(source.get("url"))
            if action.get("type") in ("open_page", "find_in_page"):
                add(action.get("url"))
        if item.get("type") == "message":
            for content in item.get("content") or []:
                for annotation in content.get("annotations") or []:
                    if annotation.get("type") == "url_citation":
                        add(
                            annotation.get("url")
                            or (annotation.get("url_citation") or {}).get("url")
                        )
    return urls


def match_source(url, sources):
    key = canonical_url(url)
    return next(
        (source for source in sorted(sources) if key and canonical_url(source) == key),
        None,
    )


def verified_public(public, sources):
    accepted = []
    rejected = []
    for claim in public.findings:
        match = match_source(claim.source_url, sources) if claim.source_url else None
        if (claim.source_url and not match) or (not claim.inference and not match):
            rejected.append(claim.model_dump(mode="json"))
            continue
        if match:
            claim.source_url = match
        accepted.append(claim)
    public.findings = accepted
    if rejected:
        public.gaps.append(
            f"{len(rejected)} public research claims were excluded because their citations could not be verified against retrieved sources. Do not treat these claims as evidence."
        )
    return rejected
