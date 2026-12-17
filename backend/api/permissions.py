from rest_framework import permissions


def get_student_profile(user):
    if not user or not user.is_authenticated:
        return None
    return getattr(user, 'student_profile', None)


class IsItemOwnerOrReadOnly(permissions.BasePermission):
    """
    Public users can read listings; authenticated users can create;
    only the item owner (or staff admin) can modify or delete a listing.
    """

    def has_permission(self, request, view):
        if request.method in permissions.SAFE_METHODS:
            return True
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request, view, obj):
        if request.method in permissions.SAFE_METHODS:
            return True
        if request.user.is_staff or request.user.is_superuser:
            return True
        profile = get_student_profile(request.user)
        return profile is not None and obj.owner_id == profile.id


class IsOrderParticipantOrAdmin(permissions.BasePermission):
    """
    Only the renter, the item owner, or a staff admin may access a private order.
    """

    def has_object_permission(self, request, view, obj):
        if not request.user or not request.user.is_authenticated:
            return False
        if request.user.is_staff or request.user.is_superuser:
            return True
        profile = get_student_profile(request.user)
        if not profile:
            return False
        is_renter = obj.renter_id == profile.id
        is_owner = obj.item.owner_id == profile.id
        return is_renter or is_owner


class IsRentalRequestParticipantOrAdmin(permissions.BasePermission):
    """
    Only the requester (renter), the item owner, or staff admin may access a rental request.
    """

    def has_object_permission(self, request, view, obj):
        if not request.user or not request.user.is_authenticated:
            return False
        if request.user.is_staff or request.user.is_superuser:
            return True
        profile = get_student_profile(request.user)
        if not profile:
            return False
        return obj.renter_id == profile.id or obj.item.owner_id == profile.id


class IsConversationParticipantOrAdmin(permissions.BasePermission):
    """
    Only conversation participants (renter or owner) or staff admin may read or write messages.
    """

    def has_object_permission(self, request, view, obj):
        if not request.user or not request.user.is_authenticated:
            return False
        if request.user.is_staff or request.user.is_superuser:
            return True
        profile = get_student_profile(request.user)
        if not profile:
            return False
        return obj.renter_id == profile.id or obj.owner_id == profile.id
