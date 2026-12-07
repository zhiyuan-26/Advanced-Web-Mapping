import json

from rest_framework.decorators import api_view
from rest_framework.response import Response
from rest_framework import status
from django.contrib.gis.geos import Point
from django.contrib.gis.measure import D
from django.contrib.gis.db.models.functions import Distance
from django.db import transaction

from .models import Incident, MunicipalBoundary
from .clustering import build_cluster_collection
from .serializers import (
    IncidentListSerializer, 
    IncidentCreateSerializer, 
    DistanceSerializer,
    ClusterQuerySerializer
)

# Session key that stores the ids of incidents this browser has already upvoted
UPVOTED_SESSION_KEY = 'upvoted_incidents'

def filter_open_incidents(params):
    """
    Return open incidents, filtered by category and severity if they are given
    """
    incidents = Incident.objects.filter(status='open')
    category = params.get('category')
    severity = params.get('severity')

    if category:
        incidents = incidents.filter(category__iexact=category)
    if severity:
        incidents = incidents.filter(severity__iexact=severity)

    return incidents

@api_view(['GET', 'POST'])
def list_incidents(request):
    """
    Return list of incidents
    """
    if request.method == 'GET':
        incidents = filter_open_incidents(request.GET)
        serializer = IncidentListSerializer(incidents, many=True)
        return Response(serializer.data)

    elif request.method == 'POST':
        serializer = IncidentCreateSerializer(data=request.data)
        if serializer.is_valid():
            incident = serializer.save()
            return Response(
                IncidentListSerializer(incident).data, 
                status=status.HTTP_201_CREATED
            )
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

@api_view(['GET'])
def incident_clusters(request):
    """
    Return incidents in the map viewport, clustered by PostGIS
    """
    serializer = ClusterQuerySerializer(data=request.GET)
    if not serializer.is_valid():
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    data = serializer.validated_data

    # Spatial query: only incidents inside the map viewport
    incidents = filter_open_incidents(request.GET).filter(
        location__within=data['bbox']
    )

    return Response(build_cluster_collection(incidents, data['zoom']))

@api_view(['GET'])
def list_boundaries(request):
    """
    Return hazard risk zones as GeoJSON objects
    """
    boundaries = MunicipalBoundary.objects.all()
    features = []

    for bound in boundaries:
        if bound.mpoly:
            geojson_geom = json.loads(bound.mpoly.geojson)
            features.append({
                'type': 'Feature',
                'geometry': geojson_geom,
                'properties': {
                    'id': bound.id,
                    'name': bound.name
                }
            })

    return Response({'type': 'FeatureCollection', 'features': features})

@api_view(['POST'])
def nearest_incidents(request):
    """
    Return nearest incidents
    """
    serializer = DistanceSerializer(data=request.data)
    if not serializer.is_valid():
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    data = serializer.validated_data
    user_point = Point(data['lng'], data['lat'], srid=4326)

    incidents = Incident.objects.filter(
        status='open', 
        location__isnull=False
    ).annotate(
        distance=Distance('location', user_point)
    ).order_by('distance')[:10]

    return Response({
        'search_point': {'lat': data['lat'], 'lng': data['lng']},
        'total_found': len(incidents),
        'nearest_incidents': IncidentListSerializer(incidents, many=True).data
    })

@api_view(['POST'])
def check_hazard_alerts(request):
    """
    Proximity alert search: open incidents within radius_km of the user's point,
    nearest first, plus the hazard risk zones that contain the point.
    Honours the same optional category/severity filters as the map.
    """
    serializer = DistanceSerializer(data=request.data)
    if not serializer.is_valid():
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    data = serializer.validated_data
    user_point = Point(data['lng'], data['lat'], srid=4326)

    # Spatial query (ST_DWithin): incidents within the radius, filtered like the map
    alerts = filter_open_incidents(request.data).filter(
        location__isnull=False,
        location__distance_lte=(user_point, D(km=data['radius_km']))
    ).annotate(
        distance=Distance('location', user_point)
    ).order_by('distance')

    # Point-in-polygon (ST_Contains): risk zones the searched point falls inside
    risk_zones = MunicipalBoundary.objects.filter(
        mpoly__contains=user_point
    ).values_list('name', flat=True)

    return Response({
        'user_location': {'lat': data['lat'], 'lng': data['lng']},
        'radius_km': data['radius_km'],
        'total_alerts': alerts.count(),
        'risk_zones': list(risk_zones),
        'incidents': IncidentListSerializer(alerts, many=True).data
    })

@api_view(['POST'])
def upvote_incident(request, incident_id):
    """
    Add one upvote; the model raises the severity when a threshold is reached. Each browser session can only upvote an incident once
    """
    upvoted = request.session.get(UPVOTED_SESSION_KEY, [])
    if incident_id in upvoted:
        return Response(
            {'error': 'You have already upvoted this incident.'},
            status=status.HTTP_409_CONFLICT
        )

    try:
        # Lock the row until the vote is saved, so two votes at the same time are both counted
        with transaction.atomic():
            inc = Incident.objects.select_for_update().get(id=incident_id)
            previous_severity = inc.severity
            inc.upvotes += 1
            inc.save(update_fields=['upvotes']) # save() also updates the severity
    except Incident.DoesNotExist:
        return Response({'error': 'Incident not found.'}, status=status.HTTP_404_NOT_FOUND)

    # Remember the vote for this browser session
    upvoted.append(incident_id)
    request.session[UPVOTED_SESSION_KEY] = upvoted

    return Response({
        'id': inc.id, 
        'upvotes': inc.upvotes,
        'severity': inc.severity,
        'reported_severity': inc.reported_severity,
        'previous_severity': previous_severity,
        'escalated': inc.severity != previous_severity,
        'next_escalation': inc.next_escalation()
    })