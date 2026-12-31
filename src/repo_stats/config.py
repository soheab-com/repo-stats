from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STATIC = ROOT / "static"
DATABASE = ROOT / "data" / "stats.db"

HOST = "127.0.0.1"
PORT = 8808

OWNERS = ("soheab-com", "Soheab")

# These get their own chart color, in this order. Every other repository is drawn as "Other".
FEATURED = (
    "Soheab/claude-snowroll",
    "soheab-com/shelf",
    "soheab-com/cf-dash",
    "soheab-com/flickroll",
    "soheab-com/liquid-glass-navbar",
    "soheab-com/liquid-glass-sheet",
    "soheab-com/liquid-glass",
    "Soheab/airpods-control",
)

LIVE_SECONDS = 60
TRAFFIC_SECONDS = 30 * 60
REFRESH_COOLDOWN = 60
