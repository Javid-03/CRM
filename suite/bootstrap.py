from django.contrib.auth import login
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import Group, User
from django.core import signing
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

SALT = "foundry.first.owner"
LIFETIME = 3600


@never_cache
@require_http_methods(["GET", "POST"])
def first_owner(request):
    if User.objects.exists():
        return redirect("/login/")
    form = UserCreationForm(request.POST or None)
    if request.method == "POST":
        try:
            claim = signing.loads(request.POST.get("token", ""), salt=SALT, max_age=LIFETIME)
            if claim != "first-owner":
                raise signing.BadSignature
        except signing.BadSignature:
            return HttpResponse(
                "This setup link is invalid or expired. Generate a fresh link with manage.py setup_link.",
                status=403,
            )
        if form.is_valid():
            with transaction.atomic():
                # Every initialized gateway has this group. Serialize first-owner claims.
                Group.objects.select_for_update().get(name="crm.write")
                if User.objects.exists():
                    return redirect("/login/")
                owner = form.save(commit=False)
                owner.is_superuser = owner.is_staff = True
                owner.save()
            login(request, owner)
            return redirect("/")
    return render(request, "setup.html", {"form": form})
