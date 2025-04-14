"""
Database models for openedx_sabelity_backend.
"""
from model_utils.models import TimeStampedModel
from django.db import models
from django.contrib.auth import get_user_model

User = get_user_model()

class user_subscription(TimeStampedModel):
    """
    TODO: replace with a brief description of the model.

    TODO: Add either a negative or a positive PII annotation to the end of this docstring.  For more
    information, see OEP-30:
    https://open-edx-proposals.readthedocs.io/en/latest/oep-0030-arch-pii-markup-and-auditing.html
    """

    # TODO: add field definitions

    def __str__(self):
        """
        Get a string representation of this model instance.
        """
        # TODO: return a string appropriate for the data fields
        return '<user_subscription, ID: {}>'.format(self.id)


class StripeCustomer(TimeStampedModel):
    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name='stripe_customer'
    )
    stripe_customer_id = models.CharField(max_length=100, unique=True)


    def __str__(self):
        return f"{self.user.username} - {self.stripe_customer_id}"


class UserSubscription(models.Model):
    STATUS_CHOICES = [
        ('active', 'Activa'),
        ('past_due', 'Pago pendiente'),
        ('canceled', 'Cancelada'),
        ('unpaid', 'Impagada'),
        ('trialing', 'En periodo de prueba'),
    ]

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='subscriptions')
    stripe_subscription_id = models.CharField(max_length=100, unique=True)
    stripe_customer_id = models.CharField(max_length=100)
    stripe_price_id = models.CharField(max_length=100)
    courses_count = models.PositiveIntegerField(default=0)
    used_courses = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='active')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    canceled_at = models.DateTimeField(null=True, blank=True)

    def available_courses(self):
        """Devuelve el número de cursos disponibles."""
        return self.courses_count - self.used_courses

    def __str__(self):
        return f"Subscription {self.stripe_subscription_id} for {self.user.username}"


class UserCourse(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='courses')
    subscription = models.ForeignKey(UserSubscription, on_delete=models.SET_NULL,
                                     null=True, related_name='assigned_courses')
    course_id = models.CharField(max_length=100)  # ID del curso en Open edX
    assigned_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        unique_together = ('user', 'course_id')

    def __str__(self):
        return f"{self.user.username} - {self.course_id}"


class PaymentRecord(models.Model):
    user_subscription = models.ForeignKey(UserSubscription, on_delete=models.CASCADE,
                                          related_name='payments')
    invoice_id = models.CharField(max_length=100, unique=True)
    amount_paid = models.PositiveIntegerField()  # en centavos
    status = models.CharField(max_length=20, default='paid')
    payment_date = models.DateTimeField()
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Payment {self.invoice_id} for subscription {self.user_subscription.stripe_subscription_id}"


class StripeProduct(models.Model):
    stripe_id = models.CharField(max_length=100, unique=True)
    name = models.CharField(max_length=100)
    active = models.BooleanField(default=True)
    description = models.TextField(blank=True, null=True)
    metadata = models.JSONField(default=dict)
    courses_count = models.PositiveIntegerField(default=0) # TODO: Find a way to set from stripe in command import products

    def __str__(self):
        return self.name


class StripePrice(models.Model):
    stripe_id = models.CharField(max_length=100, unique=True)
    product = models.ForeignKey(StripeProduct, on_delete=models.CASCADE, related_name='prices')
    currency = models.CharField(max_length=3)
    billing_cycle = models.CharField(max_length=20)  # 'monthly', 'annual', etc.
    unit_amount = models.IntegerField()  # en centavos
    active = models.BooleanField(default=True)
    metadata = models.JSONField(default=dict)

    def __str__(self):
        return f"{self.product.name} - {self.get_amount_display()} {self.billing_cycle}"

    def get_amount_display(self):
        return f"{self.unit_amount / 100:.2f} {self.currency.upper()}"

