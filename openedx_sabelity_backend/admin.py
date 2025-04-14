from django.contrib import admin
from django.utils.html import format_html
from .models import (
    StripeCustomer,
    UserSubscription,
    UserCourse,
    PaymentRecord,
    StripeProduct,
    StripePrice
)


@admin.register(StripeCustomer)
class StripeCustomerAdmin(admin.ModelAdmin):
    list_display = ('user', 'stripe_customer_id', 'created', 'modified')
    search_fields = ('user__username', 'user__email', 'stripe_customer_id')
    raw_id_fields = ('user',)

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('user')


@admin.register(UserSubscription)
class UserSubscriptionAdmin(admin.ModelAdmin):
    list_display = ('user', 'stripe_subscription_id', 'status', 'courses_display', 'created_at', 'updated_at')
    list_filter = ('status', 'created_at')
    search_fields = ('user__username', 'user__email', 'stripe_subscription_id', 'stripe_customer_id')
    raw_id_fields = ('user',)
    readonly_fields = ('created_at', 'updated_at', 'canceled_at')

    def courses_display(self, obj):
        return f"{obj.used_courses}/{obj.courses_count}"

    courses_display.short_description = "Cursos (usados/total)"

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('user')


@admin.register(UserCourse)
class UserCourseAdmin(admin.ModelAdmin):
    list_display = ('user', 'course_id', 'subscription_info', 'assigned_at', 'expires_at')
    list_filter = ('assigned_at',)
    search_fields = ('user__username', 'user__email', 'course_id')
    raw_id_fields = ('user', 'subscription')

    def subscription_info(self, obj):
        if obj.subscription:
            return format_html(
                '<a href="{}">{}</a>',
                f'/admin/yourapp/usersubscription/{obj.subscription.id}/change/',
                f"{obj.subscription.stripe_subscription_id[:10]}... ({obj.subscription.status})"
            )
        return "-"

    subscription_info.short_description = "Suscripción"

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('user', 'subscription')


@admin.register(PaymentRecord)
class PaymentRecordAdmin(admin.ModelAdmin):
    list_display = ('invoice_id', 'subscription_link', 'user_info', 'amount_display', 'status', 'payment_date')
    list_filter = ('status', 'payment_date')
    search_fields = ('invoice_id', 'user_subscription__stripe_subscription_id', 'user_subscription__user__username')

    def subscription_link(self, obj):
        return format_html(
            '<a href="{}">{}</a>',
            f'/admin/yourapp/usersubscription/{obj.user_subscription.id}/change/',
            obj.user_subscription.stripe_subscription_id[:15]
        )

    subscription_link.short_description = "Suscripción"

    def user_info(self, obj):
        return obj.user_subscription.user.username

    user_info.short_description = "Usuario"

    def amount_display(self, obj):
        return f"${obj.amount_paid / 100:.2f}"

    amount_display.short_description = "Importe"

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('user_subscription', 'user_subscription__user')


class StripePriceInline(admin.TabularInline):
    model = StripePrice
    extra = 0
    fields = ('stripe_id', 'billing_cycle', 'amount_display', 'currency', 'active')
    readonly_fields = ('amount_display',)

    def amount_display(self, obj):
        if obj.id:
            return f"${obj.unit_amount / 100:.2f}"
        return "-"

    amount_display.short_description = "Importe"


@admin.register(StripeProduct)
class StripeProductAdmin(admin.ModelAdmin):
    list_display = ('name', 'stripe_id', 'courses_count', 'active', 'price_options')
    list_filter = ('active',)
    search_fields = ('name', 'stripe_id')
    inlines = [StripePriceInline]

    def price_options(self, obj):
        prices = obj.prices.filter(active=True)
        if not prices:
            return "-"
        return format_html(
            ", ".join(
                f'<span>{p.get_amount_display()} ({p.billing_cycle})</span>'
                for p in prices
            )
        )

    price_options.short_description = "Precios activos"


@admin.register(StripePrice)
class StripePriceAdmin(admin.ModelAdmin):
    list_display = ('stripe_id', 'product_name', 'get_amount_display', 'billing_cycle', 'active')
    list_filter = ('active', 'billing_cycle', 'currency')
    search_fields = ('stripe_id', 'product__name')

    def product_name(self, obj):
        return format_html(
            '<a href="{}">{}</a>',
            f'/admin/yourapp/stripeproduct/{obj.product.id}/change/',
            obj.product.name
        )

    product_name.short_description = "Producto"

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('product')
