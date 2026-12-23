# Settings for deploy/gcp/*.sh. Edit these, then run setup.sh once and deploy.sh per release.
# Nothing secret belongs in this file: secrets go to Secret Manager (setup.sh asks for them).

# Your Google Cloud project id (not the name). One project per product.
PROJECT_ID="${PROJECT_ID:-tracebase-prod}"
# Where everything runs. Pick one region and keep it: Cloud Run, Cloud SQL and the
# image registry should all sit together (cross-region adds latency and egress cost).
REGION="${REGION:-us-central1}"

# Resource names. Change only if they clash with something in your project.
AR_REPO="tracebase"                 # Artifact Registry repository for the images
SQL_INSTANCE="tracebase-db"         # Cloud SQL instance
SQL_TIER="db-f1-micro"              # smallest shared-core tier (~$9-10/month, always on)
DB_NAME="tracebase"
DB_USER="tracebase"
API_SERVICE="tracebase-api"
WEB_SERVICE="tracebase-web"
MIGRATE_JOB="tracebase-migrate"
API_SA="tracebase-api"              # service account names (…@PROJECT.iam.gserviceaccount.com)
WEB_SA="tracebase-web"

# Vertex AI as a server-side model provider, paid by this GCP project. Off by default:
# users bring their own model keys (BYOK) and the platform pays for no model calls.
ENABLE_VERTEX="${ENABLE_VERTEX:-false}"

# Monthly budget alert, in USD. Alerts by email at 50/90/100%. It does NOT stop spending.
BUDGET_USD="${BUDGET_USD:-15}"

# Set this once you map a custom domain to the web service (e.g. https://tracebase.example.com).
# Empty = use the Cloud Run URL, which deploy.sh works out from the project number.
WEB_URL_OVERRIDE="${WEB_URL_OVERRIDE:-}"

# Sender for account email (Resend). Must be on a domain you verified in Resend.
EMAIL_FROM="${EMAIL_FROM:-}"
# Public repository and contact links on the site. Unset hides the GitHub, README and
# "Source and docs" links (and the Contact link falls back on the legal pages).
SITE_GITHUB_URL="${SITE_GITHUB_URL:-}"
SITE_CONTACT="${SITE_CONTACT:-}"
