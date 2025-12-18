from datetime import datetime
import stripe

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
        request_data = {
            "price_id": "price_1RNwwOPNzaCtIkjRETcxbDzI",
            "quantity": -2
        }

        subscription_id = pk
        price_id = request_data.get('price_id')
        quantity = request_data.get('quantity', 1)

        if not subscription_id or not price_id:
            return Response(
                {'error': 'subscription_id and price_id are required'},
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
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
                item_id = None

                # Handle both object and dictionary access patterns
                if hasattr(item, 'price') and hasattr(item.price, 'id'):
                    item_price_id = item.price.id
                    item_id = item.id
                elif isinstance(item, dict) and 'price' in item:
                    if isinstance(item['price'], dict) and 'id' in item['price']:
                        item_price_id = item['price']['id']
                    elif hasattr(item['price'], 'id'):
                        item_price_id = item['price'].id
                    item_id = item.get('id')

                if item_price_id == price_id:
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

                # Add the new quantity to the existing one
                new_quantity = current_quantity + quantity

                # Update the item
                updated_item = self.subscription_item_service.update_subscription_item(
                    subscription_item_id=existing_item_id,
                    quantity=new_quantity
                )

                return Response({
                    'detail': 'Product quantity updated in subscription',
                    'item': updated_item
                })
            else:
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

