"""Password rules added on top of Django's defaults (see AUTH_PASSWORD_VALIDATORS)."""

from django.core.exceptions import ValidationError


class MaximumLengthValidator:
    def __init__(self, max_length=128):
        self.max_length = max_length

    def validate(self, password, user=None):
        if len(password) > self.max_length:
            raise ValidationError(
                f"This password is too long. It must contain at most "
                f"{self.max_length} characters.",
                code="password_too_long",
            )

    def get_help_text(self):
        return f"Your password must contain at most {self.max_length} characters."


class NoWhitespaceValidator:
    def validate(self, password, user=None):
        if any(char.isspace() for char in password):
            raise ValidationError(
                "This password must not contain spaces or other whitespace.",
                code="password_has_whitespace",
            )

    def get_help_text(self):
        return "Your password must not contain spaces or other whitespace."
