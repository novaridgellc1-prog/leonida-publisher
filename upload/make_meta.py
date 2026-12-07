"""Write upload/meta/<slug>.json for a Margin episode, for yt_upload.py to publish.

    python3 upload/make_meta.py episodes/margin-001.json
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).parent


def main(ep_path: str) -> None:
    ep = json.loads(Path(ep_path).read_text())
    slug = ep["slug"]
    meta = {
        "title": ep["title"],
        "description": ep["description"],
        "tags": ep.get("tags", []),
        "privacyStatus": "public",
        "channel": "folktales" if slug.startswith("tales-") else "receipts" if slug.startswith("receipts-")
                   else "clips-es" if slug.startswith("clips-es-") else "clips-pt" if slug.startswith("clips-pt-")
                   else "clips" if slug.startswith("clips-") else "money",
        "madeForKids": False,
        "video": f"out/{slug}.mp4",
    }
    if slug.startswith("clips-"):
        meta["categoryId"] = 20  # Gaming
        meta["language"] = ep.get("lang") or "en"
    if slug.startswith("clips-weekly-"):
        meta["thumbnail"] = f"out/{slug}.jpg"
    out = HERE / "meta" / f"{slug}.json"
    out.write_text(json.dumps(meta, indent=1))
    print(f"{out}  {meta['title']!r}")


if __name__ == "__main__":
    main(sys.argv[1])
