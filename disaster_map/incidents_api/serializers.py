from rest_framework import serializers
from rest_framework_gis.serializers import GeoFeatureModelSerializer
from django.contrib.gis.geos import Point, Polygon
from .models import Incident, MunicipalBoundary

class IncidentListSerializer(serializers.ModelSerializer):
    """Serializer for incident list and detail endpoints."""

    latitude = serializers.ReadOnlyField()
    longitude = serializers.ReadOnlyField()
    distance_km = serializers.SerializerMethodField()
    escalated = serializers.BooleanField(source='is_escalated', read_only=True)
    next_escalation = serializers.SerializerMethodField()

    class Meta:
        model = Incident
        fields = [
            'id', 'title', 'category', 'description',
            'severity', 'reported_severity', 'escalated', 'next_escalation',
            'status', 'upvotes', 'latitude',
            'longitude', 'distance_km', 'created_at'
        ]

    def get_next_escalation(self, obj) -> dict | None:
        """Next severity upvotes can raise this incident to, and the votes still needed."""
        return obj.next_escalation()

    def get_distance_km(self, obj) -> float:
        """Distance from the search point, set by the alerts endpoint's Distance annotation."""
        if hasattr(obj, 'distance') and obj.distance:
            return round(obj.distance.km, 2)
        return 0.0

class IncidentCreateSerializer(serializers.ModelSerializer):
    """Serializer for creating an incident from lat/lng fields.

    The submitted ``severity`` is stored as ``reported_severity``; the model
    derives the effective severity from it and the community upvotes.
    """
    latitude = serializers.FloatField(write_only=True)
    longitude = serializers.FloatField(write_only=True)
    severity = serializers.ChoiceField(
        choices=Incident.SEVERITY_CHOICES, source='reported_severity', default='medium'
    )

    class Meta:
        model = Incident
        fields = [
            'id', 'title', 'category', 'description',
            'severity', 'latitude', 'longitude'
        ]

    def validate_latitude(self, value):
        """Validate latitude range"""
        if not -90 <= value <= 90:
            raise serializers.ValidationError("Latitude must be between -90 and 90")
        return value

    def validate_longitude(self, value):
        """Validate longitude range"""
        if not -180 <= value <= 180:
            raise serializers.ValidationError("Longitude must be between -180 and 180")
        return value

    def create(self, validated_data):
        """Create incident with Point geometry from lat/lng (they are not model columns)"""
        validated_data['location'] = Point(
            validated_data.pop('longitude'), validated_data.pop('latitude'), srid=4326
        )
        return super().create(validated_data)

class DistanceSerializer(serializers.Serializer):
    """Reusable serializer for spatial proximity/radius queries"""

    lat = serializers.FloatField()
    lng = serializers.FloatField()
    radius_km = serializers.FloatField(min_value=0.1, max_value=20)

    def validate_lat(self, value):
        if not -90 <= value <= 90:
            raise serializers.ValidationError("Latitude must be between -90 and 90")
        return value

    def validate_lng(self, value):
        if not -180 <= value <= 180:
            raise serializers.ValidationError("Longitude must be between -180 and 180")
        return value


class ClusterQuerySerializer(serializers.Serializer):
    """Query parameters for /api/incidents/clusters/: the map's zoom and viewport."""

    zoom = serializers.IntegerField(min_value=0, max_value=22)
    bbox = serializers.CharField(help_text="minLng,minLat,maxLng,maxLat")

    def validate_bbox(self, value):
        """Parse the viewport into a WGS84 Polygon, clamped to valid coordinates."""
        try:
            min_lng, min_lat, max_lng, max_lat = (float(part) for part in value.split(','))
        except ValueError:
            raise serializers.ValidationError("Expected four numbers: minLng,minLat,maxLng,maxLat")
        min_lng, max_lng = max(min_lng, -180.0), min(max_lng, 180.0)
        min_lat, max_lat = max(min_lat, -90.0), min(max_lat, 90.0)
        if min_lng >= max_lng or min_lat >= max_lat:
            raise serializers.ValidationError("Bounding box minimums must be below its maximums")
        bbox = Polygon.from_bbox((min_lng, min_lat, max_lng, max_lat))
        bbox.srid = 4326
        return bbox

class BoundarySerializer(GeoFeatureModelSerializer):
    """Hazard risk zones as a GeoJSON FeatureCollection (geometry from the mpoly field)."""

    class Meta:
        model = MunicipalBoundary
        geo_field = 'mpoly'
        fields = ['id', 'name']