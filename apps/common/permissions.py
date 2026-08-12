from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import BasePermission

from common.roles import Role


def role_required(*roles):
    """Returns a DRF permission class restricted to the given roles.

    Usage: permission_classes = [role_required(Role.SUPER_ADMIN, Role.ADMIN)]
    """

    class _RoleRequired(BasePermission):
        message = "You are not authorized to access this resource."

        def has_permission(self, request, view):
            user = request.user
            return bool(
                user
                and user.is_authenticated
                and not getattr(user, "is_deleted", False)
                and user.role in roles
            )

    return _RoleRequired


class IsNotDeleted(BasePermission):
    """Baseline check applied everywhere: a soft-deleted account is never
    authorized, regardless of role - matches the legacy PreAuthorizationAspect
    behavior of rejecting is_deleted users on every protected endpoint."""

    message = "This account is no longer active."

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and not getattr(user, "is_deleted", False))


def authorize_can_view_user_data(request_user, target_user, *, action="view this user's data"):
    """The standard per-user-data visibility check used by location history,
    attendance daily/monthly views, etc: everyone can always view their own
    data; beyond that, Super Admin/Admin are company-wide, Manager is
    limited to Employees in their own division, Employee may only ever
    look at their own data. Raises PermissionDenied (403) otherwise -
    callers should use this instead of re-deriving the same branch in
    every view."""

    if target_user.id == request_user.id:
        return
    if request_user.role in (Role.SUPER_ADMIN, Role.ADMIN):
        return
    if request_user.role == Role.MANAGER:
        if target_user.role == Role.EMPLOYEE and target_user.division_id == request_user.division_id:
            return
        raise PermissionDenied(f"You can only {action} for employees in your division.")
    raise PermissionDenied(f"You can only {action} for yourself.")


class IsSelf(BasePermission):
    """Object-level permission: the request user must be the object itself
    (or the object's `user` attribute) - used for self-service endpoints."""

    def has_object_permission(self, request, view, obj):
        target = obj if obj.__class__ is request.user.__class__ else getattr(obj, "user", None)
        return target is not None and target.id == request.user.id
