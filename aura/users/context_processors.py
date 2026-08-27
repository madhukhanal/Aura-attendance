"""Template context processors for the users app.

Currently exposes a single flag, ``google_login_configured``, so templates can
decide whether to render the "Continue with Google" button.

Why this exists
---------------
django-allauth's ``{% provider_login_url 'google' %}`` template tag resolves the
Google provider's login URL, and in doing so it calls ``get_app()``. On a fresh
checkout — where no Google ``SocialApp`` has been created yet — that lookup
raises ``SocialApp.DoesNotExist`` and the whole ``/login/`` page 500s.

Local development must never require a configured Google ``SocialApp`` just to
render the login page. We therefore gate the button on this flag: it is only
rendered (and the tag only evaluated) when Google is genuinely configured.

This does NOT fake OAuth. When Google *is* configured, the real allauth flow and
the server-side Techspire email-domain restriction are used, untouched. When it
is *not* configured, the button is shown disabled with an explanatory note.
"""
from django.conf import settings


def google_login_configured(request):
    """Return ``{"google_login_configured": bool}`` for templates.

    Google OAuth is considered configured if either:

    * an app is declared in ``settings.SOCIALACCOUNT_PROVIDERS['google']['APPS']``
      (settings-driven configuration), or
    * a Google ``SocialApp`` row exists in the database (the usual admin path).

    Every lookup is defensive: this processor runs on every request (including
    the login page) and must never raise, even before ``migrate`` has created the
    socialaccount tables.
    """
    configured = False

    # 1. Settings-declared apps.
    try:
        providers = getattr(settings, "SOCIALACCOUNT_PROVIDERS", {}) or {}
        google_cfg = providers.get("google", {}) if isinstance(providers, dict) else {}
        if google_cfg.get("APPS"):
            configured = True
    except Exception:
        configured = False

    # 2. Database-configured SocialApp.
    if not configured:
        try:
            from allauth.socialaccount.models import SocialApp
            configured = SocialApp.objects.filter(provider="google").exists()
        except Exception:
            # socialaccount tables may not exist yet, or allauth may be
            # misconfigured — never let this break /login/.
            configured = False

    return {"google_login_configured": configured}
