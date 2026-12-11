import uuid

from django.db import models
from django.db.models import Q, Sum, CheckConstraint
from django.db.models.functions import Length
from django.conf import settings
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.core.validators import RegexValidator

from mikosite.images import ConvertedImageMixin

from .validators import ValidateMinAge

models.CharField.register_lookup(Length)

REGION_CHOICES = [
    ("DS", "dolnośląskie"),
    ("KP", "kujawsko-pomorskie"),
    ("LU", "lubelskie"),
    ("LB", "lubuskie"),
    ("LD", "łódzkie"),
    ("MA", "małopolskie"),
    ("MZ", "mazowieckie"),
    ("OP", "opolskie"),
    ("PK", "podkarpackie"),
    ("PD", "podlaskie"),
    ("PM", "pomorskie"),
    ("SL", "śląskie"),
    ("SK", "świętokrzyskie"),
    ("WN", "warmińsko-mazurskie"),
    ("WP", "wielkopolskie"),
    ("ZP", "zachodniopomorskie"),
    ('NA', 'nieznany'),
]

validate_discord_id = RegexValidator(
    regex=r'^[0-9]{17,20}\Z',
    message=_("Discord ID składa się z 17-20 cyfr."),
    code='invalid_discord_id',
)

PROFILE_IMAGE_SIZE = getattr(settings, 'PROFILE_IMAGE_SIZE', (320, 320))
PROFILE_WEBP_QUALITY = 85


class MikoUserManager(BaseUserManager):
    def create_user(self, username, email, password, **extra_fields):
        if not email:
            raise ValueError(_("The email must be set."))
        email = self.normalize_email(email)

        extra_fields.setdefault('date_of_birth', timezone.localdate())
        extra_fields.setdefault('region', 'NA')
        extra_fields.setdefault('is_staff', False)
        extra_fields.setdefault('is_superuser', False)

        user = self.model(username=username, email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, username, email, password, **extra_fields):
        extra_fields.setdefault('is_staff', True)
        extra_fields.setdefault('is_superuser', True)

        return self.create_user(username, email, password, **extra_fields)


class User(ConvertedImageMixin, AbstractUser):
    IMAGE_FIELD = 'profile_image'
    IMAGE_SIZE = PROFILE_IMAGE_SIZE
    IMAGE_QUALITY = PROFILE_WEBP_QUALITY

    id = models.UUIDField(
        primary_key=True,
        verbose_name=_("Unique User ID"),
        default=uuid.uuid4,
        editable=False,
    )
    email = models.EmailField(
        verbose_name=_("Email Address"),
        unique=True,
        blank=False,
        null=False,
    )
    region = models.CharField(
        verbose_name=_("Region"),
        max_length=2,
        choices=REGION_CHOICES,
        blank=False,
        null=False,
    )
    date_of_birth = models.DateField(
        verbose_name=_("Date of Birth"),
        validators=[ValidateMinAge(getattr(settings, 'MIN_AGE_YEARS', 13))],
        blank=False,
        null=False,
    )
    profile_image = models.ImageField(
        verbose_name=_("Profile Image"),
        upload_to='profile_images/',
        blank=True,
        null=True,
    )
    # Filled from a new Discord link or set by admins. No public form or serializer
    # writes it. The only place it is read over the API is the tutor list on
    # `/api/seminars/?discord_tutors=1`, which anyone may request.
    discord_id = models.CharField(
        verbose_name=_("Discord ID"),
        help_text=_("Liczbowe ID konta Discord (17-20 cyfr). Puste pole = brak."),
        max_length=20,
        unique=True,
        blank=True,
        null=True,
        validators=[validate_discord_id],
    )

    objects = MikoUserManager()

    def save(self, *args, **kwargs):
        # Unset is NULL and never '': the column is unique, and two empty
        # strings would collide where two NULLs do not.
        self.discord_id = self.discord_id or None
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.username} ({self.first_name} {self.last_name})"

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}"

    @property
    def activity_score(self):
        return self.activity_scores.aggregate(Sum('change'))['change__sum'] or 0

    class Meta:
        constraints = [
            CheckConstraint(
                condition=Q(username__length__gte=settings.MIN_USERNAME_LENGTH),
                violation_error_message=_(f'Nazwa użytkownika jest za krótka. Wymagana liczba znaków: {settings.MIN_USERNAME_LENGTH}.'),
                name='username_min_length',
            ),
            CheckConstraint(
                condition=Q(username__length__lte=settings.MAX_USERNAME_LENGTH),
                violation_error_message=_(f'Nazwa użytkownika jest za długa. Dopuszczalna liczba znaków: {settings.MAX_USERNAME_LENGTH}.'),
                name='username_max_length',
            ),
        ]


class ActivityScore(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, related_name='activity_scores', on_delete=models.CASCADE)
    change = models.IntegerField(blank=False, null=False)
    reason = models.CharField(max_length=255, blank=False, null=False)
    timestamp = models.DateTimeField(default=timezone.now, blank=False, null=False, editable=False)

    class Meta:
        indexes = [models.Index(name='activity_score_index', fields=['user', 'timestamp'], include=['change'])]

    def __str__(self):
        return f"{self.change} POINTS FOR {self.user.username} REASON {self.reason}"
