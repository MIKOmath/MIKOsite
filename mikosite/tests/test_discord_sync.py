from importlib import import_module

from allauth.core.context import request_context
from allauth.socialaccount.models import SocialAccount, SocialLogin
from django.apps import apps
from django.db import connection
from django.test import RequestFactory, TestCase, override_settings

from accounts.models import User
from .test_auth_social import DEMO_PROVIDERS

DISCORD_ID = '770258083598958622'
OTHER_ID = '123456789012345678'


def member(username, discord_id=None):
    return User.objects.create(
        username=username, email=f'{username}@test.com', region='NA',
        date_of_birth='2000-01-01', discord_id=discord_id,
    )


class DiscordSyncTests(TestCase):
    def setUp(self):
        self.request = RequestFactory().get('/accounts/discord/login/callback/')
        self.request.session = {}

    def test_discord_signup(self):
        user = User(username='signup', email='signup@test.com', region='NA',
                    date_of_birth='2000-01-01')
        login = SocialLogin(user=user, account=SocialAccount(provider='discord', uid=DISCORD_ID))
        login.save(self.request)
        self.assertEqual(user.discord_id, DISCORD_ID)
        user.refresh_from_db()
        self.assertEqual(user.discord_id, DISCORD_ID)

    @override_settings(SOCIALACCOUNT_PROVIDERS=DEMO_PROVIDERS)
    def test_connect_existing_user(self):
        user = member('existing')
        login = SocialLogin(account=SocialAccount(provider='discord', uid=DISCORD_ID))
        self.request.user = user
        with request_context(self.request):
            login.connect(self.request, user)
        self.assertEqual(user.discord_id, DISCORD_ID)
        user.refresh_from_db()
        self.assertEqual(user.discord_id, DISCORD_ID)

    def test_manual_id_survives_link_and_later_login(self):
        user = member('manual', OTHER_ID)
        account = SocialAccount.objects.create(user=user, provider='discord', uid=DISCORD_ID)
        user.refresh_from_db()
        self.assertEqual(user.discord_id, OTHER_ID)
        user.discord_id = None
        user.save()
        account.save()
        user.refresh_from_db()
        self.assertIsNone(user.discord_id)

    def test_conflict_keeps_both_the_manual_assignment_and_the_new_link(self):
        owner = member('owner', DISCORD_ID)
        user = member('existing')
        SocialAccount.objects.create(user=user, provider='discord', uid=DISCORD_ID)
        user.refresh_from_db()
        owner.refresh_from_db()
        self.assertIsNone(user.discord_id)
        self.assertEqual(owner.discord_id, DISCORD_ID)
        self.assertTrue(user.socialaccount_set.filter(uid=DISCORD_ID).exists())

    def test_other_providers_and_invalid_ids_are_ignored(self):
        user = member('existing')
        SocialAccount.objects.create(user=user, provider='google', uid=DISCORD_ID)
        SocialAccount.objects.create(user=user, provider='discord', uid='invalid')
        user.refresh_from_db()
        self.assertIsNone(user.discord_id)

    def test_backfill_existing_links(self):
        linked = member('linked')
        manual = member('manual', OTHER_ID)
        conflict = member('conflict')
        ignored = member('ignored')
        # Insert old links without triggering the new post_save handler.
        SocialAccount.objects.bulk_create([
            SocialAccount(user=linked, provider='discord', uid=DISCORD_ID),
            SocialAccount(user=manual, provider='discord', uid='3' * 18),
            SocialAccount(user=conflict, provider='discord', uid=OTHER_ID),
            SocialAccount(user=ignored, provider='google', uid='4' * 18),
            SocialAccount(user=ignored, provider='discord', uid='invalid'),
        ])
        migration = import_module('accounts.migrations.0019_backfill_discord_ids')
        with connection.schema_editor(atomic=False) as editor:
            migration.backfill_discord_ids(apps, editor)
            migration.backfill_discord_ids(apps, editor)
        users = User.objects.filter(pk__in=[linked.pk, manual.pk, conflict.pk, ignored.pk])
        self.assertEqual(dict(users.values_list('username', 'discord_id')), {
            'linked': DISCORD_ID, 'manual': OTHER_ID, 'conflict': None, 'ignored': None,
        })
