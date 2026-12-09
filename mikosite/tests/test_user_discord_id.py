"""A member's Discord ID: administrators set it in the admin panel, and that is
the only place it is written. The API reads it only as a tutor mention on
`/api/seminars/?discord_tutors=1` (tested in `test_api_seminars`)."""
from django.core.exceptions import ValidationError
from django.core.cache import cache
from django.db import IntegrityError, connection, transaction
from django.test import TestCase
from django.utils import timezone
from rest_framework import status

from accounts.models import User

from .api_base import PASSWORD, ApiPlaneTestCase, collect_keys
from .auth_base import TURNSTILE_OK
from .test_auth_signup import SIGNUP_URL, signup_payload

DISCORD_ID = '770258083598958622'
OTHER_DISCORD_ID = '123456789012345678'


def change_url(user):
    return f'/admin/accounts/user/{user.pk}/change/'


def change_form_payload(user, **overrides):
    """The admin change form as a browser would post it back, untouched."""
    joined = timezone.localtime(user.date_joined)
    payload = {
        'username': user.username,
        'first_name': user.first_name,
        'last_name': user.last_name,
        'email': user.email,
        'region': user.region,
        'date_of_birth': str(user.date_of_birth),
        'discord_id': user.discord_id or '',
        'is_active': 'on',
        'date_joined_0': joined.strftime('%d.%m.%Y'),
        'date_joined_1': joined.strftime('%H:%M:%S'),
    }
    payload.update(overrides)
    return payload


class DiscordIdFieldTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(
            username='marek', email='marek@test.com', password=PASSWORD,
            date_of_birth='2000-01-01',
        )

    def test_an_account_starts_without_one(self):
        self.assertIsNone(self.user.discord_id)

    def test_the_column_holds_a_null_rather_than_an_empty_string(self):
        with connection.cursor() as cursor:
            cursor.execute('SELECT COUNT(*) FROM accounts_user WHERE discord_id IS NOT NULL')
            self.assertEqual(cursor.fetchone()[0], 0)

    def test_a_real_id_is_accepted_and_kept_digit_for_digit(self):
        for discord_id in (DISCORD_ID, '1' * 17, '9' * 20):
            with self.subTest(discord_id=discord_id):
                self.user.discord_id = discord_id
                self.user.full_clean()
                self.user.save()
                self.user.refresh_from_db()
                self.assertEqual(self.user.discord_id, discord_id)

    def test_anything_that_is_not_seventeen_to_twenty_digits_is_refused(self):
        for bad in ('1234', '1' * 16, '1' * 21, 'marek#1234', '77025808359895862a',
                    ' 770258083598958622', '770258083598958622\n', '-70258083598958622',
                    '٧٧٠٢٥٨٠٨٣٥٩٨٩٥٨٦٢٢'):
            with self.subTest(bad=bad):
                self.user.discord_id = bad
                with self.assertRaises(ValidationError) as caught:
                    self.user.full_clean()
                self.assertIn('discord_id', caught.exception.message_dict)

    def test_two_accounts_cannot_share_one(self):
        self.user.discord_id = DISCORD_ID
        self.user.save()
        twin = User.objects.create_user(username='twin', email='twin@test.com', password=PASSWORD)

        twin.discord_id = DISCORD_ID
        with self.assertRaises(ValidationError):
            twin.full_clean()
        with self.assertRaises(IntegrityError), transaction.atomic():
            twin.save()

    def test_any_number_of_accounts_may_have_none(self):
        for index in range(3):
            User.objects.create_user(
                username=f'pusty{index}', email=f'pusty{index}@test.com', password=PASSWORD,
            )

        self.assertGreaterEqual(User.objects.filter(discord_id__isnull=True).count(), 4)

    def test_an_empty_string_is_stored_as_none_so_blanks_never_collide(self):
        for index in range(2):
            user = User.objects.create_user(
                username=f'blank{index}', email=f'blank{index}@test.com', password=PASSWORD,
                discord_id='',
            )
            user.refresh_from_db()
            self.assertIsNone(user.discord_id)

    def test_saving_other_fields_leaves_it_alone(self):
        self.user.discord_id = DISCORD_ID
        self.user.save()

        same_user = User.objects.get(pk=self.user.pk)
        same_user.first_name = 'Marek'
        same_user.save(update_fields=['first_name'])

        self.user.refresh_from_db()
        self.assertEqual(self.user.discord_id, DISCORD_ID)


