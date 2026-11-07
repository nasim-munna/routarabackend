from rest_framework import serializers

from common.dates import business_date

from .models import Decision, LeaveRequest


class LeaveRequestSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source="employee.get_full_name", read_only=True)
    days = serializers.IntegerField(read_only=True)

    class Meta:
        model = LeaveRequest
        fields = (
            "id", "employee", "employee_name", "kind", "start_date", "end_date", "days", "reason",
            "status", "rejection_reason", "created_at",
        )
        read_only_fields = ("employee", "status", "rejection_reason")

    def validate(self, attrs):
        start, end = attrs["start_date"], attrs["end_date"]
        if end < start:
            raise serializers.ValidationError("The end date can't be before the start date.")
        if (end - start).days >= 90:
            raise serializers.ValidationError("A single request can't be longer than 90 days.")
        if start.year < business_date().year - 1:
            raise serializers.ValidationError("That date is too far in the past.")

        clash = LeaveRequest.objects.filter(
            employee=self.context["request"].user,
            status__in=(Decision.PENDING, Decision.APPROVED),
            start_date__lte=end,
            end_date__gte=start,
        )
        if clash.exists():
            raise serializers.ValidationError("You already have leave on these dates.")
        return attrs
