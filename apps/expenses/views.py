from leave.views import StaffRequestViewSet

from .models import Expense
from .serializers import ExpenseSerializer


class ExpenseViewSet(StaffRequestViewSet):
    queryset = Expense.objects.select_related("employee")
    serializer_class = ExpenseSerializer
    filterset_fields = ["status", "employee", "category", "date"]
