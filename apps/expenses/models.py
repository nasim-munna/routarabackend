from django.core.validators import MinValueValidator
from django.db import models

from leave.models import StaffRequest


class Expense(StaffRequest):
    class Category(models.TextChoices):
        TRANSPORT = "TRANSPORT", "Transport"
        FOOD = "FOOD", "Food"
        PHONE = "PHONE", "Phone"
        OTHER = "OTHER", "Other"

    date = models.DateField()
    category = models.CharField(max_length=20, choices=Category.choices)
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(0.01)])
    note = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-date", "-id"]
