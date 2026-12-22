from django import forms
from django.core.exceptions import ValidationError


def error_text(error: Exception) -> str:
    if isinstance(error, ValidationError):
        return " ".join(str(message) for message in error.messages)
    return str(error)


def add_accessible_error_attributes(form: forms.BaseForm) -> None:
    for field_name in form.errors:
        if field_name not in form.fields:
            continue
        field = form.fields[field_name]
        bound_field = form[field_name]
        field.widget.attrs["aria-invalid"] = "true"
        field.widget.attrs["aria-describedby"] = f"{bound_field.auto_id}_errors"
