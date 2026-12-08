from django.db import migrations


class Migration(migrations.Migration):
    """
    Drop the latitude/longitude columns: they duplicated the PostGIS location point,
    which is now the only place coordinates are stored (Incident.latitude/longitude
    are properties that read location.y/location.x).
    """

    dependencies = [
        ('incidents_api', '0003_alter_incident_category_alter_incident_status'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='incident',
            name='latitude',
        ),
        migrations.RemoveField(
            model_name='incident',
            name='longitude',
        ),
    ]
