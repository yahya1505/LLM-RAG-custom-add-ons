{
    'name': 'Simulasi Persediaan Tekstil',
    'summary': 'Uji beta alternatif pemesanan dari stok, kebutuhan produksi, dan penerimaan Odoo',
    'version': '18.0.7.0.0',
    'category': 'Inventory/Inventory',
    'license': 'LGPL-3',
    'depends': ['web', 'stock', 'mrp'],
    'assets': {
        'web.assets_backend': [
            'textile_replenishment/static/src/inventory_dashboard.js',
            'textile_replenishment/static/src/inventory_dashboard.xml',
        ],
    },
    'data': [
        'security/ir.model.access.csv',
        'views/replenishment_views.xml',
    ],
    'installable': True,
    'application': True,
}
