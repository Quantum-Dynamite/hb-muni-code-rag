# Deploying the web API

The API runs on Cloud Run as the service `code-search-api`. The website's
search page calls it.

In the commands below, replace:

- `PROJECT_ID`: your Google Cloud project id.
- `PROJECT_NUMBER`: your project's number (Cloud console home page, or
  `gcloud projects describe PROJECT_ID --format 'value(projectNumber)'`).
- `https://your-site.example`: the address of the page that calls the API.

## One-time setup

```bash
gcloud services enable aiplatform.googleapis.com firestore.googleapis.com \
  run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com \
  --project PROJECT_ID
gcloud firestore databases create --location=us-central1 --project PROJECT_ID

# The server runs as its own account that can only call Gemini and
# read/write Firestore, nothing else in the project.
gcloud iam service-accounts create code-search-api --project PROJECT_ID \
  --display-name "Code search API"
for role in roles/aiplatform.user roles/datastore.user; do
  gcloud projects add-iam-policy-binding PROJECT_ID \
    --member serviceAccount:code-search-api@PROJECT_ID.iam.gserviceaccount.com \
    --role $role --condition None
done

# Cloud Build builds the container as the project's default compute
# account, which new projects create with no permissions. Without these two
# roles the deploy fails with "default service account is missing required
# IAM permissions".
for role in roles/run.builder roles/serviceusage.serviceUsageConsumer; do
  gcloud projects add-iam-policy-binding PROJECT_ID \
    --member serviceAccount:PROJECT_NUMBER-compute@developer.gserviceaccount.com \
    --role $role --condition None
done
```

## Letting the public call it

If your Google Cloud organization has domain restricted sharing turned on,
`--allow-unauthenticated` fails with "do not belong to a permitted customer",
because resources can't be granted to "allUsers". Instead of loosening that
for the whole organization, this one service can skip Cloud Run's login
check (anyone can call it; the daily limits still apply):

```bash
gcloud run services update code-search-api --region us-central1 \
  --project PROJECT_ID --no-invoker-iam-check
```

To test it before that, call it with your own login:

```bash
URL=$(gcloud run services describe code-search-api --project PROJECT_ID \
  --region us-central1 --format 'value(status.url)')
curl -H "Authorization: Bearer $(gcloud auth print-identity-token)" $URL/
```

## Deploy (after changing code or re-indexing)

From the repo folder, after building the index (`data/processed/`) with the
scripts in the README:

```bash
gcloud run deploy code-search-api --source . --project PROJECT_ID \
  --region us-central1 --allow-unauthenticated \
  --service-account code-search-api@PROJECT_ID.iam.gserviceaccount.com \
  --set-env-vars "GOOGLE_CLOUD_PROJECT=PROJECT_ID,ALLOWED_ORIGINS=https://your-site.example" \
  --memory 1Gi --cpu 1 --concurrency 10 --max-instances 2 --min-instances 0 \
  --timeout 90 --cpu-boost
```

What the settings mean:
- `--allow-unauthenticated`: anyone can call it (the web page has no login).
  The daily limits in `settings.py` are what protect the bill. With domain
  restricted sharing it ends with "Setting IAM policy failed"; that's
  harmless once the service skips the login check (above).
- `--set-env-vars`: which project to bill, and which web pages may call the
  API from a browser (comma-separated).
- `--min-instances 0`: it shuts down when nobody is asking, so idle costs
  nothing. The first question after a quiet spell waits a few extra seconds
  while it starts.
- `--max-instances 2 --concurrency 10`: at most 20 questions at once. Extra
  requests wait or are turned away rather than starting more servers.
- `--timeout 90`: a question gives up after 90 seconds.
- `--cpu-boost`: extra CPU while a new server starts, billed only for those
  seconds, so the first question after a quiet spell waits less. A cold
  start took about 20 seconds before the answer's 10.

Set a budget alert on the project too. An alert only notifies; the daily
limits are what cap the bill.

## Check it

```bash
URL=$(gcloud run services describe code-search-api --project PROJECT_ID \
  --region us-central1 --format 'value(status.url)')
curl -s $URL/
curl -s $URL/ask -H 'content-type: application/json' -d '{"question":"can I have a dog on the beach"}'
```

Logs (each question, status, time and cost) are under the service's Logs
tab in the Cloud Run console.
