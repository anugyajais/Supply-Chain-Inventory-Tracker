from django.db import transaction
from django.contrib import messages
from network.models import Location
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from inventory.models import Product
from .models import PurchaseOrder, PurchaseOrderItem
from .workflows import confirm_purchase_order, receive_purchase_order
from django.shortcuts import render, redirect, get_object_or_404

@login_required
def create_po(request):
    if request.method == 'POST':
        try:
            # Atomic transaction: if something fails, nothing saves
            with transaction.atomic():
                supplier_id = request.POST.get('supplier')
                destination_id = request.POST.get('destination')
                product_id = request.POST.get('product')
                quantity = int(request.POST.get('quantity'))
                unit_cost = float(request.POST.get('unit_cost'))

                supplier = Location.objects.get(id=supplier_id)
                destination = Location.objects.get(id=destination_id)
                product = Product.objects.get(id=product_id)

                # 1. Create the Purchase Order
                po = PurchaseOrder.objects.create(
                    supplier=supplier,
                    destination=destination,
                    status='draft',
                    created_by=request.user if request.user.is_authenticated else None 
                )

                # 2. Create the Line Item
                PurchaseOrderItem.objects.create(
                    purchase_order=po,
                    product=product,
                    ordered_quantity=quantity,
                    unit_cost=unit_cost
                )
                
                # 3. Update total amount
                po.update_total()

                # Redirect to dashboard on success
                return redirect('dashboard')
                
        except Exception as e:
            context = get_dropdown_data()
            context['error'] = str(e)
            return render(request, 'order_create.html', context)

    # If it's a GET request, just load the empty form
    return render(request, 'order_create.html', get_dropdown_data())

def get_dropdown_data():
    """Helper to fetch active locations and products for the form dropdowns"""
    return {
        'suppliers': Location.objects.filter(location_type='supplier', is_active=True),
        'warehouses': Location.objects.filter(location_type__in=['warehouse', 'distribution'], is_active=True),
        'products': Product.objects.filter(is_active=True)
    }



@login_required
def order_list(request):
    # We added prefetch_related to safely and quickly grab the nested line items
    purchase_orders = PurchaseOrder.objects.select_related(
        'supplier', 'destination'
    ).prefetch_related(
        'items__product'  # <-- This is the magic addition!
    ).order_by('-created_at')
    
    return render(request, 'order_list.html', {'purchase_orders': purchase_orders})


@login_required
def receive_po(request, po_id):
    if request.method != 'POST':
        return redirect('order_list')

    try:
        # Everything inside this block saves together, or not at all
        with transaction.atomic():
            # Lock the order row, so a double-click cannot receive it twice
            po = get_object_or_404(
                PurchaseOrder.objects.select_for_update(), id=po_id
            )
            if po.status == 'received':
                return redirect('order_list')

            # A draft has to be confirmed before it can be received
            if po.status == 'draft':
                confirm_purchase_order(po, user=request.user)

            # The tested workflow adds the stock AND writes the StockMovement rows
            receive_purchase_order(po, {
                'items': [
                    {
                        'purchase_order_item_id': item.id,
                        'quantity_received': item.ordered_quantity - item.received_quantity,
                    }
                    for item in po.items.all()
                    if item.received_quantity < item.ordered_quantity
                ],
            }, user=request.user)
        messages.success(request, f"Success! {po.po_number} received. Inventory has been updated.")
    except ValidationError as e:
        messages.error(request, f"Could not receive this order: {' '.join(e.messages)}")

    return redirect('order_list')
