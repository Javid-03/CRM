import json
from dataclasses import dataclass, field
from functools import wraps
from urllib.parse import unquote

from django import forms
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404

from .models import Event
from .transport import DependencyError


@dataclass
class Resource:
    model: type
    title: str
    fields: tuple
    columns: tuple
    search: tuple = ()
    actions: dict = field(default_factory=dict)
    editable: object = None
    prepare: object = None
    layout: dict = field(default_factory=dict)
    create: bool = True
    details: tuple = ()


def api(fn):
    @wraps(fn)
    def wrapped(request, *args, **kwargs):
        try:
            return fn(request, *args, **kwargs)
        except ValidationError as exc:
            return JsonResponse({"error": " ".join(exc.messages)}, status=422)
        except Http404:
            return JsonResponse(
                {"error": "The referenced record could not be found in the required state."}, status=404
            )
        except (UnicodeError, json.JSONDecodeError):
            return JsonResponse({"error": "Enter valid JSON."}, status=400)
        except IntegrityError:
            return JsonResponse(
                {"error": "A conflicting record already exists. Refresh and try again."}, status=409
            )
        except DependencyError as exc:
            return JsonResponse({"error": str(exc)}, status=503)

    return wrapped


def payload(request):
    value = json.loads(request.body or b"{}")
    if not isinstance(value, dict):
        raise ValidationError("Expected an object.")
    return value


def describe(spec):
    fields = []
    for key in spec.fields:
        f = spec.model._meta.get_field(key)
        item = {
            "name": key,
            "label": str(f.verbose_name).capitalize(),
            "required": not f.blank,
            "type": f.get_internal_type(),
            "hint": str(f.help_text),
            **spec.layout.get(key, {}),
        }
        if f.choices:
            item["choices"] = list(f.choices)
        if f.has_default():
            item["default"] = f.get_default()
        if f.is_relation:
            item["relation"] = f.related_model._meta.model_name
        fields.append(item)
    return {
        "title": spec.title,
        "singular": str(spec.model._meta.verbose_name).capitalize(),
        "fields": fields,
        "columns": spec.columns,
        "create": spec.create,
        "details": spec.details,
    }


def serialize(spec, obj, detail=False):
    keys = dict.fromkeys((*spec.columns, *(spec.fields if detail else ()), *(spec.details if detail else ())))
    row = {k: getattr(obj, k) for k in keys}
    labels = {}
    for key, value in row.items():
        if hasattr(value, "pk"):
            labels[key], row[key] = str(value), value.pk
    row.update(
        id=obj.pk,
        label=str(obj),
        labels=labels,
        updated=obj.updated.isoformat(),
        editable=bool(spec.editable and spec.editable(obj)),
    )
    if detail:
        row["actions"] = [key for key, (_, allowed, _) in spec.actions.items() if allowed(obj)]
    return row


def audit(request, resource, obj, verb):
    Event.objects.create(
        actor=unquote(request.headers.get("X-Actor", "system")),
        resource=resource,
        record_id=obj.pk,
        description=f"{verb} · {obj}"[:300],
    )


def resources(request, registry, key, pk=None, command=None):
    spec = registry.get(key)
    if spec is None:
        return JsonResponse({"error": "Unknown resource"}, status=404)
    if request.method == "GET" and not command:
        if pk:
            obj = get_object_or_404(spec.model, pk=pk)
            return JsonResponse(serialize(spec, obj, True))
        relations = [key for key in spec.columns if spec.model._meta.get_field(key).is_relation]
        qs = spec.model.objects.all()
        if relations:
            qs = qs.select_related(*relations)
        term = request.GET.get("q", "").strip()[:150]
        if term and spec.search:
            clause = Q()
            for name in spec.search:
                clause |= Q(**{name + "__icontains": term})
            qs = qs.filter(clause)
        page = Paginator(qs, 40).get_page(request.GET.get("page", 1))
        return JsonResponse(
            {
                "count": page.paginator.count,
                "pages": page.paginator.num_pages,
                "page": page.number,
                "items": [serialize(spec, o) for o in page],
            }
        )
    if request.method != "POST":
        return JsonResponse({"error": "GET or POST required"}, status=405)
    data = payload(request)
    with transaction.atomic():
        obj = get_object_or_404(spec.model.objects.select_for_update(), pk=pk) if pk else None
        if obj and command:
            action = spec.actions.get(command)
            if not action or not action[1](obj):
                return JsonResponse({"error": "Action unavailable in the current state."}, status=409)
            action[2](obj, data)
            verb = action[0]
        else:
            if obj and not (spec.editable and spec.editable(obj)) or not obj and not spec.create:
                return JsonResponse({"error": "This record is read only."}, status=409)
            if obj and data.get("_updated") != obj.updated.isoformat():
                return JsonResponse({"error": "Record changed. Reopen it before saving."}, status=409)
            form_class = forms.modelform_factory(spec.model, fields=spec.fields)
            form = form_class(data, instance=obj)
            if not form.is_valid():
                raise ValidationError([f"{k}: {e}" for k, errors in form.errors.items() for e in errors])
            obj = form.save(commit=False)
            if spec.prepare:
                spec.prepare(obj)
            obj.save()
            verb = "Updated" if pk else "Created"
        audit(request, key, obj, verb)
    return JsonResponse(serialize(spec, obj, True), status=200 if pk else 201)
