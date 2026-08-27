import pandas as pd
from datetime import datetime, time
from django.db import transaction
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.contrib.auth.hashers import make_password

from academics.models import (
    DataImportJob, Section, StudentSectionMembership, 
    Subject, TeachingGroup, TeachingGroupSection, Routine, Schedule
)

User = get_user_model()


def parse_headers(file_obj, filename):
    """
    Reads the first row of a CSV/Excel file and returns the headers.
    """
    file_obj.seek(0)
    if filename.endswith('.csv'):
        df = pd.read_csv(file_obj, nrows=0)
    elif filename.endswith('.xlsx'):
        df = pd.read_excel(file_obj, nrows=0)
    else:
        raise ValueError("Unsupported format")
    return df.columns.tolist()


def _get_mapped_value(row, mapping, field_name):
    # Mapping dict maps DB Field -> CSV Column Name
    col_name = mapping.get(field_name)
    if not col_name:
        return ''
    val = row.get(col_name, '')
    if pd.isna(val):
        return ''
    return str(val).strip()


def _process_student_row(row, mapping):
    email = _get_mapped_value(row, mapping, 'email')
    first_name = _get_mapped_value(row, mapping, 'first_name')
    last_name = _get_mapped_value(row, mapping, 'last_name')
    section_name = _get_mapped_value(row, mapping, 'section')

    if not email:
        raise ValidationError("Email is required.")
    
    username = email.split('@')[0]
    
    if User.objects.filter(email=email).exists():
        raise ValidationError(f"User with email {email} already exists.")
        
    user = User(
        username=username,
        email=email,
        first_name=first_name,
        last_name=last_name,
        role=User.Role.ALUNO,
        password=make_password("changeme123")
    )
    return user, section_name


def _process_teacher_row(row, mapping):
    email = _get_mapped_value(row, mapping, 'email')
    first_name = _get_mapped_value(row, mapping, 'first_name')
    last_name = _get_mapped_value(row, mapping, 'last_name')

    if not email:
        raise ValidationError("Email is required.")
    
    username = email.split('@')[0]
    
    if User.objects.filter(email=email).exists():
        raise ValidationError(f"User with email {email} already exists.")
        
    user = User(
        username=username,
        email=email,
        first_name=first_name,
        last_name=last_name,
        role=User.Role.PROFESSOR,
        password=make_password("changeme123")
    )
    return user


def _process_section_row(row, mapping):
    name = _get_mapped_value(row, mapping, 'name')

    if not name:
        raise ValidationError("Section name is required.")
    
    if Section.objects.filter(name=name).exists():
        raise ValidationError(f"Section {name} already exists.")
        
    return Section(name=name)


def _process_routine_row(row, mapping):
    teacher_email = _get_mapped_value(row, mapping, 'teacher_email')
    subject_code = _get_mapped_value(row, mapping, 'subject_code')
    teaching_group_name = _get_mapped_value(row, mapping, 'teaching_group')
    sections_str = _get_mapped_value(row, mapping, 'sections')  # comma separated
    weekday_str = _get_mapped_value(row, mapping, 'weekday')
    start_time_str = _get_mapped_value(row, mapping, 'start_time')
    end_time_str = _get_mapped_value(row, mapping, 'end_time')

    if not all([teacher_email, subject_code, teaching_group_name, weekday_str, start_time_str, end_time_str]):
        raise ValidationError("Missing required routine fields.")

    # Lookups
    try:
        teacher = User.objects.get(email=teacher_email, role=User.Role.PROFESSOR)
    except User.DoesNotExist:
        raise ValidationError(f"Teacher not found: {teacher_email}")

    subject, _ = Subject.objects.get_or_create(code=subject_code, defaults={'name': subject_code})

    # Validate weekday and times BEFORE any writes so a bad row never leaves
    # a half-built teaching group behind.
    try:
        weekday = int(weekday_str)
        if weekday not in dict(Schedule.Weekday.choices):
            raise ValueError
    except ValueError:
        raise ValidationError(f"Invalid weekday: {weekday_str}. Must be 1-7.")

    try:
        start_time = datetime.strptime(start_time_str, '%H:%M').time()
        end_time = datetime.strptime(end_time_str, '%H:%M').time()
    except ValueError:
        raise ValidationError("Invalid time format. Use HH:MM")

    section_names = [s.strip() for s in sections_str.split(',') if s.strip()]

    def _attach_sections(group):
        for s_name in section_names:
            sec, _created = Section.objects.get_or_create(name=s_name)
            TeachingGroupSection.objects.get_or_create(teaching_group=group, section=sec)

    # Smart-merge: a row describing the SAME class (same teacher, subject,
    # weekday and time window) that differs only by section extends the
    # existing routine's teaching group instead of creating a duplicate. This
    # lets a combined lecture be listed one-section-per-row and still resolve to
    # a single routine whose group spans every listed section.
    existing = Routine.objects.filter(
        teacher=teacher, subject=subject, weekday=weekday,
        start_time=start_time, end_time=end_time,
    ).select_related('teaching_group').first()
    if existing:
        _attach_sections(existing.teaching_group)
        return existing

    # Genuine double-booking: the same teacher is already scheduled at this
    # exact timeslot for a DIFFERENT class. That is a real conflict, not a merge.
    conflict = Routine.objects.filter(
        teacher=teacher, weekday=weekday,
        start_time=start_time, end_time=end_time,
    ).exists()
    if conflict:
        raise ValidationError("Routine timeslot already occupied for this teacher.")

    # New routine: create/find its teaching group by name and attach sections.
    tg, _ = TeachingGroup.objects.get_or_create(name=teaching_group_name)
    _attach_sections(tg)

    routine = Routine(
        teacher=teacher,
        subject=subject,
        teaching_group=tg,
        weekday=weekday,
        start_time=start_time,
        end_time=end_time
    )
    return routine


