from allauth.account.adapter import DefaultAccountAdapter
from allauth.socialaccount.adapter import DefaultSocialAccountAdapter
from django.core.exceptions import ValidationError
from django.contrib import messages
from .models import AllowedEmailDomain

class DomainRestrictionAdapter(DefaultAccountAdapter):
    def clean_email(self, email):
        email = super().clean_email(email)
        if not email or '@' not in email:
            raise ValidationError("Email inválido.")
        
        domain = email.split('@')[-1].strip().lower()
        if not AllowedEmailDomain.objects.filter(domain__iexact=domain, is_active=True).exists():
            raise ValidationError(f"O domínio '{domain}' não está autorizado a criar contas.")
        return email.lower()

class DomainRestrictionSocialAdapter(DefaultSocialAccountAdapter):
    def is_open_for_signup(self, request, sociallogin):
        email = sociallogin.account.extra_data.get('email', '')
        if not email or '@' not in email:
            messages.error(request, "Email inválido ou ausente no provedor.")
            return False
            
        domain = email.split('@')[-1].strip().lower()
        if not AllowedEmailDomain.objects.filter(domain__iexact=domain, is_active=True).exists():
            messages.error(request, f"O login com o domínio '{domain}' não é permitido.")
            return False
        return super().is_open_for_signup(request, sociallogin)
