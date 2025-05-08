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
from openedx_sabelity_backend.stripe.services.subscription import SubscriptionService


class SubscriptionViewSet(viewsets.ViewSet):
    """
    ViewSet for managing subscriptions and purchase processes
    """
    permission_classes = [IsAuthenticated]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.checkout_service = CheckoutSessionService()

    @action(detail=False, methods=['get'])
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
        View that handles the redirection after a successful Stripe payment.

        This view:
        1. Retrieves the session_id from the URL
        2. Verifies the transaction status with Stripe
        3. Checks if the webhook has already activated the subscription
        4. Gets additional subscription details if available
        5. Renders the template with the relevant information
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

            # 2. If there's a subscription ID, get additional details
            if subscription_id:

                # Get complete subscription details from Stripe
                try:
                    # Initialize subscription service if it doesn't exist
                    if not hasattr(self, 'subscription_service'):
                        self.subscription_service = SubscriptionService()

                    # Get subscription details
                    subscription_details = self.subscription_service.retrieve_subscription(subscription_id)

                    # Extract additional useful information
                    if subscription_details:
                        # Get status using safe access (attribute or dictionary)
                        if hasattr(subscription_details, 'status'):
                            subscription_status = subscription_details.status
                        elif isinstance(subscription_details, dict):
                            subscription_status = subscription_details.get('status')

                        # Get current period end date
                        if hasattr(subscription_details, 'current_period_end'):
                            current_period_end = datetime.fromtimestamp(subscription_details.current_period_end)
                        elif isinstance(subscription_details, dict) and 'current_period_end' in subscription_details:
                            current_period_end = datetime.fromtimestamp(subscription_details['current_period_end'])

                        # Get plan details (to show more information)
                        try:
                            if hasattr(subscription_details, 'items') and hasattr(subscription_details.items, 'data'):
                                items = subscription_details.items.data
                            elif isinstance(subscription_details, dict) and 'items' in subscription_details:
                                items = subscription_details['items']['data']
                            else:
                                items = []

                            # Process each plan item
                            for item in items:
                                # Extract product ID safely
                                product_id = None
                                if hasattr(item, 'price') and hasattr(item.price, 'product'):
                                    product_id = item.price.product
                                elif isinstance(item, dict) and 'price' in item:
                                    product_id = item['price'].get('product') if hasattr(item['price'], 'get') else \
                                    item['price']['product']

                                if product_id:
                                    plan_details.append({
                                        'product_id': product_id
                                    })
                        except Exception as e:
                            logger.warning(f"Could not get plan details: {str(e)}")
                except Exception as e:
                    logger.warning(f"Could not get additional subscription details: {str(e)}")
            else:
                subscription_activated = False

            # 3. Get plan information from session metadata
            metadata = session.get('metadata', {})
            plan_type = metadata.get('plan_type', '')
            courses_count = metadata.get('courses_count', '0')

            try:
                product = Product.objects.get(stripe_id=plan_type)
                plan_name = product.name
            except Product.DoesNotExist:
                logger.warning(f"The product does not exist {plan_type}")
                return redirect('subscription_plans')

            # 4. Prepare context with all collected information
            context = {
                'session_id': session_id,
                'subscription_id': subscription_id,
                'current_period_end': current_period_end,
                'plan_type': plan_type,
                'plan_name': plan_name,
                'courses_count': courses_count,
                'subscription_activated': subscription_status,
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
    def cancel(self, request):
        """
         Vista que maneja la redirección cuando un usuario cancela el proceso de pago en Stripe.

         Esta vista:
         1. Recibe al usuario después de cancelar el checkout de Stripe
         2. Muestra información sobre la cancelación y opciones para continuar
         3. Opcionalmente recopila información sobre la razón de la cancelación
         """
        try:
            # Intentar recuperar información del plan que el usuario estaba considerando
            # Nota: Esto puede no estar disponible ya que el proceso se canceló
            plan_type = request.session.get('last_plan_type', '')
            plan_name = "Plan de suscripción"

            if plan_type:
                try:
                    product = Product.objects.get(stripe_id=plan_type)
                    plan_name = product.name
                except Product.DoesNotExist:
                    logger.info(f"No se encontró producto para plan_type={plan_type}")

            # Contexto para la plantilla
            context = {
                'plan_type': plan_type,
                'plan_name': plan_name,
                'customer_email': request.user.email,
                'timestamp': datetime.now(),
            }

            return render(request, 'openedx_sabelity_backend/cancel_subscription.html', context)

        except Exception as e:
            logger.error(f"Error al procesar página de cancelación: {str(e)}")
            # Aún con error, mostramos la página de cancelación con información mínima
            return render(request, 'openedx_sabelity_backend/cancel_subscription.html', {
                'timestamp': datetime.now(),
            })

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
        Retrieve the active subscription details for the authenticated user.

        This endpoint:
        1. Retrieves the user's Stripe customer
        2. Fetches active subscriptions associated with the customer
        3. Returns detailed subscription information including payment history

        Returns:
            Response with subscription details including:
            - Subscription ID
            - Status
            - Current period dates
            - Plan details
            - Payment method
            - Payment history
            - Next invoice amount
        """
        try:
            # Initialize subscription service
            subscription_service = SubscriptionService()

            # Get customer for current user
            customer_id = request.user.stripe_customer.stripe_customer_id
            subscription_id = kwargs.get('pk')

            # Get more detailed information about the subscription
            subscription_details = subscription_service.retrieve_subscription(subscription_id)

            # Get plan information
            items = subscription_details['items']['data']

            plan_details = []
            for item in items:
                try:
                    product = Product.objects.get(stripe_id=item.price.product)
                    plan_detail = {
                        'id': item.id,
                        'product_id': item.price.product,
                        'price_id': item.price.id,
                        'name': product.name,
                        'description': product.description,
                        'courses_count': product.courses_count,
                        'amount': item.price.unit_amount / 100,  # Convert from cents
                        'currency': item.price.currency,
                        'interval': item.price.recurring.interval,
                        'quantity': item.quantity
                    }
                    plan_details.append(plan_detail)
                except Product.DoesNotExist:
                    # If product not in our database, use data from Stripe
                    plan_detail = {
                        'id': item.id,
                        'product_id': item.price.product,
                        'price_id': item.price.id,
                        'name': 'Unknown Plan',
                        'amount': item.price.unit_amount / 100,  # Convert from cents
                        'currency': item.price.currency,
                        'interval': item.price.recurring.interval,
                        'quantity': item.quantity
                    }
                    plan_details.append(plan_detail)

            # Format response data
            response_data = {
                'id': subscription_id,
                'status': subscription_details.status,
                'current_period_start': datetime.fromtimestamp(subscription_details.current_period_start),
                'current_period_end': datetime.fromtimestamp(subscription_details.current_period_end),
                'cancel_at_period_end': subscription_details.cancel_at_period_end,
                'plans': plan_details,
            }

            # Add additional information if available
            if hasattr(subscription_details, 'default_payment_method') and subscription_details.default_payment_method:
                # Get payment method details
                try:
                    payment_method = stripe.PaymentMethod.retrieve(subscription_details.default_payment_method)
                    response_data['payment_method'] = {
                        'id': payment_method.id,
                        'type': payment_method.type,
                        'card': {
                            'brand': payment_method.card.brand,
                            'last4': payment_method.card.last4,
                            'exp_month': payment_method.card.exp_month,
                            'exp_year': payment_method.card.exp_year,
                        } if payment_method.type == 'card' else None
                    }
                except Exception as e:
                    logger.warning(f"Could not retrieve payment method: {str(e)}")

            # Get payment history (invoices) for this subscription
            try:
                invoices = stripe.Invoice.list(
                    customer=customer_id,
                    subscription=subscription_id,
                    limit=100,  # Adjust as needed
                    status='paid'  # Only get paid invoices
                )

                payment_history = []
                for invoice in invoices.data:
                    # Extract relevant payment information
                    payment = {
                        'id': invoice.id,
                        'number': invoice.number,
                        'amount_paid': invoice.amount_paid / 100,  # Convert from cents
                        'currency': invoice.currency,
                        'status': invoice.status,
                        'created': datetime.fromtimestamp(invoice.created),
                        'period_start': datetime.fromtimestamp(invoice.period_start) if hasattr(invoice,
                                                                                                'period_start') else None,
                        'period_end': datetime.fromtimestamp(invoice.period_end) if hasattr(invoice,
                                                                                            'period_end') else None,
                        'invoice_pdf': invoice.invoice_pdf,
                        'hosted_invoice_url': invoice.hosted_invoice_url,
                    }
                    payment_history.append(payment)

                response_data['payment_history'] = payment_history
            except Exception as e:
                logger.warning(f"Could not retrieve payment history: {str(e)}")
                response_data['payment_history'] = []

            return Response(response_data)

        except Exception as e:
            logger.error(f"Error retrieving user subscription: {str(e)}")
            return Response(
                {'error': 'Failed to retrieve subscription information'},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

    @action(detail=False, methods=['get'], permission_classes=[IsAuthenticated])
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

            # Update local record if we have one
            try:
                user_subscription = UserSubscription.objects.get(
                    stripe_subscription_id=subscription_id
                )
                if cancel_at_period_end:
                    user_subscription.status = 'scheduled_for_cancellation'
                else:
                    user_subscription.status = 'canceled'
                    user_subscription.end_date = datetime.now()

                if cancellation_reason:
                    user_subscription.cancellation_reason = cancellation_reason

                user_subscription.save()
            except UserSubscription.DoesNotExist:
                logger.warning(f"No local subscription record found for {subscription_id}")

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
