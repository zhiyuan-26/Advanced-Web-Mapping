# Deployment reference

How `disaster_map` is built, configured and deployed, as it is implemented now.

The deployment files that used to be kept in this folder (settings.py, Dockerfile, compose.yaml,
requirements.txt, gunicorn.conf.py, .dockerignore, .env.example) have all been merged into
`disaster_map/`. There is nothing left to copy: this README describes the files where they live.

---

## 1. Where each piece lives

| File | What it does |
|---|---|
| `disaster_map/disaster_map/settings.py` | Reads all configuration from environment variables. Refuses to start without `DJANGO_SECRET_KEY` when `DJANGO_DEBUG=False`, and without the `DATABASE_*` variables. Adds Azure's `WEBSITE_HOSTNAME` to `ALLOWED_HOSTS` and `CSRF_TRUSTED_ORIGINS` itself. Uses WhiteNoise for static files and logs to stdout. Holds `SEVERITY_UPVOTE_THRESHOLDS`. |
| `disaster_map/Dockerfile` | `python:3.12-slim` with only the GeoDjango runtime libraries (`binutils` and `gdal-bin`, which pull in libgdal, libgeos_c and libproj; no `-dev` headers). Installs requirements, runs `collectstatic` at build time with placeholder env vars, runs as the unprivileged `appuser`, exposes 8000. |
| `disaster_map/gunicorn.conf.py` | Binds to `0.0.0.0:$WEBSITES_PORT` (default 8000). Workers, threads, timeout and log level come from `GUNICORN_*` variables. Access and error logs go to stdout. |
| `disaster_map/compose.yaml` | Local stack: `db` (postgis/postgis:16-3.4, with a healthcheck), `pgadmin` (port 5050) and `web` (port 8000). The project folder is mounted into the container and gunicorn runs with `--reload`. |
| `disaster_map/.env.example` | Every variable, marked `[Azure]` where App Service needs it too. Copy it to `disaster_map/.env`. |
| `disaster_map/.dockerignore` | Keeps `.env`, `staticfiles/`, `.git/`, `reference/` and caches out of the image. |
| `disaster_map/requirements.txt` | Runtime packages only: Django, psycopg 3, Pillow (for `ImageField`), DRF, djangorestframework-gis, django-filter, django-cors-headers, drf-spectacular, gunicorn, whitenoise[brotli]. Unused and test-only packages were removed. |
| `disaster_map/disaster_map/urls.py` | Admin, the dashboard, `/api/incidents/`, and the API docs (`/api/schema/`, `/api/docs/`). Static files are served by WhiteNoise in every mode, so there is no `static()` route. |
| `disaster_map/dashboard/templates/dashboard/sw.js` | The PWA service worker. It is a Django template, served from `/sw.js` by `dashboard.views.service_worker` with `Cache-Control: no-cache`. |
| `disaster_map/static/manifest.json` + `static/icons/` | PWA manifest and the 192, 512 and maskable icons. |

### How the container starts

The image's `CMD` does the following:

1. If `DJANGO_MIGRATE_ON_START=True`, runs `python manage.py migrate --noinput`. The first migrate
   runs `CREATE EXTENSION postgis`. If a migration fails, the container stops instead of serving.
2. `exec gunicorn disaster_map.wsgi:application`, configured by `gunicorn.conf.py`.

App Service needs no start command.

### Migrations to be aware of
`0004_remove_incident_latitude_longitude` drops the old `latitude`/`longitude` columns. Coordinates
were always stored in the `location` point as well, so no data is lost. The API still returns
`latitude`/`longitude`, now read from `location` by model properties. The migration runs on the next
container start, on Azure as well, when `DJANGO_MIGRATE_ON_START=True`.

---

## 2. Environment variables

