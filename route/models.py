from django.db import models


class FuelStation(models.Model):
    """Fuel station with coordinates and price (from CSV, geocoded by city/state)."""
    city = models.CharField(max_length=120)
    state = models.CharField(max_length=2)
    name = models.CharField(max_length=255, blank=True)
    address = models.CharField(max_length=255, blank=True)
    lat = models.FloatField()
    lon = models.FloatField()
    price = models.DecimalField(max_digits=6, decimal_places=4)

    class Meta:
        indexes = [
            models.Index(fields=['state']),
            models.Index(fields=['lat', 'lon']),
        ]

    def __str__(self):
        return f"{self.name or self.city}, {self.state} @ ${self.price}/gal"
