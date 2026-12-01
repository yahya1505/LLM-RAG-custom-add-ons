import json
from pathlib import Path
from decimal import Decimal, ROUND_HALF_UP


with (Path(__file__).parent / 'data' / 'replenishment_demo.json').open(encoding='utf-8') as file:
    DEMO = json.load(file)


def _kg(value):
    return Decimal(str(value)).quantize(Decimal('0.001'), rounding=ROUND_HALF_UP)


def simulate_order(order_kg, initial_stock_kg, stock_limit_kg, schedule):
    stock = peak = _kg(initial_stock_kg)
    daily = []

    for day, entry in enumerate(schedule, start=1):
        demand = _kg(entry['demand'])
        scheduled_receipt = _kg(entry.get('scheduled_receipt', 0))
        simulated_receipt = order_kg if day == DEMO['receipt_day'] else 0
        receipt = scheduled_receipt + simulated_receipt
        available = stock + receipt
        peak = max(peak, available)
        fulfilled = min(available, demand)
        stock = available - fulfilled
        daily.append({
            'day': day,
            'date': entry.get('date', day),
            'demand': demand,
            'scheduled_receipt': scheduled_receipt,
            'simulated_receipt': simulated_receipt,
            'stock': stock,
            'shortage': demand - fulfilled,
        })

    stockout_days = sum(row['shortage'] > 0 for row in daily)
    holding_cost = DEMO['holding_cost_per_kg_per_day_idr'] * sum(row['stock'] for row in daily)
    capacity_excess = max(0, peak - _kg(stock_limit_kg))
    order_fee = DEMO['order_fee_idr'] if order_kg > 0 else 0
    return {
        'order_kg': order_kg,
        'daily': daily,
        'peak_kg': peak,
        'stockout_days': stockout_days,
        'shortage_kg': sum(row['shortage'] for row in daily),
        'over_capacity_kg': capacity_excess,
        'cost_idr': int((order_fee + DEMO['purchase_cost_per_kg_idr'] * order_kg
                         + holding_cost).quantize(Decimal('1'), rounding=ROUND_HALF_UP)),
        'feasible': stockout_days == 0 and capacity_excess == 0,
    }


def compare_orders(initial_stock_kg, stock_limit_kg, schedule=None):
    if schedule is None:
        schedule = [{'demand': amount} for amount in DEMO['daily_demand_kg']]
    alternatives = [
        simulate_order(quantity, initial_stock_kg, stock_limit_kg, schedule)
        for quantity in DEMO['order_options_kg']
    ]
    baseline = next(row for row in alternatives if row['order_kg'] == DEMO['baseline_order_kg'])
    recommendation = min(
        (row for row in alternatives if row['feasible']),
        key=lambda row: (row['cost_idr'], row['order_kg']),
        default=None,
    )
    return alternatives, baseline, recommendation
