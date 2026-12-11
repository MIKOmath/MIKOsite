import re

from django.db import migrations


def backfill_discord_ids(apps, schema_editor):
    db = schema_editor.connection.alias
    users = apps.get_model('accounts', 'User').objects.using(db)
    accounts = apps.get_model('socialaccount', 'SocialAccount').objects.using(db)
    links = accounts.filter(provider='discord').order_by('date_joined', 'pk')
    assigned = set(users.exclude(discord_id__isnull=True).values_list('discord_id', flat=True))
    for user_id, uid in links.values_list('user_id', 'uid').iterator():
        if uid in assigned or not re.fullmatch(r'[0-9]{17,20}', uid):
            continue
        if users.filter(pk=user_id, discord_id__isnull=True).update(discord_id=uid):
            assigned.add(uid)


class Migration(migrations.Migration):
    dependencies = [
        ('accounts', '0018_user_discord_id'),
        ('socialaccount', '0006_alter_socialaccount_extra_data'),
    ]

    operations = [
        # Copied IDs cannot later be distinguished from manual assignments.
        migrations.RunPython(backfill_discord_ids, migrations.RunPython.noop),
    ]
