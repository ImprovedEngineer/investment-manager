from types import SimpleNamespace
from app.schemas import Claim
from app.services.research import PublicResearch
from app.services.citations import (
    canonical_url,
    response_sources,
    verified_public,
    match_source,
)


def test_extracts_completed_search_open_find_and_annotations_only():
    response = SimpleNamespace(
        model_dump=lambda: {
            "output": [
                {
                    "type": "web_search_call",
                    "status": "completed",
                    "action": {
                        "type": "search",
                        "sources": [{"url": "https://issuer.com/results"}],
                    },
                },
                {
                    "type": "web_search_call",
                    "status": "completed",
                    "action": {"type": "open_page", "url": "https://issuer.com/filing"},
                },
                {
                    "type": "web_search_call",
                    "status": "completed",
                    "action": {
                        "type": "find_in_page",
                        "url": "https://issuer.com/events",
                        "pattern": "earnings",
                    },
                },
                {
                    "type": "web_search_call",
                    "status": "failed",
                    "action": {"type": "open_page", "url": "https://bad.com/failed"},
                },
                {
                    "type": "message",
                    "content": [
                        {
                            "type": "output_text",
                            "text": "https://invented.com",
                            "annotations": [
                                {
                                    "type": "url_citation",
                                    "url": "https://issuer.com/news",
                                }
                            ],
                        }
                    ],
                },
                {"type": "reasoning", "url": "https://invented.com/reasoning"},
            ]
        }
    )
    assert response_sources(response) == {
        "https://issuer.com/results",
        "https://issuer.com/filing",
        "https://issuer.com/events",
        "https://issuer.com/news",
    }


def test_normalizes_tracking_and_fragment_without_accepting_different_documents():
    sources = {"https://issuer.com/news?id=5"}
    assert match_source("https://ISSUER.com/news?id=5&utm_source=chatgpt#top", sources)
    assert not match_source("https://issuer.com/news?id=6", sources)
    assert not match_source("https://issuer.com/news/other", sources)
    assert canonical_url("javascript:alert(1)") is None


def test_unknown_claims_are_quarantined_as_gaps_instead_of_trusted_or_fatal():
    public = PublicResearch(
        findings=[
            Claim(
                text="Verified",
                source_url="https://issuer.com/news#top",
                inference=False,
            ),
            Claim(
                text="Unverified", source_url="https://invented.com", inference=False
            ),
            Claim(text="Inference", source_url=None, inference=True),
        ],
        gaps=[],
    )
    rejected = verified_public(public, {"https://issuer.com/news"})
    assert len(rejected) == 1 and len(public.findings) == 2
    assert public.findings[0].source_url == "https://issuer.com/news"
    assert public.gaps and "excluded" in public.gaps[0]