| Variable | Local (compose) | Azure App Service |
|---|---|---|
| `DJANGO_DEBUG` | `True` | `False` (required) |
| `DJANGO_SECRET_KEY` | any value | long random string (required) |
| `DJANGO_ALLOWED_HOSTS` | `localhost,127.0.0.1` | only extra hosts, such as a custom domain. `*.azurewebsites.net` is added automatically |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | empty | only extra origins. `https://disaster-map.azurewebsites.net` is added automatically |
| `DJANGO_CORS_ALLOWED_ORIGINS` | empty (debug allows every origin) | empty, unless another site calls the API |
| `DJANGO_MIGRATE_ON_START` | `True` | `True` |
| `DJANGO_SECURE_SSL_REDIRECT` | not used | `False` (use App Service "HTTPS Only" instead) |
| `DJANGO_SECURE_HSTS_SECONDS` | not used | `0`, raised once HTTPS is confirmed |
| `DJANGO_LOG_LEVEL` | `INFO` | `INFO` |
| `DATABASE_NAME` / `_USER` / `_PASSWORD` | filled in from `POSTGRES_*` by compose | set directly |
| `DATABASE_HOST` | `db` | `<server>.postgres.database.azure.com` |
| `DATABASE_PORT` | `5432` | `5432` |
| `DATABASE_SSLMODE` | `disable` | `require` |
| `DATABASE_CONN_MAX_AGE` | `60` | `60` |
| `WEBSITES_PORT` | `8000` | `8000` (App Service routes traffic to this port) |
| `GUNICORN_WORKERS` / `_THREADS` / `_TIMEOUT` / `_LOG_LEVEL` | defaults: 3 / 2 / 120 / info | the same defaults suit a B1 plan |
| `POSTGRES_DB` / `_USER` / `_PASSWORD`, `PGADMIN_DEFAULT_*` | required | not used |

---

## 3. Running locally (Docker Compose)

Run these from `disaster_map/`, the folder that holds `compose.yaml`:

```bash
cp .env.example .env                 # then fill in the passwords
docker compose up --build -d         # migrations run automatically on start
docker compose exec web python manage.py seed_incidents --clear              # 100 incidents + 3 risk zones
docker compose exec web python manage.py seed_incidents --clear --count 5000 # to see clustering at scale
docker compose exec web python manage.py createsuperuser                     # for /admin/
docker compose exec web python manage.py test   # incidents_api, dashboard and tests/
```

After changing `requirements.txt` or the `Dockerfile`, rebuild with `docker compose up --build -d`.

| URL | What |
|---|---|
| http://localhost:8000/ | Dashboard (PWA) |
| http://localhost:8000/api/docs/ | Swagger UI for the REST API (schema at `/api/schema/`) |
| http://localhost:8000/admin/ | Django admin, with GIS map widgets for incidents and risk zones |
| http://localhost:5050/ | pgAdmin. Connect to host `db`, port 5432 |

---

## 4. Deploying to Azure

### Azure Database for PostgreSQL (Flexible Server)
1. Server parameters → `azure.extensions` → tick `POSTGIS`, then save. Only allow-listed extensions
   can be created, and the first `migrate` creates `postgis`.
2. Create the database (for example `hello_map_dublin`).
3. Networking: allow access from Azure services, or use VNet integration.

### Image
Build from `disaster_map/` and push to the registry App Service pulls from:

```bash
docker build -t <registry>/disaster-map:latest .
docker push <registry>/disaster-map:latest
```

### App Service (Linux, container)
1. Settings → Environment variables: `DJANGO_DEBUG=False`, `DJANGO_SECRET_KEY`, `DATABASE_NAME`,
   `DATABASE_USER`, `DATABASE_PASSWORD`, `DATABASE_HOST`, `DATABASE_PORT=5432`,
   `DATABASE_SSLMODE=require`, `DJANGO_MIGRATE_ON_START=True`, `WEBSITES_PORT=8000`.
2. Settings → Configuration → turn on **HTTPS Only**. The service worker only registers over HTTPS.
3. Restart. Watch Log stream for the migrate output, followed by gunicorn's `Listening at: http://0.0.0.0:8000`.

### Seeding data and creating an admin user on Azure
The image does not run an SSH server, so run the commands from your own machine with the same image,
pointed at the Azure database:

```bash
docker run --rm --env-file azure.env <registry>/disaster-map:latest python manage.py seed_incidents --clear
docker run --rm -it --env-file azure.env <registry>/disaster-map:latest python manage.py createsuperuser
```

`azure.env` holds the same `DJANGO_*` and `DATABASE_*` values as App Service. Keep it out of git.
The Flexible Server firewall must allow your IP address.

