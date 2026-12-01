from django.conf import settings
from django.contrib.auth import logout

from suite.tenancy import Scope, in_company

from .models import PlatformOwner


class AdminCookies:
    """Give Django's session and CSRF middleware a separate cookie pair for administration."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.admin_portal = request.path_info.startswith("/control/") or request.path_info == "/setup/"
        if not request.admin_portal:
            return self.get_response(request)
        names = (settings.SESSION_COOKIE_NAME, settings.CSRF_COOKIE_NAME)
        for name in names:
            request.COOKIES.pop(name, None)
            if (value := request.COOKIES.get("admin_" + name)) is not None:
                request.COOKIES[name] = value
        response = self.get_response(request)
        for name in names:
            if name in response.cookies:
                cookie = response.cookies.pop(name)
                alias = "admin_" + name
                response.cookies[alias] = cookie.value
                response.cookies[alias].update(cookie)
        return response


def legacy_access(user):
    groups = set(user.groups.values_list("name", flat=True))
    return {
        s: ("write" if s + ".write" in groups else "read")
        for s in settings.DOMAINS
        if groups.intersection({s + ".read", s + ".write"})
    }


class WorkspaceAccess:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.is_owner = False
        request.is_platform_admin = False
        request.delegate = request.membership = request.organization = None
        request.grants = {}
        user = request.user
        if user.is_authenticated:
            owner = PlatformOwner.objects.filter(user=user).exists()
            delegate = getattr(user, "delegation", None)
            if bool(owner or delegate) != request.admin_portal:
                # Old company cookies can still refer to an owner or subadmin.
                # Expire that session before public views inspect request.user.
                logout(request)
            elif request.admin_portal:
                request.is_owner = owner
                request.delegate = delegate
                request.is_platform_admin = True
            else:
                request.membership = getattr(user, "company_membership", None)
                if request.membership:
                    request.organization = request.membership.organization
                    if request.organization.status == "Active" and not request.membership.portal_only:
                        # Operational staff get the full workflow of each subscribed service.
                        request.grants = {
                            key: "write" for key in settings.DOMAINS if request.organization.grants.get(key)
                        }
                else:
                    request.grants = legacy_access(user)
        org = request.organization
        scope = Scope(org.pk, org.name, request.grants) if org else Scope()
        with in_company(scope):
            return self.get_response(request)
