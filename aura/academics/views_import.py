import json
from django.shortcuts import render, redirect, get_object_or_404
from django.http import HttpResponseForbidden
from django.contrib.auth.decorators import login_required
from django.utils.translation import gettext_lazy as _

from academics.models import DataImportJob, AuditLog
from academics.import_service import parse_headers, execute_import_transaction


def _is_admin(user):
    return getattr(user, "is_admin", lambda: False)()


@login_required
def upload_import(request):
    if not _is_admin(request.user):
        return HttpResponseForbidden(_("Access restricted to administrators."))
        
    if request.method == "POST":
        import_type = request.POST.get('import_type')
        uploaded_file = request.FILES.get('csv_file')
        
        if not uploaded_file or not (uploaded_file.name.endswith('.csv') or uploaded_file.name.endswith('.xlsx')):
            return render(request, "academics/imports/upload.html", {"error": _("Please upload a valid .csv or .xlsx file.")})
            
        job = DataImportJob.objects.create(
            import_type=import_type,
            file=uploaded_file,
            created_by=request.user
        )
        return redirect('map_import', job_id=job.id)
        
    return render(request, "academics/imports/upload.html", {
        "import_types": DataImportJob.ImportType.choices
    })


@login_required
def map_import(request, job_id):
    if not _is_admin(request.user):
        return HttpResponseForbidden()
        
    job = get_object_or_404(DataImportJob, id=job_id)
    headers = parse_headers(job.file, job.file.name)
    
    # Required DB fields based on import type
    required_fields = []
    if job.import_type == DataImportJob.ImportType.STUDENT:
        required_fields = ['first_name', 'last_name', 'email', 'section']
    elif job.import_type == DataImportJob.ImportType.TEACHER:
        required_fields = ['first_name', 'last_name', 'email']
    elif job.import_type == DataImportJob.ImportType.SECTION:
        required_fields = ['name']
    elif job.import_type == DataImportJob.ImportType.ROUTINE:
        required_fields = ['teacher_email', 'subject_code', 'teaching_group', 'sections', 'weekday', 'start_time', 'end_time']
        
    if request.method == "POST":
        mapping = {}
        for field in required_fields:
            mapping[field] = request.POST.get(field)
            
        job.mapping_config = mapping
        job.status = DataImportJob.Status.DRY_RUN
        job.save()
        return redirect('preview_import', job_id=job.id)
        
    return render(request, "academics/imports/mapping.html", {
        "job": job,
        "headers": headers,
        "required_fields": required_fields
    })


@login_required
def preview_import(request, job_id):
    if not _is_admin(request.user):
        return HttpResponseForbidden()
        
    job = get_object_or_404(DataImportJob, id=job_id)
    
    if request.method == "POST":
        # Final Commit
        execute_import_transaction(job, commit=True)
        AuditLog.objects.create(
            user=request.user,
            action="IMPORT_COMMITTED",
            target_model="DataImportJob",
            target_id=job.id,
            details={"import_type": job.import_type, "file_name": job.file.name}
        )
        return redirect('import_results', job_id=job.id)
        
    # Execute Dry Run
    valid_count, error_count = execute_import_transaction(job, commit=False)
    
    return render(request, "academics/imports/preview.html", {
        "job": job,
        "valid_count": valid_count,
        "error_count": error_count,
        "errors": job.error_log
    })


@login_required
def import_results(request, job_id):
    if not _is_admin(request.user):
        return HttpResponseForbidden()
        
    job = get_object_or_404(DataImportJob, id=job_id)
    return render(request, "academics/imports/results.html", {"job": job})
