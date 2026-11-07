from common.exceptions import ClientException
from common.roles import Role


def validate_admin_can_edit_target(current_user, target_user):
    """Admin may only create/edit Manager or Employee accounts - never
    another Admin or a Super Admin. Super Admin is unrestricted. Mirrors
    the legacy UserServiceImpl.validatePermission() rule, extended for the
    new Manager role."""

    if current_user.role == Role.ADMIN and target_user.role not in (Role.MANAGER, Role.EMPLOYEE, Role.DISTRIBUTOR):
        raise ClientException("Admin can only modify Manager, Employee or Distributor Operator accounts.")


def validate_can_start_conversation(sender, receiver):
    """Mirrors OthersListView's visibility matrix so a client can't start a
    conversation with someone outside their allowed contact list just by
    knowing/guessing their id. Super Admin/Admin unrestricted; Manager may
    only message Employees in their own division; Employee may message
    their division's Manager(s) plus any Admin/Super Admin company-wide."""

    if sender.role in (Role.SUPER_ADMIN, Role.ADMIN):
        return
    if sender.role == Role.MANAGER:
        if receiver.role == Role.EMPLOYEE and receiver.division_id == sender.division_id:
            return
        raise ClientException("You can only message employees in your division.")
    if sender.role == Role.EMPLOYEE:
        if receiver.role in (Role.ADMIN, Role.SUPER_ADMIN):
            return
        if receiver.role == Role.MANAGER and receiver.division_id == sender.division_id:
            return
        raise ClientException("You can only message your division's manager, or an admin/super admin.")
    raise ClientException("You are not authorized to start this conversation.")
