from django.contrib import admin
from django.contrib.auth.models import Group

from .models import ClassTeacherAssignment, StaffMember, TeachingAssignment


TEACHERS_GROUP_NAME = "Teachers"


def sync_teacher_group(user, enabled):
    if not user:
        return
    group, _ = Group.objects.get_or_create(name=TEACHERS_GROUP_NAME)
    if enabled:
        user.groups.add(group)
    else:
        user.groups.remove(group)


@admin.register(StaffMember)
class StaffMemberAdmin(admin.ModelAdmin):
    list_display = ("full_name", "role_title", "category", "department", "user", "order", "is_published")
    list_filter = ("category", "department", "is_published")
    list_editable = ("order", "is_published")
    search_fields = ("full_name", "role_title", "email", "user__username")
    autocomplete_fields = ("user",)

    def save_model(self, request, obj, form, change):
        old_user_id = None
        if change:
            old_user_id = StaffMember.objects.filter(pk=obj.pk).values_list("user_id", flat=True).first()
        super().save_model(request, obj, form, change)
        if old_user_id and old_user_id != obj.user_id:
            from django.contrib.auth import get_user_model
            old_user = get_user_model().objects.filter(pk=old_user_id).first()
            if old_user:
                sync_teacher_group(old_user, False)
        if obj.user_id:
            sync_teacher_group(obj.user, obj.category == "teaching")


@admin.register(TeachingAssignment)
class TeachingAssignmentAdmin(admin.ModelAdmin):
    list_display = ("teacher", "academic_session", "classroom", "subject", "is_active")
    list_filter = ("academic_session", "classroom", "subject", "is_active")
    search_fields = ("teacher__full_name", "classroom__name", "subject__name")
    autocomplete_fields = ("teacher", "classroom", "subject")


@admin.register(ClassTeacherAssignment)
class ClassTeacherAssignmentAdmin(admin.ModelAdmin):
    list_display = ("teacher", "academic_session", "classroom", "contact_phone", "is_active")
    list_filter = ("academic_session", "classroom", "is_active")
    search_fields = ("teacher__full_name", "classroom__name", "contact_phone")
    autocomplete_fields = ("teacher", "classroom")
