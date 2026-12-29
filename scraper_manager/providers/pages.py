"""Our page and search shapes, and field checks, shared by the search API providers."""


def page(
    fields: dict,
    content: dict,
    source_url: str | None,
    url: str | None = None,
    title: str | None = None,
    description: str | None = None,
    language: str | None = None,
) -> dict | None:
    """Our page with the requested formats; None when one is missing."""
    formats = fields.get("formats") or []
    if any(not isinstance(content.get(name), str | list) for name in formats):
        return None
    # An empty text is a failed read; a page can hold no links
    if any(content[name] == "" for name in formats):
        return None
    names = ("markdown", "html", "raw_html", "links", "screenshot", "json")
    return {
        **{name: content.get(name) if name in formats else None for name in names},
        "warning": None,
        "metadata": {
            "title": title,
            "description": description,
            "language": language,
            "source_url": source_url,
            "url": url or source_url,
            "status_code": None,
            "content_type": None,
        },
    }


def search_data(fields: dict, items: list[dict]) -> dict:
    """Our search data: the items under the 1 source the request names."""
    is_news = fields["sources"] == ["news"]
    web, news = None, None
    kept = items[: fields["limit"]]
    if is_news:
        news = [
            {
                "url": item["url"],
                "title": item["title"],
                "snippet": item["text"],
                "date": item.get("date"),
                "image_url": item.get("image_url"),
                "position": position,
                "page": item.get("page"),
            }
            for position, item in enumerate(kept, start=1)
        ]
    else:
        web = [
            {
                "url": item["url"],
                "title": item["title"],
                "description": item["text"],
                "page": item.get("page"),
            }
            for item in kept
        ]
    return {"web": web, "news": news, "images": None, "warning": None}


def page_problem(
    provider: str, fields: dict, formats: tuple[str, ...], tags: bool = False
) -> str | None:
    """Why the provider cannot read pages with these fields; tags: it takes them."""
    unsupported = [f for f in fields.get("formats") or [] if f not in formats]
    if unsupported:
        return f"{provider} does not run format {', '.join(unsupported)}"
    names = ["headers", "wait_for_ms"]
    if not tags:
        names += ["include_tags", "exclude_tags"]
    used = [name for name in names if fields.get(name)]
    if used:
        return f"{provider} does not take {', '.join(used)}"
    return None


def search_problem(provider: str, fields: dict, max_results: int) -> str | None:
    """Why the provider cannot run this search; None when it can."""
    sources = fields.get("sources") or ["web"]
    if sources not in (["web"], ["news"]):
        return f"{provider} searches 1 source, web or news"
    if fields.get("limit", 1) > max_results:
        return f"{provider} returns at most {max_results} results"
    if fields.get("location"):
        return f"{provider} does not take location"
    return None
