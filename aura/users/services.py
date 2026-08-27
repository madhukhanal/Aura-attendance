import secrets
import ipaddress
from django.utils import timezone
from django.contrib.auth.hashers import make_password, check_password
from django.core.exceptions import ValidationError
from academics.models import AuditLog
from .models import Device, AllowedNetwork

def register_device(user) -> str:
    """
    Registers a new device for the user. 
    Enforces the 'one active device per student' policy.
    Returns the raw unhashed token which should be sent to the client once.
    """
    # Enforce one active device
    active_devices = Device.objects.filter(user=user, is_revoked=False)
    if active_devices.exists():
        raise ValidationError("User already has an active device. Please reset devices first.")
    
    # Generate secure token
    raw_token = secrets.token_urlsafe(32)
    token_hash = make_password(raw_token)
    
    # Save to database
    device = Device.objects.create(
        user=user,
        device_token_hash=token_hash
    )
    
    AuditLog.objects.create(
        action="DEVICE_REGISTERED",
        user=user,
        target_model="Device",
        target_id=device.id,
        details={"raw_token_issued": True}
    )
    
    return raw_token

def verify_device(user, raw_token: str, ip_address: str = None) -> bool:
    """
    Verifies the device token against the user's active device.
    Updates the last_used_ip if valid.
    """
    try:
        device = Device.objects.get(user=user, is_revoked=False)
    except Device.DoesNotExist:
        return False
    
    if check_password(raw_token, device.device_token_hash):
        if ip_address:
            device.last_used_ip = ip_address
            device.save(update_fields=['last_used_ip'])
        return True
    
    return False

def revoke_device(device: Device):
    """
    Revokes a specific device.
    """
    device.is_revoked = True
    device.revoked_at = timezone.now()
    device.save(update_fields=['is_revoked', 'revoked_at'])
    
    AuditLog.objects.create(
        action="DEVICE_REVOKED",
        user=device.user,
        target_model="Device",
        target_id=device.id,
        details={"revoked_by_reset": False}
    )

def reset_student_device(user):
    """
    Revokes all active devices for a user.
    """
    active_devices = Device.objects.filter(user=user, is_revoked=False)
    now = timezone.now()
    for device in active_devices:
        device.is_revoked = True
        device.revoked_at = now
    Device.objects.bulk_update(active_devices, ['is_revoked', 'revoked_at'])
    
    for device in active_devices:
        AuditLog.objects.create(
            action="DEVICE_REVOKED",
            user=user,
            target_model="Device",
            target_id=device.id,
            details={"revoked_by_reset": True}
        )

def get_client_ip(request) -> str:
    """
    Extracts the client IP from the request securely.
    Falls back to REMOTE_ADDR to prevent naive X-Forwarded-For spoofing
    unless explicitly configured in settings.
    """
    # For this implementation we'll strictly use REMOTE_ADDR as 
    # X-Forwarded-For can be easily spoofed if not behind a trusted proxy.
    return request.META.get('REMOTE_ADDR', '')

def is_request_from_allowed_network(request) -> bool:
    """
    Checks if the incoming request IP is within any active AllowedNetwork CIDR.
    """
    ip_str = get_client_ip(request)
    if not ip_str:
        return False
    
    try:
        client_ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False

    active_networks = AllowedNetwork.objects.filter(is_active=True)
    
    for network in active_networks:
        try:
            network_cidr = ipaddress.ip_network(network.cidr, strict=False)
            if client_ip in network_cidr:
                return True
        except ValueError:
            continue
            
    return False
