from django.contrib import admin
from django.utils.html import format_html
from django.urls import reverse
from .models import (
    StripeCustomer,
    UserSubscription,
    CustomerCourse,
    PaymentRecord,
    Product,
    Plan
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
    list_display = ('get_username', 'plan', 'status', 'stripe_subscription_id', 'created_at',
                    'available_courses_display')
    list_filter = ('status', 'created_at')
    search_fields = ('customer__user__username', 'customer__user__email', 'stripe_subscription_id')
    raw_id_fields = ('customer', 'plan')

    def get_username(self, obj):
        return obj.customer.user.username

    get_username.short_description = "Usuario"
    get_username.admin_order_field = 'customer__user__username'

    def available_courses_display(self, obj):
        return obj.available_courses()

    available_courses_display.short_description = "Cursos disponibles"

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('customer', 'customer__user', 'plan')


@admin.register(CustomerCourse)
class CustomerCourseAdmin(admin.ModelAdmin):
    list_display = ('get_username', 'course_id', 'subscription_info', 'assigned_at', 'expires_at')
    list_filter = ('assigned_at',)
    search_fields = ('customer__user__username', 'customer__user__email', 'course_id')
    raw_id_fields = ('customer',)

    def get_username(self, obj):
        return obj.customer.user.username
    get_username.short_description = "Usuario"
    get_username.admin_order_field = 'customer__user__username'

    def subscription_info(self, obj):
        subscriptions = obj.customer.subscriptions.filter(status='active').first()
        if subscriptions:
            return format_html(
                '<a href="{}">{}</a>',
                reverse('admin:openedx_sabelity_backend_usersubscription_change', args=[subscriptions.id]),
                f"{subscriptions.stripe_subscription_id[:10]}... ({subscriptions.status})"
            )
        return "-"

    subscription_info.short_description = "Subscription"

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('customer', 'customer__user')


@admin.register(PaymentRecord)
class PaymentRecordAdmin(admin.ModelAdmin):
    list_display = ('invoice_id', 'subscription_link', 'user_info', 'amount_display', 'status', 'payment_date')
    list_filter = ('status', 'payment_date')
    search_fields = ('invoice_id', 'user_subscription__stripe_subscription_id', 'user_subscription__customer__user__username')

    def subscription_link(self, obj):
        return format_html(
            '<a href="{}">{}</a>',
            reverse('admin:openedx_sabelity_backend_usersubscription_change', args=[obj.user_subscription.id]),
            obj.user_subscription.stripe_subscription_id[:15]
        )

    subscription_link.short_description = "Subscription"

    def user_info(self, obj):
        return obj.user_subscription.customer.user.username

    user_info.short_description = "User"

    def amount_display(self, obj):
        return f"${obj.amount_paid / 100:.2f}"

    amount_display.short_description = "Amount"

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('user_subscription', 'user_subscription__customer', 'user_subscription__customer__user')


class PlanInline(admin.TabularInline):
    model = Plan
    extra = 0
    fields = ('stripe_id', 'billing_cycle', 'amount_display', 'currency', 'active')
    readonly_fields = ('amount_display',)

    def amount_display(self, obj):
        if obj.id:
            return f"${obj.unit_amount / 100:.2f}"
        return "-"

    amount_display.short_description = "Importe"


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ('name', 'stripe_id', 'courses_count', 'active', 'price_options')
    list_filter = ('active',)
    search_fields = ('name', 'stripe_id')
    inlines = [PlanInline]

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

    price_options.short_description = "Active Prices"


@admin.register(Plan)
class PlanAdmin(admin.ModelAdmin):
    list_display = ('stripe_id', 'product_name', 'get_amount_display', 'billing_cycle', 'active')
    list_filter = ('active', 'billing_cycle', 'currency')
    search_fields = ('stripe_id', 'product__name')

    def product_name(self, obj):
        return format_html(
            '<a href="{}">{}</a>',
            reverse('admin:openedx_sabelity_backend_product_change', args=[obj.product.id]),
            obj.product.name
        )

    product_name.short_description = "Product"

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('product')