### Checks after deploying
- `/` loads and the map shows clusters.
- `/api/incidents/clusters/?zoom=7&bbox=-11,51,-5,56` returns a GeoJSON `FeatureCollection` with a `summary`.
- `/api/incidents/boundaries/` returns the risk zones.
- `/api/incidents/` returns a paginated response (`count`, `next`, `previous`, `results`).
- `/api/docs/` shows the Swagger UI.
- `/sw.js` returns JavaScript with `Cache-Control: no-cache`, and DevTools → Application shows the
  manifest as installable.
- `/admin/` serves its CSS, which shows WhiteNoise and collectstatic are working.

---

## 5. API reference

| Method | Path | Purpose | PostGIS |
|---|---|---|---|
| GET | `/api/incidents/?category=&severity=&page=` | Open incidents, newest first, 20 per page (`count`, `next`, `previous`, `results`) | — |
| POST | `/api/incidents/` | Report an incident (`title`, `category`, `severity`, `latitude`, `longitude`, optional `description`). The submitted severity is stored as `reported_severity` | builds the `location` `Point` |
| GET | `/api/incidents/clusters/?zoom=&bbox=minLng,minLat,maxLng,maxLat[&category=&severity=]` | Clusters and single incidents in the viewport, plus totals | bbox filter (`ST_Within`, uses the GiST index), `ST_SnapToGrid`, `ST_Collect`, `ST_Centroid`, `ST_Extent` |
| GET | `/api/incidents/boundaries/` | Risk zones as a GeoJSON FeatureCollection (`BoundarySerializer`, a `GeoFeatureModelSerializer`) | — |
| POST | `/api/incidents/alerts/` | `{lat, lng, radius_km (0.1–20), category?, severity?}` → incidents nearest first, plus the risk zones containing the point. Also used by the "Check My Location" button | `ST_DWithin` pre-filter in degrees (uses the GiST index), then an exact km cut-off with `distance_lte`, `Distance` annotation, `ST_Contains` |
| POST | `/api/incidents/<id>/upvote/` | One vote per browser session (a repeat gets `409`). The row is locked with `select_for_update`. Returns the new severity, whether it escalated, and the next threshold | — |
| GET | `/api/schema/`, `/api/docs/` | OpenAPI 3 schema and Swagger UI (drf-spectacular, from the `@extend_schema` annotations on each view) | — |
| GET | `/sw.js`, `/offline/` | Service worker and offline fallback page | — |

POST requests need the `csrftoken` cookie sent back as an `X-CSRFToken` header. The dashboard gets the
cookie through `@ensure_csrf_cookie`.

---

## 6. PWA caching (sw.js)

| Request | Strategy | Cache |
|---|---|---|
| Page navigations | network first, then the cached `/`, then `/offline/` | `static-v2` |
| `/api/*` GET | network first, then the last cached copy, then a JSON `503` | `runtime-v2` |
| OSM tiles | cache first, capped at 300 tiles | `tiles-v2` |
| Static files and CDN libraries | cache first | `runtime-v2` |
| POST requests and `/admin/` | not intercepted | — |

The precache list uses `{% static %}`, so it points at the hashed file names collectstatic produces.
After changing cached files, bump `CACHE_VERSION` in `sw.js` so old caches are deleted on activate.

---

## 7. Troubleshooting

| Symptom | Cause |
|---|---|
| Container exits with `ImproperlyConfigured` | A required variable is missing: `DJANGO_SECRET_KEY` with debug off, or a `DATABASE_*` value |
| `permission denied to create extension "postgis"` | POSTGIS is not ticked in `azure.extensions` |
| `400 Bad Request` on every page | Host not in `ALLOWED_HOSTS`. This happens for custom domains: add them to `DJANGO_ALLOWED_HOSTS` |
| `403 CSRF verification failed` on report or upvote | Origin missing from `CSRF_TRUSTED_ORIGINS`, or the site is served over HTTP while debug is off (the cookies are `Secure`) |
| Unstyled admin or 404 on `/static/` | collectstatic did not run in the build. Rebuild the image |
| Service worker does not register, or "Check My Location" fails | The site is not on HTTPS (localhost is the only exception). For location, the browser's permission may also have been denied |
| App Service shows "container didn't respond" | `WEBSITES_PORT` is not `8000`, or migrate failed on start (check Log stream) |