def execute_import_transaction(job, commit=False):
    job.file.seek(0)
    filename = job.file.name
    
    if filename.endswith('.csv'):
        df = pd.read_csv(job.file)
    elif filename.endswith('.xlsx'):
        df = pd.read_excel(job.file)
    else:
        raise Exception("Unsupported file format.")
        
    df = df.fillna('')
    reader = df.to_dict('records')
    mapping = job.mapping_config or {}
    
    error_log = {}
    valid_count = 0
    row_num = 1 # Header is row 1 conceptually for users
    
    try:
        with transaction.atomic():
            for row in reader:
                row_num += 1
                try:
                    if job.import_type == DataImportJob.ImportType.STUDENT:
                        user, section_name = _process_student_row(row, mapping)
                        user.save()
                        if section_name:
                            section, _ = Section.objects.get_or_create(name=section_name)
                            StudentSectionMembership.objects.create(student=user, section=section, is_active=True)
                            
                    elif job.import_type == DataImportJob.ImportType.TEACHER:
                        user = _process_teacher_row(row, mapping)
                        user.save()
                        
                    elif job.import_type == DataImportJob.ImportType.SECTION:
                        section = _process_section_row(row, mapping)
                        section.save()
                        
                    elif job.import_type == DataImportJob.ImportType.ROUTINE:
                        routine = _process_routine_row(row, mapping)
                        routine.save()
                        
                    valid_count += 1
                except ValidationError as e:
                    error_log[row_num] = e.message
                except Exception as e:
                    error_log[row_num] = str(e)
            
            if not commit:
                raise Exception("DRY_RUN_ROLLBACK")
                
    except Exception as e:
        if str(e) == "DRY_RUN_ROLLBACK":
            pass
        else:
            job.status = DataImportJob.Status.FAILED
            job.error_log = {"fatal": str(e)}
            job.save()
            from academics.models import AuditLog
            AuditLog.objects.create(
                user=job.created_by, action="IMPORT_FAILED", target_model="DataImportJob", target_id=job.id, details={"error": str(e)}
            )
            return valid_count, len(error_log)
            
    job.error_log = error_log
    if commit:
        job.status = DataImportJob.Status.COMMITTED if not error_log else DataImportJob.Status.FAILED
        from academics.models import AuditLog
        status_action = "IMPORT_COMPLETED" if job.status == DataImportJob.Status.COMMITTED else "IMPORT_FAILED_PARTIAL"
        AuditLog.objects.create(
            user=job.created_by, action=status_action, target_model="DataImportJob", target_id=job.id, 
            details={"valid_count": valid_count, "error_count": len(error_log)}
        )
    else:
        job.status = DataImportJob.Status.DRY_RUN_COMPLETE
        
    job.save()
    return valid_count, len(error_log)
