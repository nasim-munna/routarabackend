from django.urls import path

from . import views

urlpatterns = [
    path("attendance/check-in", views.CheckInView.as_view(), name="attendance-check-in"),
    path("attendance/check-out", views.CheckOutView.as_view(), name="attendance-check-out"),
    path("attendance/daily", views.DailyAttendanceOverviewView.as_view(), name="attendance-daily-overview"),
    path("attendance/roster", views.AttendanceRosterView.as_view(), name="attendance-roster"),
    path("attendance/user/daily/<int:user_id>", views.UserDailyAttendanceView.as_view(), name="attendance-user-daily"),
    path("attendance/user/monthly/<int:user_id>", views.UserMonthlyAttendanceView.as_view(), name="attendance-user-monthly"),
]
