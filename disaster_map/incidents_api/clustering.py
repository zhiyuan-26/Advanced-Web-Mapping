from django.contrib.gis.db.models import Collect, Extent
from django.contrib.gis.db.models.functions import Centroid, SnapToGrid
from django.db.models import Case, Count, IntegerField, Max, Min, Q, Sum, Value, When

from .serializers import IncidentListSerializer
from .severity import SEVERITY_LEVELS

TILE_SIZE_PX = 256
CLUSTER_SIZE_PX = 60
MAX_CLUSTER_ZOOM = 16

def grid_size_for_zoom(zoom):
    """
    Returns the grid cell size in degrees that is about 60px wide at this zoom level
    """
    degrees_per_pixel = 360 / (TILE_SIZE_PX * 2 ** zoom)
    return degrees_per_pixel * CLUSTER_SIZE_PX

severity_rank = Case(
    When(severity='low', then=Value(0)),
    When(severity='medium', then=Value(1)),
    When(severity='high', then=Value(2)),
    When(severity='critical', then=Value(3)),
    output_field=IntegerField()
)

def cluster_rows(incidents, zoom):
    """
    Groups the incidents into grid cells with one SQL query (one row per cell)
    """
    grid_size = grid_size_for_zoom(zoom)

    rows = incidents.order_by().annotate(
        cell=SnapToGrid('location', grid_size)
    ).values(
        'cell'
    ).annotate(
        count=Count('id'),
        centroid=Centroid(Collect('location')),
        extent=Extent('location'),
        max_severity_rank=Max(severity_rank),
        critical_count=Count('id', filter=Q(severity='critical')),
        total_upvotes=Sum('upvotes'),
        sample_id=Min('id')
    )
    return rows

def build_incident_feature(inc):
    """
    Returns a GeoJSON feature for one incident
    """
    properties = dict(IncidentListSerializer(inc).data)
    properties['cluster'] = False

    return {
        'type': 'Feature',
        'geometry': {
            'type': 'Point',
            'coordinates': [inc.location.x, inc.location.y]
        },
        'properties': properties
    }

def build_cluster_feature(row):
    """
    Returns a GeoJSON feature for one cluster of incidents
    """
    centroid = row['centroid']

    return {
        'type': 'Feature',
        'geometry': {
            'type': 'Point',
            'coordinates': [centroid.x, centroid.y]
        },
        'properties': {
            'cluster': True,
            'count': row['count'],
            'max_severity': SEVERITY_LEVELS[row['max_severity_rank']],
            'critical_count': row['critical_count'],
            'total_upvotes': row['total_upvotes'] or 0,
            'bbox': list(row['extent'])
        }
    }

def build_cluster_collection(incidents, zoom):
    """
    Returns a GeoJSON FeatureCollection of clusters and single incidents, plus a summary
    """
    features = []

    if zoom >= MAX_CLUSTER_ZOOM:
        # Zoomed in far enough: show every incident on its own
        for inc in incidents:
            features.append(build_incident_feature(inc))
    else:
        single_ids = []

        for row in cluster_rows(incidents, zoom):
            if row['count'] == 1:
                # A cell with one incident is shown as a normal incident, not a "1" bubble
                single_ids.append(row['sample_id'])
            else:
                features.append(build_cluster_feature(row))

        # Fetch all the single incidents with one query
        for inc in incidents.filter(id__in=single_ids):
            features.append(build_incident_feature(inc))

    # Totals for the sidebar, counted by the database
    summary = incidents.aggregate(
        total_incidents=Count('id'),
        critical_incidents=Count('id', filter=Q(severity='critical')),
        total_upvotes=Sum('upvotes', default=0)
    )
    
    return {
        'type': 'FeatureCollection',
        'features': features,
        'summary': {
            'zoom': zoom,
            'total_incidents': summary['total_incidents'],
            'critical_incidents': summary['critical_incidents'],
            'total_upvotes': summary['total_upvotes']
        }
    }