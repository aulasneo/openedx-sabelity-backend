from datetime import datetime
import stripe
import requests

from django.conf import settings
from django.shortcuts import redirect, render
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework.response import Response
from django.contrib import messages

from openedx_sabelity_backend import errors
from openedx_sabelity_backend.base_interfaces import logger
from openedx_sabelity_backend.models import Product, UserSubscription, StripeCustomer
from openedx_sabelity_backend.serializers.products import ProductSerializer
from openedx_sabelity_backend.stripe.services.checkout import CheckoutSessionService
from openedx_sabelity_backend.stripe.services.subscription import SubscriptionService, SubscriptionItemService
from openedx_sabelity_backend.utils import update_course_creator_status


class SubscriptionViewSet(viewsets.ViewSet):
    """
    ViewSet for managing subscriptions and purchase processes
    """
    permission_classes = [IsAuthenticated]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.checkout_service = CheckoutSessionService()
        self.subscription_service = SubscriptionService()
        self.subscription_item_service = SubscriptionItemService()


    @action(detail=False, methods=['post'])
    def create_checkout(self, request):
        """
        Creates a checkout session for a subscription

        Request Body:
        {
            "plan_type": "prod_S5rLn3ISHCMmB1",
            "billing_cycle": "month" // optional, default: "month"
        }

        Returns:
            Response with checkout session details or error
        """
        plan_type = request.data.get('plan_type', "prod_SAlhJ3R2HsYiHP")
        billing_cycle = request.data.get('billing_cycle', 'month')

        if not plan_type:
            return Response(
                {'error': 'plan_type is required'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Success and cancellation URLs
        base_url = request.build_absolute_uri('/').rstrip('/')
        success_url = f"{base_url}/api/v1/course-subscription/success?session_id={{CHECKOUT_SESSION_ID}}"
        cancel_url = f"{base_url}/"

        # Create the checkout session
        try:
            result = self.checkout_service.create_checkout_for_plan(
                user=request.user,
                plan_type=plan_type,
                success_url=success_url,
                cancel_url=cancel_url,
                billing_cycle=billing_cycle
            )

            return Response(result)
        except Exception as e:
            return Response(
                {'error': str(e)},
                status=status.HTTP_400_BAD_REQUEST
            )

    @action(detail=False, methods=['get'])
    def list_products(self, request, *args, **kwargs):
        try:
            products = Product.objects.all().order_by('-name')
            data = ProductSerializer(products, many=True).data

            if not data:
                raise errors.DataSourceEmpty('Empty data for request parameters')

            response_status = status.HTTP_200_OK

        except errors.DataSourceEmpty as ex1:
            logger.error(f"{str(ex1)}")
            data = {'content': []}
            response_status = status.HTTP_204_NO_CONTENT

        except Exception as ex:
            logger.error(f"Unexpected error fetching list products: {ex}")
            raise

        return Response(data, response_status)

    @action(detail=False, methods=['get'], permission_classes=[IsAuthenticated])
    def success(self, request):
        """
        View that handles the redirection after a successful Stripe payment with multiple products.

        This view:
        1. Retrieves the session_id from the URL
        2. Verifies the transaction status with Stripe
        3. Gets detailed information about all products in the subscription
        4. Calculates total access and benefits
        5. Renders the template with the subscription details
        """
        session_id = request.GET.get('session_id')

        if not session_id:
            messages.error(request, "Solicitud inválida - falta información de la sesión.")
            return redirect('subscription_plans')

        try:
            # 1. Get checkout session details
            session = self.checkout_service.retrieve_session(session_id)
            subscription_id = session.get('subscription')

            # Initialize variables for subscription details
            subscription_status = None
            current_period_end = None
            plan_details = []
            total_courses_count = 0

            # 2. Get subscription details if available
            if subscription_id:
                try:
                    # Initialize subscription service if it doesn't exist
                    if not hasattr(self, 'subscription_service'):
                        self.subscription_service = SubscriptionService()

                    # Get subscription details
                    subscription_details = self.subscription_service.retrieve_subscription(subscription_id)

                    # Extract basic subscription information
                    if subscription_details:
                        # Get status
                        subscription_status = getattr(subscription_details, 'status', None)
                        if not subscription_status and isinstance(subscription_details, dict):
                            subscription_status = subscription_details.get('status')

                        # Get billing period end date
                        period_end_timestamp = None
                        if hasattr(subscription_details, 'current_period_end'):
                            period_end_timestamp = subscription_details.current_period_end
                        elif isinstance(subscription_details, dict) and 'current_period_end' in subscription_details:
                            period_end_timestamp = subscription_details['current_period_end']

                        if period_end_timestamp:
                            current_period_end = datetime.fromtimestamp(period_end_timestamp)

                        # Process all items in the subscription
                        items = []
                        if hasattr(subscription_details, 'items') and hasattr(subscription_details.items, 'data'):
                            items = subscription_details.items.data
                        elif isinstance(subscription_details, dict) and 'items' in subscription_details:
                            items = subscription_details['items']['data']

                        for item in items:
                            # Extract product ID and quantity
                            product_id = None
                            quantity = 1

                            if hasattr(item, 'price') and hasattr(item.price, 'product'):
                                product_id = item.price.product
                                quantity = getattr(item, 'quantity', 1)
                            elif isinstance(item, dict) and 'price' in item:
                                if hasattr(item['price'], 'get'):
                                    product_id = item['price'].get('product')
                                else:
                                    product_id = item['price']['product']
                                quantity = item.get('quantity', 1)

                            if product_id:
                                try:
                                    # Get product details from database
                                    product = Product.objects.get(stripe_id=product_id)
                                    product.prices.get(billing_cycle=item['plan']['interval'])
                                    # Calculate courses for this item
                                    item_courses = product.courses_count * quantity
                                    total_courses_count += item_courses

                                    # Add to plan details
                                    plan_details.append({
                                        'product_id': product_id,
                                        'name': product.name,
                                        'description': product.description,
                                        'quantity': quantity,
                                        'courses_count': item_courses,
                                        # 'unit_price': product.get_price_display()
                                    })
                                except Product.DoesNotExist:
                                    plan_details.append({
                                        'product_id': product_id,
                                        'name': 'Producto no encontrado',
                                        'quantity': quantity
                                    })

                except Exception as e:
                    logger.warning(f"Error getting subscription details: {str(e)}")
            else:
                logger.warning(f"No subscription ID found in session {session_id}")
                subscription_status = "pending"


            # Update user to courseCreator status after successful payment confirmation
            try:
                update_course_creator_status(request.user, 'granted')
                logger.info(f"Successfully updated courseCreator status for user {request.user.username} after successful payment")
            except Exception as creator_error:
                logger.error(f"Failed to update courseCreator status for user {request.user.username}: {str(creator_error)}")
                # Don't fail the success page if courseCreator update fails
                # Just log the error and continue

            # Prepare context for template
            from urllib.parse import urlparse
            cms_site_name = getattr(settings, 'CMS_BASE', None)
            if not cms_site_name:
                cms_root_url = getattr(settings, 'CMS_ROOT_URL', None)
                if cms_root_url:
                    cms_site_name = urlparse(cms_root_url).netloc
            if not cms_site_name:
                cms_site_name = 'studio'
            context = {
                'session_id': session_id,
                'subscription_id': subscription_id,
                'current_period_end': current_period_end,
                'products': plan_details,
                'products_count': len(plan_details),
                'total_courses_count': total_courses_count,
                'subscription_status': subscription_status,
                'payment_status': session.get('payment_status'),
                'customer_email': session.get('customer_details', {}).get('email', request.user.email),
                'timestamp': datetime.now(),
                'cms_site_name': cms_site_name
            }

            return render(request, 'openedx_sabelity_backend/success_subscription.html', context)

        except Exception as e:
            logger.error(f"Error processing success page for session {session_id}: {str(e)}")
            messages.error(request,
                           "Ocurrió un error al verificar tu pago. Si tu pago fue exitoso, tu suscripción se activará pronto.")
            return redirect('subscription_plans')

    @action(detail=False, methods=['get'], permission_classes=[IsAuthenticated])
    def list_subscriptions(self, request):
        """
        List all subscriptions associated with the authenticated user.

        This endpoint:
        1. Retrieves the user's Stripe customer
        2. Fetches all subscriptions associated with the customer
        3. Returns a simplified version of each subscription

        Returns:
            Response with a list of subscriptions containing basic information:
            - Subscription ID
            - Status
            - Plan name
            - Amount
            - Current period dates
        """
        try:
            # Initialize subscription service
            subscription_service = SubscriptionService()

            # Get customer for current user
            customer_id = request.user.stripe_customer.stripe_customer_id

            # Get all subscriptions for this customer (active, past, and canceled)
            subscriptions = subscription_service.list_customer_subscriptions(
                customer_id=customer_id,
                limit=10  # Increased limit to get more subscriptions
            )

            # Check if there are any subscriptions
            if not subscriptions.data:
                return Response(
                    {'detail': 'No subscriptions found for this user'},
                    status=status.HTTP_404_NOT_FOUND
                )

            # Format response data with simplified subscription information
            subscription_list = []
            for sub in subscriptions.data:
                # Get basic information for this subscription
                try:
                    # Extract plan information (first item only for brevity)
                    plan_info = {}
                    if hasattr(sub, 'items') and hasattr(sub.items, 'data') and sub.items.data:
                        item = sub.items.data[0]
                        if hasattr(item, 'price'):
                            plan_info = {
                                'price_id': item.price.id,
                                'amount': item.price.unit_amount / 100 if hasattr(item.price, 'unit_amount') else 0,
                                'currency': item.price.currency if hasattr(item.price, 'currency') else 'usd',
                                'interval': item.price.recurring.interval if hasattr(item.price,
                                                                                     'recurring') else 'month',
                            }

                            # Try to get product name if available
                            if hasattr(item.price, 'product'):
                                try:
                                    product = Product.objects.get(stripe_id=item.price.product)
                                    plan_info['name'] = product.name
                                except Product.DoesNotExist:
                                    plan_info['name'] = 'Unknown Plan'

                    # Create simplified subscription object
                    subscription_data = {
                        'id': sub.id,
                        'status': sub.status,
                        'created': datetime.fromtimestamp(sub.created),
                        'current_period_start': datetime.fromtimestamp(sub.current_period_start),
                        'current_period_end': datetime.fromtimestamp(sub.current_period_end),
                        'cancel_at_period_end': sub.cancel_at_period_end,
                        'plan': plan_info
                    }

                    subscription_list.append(subscription_data)
                except Exception as e:
                    logger.warning(f"Error processing subscription {sub.id}: {str(e)}")
                    # Add minimal info if we can't process completely
                    subscription_list.append({
                        'id': sub.id,
                        'status': sub.status if hasattr(sub, 'status') else 'unknown',
                        'created': datetime.fromtimestamp(sub.created) if hasattr(sub, 'created') else None
                    })

            return Response(subscription_list)

        except StripeCustomer.DoesNotExist:
            return Response(
                {'detail': 'No Stripe customer found for this user'},
                status=status.HTTP_404_NOT_FOUND
            )
        except Exception as e:
            logger.error(f"Error listing user subscriptions: {str(e)}")
            return Response(
                {'error': 'Failed to retrieve subscription list'},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

    @action(detail=True, methods=['get'], permission_classes=[IsAuthenticated])
    def get_user_subscription(self, request, **kwargs):
        """
        Retrieve the detailed subscription information for the authenticated user.

        This endpoint:
        1. Retrieves the user's Stripe customer
        2. Fetches the specified subscription with all its products
        3. Returns comprehensive subscription information including all products,
           payment method, and payment history

        Returns:
            Response with subscription details including:
            - Subscription ID and status
            - Current period dates
            - All products in the subscription
            - Payment method
            - Payment history
            - Total courses count
        """
        try:
            # Initialize subscription service
            subscription_service = SubscriptionService()

            # Get customer for current user
            customer_id = request.user.stripe_customer.stripe_customer_id

            # Get and validate subscription_id
            subscription_id = kwargs.get('pk')
            if not subscription_id:
                return Response(
                    {'error': 'Subscription ID is required'},
                    status=status.HTTP_400_BAD_REQUEST
                )

            # Get detailed information about the subscription
            subscription_details = subscription_service.retrieve_subscription(subscription_id)

            # Get subscription items/products
            items = []
            if hasattr(subscription_details, 'items') and hasattr(subscription_details.items, 'data'):
                items = subscription_details.items.data
            elif isinstance(subscription_details, dict) and 'items' in subscription_details:
                items = subscription_details['items']['data']

            # Process each product in the subscription
            products = []
            total_courses_count = 0
            total_amount = 0

            for item in items:
                try:
                    # Extract product and price info safely
                    product_id = None
                    price_id = None
                    quantity = 1
                    amount = 0
                    currency = "USD"
                    interval = "month"

                    # Handle both object and dictionary access patterns
                    if hasattr(item, 'price'):
                        if hasattr(item.price, 'product'):
                            product_id = item.price.product
                        if hasattr(item.price, 'id'):
                            price_id = item.price.id
                        if hasattr(item.price, 'unit_amount'):
                            amount = item.price.unit_amount / 100  # Convert from cents
                        if hasattr(item.price, 'currency'):
                            currency = item.price.currency
                        if hasattr(item.price, 'recurring') and hasattr(item.price.recurring, 'interval'):
                            interval = item.price.recurring.interval
                        if hasattr(item, 'quantity'):
                            quantity = item.quantity
                    elif isinstance(item, dict) and 'price' in item:
                        price = item['price']
                        product_id = price.get('product') if hasattr(price, 'get') else price['product']
                        price_id = price.get('id') if hasattr(price, 'get') else price['id']
                        if 'unit_amount' in price:
                            amount = price['unit_amount'] / 100
                        if 'currency' in price:
                            currency = price['currency']
                        if 'recurring' in price and 'interval' in price['recurring']:
                            interval = price['recurring']['interval']
                        quantity = item.get('quantity', 1)

                    # Calculate line item amount
                    line_amount = amount * quantity
                    total_amount += line_amount

                    # Try to get product details from database
                    if product_id:
                        try:
                            product = Product.objects.get(stripe_id=product_id)

                            # Calculate courses for this product
                            courses_count = product.courses_count * quantity
                            total_courses_count += courses_count

                            product_data = {
                                'id': getattr(item, 'id', None) or item.get('id'),
                                'product_id': product_id,
                                'price_id': price_id,
                                'name': product.name,
                                'description': product.description,
                                'courses_count': courses_count,
                                'amount': amount,
                                'line_amount': line_amount,
                                'currency': currency,
                                'interval': interval,
                                'quantity': quantity
                            }
                            products.append(product_data)
                        except Product.DoesNotExist:
                            # If product not in our database, use basic data from Stripe
                            product_data = {
                                'id': getattr(item, 'id', None) or item.get('id'),
                                'product_id': product_id,
                                'price_id': price_id,
                                'name': 'Unknown Product',
                                'amount': amount,
                                'line_amount': line_amount,
                                'currency': currency,
                                'interval': interval,
                                'quantity': quantity
                            }
                            products.append(product_data)
                except Exception as e:
                    logger.warning(f"Error processing subscription item: {str(e)}")

            # Get subscription status and dates
            subscription_status = getattr(subscription_details, 'status', None)
            if not subscription_status and isinstance(subscription_details, dict):
                subscription_status = subscription_details.get('status')

            cancel_at_period_end = getattr(subscription_details, 'cancel_at_period_end', False)
            if not isinstance(cancel_at_period_end, bool) and isinstance(subscription_details, dict):
                cancel_at_period_end = subscription_details.get('cancel_at_period_end', False)

            # Get period dates
            period_start = None
            period_end = None

            if hasattr(subscription_details, 'current_period_start'):
                period_start = subscription_details.current_period_start
            elif isinstance(subscription_details, dict) and 'current_period_start' in subscription_details:
                period_start = subscription_details['current_period_start']

            if hasattr(subscription_details, 'current_period_end'):
                period_end = subscription_details.current_period_end
            elif isinstance(subscription_details, dict) and 'current_period_end' in subscription_details:
                period_end = subscription_details['current_period_end']

            # Format response data
            response_data = {
                'id': subscription_id,
                'status': subscription_status,
                'current_period_start': datetime.fromtimestamp(period_start) if period_start else None,
                'current_period_end': datetime.fromtimestamp(period_end) if period_end else None,
                'cancel_at_period_end': cancel_at_period_end,
                'products': products,
                'total_courses_count': total_courses_count,
                'total_amount': total_amount,
                'currency': products[0]['currency'] if products else 'USD'
            }

            # Add payment method information if available
            payment_method_id = None
            if hasattr(subscription_details, 'default_payment_method'):
                payment_method_id = subscription_details.default_payment_method
            elif isinstance(subscription_details, dict) and 'default_payment_method' in subscription_details:
                payment_method_id = subscription_details['default_payment_method']

            if payment_method_id:
                try:
                    payment_method = stripe.PaymentMethod.retrieve(payment_method_id)

                    # Extract payment method details
                    card_data = None
                    if payment_method.type == 'card' and hasattr(payment_method, 'card'):
                        card_data = {
                            'brand': payment_method.card.brand,
                            'last4': payment_method.card.last4,
                            'exp_month': payment_method.card.exp_month,
                            'exp_year': payment_method.card.exp_year,
                        }

                    response_data['payment_method'] = {
                        'id': payment_method.id,
                        'type': payment_method.type,
                        'card': card_data
                    }
                except Exception as e:
                    logger.warning(f"Could not retrieve payment method: {str(e)}")

            # Get payment history for this subscription
            try:
                invoices = stripe.Invoice.list(
                    customer=customer_id,
                    subscription=subscription_id,
                    limit=100,
                    status='paid'
                )

                payment_history = []
                for invoice in invoices.data:
                    # Extract payment information
                    invoice_period_start = getattr(invoice, 'period_start', None)
                    invoice_period_end = getattr(invoice, 'period_end', None)

                    payment = {
                        'id': invoice.id,
                        'number': invoice.number,
                        'amount_paid': invoice.amount_paid / 100,  # Convert from cents
                        'currency': invoice.currency,
                        'status': invoice.status,
                        'created': datetime.fromtimestamp(invoice.created),
                        'period_start': datetime.fromtimestamp(invoice_period_start) if invoice_period_start else None,
                        'period_end': datetime.fromtimestamp(invoice_period_end) if invoice_period_end else None,
                        'invoice_pdf': invoice.invoice_pdf,
                        'hosted_invoice_url': invoice.hosted_invoice_url,
                    }
                    payment_history.append(payment)

                response_data['payment_history'] = payment_history
            except Exception as e:
                logger.warning(f"Could not retrieve payment history: {str(e)}")
                response_data['payment_history'] = []

            return Response(response_data)

        except StripeCustomer.DoesNotExist:
            return Response(
                {'error': 'No Stripe customer found for this user'},
                status=status.HTTP_404_NOT_FOUND
            )
        except Exception as e:
            logger.error(f"Error retrieving user subscription: {str(e)}")
            return Response(
                {'error': 'Failed to retrieve subscription information'},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

    @action(detail=True, methods=['get'], permission_classes=[IsAuthenticated])
    def upcoming_invoice(self, request, **kwargs):
        """Return the upcoming invoice for a given subscription.

        This endpoint is consumed by the frontend billing section via
        `/api/v1/course-subscription/{subscription_id}/upcoming_invoice/`.

        Response format (amounts in cents to match Stripe):
        {
            "currency": "usd",
            "subtotal": 1000,
            "taxAmount": 210,
            "total": 1210,
            "lines": [
                {
                    "id": "il_...",
                    "description": "...",
                    "quantity": 1,
                    "unitAmount": 1000,
                    "amount": 1000
                }
            ]
        }
        """
        try:
            subscription_id = kwargs.get('pk')
            if not subscription_id:
                return Response(
                    {'error': 'Subscription ID is required'},
                    status=status.HTTP_400_BAD_REQUEST
                )

            try:
                stripe_customer = StripeCustomer.objects.get(user=request.user)
            except StripeCustomer.DoesNotExist:
                return Response(
                    {'error': 'No Stripe customer found for this user'},
                    status=status.HTTP_404_NOT_FOUND
                )

            customer_id = stripe_customer.stripe_customer_id

            # Verify that the subscription belongs to this customer
            subscription_details = self.subscription_service.retrieve_subscription(subscription_id)

            subscription_customer = None
            if hasattr(subscription_details, 'customer'):
                subscription_customer = subscription_details.customer
            elif isinstance(subscription_details, dict) and 'customer' in subscription_details:
                subscription_customer = subscription_details['customer']

            if subscription_customer != customer_id:
                return Response(
                    {'error': 'This subscription does not belong to the authenticated user'},
                    status=status.HTTP_403_FORBIDDEN
                )

            try:
                # Call Stripe's invoice preview endpoint directly via HTTP,
                # using the same api_key already configured globally by
                # BaseStripeService.initialize(). Do not embed any key here.
                stripe_key = stripe.api_key
                if not stripe_key:
                    return Response(
                        {
                            'error': 'Stripe is not configured in this environment',
                            'detail': 'stripe.api_key is empty when calling upcoming invoice',
                        },
                        status=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    )

                resp = requests.post(
                    "https://api.stripe.com/v1/invoices/create_preview",
                    data={
                        "customer": customer_id,
                        "subscription": subscription_id,
                    },
                    headers={"Authorization": f"Bearer {stripe_key}"},
                    timeout=10,
                )

                resp.raise_for_status()
                invoice = resp.json()

            except requests.exceptions.HTTPError as e:
                body = getattr(e.response, 'text', '')
                logger.error(f"Stripe HTTP error retrieving upcoming invoice: {e} - body={body}")
                return Response(
                    {
                        'error': 'Failed to retrieve upcoming invoice from Stripe',
                        'detail': body or str(e),
                    },
                    status=status.HTTP_502_BAD_GATEWAY
                )
            except Exception as e:
                detail_msg = f"{type(e).__name__}: {repr(e)}"
                logger.error(f"Unexpected error calling Stripe upcoming invoice: {detail_msg}")
                return Response(
                    {
                        'error': 'Failed to retrieve upcoming invoice',
                        'detail': detail_msg,
                    },
                    status=status.HTTP_500_INTERNAL_SERVER_ERROR
                )

            # Safely extract amounts in cents
            currency = (invoice.get('currency') if isinstance(invoice, dict) else None) or 'usd'

            # Stripe may or may not populate subtotal/total depending on invoice type.
            # Try several common fields to avoid returning null when we have data.
            subtotal = None
            total = None
            tax_amount = None

            if isinstance(invoice, dict):
                subtotal = (
                    invoice.get('subtotal')
                    or invoice.get('amount_subtotal')
                    or invoice.get('amount_due')
                )

                total = (
                    invoice.get('total')
                    or invoice.get('amount_due')
                    or invoice.get('amount_remaining')
                    or invoice.get('amount_paid')
                )

                tax_amount = invoice.get('tax')

            # Extract line items from invoice.lines.data
            lines_data = []
            raw_lines = None
            if isinstance(invoice, dict) and 'lines' in invoice and isinstance(invoice['lines'], dict):
                lines_obj = invoice['lines']

                # Start with the lines included in the preview response
                raw_lines = lines_obj.get('data') or []

                # If Stripe indicates there are more lines, fetch them explicitly
                try:
                    if lines_obj.get('has_more') and lines_obj.get('url'):
                        lines_url = lines_obj['url']  # e.g. "/v1/invoices/in_xxx/lines"
                        resp_lines = requests.get(
                            f"https://api.stripe.com{lines_url}",
                            params={"limit": 100},
                            headers={"Authorization": f"Bearer {stripe_key}"},
                            timeout=10,
                        )
                        resp_lines.raise_for_status()
                        full_lines = resp_lines.json()
                        if isinstance(full_lines, dict) and isinstance(full_lines.get('data'), list):
                            raw_lines = full_lines['data']
                except Exception as e:
                    # If this extra call fails, fall back to the original 10 lines
                    logger.warning(f"Error fetching full upcoming invoice lines: {str(e)}")

            if raw_lines:
                for line in raw_lines:
                    try:
                        line_id = getattr(line, 'id', None) or (line.get('id') if isinstance(line, dict) else None)
                        description = getattr(line, 'description', None)
                        if description is None and isinstance(line, dict):
                            description = line.get('description')

                        quantity = getattr(line, 'quantity', None)
                        if quantity is None and isinstance(line, dict):
                            quantity = line.get('quantity')

                        # Period information for display (epoch seconds)
                        period_start = None
                        period_end = None
                        if isinstance(line, dict) and 'period' in line and isinstance(line['period'], dict):
                            period_start = line['period'].get('start')
                            period_end = line['period'].get('end')

                        unit_amount = None
                        total_amount = None

                        # Try price.unit_amount and amount fields (support object and dict)
                        price_obj = None
                        if hasattr(line, 'price'):
                            price_obj = line.price
                        elif isinstance(line, dict):
                            price_obj = line.get('price')

                        if price_obj is not None:
                            if hasattr(price_obj, 'unit_amount'):
                                unit_amount = price_obj.unit_amount
                            elif isinstance(price_obj, dict):
                                unit_amount = price_obj.get('unit_amount')

                        if hasattr(line, 'amount'):
                            total_amount = line.amount
                        elif isinstance(line, dict):
                            total_amount = line.get('amount')

                        lines_data.append({
                            'id': line_id,
                            'description': description,
                            'quantity': quantity,
                            'periodStart': period_start,
                            'periodEnd': period_end,
                            'unitAmount': unit_amount,
                            'amount': total_amount,
                        })
                    except Exception as e:
                        logger.warning(f"Error processing upcoming invoice line: {str(e)}")

            response_data = {
                'currency': currency,
                'subtotal': subtotal,
                'taxAmount': tax_amount,
                'total': total,
                'lines': lines_data,
            }

            return Response(response_data)

        except Exception as e:
            logger.error(f"Error retrieving upcoming invoice for subscription {kwargs.get('pk')}: {str(e)}")
            return Response(
                {
                    'error': 'Failed to retrieve upcoming invoice',
                    'detail': str(e),
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

    @action(detail=False, methods=['get'], permission_classes=[IsAuthenticated])
    def billing_history(self, request):
        """Return all paid invoices for the authenticated user's Stripe customer.

        This is used by the frontend BillingHistoryPanel to show a global
        billing history (not tied to a single subscription) and the total
        billed in the current month.

        Response format (amounts in major currency units, e.g. USD):
        {
            "currency": "usd",
            "payments": [
                {
                    "id": "in_...",
                    "number": "...",
                    "amount_paid": 10.0,
                    "currency": "usd",
                    "status": "paid",
                    "created": "2025-01-05T15:00:00Z",
                    "period_start": "2025-01-05T15:00:00Z",
                    "period_end": "2025-02-05T15:00:00Z",
                    "invoice_pdf": "https://...",
                    "hosted_invoice_url": "https://...",
                }
            ],
            "current_month_total": 30.0,
        }
        """

        try:
            try:
                stripe_customer = StripeCustomer.objects.get(user=request.user)
            except StripeCustomer.DoesNotExist:
                return Response(
                    {'error': 'No Stripe customer found for this user'},
                    status=status.HTTP_404_NOT_FOUND,
                )

            customer_id = stripe_customer.stripe_customer_id

            # List all paid invoices for this customer (across subscriptions)
            invoices = stripe.Invoice.list(
                customer=customer_id,
                status='paid',
                limit=100,
            )

            # Also fetch subscriptions for this customer to know which ones are canceled
            subscriptions = stripe.Subscription.list(
                customer=customer_id,
                status='all',
                limit=100,
            )
            subscription_status_map = {}
            for sub in getattr(subscriptions, 'data', []) or []:
                try:
                    subscription_status_map[sub.id] = getattr(sub, 'status', None)
                except Exception:
                    continue

            payments = []
            current_month_total = 0.0

            # Determine current month/year in server timezone
            now = datetime.utcnow()
            current_year = now.year
            current_month = now.month

            for invoice in getattr(invoices, 'data', []) or []:
                try:
                    invoice_created = getattr(invoice, 'created', None)
                    created_dt = datetime.fromtimestamp(invoice_created) if invoice_created else None

                    sub_id = getattr(invoice, 'subscription', None)
                    sub_status = subscription_status_map.get(sub_id)

                    amount_major = (invoice.amount_paid or 0) / 100.0

                    # (Reverted) Do not extract detailed line items here; keep billing_history minimal

                    # Try to infer product/plan information from the first invoice line
                    subscription_name = None
                    billing_cycle = None
                    try:
                        lines = getattr(invoice, 'lines', None)
                        raw_lines = getattr(lines, 'data', None) if lines is not None else None
                        first_line = raw_lines[0] if raw_lines else None
                        if first_line is not None:
                            price_obj = getattr(first_line, 'price', None)
                            if price_obj is None and isinstance(first_line, dict):
                                price_obj = first_line.get('price')

                            product_id = None
                            interval = None
                            if price_obj is not None:
                                if hasattr(price_obj, 'product'):
                                    product_id = price_obj.product
                                elif isinstance(price_obj, dict):
                                    product_id = price_obj.get('product')

                                # Try to get recurring interval if present
                                recurring_obj = None
                                if hasattr(price_obj, 'recurring'):
                                    recurring_obj = price_obj.recurring
                                elif isinstance(price_obj, dict):
                                    recurring_obj = price_obj.get('recurring')

                                if recurring_obj is not None:
                                    if hasattr(recurring_obj, 'interval'):
                                        interval = recurring_obj.interval
                                    elif isinstance(recurring_obj, dict):
                                        interval = recurring_obj.get('interval')

                            if product_id:
                                try:
                                    product = Product.objects.get(stripe_id=product_id)
                                    subscription_name = product.name
                                except Product.DoesNotExist:
                                    subscription_name = None

                            billing_cycle = interval
                    except Exception as plan_e:
                        logger.warning(f"Error inferring plan info from invoice in billing_history: {str(plan_e)}")

                    payment = {
                        'id': invoice.id,
                        'number': getattr(invoice, 'number', None),
                        'subscription_id': sub_id,
                        'subscription_status': sub_status,
                        'subscription_name': subscription_name,
                        'billing_cycle': billing_cycle,
                        'amount_paid': amount_major,
                        'currency': getattr(invoice, 'currency', 'usd'),
                        'status': getattr(invoice, 'status', None),
                        'created': created_dt,
                        'invoice_pdf': getattr(invoice, 'invoice_pdf', None),
                        'hosted_invoice_url': getattr(invoice, 'hosted_invoice_url', None),
                    }
                    payments.append(payment)

                    # Sum invoices for the current month, excluding invoices whose subscriptions are canceled
                    if (
                        created_dt
                        and created_dt.year == current_year
                        and created_dt.month == current_month
                        and sub_status != 'canceled'
                    ):
                        current_month_total += amount_major
                except Exception as inner_e:
                    logger.warning(f"Error processing invoice in billing_history: {str(inner_e)}")

            currency = None
            if payments:
                currency = payments[0].get('currency') or 'usd'
            else:
                currency = 'usd'

            return Response(
                {
                    'currency': currency,
                    'payments': payments,
                    'current_month_total': current_month_total,
                }
            )

        except Exception as e:
            logger.error(f"Error retrieving billing history: {str(e)}")
            return Response(
                {
                    'error': 'Failed to retrieve billing history',
                    'detail': str(e),
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    @action(detail=False, methods=['delete'], permission_classes=[IsAuthenticated])
    def cancel_subscription(self, request):
        """
        Cancel the user's active subscription.

        Request Body:
        {
            "subscription_id": "sub_12345",
            "cancel_at_period_end": true, // optional, default: false
            "cancellation_reason": "string" // optional
        }

        Returns:
            Response with cancellation confirmation or error
        """
        subscription_id = request.data.get('subscription_id')
        cancel_at_period_end = request.data.get('cancel_at_period_end', False) # If is True, subscription cancel at the end of period
        cancellation_reason = request.data.get('cancellation_reason', '')

        if not subscription_id:
            return Response(
                {'error': 'subscription_id is required'},
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            # Initialize subscription service
            subscription_service = SubscriptionService()

            # Get customer ID for current user - use the same approach as in get_user_subscription
            customer_id = StripeCustomer.objects.get(user=request.user).stripe_customer_id

            # Get subscription details
            subscription = subscription_service.retrieve_subscription(subscription_id)

            # Verify subscription belongs to this customer
            # Use safe dictionary access in case it's returned as dictionary-like object
            subscription_customer = None
            if hasattr(subscription, 'customer'):
                subscription_customer = subscription.customer
            elif isinstance(subscription, dict) and 'customer' in subscription:
                subscription_customer = subscription['customer']

            if subscription_customer != customer_id:
                return Response(
                    {'error': 'This subscription does not belong to the authenticated user'},
                    status=status.HTTP_403_FORBIDDEN
                )

            # Cancel the subscription
            _ = subscription_service.cancel_subscription(
                subscription_id=subscription_id,
                cancel_at_period_end=cancel_at_period_end
            )

            # Return appropriate response based on cancellation type
            if cancel_at_period_end:
                # Handle end date calculation safely whether it's an attribute or dictionary key
                current_period_end = None
                if hasattr(subscription, 'current_period_end'):
                    current_period_end = subscription.current_period_end
                elif isinstance(subscription, dict) and 'current_period_end' in subscription:
                    current_period_end = subscription['current_period_end']

                end_date = datetime.fromtimestamp(current_period_end) if current_period_end else None

                return Response({
                    'detail': 'Subscription scheduled for cancellation',
                    'status': 'scheduled_for_cancellation',
                    'end_date': end_date
                })
            else:
                return Response({
                    'detail': 'Subscription canceled immediately',
                    'status': 'canceled'
                })

        except StripeCustomer.DoesNotExist:
            logger.error(f"No Stripe customer found for user {request.user.id}")
            return Response(
                {'error': 'No Stripe customer associated with this user'},
                status=status.HTTP_404_NOT_FOUND
            )
        except Exception as e:
            logger.error(f"Error canceling subscription {subscription_id}: {str(e)}")
            return Response(
                {'error': f'Failed to cancel subscription: {str(e)}'},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

    @action(detail=False, methods=['post'])
    def create_checkout_with_multiple_items(self, request):
        """
        Creates a checkout session for a subscription with multiple items

        Request Body:
        {
            "items":  [
                {
                    "plan_type": "prod_SIY2DC4Hon40s3",
                    "quantity": 1
                },
                {
                    "plan_type": "prod_SIY2ZRnWkfUGGG",
                    "quantity": 2
                }
            ],
            "billing_cycle": "month" // opcional, default: "month"
        }

        Returns:
            Response with checkout session details or error
        """
        items = request.data.get('items')

        billing_cycle = request.data.get('billing_cycle', 'month')

        if not items:
            return Response(
                {'error': 'Se requiere al menos un item'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Success and cancellation URLs
        base_url = request.build_absolute_uri('/').rstrip('/')
        success_url = f"{base_url}/api/v1/course-subscription/success?session_id={{CHECKOUT_SESSION_ID}}"
        cancel_url = f"{base_url}/"

        # Create the checkout session
        try:
            result = self.checkout_service.create_checkout_for_multiple_items(
                user=request.user,
                items=items,
                success_url=success_url,
                cancel_url=cancel_url,
                billing_cycle=billing_cycle
            )

            return Response(result)
        except Exception as e:
            return Response(
                {'error': str(e)},
                status=status.HTTP_400_BAD_REQUEST
            )

    @action(detail=True, methods=['get'], permission_classes=[IsAuthenticated])
    def add_or_update_product(self, request, pk=None):
        """
        Adds a new product to an existing subscription or updates quantity if already exists

        Request Body:
        {
            "price_id": "price_1234567890",
            "quantity": 1  // optional, default is 1
        }

        Returns:
            Response with updated subscription details or error
        """
        subscription_id = pk

        # Leer parámetros reales enviados por el frontend vía query string
        price_id = request.query_params.get('price_id')
        raw_quantity = request.query_params.get('quantity', 1)
        try:
            quantity = int(raw_quantity)
        except (TypeError, ValueError):
            quantity = 1

        if not subscription_id or not price_id:
            return Response(
                {'error': 'subscription_id and price_id are required'},
                status=status.HTTP_400_BAD_REQUEST
            )

        if quantity == 0:
            return Response(
                {'error': 'quantity must be non-zero'},
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            # Si el frontend envía un ID de producto (prod_...), resolver el price_id real desde la BD
            original_price_id = price_id
            if isinstance(price_id, str) and price_id.startswith('prod_'):
                try:
                    product = Product.objects.get(stripe_id=price_id)
                    last_price = product.prices.all().last()
                    if last_price and last_price.stripe_id:
                        price_id = last_price.stripe_id
                    else:
                        return Response(
                            {'error': f'No price found for product {price_id}'},
                            status=status.HTTP_400_BAD_REQUEST
                        )
                except Product.DoesNotExist:
                    return Response(
                        {'error': f'Product not found for stripe_id {price_id}'},
                        status=status.HTTP_404_NOT_FOUND
                    )

            # Verify subscription belongs to this user
            customer_id = request.user.stripe_customer.stripe_customer_id
            subscription = self.subscription_service.retrieve_subscription(subscription_id)

            # Check if subscription belongs to this customer
            subscription_customer = getattr(subscription, 'customer', None)
            if not subscription_customer and isinstance(subscription, dict):
                subscription_customer = subscription.get('customer')

            if subscription_customer != customer_id:
                return Response(
                    {'error': 'This subscription does not belong to the authenticated user'},
                    status=status.HTTP_403_FORBIDDEN
                )

            # Check if this price already exists in the subscription
            existing_item_id = None
            items = []
            if hasattr(subscription, 'items') and hasattr(subscription.items, 'data'):
                items = subscription.items.data
            elif isinstance(subscription, dict) and 'items' in subscription:
                items = subscription['items']['data']

            for item in items:
                item_price_id = None
                item_product_id = None
                item_id = None

                # Handle both object and dictionary access patterns
                if hasattr(item, 'price'):
                    if hasattr(item.price, 'id'):
                        item_price_id = item.price.id
                    if hasattr(item.price, 'product'):
                        item_product_id = item.price.product
                    if hasattr(item, 'id'):
                        item_id = item.id
                elif isinstance(item, dict) and 'price' in item:
                    price_obj = item['price']
                    if isinstance(price_obj, dict):
                        item_price_id = price_obj.get('id')
                        item_product_id = price_obj.get('product')
                    else:
                        if hasattr(price_obj, 'id'):
                            item_price_id = price_obj.id
                        if hasattr(price_obj, 'product'):
                            item_product_id = price_obj.product
                    item_id = item.get('id')

                # Aceptar tanto price_id (price_...) como product_id (prod_...)
                if price_id in (item_price_id, item_product_id):
                    existing_item_id = item_id
                    break

            if existing_item_id:
                # If price already exists, update the quantity instead of adding a new item
                current_quantity = 0
                for item in items:
                    if (hasattr(item, 'id') and item.id == existing_item_id) or \
                        (isinstance(item, dict) and item.get('id') == existing_item_id):
                        if hasattr(item, 'quantity'):
                            current_quantity = item.quantity
                        elif isinstance(item, dict) and 'quantity' in item:
                            current_quantity = item['quantity']
                        break

                # Regla de negocio: no se puede reducir más de lo que ya tiene
                if quantity < 0 and abs(quantity) > current_quantity:
                    return Response(
                        {'error': 'Cannot decrease more items than currently subscribed'},
                        status=status.HTTP_400_BAD_REQUEST
                    )

                # Calcular nueva cantidad
                new_quantity = current_quantity + quantity

                # Si la nueva cantidad es menor o igual a 0, eliminar el item de la suscripción
                if new_quantity <= 0:
                    try:
                        self.subscription_item_service.delete(existing_item_id)
                    except Exception as e:
                        logger.error(f"Error deleting subscription item {existing_item_id}: {str(e)}")
                        return Response(
                            {'error': f'Failed to delete subscription item: {str(e)}'},
                            status=status.HTTP_500_INTERNAL_SERVER_ERROR
                        )

                    return Response({
                        'detail': 'Subscription item removed',
                        'item_id': existing_item_id
                    })

                # Actualizar la cantidad del item existente
                updated_item = self.subscription_item_service.update_subscription_item(
                    subscription_item_id=existing_item_id,
                    quantity=new_quantity
                )

                return Response({
                    'detail': 'Product quantity updated in subscription',
                    'item': updated_item
                })
            else:
                # Si el item no existe todavía, solo permitimos cantidades positivas
                if quantity <= 0:
                    return Response(
                        {'error': 'Quantity must be positive when adding a new subscription item'},
                        status=status.HTTP_400_BAD_REQUEST
                    )

                # Add as a new item if it doesn't exist yet
                updated_subscription = self.subscription_item_service.add_subscription_item(
                    subscription_id=subscription_id,
                    price_id=price_id,
                    quantity=quantity
                )

                return Response({
                    'detail': 'Product added to subscription successfully',
                    'subscription': updated_subscription
                })

        except StripeCustomer.DoesNotExist:
            return Response(
                {'error': 'No Stripe customer found for this user'},
                status=status.HTTP_404_NOT_FOUND
            )
        except Exception as e:
            logger.error(f"Error adding/updating product in subscription: {str(e)}")
            return Response(
                {'error': f'Failed to add/update product: {str(e)}'},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

    @action(detail=True, methods=['put'], permission_classes=[IsAuthenticated])
    def change_plan(self, request, pk=None):
        """
        Changes subscription items from one plan to another (both upgrade and downgrade)

        Request Body:
        {
            "from_price_id": "price_original_plan",
            "to_price_id": "price_target_plan",
            "quantity": 1,  // optional, default is 1 - how many items to change
            "allow_proration": false  // optional, default is false
        }

        Returns:
            Response with updated subscription details or error
        """
        subscription_id = pk
        request_data = request.data

        from_price_id = request_data.get('from_price_id')
        to_price_id = request_data.get('to_price_id')
        quantity = int(request_data.get('quantity', 1))
        plan_change_type = request_data.get('plan_change_type')
        target_quantity = int(request_data.get('target_quantity', quantity))
        allow_proration = request_data.get('allow_proration', True)

        # Validaciones básicas
        if not subscription_id or not from_price_id or not to_price_id:
            return Response(
                {'error': 'subscription_id, from_price_id, and to_price_id are required'},
                status=status.HTTP_400_BAD_REQUEST
            )

        if quantity < 1:
            return Response(
                {'error': 'quantity must be at least 1'},
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            updated_subscription = self.subscription_service.change_subscription_plan(
                subscription_id=subscription_id,
                from_price_id=from_price_id,
                to_price_id=to_price_id,
                quantity=quantity,
                target_quantity=target_quantity,
                proration_behavior=True if not allow_proration else 'create_prorations'
            )

            # Registrar el cambio de plan en logs
            logger.info(
                f"User {request.user.id} {plan_change_type} from {from_price_id} to {to_price_id}, quantity: {quantity}")

            return Response({
                'detail': f'Successfully {plan_change_type}',
                'subscription': updated_subscription
            })

        except ValueError as e:
            return Response(
                {'error': str(e)},
                status=status.HTTP_400_BAD_REQUEST
            )
        except stripe.error.StripeError as e:
            logger.error(f"Stripe error when changing plan: {str(e)}")
            return Response(
                {'error': f'Stripe error: {str(e)}'},
                status=status.HTTP_400_BAD_REQUEST
            )
        except Exception as e:
            logger.error(f"Error changing plan: {str(e)}")
            return Response(
                {'error': f'Failed to change plan: {str(e)}'},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