class DiscordIdApiTests(ApiPlaneTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        for user, discord_id in ((cls.member, DISCORD_ID), (cls.admin, OTHER_DISCORD_ID)):
            user.discord_id = discord_id
            user.save()

    def user_urls(self):
        return [
            '/api/users/', '/api/users/me/', f'/api/users/{self.member.pk}/',
            f'/api/users/{self.admin.pk}/', '/api/user-activity/', '/api/user-activity/me/',
            '/api/linked-accounts/', '/api/activity-scores/', '/api/bios/', '/api/posts/',
            '/api/seminars/',
        ]

    def test_no_caller_reads_it_through_the_api_not_even_about_themselves(self):
        for caller in (self.as_anonymous, self.as_member, self.as_staff, self.as_admin):
            for url in self.user_urls():
                with self.subTest(caller=caller.__name__, url=url):
                    caller()
                    response = self.client.get(url)
                    self.assertNotIn('discord_id', collect_keys(response.data))
                    self.assertNotIn(DISCORD_ID, response.content.decode())
                    self.assertNotIn(OTHER_DISCORD_ID, response.content.decode())

    def test_a_member_cannot_set_their_own_through_the_api(self):
        self.as_member()

        for method in (self.client.patch, self.client.put):
            response = method(f'/api/users/{self.member.pk}/', {'discord_id': OTHER_DISCORD_ID})
            self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

        self.member.refresh_from_db()
        self.assertEqual(self.member.discord_id, DISCORD_ID)

    def test_the_api_ignores_it_even_from_an_administrator(self):
        self.as_admin()

        response = self.client.patch(f'/api/users/{self.staff.pk}/', {'discord_id': '1' * 18})

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.staff.refresh_from_db()
        self.assertIsNone(self.staff.discord_id)

    def test_an_account_created_through_the_api_has_none(self):
        self.as_admin()

        response = self.client.post('/api/users/', {
            'username': 'nowy', 'email': 'nowy@test.com', 'first_name': 'Nowy',
            'last_name': 'Uzytkownik', 'region': 'MZ', 'date_of_birth': '2005-01-01',
            'discord_id': '1' * 18,
        })

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertIsNone(User.objects.get(username='nowy').discord_id)


class DiscordIdMemberPagesTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.member = User.objects.create_user(
            username='member', email='member@test.com', password=PASSWORD,
            first_name='Marek', last_name='Testowy', date_of_birth='2000-01-01',
            discord_id=DISCORD_ID,
        )

    def setUp(self):
        cache.clear()

    def test_the_profile_page_does_not_show_it(self):
        self.client.force_login(self.member)

        response = self.client.get('/profile/')

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, DISCORD_ID)
        self.assertNotContains(response, 'discord_id')

    def test_the_profile_form_cannot_change_or_clear_it(self):
        self.client.force_login(self.member)

        for attempt in (OTHER_DISCORD_ID, ''):
            response = self.client.post('/profile/', {
                'first_name': 'Marek', 'last_name': 'Testowy', 'region': 'MZ',
                'date_of_birth': '2000-01-01', 'discord_id': attempt,
            })
            self.assertContains(response, 'Profil został zaktualizowany.')
            self.member.refresh_from_db()
            self.assertEqual(self.member.region, 'MZ')
            self.assertEqual(self.member.discord_id, DISCORD_ID)

    @TURNSTILE_OK
    def test_signup_cannot_smuggle_one_in(self, _):
        response = self.client.post(SIGNUP_URL, signup_payload(discord_id=OTHER_DISCORD_ID))

        self.assertEqual(response.status_code, 302)
        self.assertIsNone(User.objects.get(username='marek123').discord_id)

    def test_a_member_cannot_reach_the_admin_form(self):
        self.client.force_login(self.member)

        response = self.client.post(
            change_url(self.member), change_form_payload(self.member, discord_id=OTHER_DISCORD_ID),
        )

        self.assertNotEqual(response.status_code, 200)
        self.member.refresh_from_db()
        self.assertEqual(self.member.discord_id, DISCORD_ID)


class DiscordIdAdminPanelTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.boss = User.objects.create_superuser(
            username='boss', email='boss@test.com', password=PASSWORD,
        )
        cls.member = User.objects.create_user(
            username='member', email='member@test.com', password=PASSWORD,
            first_name='Marek', last_name='Testowy', region='MZ', date_of_birth='2000-01-01',
        )
        cls.other = User.objects.create_user(
            username='other', email='other@test.com', password=PASSWORD,
            region='MZ', date_of_birth='2000-01-01',
        )

    def setUp(self):
        self.client.force_login(self.boss)

    def test_the_change_form_offers_the_field(self):
        response = self.client.get(change_url(self.member))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="discord_id"')

    def test_the_change_form_shows_the_stored_value(self):
        self.member.discord_id = DISCORD_ID
        self.member.save()

        response = self.client.get(change_url(self.member))

        self.assertContains(response, f'value="{DISCORD_ID}"')

    def test_an_administrator_sets_it(self):
        response = self.client.post(
            change_url(self.member), change_form_payload(self.member, discord_id=DISCORD_ID),
        )

        self.assertEqual(response.status_code, 302, getattr(response, 'context', None)
                         and response.context['adminform'].form.errors)
        self.member.refresh_from_db()
        self.assertEqual(self.member.discord_id, DISCORD_ID)

    def test_saving_the_form_changes_nothing_else_about_the_account(self):
        before = User.objects.filter(pk=self.member.pk).values().get()

        self.client.post(
            change_url(self.member), change_form_payload(self.member, discord_id=DISCORD_ID),
        )

        after = User.objects.filter(pk=self.member.pk).values().get()
        # The panel's own date widget has no microseconds, on any save.
        before['date_joined'] = before['date_joined'].replace(microsecond=0)
        self.assertEqual({**before, 'discord_id': DISCORD_ID}, after)

    def test_an_administrator_clears_it_back_to_null(self):
        self.member.discord_id = DISCORD_ID
        self.member.save()

        response = self.client.post(
            change_url(self.member), change_form_payload(self.member, discord_id=''),
        )

        self.assertEqual(response.status_code, 302)
        self.member.refresh_from_db()
        self.assertIsNone(self.member.discord_id)

    def test_two_accounts_may_both_be_saved_blank(self):
        for user in (self.member, self.other):
            response = self.client.post(change_url(user), change_form_payload(user, discord_id=''))
            self.assertEqual(response.status_code, 302)

        self.assertEqual(User.objects.filter(discord_id__isnull=True).count(), User.objects.count())

    def test_a_malformed_id_is_refused_with_a_message(self):
        response = self.client.post(
            change_url(self.member), change_form_payload(self.member, discord_id='marek#1234'),
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Discord ID składa się z 17-20 cyfr.')
        self.member.refresh_from_db()
        self.assertIsNone(self.member.discord_id)

    def test_an_id_already_on_another_account_is_refused(self):
        self.other.discord_id = DISCORD_ID
        self.other.save()

        response = self.client.post(
            change_url(self.member), change_form_payload(self.member, discord_id=DISCORD_ID),
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn('discord_id', response.context['adminform'].form.errors)
        self.member.refresh_from_db()
        self.assertIsNone(self.member.discord_id)

    def test_the_member_list_can_be_searched_by_it(self):
        self.member.discord_id = DISCORD_ID
        self.member.save()

        response = self.client.get('/admin/accounts/user/', {'q': DISCORD_ID})

        found = [user.username for user in response.context['cl'].result_list]
        self.assertEqual(found, ['member'])

    def test_the_add_form_still_creates_an_account_without_one(self):
        response = self.client.post('/admin/accounts/user/add/', {
            'username': 'nowy1', 'email': 'nowy1@test.com', 'first_name': 'Nowy',
            'last_name': 'Uzytkownik', 'region': 'MZ', 'date_of_birth': '2000-01-01',
            'password1': 'Correct1!horse', 'password2': 'Correct1!horse',
            'usable_password': 'true',
        })

        self.assertEqual(response.status_code, 302, getattr(response, 'context', None)
                         and response.context['adminform'].form.errors)
        self.assertIsNone(User.objects.get(username='nowy1').discord_id)
