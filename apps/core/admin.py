from django.contrib import admin
from django.utils import timezone

from apps.core.models import FailedTask


@admin.register(FailedTask)
class FailedTaskAdmin(admin.ModelAdmin):
    list_display = ["task_name", "task_id", "queue", "exception_type", "created_at", "resolved_at"]
    list_filter = ["task_name", "queue", "exception_type"]
    search_fields = ["task_id", "task_name", "correlation_id"]
    readonly_fields = [
        "task_name", "task_id", "args", "kwargs", "exception_type",
        "exception_message", "traceback", "queue", "retries_exhausted",
        "correlation_id", "created_at", "resolved_at", "resolved_by",
    ]
    actions = ["retry_tasks", "resolve_tasks"]
    date_hierarchy = "created_at"

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("resolved_by")

    @admin.action(description="Retry selected failed tasks")
    def retry_tasks(self, request, queryset):
        from celery import current_app
        for task in queryset.filter(resolved_at__isnull=True):
            current_app.send_task(task.task_name, args=task.args, kwargs=task.kwargs, queue=task.queue)
            task.resolved_at = timezone.now()
            task.resolved_by = request.user
            task.save(update_fields=["resolved_at", "resolved_by", "updated_at"])

    @admin.action(description="Mark selected tasks as resolved")
    def resolve_tasks(self, request, queryset):
        queryset.filter(resolved_at__isnull=True).update(
            resolved_at=timezone.now(), resolved_by=request.user
        )
