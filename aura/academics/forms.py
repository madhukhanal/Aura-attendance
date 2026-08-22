from django import forms
from django.contrib.auth import get_user_model
from academics.models import Section, StudentSectionMembership
from users.models import AllowedEmailDomain
from django.core.exceptions import ValidationError

User = get_user_model()


class AdminStudentForm(forms.ModelForm):
    section = forms.ModelChoiceField(
        queryset=Section.objects.all(),
        required=False,
        label="Turma/Section"
    )

    class Meta:
        model = User
        fields = ['first_name', 'last_name', 'email']

    def clean_email(self):
        email = self.cleaned_data.get('email')
        if email:
            domain = email.split('@')[-1].lower()
            if not AllowedEmailDomain.objects.filter(domain=domain, is_active=True).exists():
                raise ValidationError("Este domínio de e-mail não é permitido pela instituição.")
        return email

    def save(self, commit=True):
        user = super().save(commit=False)
        user.username = user.email.split('@')[0]
        user.role = User.Role.ALUNO
        if not user.pk:
            user.set_password("changeme123")
        
        if commit:
            user.save()
            section = self.cleaned_data.get('section')
            if section:
                # Assign section, this will deactivate other active sections due to model save() logic
                StudentSectionMembership.objects.create(student=user, section=section, is_active=True)
        return user


class AdminTeacherForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ['first_name', 'last_name', 'email']

    def clean_email(self):
        email = self.cleaned_data.get('email')
        if email:
            domain = email.split('@')[-1].lower()
            if not AllowedEmailDomain.objects.filter(domain=domain, is_active=True).exists():
                raise ValidationError("Este domínio de e-mail não é permitido pela instituição.")
        return email

    def save(self, commit=True):
        user = super().save(commit=False)
        user.username = user.email.split('@')[0]
        user.role = User.Role.PROFESSOR
        if not user.pk:
            user.set_password("changeme123")
        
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

