from django.urls import reverse
from django.test import SimpleTestCase, override_settings
from rest_framework import status
from rest_framework.test import APITestCase
from django.contrib.gis.geos import Point

from incidents_api.models import Incident
from incidents_api.clustering import MAX_CLUSTER_ZOOM
from incidents_api import severity

THRESHOLDS = {'medium': 3, 'high': 6, 'critical': 10}
IRELAND_BBOX = '-11,51,-5,56'

def create_incident(lng, lat, reported_severity='low', upvotes=0, title='Hazard'):
    """
    Helper that saves one open incident at the given point
    """
    return Incident.objects.create(
        title=title,
        category='Flooding',
        reported_severity=reported_severity,
        upvotes=upvotes,
        status='open',
        latitude=lat,
        longitude=lng,
        location=Point(lng, lat, srid=4326)
    )

@override_settings(SEVERITY_UPVOTE_THRESHOLDS=THRESHOLDS)
class SeverityRulesTests(SimpleTestCase):
    """
    Tests for severity.py (no database needed)
    """
    def test_upvotes_map_to_threshold_levels(self):
        self.assertEqual(severity.severity_from_upvotes(0), 'low')
        self.assertEqual(severity.severity_from_upvotes(3), 'medium')
        self.assertEqual(severity.severity_from_upvotes(9), 'high')
        self.assertEqual(severity.severity_from_upvotes(10), 'critical')

    def test_upvotes_map_to_threshold_levels(self):
        self.assertEqual(severity.effective_severity('high', 0), 'high')
        self.assertEqual(severity.effective_severity('low', 10), 'critical')

    def test_next_escalation(self):
        expected = {'severity': 'critical', 'threshold': 10, 'upvotes_needed': 3}
        self.assertEqual(severity.next_escalation('high', 7), expected)
        self.assertIsNone(severity.next_escalation('critical', 0))

@override_settings(SEVERITY_UPVOTE_THRESHOLDS=THRESHOLDS)
class UpvoteEscalationAPITests(APITestCase):
    def setUp(self):
        self.incident = create_incident(-6.26, 53.35, reported_severity='high', upvotes=9)
        self.upvote_url = reverse('incidents_api:upvote_incident', args=[self.incident.id])

    def test_tenth_upvote_escalates_to_critical(self):
        response = self.client.post(self.upvote_url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['upvotes'], 10)
        self.assertEqual(response.data['severity'], 'critical')
        self.assertEqual(response.data['previous_severity'], 'high')
        self.assertTrue(response.data['escalated'])

        # The reported severity stays the same in the database
        self.incident.refresh_from_db()
        self.assertEqual(self.incident.severity, 'critical')
        self.assertEqual(self.incident.reported_severity, 'high')

    def test_one_upvote_per_session(self):
        self.client.post(self.upvote_url)
        response = self.client.post(self.upvote_url)

        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.incident.refresh_from_db()
        self.assertEqual(self.incident.upvotes, 10)

    def test_upvotes_unknown_incident(self):
        url = reverse('incidents_api:upvote_incident', args=[999999])
        response = self.client.post(url)
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_reported_severity_comes_from_create_payload(self):
        payload = {
            'title': 'Tree down',
            'category': 'Fallen Tree',
            'severity': 'low',
            'latitude': 53.3,
            'longitude': -6.2
        }
        response = self.client.post(
            reverse('incidents_api:list_incidents'), 
            payload, 
            format='json'
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data['severity'], 'low')
        self.assertEqual(response.data['reported_severity'], 'low')
        self.assertEqual(response.data['next_escalation']['upvotes_needed'], 3)

class ClusterAPITests(APITestCase):
    def setUp(self):
        # Five incidents close together in Dublin, one critical in Dublin, one in Cork
        for i in range(5):
            create_incident(-6.26 + i * 0.001, 53.35, reported_severity='low')
        create_incident(-6.25, 53.351, reported_severity='critical')
        self.cork = create_incident(-8.47, 51.90, reported_severity='medium', upvotes=2)

        self.cluster_url = reverse('incidents_api:incident_clusters')

    def test_low_zoom_groups_nearby_incidents(self):
        response = self.client.get(self.cluster_url, {'zoom': 7, 'bbox': IRELAND_BBOX})
        self.assertEqual(response.status_code, status.HTTP_200_OK)

        clusters = []
        singles = []
        for feature in response.data['features']:
            if feature['properties']['cluster']:
                clusters.append(feature['properties'])
            else:
                singles.append(feature['properties'])

        # The six Dublin incidents become one cluster, Cork stays on its own
        self.assertEqual(len(clusters), 1)
        self.assertEqual(clusters[0]['count'], 6)
        self.assertEqual(clusters[0]['max_severity'], 'critical')
        self.assertEqual(clusters[0]['critical_count'], 1)
        self.assertEqual(len(singles), 1)
        self.assertEqual(singles[0]['id'], self.cork.id)

        summary = response.data['summary']
        self.assertEqual(summary['total_incidents'], 7)
        self.assertEqual(summary['critical_incidents'], 1)
        self.assertEqual(summary['total_upvotes'], 2)

    def test_max_zoom_returns_individual_incidents(self):
        response = self.client.get(
            self.cluster_url,
            {'zoom': MAX_CLUSTER_ZOOM, 'bbox': IRELAND_BBOX}
        )

        self.assertEqual(len(response.data['features']), 7)
        for feature in response.data['features']:
            self.assertFalse(feature['properties']['cluster'])

    def test_bbox_limits_results_to_viewport(self):
        # A box around Cork only
        response = self.client.get(
            self.cluster_url,
            {'zoom': 10, 'bbox': '-9,51.5,-8,52.5'}
        )
        self.assertEqual(response.data['summary']['total_incidents'], 1)

    def test_filters_apply_to_clusters(self):
        response = self.client.get(
            self.cluster_url,
            {'zoom': 7, 'bbox': IRELAND_BBOX, 'severity': 'critical'}
        )
        self.assertEqual(response.data['summary']['total_incidents'], 1)

    def test_invalid_query(self):
        response = self.client.get(
            self.cluster_url,
            {'zoom': 7, 'bbox': 'not,a,bbox'}
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

class IncidentSpatialAPITests(APITestCase):
    def setUp(self):
        create_incident(
            -6.2603, 53.3498,
            reported_severity='critical',
            title='Flooded Road'
        )
        self.alert_url = reverse('incidents_api:check_hazard_alerts')

    def test_valid_proximity_alert(self):
        payload = {"lat": 53.3498, "lng": -6.2603, "radius_km": 1.0}
        response = self.client.post(self.alert_url, payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertGreaterEqual(response.data['total_alerts'], 1)

    def test_invalid_coordinates(self):
        payload = {"lat": 195.0, "lng": -6.2603}
        response = self.client.post(self.alert_url, payload, format='json')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)