"""Immutable dataset editions and their logical CSV records."""

from django.contrib.postgres.fields import ArrayField
from django.db import models


class PublicDataset(models.Model):
    acquisition = models.OneToOneField("osint.Acquisition", primary_key=True, related_name="public_dataset",
                                       on_delete=models.PROTECT)
    edition = models.CharField(max_length=160)
    columns = ArrayField(models.CharField(max_length=240))
    mapping = models.JSONField()
    row_count = models.PositiveIntegerField()

    def locator(self, number, column):
        label = f"Edition {self.edition} · CSV record {number}"
        if column is not None:
            label += f" · column {column + 1} ({self.columns[column]})"
        return label


class PublicRecordRow(models.Model):
    dataset = models.ForeignKey(PublicDataset, related_name="records", on_delete=models.PROTECT)
    # Logical record numbers include the header at 1. Newlines inside quoted cells stay in their record.
    number = models.PositiveIntegerField()
    values = ArrayField(models.TextField())

    class Meta:
        constraints = [models.UniqueConstraint(fields=["dataset", "number"], name="osint_dataset_row_number")]

    def excerpt(self, column):
        if column is not None:
            return self.values[column]
        return "\n".join(f"{heading}: {value}" for heading, value in zip(self.dataset.columns, self.values, strict=True))
