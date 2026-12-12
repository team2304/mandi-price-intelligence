"""Download the two raw APMC CSVs (resumable) and verify size + SHA-256.

    python scripts/download_data.py [old|new|all]
"""
import hashlib
import sys
import urllib.request
from pathlib import Path

RAW_DIR = Path(__file__).resolve().parent.parent / "data" / "raw"
DATASET_PAGE = "https://ckandev.indiadataportal.com/dataset/agriculture-marketing"
_BASE = "https://ckandev.indiadataportal.com/dataset/1749d812-35b4-4635-ac29-dd3116ed31b0/resource"

FILES = {
    "old": {
        "url": f"{_BASE}/21ecb9f0-7bf9-42d0-af24-df2e230e4a0a/download/apmc-arrivals-and-prices-old-source.csv",
        "size": 4_233_268_613,
        "sha256": "0e6b03cb5f44e8002474e11fd3f9d83248b3ca53a8b6051be075da3db0b3cc74",
        "filename": "apmc_prices_old_source.csv",
    },
    "new": {
        "url": f"{_BASE}/078fd1ea-dab6-4aca-aed9-3a4b8b2c761d/download/apmc-arrivals-and-prices-new-source.csv",
        "size": 802_731_921,
        "sha256": "f8a4372f3c4d532cc0a1a584933b9cfded8f71a6648e4724497976bcbc0025e3",
        "filename": "apmc_prices_new_source.csv",
    },
}
CHUNK = 8 * 1024 * 1024


def verify_file(path: Path, size: int, sha256: str) -> bool:
    """True if the file exists with exactly this size and SHA-256 (streamed)."""
    path = Path(path)
    if not path.is_file() or path.stat().st_size != size:
        return False
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(CHUNK):
            h.update(chunk)
    return h.hexdigest() == sha256


def download(url: str, dest: Path) -> None:
    """Download url to dest, resuming a partial file with an HTTP Range header."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    have = dest.stat().st_size if dest.exists() else 0
    req = urllib.request.Request(url)
    if have:
        req.add_header("Range", f"bytes={have}-")
    try:
        with urllib.request.urlopen(req) as resp:
            mode = "ab" if have and resp.status == 206 else "wb"
            with open(dest, mode) as out:
                while chunk := resp.read(CHUNK):
                    out.write(chunk)
    except Exception as exc:
        print(f"Download failed ({exc}). Get the files manually from {DATASET_PAGE} "
              f"and save them under {dest.parent}", file=sys.stderr)
        raise


def main(argv=None) -> int:
    which = (argv if argv is not None else sys.argv[1:] or ["all"])[0]
    keys = list(FILES) if which == "all" else [which]
    for key in keys:
        spec = FILES[key]
        dest = RAW_DIR / spec["filename"]
        if verify_file(dest, spec["size"], spec["sha256"]):
            print(f"{key}: already verified, skipping")
            continue
        print(f"{key}: downloading {spec['url']}")
        download(spec["url"], dest)
        if not verify_file(dest, spec["size"], spec["sha256"]):
            print(f"{key}: verification failed; see {DATASET_PAGE}", file=sys.stderr)
            return 1
        print(f"{key}: verified")
    return 0


if __name__ == "__main__":
    sys.exit(main())
