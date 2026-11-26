import os

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Create the initial staff superuser from environment variables if it does not exist."

    def handle(self, *args, **options):
        username = os.environ.get("BOOTSTRAP_ADMIN_USERNAME", "").strip()
        password = os.environ.get("BOOTSTRAP_ADMIN_PASSWORD", "")
        email = os.environ.get("BOOTSTRAP_ADMIN_EMAIL", "").strip()

        if not username and not password and not email:
            self.stdout.write("No bootstrap admin configured; skipping.")
            return
        if not username or not password:
            raise CommandError("Set both BOOTSTRAP_ADMIN_USERNAME and BOOTSTRAP_ADMIN_PASSWORD, or leave all bootstrap settings empty.")

        User = get_user_model()
        username_field = User.USERNAME_FIELD
        lookup = {username_field: username}
        if User.objects.filter(**lookup).exists():
            self.stdout.write("Bootstrap admin already exists; leaving its account unchanged.")
            return

        user = User(**lookup)
        email_field = User.get_email_field_name()
        if email and hasattr(user, email_field):
            setattr(user, email_field, email)
        try:
            validate_password(password, user=user)
        except ValidationError as exc:
            raise CommandError("Bootstrap admin password does not meet Django's password policy: " + "; ".join(exc.messages))

        user.set_password(password)
        user.is_staff = True
        user.is_superuser = True
        user.is_active = True
        user.save()
        self.stdout.write("Initial bootstrap admin created.")
