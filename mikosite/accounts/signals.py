from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models.signals import post_save
from django.dispatch import receiver

from allauth.socialaccount.models import SocialAccount

from .models import User, validate_discord_id


@receiver(post_save, sender=SocialAccount)
def fill_discord_id(sender, instance, created, raw, using, **kwargs):
    """Signup and connecting an existing user both create a SocialAccount."""
    if raw or not created or instance.provider != 'discord':
        return

    uid = str(instance.uid)
    try:
        validate_discord_id(uid)
    except ValidationError:
        return

    users = User.objects.using(using)
    try:
        with transaction.atomic(using=using):
            updated = users.filter(pk=instance.user_id, discord_id__isnull=True).update(
                discord_id=uid,
            )
    except IntegrityError:
        # A manual assignment on another user must not break OAuth.
        if users.filter(discord_id=uid).exists():
            return
        raise

    if updated:
        # Allauth keeps this user instance for the rest of signup/login.
        instance.user.discord_id = uid
