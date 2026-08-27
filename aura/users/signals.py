from django.contrib.auth.signals import user_logged_in, user_logged_out
from django.dispatch import receiver
from academics.models import AuditLog

@receiver(user_logged_in)
def log_user_login(sender, request, user, **kwargs):
    ip = request.META.get('REMOTE_ADDR')
    AuditLog.objects.create(
        action="USER_LOGIN",
        user=user,
        target_model="User",
        target_id=user.id,
        details={"ip_address": ip}
    )

@receiver(user_logged_out)
def log_user_logout(sender, request, user, **kwargs):
    ip = request.META.get('REMOTE_ADDR')
    if user:
        AuditLog.objects.create(
            action="USER_LOGOUT",
            user=user,
            target_model="User",
            target_id=user.id,
            details={"ip_address": ip}
        )
