from allauth.account.adapter import DefaultAccountAdapter
from allauth.socialaccount.adapter import DefaultSocialAccountAdapter
from django.core.exceptions import ValidationError
from django.contrib import messages
from .models import AllowedEmailDomain

class DomainRestrictionAdapter(DefaultAccountAdapter):
    def clean_email(self, email):
        email = super().clean_email(email)
        if not email or '@' not in email:
            raise ValidationError("Invalid email.")
        
        domain = email.split('@')[-1].strip().lower()
        if not AllowedEmailDomain.objects.filter(domain__iexact=domain, is_active=True).exists():
            raise ValidationError(f"The domain '{domain}' is not authorized to create accounts.")
        return email.lower()

class DomainRestrictionSocialAdapter(DefaultSocialAccountAdapter):
    def is_open_for_signup(self, request, sociallogin):
        email = sociallogin.account.extra_data.get('email', '')
        if not email or '@' not in email:
            messages.error(request, "Invalid or missing email from provider.")
            return False
            
        domain = email.split('@')[-1].strip().lower()
        if not AllowedEmailDomain.objects.filter(domain__iexact=domain, is_active=True).exists():
            messages.error(request, f"Login with the domain '{domain}' is not allowed.")
            return False
        return super().is_open_for_signup(request, sociallogin)

    def pre_social_login(self, request, sociallogin):
        if sociallogin.is_existing:
            return
            
        email = sociallogin.account.extra_data.get('email')
        if email:
            from django.contrib.auth import get_user_model
            User = get_user_model()
            try:
                user = User.objects.get(email__iexact=email)
                sociallogin.connect(request, user)
            except User.DoesNotExist:
                pass
