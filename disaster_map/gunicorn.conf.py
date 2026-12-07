"""
Gunicorn settings, read from environment variables.
Gunicorn loads this file automatically when started from this folder.
"""
import os

# App Service sends traffic to the port named by the WEBSITES_PORT app setting (8000),
# so listen on that same port.
bind = f"0.0.0.0:{os.environ.get('WEBSITES_PORT', '8000')}"

# GDAL makes each worker fairly heavy; 3 suits a 1-core plan such as B1.
workers = int(os.environ.get('GUNICORN_WORKERS', '3'))
threads = int(os.environ.get('GUNICORN_THREADS', '2'))

# App Service's front end gives up on a request after 230 seconds.
timeout = int(os.environ.get('GUNICORN_TIMEOUT', '120'))
graceful_timeout = 30
keepalive = 5

# Trust X-Forwarded-* headers from App Service's front end, which is the only
# thing that can reach the container.
forwarded_allow_ips = '*'

# Log to stdout/stderr so App Service's log stream shows requests and errors.
accesslog = '-'
errorlog = '-'
loglevel = os.environ.get('GUNICORN_LOG_LEVEL', 'info')
