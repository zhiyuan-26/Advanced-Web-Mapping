from django.urls import reverse
from django.test import SimpleTestCase, override_settings
from rest_framework import status
from rest_framework.test import APITestCase
from django.contrib.gis.geos import Point, Polygon, MultiPolygon

from incidents_api.models import Incident, MunicipalBoundary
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

    def test_effective_severity_never_below_reported(self):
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

    def test_alert_respects_category_filter(self):
        # The only nearby incident is Flooding, so a Road Hazard search finds nothing
        payload = {"lat": 53.3498, "lng": -6.2603, "radius_km": 1.0, "category": "Road Hazard"}
        response = self.client.post(self.alert_url, payload, format='json')
        self.assertEqual(response.data['total_alerts'], 0)

    def test_alert_reports_containing_risk_zone(self):
        # ST_Contains: a search point inside a zone returns that zone's name
        zone = Polygon.from_bbox((-6.3, 53.3, -6.2, 53.4))
        MunicipalBoundary.objects.create(name='Test Storm Zone', mpoly=MultiPolygon(zone, srid=4326))

        payload = {"lat": 53.3498, "lng": -6.2603, "radius_km": 1.0}
        response = self.client.post(self.alert_url, payload, format='json')
        self.assertEqual(response.data['risk_zones'], ['Test Storm Zone'])

    def test_radius_excludes_incidents_outside_it(self):
        # About 3.3 km east of the search point: outside a 2 km radius, inside a 5 km one
        create_incident(-6.21, 53.3498, title='Further Away')
        small = self.client.post(self.alert_url, {"lat": 53.3498, "lng": -6.2603, "radius_km": 2.0}, format='json')
        large = self.client.post(self.alert_url, {"lat": 53.3498, "lng": -6.2603, "radius_km": 5.0}, format='json')
        self.assertEqual(small.data['total_alerts'], 1)
        self.assertEqual(large.data['total_alerts'], 2)
        # Nearest first
        self.assertEqual(large.data['incidents'][0]['title'], 'Flooded Road')

class IncidentListAPITests(APITestCase):
    def test_list_is_paginated_newest_first(self):
        for i in range(25):
            create_incident(-6.26, 53.35, title=f'Hazard {i}')
        response = self.client.get(reverse('incidents_api:list_incidents'))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['count'], 25)
        self.assertEqual(len(response.data['results']), 20)  # PAGE_SIZE
        self.assertIsNotNone(response.data['next'])
        self.assertEqual(response.data['results'][0]['title'], 'Hazard 24')

    def test_coordinates_come_from_location_point(self):
        create_incident(-6.26, 53.35)
        result = self.client.get(reverse('incidents_api:list_incidents')).data['results'][0]
        self.assertAlmostEqual(result['latitude'], 53.35)
        self.assertAlmostEqual(result['longitude'], -6.26)