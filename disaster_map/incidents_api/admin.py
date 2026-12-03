from django.contrib.gis import admin

from .models import Incident, MunicipalBoundary


@admin.register(Incident)
class IncidentAdmin(admin.GISModelAdmin):
    """Moderation view: compare reported and community-escalated severity."""

    list_display = ('title', 'category', 'reported_severity', 'severity', 'upvotes', 'status', 'created_at')
    list_filter = ('status', 'severity', 'reported_severity', 'category')
    search_fields = ('title', 'description')
    readonly_fields = ('severity', 'created_at')


@admin.register(MunicipalBoundary)
class MunicipalBoundaryAdmin(admin.GISModelAdmin):
    list_display = ('name',)
