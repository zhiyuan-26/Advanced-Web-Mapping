from django.contrib.gis.db import models

from . import severity as escalation

class Incident(models.Model):
    """
    A crowdsourced hazard report, stored as a PostGIS point.
    """
    SEVERITY_CHOICES = [
        ("low", "Low"),
        ("medium", "Medium"),
        ("high", "High"),
        ("critical", "Critical"),
    ]
    CATEGORY_CHOICES = [
        ("Flooding", "Flooding"),
        ("Fallen Tree", "Fallen Tree"),
        ("Road Hazard", "Road Hazard"),
        ("Power Outage", "Power Outage"),
    ]
    STATUS_CHOICES = [
        ("open", "Open"),
        ("resolved", "Resolved"),
    ]

    title = models.CharField(max_length=120)
    category = models.CharField(max_length=50, choices=CATEGORY_CHOICES)
    description = models.TextField(blank=True, null=True)
    reported_severity = models.CharField( # What the reporter chose; never changed by upvotes
        max_length=10,
        choices=SEVERITY_CHOICES,
        default="medium",
        help_text="Severity chosen by the person who reported the incident."
    )
    # Derived in save(): the more severe of reported_severity and the level reached through community upvotes
    severity = models.CharField(
        max_length=10,
        choices=SEVERITY_CHOICES,
        default="medium",
        editable=False,
        help_text="Effective severity after community upvote escalation."
    )
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default="open")
    upvotes = models.PositiveIntegerField(default=0)
    image = models.ImageField(upload_to="incidents/", blank=True, null=True)

    # PostGIS Spatial Geometries (PointField gets a GiST spatial index by default)
    # The point is the single source of truth; latitude/longitude below are read from it
    location = models.PointField(srid=4326)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["status", "severity"])]

    def __str__(self):
        return f"{self.title} ({self.category})"

    @property
    def latitude(self) -> float | None:
        """
        Latitude (Y) of the PostGIS point
        """
        return self.location.y if self.location else None

    @property
    def longitude(self) -> float | None:
        """
        Longitude (X) of the PostGIS point
        """
        return self.location.x if self.location else None

    @property
    def is_escalated(self):
        """
        True when community upvotes raised the severity above the reported level
        """
        return self.severity != self.reported_severity

    def compute_severity(self):
        return escalation.effective_severity(
            self.reported_severity,
            self.upvotes
        )

    def next_escalation(self):
        return escalation.next_escalation(
            self.severity,
            self.upvotes
        )

    def save(self, *args, **kwargs):
        """
        Keep the derived severity in sync whenever upvotes for the reported level change.
        """
        self.severity = self.compute_severity()
        update_fields = kwargs.get("update_fields")
        if update_fields is not None:
            kwargs["update_fields"] = {*update_fields, "severity"}
        super().save(*args, **kwargs)

class MunicipalBoundary(models.Model):
    name = models.CharField(max_length=100)
    mpoly = models.MultiPolygonField(srid=4326)

    def __str__(self):
        return self.name