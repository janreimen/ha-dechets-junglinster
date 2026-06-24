"""Constants for ha-dechets-junglinster."""

DOMAIN = "dechets_junglinster"

# Config entry keys
CONF_PDF_URL = "pdf_url"
CONF_REFRESH_INTERVAL_HOURS = "refresh_interval_hours"

# Defaults
DEFAULT_PDF_URL = (
    "https://www.junglinster.lu/media/"
    "79fc5d2f-cf05-466d-93c8-41cbfb10234b/"
    "calendrier-des-collectes-de-dechets-2026.pdf"
)
DEFAULT_REFRESH_INTERVAL_HOURS = 24

# Output file written to /config/www/
ICS_FILENAME = "dechets_junglinster.ics"
