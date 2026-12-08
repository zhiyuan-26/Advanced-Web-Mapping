# dashboard/views.py
from django.shortcuts import render
from django.views.decorators.csrf import ensure_csrf_cookie

from incidents_api.severity import upvote_thresholds


@ensure_csrf_cookie  # map.js sends this cookie back as X-CSRFToken on POSTs
def index(request):
    """
    Main dashboard page. All incident data is loaded by map.js from the API;
    the template only needs the upvote escalation thresholds for the sidebar.
    """
    context = {
        'escalation_thresholds': upvote_thresholds(),
    }
    return render(request, 'dashboard/index.html', context)


def service_worker(request):
    """
    Serve the service worker from the site root (/sw.js) so it can control the whole site
    """
    response = render(request, 'dashboard/sw.js', content_type='application/javascript')
    response['Cache-Control'] = 'no-cache'  # browsers should always check for a new version
    return response


def offline(request):
    """
    Fallback page the service worker shows when there is no connection
    """
    return render(request, 'dashboard/offline.html')