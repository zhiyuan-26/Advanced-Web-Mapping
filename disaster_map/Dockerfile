FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Install system dependencies for GIS (GDAL, GEOS, PROJ, GDAL Python bindings)
RUN apt-get update \
    && apt-get install --yes --no-install-recommends \
        binutils \
        gdal-bin \
        libgdal-dev \
        libgeos-dev \
        libproj-dev \
        gdal-data \
        python3-gdal \
    && rm -rf /var/lib/apt/lists/*

# Copy and install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Run as an unprivileged user rather than root
RUN useradd --create-home --uid 1000 appuser

# Copy project files (.dockerignore keeps .env and other local files out)
COPY --chown=appuser:appuser . .

# Collect static files into /app/staticfiles for WhiteNoise.
# settings.py needs these variables to load, but collectstatic never connects
# to the database, so placeholder values are enough. They exist only for this
# command and are not stored in the image.
RUN DJANGO_DEBUG=False \
    DJANGO_SECRET_KEY=collectstatic-build-only \
    DATABASE_NAME=build DATABASE_USER=build DATABASE_PASSWORD=build DATABASE_HOST=build \
    python manage.py collectstatic --noinput \
    && chown -R appuser:appuser /app/staticfiles

USER appuser

# App Service: set the WEBSITES_PORT app setting to 8000
EXPOSE 8000

# Runs migrations first when DJANGO_MIGRATE_ON_START=True, then starts gunicorn
# (settings in gunicorn.conf.py). If a migration fails, the container stops
# instead of serving against a half-migrated database.
CMD ["sh", "-c", "if [ \"$DJANGO_MIGRATE_ON_START\" = \"True\" ]; then python manage.py migrate --noinput; fi && exec gunicorn disaster_map.wsgi:application"]
