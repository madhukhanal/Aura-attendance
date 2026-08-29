from django import forms
from django.contrib.auth import get_user_model
from academics.models import Section, StudentSectionMembership
from users.models import AllowedEmailDomain
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

User = get_user_model()


class AdminStudentForm(forms.ModelForm):
    section = forms.ModelChoiceField(
        queryset=Section.objects.all(),
        required=False,
        label=_("Section")
    )
    password = forms.CharField(widget=forms.PasswordInput, required=True, label=_("Password"))
    password_confirm = forms.CharField(widget=forms.PasswordInput, required=True, label=_("Confirm Password"))

    class Meta:
        model = User
        fields = ['first_name', 'last_name', 'email']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            css = "form-select" if isinstance(field.widget, forms.Select) else "form-control"
            existing = field.widget.attrs.get("class", "")
            field.widget.attrs["class"] = (existing + " " + css).strip()

    def clean_email(self):
        email = self.cleaned_data.get('email')
        if email:
            domain = email.split('@')[-1].lower()
            if not AllowedEmailDomain.objects.filter(domain=domain, is_active=True).exists():
                raise ValidationError(_("This email domain is not permitted by the institution."))
        return email

    def clean(self):
        cleaned_data = super().clean()
        password = cleaned_data.get("password")
        password_confirm = cleaned_data.get("password_confirm")
        if password and password_confirm and password != password_confirm:
            self.add_error('password_confirm', _("Passwords do not match."))
        return cleaned_data

    def save(self, commit=True):
        user = super().save(commit=False)
        user.username = user.email.split('@')[0]
        user.role = User.Role.ALUNO
        
        if self.cleaned_data.get("password"):
            user.set_password(self.cleaned_data["password"])
        elif not user.pk:
            user.set_unusable_password()
        
        if commit:
            user.save()
            section = self.cleaned_data.get('section')
            if section:
                # Assign section, this will deactivate other active sections due to model save() logic
                StudentSectionMembership.objects.create(student=user, section=section, is_active=True)
        return user


class AdminTeacherForm(forms.ModelForm):
    password = forms.CharField(widget=forms.PasswordInput, required=True, label=_("Password"))
    password_confirm = forms.CharField(widget=forms.PasswordInput, required=True, label=_("Confirm Password"))

    class Meta:
        model = User
        fields = ['first_name', 'last_name', 'email']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            css = "form-select" if isinstance(field.widget, forms.Select) else "form-control"
            existing = field.widget.attrs.get("class", "")
            field.widget.attrs["class"] = (existing + " " + css).strip()

    def clean_email(self):
        email = self.cleaned_data.get('email')
        if email:
            domain = email.split('@')[-1].lower()
            if not AllowedEmailDomain.objects.filter(domain=domain, is_active=True).exists():
                raise ValidationError(_("This email domain is not permitted by the institution."))
        return email

    def clean(self):
        cleaned_data = super().clean()
        password = cleaned_data.get("password")
        password_confirm = cleaned_data.get("password_confirm")
        if password and password_confirm and password != password_confirm:
            self.add_error('password_confirm', _("Passwords do not match."))
        return cleaned_data

    def save(self, commit=True):
        user = super().save(commit=False)
        user.username = user.email.split('@')[0]
        user.role = User.Role.PROFESSOR
        
        if self.cleaned_data.get("password"):
            user.set_password(self.cleaned_data["password"])
        elif not user.pk:
            user.set_unusable_password()
        
        if commit:
            user.save()
        return user

from academics.models import ClassGroup, Enrollment, Schedule, Subject

class SubjectForm(forms.ModelForm):
    class Meta:
        model = Subject
        fields = ['code', 'name']

class ClassGroupForm(forms.ModelForm):
    class Meta:
        model = ClassGroup
        fields = ['subject', 'name']

    def __init__(self, *args, **kwargs):
        user = kwargs.pop('user', None)
        super().__init__(*args, **kwargs)

class ScheduleForm(forms.ModelForm):
    class Meta:
        model = Schedule
        fields = ['class_group', 'weekday', 'start_time', 'end_time']

    def __init__(self, *args, **kwargs):
        user = kwargs.pop('user', None)
        super().__init__(*args, **kwargs)

class EnrollmentForm(forms.ModelForm):
    class Meta:
        model = Enrollment
        fields = ['class_group', 'student']

    def __init__(self, *args, **kwargs):
        user = kwargs.pop('user', None)
        super().__init__(*args, **kwargs)


# ==========================================================================
# PHASE 9 — Custom Admin CRUD forms
# ==========================================================================
from academics.models import TeachingGroup, Routine
from users.models import AllowedNetwork, SystemSetting


