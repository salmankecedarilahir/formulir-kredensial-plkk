from django.db import models


class TimeStampedModel(models.Model):
    """Base abstract model dengan waktu dibuat dan waktu terakhir diubah."""

    created_at = models.DateTimeField("dibuat pada", auto_now_add=True)
    updated_at = models.DateTimeField("diubah pada", auto_now=True)

    class Meta:
        abstract = True
