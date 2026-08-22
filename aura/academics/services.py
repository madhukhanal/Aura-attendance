import math
from datetime import timedelta
from django.utils import timezone
from django.core.signing import TimestampSigner, BadSignature, SignatureExpired
from django.core.exceptions import ValidationError
from django.forms.models import model_to_dict

from users.models import SystemSetting
from users.services import verify_device, is_request_from_allowed_network
from .models import Routine, AttendanceSession, AttendanceRecord, StudentSectionMembership

signer = TimestampSigner()

def get_active_routine(teacher, current_time=None):
    if current_time is None:
        current_time = timezone.localtime()
        
    weekday = current_time.isoweekday()
    time_only = current_time.time()
    
    # We find the routine that encompasses the current time
    # (Allowing starting attendance e.g. 15 mins before? Keeping it strict for now)
    routine = Routine.objects.filter(
        teacher=teacher,
        is_active=True,
        weekday=weekday,
        start_time__lte=time_only,
        end_time__gte=time_only
    ).first()
    
    return routine

def get_eligible_students(routine):
    # Find all active memberships in any section of the teaching group
    memberships = StudentSectionMembership.objects.filter(
        section__in=routine.teaching_group.sections.all(),
        is_active=True
    ).select_related('student')
    
    return [m.student for m in memberships]

def start_attendance_session(teacher, teacher_lat, teacher_lon):
    routine = get_active_routine(teacher)
    if not routine:
        raise ValidationError("Não há aula agendada para você neste horário.")
        
    # Prevent multiple active sessions for same routine on same day
    today = timezone.localtime().date()
    if AttendanceSession.objects.filter(routine=routine, date=today, is_active=True).exists():
        raise ValidationError("Uma sessão de presença já está ativa para esta aula.")
        
    settings = SystemSetting.load()
    
    session = AttendanceSession.objects.create(
        routine=routine,
        teacher=teacher,
        teacher_lat=teacher_lat,
        teacher_lon=teacher_lon,
        config_snapshot=model_to_dict(settings)
    )
    from academics.models import AuditLog
    AuditLog.objects.create(
        user=teacher, action="SESSION_STARTED", target_model="AttendanceSession", target_id=session.id,
        details={"routine_id": routine.id}
    )
    return session

def generate_qr_payload(session):
    if not session.is_active:
        raise ValidationError("Sessão inativa.")
    
    data = f"{session.id}:{timezone.now().timestamp()}"
    return signer.sign(data)

def validate_qr_payload(payload):
    settings = SystemSetting.load()
    max_age = settings.qr_expiry_seconds
    
    try:
        data = signer.unsign(payload, max_age=max_age)
        session_id = data.split(':')[0]
        session = AttendanceSession.objects.get(id=session_id)
        if not session.is_active:
            raise ValidationError("Sessão encerrada.")
        return session
    except SignatureExpired:
        raise ValidationError("QR Code expirado. Escaneie o novo QR.")
    except BadSignature:
        raise ValidationError("QR Code inválido.")
    except AttendanceSession.DoesNotExist:
        raise ValidationError("Sessão não encontrada.")

def calculate_distance(lat1, lon1, lat2, lon2):
    if None in (lat1, lon1, lat2, lon2):
        return None
        
    R = 6371000  # Radius of earth in meters
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lon2 - lon1)

    a = math.sin(delta_phi / 2.0) ** 2 + \
        math.cos(phi1) * math.cos(phi2) * \
        math.sin(delta_lambda / 2.0) ** 2
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    
    distance = R * c
    return distance

def process_checkin(student, qr_payload, raw_device_token=None, student_lat=None, student_lon=None, ip_address=None, request=None):
    # 1. Validate QR
    session = validate_qr_payload(qr_payload)
    
    # 2. Duplicate Check
    if AttendanceRecord.objects.filter(session=session, student=student).exists():
        raise ValidationError("Presença já registrada para esta sessão.")
        
    # 3. Eligibility Check
    eligible_students = get_eligible_students(session.routine)
    if student not in eligible_students:
        raise ValidationError("Você não está matriculado nesta turma/sessão.")
        
    # Retrieve config snapshot
    config = session.config_snapshot
    
    # 4. Device Check
    if config.get('require_device_binding', True):
        if not raw_device_token:
            raise ValidationError("Token de dispositivo ausente.")
        if not verify_device(student, raw_device_token, ip_address):
            raise ValidationError("Dispositivo inválido ou revogado.")
            
    # 5. Network Check
    if config.get('require_network_verification', False) and request:
        if not is_request_from_allowed_network(request):
            raise ValidationError("Você deve estar conectado à rede da faculdade.")
            
    # 6. GPS Check
    distance = None
    if config.get('require_gps_verification', True):
        if student_lat is None or student_lon is None:
            raise ValidationError("Localização GPS ausente.")
        distance = calculate_distance(session.teacher_lat, session.teacher_lon, student_lat, student_lon)
        if distance is None or distance > config.get('gps_radius_meters', 100):
            raise ValidationError(f"Você está muito longe da sala de aula (Distância: {distance:.1f}m).")

    # 7. Create Record
    # Find the device if used
    device = None
    if raw_device_token:
        # Since verify_device passed, we can safely get it (though it's hashed in DB, so we get the user's active device)
        from users.models import Device
        device = Device.objects.filter(user=student, is_revoked=False).first()

    record = AttendanceRecord.objects.create(
        session=session,
        student=student,
        student_lat=student_lat,
        student_lon=student_lon,
        distance_meters=distance,
        device_used=device,
        ip_address=ip_address,
        status="PRESENT"
    )
    
    from academics.models import AuditLog
    AuditLog.objects.create(
        user=student, action="ATTENDANCE_CHECKIN", target_model="AttendanceRecord", target_id=record.id,
        details={"distance": distance, "ip": ip_address}
    )
    
    return record