class BootstrapFormMixin:
    """Applies the correct Bootstrap class to every widget automatically."""

    def _style_widgets(self):
        for field in self.fields.values():
            widget = field.widget
            if isinstance(widget, forms.CheckboxInput):
                css = "form-check-input"
            elif isinstance(widget, (forms.CheckboxSelectMultiple, forms.RadioSelect)):
                css = "form-check-input"
            elif isinstance(widget, (forms.Select, forms.SelectMultiple)):
                css = "form-select"
            else:
                css = "form-control"
            existing = widget.attrs.get("class", "")
            widget.attrs["class"] = (existing + " " + css).strip()


class SectionForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Section
        fields = ["name", "semester"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._style_widgets()


class AdminSubjectForm(BootstrapFormMixin, forms.ModelForm):
    """Subjects hold academic info only.

    A subject is NOT tied to a single professor — the same subject can be
    taught by different teachers in different sections/times. The authoritative
    teacher assignment lives on ``Routine``. The legacy ``Subject.professor``
    field is intentionally left off this form (kept on the model only for
    backward compatibility) so admins are never forced to pick one professor.

    ``professors`` is an OPTIONAL multi-select for recording which teachers are
    associated with a subject. It is informational only and never affects
    attendance eligibility, which is always driven by the routine's teacher.
    """

    professors = forms.ModelMultipleChoiceField(
        queryset=User.objects.filter(role=User.Role.PROFESSOR),
        required=False,
        widget=forms.SelectMultiple(attrs={"size": 6}),
        label=_("Professors (optional)"),
        help_text=_(
            "Optional. Associate one or more professors with this subject. "
            "The teacher who takes attendance is still chosen per routine, not here."
        ),
    )

    class Meta:
        model = Subject
        fields = ["code", "name", "professors"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._style_widgets()


class TeachingGroupForm(BootstrapFormMixin, forms.ModelForm):
    sections = forms.ModelMultipleChoiceField(
        queryset=Section.objects.all(),
        required=False,
        widget=forms.SelectMultiple(attrs={"size": 6}),
        label=_("Sections in this group"),
        help_text=_("Students in the selected sections are eligible for this group's attendance."),
    )

    class Meta:
        model = TeachingGroup
        fields = ["name"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk:
            self.fields["sections"].initial = self.instance.sections.all()
        self._style_widgets()

    def save_sections(self, group):
        """Reconcile the through-model rows for the chosen sections."""
        from academics.models import TeachingGroupSection
        chosen = set(self.cleaned_data.get("sections", []))
        current = set(Section.objects.filter(teaching_groups=group))
        for section in chosen - current:
            TeachingGroupSection.objects.get_or_create(teaching_group=group, section=section)
        TeachingGroupSection.objects.filter(teaching_group=group).exclude(
            section__in=chosen
        ).delete()


class RoutineForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = Routine
        fields = ["teacher", "subject", "teaching_group", "weekday", "start_time", "end_time", "is_active"]
        widgets = {
            "start_time": forms.TimeInput(attrs={"type": "time"}),
            "end_time": forms.TimeInput(attrs={"type": "time"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["teacher"].queryset = User.objects.filter(role=User.Role.PROFESSOR)
        self._style_widgets()

    def clean(self):
        cleaned = super().clean()
        start, end = cleaned.get("start_time"), cleaned.get("end_time")
        if start and end and end <= start:
            self.add_error("end_time", _("End time must be after the start time."))
        return cleaned


class AllowedNetworkForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = AllowedNetwork
        fields = ["name", "cidr", "is_active"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._style_widgets()

    def clean_cidr(self):
        import ipaddress
        value = (self.cleaned_data.get("cidr") or "").strip()
        try:
            ipaddress.ip_network(value, strict=False)
        except ValueError:
            raise ValidationError(_("Enter a valid network in CIDR notation, e.g. 10.10.0.0/16."))
        return value


class AllowedEmailDomainForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = AllowedEmailDomain
        fields = ["domain", "is_active"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._style_widgets()

    def clean_domain(self):
        return (self.cleaned_data.get("domain") or "").strip().lower()


class SystemSettingForm(BootstrapFormMixin, forms.ModelForm):
    class Meta:
        model = SystemSetting
        fields = [
            "gps_radius_meters", "qr_expiry_seconds",
            "require_device_binding", "require_network_verification", "require_gps_verification",
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._style_widgets()


# ==========================================================================
# STUDENT PORTAL — Leave request submission
# ==========================================================================
from academics.models import LeaveRequest


class LeaveRequestForm(BootstrapFormMixin, forms.ModelForm):
    """Student-facing leave submission form (brief §9).

    The ``subject`` choices are scoped by the view to the student's OWN current
    subjects (passed in via ``subjects=``); an empty selection means "All
    Subjects". The form only ever builds a LeaveRequest for ``request.user`` —
    it never accepts a student identifier — and it never touches attendance.
    """

    class Meta:
        model = LeaveRequest
        fields = ["reason_type", "subject", "start_date", "end_date", "num_days", "description", "attachment"]
        widgets = {
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
            "num_days": forms.NumberInput(attrs={"min": 1, "step": 1}),
            "description": forms.Textarea(attrs={
                "rows": 4,
                "placeholder": _("Add any details that will help staff review your request…"),
            }),
        }

    def __init__(self, *args, subjects=None, **kwargs):
        super().__init__(*args, **kwargs)
        # Scope subject choices to the student's own current subjects. Never
        # expose arbitrary subjects; the empty choice is "All Subjects".
        if subjects is not None:
            self.fields["subject"].queryset = subjects
        self.fields["subject"].required = False
        self.fields["subject"].empty_label = _("All Subjects")
        self.fields["description"].required = False
        self.fields["attachment"].required = False
        self.fields["reason_type"].label = _("Reason")
        self.fields["num_days"].label = _("Number of days")
        self._style_widgets()

    def clean(self):
        cleaned = super().clean()
        start = cleaned.get("start_date")
        end = cleaned.get("end_date")
        num_days = cleaned.get("num_days")
        if start and end:
            if end < start:
                self.add_error("end_date", _("End date cannot be before the start date."))
            elif not num_days or num_days < 1:
                # Derive a sensible inclusive day count if the student left it blank/0.
                cleaned["num_days"] = (end - start).days + 1
        return cleaned


class AdminUserForm(BootstrapFormMixin, forms.ModelForm):
    role = forms.ChoiceField(
        choices=User.Role.choices,
        label=_("Role"),
        initial=User.Role.ALUNO
    )
    uid = forms.CharField(
        max_length=50,
        required=False,
        label=_("UID / Identifier"),
        help_text=_("Optional custom unique identifier / primary key")
    )
    section = forms.ModelChoiceField(
        queryset=Section.objects.all(),
        required=False,
        label=_("Section (For Students)")
    )
    password = forms.CharField(widget=forms.PasswordInput, required=False, label=_("Password"))
    password_confirm = forms.CharField(widget=forms.PasswordInput, required=False, label=_("Confirm Password"))

    class Meta:
        model = User
        fields = ['first_name', 'last_name', 'email', 'role', 'uid']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance.pk:
            self.fields['password'].required = True
            self.fields['password_confirm'].required = True
        self._style_widgets()

    def clean_email(self):
        email = self.cleaned_data.get('email')
        if email:
            domain = email.split('@')[-1].lower()
            if not AllowedEmailDomain.objects.filter(domain=domain, is_active=True).exists():
                raise ValidationError(_("This email domain is not permitted by the institution."))
        return email

    def clean_uid(self):
        uid = self.cleaned_data.get('uid')
        if uid:
            query = User.objects.filter(uid=uid)
            if self.instance and self.instance.pk:
                query = query.exclude(pk=self.instance.pk)
            if query.exists():
                raise ValidationError(_("A user with this UID already exists."))
        return uid

    def clean(self):
        cleaned_data = super().clean()
        password = cleaned_data.get("password")
        password_confirm = cleaned_data.get("password_confirm")
        if password or password_confirm:
            if password != password_confirm:
                self.add_error('password_confirm', _("Passwords do not match."))
        return cleaned_data

    def save(self, commit=True):
        user = super().save(commit=False)
        user.username = user.email.split('@')[0]
        user.role = self.cleaned_data.get("role", User.Role.ALUNO)
        user.uid = self.cleaned_data.get("uid") or None

        if self.cleaned_data.get("password"):
            user.set_password(self.cleaned_data["password"])
        elif not user.pk:
            user.set_unusable_password()

        if commit:
            user.save()
            section = self.cleaned_data.get('section')
            if user.role == User.Role.ALUNO and section:
                StudentSectionMembership.objects.filter(student=user, is_active=True).update(is_active=False)
                StudentSectionMembership.objects.create(student=user, section=section, is_active=True)
            
            # Sync with student profile if student
            if user.role == User.Role.ALUNO and user.uid:
                from users.models import StudentProfile
                StudentProfile.objects.update_or_create(
                    user=user,
                    defaults={'student_id': user.uid}
                )
        return user


