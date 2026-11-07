from rest_framework import serializers

from common.dates import business_date

from .models import Expense


class ExpenseSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source="employee.get_full_name", read_only=True)

    class Meta:
        model = Expense
        fields = (
            "id", "employee", "employee_name", "date", "category", "amount", "note",
            "status", "rejection_reason", "created_at",
        )
        read_only_fields = ("employee", "status", "rejection_reason")

    def validate_date(self, value):
        if value > business_date():
            raise serializers.ValidationError("An expense can't be in the future.")
        return value
